// 部署 ReputationRegistry 和 EscrowMarketplace，并把地址与 ABI 导出给前端/后端使用。
//
// 用法：
//   npx hardhat node                                  # 终端 1：启动本地链
//   npx hardhat run scripts/deploy.js --network localhost   # 终端 2：部署
//   npx hardhat run scripts/deploy.js --network sepolia     # 部署到测试网（需要 .env）
//
// 可选环境变量：
//   ARBITRATOR_ADDRESS  仲裁人地址（默认：本地网络用第 2 个账户；其他网络用部署者本人，并给出警告）
//   FEE_BPS             平台手续费，单位 bps（默认 100 = 1%，上限 500）
//   DEPLOY_OUT_DIR      地址和 ABI 的导出目录（默认 static/contracts，自动化测试会改成临时目录）
const fs = require("fs");
const path = require("path");
const hre = require("hardhat");

function exportArtifact(name, address, chainId, deployBlock) {
  const artifact = hre.artifacts.readArtifactSync(name);
  const outDir = process.env.DEPLOY_OUT_DIR || path.join(__dirname, "..", "static", "contracts");
  fs.mkdirSync(outDir, { recursive: true });
  const file = path.join(outDir, `${name}.${hre.network.name}.json`);
  fs.writeFileSync(
    file,
    JSON.stringify({ contract: name, network: hre.network.name, chainId, address, deployBlock, abi: artifact.abi }, null, 2)
  );
  return path.relative(process.cwd(), file);
}

async function main() {
  const signers = await hre.ethers.getSigners();
  const deployer = signers[0];
  const { chainId } = await hre.ethers.provider.getNetwork();
  const isLocal = ["hardhat", "localhost"].includes(hre.network.name);

  let arbitrator = process.env.ARBITRATOR_ADDRESS;
  if (!arbitrator) {
    arbitrator = isLocal && signers[1] ? signers[1].address : deployer.address;
    if (!isLocal) {
      console.warn("警告：未设置 ARBITRATOR_ADDRESS，仲裁人暂时是部署者本人。请尽快用 setArbitrator 换成独立账户。");
    }
  }
  const feeBps = BigInt(process.env.FEE_BPS || "100");

  console.log(`网络: ${hre.network.name} (chainId ${chainId})`);
  console.log(`部署者: ${deployer.address}`);
  console.log(`仲裁人: ${arbitrator}`);
  console.log(`手续费: ${feeBps} bps`);

  const registry = await (await hre.ethers.getContractFactory("ReputationRegistry")).deploy();
  await registry.waitForDeployment();
  const registryAddress = await registry.getAddress();
  console.log(`ReputationRegistry: ${registryAddress}`);

  const escrow = await (await hre.ethers.getContractFactory("EscrowMarketplace")).deploy(
    registryAddress, arbitrator, feeBps
  );
  const receipt = await escrow.deploymentTransaction().wait();
  const escrowAddress = await escrow.getAddress();
  console.log(`EscrowMarketplace:  ${escrowAddress}`);

  // 两个合约互相绑定：只有 Escrow 能写入信誉
  await (await registry.setEscrow(escrowAddress)).wait();
  console.log("已将 EscrowMarketplace 绑定到 ReputationRegistry");

  const registryBlock = (await registry.deploymentTransaction().wait()).blockNumber;
  const files = [
    exportArtifact("ReputationRegistry", registryAddress, Number(chainId), registryBlock),
    exportArtifact("EscrowMarketplace", escrowAddress, Number(chainId), receipt.blockNumber),
  ];
  console.log("已导出前端用的地址和 ABI:");
  files.forEach((f) => console.log("  " + f));
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
