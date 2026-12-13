require("@nomicfoundation/hardhat-toolbox");
require("dotenv").config({ quiet: true });

const { SEPOLIA_RPC_URL, DEPLOYER_PRIVATE_KEY, ETHERSCAN_API_KEY } = process.env;

/** @type import('hardhat/config').HardhatUserConfig */
module.exports = {
  solidity: {
    version: "0.8.24",
    settings: {
      optimizer: { enabled: true, runs: 200 },
      // OpenZeppelin 5.x 的 EnumerableSet 用到 mcopy 指令，需要 cancun（Sepolia 已支持）
      evmVersion: "cancun",
    },
  },
  networks: {
    // `npx hardhat node` 启动的本地链
    // 可用 LOCAL_RPC_URL 覆盖端口（后端测试会用 8546，避免干扰你自己开的节点）
    localhost: { url: process.env.LOCAL_RPC_URL || "http://127.0.0.1:8545" },
    // 只有在 .env 里配置了 RPC 和私钥才启用 Sepolia
    ...(SEPOLIA_RPC_URL && DEPLOYER_PRIVATE_KEY
      ? {
          sepolia: {
            url: SEPOLIA_RPC_URL,
            accounts: [DEPLOYER_PRIVATE_KEY],
            chainId: 11155111,
          },
        }
      : {}),
  },
  etherscan: { apiKey: ETHERSCAN_API_KEY || "" },
  gasReporter: { enabled: process.env.REPORT_GAS === "true", currency: "USD" },
};
