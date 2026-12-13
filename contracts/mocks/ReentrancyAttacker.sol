// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {EscrowMarketplace} from "../EscrowMarketplace.sol";

/// @notice 仅用于测试：扮演发布方，收到退款时尝试重入 refundExpired。
///         rejectEth=true 时拒收 ETH，用于测试转账失败的情形。
contract ReentrancyAttacker {
    EscrowMarketplace public immutable escrow;
    uint256 public targetJob;
    bool public attempted;
    bool public reentrySucceeded;
    bool public rejectEth;

    constructor(EscrowMarketplace escrow_) {
        escrow = escrow_;
    }

    function setRejectEth(bool value) external {
        rejectEth = value;
    }

    function createJobAsClient(address freelancer, bytes32 descriptionHash, uint64 deadline)
        external
        payable
        returns (uint256)
    {
        return escrow.createJob{value: msg.value}(freelancer, descriptionHash, deadline);
    }

    function refund(uint256 jobId) external {
        targetJob = jobId;
        escrow.refundExpired(jobId);
    }

    receive() external payable {
        if (rejectEth) revert("no thanks");
        if (!attempted) {
            attempted = true;
            try escrow.refundExpired(targetJob) {
                reentrySucceeded = true;
            } catch {}
        }
    }
}
