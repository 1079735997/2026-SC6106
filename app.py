# blockchain application

import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, render_template, request

from marketplace import init_marketplace


def create_app(test_config=None):
    app = Flask(__name__)

    if test_config is None:
        load_dotenv()

    db_url = os.environ.get("DATABASE_URL")
    if db_url:
        # 云平台给的连接串是 postgres:// 或 postgresql://；明确指定 psycopg2 驱动，
        # 不依赖 SQLAlchemy 的默认驱动（不同版本的默认值不一样）
        for prefix in ("postgres://", "postgresql://"):
            if db_url.startswith(prefix):
                db_url = "postgresql+psycopg2://" + db_url[len(prefix):]
                break
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=db_url or "sqlite:///" + str(Path(app.instance_path) / "escrow.db"),
        RPC_URL=os.environ.get("RPC_URL", "http://127.0.0.1:8545"),
        CONTRACT_NETWORK=os.environ.get("CONTRACT_NETWORK", "localhost"),
        CONTRACTS_DIR=os.environ.get("CONTRACTS_DIR") or os.path.join(app.static_folder, "contracts"),
        LOG_CHUNK_SIZE=int(os.environ.get("LOG_CHUNK_SIZE", "2000")),
        # 读接口之间的最短同步间隔（秒）。公共节点每次请求要几百毫秒，页面又会同时请求多个接口
        SYNC_MIN_INTERVAL=float(os.environ.get("SYNC_MIN_INTERVAL", "3")),
    )
    if test_config:
        app.config.update(test_config)

    init_marketplace(app)

    @app.route("/", methods=["GET", "POST"])
    def index():
        return (render_template("index.html"))

    @app.route("/main", methods=["GET", "POST"])
    def main():
        return (render_template("main.html"))

    @app.route("/transferMoney", methods=["GET", "POST"])
    def TransferMoney():
        return (render_template("TransferMoney.html"))

    @app.route("/storeMoney", methods=["GET", "POST"])
    def store_money():
        return render_template(
            "StoreMoney.html"
        )

    @app.route("/vote")
    def vote():
        return render_template(
            "Vote.html",
            contract_address=os.environ.get(
                "VOTE_CONTRACT_ADDRESS", "0x5d8c1bcb8048873a1e0747b07af982ee68fd84b4"
            ).strip(),
            chain_id=os.environ.get("VOTE_CHAIN_ID", "11155111").strip(),
        )

    @app.route("/escrow")
    def escrow_page():
        return render_template("Escrow.html")

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
