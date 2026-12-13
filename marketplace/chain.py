"""与区块链交互的薄封装：读取合约状态、读取事件。后端不持有任何私钥，只读。"""
import json
from dataclasses import dataclass
from pathlib import Path

from eth_utils import event_abi_to_log_topic
from web3 import Web3
from web3._utils.events import get_event_data
from web3.exceptions import ContractLogicError, Web3Exception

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
        return self._rpc(lambda: self.w3.eth.chain_id)

    def block_hash(self, number: int) -> str:
        return hx(self._rpc(lambda: self.w3.eth.get_block(number))["hash"])

    def block_timestamp(self, number: int) -> int:
        return int(self._rpc(lambda: self.w3.eth.get_block(number))["timestamp"])

    def has_code(self) -> bool:
        return len(self._rpc(lambda: self.w3.eth.get_code(self.escrow_info.address))) > 0

    # ---- 合约读取 ----
    def get_job(self, job_id: int):
        """返回链上任务；不存在返回 None。"""
        try:
            t = self._rpc(lambda: self.escrow.functions.getJob(job_id).call())
        except ContractLogicError:
            return None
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

    def roles(self, address: str) -> dict:
        """某个账号在合约里的角色（直接读链，登录后前端据此显示不同界面）。"""
        f = self.escrow.functions
        addr = Web3.to_checksum_address(address)
        admin_role = self._rpc(lambda: f.DEFAULT_ADMIN_ROLE().call())
        arb_role = self._rpc(lambda: f.ARBITRATOR_ROLE().call())
        return {
            "address": addr,
            "isAdmin": bool(self._rpc(lambda: f.hasRole(admin_role, addr).call())),
            "isArbitrator": bool(self._rpc(lambda: f.hasRole(arb_role, addr).call())),
        }

    def reputation(self, address: str) -> dict:
        t = self._rpc(lambda: self.registry.functions.getStats(Web3.to_checksum_address(address)).call())
        return {
            "completedJobs": int(t[0]),
            "disputesWon": int(t[1]),
            "disputesLost": int(t[2]),
            "totalVolumeWei": str(t[3]),
        }

    def admin_info(self) -> dict:
        f = self.escrow.functions
        return {
            "admins": list(self._rpc(lambda: f.admins().call())),
            "arbitrators": list(self._rpc(lambda: f.arbitrators().call())),
            "feeBps": int(self._rpc(lambda: f.feeBps().call())),
            "accruedFeesWei": str(self._rpc(lambda: f.accruedFees().call())),
            "reviewPeriod": int(self._rpc(lambda: f.REVIEW_PERIOD().call())),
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
