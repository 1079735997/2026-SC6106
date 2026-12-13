// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @notice EscrowMarketplace 调用 ReputationRegistry 所用的接口
interface IReputationRegistry {
    /// @notice 记录一笔成功完成的交易（双方各 +1）
    function recordCompletion(address client, address freelancer, uint256 amount) external;

    /// @notice 记录一次仲裁结果（胜方 +1 胜诉，败方 +1 败诉）
    function recordDispute(address winner, address loser) external;
}
