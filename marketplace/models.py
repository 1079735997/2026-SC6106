"""数据库模型。

设计原则：链上数据是权威来源，数据库只做两件事：
  1. 保存链上放不下的内容（任务描述、交付说明）。链上只存它们的 keccak256 哈希，
     数据库用同一个哈希做主键，因此任何人都能重新计算哈希来核验内容没被篡改。
  2. 缓存从链上事件同步下来的任务状态和历史，方便前端快速查询和筛选。
"""
import time

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def now() -> int:
    return int(time.time())


class Payload(db.Model):
    """链下内容，用哈希寻址。kind = "job"（任务描述）或 "delivery"（交付说明）。"""

    __tablename__ = "payloads"

    hash = db.Column(db.String(66), primary_key=True)
    kind = db.Column(db.String(16), nullable=False)
    body = db.Column(db.Text, nullable=False)  # 被哈希的原始 JSON 字符串
    submitter = db.Column(db.String(42), nullable=False, default="")
    created_at = db.Column(db.Integer, nullable=False, default=now)


class Job(db.Model):
    """任务。主键就是链上的 jobId，只有在链上出现 JobCreated 事件后才会有记录。"""

    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    client = db.Column(db.String(42), nullable=False, index=True)
    freelancer = db.Column(db.String(42), nullable=False, index=True)
    amount_wei = db.Column(db.String(80), nullable=False)  # 十进制字符串，避免大整数精度问题
    deadline = db.Column(db.BigInteger, nullable=False)
    submitted_at = db.Column(db.BigInteger, nullable=False, default=0)
    status = db.Column(db.Integer, nullable=False, index=True)
    description_hash = db.Column(db.String(66), nullable=False)
    work_hash = db.Column(db.String(66), nullable=True)

    # 由 Payload 回填的链下内容
    title = db.Column(db.String(100), nullable=True)
    description = db.Column(db.Text, nullable=True)
    work_note = db.Column(db.Text, nullable=True)

    tx_hash = db.Column(db.String(66), nullable=True)
    created_at = db.Column(db.BigInteger, nullable=True)  # 区块时间戳
    updated_at = db.Column(db.Integer, nullable=False, default=now, onupdate=now)


class ChainEvent(db.Model):
    """从合约同步下来的事件，构成任务的操作历史。"""

    __tablename__ = "chain_events"
    __table_args__ = (db.UniqueConstraint("tx_hash", "log_index", name="uq_event_tx_log"),)

    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, nullable=True, index=True)
    name = db.Column(db.String(40), nullable=False, index=True)
    args = db.Column(db.Text, nullable=False)  # JSON，所有整数都转成字符串
    block_number = db.Column(db.BigInteger, nullable=False)
    log_index = db.Column(db.Integer, nullable=False)
    tx_hash = db.Column(db.String(66), nullable=False)
    timestamp = db.Column(db.BigInteger, nullable=False)


class SyncState(db.Model):
    """同步进度（last_block、last_block_hash），用来增量同步和检测链被重置。"""

    __tablename__ = "sync_state"

    key = db.Column(db.String(40), primary_key=True)
    value = db.Column(db.String(100), nullable=False)
