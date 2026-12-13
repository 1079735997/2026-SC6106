"""与区块链交互的薄封装：读取合约状态、读取事件。后端不持有任何私钥，只读。"""
import json
import time
from dataclasses import dataclass
from pathlib import Path

from eth_utils import event_abi_to_log_topic
from web3 import Web3
from web3._utils.events import get_event_data
from web3.exceptions import BlockNotFound, ContractLogicError, Web3Exception

# 需要同步的合约事件（角色变更 RoleGranted / RoleRevoked 不入库，名单直接读链上，永远是最新的）
EVENT_NAMES = [
    "JobCreated",
    "WorkSubmitted",
    "PaymentReleased",
    "JobRefunded",
    "DisputeRaised",
    "DisputeResolved",
    "FeeChanged",
    "FeesWithdrawn",
]


class ChainUnavailable(Exception):
    """节点连不上、或返回了 RPC 错误。"""


@dataclass
class ContractInfo:
    name: str
    address: str
    chain_id: int
    deploy_block: int
    abi: list


def load_contract_info(directory: str, name: str, network: str):
    """读取 scripts/deploy.js 导出的 <name>.<network>.json；文件不存在返回 None。"""
    path = Path(directory) / f"{name}.{network}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return ContractInfo(
        name=name,
        address=Web3.to_checksum_address(data["address"]),
        chain_id=int(data["chainId"]),
        deploy_block=int(data.get("deployBlock", 0)),
        abi=data["abi"],
    )


def hx(value) -> str:
    return "0x" + bytes(value).hex()


