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
| #0 | 部署者 / 管理员（可提取手续费，可增减仲裁人） |
| #1 | 仲裁人（部署时授予） |
| #2 | 发布方 |
| #3 | 接单方 |

页面按**当前连接的账号**决定你是什么角色：在 MetaMask 里切换账号并刷新，顶部标签会变成 Admin / Arbitrator / User，
管理员会多出"Admin tools"面板（提取手续费、授予或撤销仲裁人），仲裁人在争议任务上会看到裁决按钮。
角色保存在合约里（`AccessControl`），页面只是读取，不是前端自己判断。

> 仲裁人不能裁决自己参与的任务；合约始终保留至少一名管理员和一名仲裁人。

> 每次重启 `hardhat node` 后，需要重新部署，并在 MetaMask 的 设置 → 高级 → "清除活动和 nonce 数据" 里重置账户，
> 否则会出现 nonce 错误。后端会自动检测到链被重置并清理旧缓存。

## 测试

```bash
# 合约测试（38 个）、覆盖率、gas 报告
npm test
npm run coverage
REPORT_GAS=true npm test

# 后端接口测试（会在 8546 端口自动启动并关闭一条独立的本地链，不影响你自己开的 8545）
pip install -r requirements-dev.txt
pytest

# 可选：浏览器端到端测试（真实页面 + 模拟钱包 + 真实链）
pip install playwright && playwright install chromium
pytest backend_tests/test_e2e_browser.py

# 可选：把后端接口测试跑在 PostgreSQL 上（需要先装好 psycopg2-binary 并有一个空数据库；会清空该库的 public schema！）
TEST_DATABASE_URL=postgresql://user:password@localhost/escrow_test pytest backend_tests/test_api.py
```

## 常用命令

```bash
flask --app app sync       # 手动从链上同步一次
flask --app app reset-db   # 清空任务/事件缓存（链下内容保留）
```

## 角色与权限（谁是管理员 / 仲裁人，怎么改）

角色保存在 `EscrowMarketplace` 合约里，对应的是**钱包地址**，不是服务器上的账号。页面只是读取链上结果。

| 角色 | 怎么确定 | 怎么修改 |
|---|---|---|
| 管理员 `DEFAULT_ADMIN_ROLE` | 部署时：部署者自动成为管理员；设置 `ADMIN_ADDRESS` 则部署完成后移交给该地址（`scripts/deploy.js`） | **现任管理员在页面 `/escrow` 的 "Admin tools → Admins" 里添加新管理员，再移除自己**（或直接调用 `grantRole` / `revokeRole`）。合约始终至少保留一名管理员 |
| 仲裁人 `ARBITRATOR_ROLE` | 部署时由 `ARBITRATOR_ADDRESS` 指定第一位 | **管理员在页面 `/escrow` 的 "Admin tools → Arbitrators" 里添加 / 移除**，或直接调用合约的 `grantRole` / `revokeRole`。合约始终至少保留一名仲裁人 |
| 发布方 / 接单方 | 不是角色，任何地址都可以，按任务区分 | — |

相关代码位置：

- 角色定义与权限检查：`contracts/EscrowMarketplace.sol`（`ARBITRATOR_ROLE`、构造函数、`resolveDispute`、`_revokeRole`）
- 部署时指定管理员 / 仲裁人：`scripts/deploy.js`、`.env`（`ADMIN_ADDRESS`、`ARBITRATOR_ADDRESS`）
- 页面里管理仲裁人：`static/escrow.js`（`loadRoles`、`changeArbitrator`）
- 查询某个地址的角色：`GET /api/roles/<address>`

管理员**不能**动用任何任务的托管资金，只能增减仲裁人、调整费率和提取已累计的手续费。

**想用管理员或仲裁人身份试用线上版本：** 把你的钱包地址发给当前管理员，由管理员授权；不要把私钥发给任何人。
本地试用不需要授权：按上面的账户分工表导入 Hardhat 的公开测试账户即可。

## 已部署的 Sepolia 合约

网络：Ethereum Sepolia 测试网（chainId `11155111`）。合约已经部署好，**使用和测试时不需要、也不应该重新部署**。

| 合约 | 地址 |
|---|---|
| EscrowMarketplace | [`0x3751d7B43D284C30cc9566C9F273D914A8EB3Dff`](https://sepolia.etherscan.io/address/0x3751d7B43D284C30cc9566C9F273D914A8EB3Dff) |
| ReputationRegistry | [`0x9b3D7F4d5437b1d6C466e213bc7B94E90C74fedc`](https://sepolia.etherscan.io/address/0x9b3D7F4d5437b1d6C466e213bc7B94E90C74fedc) |

- 部署交易：[EscrowMarketplace](https://sepolia.etherscan.io/tx/0x3cf7a259a938443197974be8ff1ec77046540e75620509f479fd1a70a4ad782f)、[ReputationRegistry](https://sepolia.etherscan.io/tx/0x4b0f9b765729d3099e85e8a1d01faf2dab1c3a5eb58700db592b07a2f981d0f4)。
- 部署文件（地址 + ABI）：`static/contracts/*.sepolia.json`，后端启动时读取。
- 管理员：`0x4a1576ec3d221D65E4645aec7D9929D7C29429f4`；初始仲裁人：`0xBE138BddB994F4768d09F8AFD23cA7a235110897`。当前的管理员和仲裁人以链上为准，页面登录后可以看到。
- **想以管理员或仲裁人身份体验？** 把你的钱包地址发给现任管理员，由管理员在页面的 Admin tools 里授权；也可以按上面的"本地运行"用 Hardhat 本地链，那里的账户 #0 是管理员、#1 是仲裁人，不需要任何授权。
- 作为普通用户（发布方 / 接单方）不需要授权：连接 MetaMask 切到 Sepolia，领一点测试 ETH 就能发布和接单。

## 部署（Sepolia 和云端）

**合约（只需做一次，已经做完）：**

1. 复制 `.env.example` 为 `.env`，填写 `SEPOLIA_RPC_URL`、`DEPLOYER_PRIVATE_KEY`（专用测试钱包，部署后它就是管理员）、`ARBITRATOR_ADDRESS`（第一位仲裁人；之后可在页面里再添加），可选 `ADMIN_ADDRESS`（把管理员移交给另一个账号，例如负责演示的同学）。
2. `npx hardhat run scripts/deploy.js --network sepolia`，会生成 `static/contracts/*.sepolia.json`，**这两个文件需要提交**。

**网站（Render）：** 仓库里的 `render.yaml` 是 Render Blueprint，在 Render 控制台选 New → Blueprint 并选中本仓库即可创建 Web 服务和 PostgreSQL；步骤、环境变量和注意事项见 [docs/TEAM_HANDOVER.md](docs/TEAM_HANDOVER.md) 第 4 节。要点：

- Python 版本由 `.python-version`（3.12）指定；Render 新服务默认 3.14，而 web3 7 不支持 3.14。
- 启动命令 `gunicorn app:app --workers 1 --threads 4`，保持单进程（同步用进程内的锁防止并发写入重复事件）。
- 环境变量：`CONTRACT_NETWORK=sepolia`、`RPC_URL=<Sepolia RPC>`、`DATABASE_URL`（Blueprint 自动绑定数据库；应用会自动改成 `postgresql+psycopg2://`）。**网站不需要任何私钥。**

## 已知局限

见 [docs/escrow-contracts.md](docs/escrow-contracts.md#已知局限写进报告的局限与风险一节) 和 [docs/api-and-data-model.md](docs/api-and-data-model.md#局限)。
