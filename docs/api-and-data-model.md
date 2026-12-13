# 后端 API 与数据模型

## 设计思路

- **链上是权威，数据库是缓存和补充。** 任务的资金、状态、双方地址都以合约为准。
- **链上只存哈希。** 任务描述和交付说明很长，放链上又贵又公开，所以链上只存 `keccak256(原文)`；
  原文存数据库，用同一个哈希做主键。任何人拿到原文都能重算哈希，核对内容没被改过。
- **后端不信任前端。** 前端不能直接告诉后端"任务创建成功了"。后端自己读合约事件（`JobCreated` 等），
  再用事件里的哈希去匹配之前登记的内容。所以伪造请求不会产生假任务。
- **后端只读链，不持有私钥。** 所有写操作都由用户在 MetaMask 里签名。

## 创建任务的时序

```mermaid
sequenceDiagram
    actor U as 发布方（MetaMask）
    participant B as 浏览器 escrow.js
    participant F as Flask /api
    participant D as 数据库
    participant C as EscrowMarketplace

    U->>B: 填写标题、描述、接单方、金额、截止时间
    B->>F: POST /api/jobs/prepare {title, description}
    F->>D: 保存 Payload（body, hash = keccak256(body)）
    F-->>B: descriptionHash
    B->>C: createJob(freelancer, descriptionHash, deadline) + ETH（用户签名）
    C-->>C: 锁定资金，发出 JobCreated 事件
    B->>F: POST /api/sync
    F->>C: 读取新事件、读取 getJob(id)
    F->>D: 写入 Job / ChainEvent；用 descriptionHash 回填标题和描述
    B->>F: GET /api/jobs
    F-->>B: 任务列表（含标题、描述、状态）
```

## 数据模型

```mermaid
erDiagram
    PAYLOADS {
        string hash PK "keccak256(body)，0x 开头"
        string kind "job 或 delivery"
        text body "被哈希的规范 JSON"
        string submitter
        int created_at
    }
    JOBS {
        int id PK "链上 jobId"
        string client
        string freelancer
        string amount_wei "十进制字符串"
        bigint deadline
        bigint submitted_at
        int status "1 Funded … 6 Refunded"
        string description_hash FK
        string work_hash FK
        string title "由 payload 回填"
        text description "由 payload 回填"
        text work_note "由 payload 回填"
        string tx_hash
        bigint created_at
    }
    CHAIN_EVENTS {
        int id PK
        int job_id
        string name
        text args "JSON，整数转字符串"
        bigint block_number
        int log_index
        string tx_hash
        bigint timestamp
    }
    SYNC_STATE {
        string key PK "last_block, last_block_hash"
        string value
    }
    PAYLOADS ||--o| JOBS : "description_hash"
    PAYLOADS ||--o| JOBS : "work_hash"
    JOBS ||--o{ CHAIN_EVENTS : "job_id"
```

- `CHAIN_EVENTS` 对 `(tx_hash, log_index)` 有唯一约束，所以重复同步不会产生重复记录。
- 金额一律用字符串保存和传输（1 ETH = 10^18 wei，超出 JavaScript 的安全整数范围）。
- 信誉不进数据库，直接读 `ReputationRegistry` 合约，数据不会和链上不一致。

## 同步机制（`marketplace/sync.py`）

