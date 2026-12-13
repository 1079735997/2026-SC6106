"""链下内容的规范化与哈希。

链上只存 keccak256(body)。body 是下面函数生成的规范 JSON 字符串，原文原样存进数据库，
所以任何人拿到 body 都可以自己算一遍哈希来验证。
nonce 保证相同标题和描述也会得到不同的哈希，并且在上链前别人猜不到哈希。
"""
import json
import secrets

from web3 import Web3


def canonical_json(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def keccak_hex(text: str) -> str:
    return "0x" + bytes(Web3.keccak(text=text)).hex()


def build_job_payload(title: str, description: str) -> tuple[str, str]:
    body = canonical_json({"title": title, "description": description, "nonce": secrets.token_hex(16)})
    return body, keccak_hex(body)


def build_delivery_payload(job_id: int, note: str) -> tuple[str, str]:
    body = canonical_json({"jobId": job_id, "note": note, "nonce": secrets.token_hex(16)})
    return body, keccak_hex(body)
