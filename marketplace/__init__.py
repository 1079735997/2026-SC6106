"""Escrow 市场的后端：数据库、链上同步、REST API。"""
import click
from flask import Flask

from .api import bp as api_bp
from .chain import ChainClient, ChainUnavailable, load_contract_info
from .models import db
from .sync import reset_chain_data, sync_chain


def init_marketplace(app: Flask) -> None:
    db.init_app(app)

    escrow = load_contract_info(app.config["CONTRACTS_DIR"], "EscrowMarketplace", app.config["CONTRACT_NETWORK"])
    registry = load_contract_info(app.config["CONTRACTS_DIR"], "ReputationRegistry", app.config["CONTRACT_NETWORK"])
    if escrow and registry:
        app.extensions["marketplace_chain"] = ChainClient(
            app.config["RPC_URL"], escrow, registry, app.config["LOG_CHUNK_SIZE"]
        )
    else:
        app.extensions["marketplace_chain"] = None
        app.logger.warning(
            "未找到合约部署文件（%s, network=%s）。请先运行 scripts/deploy.js。",
            app.config["CONTRACTS_DIR"],
            app.config["CONTRACT_NETWORK"],
        )

    with app.app_context():
        db.create_all()

    app.register_blueprint(api_bp)

    @app.cli.command("sync")
    def sync_command():
        """手动从链上同步一次。"""
        client = app.extensions["marketplace_chain"]
        if client is None:
            raise click.ClickException("合约尚未配置")
        try:
            click.echo(sync_chain(client))
        except ChainUnavailable as exc:
            raise click.ClickException(str(exc))

    @app.cli.command("reset-db")
    def reset_command():
        """清空任务和事件缓存（本地链重启后使用）。链下内容保留。"""
        reset_chain_data()
        click.echo("已清空任务、事件和同步进度。")
