"""把链上事件同步进数据库（增量、幂等、可检测链被重置）。"""
import json
import threading

from .chain import ChainClient
from .models import ChainEvent, Job, Payload, SyncState, db

_LOCK = threading.Lock()

# 公共节点背后有多台机器，区块高度会差几个区块；每次同步往回多读这么多个区块（事件按 tx_hash+log_index 去重，所以安全），
# 这样某次读漏了的事件下一次还能补上。
RESCAN_BLOCKS = 30
# 这些状态的任务还会变化（1 Funded、2 Submitted、4 Disputed），每次同步都以链上为准重读一遍
OPEN_STATUSES = (1, 2, 4)


def jsonable(value):
    """事件参数转成可存 JSON 的形式：整数 -> 字符串，bytes -> 0x 十六进制。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    return value


def _get_state() -> dict:
    return {s.key: s.value for s in db.session.execute(db.select(SyncState)).scalars()}


def _set_state(key: str, value: str):
    row = db.session.get(SyncState, key)
    if row is None:
        db.session.add(SyncState(key=key, value=value))
    else:
        row.value = value


def reset_chain_data():
    """清空由链上同步得到的数据（任务、事件、进度）。链下内容 Payload 保留。"""
    db.session.execute(db.delete(ChainEvent))
    db.session.execute(db.delete(Job))
    db.session.execute(db.delete(SyncState))
    db.session.commit()


def link_payloads(job: Job):
    """用哈希把链下内容回填到任务上；内容没上传或格式不对时保持为空。"""
    if job.title is None:
        p = db.session.get(Payload, job.description_hash)
        if p is not None and p.kind == "job":
            try:
                data = json.loads(p.body)
                job.title = str(data.get("title", ""))[:100]
                job.description = str(data.get("description", ""))
            except (ValueError, AttributeError):
                pass
    zero = "0x" + "00" * 32
    if job.work_note is None and job.work_hash and job.work_hash != zero:
        p = db.session.get(Payload, job.work_hash)
        if p is not None and p.kind == "delivery":
            try:
                job.work_note = str(json.loads(p.body).get("note", ""))
            except (ValueError, AttributeError):
                pass


def sync_chain(client: ChainClient) -> dict:
    """返回 {"latestBlock", "newEvents", "reset"}。节点不可用时抛 ChainUnavailable。"""
    with _LOCK:
        state = _get_state()
        last = int(state["last_block"]) if "last_block" in state else None
        reset = False
        # 一次请求取回：最新区块 + 上次同步到的区块的当前哈希
        latest, latest_hash, last_hash = client.probe(last)

        # 节点重启或链被重置：已同步的区块在链上不存在或哈希不同
        if last is not None and (last > latest or last_hash != state.get("last_block_hash")):
            reset_chain_data()
            last, reset = None, True

        deploy_block = client.escrow_info.deploy_block
        start = deploy_block if last is None else max(deploy_block, last + 1 - RESCAN_BLOCKS)
        new_events = 0
        ts_cache: dict[int, int] = {}

        def ts(block: int) -> int:
            if block not in ts_cache:
                ts_cache[block] = client.block_timestamp(block)
            return ts_cache[block]

        # 没有新区块就不再读事件（省一次请求）；有新区块时回看 RESCAN_BLOCKS 个区块
        if last is None or latest > last:
            events = client.get_events(start, latest)
            touched: set[int] = set()

            for ev in events:
                exists = db.session.execute(
                    db.select(ChainEvent.id).where(
                        ChainEvent.tx_hash == ev["tx_hash"], ChainEvent.log_index == ev["log_index"]
                    )
                ).first()
                if exists:
                    continue
                args = ev["args"]
                job_id = int(args["jobId"]) if "jobId" in args else None
                db.session.add(
                    ChainEvent(
                        job_id=job_id,
                        name=ev["name"],
                        args=json.dumps(jsonable(args)),
                        block_number=ev["block"],
                        log_index=ev["log_index"],
                        tx_hash=ev["tx_hash"],
                        timestamp=ts(ev["block"]),
                    )
                )
                new_events += 1
                if job_id is not None:
                    touched.add(job_id)

            # 以链上当前状态为准刷新受影响的任务
            created = {
                int(e["args"]["jobId"]): e for e in events if e["name"] == "JobCreated"
            }
            _set_state("last_block", str(latest))
            _set_state("last_block_hash", latest_hash)
        else:
            events, created, touched = [], {}, set()

        # 以链上当前状态为准刷新：本次事件涉及的任务 + 所有还没结束的任务
        # （后者用来补上"事件漏读、或读到了稍旧节点上的旧状态"的情况）
        open_ids = set(
            db.session.execute(db.select(Job.id).where(Job.status.in_(OPEN_STATUSES))).scalars()
        )
        # 有事件却还没有任务记录的（比如创建时读到的节点还没看到这个任务），也要补读
        known = set(db.session.execute(db.select(Job.id)).scalars())
        open_ids |= {
            j for j in db.session.execute(db.select(ChainEvent.job_id).distinct()).scalars()
            if j is not None and j not in known
        }
        created.update(
            {
                int(json.loads(e.args)["jobId"]): {"tx_hash": e.tx_hash, "block": e.block_number}
                for e in db.session.execute(
                    db.select(ChainEvent).where(ChainEvent.name == "JobCreated")
                ).scalars()
                if int(json.loads(e.args)["jobId"]) in open_ids and int(json.loads(e.args)["jobId"]) not in created
            }
        )
        chain_jobs = client.get_jobs(touched | open_ids)
        for job_id in touched | open_ids:
            chain_job = chain_jobs.get(job_id)
            if chain_job is None:
                continue
            job = db.session.get(Job, job_id)
            if job is None:
                ce = created.get(job_id)
                job = Job(id=job_id, **chain_job)
                if ce is not None:
                    job.tx_hash = ce["tx_hash"]
                    job.created_at = ts(ce["block"])
                db.session.add(job)
            else:
                for k, v in chain_job.items():
                    setattr(job, k, v)
        db.session.flush()

        # 迟到的链下内容也要能回填
        pending = db.session.execute(
            db.select(Job).where((Job.title.is_(None)) | (Job.work_note.is_(None)))
        ).scalars()
        for job in pending:
            link_payloads(job)
        db.session.commit()
        return {"latestBlock": latest, "newEvents": new_events, "reset": reset}
