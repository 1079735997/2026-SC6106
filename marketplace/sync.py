"""把链上事件同步进数据库（增量、幂等、可检测链被重置）。"""
import json
import threading

from .chain import ChainClient
from .models import ChainEvent, Job, Payload, SyncState, db

_LOCK = threading.Lock()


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

        start = client.escrow_info.deploy_block if last is None else last + 1
        new_events = 0
        if start <= latest:
            events = client.get_events(start, latest)
            ts_cache: dict[int, int] = {}
            touched: set[int] = set()

            def ts(block: int) -> int:
                if block not in ts_cache:
                    ts_cache[block] = client.block_timestamp(block)
                return ts_cache[block]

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
            for job_id in touched:
                chain_job = client.get_job(job_id)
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

            _set_state("last_block", str(latest))
            _set_state("last_block_hash", latest_hash)

        # 迟到的链下内容也要能回填
        pending = db.session.execute(
            db.select(Job).where((Job.title.is_(None)) | (Job.work_note.is_(None)))
        ).scalars()
        for job in pending:
            link_payloads(job)
        db.session.commit()
        return {"latestBlock": latest, "newEvents": new_events, "reset": reset}