- **增量**：记录 `last_block`，下次只读之后的区块；读日志时分段，节点限制范围时自动缩小步长。
- **幂等**：事件按 `(tx_hash, log_index)` 去重，任务以链上 `getJob` 的当前状态为准刷新。
- **自动检测链被重置**：同步前核对 `last_block` 的区块哈希，不一致（本地节点重启 / 回滚）就清空任务和事件缓存，从部署区块重新同步。
- **容忍公共节点的区块高度差**：公共 RPC（如 PublicNode）背后是多台机器，彼此可能差几个区块，某次读取可能漏掉最新事件或读到旧状态。所以每次同步会往回多读 30 个区块（`RESCAN_BLOCKS`，靠唯一约束去重），并且每次都以链上当前状态重读所有未结束的任务（Funded / Submitted / Disputed）和"有事件但还没有任务记录"的任务，之前读漏的内容会在下一次同步自动补上。对应测试：`test_sync_heals_after_lagging_public_node`、`test_open_job_status_is_refreshed_even_without_new_blocks`。
- **节点断开时降级**：查询接口仍返回数据库里已有的数据，并带 `"synced": false`。
- 触发时机：每次查询任务列表 / 详情 / 统计前，以及前端每笔交易确认后。
- **减少节点请求**：公共 RPC 每次请求约 0.4 秒，所以多项读取合并成一次批量请求（管理员 / 仲裁人名单、费率、角色、同步前的区块探测）；链 ID、合约是否已部署短暂缓存，放款等待期这个合约常量只查一次；读接口之间 3 秒内共用一次同步（`SYNC_MIN_INTERVAL`），而交易确认后的 `POST /api/sync` 总是强制同步。

## REST 接口

| 方法和路径 | 说明 |
|---|---|
| `GET /api/health` | 服务状态、合约是否配置、节点是否在线 |
| `GET /api/config` | 链 ID、合约地址和 ABI、管理员名单 `admins`、仲裁人名单 `arbitrators`、手续费、等待期；节点离线或合约未部署时有对应标记 |
| `POST /api/jobs/prepare` | 上链前登记任务描述 `{title, description, address?}`，返回 `descriptionHash` |
| `POST /api/jobs/<id>/delivery/prepare` | 提交成果前登记交付说明 `{note, address}`，返回 `workHash`；只有该任务的接单方、且任务处于 Funded 状态时允许 |
| `POST /api/sync` | 立即从链上同步一次，返回 `{latestBlock, newEvents, reset}` |
| `GET /api/jobs` | 任务列表（新的在前，最多 200 条）。可选参数：`client`、`freelancer`、`participant`（地址，大小写不敏感）、`status`（名称或数字） |
| `GET /api/jobs/<id>` | 单个任务及其事件历史 |
| `GET /api/roles/<address>` | 该账号在合约里的角色 `{isAdmin, isArbitrator}`，直接读链上；后端不能授予或撤销角色 |
| `GET /api/reputation/<address>` | 读取链上信誉：完成数、成交额、争议胜负 |
| `GET /api/stats` | 平台指标：任务数、各状态数量、总托管额、已放款金额、争议率、平均放款耗时 |

错误统一返回 `{"error": "..."}`：参数不合法 400、无权限 403、不存在 404、状态不允许 409、节点不可用 503。

`/api/stats` 里的指标（成交额、争议率、平均放款耗时）可以直接用在报告的"影响评估"一节。

## 前端安全

- 任务标题、描述、交付说明都是用户输入，页面只用 `textContent` 渲染，不会被当作 HTML 执行（浏览器测试里用 `<img onerror>` 验证过）。
- 钱包所在网络不对时，页面禁用发交易的按钮，并提供一键切换。
- 破坏性操作（确认放款、发起争议、仲裁）前有二次确认。

## 局限

- 没有用户登录：登记内容的接口靠"地址与任务一致"做基本校验，没有签名认证。
  影响是别人可以往数据库里塞登记内容（占空间），但无法伪造任务，也无法替换真正提交的内容（匹配靠哈希）。
  可扩展为"钱包签名登录"和接口限流。
- 任务描述存在后端数据库，是公开可读的，没有加密。
- 链下内容只在后端：数据库丢失后，链上状态仍在，但标题、描述、交付说明无法恢复。可扩展为 IPFS 存储。
- 同步是"请求时拉取"，没有后台常驻任务；访问量大时可改为定时任务或事件订阅。
- SQLite 适合本地和演示；云端多实例部署请换 PostgreSQL（设置 `DATABASE_URL`）。
