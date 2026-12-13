// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {Ownable} from "@openzeppelin/contracts/access/Ownable.sol";
import {IReputationRegistry} from "./interfaces/IReputationRegistry.sol";

/// @title ReputationRegistry
/// @notice 链上信誉记录。只有已绑定的 EscrowMarketplace 合约可以写入，
///         任何人都可以读取，因此无法被用户自行刷分。
contract ReputationRegistry is Ownable, IReputationRegistry {
    struct Stats {
        uint32 completedJobs;   // 成功完成的交易数
        uint32 disputesWon;     // 仲裁胜诉数
        uint32 disputesLost;    // 仲裁败诉数
        uint256 totalVolume;    // 累计成交额（wei）
    }

    /// @notice 有权写入的 Escrow 合约地址，只能设置一次
    address public escrow;

    mapping(address => Stats) private _stats;

    event EscrowSet(address indexed escrow);
    event CompletionRecorded(address indexed client, address indexed freelancer, uint256 amount);
    event DisputeRecorded(address indexed winner, address indexed loser);

    error NotEscrow();
    error EscrowAlreadySet();
    error ZeroAddress();

    modifier onlyEscrow() {
        if (msg.sender != escrow) revert NotEscrow();
        _;
    }

    constructor() Ownable(msg.sender) {}

    /// @notice 绑定 Escrow 合约。部署后调用一次，之后不可更改。
    function setEscrow(address escrow_) external onlyOwner {
        if (escrow != address(0)) revert EscrowAlreadySet();
        if (escrow_ == address(0)) revert ZeroAddress();
        escrow = escrow_;
        emit EscrowSet(escrow_);
    }

    function recordCompletion(address client, address freelancer, uint256 amount)
        external
        override
        onlyEscrow
    {
        Stats storage c = _stats[client];
        Stats storage f = _stats[freelancer];
        c.completedJobs += 1;
        f.completedJobs += 1;
        c.totalVolume += amount;
        f.totalVolume += amount;
        emit CompletionRecorded(client, freelancer, amount);
    }

    function recordDispute(address winner, address loser) external override onlyEscrow {
        _stats[winner].disputesWon += 1;
        _stats[loser].disputesLost += 1;
        emit DisputeRecorded(winner, loser);
    }

    function getStats(address user) external view returns (Stats memory) {
        return _stats[user];
    }
}
