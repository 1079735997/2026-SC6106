# Escrow 合约设计说明

## 合约概览

| 合约 | 作用 |
|---|---|
| `EscrowMarketplace` | 托管资金、管理任务状态机、处理放款 / 退款 / 仲裁、收取平台手续费 |
| `ReputationRegistry` | 记录用户的成交数、成交额、仲裁胜负。**只有 `EscrowMarketplace` 能写入**，任何人可读 |

交互关系：`EscrowMarketplace` 在放款和仲裁时调用 `ReputationRegistry`（`recordCompletion` / `recordDispute`）。
部署后 owner 调用 `ReputationRegistry.setEscrow()` 绑定一次，之后不可更改。

## 任务状态机

```mermaid
stateDiagram-v2
    [*] --> Funded: createJob（发布方存入 ETH）
    Funded --> Submitted: submitWork（接单方，截止前）
    Funded --> Refunded: refundExpired（发布方，截止后）
    Submitted --> Completed: approveWork（发布方）
    Submitted --> Completed: claimPayment（接单方，等待期 3 天后）
    Submitted --> Disputed: raiseDispute（任一方）
    Disputed --> Resolved: resolveDispute（仲裁人）
    Completed --> [*]
    Refunded --> [*]
    Resolved --> [*]
```

## 链上交易类型

| 函数 | 调用者 | 资金变化 |
|---|---|---|
| `createJob(freelancer, descriptionHash, deadline)` payable | 发布方 | ETH 进入合约 |
| `submitWork(jobId, workHash)` | 接单方 | 无 |
| `approveWork(jobId)` | 发布方 | 放款给接单方，扣手续费 |
| `claimPayment(jobId)` | 接单方 | 同上，需等满 `REVIEW_PERIOD`（3 天） |
| `refundExpired(jobId)` | 发布方 | 全额退款，不收手续费 |
| `raiseDispute(jobId)` | 任一方 | 无 |
| `resolveDispute(jobId, freelancerWins)` | 仲裁人 | 判接单方胜：放款并扣手续费；判发布方胜：全额退款 |
| `setArbitrator` / `setFeeBps` / `withdrawFees` | owner | 管理 |

任务描述原文保存在后端数据库，链上只存哈希（`descriptionHash`、`workHash`），降低 gas 成本并保护隐私。

## 安全设计

- 先改状态、后转账（checks-effects-interactions），资金出口函数全部加 `nonReentrant`
- 发布方失联时，接单方可在等待期后自行领取，资金不会被无限期冻结
- 接单方未交付时，发布方可在截止后自行退款
- 仲裁人不能是该任务的任何一方
- 手续费上限 5%，由合约常量限制，owner 无法调高
- 合约没有 `receive` / `fallback`，不接受直接转入的 ETH
- 信誉只能由 Escrow 合约写入，用户无法刷分
- 使用 OpenZeppelin 的 `Ownable`、`ReentrancyGuard`

## 已知局限（写进报告的"局限与风险"一节）

- 仲裁人是单一地址，存在中心化风险；可扩展为多签或 DAO 投票
- 仲裁人长期不裁决时，争议中的资金会被冻结，目前没有超时兜底机制
- 只支持 ETH 计价；可扩展为 ERC-20 稳定币
- 链上无法判断交付质量，依赖仲裁人的链下判断
- 合约未经第三方审计

## 常用命令

```bash
npm install
npx hardhat compile
npx hardhat test                # 运行全部测试
npx hardhat coverage            # 覆盖率报告，输出到 coverage/
REPORT_GAS=true npx hardhat test   # gas 报告

npx hardhat node                                         # 终端 1：本地链
npx hardhat run scripts/deploy.js --network localhost    # 终端 2：部署
npx hardhat run scripts/deploy.js --network sepolia      # 部署到 Sepolia（需配置 .env）
```