class ChainClient:
    def __init__(self, rpc_url: str, escrow: ContractInfo, registry: ContractInfo, log_chunk: int = 2000):
        self.rpc_url = rpc_url
        self.escrow_info = escrow
        self.registry_info = registry
        self.log_chunk = max(10, log_chunk)
        self.w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 15}))
        self.escrow = self.w3.eth.contract(address=escrow.address, abi=escrow.abi)
        self.registry = self.w3.eth.contract(address=registry.address, abi=registry.abi)
        event_abis = [a for a in escrow.abi if a.get("type") == "event" and a["name"] in EVENT_NAMES]
        self._events_by_topic = {bytes(event_abi_to_log_topic(a)): a for a in event_abis}
        self._cache: dict = {}  # 很少变化的值的缓存：键 -> (过期时间, 值)

    def _cached(self, key: str, ttl: float, fn, keep=lambda value: True):
        """短时间缓存。每次请求节点要几百毫秒，页面一次要查很多项，所以不变的东西不重复查。"""
        hit = self._cache.get(key)
        now = time.monotonic()
        if hit and hit[0] > now:
            return hit[1]
        value = fn()
        if keep(value):
            self._cache[key] = (now + ttl, value)
        return value

    def _batched(self, items):
        """items: [(构造批量请求的函数, 单独请求的函数)]。
        一次 HTTP 请求取回全部结果；节点不支持批量或批量失败时，退回逐个请求。"""
        try:
            with self.w3.batch_requests() as batch:
                for make, _ in items:
                    batch.add(make())
                return list(self._rpc(batch.execute))
        except Exception:
            return [self._rpc(run) for _, run in items]

    # ---- 基础 ----
    def _rpc(self, fn):
        try:
            return fn()
        except OSError as exc:  # requests 的连接错误都是 OSError 子类
            raise ChainUnavailable(f"无法连接节点 {self.rpc_url}: {exc}") from exc
        except Web3Exception as exc:
            raise ChainUnavailable(f"节点返回错误: {exc}") from exc

    def is_online(self) -> bool:
        try:
            self._rpc(lambda: self.w3.eth.block_number)
            return True
        except ChainUnavailable:
            return False

    def latest_block(self) -> int:
        return self._rpc(lambda: self.w3.eth.block_number)

    def chain_id(self) -> int:
        return self._cached("chain_id", 30, lambda: self._rpc(lambda: self.w3.eth.chain_id))

    def probe(self, last: int | None):
        """同步前的探测，一次请求同时取：最新区块（编号和哈希）、上次同步到的区块的当前哈希。
        返回 (最新编号, 最新哈希, last 区块现在的哈希；last 为空或该区块已不存在则为 None)。"""
        def block_or_none(n):
            try:
                return self.w3.eth.get_block(n)
            except BlockNotFound:
                return None

        items = [(lambda: self.w3.eth.get_block("latest"), lambda: self.w3.eth.get_block("latest"))]
        if last is not None:
            items.append((lambda: self.w3.eth.get_block(last), lambda: block_or_none(last)))
        res = self._batched(items)
        old = res[1] if last is not None else None
        return int(res[0]["number"]), hx(res[0]["hash"]), (hx(old["hash"]) if old else None)

    def block_hash(self, number: int) -> str:
        return hx(self._rpc(lambda: self.w3.eth.get_block(number))["hash"])

    def block_timestamp(self, number: int) -> int:
        return int(self._rpc(lambda: self.w3.eth.get_block(number))["timestamp"])

    def has_code(self) -> bool:
        return self._cached(
            "has_code", 30,
            lambda: len(self._rpc(lambda: self.w3.eth.get_code(self.escrow_info.address))) > 0,
            keep=bool,  # 只缓存"已部署"；没部署时每次都重新查
        )

    # ---- 合约读取 ----
    @staticmethod
    def _job_dict(t) -> dict:
        return {
            "client": t[0].lower(),
            "freelancer": t[1].lower(),
            "amount_wei": str(t[2]),
            "deadline": int(t[3]),
            "submitted_at": int(t[4]),
            "status": int(t[5]),
            "description_hash": hx(t[6]),
            "work_hash": hx(t[7]),
        }

    def get_job(self, job_id: int):
        """返回链上任务；不存在返回 None。"""
        try:
            t = self._rpc(lambda: self.escrow.functions.getJob(job_id).call())
        except ContractLogicError:
            return None
        return self._job_dict(t)

    def get_jobs(self, job_ids):
        """一次请求读取多个任务，返回 {id: 任务字典}；不存在的任务不在结果里。"""
        ids = list(job_ids)
        if not ids:
            return {}
        f = self.escrow.functions
        try:
            rows = self._batched([
                ((lambda i=i: f.getJob(i)), (lambda i=i: f.getJob(i).call())) for i in ids
            ])
        except ContractLogicError:  # 其中有不存在的任务：退回逐个读取
            return {i: j for i in ids if (j := self.get_job(i)) is not None}
        return {i: self._job_dict(t) for i, t in zip(ids, rows)}

    def roles(self, address: str) -> dict:
        """某个账号在合约里的角色（直接读链，登录后前端据此显示不同界面）。"""
        f = self.escrow.functions
        addr = Web3.to_checksum_address(address)
        # 角色编号是固定值：DEFAULT_ADMIN_ROLE 是 32 个零字节，ARBITRATOR_ROLE 是名字的 keccak 哈希，不用向链查询
        admin_role = b"\x00" * 32
        arb_role = bytes(Web3.keccak(text="ARBITRATOR_ROLE"))
        is_admin, is_arb = self._batched([
            (lambda: f.hasRole(admin_role, addr), lambda: f.hasRole(admin_role, addr).call()),
            (lambda: f.hasRole(arb_role, addr), lambda: f.hasRole(arb_role, addr).call()),
        ])
        return {"address": addr, "isAdmin": bool(is_admin), "isArbitrator": bool(is_arb)}

    def reputation(self, address: str) -> dict:
        t = self._rpc(lambda: self.registry.functions.getStats(Web3.to_checksum_address(address)).call())
        return {
            "completedJobs": int(t[0]),
            "disputesWon": int(t[1]),
            "disputesLost": int(t[2]),
            "totalVolumeWei": str(t[3]),
        }

    def review_period(self) -> int:
        """放款等待期是合约常量，查一次就不会再变。"""
        return self._cached("review_period", 10**9, lambda: int(self._rpc(lambda: self.escrow.functions.REVIEW_PERIOD().call())))

    def admin_info(self) -> dict:
        f = self.escrow.functions
        admins, arbitrators, fee_bps, fees = self._batched([
            (lambda: f.admins(), lambda: f.admins().call()),
            (lambda: f.arbitrators(), lambda: f.arbitrators().call()),
            (lambda: f.feeBps(), lambda: f.feeBps().call()),
            (lambda: f.accruedFees(), lambda: f.accruedFees().call()),
        ])
        return {
            "admins": list(admins),
            "arbitrators": list(arbitrators),
            "feeBps": int(fee_bps),
            "accruedFeesWei": str(fees),
            "reviewPeriod": self.review_period(),
        }

    # ---- 事件 ----
    def _fetch_range(self, start: int, end: int):
        logs = self._rpc(
            lambda: self.w3.eth.get_logs(
                {"address": self.escrow_info.address, "fromBlock": start, "toBlock": end}
            )
        )
        out = []
        for log in logs:
            abi = self._events_by_topic.get(bytes(log["topics"][0])) if log["topics"] else None
            if abi is None:
                continue
            ev = get_event_data(self.w3.codec, abi, log)
            out.append(
                {
                    "name": ev["event"],
                    "args": dict(ev["args"]),
                    "block": int(ev["blockNumber"]),
                    "log_index": int(ev["logIndex"]),
                    "tx_hash": hx(ev["transactionHash"]),
                }
            )
        return out

    def get_events(self, start: int, end: int):
        """分段读取 [start, end] 的事件；节点限制区块范围时自动缩小步长。"""
        events, step, a = [], self.log_chunk, start
        while a <= end:
            b = min(a + step - 1, end)
            try:
                events.extend(self._fetch_range(a, b))
            except ChainUnavailable:
                if step <= 10:
                    raise
                step = max(10, step // 2)
                continue
            a = b + 1
        events.sort(key=lambda e: (e["block"], e["log_index"]))
        return events
