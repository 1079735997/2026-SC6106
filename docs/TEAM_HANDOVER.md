# SC6106 Escrow Marketplace：小组交接与后续任务

更新日期：2026-12-13。写给接手的同学（下称"录制同学"：负责部署到 Render、完整测试与截图、录制 10 分钟演示视频）和其他还没分到活的同学。读完这一份就能开工，不需要翻聊天记录。

> 本文件在公开仓库里，**只写公开信息**：合约地址、钱包地址、交易哈希。任何私钥、助记词、带密钥的 RPC 地址都不会、也不能写进这里或提交到 GitHub。

## 1. 先看这四件事

1. **合约已经部署到 Sepolia，不要重新部署。** 再部署会得到一套新合约，已有的测试记录和管理员设置全部作废。网站只需要读已有合约。
2. **网站不需要任何私钥。** 后端只读链，所有交易都由用户在 MetaMask 里自己签名。Render 上只需要三个环境变量，见第 4 节，且都不是机密。
3. **你（录制同学）是合约的管理员**，管理员地址是 `0x4a1576ec3d221D65E4645aec7D9929D7C29429f4`，你用这个地址对应的 MetaMask 账号登录，页面会出现 **Admin** 标签和 Admin tools 面板。部署合约的账号已经放弃了管理员身份，其他人没有办法替你操作管理员功能。
4. **还没有部署到 Render。** 你要先部署，再用线上网址做完整测试和录视频。第 4 节是逐步操作。

## 2. 项目现状总表

状态：✅ 已完成　⬜ 未完成　🔶 部分完成。"负责人"一栏由小组自己填。

