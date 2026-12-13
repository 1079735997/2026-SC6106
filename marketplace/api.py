"""REST API：/api/*。链下内容的登记、任务查询、信誉查询、统计。"""
import json
import time
from decimal import Decimal

from flask import Blueprint, current_app, jsonify, request
from web3 import Web3

from .chain import ChainUnavailable
from .hashing import build_delivery_payload, build_job_payload
from .models import ChainEvent, Job, Payload, db
from .sync import sync_chain

bp = Blueprint("api", __name__, url_prefix="/api")

STATUS_LABELS = {
    0: "None", 1: "Funded", 2: "Submitted", 3: "Completed",
    4: "Disputed", 5: "Resolved", 6: "Refunded",
}
STATUS_BY_NAME = {v.lower(): k for k, v in STATUS_LABELS.items()}

MAX_TITLE = 100
MAX_TEXT = 2000


def error(message: str, status: int):
    return jsonify({"error": message}), status


def chain():
    return current_app.extensions.get("marketplace_chain")


def wei_to_eth(wei: str) -> str:
    text = format(Decimal(wei) / Decimal(10**18), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def checksum(addr: str) -> str:
    return Web3.to_checksum_address(addr) if addr else addr


def try_sync(force: bool = False):
    """尽力同步；节点不可用时返回 False，接口仍然返回数据库里已有的数据。

    页面一次会同时请求任务列表和统计，每次同步都要访问节点，所以短时间内只同步一次
    （SYNC_MIN_INTERVAL 秒，默认 3）。交易确认后前端会调用 POST /api/sync，那次是强制同步。"""
    client = chain()
    if client is None:
        return False
    interval = float(current_app.config.get("SYNC_MIN_INTERVAL", 3))
    now = time.monotonic()
    if not force and interval > 0 and now - current_app.extensions.get("marketplace_last_sync", -1e9) < interval:
        return True
    try:
        sync_chain(client)
        current_app.extensions["marketplace_last_sync"] = time.monotonic()
        return True
    except ChainUnavailable:
        return False


def job_to_dict(job: Job, review_period: int | None = None) -> dict:
    d = {
        "id": job.id,
        "client": checksum(job.client),
        "freelancer": checksum(job.freelancer),
        "amountWei": job.amount_wei,
        "amountEth": wei_to_eth(job.amount_wei),
        "deadline": job.deadline,
        "submittedAt": job.submitted_at,
        "status": job.status,
        "statusLabel": STATUS_LABELS.get(job.status, "Unknown"),
        "descriptionHash": job.description_hash,
        "workHash": job.work_hash,
        "title": job.title,
        "description": job.description,
        "workNote": job.work_note,
        "txHash": job.tx_hash,
        "createdAt": job.created_at,
    }
    if review_period is not None and job.submitted_at:
        d["claimableAt"] = job.submitted_at + review_period
    return d


def _review_period():
    client = chain()
    if client is None:
        return None
    try:
        return client.review_period()
    except ChainUnavailable:
        return None


def _bad_address(value: str | None):
    return value is not None and not Web3.is_address(value)


# ---------------------------------------------------------------- 状态与配置
@bp.get("/health")
def health():
    client = chain()
    return jsonify(
        {
            "status": "ok",
            "contractsConfigured": client is not None,
            "chainOnline": bool(client and client.is_online()),
        }
    )


@bp.get("/config")
def config():
    client = chain()
    if client is None:
        return error(
            "还没有部署合约：请先运行 npx hardhat run scripts/deploy.js --network localhost", 503
        )
    info = {
        "network": current_app.config["CONTRACT_NETWORK"],
        "chainId": client.escrow_info.chain_id,
        "escrow": {
            "address": client.escrow_info.address,
            "abi": client.escrow_info.abi,
            "deployBlock": client.escrow_info.deploy_block,
        },
        "registry": {"address": client.registry_info.address, "abi": client.registry_info.abi},
        "rpcOnline": False,
        "contractDeployed": False,
    }
    try:
        info["rpcOnline"] = True
        info["liveChainId"] = client.chain_id()
        info["contractDeployed"] = client.has_code()
        if info["contractDeployed"]:
            info.update(client.admin_info())
    except ChainUnavailable:
        info["rpcOnline"] = False
    return jsonify(info)


# ---------------------------------------------------------------- 链下内容登记
def _read_text(data: dict, key: str, limit: int):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        return None, f"{key} 不能为空"
    value = value.strip()
    if len(value) > limit:
        return None, f"{key} 最长 {limit} 个字符"
    return value, None


@bp.post("/jobs/prepare")
def prepare_job():
    """上链前登记任务描述，返回要写进合约的 descriptionHash。"""
    data = request.get_json(silent=True) or {}
    title, err = _read_text(data, "title", MAX_TITLE)
    if err:
        return error(err, 400)
    description, err = _read_text(data, "description", MAX_TEXT)
    if err:
        return error(err, 400)
    address = data.get("address")
    if address and _bad_address(address):
        return error("address 不是有效的以太坊地址", 400)

    body, digest = build_job_payload(title, description)
    db.session.add(
        Payload(hash=digest, kind="job", body=body, submitter=(address or "").lower())
    )
    db.session.commit()
    return jsonify({"descriptionHash": digest})


@bp.post("/jobs/<int:job_id>/delivery/prepare")
def prepare_delivery(job_id: int):
    """提交成果前登记交付说明，返回要写进合约的 workHash。"""
    data = request.get_json(silent=True) or {}
    note, err = _read_text(data, "note", MAX_TEXT)
    if err:
        return error(err, 400)
    address = data.get("address")
    if not address or _bad_address(address):
        return error("需要提供接单方的有效地址 address", 400)

    try_sync(force=True)  # 先同步，保证用的是最新的链上状态
    job = db.session.get(Job, job_id)
    if job is None:
        return error("任务不存在", 404)
    if address.lower() != job.freelancer:
        return error("只有该任务的接单方可以登记交付说明", 403)
    if job.status != 1:
        return error("只有处于 Funded 状态的任务才能提交成果", 409)

    body, digest = build_delivery_payload(job_id, note)
    db.session.add(Payload(hash=digest, kind="delivery", body=body, submitter=address.lower()))
    db.session.commit()
    return jsonify({"workHash": digest})


# ---------------------------------------------------------------- 同步与查询
@bp.post("/sync")
def sync():
    client = chain()
    if client is None:
        return error("合约尚未配置", 503)
    try:
        result = sync_chain(client)
        current_app.extensions["marketplace_last_sync"] = time.monotonic()
        return jsonify(result)
    except ChainUnavailable as exc:
        return error(str(exc), 503)


@bp.get("/jobs")
def list_jobs():
    synced = try_sync()
    query = db.select(Job)

    for param in ("client", "freelancer", "participant"):
        value = request.args.get(param)
        if _bad_address(value):
            return error(f"{param} 不是有效的以太坊地址", 400)
    if request.args.get("client"):
        query = query.where(Job.client == request.args["client"].lower())
    if request.args.get("freelancer"):
        query = query.where(Job.freelancer == request.args["freelancer"].lower())
    if request.args.get("participant"):
        p = request.args["participant"].lower()
        query = query.where((Job.client == p) | (Job.freelancer == p))
    if request.args.get("status"):
        raw = request.args["status"].lower()
        status = int(raw) if raw.isdigit() else STATUS_BY_NAME.get(raw)
        if status is None:
            return error("status 无效", 400)
        query = query.where(Job.status == status)

    jobs = db.session.execute(query.order_by(Job.id.desc()).limit(200)).scalars().all()
    rp = _review_period()
    return jsonify({"synced": synced, "jobs": [job_to_dict(j, rp) for j in jobs]})


@bp.get("/jobs/<int:job_id>")
def get_job(job_id: int):
    synced = try_sync()
    job = db.session.get(Job, job_id)
    if job is None:
        return error("任务不存在", 404)
    events = db.session.execute(
        db.select(ChainEvent).where(ChainEvent.job_id == job_id).order_by(ChainEvent.block_number, ChainEvent.log_index)
    ).scalars()
    return jsonify(
        {
            "synced": synced,
            "job": job_to_dict(job, _review_period()),
            "events": [
                {
                    "name": e.name,
                    "args": json.loads(e.args),
                    "blockNumber": e.block_number,
                    "txHash": e.tx_hash,
                    "timestamp": e.timestamp,
                }
                for e in events
            ],
        }
    )


@bp.get("/reputation/<address>")
def reputation(address: str):
    if not Web3.is_address(address):
        return error("不是有效的以太坊地址", 400)
    client = chain()
    if client is None:
        return error("合约尚未配置", 503)
    try:
        stats = client.reputation(address)
    except ChainUnavailable as exc:
        return error(str(exc), 503)
    return jsonify({"address": Web3.to_checksum_address(address), **stats})


@bp.get("/roles/<address>")
def roles(address: str):
    """账号在合约里的角色。角色只存在链上，这里只是读出来，后端不能授予或撤销任何角色。"""
    if not Web3.is_address(address):
        return error("不是有效的以太坊地址", 400)
    client = chain()
    if client is None:
        return error("合约尚未配置", 503)
    try:
        info = client.roles(address)
    except ChainUnavailable as exc:
        return error(str(exc), 503)
    return jsonify(info)


@bp.get("/stats")
def stats():
    """平台整体指标，用于报告里的影响评估：任务数、成交额、争议率、平均完成时长。"""
    synced = try_sync()
    jobs = db.session.execute(db.select(Job)).scalars().all()
    by_status = {label: 0 for label in STATUS_LABELS.values() if label != "None"}
    total = completed_vol = 0
    for j in jobs:
        by_status[STATUS_LABELS.get(j.status, "Unknown")] = by_status.get(STATUS_LABELS.get(j.status, "Unknown"), 0) + 1
        total += int(j.amount_wei)
        if j.status == 3:
            completed_vol += int(j.amount_wei)

    released = db.session.execute(
        db.select(ChainEvent.job_id, ChainEvent.timestamp).where(ChainEvent.name == "PaymentReleased")
    ).all()
    durations = []
    for job_id, ts in released:
        job = db.session.get(Job, job_id)
        if job is not None and job.created_at is not None:
            durations.append(ts - job.created_at)

    disputed = by_status["Disputed"] + by_status["Resolved"]
    return jsonify(
        {
            "synced": synced,
            "totalJobs": len(jobs),
            "byStatus": by_status,
            "totalEscrowedEth": wei_to_eth(str(total)),
            "completedVolumeEth": wei_to_eth(str(completed_vol)),
            "disputeRate": round(disputed / len(jobs), 4) if jobs else 0,
            "avgSecondsToPayment": round(sum(durations) / len(durations)) if durations else None,
        }
    )
