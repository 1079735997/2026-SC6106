"""后端测试夹具：在独立端口（8546）启动真实的 Hardhat 本地链并部署合约。

不会碰你自己开的 8545 节点，也不会覆盖 static/contracts 里的部署文件
（部署产物写进临时目录）。每个测试结束后用 evm_revert 把链回滚到刚部署完的状态。
环境变量 HARDHAT_CONFIG 可指定另一个 hardhat 配置文件。
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path

import pytest
from web3 import Web3

ROOT = Path(__file__).resolve().parent.parent
PORT = 8546
RPC = f"http://127.0.0.1:{PORT}"


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _hardhat(*args, env=None):
    cmd = ["npx", "hardhat"]
    if os.environ.get("HARDHAT_CONFIG"):
        cmd += ["--config", os.environ["HARDHAT_CONFIG"]]
    return cmd + list(args)


class Chain:
    """测试里直接操作链的小工具（用 Hardhat 预置的已解锁账户发交易）。"""

    def __init__(self, deploy_dir: Path):
        self.w3 = Web3(Web3.HTTPProvider(RPC))
        self.accounts = self.w3.eth.accounts
        # #0 部署者/owner，#1 仲裁人（deploy.js 在本地网络的默认值），#2 发布方，#3 接单方，#4 路人
        self.owner, _, self.client, self.freelancer, self.stranger = self.accounts[:5]
        info = json.loads((deploy_dir / "EscrowMarketplace.localhost.json").read_text())
        reg = json.loads((deploy_dir / "ReputationRegistry.localhost.json").read_text())
        self.escrow = self.w3.eth.contract(address=info["address"], abi=info["abi"])
        self.registry = self.w3.eth.contract(address=reg["address"], abi=reg["abi"])
        self.deploy_dir = deploy_dir
        self._snapshot = self.w3.provider.make_request("evm_snapshot", [])["result"]

    @property
    def arbitrator(self):  # deploy.js 在本地网络用第 2 个账户做仲裁人
        return self.accounts[1]

    def send(self, fn, sender, value=0):
        tx = fn.transact({"from": sender, "value": value})
        return self.w3.eth.wait_for_transaction_receipt(tx)

    def increase_time(self, seconds: int):
        self.w3.provider.make_request("evm_increaseTime", [seconds])
        self.w3.provider.make_request("evm_mine", [])

    def revert_to_start(self):
        self.w3.provider.make_request("evm_revert", [self._snapshot])
        self._snapshot = self.w3.provider.make_request("evm_snapshot", [])["result"]


@pytest.fixture(scope="session")
def chain_session(tmp_path_factory):
    if shutil.which("npx") is None or not (ROOT / "node_modules" / "hardhat").exists():
        pytest.skip("需要先在项目根目录运行 npm install")
    if _port_open(PORT):
        pytest.fail(f"端口 {PORT} 已被占用，请先关闭占用它的程序")

    # 放进独立进程组：npx 会再启动一个 node 子进程，必须整组一起关闭，否则端口会一直被占着
    node = subprocess.Popen(
        _hardhat("node", "--port", str(PORT)),
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        for _ in range(120):
            if _port_open(PORT):
                break
            time.sleep(0.5)
        else:
            pytest.fail("Hardhat 节点启动超时")

        out_dir = tmp_path_factory.mktemp("deploy")
        # 测试用固定的本地账户分工，不能被你 .env 里为 Sepolia 填的值影响。
        # dotenv 不会覆盖已存在的变量，所以这里显式设成空串
        env = {
            **os.environ, "LOCAL_RPC_URL": RPC, "DEPLOY_OUT_DIR": str(out_dir),
            "ADMIN_ADDRESS": "", "ARBITRATOR_ADDRESS": "", "FEE_BPS": "",
        }
        done = subprocess.run(
            _hardhat("run", "scripts/deploy.js", "--network", "localhost"),
            cwd=ROOT, env=env, capture_output=True, text=True,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        yield Chain(out_dir)
    finally:
        try:
            os.killpg(node.pid, signal.SIGTERM)
            node.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(node.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.fixture()
def chain(chain_session):
    yield chain_session
    chain_session.revert_to_start()


def _database_uri(tmp_path):
    """默认每个测试用一个全新的 SQLite 文件。
    设置环境变量 TEST_DATABASE_URL（例如 postgresql://user@localhost/escrow_test）后改用该 PostgreSQL，
    每个测试开始前清空整个 public schema，用来验证云上用的数据库也能跑通。"""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_path / 'test.db'}"
    from sqlalchemy import create_engine, text

    url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    return url


@pytest.fixture()
def app(chain, tmp_path):
    from app import create_app

    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": _database_uri(tmp_path),
            "RPC_URL": RPC,
            "CONTRACT_NETWORK": "localhost",
            "CONTRACTS_DIR": str(chain.deploy_dir),
            "SYNC_MIN_INTERVAL": 0,  # 测试里每次读取都要看到最新的链上状态
        }
    )
    yield application
    if os.environ.get("TEST_DATABASE_URL"):  # 释放连接，下个测试才能清空 schema
        with application.app_context():
            from marketplace.models import db

            db.session.remove()
            db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()
