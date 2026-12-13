import json
import time

import pytest
from web3 import Web3

from marketplace.hashing import keccak_hex
from marketplace.models import Payload, db

ONE = Web3.to_wei(1, "ether")


# ------------------------------------------------------------------ 辅助
def prepare(client, title="Landing page", description="Build a one page site", address=None):
    body = {"title": title, "description": description}
    if address:
        body["address"] = address
    r = client.post("/api/jobs/prepare", json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["descriptionHash"]


def create_job(chain, client, desc_hash=None, days=7, value=ONE):
    if desc_hash is None:
        desc_hash = prepare(client, address=chain.client)
    deadline = chain.w3.eth.get_block("latest")["timestamp"] + days * 86400
    rc = chain.send(
        chain.escrow.functions.createJob(chain.freelancer, desc_hash, deadline), chain.client, value
    )
    assert rc["status"] == 1
    return chain.escrow.functions.jobCount().call(), deadline


def submit(chain, client, job_id, note="Here is the work"):
    r = client.post(
        f"/api/jobs/{job_id}/delivery/prepare", json={"note": note, "address": chain.freelancer}
    )
    assert r.status_code == 200, r.get_json()
    chain.send(chain.escrow.functions.submitWork(job_id, r.get_json()["workHash"]), chain.freelancer)


# ------------------------------------------------------------------ 配置与健康
def test_health_and_config(chain, client):
    assert client.get("/api/health").get_json() == {
        "status": "ok", "contractsConfigured": True, "chainOnline": True,
    }
    cfg = client.get("/api/config").get_json()
    assert cfg["chainId"] == 31337
    assert cfg["contractDeployed"] is True
    assert cfg["escrow"]["address"] == chain.escrow.address
    assert cfg["registry"]["address"] == chain.registry.address
    assert cfg["arbitrators"] == [chain.arbitrator]
    assert cfg["admins"] == [chain.owner]
    assert cfg["feeBps"] == 100
    assert cfg["reviewPeriod"] == 3 * 86400
    assert any(a.get("name") == "createJob" for a in cfg["escrow"]["abi"])


def test_roles_follow_the_chain(client, chain):
    """角色以链上为准：授予 / 撤销后，接口立即反映。"""
    def roles(addr):
        return client.get(f"/api/roles/{addr}").get_json()

    assert roles(chain.owner)["isAdmin"] is True and roles(chain.owner)["isArbitrator"] is False
    assert roles(chain.arbitrator)["isArbitrator"] is True and roles(chain.arbitrator)["isAdmin"] is False
    assert roles(chain.stranger) == {"address": chain.stranger, "isAdmin": False, "isArbitrator": False}

    arb_role = chain.escrow.functions.ARBITRATOR_ROLE().call()
    chain.send(chain.escrow.functions.grantRole(arb_role, chain.stranger), chain.owner)
    assert roles(chain.stranger)["isArbitrator"] is True
    assert client.get("/api/config").get_json()["arbitrators"] == [chain.arbitrator, chain.stranger]
    chain.send(chain.escrow.functions.revokeRole(arb_role, chain.arbitrator), chain.owner)
    assert roles(chain.arbitrator)["isArbitrator"] is False

    assert client.get("/api/roles/not-an-address").status_code == 400


def test_config_without_deployment(tmp_path):
    from app import create_app

    app = create_app(
        {"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'x.db'}", "CONTRACTS_DIR": str(tmp_path)}
    )
    c = app.test_client()
    assert c.get("/api/config").status_code == 503
    assert c.get("/api/health").get_json()["contractsConfigured"] is False
    assert c.get("/api/jobs").get_json() == {"synced": False, "jobs": []}


# ------------------------------------------------------------------ 链下内容登记
def test_prepare_returns_hash_of_stored_body(app, client):
    digest = prepare(client, title="Hello", description="World")
    with app.app_context():
        p = db.session.get(Payload, digest)
        assert p.kind == "job"
        assert keccak_hex(p.body) == digest  # 任何人都能重新计算并核验
        data = json.loads(p.body)
        assert data["title"] == "Hello" and data["description"] == "World" and data["nonce"]


def test_same_content_gets_different_hashes(client):
    assert prepare(client) != prepare(client)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"title": "", "description": "x"},
        {"title": "x", "description": "   "},
        {"title": "x" * 101, "description": "x"},
        {"title": "x", "description": "y" * 2001},
        {"title": 5, "description": "x"},
        {"title": "x", "description": "y", "address": "not-an-address"},
    ],
)
def test_prepare_validation(client, body):
    r = client.post("/api/jobs/prepare", json=body)
    assert r.status_code == 400
    assert "error" in r.get_json()


