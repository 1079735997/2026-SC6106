# SC6106 Escrow Marketplace

基于以太坊的托管（Escrow）交易市场：发布方把报酬锁进智能合约，接单方交付成果后放款；发布方失联、
接单方没交付、双方有争议时，合约都有对应的出口，资金不会被任何一方单方面扣住。

在课程示例（Flask + web3.js + Solidity）的基础上扩展而来。

## 架构

```
浏览器（Escrow.html + escrow.js + web3.js + MetaMask）
   │  ① 发交易                      ② 查询 / 登记链下内容
   ▼                                 ▼
区块链（Hardhat 本地链 / Sepolia）    Flask 后端 /api  ──►  数据库（SQLite / PostgreSQL）
   ▲  EscrowMarketplace                │
   │  ReputationRegistry               └─ 读取合约事件，增量同步进数据库
   └───────────────────────────────────────┘
```

- **合约**（`contracts/`）：`EscrowMarketplace`（托管、状态机、仲裁）、`ReputationRegistry`（信誉，只有 Escrow 能写入）。详见 [docs/escrow-contracts.md](docs/escrow-contracts.md)。
- **后端**（`app.py`、`marketplace/`）：Flask + SQLAlchemy + web3.py。链上是权威数据，后端只读链、不持有私钥；
  数据库保存链上放不下的任务描述和交付说明（链上只存哈希），并缓存同步下来的状态。详见 [docs/api-and-data-model.md](docs/api-and-data-model.md)。
- **前端**（`templates/Escrow.html`、`static/escrow.js`）：连接 MetaMask，发布 / 提交 / 确认 / 争议 / 仲裁 / 领取 / 退款，显示信誉和统计。

## 环境要求

- Node.js 20+（推荐 22）
- Python 3.10–3.13（web3.py 7 暂不支持 3.14）
- 浏览器装有 MetaMask

## 本地运行（WSL / Linux / macOS）

```bash
# 1. 安装依赖
npm install
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. 终端 A：启动本地链（保持运行）
npx hardhat node

# 3. 终端 B：部署合约（会把地址和 ABI 写到 static/contracts/）
npx hardhat run scripts/deploy.js --network localhost

# 4. 终端 B：启动网站
source .venv/bin/activate
flask --app app run
```

打开 <http://127.0.0.1:5000/escrow>。

### 配置 MetaMask

1. 添加网络：RPC `http://127.0.0.1:8545`，链 ID `31337`，符号 `ETH`（页面上点 "Switch network" 也会自动添加）。
2. 导入 Hardhat 终端里打印的测试账户私钥（这些私钥是公开的，**只能用于本地测试**）。

演示时的账户分工（部署脚本在本地网络的默认设置）：

| 账户 | 角色 |
|---|---|
| #0 | 部署者 / 合约 owner（可提取手续费） |
| #1 | 仲裁人 |
| #2 | 发布方 |
| #3 | 接单方 |

> 仲裁人不能是任务的当事人，所以不要用 #1 发布或接单。

> 每次重启 `hardhat node` 后，需要重新部署，并在 MetaMask 的 设置 → 高级 → "清除活动和 nonce 数据" 里重置账户，
> 否则会出现 nonce 错误。后端会自动检测到链被重置并清理旧缓存。

## 测试

```bash
# 合约测试（33 个）、覆盖率、gas 报告
npm test
npm run coverage
REPORT_GAS=true npm test

# 后端接口测试（会在 8546 端口自动启动并关闭一条独立的本地链，不影响你自己开的 8545）
pip install -r requirements-dev.txt
pytest

# 可选：浏览器端到端测试（真实页面 + 模拟钱包 + 真实链）
pip install playwright && playwright install chromium
pytest backend_tests/test_e2e_browser.py
```

## 常用命令

```bash
flask --app app sync       # 手动从链上同步一次
flask --app app reset-db   # 清空任务/事件缓存（链下内容保留）
```

## 部署到 Sepolia

1. 复制 `.env.example` 为 `.env`，填写 `SEPOLIA_RPC_URL`、`DEPLOYER_PRIVATE_KEY`（专用测试钱包）、`ARBITRATOR_ADDRESS`。
2. `npx hardhat run scripts/deploy.js --network sepolia`，会生成 `static/contracts/*.sepolia.json`，**这两个文件需要提交**。
3. 后端设置 `CONTRACT_NETWORK=sepolia`、`RPC_URL=<你的 Sepolia RPC>`；云端数据库设置 `DATABASE_URL`（PostgreSQL 需另装 `psycopg2-binary`）。
4. 用 gunicorn 启动：`gunicorn app:app`。

## 已知局限

见 [docs/escrow-contracts.md](docs/escrow-contracts.md#已知局限写进报告的局限与风险一节) 和 [docs/api-and-data-model.md](docs/api-and-data-model.md#局限)。
