// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {AccessControlEnumerable} from "@openzeppelin/contracts/access/extensions/AccessControlEnumerable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IReputationRegistry} from "./interfaces/IReputationRegistry.sol";

/// @title EscrowMarketplace
/// @notice 自由职业 / 商业交易托管合约。
///
/// 流程（状态机）：
///   createJob  -> Funded
///   submitWork -> Submitted
///   approveWork / claimPayment -> Completed          （放款给接单方）
///   refundExpired              -> Refunded           （超时未交付，退款给发布方）
///   raiseDispute -> Disputed -> resolveDispute -> Resolved （仲裁）
///
/// 资金安全要点：
///   * 先改状态、后转账（checks-effects-interactions），并加 ReentrancyGuard。
///   * 发布方不响应时，接单方在 REVIEW_PERIOD 后可自行领取，避免资金被无限期冻结。
///   * 仲裁人是一个“角色”（ARBITRATOR_ROLE），可以授予多个账号；管理员只能增减仲裁人，
///     不能动用任何托管资金。仲裁人不能是该任务的任何一方。
///   * 合约永远至少保留一名管理员和一名仲裁人，避免争议无人可裁、合约无人可管。
///   * 合约没有 receive/fallback，不接受直接转入的 ETH。
///   * 合约余额 = 所有未结束任务的托管金额 + accruedFees。
contract EscrowMarketplace is AccessControlEnumerable, ReentrancyGuard {
    /// @notice 仲裁人角色；DEFAULT_ADMIN_ROLE（管理员）负责授予 / 撤销
    bytes32 public constant ARBITRATOR_ROLE = keccak256("ARBITRATOR_ROLE");

    enum Status {
        None,       // 0 任务不存在
        Funded,     // 1 资金已托管，等待交付
        Submitted,  // 2 已提交成果，等待发布方确认
        Completed,  // 3 已放款给接单方
        Disputed,   // 4 争议中，等待仲裁
        Resolved,   // 5 仲裁完成
        Refunded    // 6 已退款给发布方
    }

    struct Job {
        address client;
        address freelancer;
        uint256 amount;
        uint64 deadline;        // 接单方必须在此时间前提交
        uint64 submittedAt;
        Status status;
        bytes32 descriptionHash; // 任务描述的哈希，原文存放在后端数据库
        bytes32 workHash;        // 交付成果的哈希
    }

    /// @notice 发布方确认的等待期；超过后接单方可自行领取
    uint64 public constant REVIEW_PERIOD = 3 days;
    /// @notice 平台手续费上限 5%
    uint256 public constant MAX_FEE_BPS = 500;
    uint256 private constant BPS = 10_000;

    IReputationRegistry public immutable registry;
    uint256 public feeBps;
    uint256 public accruedFees;
    uint256 public jobCount;

    mapping(uint256 => Job) private _jobs;

    event JobCreated(
        uint256 indexed jobId,
        address indexed client,
        address indexed freelancer,
        uint256 amount,
        bytes32 descriptionHash,
        uint64 deadline
    );
    event WorkSubmitted(uint256 indexed jobId, bytes32 workHash);
    event PaymentReleased(uint256 indexed jobId, address indexed freelancer, uint256 payout, uint256 fee);
    event JobRefunded(uint256 indexed jobId, address indexed client, uint256 amount);
    event DisputeRaised(uint256 indexed jobId, address indexed by);
    event DisputeResolved(
        uint256 indexed jobId,
        address indexed winner,
        address indexed arbitrator,
        uint256 payout,
        uint256 fee
    );
    event FeeChanged(uint256 feeBps);
    event FeesWithdrawn(address indexed to, uint256 amount);

    error JobNotFound();
    error InvalidStatus(Status current);
    error NotClient();
    error NotFreelancer();
    error NotParty();
    error NotArbitrator();
    error ArbitratorIsParty();
    error ZeroAmount();
    error ZeroAddress();
    error SelfDealing();
    error InvalidDeadline();
    error DeadlineExpired();
    error DeadlineNotReached();
    error ReviewPeriodNotOver();
    error EmptyHash();
    error FeeTooHigh();
    error NoFees();
    error TransferFailed();
    error LastAdmin();
    error LastArbitrator();

    /// @param registry_ 信誉合约地址
    /// @param arbitrator_ 第一位仲裁人；部署者成为管理员，之后可再授予更多仲裁人
    /// @param feeBps_ 平台手续费（基点）
    constructor(address registry_, address arbitrator_, uint256 feeBps_) {
        if (registry_ == address(0) || arbitrator_ == address(0)) revert ZeroAddress();
        if (feeBps_ > MAX_FEE_BPS) revert FeeTooHigh();
        registry = IReputationRegistry(registry_);
        feeBps = feeBps_;
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
        _grantRole(ARBITRATOR_ROLE, arbitrator_);
    }

    // ------------------------------------------------------------------
    // 交易类型 1：发布任务并托管资金
    // ------------------------------------------------------------------

    /// @notice 发布方创建任务并同时把 ETH 锁进合约
    function createJob(address freelancer, bytes32 descriptionHash, uint64 deadline)
        external
        payable
        returns (uint256 jobId)
    {
        if (msg.value == 0) revert ZeroAmount();
        if (freelancer == address(0)) revert ZeroAddress();
        if (freelancer == msg.sender) revert SelfDealing();
        if (deadline <= block.timestamp) revert InvalidDeadline();
        if (descriptionHash == bytes32(0)) revert EmptyHash();

        jobId = ++jobCount;
        _jobs[jobId] = Job({
            client: msg.sender,
            freelancer: freelancer,
            amount: msg.value,
            deadline: deadline,
            submittedAt: 0,
            status: Status.Funded,
            descriptionHash: descriptionHash,
            workHash: bytes32(0)
        });

        emit JobCreated(jobId, msg.sender, freelancer, msg.value, descriptionHash, deadline);
    }

    // ------------------------------------------------------------------
    // 交易类型 2：接单方提交成果
    // ------------------------------------------------------------------

    function submitWork(uint256 jobId, bytes32 workHash) external {
        Job storage job = _getJob(jobId);
        if (msg.sender != job.freelancer) revert NotFreelancer();
        if (job.status != Status.Funded) revert InvalidStatus(job.status);
        if (block.timestamp > job.deadline) revert DeadlineExpired();
        if (workHash == bytes32(0)) revert EmptyHash();

        job.status = Status.Submitted;
        job.submittedAt = uint64(block.timestamp);
        job.workHash = workHash;

        emit WorkSubmitted(jobId, workHash);
    }

    // ------------------------------------------------------------------
    // 交易类型 3：放款（发布方确认 / 超时自动领取）
    // ------------------------------------------------------------------

    /// @notice 发布方确认成果，放款给接单方
    function approveWork(uint256 jobId) external nonReentrant {
        Job storage job = _getJob(jobId);
        if (msg.sender != job.client) revert NotClient();
        if (job.status != Status.Submitted) revert InvalidStatus(job.status);
        _release(jobId, job);
    }

    /// @notice 发布方在 REVIEW_PERIOD 内既不确认也不争议时，接单方可自行领取
    function claimPayment(uint256 jobId) external nonReentrant {
        Job storage job = _getJob(jobId);
        if (msg.sender != job.freelancer) revert NotFreelancer();
        if (job.status != Status.Submitted) revert InvalidStatus(job.status);
        if (block.timestamp < uint256(job.submittedAt) + REVIEW_PERIOD) revert ReviewPeriodNotOver();
        _release(jobId, job);
    }

    // ------------------------------------------------------------------
    // 交易类型 4：超时退款
    // ------------------------------------------------------------------

    /// @notice 接单方在截止时间前未提交，发布方取回全部托管资金
    function refundExpired(uint256 jobId) external nonReentrant {
        Job storage job = _getJob(jobId);
        if (msg.sender != job.client) revert NotClient();
        if (job.status != Status.Funded) revert InvalidStatus(job.status);
        if (block.timestamp <= job.deadline) revert DeadlineNotReached();

        uint256 amount = job.amount;
        job.status = Status.Refunded;

        emit JobRefunded(jobId, job.client, amount);
        _send(job.client, amount);
    }

    // ------------------------------------------------------------------
    // 交易类型 5、6：争议与仲裁
    // ------------------------------------------------------------------

    /// @notice 任一方在成果提交后、放款前可发起争议
    function raiseDispute(uint256 jobId) external {
        Job storage job = _getJob(jobId);
        if (msg.sender != job.client && msg.sender != job.freelancer) revert NotParty();
        if (job.status != Status.Submitted) revert InvalidStatus(job.status);

        job.status = Status.Disputed;
        emit DisputeRaised(jobId, msg.sender);
    }

    /// @notice 仲裁人裁决：freelancerWins=true 放款给接单方（收手续费），否则全额退给发布方
    function resolveDispute(uint256 jobId, bool freelancerWins) external nonReentrant {
        Job storage job = _getJob(jobId);
        if (!hasRole(ARBITRATOR_ROLE, msg.sender)) revert NotArbitrator();
        if (msg.sender == job.client || msg.sender == job.freelancer) revert ArbitratorIsParty();
        if (job.status != Status.Disputed) revert InvalidStatus(job.status);

        job.status = Status.Resolved;

        address winner;
        address loser;
        uint256 payout;
        uint256 fee;

        if (freelancerWins) {
            winner = job.freelancer;
            loser = job.client;
            fee = (job.amount * feeBps) / BPS;
            payout = job.amount - fee;
            accruedFees += fee;
        } else {
            winner = job.client;
            loser = job.freelancer;
            payout = job.amount;
        }

        registry.recordDispute(winner, loser);
        emit DisputeResolved(jobId, winner, msg.sender, payout, fee);
        _send(winner, payout);
    }

    // ------------------------------------------------------------------
    // 管理功能
    // ------------------------------------------------------------------

    /// @notice 当前所有仲裁人。授予 / 撤销用 grantRole / revokeRole(ARBITRATOR_ROLE, 账号)，仅管理员可调用
    function arbitrators() external view returns (address[] memory list) {
        uint256 n = getRoleMemberCount(ARBITRATOR_ROLE);
        list = new address[](n);
        for (uint256 i = 0; i < n; i++) list[i] = getRoleMember(ARBITRATOR_ROLE, i);
    }

    /// @notice 当前所有管理员
    function admins() external view returns (address[] memory list) {
        uint256 n = getRoleMemberCount(DEFAULT_ADMIN_ROLE);
        list = new address[](n);
        for (uint256 i = 0; i < n; i++) list[i] = getRoleMember(DEFAULT_ADMIN_ROLE, i);
    }

    /// @notice 只影响之后完成的任务；已创建任务按放款时的费率计算
    function setFeeBps(uint256 feeBps_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (feeBps_ > MAX_FEE_BPS) revert FeeTooHigh();
        feeBps = feeBps_;
        emit FeeChanged(feeBps_);
    }

    function withdrawFees(address to) external onlyRole(DEFAULT_ADMIN_ROLE) nonReentrant {
        if (to == address(0)) revert ZeroAddress();
        uint256 amount = accruedFees;
        if (amount == 0) revert NoFees();
        accruedFees = 0;
        emit FeesWithdrawn(to, amount);
        _send(to, amount);
    }

    // ------------------------------------------------------------------
    // 读取
    // ------------------------------------------------------------------

    function getJob(uint256 jobId) external view returns (Job memory) {
        return _getJob(jobId);
    }

    // ------------------------------------------------------------------
    // 内部函数
    // ------------------------------------------------------------------

    function _grantRole(bytes32 role, address account) internal override returns (bool) {
        if (account == address(0)) revert ZeroAddress();
        return super._grantRole(role, account);
    }

    /// @dev 不允许撤销（含主动放弃）最后一名管理员或最后一名仲裁人
    function _revokeRole(bytes32 role, address account) internal override returns (bool) {
        if (hasRole(role, account) && getRoleMemberCount(role) == 1) {
            if (role == DEFAULT_ADMIN_ROLE) revert LastAdmin();
            if (role == ARBITRATOR_ROLE) revert LastArbitrator();
        }
        return super._revokeRole(role, account);
    }

    function _getJob(uint256 jobId) private view returns (Job storage job) {
        job = _jobs[jobId];
        if (job.status == Status.None) revert JobNotFound();
    }

    function _release(uint256 jobId, Job storage job) private {
        uint256 amount = job.amount;
        uint256 fee = (amount * feeBps) / BPS;
        uint256 payout = amount - fee;

        job.status = Status.Completed;
        accruedFees += fee;

        registry.recordCompletion(job.client, job.freelancer, amount);
        emit PaymentReleased(jobId, job.freelancer, payout, fee);
        _send(job.freelancer, payout);
    }

    function _send(address to, uint256 amount) private {
        (bool ok, ) = payable(to).call{value: amount}("");
        if (!ok) revert TransferFailed();
    }
}