# ------------------------------------------------------------------ 完整流程
def test_full_lifecycle_is_synced(chain, client):
    job_id, deadline = create_job(chain, client)

    jobs = client.get("/api/jobs").get_json()
    assert jobs["synced"] is True
    j = jobs["jobs"][0]
    assert j["id"] == job_id
    assert j["title"] == "Landing page" and j["description"] == "Build a one page site"
    assert j["status"] == 1 and j["statusLabel"] == "Funded"
    assert j["amountEth"] == "1" and j["amountWei"] == str(ONE)
    assert j["client"] == chain.client and j["freelancer"] == chain.freelancer
    assert j["deadline"] == deadline and j["workNote"] is None

    submit(chain, client, job_id, note="Deployed at example.com")
    j = client.get(f"/api/jobs/{job_id}").get_json()["job"]
    assert j["statusLabel"] == "Submitted"
    assert j["workNote"] == "Deployed at example.com"
    assert j["claimableAt"] == j["submittedAt"] + 3 * 86400

    chain.send(chain.escrow.functions.approveWork(job_id), chain.client)
    detail = client.get(f"/api/jobs/{job_id}").get_json()
    assert detail["job"]["statusLabel"] == "Completed"
    assert [e["name"] for e in detail["events"]] == ["JobCreated", "WorkSubmitted", "PaymentReleased"]
    released = detail["events"][-1]["args"]
    assert released["payout"] == str(ONE * 99 // 100) and released["fee"] == str(ONE // 100)

    rep = client.get(f"/api/reputation/{chain.freelancer}").get_json()
    assert rep["completedJobs"] == 1 and rep["totalVolumeWei"] == str(ONE)

    stats = client.get("/api/stats").get_json()
    assert stats["totalJobs"] == 1 and stats["byStatus"]["Completed"] == 1
    assert stats["completedVolumeEth"] == "1" and stats["disputeRate"] == 0
    assert stats["avgSecondsToPayment"] is not None and stats["avgSecondsToPayment"] >= 0


def test_dispute_and_resolution(chain, client):
    job_id, _ = create_job(chain, client)
    submit(chain, client, job_id)
    chain.send(chain.escrow.functions.raiseDispute(job_id), chain.client)
    assert client.get(f"/api/jobs/{job_id}").get_json()["job"]["statusLabel"] == "Disputed"
    assert client.get("/api/jobs?status=disputed").get_json()["jobs"][0]["id"] == job_id

    chain.send(chain.escrow.functions.resolveDispute(job_id, False), chain.arbitrator)
    assert client.get(f"/api/jobs/{job_id}").get_json()["job"]["statusLabel"] == "Resolved"
    assert client.get(f"/api/reputation/{chain.client}").get_json()["disputesWon"] == 1
    assert client.get("/api/stats").get_json()["disputeRate"] == 1


def test_refund_after_deadline(chain, client):
    job_id, _ = create_job(chain, client, days=1)
    chain.increase_time(2 * 86400)
    chain.send(chain.escrow.functions.refundExpired(job_id), chain.client)
    assert client.get(f"/api/jobs/{job_id}").get_json()["job"]["statusLabel"] == "Refunded"


def test_job_without_registered_description(chain, client):
    """绕过前端直接调合约创建的任务：没有链下内容，接口不应报错。"""
    other_hash = keccak_hex("never uploaded")
    job_id, _ = create_job(chain, client, desc_hash=other_hash)
    j = client.get(f"/api/jobs/{job_id}").get_json()["job"]
    assert j["title"] is None and j["description"] is None and j["status"] == 1


def test_late_payload_is_linked_on_next_sync(app, chain, client):
    """先上链、后登记内容（极端情况）：下次同步时应能回填。"""
    h = keccak_hex("late-body")
    job_id, _ = create_job(chain, client, desc_hash=h)
    assert client.get(f"/api/jobs/{job_id}").get_json()["job"]["title"] is None
    body = json.dumps({"title": "Late", "description": "later", "nonce": "n"})
    with app.app_context():
        db.session.add(Payload(hash=h, kind="job", body=body, submitter=""))
        db.session.commit()
    assert client.post("/api/sync").status_code == 200
    assert client.get(f"/api/jobs/{job_id}").get_json()["job"]["title"] == "Late"


# ------------------------------------------------------------------ 交付说明登记的规则
def test_delivery_prepare_rules(chain, client):
    assert client.post("/api/jobs/99/delivery/prepare", json={"note": "x", "address": chain.freelancer}).status_code == 404
    job_id, _ = create_job(chain, client)
    url = f"/api/jobs/{job_id}/delivery/prepare"
    assert client.post(url, json={"note": "x"}).status_code == 400
    assert client.post(url, json={"note": "x", "address": "zzz"}).status_code == 400
    assert client.post(url, json={"note": "", "address": chain.freelancer}).status_code == 400
    assert client.post(url, json={"note": "x", "address": chain.stranger}).status_code == 403
    assert client.post(url, json={"note": "x", "address": chain.client}).status_code == 403
    submit(chain, client, job_id)
    assert client.post(url, json={"note": "again", "address": chain.freelancer}).status_code == 409


def test_spoofed_delivery_does_not_overwrite_real_one(chain, client):
    """别人用同一个任务号登记的内容，只会产生另一个哈希，不会覆盖真正提交的那份。"""
    job_id, _ = create_job(chain, client)
    url = f"/api/jobs/{job_id}/delivery/prepare"
    real = client.post(url, json={"note": "real work", "address": chain.freelancer}).get_json()["workHash"]
    client.post(url, json={"note": "fake", "address": chain.freelancer})
    chain.send(chain.escrow.functions.submitWork(job_id, real), chain.freelancer)
    assert client.get(f"/api/jobs/{job_id}").get_json()["job"]["workNote"] == "real work"


# ------------------------------------------------------------------ 筛选
def test_filters(chain, client):
    a, _ = create_job(chain, client)
    submit(chain, client, a)
    b, _ = create_job(chain, client)

    def ids(qs):
        r = client.get("/api/jobs" + qs)
        assert r.status_code == 200
        return [j["id"] for j in r.get_json()["jobs"]]

    assert ids("") == [b, a]  # 新的在前
    assert ids(f"?client={chain.client}") == [b, a]
    assert ids(f"?client={chain.client.lower()}") == [b, a]  # 大小写不敏感
    assert ids(f"?freelancer={chain.freelancer}") == [b, a]
    assert ids(f"?participant={chain.freelancer}") == [b, a]
    assert ids(f"?participant={chain.stranger}") == []
    assert ids("?status=submitted") == [a]
    assert ids("?status=1") == [b]
    assert client.get("/api/jobs?client=bad").status_code == 400
    assert client.get("/api/jobs?status=bogus").status_code == 400
    assert client.get("/api/jobs/12345").status_code == 404
    assert client.get("/api/reputation/bad").status_code == 400


# ------------------------------------------------------------------ 同步行为
def test_sync_is_incremental_and_idempotent(chain, client):
    assert client.post("/api/sync").get_json()["newEvents"] == 0  # 只有部署，没有任务事件
    create_job(chain, client)
    first = client.post("/api/sync").get_json()
    assert first["newEvents"] == 1 and first["reset"] is False
    again = client.post("/api/sync").get_json()
    assert again["newEvents"] == 0
    assert len(client.get("/api/jobs").get_json()["jobs"]) == 1


def test_chain_reset_is_detected(chain, client):
    """本地链重启 / 回滚后，旧缓存必须被清掉，不能显示已经不存在的任务。"""
    old_id, _ = create_job(chain, client)
    assert [j["id"] for j in client.get("/api/jobs").get_json()["jobs"]] == [old_id]

    chain.revert_to_start()  # 链回到刚部署完的状态，旧任务消失
    other = prepare(client, title="Different job")
    deadline = chain.w3.eth.get_block("latest")["timestamp"] + 86400
    chain.send(chain.escrow.functions.createJob(chain.stranger, other, deadline), chain.client, ONE // 2)

    r = client.post("/api/sync").get_json()
    assert r["reset"] is True
    jobs = client.get("/api/jobs").get_json()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["title"] == "Different job" and jobs[0]["amountEth"] == "0.5"


def test_chain_offline_serves_cached_data(chain, client, app):
    create_job(chain, client)
    assert client.get("/api/jobs").get_json()["synced"] is True

    # 把后端指向一个不存在的节点，模拟节点断开
    app.extensions["marketplace_chain"].w3.provider.endpoint_uri = "http://127.0.0.1:9"
    r = client.get("/api/jobs")
    assert r.status_code == 200
    body = r.get_json()
    assert body["synced"] is False and len(body["jobs"]) == 1
    assert client.post("/api/sync").status_code == 503
    assert client.get("/api/health").get_json()["chainOnline"] is False
    cfg = client.get("/api/config").get_json()
    assert cfg["rpcOnline"] is False
    assert client.get(f"/api/reputation/{chain.client}").status_code == 503


def test_pages_render(client):
    assert client.get("/escrow").status_code == 200
    for path in ("/", "/main", "/vote", "/storeMoney", "/transferMoney"):
        assert client.get(path).status_code == 200