| 项目 | 状态 | 说明 | 负责人 |
|---|---|---|---|
| 两个智能合约（EscrowMarketplace + ReputationRegistry） | ✅ | 合约间调用：托管合约在放款 / 裁决时调用信誉合约 | |
| 合约测试 | ✅ | 38 个测试通过；EscrowMarketplace 语句覆盖 100%，分支约 93% | |
| 后端（Flask + SQLAlchemy + web3.py）和接口测试 | ✅ | 28 个接口测试；另有 7 个浏览器端到端测试；接口测试也在 PostgreSQL 16 上跑通 | |
| 前端页面 `/escrow`（MetaMask、角色、任务、管理面板） | ✅ | | |
| 部署到 Sepolia | ✅ | 见第 3 节 | |
| Sepolia 上实测：正常放款、超时退款、争议判接单方胜 | ✅ | 见第 3 节的交易证据；**报告用的截图还没整理** | 录制同学 |
| Sepolia 上实测：争议判发布方胜 | ⬜ | 合约测试覆盖了，但线上没跑过 | 录制同学 |
| Sepolia 上实测：管理员加仲裁人、提取手续费 | ⬜ | 页面已做好，线上没试过 | 录制同学 |
| `render.yaml`、PostgreSQL 兼容、Python 3.12 固定 | ✅ | 在本地 PostgreSQL 上验证过；**没有真正在 Render 上跑过** | |
| **部署到 Render（公网网址）** | ⬜ | 第 4 节 | 录制同学 |
| 完整测试截图（对应评分项） | ⬜ | 第 6 节有清单 | 录制同学 |
| 10 分钟演示视频 | ⬜ | 第 7 节有分镜和英文台词 | 录制同学 |
| 问题陈述与证据（含引用来源） | ⬜ | 评分占 15 分，需要查真实资料；**不要编造数据** | |
| 技术报告 10–15 页 | ⬜ | 要求：问题、利益相关方、证据、影响评估 | |
| 图：架构 / 合约交互 / 数据模型 / 流程 / UI | ⬜ | `docs/` 里已有文字说明，图还没画 | |
| 幻灯片 | ⬜ | | |
| 用户手册 | ⬜ | | |
| 个人贡献报告（每人一份） | ⬜ | 贡献历史看 GitHub 提交记录，所以大家都要用自己的账号提交 | 每人 |
| 把代码推送到 GitHub 团队仓库 | ✅ | 已推送到 [`1079735997/2026-SC6106`](https://github.com/1079735997/2026-SC6106) 的 `feature/escrow` 分支，尚未合并进 `main` | catjlx |
| （可选）Etherscan 源码验证 | ⬜ | 验证后 Etherscan 能直接显示函数名；需要 Etherscan API Key | |

## 3. 公开信息

### 3.1 合约

网络：Ethereum Sepolia，chainId `11155111`。Gas 币是 Sepolia ETH（测试币，没有价值）。

| 合约 | 地址 | 部署交易 |
|---|---|---|
| EscrowMarketplace | [`0x3751d7B43D284C30cc9566C9F273D914A8EB3Dff`](https://sepolia.etherscan.io/address/0x3751d7B43D284C30cc9566C9F273D914A8EB3Dff) | [`0x3cf7a259…2a782f`](https://sepolia.etherscan.io/tx/0x3cf7a259a938443197974be8ff1ec77046540e75620509f479fd1a70a4ad782f) |
| ReputationRegistry | [`0x9b3D7F4d5437b1d6C466e213bc7B94E90C74fedc`](https://sepolia.etherscan.io/address/0x9b3D7F4d5437b1d6C466e213bc7B94E90C74fedc) | [`0x4b0f9b76…d0f4`](https://sepolia.etherscan.io/tx/0x4b0f9b765729d3099e85e8a1d01faf2dab1c3a5eb58700db592b07a2f981d0f4) |

手续费率 1%（`feeBps = 100`，合约上限 5%）；客户沉默时接单方可在提交后 3 天自行领取报酬。地址和 ABI 保存在 `static/contracts/*.sepolia.json`，后端启动时读取，已经提交到仓库。

### 3.2 角色和账号

| 角色 | 地址 | 说明 |
|---|---|---|
| 管理员 `DEFAULT_ADMIN_ROLE` | `0x4a1576ec3d221D65E4645aec7D9929D7C29429f4` | **录制同学的账号**。可以加 / 移除管理员和仲裁人、调手续费、提取手续费。**不能动已锁定的托管资金**。合约始终至少保留 1 名管理员和 1 名仲裁人 |
| 仲裁人 `ARBITRATOR_ROLE` | `0xBE138BddB994F4768d09F8AFD23cA7a235110897` | 部署时设置的第一位仲裁人，私钥在 catjlx 手里。你可以在页面里再加自己的仲裁人账号，见第 5 节 |
| 发布方 / 接单方 | 任意地址 | 每个任务各自指定，不需要授权 |

catjlx 在 Sepolia 上用过的测试账号（地址是公开的，私钥不会交接）：`0x17b7ad188a354e0Ad295cf309761Cf65f81E9CaC`（Landlord）、`0x6921F5A345D17cCDa5BC5Dce27526b5F4690f4f7`（Tenant）、`0xBE138BddB994F4768d09F8AFD23cA7a235110897`（Arbiter）。**你不能也不需要用这些账号，自己建账号即可**，见第 5 节。

### 3.3 已有的链上测试记录（可作为报告证据）

已在 Sepolia 上完成的场景，由 catjlx 用上面三个账号执行，页面显示结果均与预期一致。交易哈希请从 [合约的 Etherscan 页面 → Transactions 标签](https://sepolia.etherscan.io/address/0x3751d7B43D284C30cc9566C9F273D914A8EB3Dff) 和 Events 里查，并填进下表：

| 场景 | 任务 | 结果 | 交易哈希（待填） |
|---|---|---|---|
| A 正常流程 | #1，0.001 ETH | Completed，接单方收到 0.00099 ETH，手续费 0.00001 ETH | 创建 / 提交 / 放款 |
| B 超时退款 | #2，0.0001 ETH | Refunded，全额退回发布方，没有手续费 | 创建 / 退款 |
| C 争议，判接单方胜 | #3，0.001 ETH | Resolved，接单方信誉 Disputes won = 1 | 创建 / 提交 / 发起争议 / 裁决 |
| D 争议，判发布方胜 | — | **没跑过** | |

> **注意：** 任务 #1–#3 的标题和说明保存在 catjlx 本机的数据库里（链上只存哈希）。Render 上是全新的数据库，这三个任务会显示 `(description not available)`，这是正常的。录视频时请**新建任务**演示；#1–#3 只作为链上证据和统计数据。

## 4. 部署到 Render（录制同学先做这一步）

### 4.0 拉代码（用来跑本地测试和提交；只部署 Render 的话可以跳过）

```bash
git clone https://github.com/1079735997/2026-SC6106.git -b feature/escrow
cd 2026-SC6106
git config user.name  "你的名字"
git config user.email "你的 GitHub 邮箱"   # 必须是添加到你 GitHub 账号里的邮箱，提交才会算作你的贡献
```

- 想推送代码，需要先被仓库所有者加为协作者（仓库 Settings → Collaborators）。推送时密码一栏填 GitHub 的 **Personal Access Token**（勾选 `repo`），不能填登录密码。
- 先在自己的分支上改，再开 Pull Request，不要直接推 `main`。提交前看 `git status --short`，**不应出现 `.env`**。

### 4.1 前提

- 代码已经在 GitHub：仓库 `https://github.com/1079735997/2026-SC6106`，分支 `feature/escrow`（合并进 `main` 之前部署时选这个分支；合并后改选 `main`）。
- Render 要能读到这个仓库：如果仓库是公开的，创建 Blueprint 时可以选 **Public Git Repository** 直接粘贴上面的地址，不需要授权；找不到这个选项，或仓库是私有的，就在 Render 里连接 GitHub 并授权该仓库。
- 仓库里已经有：`render.yaml`（Blueprint）、`.python-version`（3.12）、`requirements.txt`（含 `gunicorn`、`psycopg2-binary`）、`static/contracts/*.sepolia.json`。你不需要改任何文件。

### 4.2 操作步骤

1. 注册 / 登录 [Render](https://dashboard.render.com)，在 Account Settings 里连接 GitHub，并授权访问本仓库。
2. 控制台点 **New → Blueprint**，选中本仓库（或粘贴公开仓库地址）和分支（`feature/escrow`，合并后用 `main`）。
3. Render 读取 `render.yaml`，会列出一个 Web 服务 `escrow-marketplace` 和一个数据库 `escrow-db`，确认后点 **Apply / Deploy**。
4. 等构建完成（几分钟）。服务页面顶部会显示公网网址，形如 `https://escrow-marketplace-xxxx.onrender.com`。
5. 验证，依次打开（把网址换成你自己的）：
   - `<网址>/api/health`：应返回 `"chainOnline": true` 和 `"contractsConfigured": true`。
   - `<网址>/api/config`：应显示网络 `sepolia`、两个合约地址和 `admins` / `arbitrators` 列表（管理员应是 `0x4a15…29f4`）。
   - `<网址>/escrow`：页面能打开，Marketplace overview 显示 3 个任务（#1–#3 的统计），不报红。
6. 把公网网址告诉全组，更新 README 和报告里的"公网网址"。

### 4.3 这份配置做了什么

| 设置 | 值 | 原因 |
|---|---|---|
| Python 版本 | 3.12（`.python-version`） | Render 新服务默认用 3.14，而 web3 7 不支持 3.14，会装不上 |
| 启动命令 | `gunicorn app:app --workers 1 --threads 4 --timeout 60` | 保持单进程：同步代码用进程内的锁避免并发写入重复事件 |
| `CONTRACT_NETWORK` | `sepolia` | 读取 `static/contracts/*.sepolia.json` |
| `RPC_URL` | `https://ethereum-sepolia-rpc.publicnode.com` | 公共节点，不需要注册，也不是机密 |
| `DATABASE_URL` | 自动绑定 `escrow-db` | 应用会自动转成 `postgresql+psycopg2://` |
| 健康检查 | `/api/health` | 节点连不上时也返回 200，页面仍可打开 |

### 4.4 注意

- **免费 Web 服务 15 分钟没人访问就休眠**，下次访问要等约 1 分钟唤醒。录视频和老师验收前先打开一次网页。
- **免费数据库创建 30 天后过期**，过期后有 14 天宽限期，之后会被删除。数据库里只有从链上同步来的缓存（可以重新同步）和链下的任务描述，**链上数据不受影响**。临近提交前检查一下有效期。
- 公共节点偶尔慢或限流。如果页面经常报节点错误，换成自己的 Infura / Alchemy 地址：在 Render 服务的 Environment 里改 `RPC_URL`（带密钥的地址只能放在这里，不要写进仓库）。
- 如果启动失败，先看服务的 **Logs**。常见原因：Python 版本不是 3.12；`DATABASE_URL` 没有绑定上；仓库里没有 `static/contracts/*.sepolia.json`。
- 这套 Render 配置**还没有真正跑过**，我们只在本地 PostgreSQL 16 和 gunicorn 上验证过。如果遇到问题，把 Logs 的报错发给小组。

## 5. 准备测试账号

只用你自己建的账号，**不要向任何人索要或分享私钥和助记词**。

1. 在 Chrome 里为这次演示建一个**专用的浏览器用户**（Chrome 右上角头像 → 添加），只装 MetaMask，保持界面干净。录屏时别人看不到你的其他标签页和书签。
2. 在 MetaMask 里准备 **4 个账号**，名字建议如下，并全部切到 Sepolia 网络：

   | 账号 | 作用 | 来源 |
   |---|---|---|
   | `Admin` | 管理员 | 你已经提供给我们的那个账号，地址 `0x4a15…29f4`。**不是新建的，用原来的** |
   | `Arbiter-Demo` | 演示用的仲裁人 | 新建，然后用 Admin 授权（第 6 节 T1） |
   | `Client` | 发布方 | 新建 |
   | `Freelancer` | 接单方 | 新建 |

3. **给账号充测试币：** 每个账号建议至少 **0.02 Sepolia ETH**（一次完整演示的本金约 0.003 ETH，其余是手续费）。可以先领到一个账号，再用 MetaMask 的 Send 转给其他账号。常用水龙头：[Google Cloud Sepolia 水龙头](https://cloud.google.com/application/web3/faucet/ethereum/sepolia)；领取资格以页面要求为准，领不到也可以用 PoW 类水龙头，或让同学转一点。**水龙头网站不会要求你输入私钥或助记词，要求输入的一律不要用。**
4. 打开 Render 网址 `/escrow`，对每个账号点一次 **Connect MetaMask**，在 MetaMask 弹窗里用 **Edit accounts** 把 4 个账号都授权给这个网站。**只有被授权的账号，网站才能看到，切换账号后页面才会跟着变。**
5. 地址请写在记事本里备用：创建任务时要填接单方的完整地址。

## 6. 完整测试链路与截图清单

目标：用线上网址在 Sepolia 上跑完所有业务场景，每一步留证据。**截图的同时记下每笔交易的哈希**（MetaMask 的 Activity → 点交易 → View on block explorer，复制网址）。截图建议整屏，并包含浏览器地址栏和页面时间，方便说明来源。

### 通用操作规则

- 每次在 MetaMask 点确认后，**先等页面里的卡片状态变化**，再切换账号。等十几秒没变，点页面上的 **Refresh**。
- **不要重复点同一个按钮。** 重复点会再弹出一个会失败的请求，MetaMask 会提示 "This transaction is likely to fail"，点 **Cancel/Reject**，不要确认。
- 交易结果提示条出现在**页面最上方**，页面滚动到下面时容易看不到。
- 本机时间：页面显示的是浏览器本地时间，交易在 Etherscan 上是 UTC，两者差 8 小时（新加坡）。

### T0 环境与健康检查

| 编号 | 做什么 | 截图 / 证据 | 对应评分项 |
|---|---|---|---|
| S01 | Render 控制台，服务状态为 Live | 截图：服务页面 | 云部署 5 分 |
| S02 | 浏览器打开 `<网址>/api/health` 和 `/api/config` | 两张截图 | 云部署、区块链集成 |
| S03 | `/escrow` 页面首页（未连接钱包） | 截图 | 前端 / UX |
| S04 | Etherscan：两个合约地址页面 | 两张截图（显示合约创建信息） | 区块链集成 |

### T1 管理员功能

用 `Admin` 账号登录。

| 编号 | 做什么 | 预期 | 截图 |
|---|---|---|---|
| S05 | Connect MetaMask | 右上角显示 **Admin** 标签，页面出现 **Admin tools** 面板 | 整页 |
| S06 | 在 Arbitrators 输入框填 `Arbiter-Demo` 的地址，点 **Add**，在 MetaMask 确认 | 仲裁人列表出现新地址 | 交易确认前的 MetaMask 弹窗；列表更新后的面板 |
| S07 | 切到 `Arbiter-Demo` 账号 | 右上角显示 **Arbitrator** 标签，没有 Admin tools 面板 | 整页 |
| S08 | 在 Etherscan 查这笔交易的 Logs | 能看到 `RoleGranted` 事件 | 交易页面 |

### T2 场景 A：正常流程（Completed）

| 编号 | 账号 | 做什么 | 预期 | 截图 |
|---|---|---|---|---|
| S09 | Client | **Post a job**：Title `Design a logo`，Description 写具体内容，Freelancer 填 `Freelancer` 的地址，Payment `0.001`，Deadline 默认。点 **Lock funds & create job**，确认交易 | 卡片出现，状态 **Funded**，Client 余额减少约 0.001 ETH + 手续费 | 提交前的表单；MetaMask 确认弹窗；Funded 卡片 |
| S10 | Freelancer | 在卡片的输入框里写交付说明，点 **Submit work**，确认 | 状态 **Submitted** | 卡片 |
| S11 | Client | 点 **Approve & release payment**，确认 | 状态 **Completed**；Freelancer 收到 0.00099 ETH；1% 手续费（0.00001 ETH）留在合约里 | 卡片（点 **History** 展开事件）；两个账号 MetaMask 余额 |
| S12 | 两个账号 | 看 **My reputation** | 两个账号 Completed jobs 各 +1，Volume 各 +0.001 | 各一张 |
| S13 | — | Etherscan 上三笔交易的详情页 | 每笔都是 Success | 每笔一张，并填进第 3.3 节的表 |

### T3 场景 B：超时退款（Refunded）

关键：**创建任务时把 Deadline 设成大约 3 分钟之后**，不要用默认的 7 天，否则要等一周。时间用页面里的日期时间选择器设置。

| 编号 | 账号 | 做什么 | 预期 | 截图 |
|---|---|---|---|---|
| S14 | Client | 创建任务（Payment `0.0001`，Deadline 约 3 分钟后） | **Funded** | 卡片 |
| S15 | Client | 在截止时间前观察卡片 | **Refund (deadline passed)** 按钮是灰色的，旁边提示 `Available after …` | 卡片（这张是重点，说明合约有时间保护） |
| S16 | Client | 过了截止时间，点 **Refund**，确认 | 按钮变蓝可点；确认后状态 **Refunded** | 卡片；Client 余额恢复（减去一点手续费） |
| S17 | — | Etherscan 上退款交易 | Success；Logs 里有 `JobRefunded`；**没有手续费**（退款不收费） | 交易页面 |

### T4 场景 C：争议，仲裁人判接单方胜

| 编号 | 账号 | 做什么 | 预期 | 截图 |
|---|---|---|---|---|
| S18 | Client | 创建任务，Payment `0.001`，Title `Dispute test` | **Funded** | 卡片 |
| S19 | Freelancer | 提交成果 | **Submitted** | 卡片 |
| S20 | Client | 点 **Raise dispute**，确认 | **Disputed** | 卡片 |
| S21 | Arbiter-Demo | 点 **Disputes** 过滤，找到该任务，卡片上有 **Action needed**。点 **Rule for freelancer (pay out)**，确认 | **Resolved**；Freelancer 收到 0.00099 ETH，手续费 0.00001 ETH 留在合约 | 带 Action needed 的卡片；裁决后的卡片和 **History** |
| S22 | 两个账号 | **My reputation** | Freelancer：Disputes won +1；Client：Disputes lost +1 | 各一张 |

### T5 场景 D：争议，仲裁人判发布方胜（**线上没跑过，这次要补**）

步骤同 T4，创建 `Dispute test 2`，Payment `0.001`。最后一步由 `Arbiter-Demo` 点 **Rule for client (refund)**。

| 编号 | 预期 | 截图 |
|---|---|---|
| S23 | **Resolved**；Client **全额收回 0.001 ETH，不扣手续费**；History 里 `DisputeResolved` 的 fee 为 0 | 裁决后的卡片和 History |
| S24 | Client：Disputes won +1；Freelancer：Disputes lost +1 | 各一张 |

### T6 权限和异常检查（体现合约安全，对应评分项"合约设计与安全"）

| 编号 | 做什么 | 预期 | 截图 |
|---|---|---|---|
| S25 | 用与该任务无关的账号（比如 `Arbiter-Demo`）查看一个 Funded 任务 | 卡片上没有操作按钮（只有该任务的发布方 / 接单方才有对应操作） | 卡片 |
| S26 | 用 Client 账号打开一个 **Disputed** 的任务 | 没有 **Rule…** 按钮（只有仲裁人能裁决） | 卡片 |
| S27 | 用 Admin 账号查看任何 Funded 任务 | 管理员也没有动资金的按钮 | 卡片 |
| S28 | `Admin` 账号 → Admin tools → Admins 列表（只有 1 名管理员时） | 这名管理员的移除按钮是禁用的，鼠标悬停提示 `At least one admin must remain` | 面板 |
| S29 | MetaMask 切到别的网络（比如 Ethereum Mainnet），刷新页面 | 页面顶部出现网络提示和 **Switch network** 按钮，发布按钮不可用 | 整页 |

> 提示：S25–S29 都是在网页里**看**，不需要发交易，不花 gas。合约本身的拒绝逻辑（非仲裁人调用、重复裁决等）由 38 个合约测试覆盖，见 T8。

### T7 管理员提取手续费

| 编号 | 做什么 | 预期 | 截图 |
|---|---|---|---|
| S30 | `Admin` 账号 → Admin tools，看累计手续费 | 目前已累计 0.00002 ETH（任务 #1 和 #3 各 0.00001）；本次再跑完场景 A 和 C（各 0.00001），约 0.00004 ETH。场景 B（退款）和 D（判发布方胜）不收手续费 | 面板（提取前） |
| S31 | 点 **Withdraw fees**，确认 | 手续费转到 Admin 账号，面板上的累计变为 0 | 面板（提取后）；MetaMask 余额 |
| S32 | Etherscan 上这笔交易 | Success；Logs 里有 `FeesWithdrawn` | 交易页面 |

### T8 自动化测试证据（在本机终端，不需要钱包）

需要先在本机装好环境，步骤见 README"本地运行"。

| 编号 | 命令 | 预期 | 截图 |
|---|---|---|---|
| S33 | `npm test` | **38 passing** | 终端 |
| S34 | `npm run coverage` | EscrowMarketplace 语句 100%、分支约 93% | 终端覆盖率表 |
| S35 | `REPORT_GAS=true npm test` | Gas 报告表 | 终端 |
| S36 | `pytest`（需要先 `pip install -r requirements-dev.txt`） | 28 个接口测试通过；装了 Playwright 时再加 7 个浏览器测试 | 终端 |

### T9 影响评估数据

| 编号 | 做什么 | 截图 |
|---|---|---|
| S37 | 页面 **Marketplace overview**：任务数、托管总额、已放款、争议率、平均放款耗时 | 整个面板 |
| S38 | 浏览器打开 `<网址>/api/stats`（原始 JSON） | 截图，报告里引用这些数字，并说明数据来自链上事件 |
| S39 | **所有测试做完后再截一次** S37 / S38，因为数字会变 | |

## 7. 视频录制（10 分钟）和英文台词

### 7.1 录制安排

- **总时长不超过 10 分钟**，建议成片 9:30–9:50。分镜里时间是目标，不是硬性要求。
- 录屏：Windows 自带 Xbox Game Bar（`Win+G`）或 [OBS Studio](https://obsproject.com)。分辨率 1080p，浏览器缩放 100%–110%，字要大。MetaMask 弹窗在浏览器右上角，录屏范围要包含它。
- **Sepolia 一笔交易约需 15–30 秒**，演示时不要干等。做法：**先录画面，后期把等待剪掉**；或者在等待时直接讲解下一步。
- **提前准备，减少现场等待：**
  - 退款场景（第 6 段）需要一个 Deadline 已过期的 Funded 任务：在录到第 5 段之前 3–5 分钟就**先创建好**，Deadline 设成几分钟后。
  - 争议场景的两个任务（判接单方胜、判发布方胜）可以提前建到"Submitted"，录制时从"发起争议"开始。
  - 所有账号提前充好币，提前对 `/escrow` 点过 Connect 并授权。
- 先**完整彩排一遍**，再正式录。解说可以分开录音再合成，也可以边操作边说。
- **画面里不要出现**：助记词、私钥、其他标签页、MetaMask 的"备份助记词"页面、个人邮箱。
- 不确定的数字（评分 / 研究数据）不要在视频里随口说。第 1 段只讲问题本身，具体数据由负责报告的同学补充，并写明来源。

### 7.2 分镜与英文台词

以下台词是英文，读起来大约 9 分 30 秒（每分钟约 130 个词）。`[ ]` 是画面和操作提示，**不念**。`<TEAM NAME>` 和成员名字请自行替换。

---

**1. Problem and idea（0:00–0:50）** `[画面：标题幻灯片，接着是一张"信任问题"示意图]`

> Hello, we are `<TEAM NAME>`, and this is our SC6106 project: a blockchain escrow marketplace for freelance work.
>
> When a client and a freelancer don't know each other, someone has to trust first. If the client pays upfront, the freelancer might never deliver. If the freelancer delivers first, the client might never pay. Centralised platforms solve this with escrow, but they hold the money themselves, they decide disputes behind closed doors, and they charge for it.
>
> Our application moves that escrow into a smart contract. The rules are public, the funds cannot be taken by either side or by us, and every step can be checked on Etherscan.

**2. Architecture（0:50–1:50）** `[画面：架构图；再切到合约交互图]`

> The system has four layers. The browser talks to MetaMask through web3.js, and every action that changes state is a transaction signed by the user.
>
> Two smart contracts run on the Sepolia test network. EscrowMarketplace holds the funds and the job state machine. ReputationRegistry records each user's completed jobs and dispute results. The two contracts interact: when a job is paid out or a dispute is resolved, the escrow contract calls the registry to update both users' reputation.
>
> A Flask backend reads the chain. It never holds a private key. It indexes contract events into a PostgreSQL database so the page loads quickly. Job descriptions and delivery notes are stored off-chain, and only their hash goes on-chain, so the content cannot be silently changed. The chain is always the source of truth. The application is deployed publicly on Render.

**3. Contract design and security（1:50–2:50）** `[画面：状态机图；然后是 Etherscan 上的合约代码页或 VS Code 里的 EscrowMarketplace.sol]`

> A job moves through a state machine. It starts as Funded. The freelancer submits work, and the client approves, which completes the job. If the freelancer misses the deadline, the client can take a refund. If they disagree, either side can raise a dispute, and an arbitrator rules. And if the client stays silent for three days after delivery, the freelancer can claim the payment.
>
> For security we use OpenZeppelin AccessControl for roles, a reentrancy guard on every function that sends ether, custom errors, and the checks-effects-interactions pattern. Locked funds can only go to the freelancer, back to the client, or into the fee balance. Administrators cannot touch locked funds, an arbitrator cannot rule on a job they are part of, and the contract always keeps at least one admin and one arbitrator.

**4. Live demo: roles（2:50–3:40）** `[画面：Render 网址的 /escrow 页面，Admin 账号]`

> Now the live demo, running on the Sepolia test network. I am connected as the administrator. The badge shows Admin, and the Admin tools panel is visible. Roles are stored on-chain, so the page adapts to whoever is connected.
>
> Let me add an arbitrator. I paste the address, click Add, and confirm in MetaMask. When the transaction is confirmed, the arbitrator appears in the list. On Etherscan, the transaction emits a RoleGranted event. Nobody, not even the person who deployed the contract, can add an arbitrator without a signed transaction from a current admin.

**5. Live demo: normal flow（3:40–5:10）** `[画面：Client 发布任务 → Freelancer 提交 → Client 放款 → 余额、信誉]`

> As the client, I post a job. A title, a description, the freelancer's address, a payment of 0.001 ether, and a deadline. I click Lock funds and create job, and confirm. This is the first transaction type: the payment moves into the contract and the job is Funded.
>
> Now I switch to the freelancer. The freelancer describes what they deliver and clicks Submit work. That is the second transaction type, and the status becomes Submitted.
>
> Back as the client, I review the work and click Approve and release payment. The contract pays the freelancer ninety-nine percent and keeps one percent as a fee. The job is Completed, and both users' reputation is updated by the registry contract. Here, each of them now has one completed job.

**6. Live demo: refund（5:10–6:10）** `[画面：提前建好的、截止时间已过的任务]`

> What if the freelancer never delivers? I created this job earlier with a short deadline. Before the deadline, the Refund button is disabled and the page tells us when it becomes available. This protects the freelancer. Now the deadline has passed, the button is enabled, and the client clicks it. The full amount returns to the client, with no fee, and the job is Refunded.

**7. Live demo: disputes（6:10–8:00）** `[画面：Client 发起争议 → Arbiter 的 Action needed → 两种裁决]`

> If the two sides disagree about the delivered work, either one can raise a dispute. Here the client raises a dispute, and the job is Disputed.
>
> Now I switch to the arbitrator. The job is flagged Action needed. The arbitrator has two options: rule for the freelancer, or rule for the client. In this case the work was delivered, so I rule for the freelancer. The freelancer receives the payment minus the fee, and the job is Resolved. In the reputation panel, the freelancer has a dispute won and the client has a dispute lost.
>
> Now the opposite outcome. In this second job, I rule for the client. The client gets the full amount back, with no fee. Every ruling is recorded on-chain, so the outcome and the arbitrator's address are public and auditable.

**8. Admin fees and testing（8:00–8:50）** `[画面：Admin 提取手续费；然后切到终端测试截图和覆盖率表]`

> The one percent fees accumulate in the contract. Only an admin can withdraw them. I click Withdraw fees, confirm, and the balance moves to the administrator.
>
> For testing, we have thirty-eight smart contract tests, including a malicious contract that tries a reentrancy attack. The main contract has full statement coverage. On the backend we have twenty-eight API tests, also run against PostgreSQL, plus seven browser end-to-end tests with a real local chain. On Sepolia we ran every scenario you just saw, and each transaction is on Etherscan.

**9. Impact, deployment and limits（8:50–9:35）** `[画面：Marketplace overview；Render 控制台；幻灯片：局限与下一步]`

> The overview panel is computed from on-chain events: the number of jobs, the total amount in escrow, the amount paid out, the dispute rate, and the average time to payment. These are the numbers we use in the report to evaluate impact.
>
> The application is deployed on Render with a PostgreSQL database, and the contracts are on Sepolia. The web server holds no private keys.
>
> We are honest about the limits. The arbitrator is a trusted role, so a real deployment would need a decentralised or multi-signature arbitration process. The contracts have not been professionally audited, and this runs on a test network. Job descriptions are stored off-chain and verified by hash.

**10. Closing（9:35–10:00）** `[画面：GitHub 仓库页面 + 链接字幕]`

> To summarise: two interacting smart contracts, role-based access control, seven transaction types, an indexed backend, and a public deployment you can try yourself. The code, the deployment details and the test report are in our GitHub repository. Thank you for watching.

---

> 台词里写"七种交易类型"：创建并锁定资金、提交成果、批准放款、认领报酬、退款、发起争议、仲裁裁决（认领报酬需要等 3 天，视频里不现场演示，由合约测试覆盖）。课程只要求至少 2 种。

### 7.3 视频要覆盖的评分点（自查）

- 问题与价值（1）、架构图（2）、合约设计与安全（3）、角色（4）、主流程（5）、退款（6）、争议（7）、测试（8）、云部署与影响（9）。
- 评分表里没有单独"演示视频"项，但视频展示了"区块链集成""前端 / UX""云部署"，要在视频里**明确出现公网网址**和 **Etherscan 页面**。

## 8. 未完成工作清单

按优先级。每项前面可以写上负责人名字。

### 8.1 录制同学

- [ ] 拉代码，部署到 Render，验证（第 4 节）
- [ ] 准备 4 个测试账号并充币（第 5 节）
- [ ] 按第 6 节跑完测试并截图，**包括补做场景 D 和管理员功能**
- [ ] 填写第 3.3 节的交易哈希表，并把表和截图放进 `docs/evidence/`
- [ ] 录制并剪辑 10 分钟视频（第 7 节）
- [ ] 把公网网址、视频链接写进 README
- [ ] **全部测试通过后，由你合并 Pull Request（[#1](https://github.com/1079735997/2026-SC6106/pull/1)）到 `main`**，合并前后注意：
  1. **合并前确认**：Render 部署成功（`/api/health` 里 `chainOnline` 为 `true`），第 6 节的测试都做完了，并在群里说一声"可以合并了"。
  2. PR 现在是草稿，先点 **Ready for review**，然后才能合并。
  3. 合并方式选 **Create a merge commit**，**不要选 Squash and merge**（Squash 会把所有提交压成一个，课程要求的提交历史和每个人的贡献记录就没了）。
  4. 合并后**不要点 Delete branch**：Render 现在从 `feature/escrow` 部署，删了会部署失败。
  5. 合并后，如果想让 Render 从 `main` 更新：在 Render 服务的 Settings 里把分支改成 `main`，确认能正常部署之后，`feature/escrow` 才可以考虑删除（也可以一直保留）。

### 8.2 catjlx

- [x] 把 `feature/escrow` 推送到 GitHub（`1079735997/2026-SC6106`，分支 `feature/escrow`）
- [ ] 录制同学合并 PR 后，检查 `main` 的 README 是否正常显示，提交历史是否完整（不是被压成一个提交）
- [ ] 回答录制同学在部署中遇到的问题

### 8.3 报告、图、幻灯片、手册（还没开始）

- [ ] **问题陈述与证据**（15 分，最重要）：找真实、可引用的资料证明"线上自由职业交易的信任 / 托管问题"确实存在，写清来源；**不要编造数据**。包含利益相关方（发布方、接单方、仲裁人、平台运营者）
- [ ] 技术报告 10–15 页：问题陈述、利益相关方、证据、系统设计、测试、影响评估、局限
- [ ] 5 张图：架构图、合约交互图、数据模型图、流程图（状态机）、UI 截图。`docs/escrow-contracts.md` 和 `docs/api-and-data-model.md` 里已有文字说明和 Mermaid 图（流程 / 数据模型）可以直接当草稿用
- [ ] 测试报告：把第 6 节的截图、合约测试和覆盖率整理成一份
- [ ] 影响评估：用 `/api/stats` 的数据，说明这个 DApp 对问题有多大改善，并写清楚**局限**，不要夸大
- [ ] 幻灯片（视频第 2、3、9 段用到图表和局限页）
- [ ] 用户手册（面向老师和同学：怎么装 MetaMask、领测试币、发布 / 接单 / 争议；怎么本地体验管理员和仲裁人）
- [ ] 个人贡献报告（每人一份）

### 8.4 可选项

- [ ] 在 Etherscan 上验证合约源码（需要 Etherscan API Key）
- [ ] 给老师准备体验管理员 / 仲裁人的方式：README 里写了"把钱包地址发给现任管理员"。可以在 README 里补上联系人。**不要公开发布任何管理员私钥**，因为任何管理员都能移除其他管理员
- [ ] 如果 PublicNode 经常不稳定，换成 Infura / Alchemy

### 8.5 课程交付要求对照

| 要求 | 当前状态 |
|---|---|
| MetaMask 集成 | ✅ |
| 至少 2 个相互调用的合约 | ✅ |
| 至少 2 种交易类型 | ✅（实际有 7 种：创建并锁定资金、提交成果、批准放款、认领报酬、退款、发起争议、仲裁裁决） |
| 合约测试 | ✅ |
| 公共云部署 | ⬜ Render |
| 后端 + 数据库 | ✅ |
| 技术报告 | ⬜ |
| 5 类图 | ⬜ |
| GitHub 仓库（源码、文档、安装说明、提交历史） | 🔶 代码和文档齐，待推送 |
| 公网网址 + 合约部署信息 + 测试报告 | ⬜ |
| 幻灯片 + 10 分钟视频 | ⬜ |
| 用户手册 | ⬜ |
| 个人贡献报告 | ⬜ |

## 9. 注意事项与排错

**安全**

- **永远不要提交 `.env`**，它在 `.gitignore` 里，但每次提交前还是看一眼 `git status --short`，不应该出现 `.env`。
- 私钥、助记词只留在自己的 MetaMask 里，不发给任何人、不贴到群聊或网站表单里。水龙头网站不会要求输入私钥。
- 只用测试账号，不要在演示用的浏览器里放有真实资产的钱包。

**页面问题**

| 现象 | 处理 |
|---|---|
| 切换 MetaMask 账号后页面没变 | 该账号还没授权给这个网站：MetaMask 里点网站连接状态 → **Edit accounts**，勾选账号 |
| 页面一直显示旧状态 | 点 **Refresh**；仍不对，等十几秒再点。公共节点背后有多台机器，偶尔落后几个区块，后端会在下一次同步时自动补上 |
| MetaMask 提示 "This transaction is likely to fail" | **不要确认。** 说明合约会拒绝这笔交易，常见原因：重复点击、任务状态已变、账号不对、截止时间没到。点 Cancel，刷新页面看当前状态 |
| 页面报"无法连接节点" | 公共节点暂时不可用，稍后重试；或换自己的 RPC，见 4.4 |
| 创建任务按钮灰色 | 钱包没连接、网络不是 Sepolia、或表单没填完整 |
| Refund 按钮灰色 | 还没到截止时间，页面会写明可用时间 |
| 余额不够 | 到水龙头领币，或从另一个账号转 |
| Render 页面首次打开很慢 | 免费服务从休眠中唤醒，等约 1 分钟 |

**相关文档**

- [README.md](../README.md)：本地运行、角色和权限、已部署合约
- [docs/escrow-contracts.md](escrow-contracts.md)：合约设计、状态机、安全分析、局限
- [docs/api-and-data-model.md](api-and-data-model.md)：接口、数据模型、同步机制
