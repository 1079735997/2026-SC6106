const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");

const Status = {
  None: 0n, Funded: 1n, Submitted: 2n, Completed: 3n,
  Disputed: 4n, Resolved: 5n, Refunded: 6n,
};
const ONE = ethers.parseEther("1");
const FEE_BPS = 100n; // 1%
const DESC = ethers.id("Build a landing page");
const WORK = ethers.id("ipfs://deliverable-v1");
const DAY = 24 * 60 * 60;

async function deployFixture() {
  const [owner, client, freelancer, arbitrator, stranger, treasury] = await ethers.getSigners();

  const Registry = await ethers.getContractFactory("ReputationRegistry");
  const registry = await Registry.deploy();

  const Escrow = await ethers.getContractFactory("EscrowMarketplace");
  const escrow = await Escrow.deploy(await registry.getAddress(), arbitrator.address, FEE_BPS);
  await registry.setEscrow(await escrow.getAddress());

  return { registry, escrow, owner, client, freelancer, arbitrator, stranger, treasury };
}

/** 创建一个 1 ETH 的任务，截止时间为 7 天后 */
async function createdJobFixture() {
  const ctx = await deployFixture();
  const deadline = BigInt(await time.latest()) + BigInt(7 * DAY);
  await ctx.escrow.connect(ctx.client).createJob(ctx.freelancer.address, DESC, deadline, { value: ONE });
  return { ...ctx, deadline, jobId: 1n };
}

async function submittedJobFixture() {
  const ctx = await createdJobFixture();
  await ctx.escrow.connect(ctx.freelancer).submitWork(ctx.jobId, WORK);
  return ctx;
}

async function disputedJobFixture() {
  const ctx = await submittedJobFixture();
  await ctx.escrow.connect(ctx.client).raiseDispute(ctx.jobId);
  return ctx;
}

describe("ReputationRegistry", () => {
  it("只有 owner 能绑定 escrow，且只能绑定一次", async () => {
    const { registry, stranger, escrow } = await loadFixture(deployFixture);
    expect(await registry.escrow()).to.equal(await escrow.getAddress());

    const Registry = await ethers.getContractFactory("ReputationRegistry");
    const fresh = await Registry.deploy();
    await expect(fresh.connect(stranger).setEscrow(stranger.address))
      .to.be.revertedWithCustomError(fresh, "OwnableUnauthorizedAccount");
    await expect(fresh.setEscrow(ethers.ZeroAddress)).to.be.revertedWithCustomError(fresh, "ZeroAddress");
    await fresh.setEscrow(stranger.address);
    await expect(fresh.setEscrow(stranger.address)).to.be.revertedWithCustomError(fresh, "EscrowAlreadySet");
  });

  it("任何非 escrow 地址都不能写入信誉（防刷分）", async () => {
    const { registry, stranger, client, freelancer } = await loadFixture(deployFixture);
    await expect(registry.connect(stranger).recordCompletion(client.address, freelancer.address, ONE))
      .to.be.revertedWithCustomError(registry, "NotEscrow");
    await expect(registry.connect(stranger).recordDispute(client.address, freelancer.address))
      .to.be.revertedWithCustomError(registry, "NotEscrow");
    // 连 owner 也不行
    await expect(registry.recordCompletion(client.address, freelancer.address, ONE))
      .to.be.revertedWithCustomError(registry, "NotEscrow");
  });
});

describe("EscrowMarketplace", () => {
  describe("部署", () => {
    it("初始化参数正确", async () => {
      const { escrow, registry, arbitrator, owner } = await loadFixture(deployFixture);
      expect(await escrow.registry()).to.equal(await registry.getAddress());
      expect(await escrow.feeBps()).to.equal(FEE_BPS);
      // 部署者是管理员；初始仲裁人拿到 ARBITRATOR_ROLE
      const ADMIN = await escrow.DEFAULT_ADMIN_ROLE();
      const ARB = await escrow.ARBITRATOR_ROLE();
      expect(await escrow.hasRole(ADMIN, owner.address)).to.equal(true);
      expect(await escrow.hasRole(ARB, arbitrator.address)).to.equal(true);
      expect(await escrow.hasRole(ARB, owner.address)).to.equal(false);
      expect(await escrow.admins()).to.deep.equal([owner.address]);
      expect(await escrow.arbitrators()).to.deep.equal([arbitrator.address]);
      expect(await escrow.jobCount()).to.equal(0n);
    });

    it("拒绝零地址和过高手续费", async () => {
      const { registry, arbitrator } = await loadFixture(deployFixture);
      const Escrow = await ethers.getContractFactory("EscrowMarketplace");
      const r = await registry.getAddress();
      await expect(Escrow.deploy(ethers.ZeroAddress, arbitrator.address, 100)).to.be.revertedWithCustomError(Escrow, "ZeroAddress");
      await expect(Escrow.deploy(r, ethers.ZeroAddress, 100)).to.be.revertedWithCustomError(Escrow, "ZeroAddress");
      await expect(Escrow.deploy(r, arbitrator.address, 501)).to.be.revertedWithCustomError(Escrow, "FeeTooHigh");
    });

    it("不接受直接转入的 ETH", async () => {
      const { escrow, stranger } = await loadFixture(deployFixture);
      await expect(stranger.sendTransaction({ to: await escrow.getAddress(), value: 1n })).to.be.reverted;
    });
  });

  describe("createJob", () => {
    it("锁定资金并记录任务，触发事件", async () => {
      const { escrow, client, freelancer } = await loadFixture(deployFixture);
      const deadline = BigInt(await time.latest()) + BigInt(7 * DAY);

      await expect(escrow.connect(client).createJob(freelancer.address, DESC, deadline, { value: ONE }))
        .to.emit(escrow, "JobCreated")
        .withArgs(1n, client.address, freelancer.address, ONE, DESC, deadline);

      const job = await escrow.getJob(1n);
      expect(job.client).to.equal(client.address);
      expect(job.freelancer).to.equal(freelancer.address);
      expect(job.amount).to.equal(ONE);
      expect(job.status).to.equal(Status.Funded);
      expect(job.descriptionHash).to.equal(DESC);
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(ONE);
      expect(await escrow.jobCount()).to.equal(1n);
    });

    it("参数校验", async () => {
      const { escrow, client, freelancer } = await loadFixture(deployFixture);
      const now = BigInt(await time.latest());
      const ok = now + BigInt(DAY);
      const c = escrow.connect(client);

      await expect(c.createJob(freelancer.address, DESC, ok, { value: 0 })).to.be.revertedWithCustomError(escrow, "ZeroAmount");
      await expect(c.createJob(ethers.ZeroAddress, DESC, ok, { value: ONE })).to.be.revertedWithCustomError(escrow, "ZeroAddress");
      await expect(c.createJob(client.address, DESC, ok, { value: ONE })).to.be.revertedWithCustomError(escrow, "SelfDealing");
      await expect(c.createJob(freelancer.address, DESC, now, { value: ONE })).to.be.revertedWithCustomError(escrow, "InvalidDeadline");
      await expect(c.createJob(freelancer.address, ethers.ZeroHash, ok, { value: ONE })).to.be.revertedWithCustomError(escrow, "EmptyHash");
    });

    it("任务编号递增，互不影响", async () => {
      const { escrow, client, freelancer, stranger } = await loadFixture(deployFixture);
      const deadline = BigInt(await time.latest()) + BigInt(DAY);
      await escrow.connect(client).createJob(freelancer.address, DESC, deadline, { value: ONE });
      await escrow.connect(client).createJob(stranger.address, DESC, deadline, { value: 2n * ONE });
      expect((await escrow.getJob(1n)).freelancer).to.equal(freelancer.address);
      expect((await escrow.getJob(2n)).amount).to.equal(2n * ONE);
    });

    it("读取不存在的任务会 revert", async () => {
      const { escrow } = await loadFixture(deployFixture);
      await expect(escrow.getJob(99n)).to.be.revertedWithCustomError(escrow, "JobNotFound");
    });
  });

  describe("submitWork", () => {
    it("接单方提交成果", async () => {
      const { escrow, freelancer, jobId } = await loadFixture(createdJobFixture);
      await expect(escrow.connect(freelancer).submitWork(jobId, WORK))
        .to.emit(escrow, "WorkSubmitted").withArgs(jobId, WORK);
      const job = await escrow.getJob(jobId);
      expect(job.status).to.equal(Status.Submitted);
      expect(job.workHash).to.equal(WORK);
      expect(job.submittedAt).to.be.gt(0n);
    });

    it("只有指定的接单方可以提交", async () => {
      const { escrow, client, stranger, jobId } = await loadFixture(createdJobFixture);
      await expect(escrow.connect(client).submitWork(jobId, WORK)).to.be.revertedWithCustomError(escrow, "NotFreelancer");
      await expect(escrow.connect(stranger).submitWork(jobId, WORK)).to.be.revertedWithCustomError(escrow, "NotFreelancer");
    });

    it("截止后不能提交；不能重复提交；哈希不能为空", async () => {
      const { escrow, freelancer, deadline, jobId } = await loadFixture(createdJobFixture);
      await expect(escrow.connect(freelancer).submitWork(jobId, ethers.ZeroHash)).to.be.revertedWithCustomError(escrow, "EmptyHash");
      await escrow.connect(freelancer).submitWork(jobId, WORK);
      await expect(escrow.connect(freelancer).submitWork(jobId, WORK))
        .to.be.revertedWithCustomError(escrow, "InvalidStatus").withArgs(Status.Submitted);

      const ctx = await loadFixture(createdJobFixture);
      await time.increaseTo(deadline + 1n);
      await expect(ctx.escrow.connect(ctx.freelancer).submitWork(ctx.jobId, WORK))
        .to.be.revertedWithCustomError(ctx.escrow, "DeadlineExpired");
    });
  });

  describe("approveWork：正常放款", () => {
    it("放款给接单方、扣 1% 手续费、更新双方信誉", async () => {
      const { escrow, registry, client, freelancer, jobId } = await loadFixture(submittedJobFixture);
      const fee = (ONE * FEE_BPS) / 10_000n;
      const payout = ONE - fee;

      const tx = await escrow.connect(client).approveWork(jobId);
      await expect(tx).to.emit(escrow, "PaymentReleased").withArgs(jobId, freelancer.address, payout, fee);
      await expect(tx).to.changeEtherBalances([escrow, freelancer], [-payout, payout]);

      expect((await escrow.getJob(jobId)).status).to.equal(Status.Completed);
      expect(await escrow.accruedFees()).to.equal(fee);
      // 合约余额只剩手续费
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(fee);

      for (const user of [client, freelancer]) {
        const s = await registry.getStats(user.address);
        expect(s.completedJobs).to.equal(1n);
        expect(s.totalVolume).to.equal(ONE);
        expect(s.disputesWon).to.equal(0n);
        expect(s.disputesLost).to.equal(0n);
      }
    });

    it("只有发布方能确认；未提交时不能确认；不能重复放款", async () => {
      const created = await loadFixture(createdJobFixture);
      await expect(created.escrow.connect(created.client).approveWork(created.jobId))
        .to.be.revertedWithCustomError(created.escrow, "InvalidStatus").withArgs(Status.Funded);

      const { escrow, client, freelancer, stranger, jobId } = await loadFixture(submittedJobFixture);
      await expect(escrow.connect(freelancer).approveWork(jobId)).to.be.revertedWithCustomError(escrow, "NotClient");
      await expect(escrow.connect(stranger).approveWork(jobId)).to.be.revertedWithCustomError(escrow, "NotClient");
      await escrow.connect(client).approveWork(jobId);
      await expect(escrow.connect(client).approveWork(jobId))
        .to.be.revertedWithCustomError(escrow, "InvalidStatus").withArgs(Status.Completed);
    });

    it("手续费为 0 时全额放款", async () => {
      const ctx = await loadFixture(submittedJobFixture);
      await ctx.escrow.setFeeBps(0);
      await expect(ctx.escrow.connect(ctx.client).approveWork(ctx.jobId))
        .to.changeEtherBalance(ctx.freelancer, ONE);
      expect(await ctx.escrow.accruedFees()).to.equal(0n);
    });
  });

  describe("claimPayment：发布方不响应", () => {
    it("等待期内不能领取，期满后可领取", async () => {
      const { escrow, freelancer, jobId } = await loadFixture(submittedJobFixture);
      await expect(escrow.connect(freelancer).claimPayment(jobId))
        .to.be.revertedWithCustomError(escrow, "ReviewPeriodNotOver");

      await time.increase(3 * DAY);
      const fee = (ONE * FEE_BPS) / 10_000n;
      await expect(escrow.connect(freelancer).claimPayment(jobId))
        .to.changeEtherBalance(freelancer, ONE - fee);
      expect((await escrow.getJob(jobId)).status).to.equal(Status.Completed);
    });

    it("只有接单方能领取；未提交时不能领取", async () => {
      const created = await loadFixture(createdJobFixture);
      await expect(created.escrow.connect(created.freelancer).claimPayment(created.jobId))
        .to.be.revertedWithCustomError(created.escrow, "InvalidStatus").withArgs(Status.Funded);

      const { escrow, client, jobId } = await loadFixture(submittedJobFixture);
      await time.increase(3 * DAY);
      await expect(escrow.connect(client).claimPayment(jobId)).to.be.revertedWithCustomError(escrow, "NotFreelancer");
    });

    it("等待期内发起争议后，不能再自行领取", async () => {
      const { escrow, client, freelancer, jobId } = await loadFixture(submittedJobFixture);
      await escrow.connect(client).raiseDispute(jobId);
      await time.increase(5 * DAY);
      await expect(escrow.connect(freelancer).claimPayment(jobId))
        .to.be.revertedWithCustomError(escrow, "InvalidStatus").withArgs(Status.Disputed);
    });
  });

  describe("refundExpired：超时退款", () => {
    it("截止后发布方取回全部资金（不收手续费）", async () => {
      const { escrow, client, deadline, jobId } = await loadFixture(createdJobFixture);
      await expect(escrow.connect(client).refundExpired(jobId))
        .to.be.revertedWithCustomError(escrow, "DeadlineNotReached");

      await time.increaseTo(deadline + 1n);
      const tx = await escrow.connect(client).refundExpired(jobId);
      await expect(tx).to.emit(escrow, "JobRefunded").withArgs(jobId, client.address, ONE);
      await expect(tx).to.changeEtherBalances([escrow, client], [-ONE, ONE]);
      expect((await escrow.getJob(jobId)).status).to.equal(Status.Refunded);
      expect(await escrow.accruedFees()).to.equal(0n);
    });

    it("只有发布方能退款；已提交成果的任务不能退款；不能重复退款", async () => {
      const a = await loadFixture(createdJobFixture);
      await time.increaseTo(a.deadline + 1n);
      await expect(a.escrow.connect(a.freelancer).refundExpired(a.jobId)).to.be.revertedWithCustomError(a.escrow, "NotClient");
      await a.escrow.connect(a.client).refundExpired(a.jobId);
      await expect(a.escrow.connect(a.client).refundExpired(a.jobId))
        .to.be.revertedWithCustomError(a.escrow, "InvalidStatus").withArgs(Status.Refunded);

      const b = await loadFixture(submittedJobFixture);
      await time.increaseTo(b.deadline + 1n);
      await expect(b.escrow.connect(b.client).refundExpired(b.jobId))
        .to.be.revertedWithCustomError(b.escrow, "InvalidStatus").withArgs(Status.Submitted);
    });
  });

  describe("争议与仲裁", () => {
    it("双方都可以发起争议，外人不行", async () => {
      const a = await loadFixture(submittedJobFixture);
      await expect(a.escrow.connect(a.stranger).raiseDispute(a.jobId)).to.be.revertedWithCustomError(a.escrow, "NotParty");
      await expect(a.escrow.connect(a.freelancer).raiseDispute(a.jobId))
        .to.emit(a.escrow, "DisputeRaised").withArgs(a.jobId, a.freelancer.address);
      expect((await a.escrow.getJob(a.jobId)).status).to.equal(Status.Disputed);

      const b = await loadFixture(submittedJobFixture);
      await expect(b.escrow.connect(b.client).raiseDispute(b.jobId))
        .to.emit(b.escrow, "DisputeRaised").withArgs(b.jobId, b.client.address);
    });

    it("未提交成果、或已放款后不能发起争议", async () => {
      const a = await loadFixture(createdJobFixture);
      await expect(a.escrow.connect(a.client).raiseDispute(a.jobId))
        .to.be.revertedWithCustomError(a.escrow, "InvalidStatus").withArgs(Status.Funded);

      const b = await loadFixture(submittedJobFixture);
      await b.escrow.connect(b.client).approveWork(b.jobId);
      await expect(b.escrow.connect(b.client).raiseDispute(b.jobId))
        .to.be.revertedWithCustomError(b.escrow, "InvalidStatus").withArgs(Status.Completed);
    });

    it("仲裁判接单方胜：放款（扣手续费），记录胜负", async () => {
      const { escrow, registry, arbitrator, client, freelancer, jobId } = await loadFixture(disputedJobFixture);
      const fee = (ONE * FEE_BPS) / 10_000n;
      const tx = await escrow.connect(arbitrator).resolveDispute(jobId, true);
      await expect(tx).to.emit(escrow, "DisputeResolved").withArgs(jobId, freelancer.address, arbitrator.address, ONE - fee, fee);
      await expect(tx).to.changeEtherBalance(freelancer, ONE - fee);

      expect((await escrow.getJob(jobId)).status).to.equal(Status.Resolved);
      expect(await escrow.accruedFees()).to.equal(fee);
      expect((await registry.getStats(freelancer.address)).disputesWon).to.equal(1n);
      expect((await registry.getStats(client.address)).disputesLost).to.equal(1n);
      // 争议不计入"成功完成"
      expect((await registry.getStats(freelancer.address)).completedJobs).to.equal(0n);
    });

    it("仲裁判发布方胜：全额退款，不收手续费", async () => {
      const { escrow, registry, arbitrator, client, freelancer, jobId } = await loadFixture(disputedJobFixture);
      const tx = await escrow.connect(arbitrator).resolveDispute(jobId, false);
      await expect(tx).to.emit(escrow, "DisputeResolved").withArgs(jobId, client.address, arbitrator.address, ONE, 0n);
      await expect(tx).to.changeEtherBalance(client, ONE);
      expect(await escrow.accruedFees()).to.equal(0n);
      expect((await registry.getStats(client.address)).disputesWon).to.equal(1n);
      expect((await registry.getStats(freelancer.address)).disputesLost).to.equal(1n);
    });

    it("只有仲裁人能裁决；只能裁决处于争议中的任务；不能重复裁决", async () => {
      const { escrow, arbitrator, client, stranger, jobId } = await loadFixture(disputedJobFixture);
      await expect(escrow.connect(stranger).resolveDispute(jobId, true)).to.be.revertedWithCustomError(escrow, "NotArbitrator");
      await expect(escrow.connect(client).resolveDispute(jobId, false)).to.be.revertedWithCustomError(escrow, "NotArbitrator");
      await escrow.connect(arbitrator).resolveDispute(jobId, true);
      await expect(escrow.connect(arbitrator).resolveDispute(jobId, true))
        .to.be.revertedWithCustomError(escrow, "InvalidStatus").withArgs(Status.Resolved);

      const s = await loadFixture(submittedJobFixture);
      await expect(s.escrow.connect(s.arbitrator).resolveDispute(s.jobId, true))
        .to.be.revertedWithCustomError(s.escrow, "InvalidStatus").withArgs(Status.Submitted);
    });

    it("仲裁人不能是该任务的当事人", async () => {
      const { escrow, owner, client, freelancer, arbitrator } = await loadFixture(deployFixture);
      const ARB = await escrow.ARBITRATOR_ROLE();
      // 把 client 也设为仲裁人，再让 client 参与的任务进入争议
      await escrow.connect(owner).grantRole(ARB, client.address);
      const deadline = BigInt(await time.latest()) + BigInt(DAY);
      await escrow.connect(client).createJob(freelancer.address, DESC, deadline, { value: ONE });
      await escrow.connect(freelancer).submitWork(1n, WORK);
      await escrow.connect(client).raiseDispute(1n);
      await expect(escrow.connect(client).resolveDispute(1n, false))
        .to.be.revertedWithCustomError(escrow, "ArbitratorIsParty");
      await expect(escrow.connect(freelancer).resolveDispute(1n, true))
        .to.be.revertedWithCustomError(escrow, "NotArbitrator");
      // 独立仲裁人可以正常裁决
      await escrow.connect(arbitrator).resolveDispute(1n, false);
    });

    it("任何持有仲裁人角色的账号都能裁决，事件记录是谁裁的", async () => {
      const { escrow, owner, client, freelancer, arbitrator, treasury } = await loadFixture(submittedJobFixture);
      const ARB = await escrow.ARBITRATOR_ROLE();
      await escrow.connect(owner).grantRole(ARB, treasury.address); // 第二位仲裁人
      await escrow.connect(client).raiseDispute(1n);
      await expect(escrow.connect(treasury).resolveDispute(1n, true))
        .to.emit(escrow, "DisputeResolved")
        .withArgs(1n, freelancer.address, treasury.address, ONE - (ONE * FEE_BPS) / 10_000n, (ONE * FEE_BPS) / 10_000n);
      // 第一位仲裁人此时不能再裁同一个任务
      await expect(escrow.connect(arbitrator).resolveDispute(1n, false))
        .to.be.revertedWithCustomError(escrow, "InvalidStatus").withArgs(Status.Resolved);
    });

    it("被撤销的仲裁人不能再裁决", async () => {
      const { escrow, owner, arbitrator, treasury, jobId } = await loadFixture(disputedJobFixture);
      const ARB = await escrow.ARBITRATOR_ROLE();
      await escrow.connect(owner).grantRole(ARB, treasury.address);
      await escrow.connect(owner).revokeRole(ARB, arbitrator.address);
      await expect(escrow.connect(arbitrator).resolveDispute(jobId, true))
        .to.be.revertedWithCustomError(escrow, "NotArbitrator");
      await escrow.connect(treasury).resolveDispute(jobId, true);
    });
  });

  describe("管理功能", () => {
    it("管理员可以改费率，其他人不行，费率有上限", async () => {
      const { escrow, stranger } = await loadFixture(deployFixture);
      await expect(escrow.connect(stranger).setFeeBps(10))
        .to.be.revertedWithCustomError(escrow, "AccessControlUnauthorizedAccount");
      await expect(escrow.setFeeBps(501)).to.be.revertedWithCustomError(escrow, "FeeTooHigh");
      await expect(escrow.setFeeBps(250)).to.emit(escrow, "FeeChanged").withArgs(250n);
      expect(await escrow.feeBps()).to.equal(250n);
    });

    it("只有管理员能增减仲裁人；零地址被拒绝；名单可查询", async () => {
      const { escrow, owner, stranger, arbitrator, treasury } = await loadFixture(deployFixture);
      const ARB = await escrow.ARBITRATOR_ROLE();
      await expect(escrow.connect(stranger).grantRole(ARB, stranger.address))
        .to.be.revertedWithCustomError(escrow, "AccessControlUnauthorizedAccount");
      // 仲裁人自己也不能随意扩权
      await expect(escrow.connect(arbitrator).grantRole(ARB, stranger.address))
        .to.be.revertedWithCustomError(escrow, "AccessControlUnauthorizedAccount");
      await expect(escrow.connect(owner).grantRole(ARB, ethers.ZeroAddress))
        .to.be.revertedWithCustomError(escrow, "ZeroAddress");

      await expect(escrow.connect(owner).grantRole(ARB, treasury.address))
        .to.emit(escrow, "RoleGranted").withArgs(ARB, treasury.address, owner.address);
      expect(await escrow.arbitrators()).to.deep.equal([arbitrator.address, treasury.address]);
      await expect(escrow.connect(owner).revokeRole(ARB, arbitrator.address))
        .to.emit(escrow, "RoleRevoked").withArgs(ARB, arbitrator.address, owner.address);
      expect(await escrow.arbitrators()).to.deep.equal([treasury.address]);
    });

    it("永远保留至少一名仲裁人和一名管理员", async () => {
      const { escrow, owner, arbitrator, treasury } = await loadFixture(deployFixture);
      const ARB = await escrow.ARBITRATOR_ROLE();
      const ADMIN = await escrow.DEFAULT_ADMIN_ROLE();
      // 最后一名仲裁人不能被撤销，也不能自己放弃
      await expect(escrow.connect(owner).revokeRole(ARB, arbitrator.address))
        .to.be.revertedWithCustomError(escrow, "LastArbitrator");
      await expect(escrow.connect(arbitrator).renounceRole(ARB, arbitrator.address))
        .to.be.revertedWithCustomError(escrow, "LastArbitrator");
      // 最后一名管理员不能放弃
      await expect(escrow.connect(owner).renounceRole(ADMIN, owner.address))
        .to.be.revertedWithCustomError(escrow, "LastAdmin");
      // 先交接再离开：新增管理员后，原管理员可以放弃
      await escrow.connect(owner).grantRole(ADMIN, treasury.address);
      await escrow.connect(owner).renounceRole(ADMIN, owner.address);
      expect(await escrow.admins()).to.deep.equal([treasury.address]);
      // 对没有该角色的账号撤销是无害的空操作，不会误报
      await escrow.connect(treasury).revokeRole(ARB, owner.address);
    });

    it("管理员无法动用托管资金：合约里没有任何函数能把任务金额转给管理员", async () => {
      const { escrow, owner } = await loadFixture(submittedJobFixture);
      // 提取手续费只能取 accruedFees；此时没有手续费
      await expect(escrow.connect(owner).withdrawFees(owner.address)).to.be.revertedWithCustomError(escrow, "NoFees");
      // 管理员不是当事人，不能确认放款或退款
      await expect(escrow.connect(owner).approveWork(1n)).to.be.revertedWithCustomError(escrow, "NotClient");
      await expect(escrow.connect(owner).refundExpired(1n)).to.be.revertedWithCustomError(escrow, "NotClient");
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(ONE);
    });

    it("提取手续费：金额正确、清零、权限、空提取", async () => {
      const { escrow, client, stranger, treasury } = await loadFixture(submittedJobFixture);
      await expect(escrow.withdrawFees(treasury.address)).to.be.revertedWithCustomError(escrow, "NoFees");

      await escrow.connect(client).approveWork(1n);
      const fee = (ONE * FEE_BPS) / 10_000n;

      await expect(escrow.connect(stranger).withdrawFees(treasury.address)).to.be.revertedWithCustomError(escrow, "AccessControlUnauthorizedAccount");
      await expect(escrow.withdrawFees(ethers.ZeroAddress)).to.be.revertedWithCustomError(escrow, "ZeroAddress");
      const tx = await escrow.withdrawFees(treasury.address);
      await expect(tx).to.emit(escrow, "FeesWithdrawn").withArgs(treasury.address, fee);
      await expect(tx).to.changeEtherBalances([escrow, treasury], [-fee, fee]);
      expect(await escrow.accruedFees()).to.equal(0n);
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(0n);
    });

    it("修改费率只影响之后放款的任务", async () => {
      const ctx = await loadFixture(submittedJobFixture);
      await ctx.escrow.setFeeBps(500);
      const fee = (ONE * 500n) / 10_000n;
      await expect(ctx.escrow.connect(ctx.client).approveWork(ctx.jobId))
        .to.changeEtherBalance(ctx.freelancer, ONE - fee);
    });
  });

  describe("安全性", () => {
    it("重入攻击：收到退款时再次调用 refundExpired 会失败，资金只发放一次", async () => {
      const { escrow, freelancer } = await loadFixture(deployFixture);
      const Attacker = await ethers.getContractFactory("ReentrancyAttacker");
      const attacker = await Attacker.deploy(await escrow.getAddress());

      // 攻击合约既发布任务，又为另一个任务预留资金，用来观察是否被多取
      const deadline = BigInt(await time.latest()) + BigInt(DAY);
      await attacker.createJobAsClient(freelancer.address, DESC, deadline, { value: ONE });
      await attacker.createJobAsClient(freelancer.address, DESC, deadline, { value: ONE });

      await time.increaseTo(deadline + 1n);
      await attacker.refund(1n);

      expect(await attacker.attempted()).to.equal(true);
      expect(await attacker.reentrySucceeded()).to.equal(false);
      // 合约里仍保留第二个任务的 1 ETH，没有被多取
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(ONE);
      expect(await ethers.provider.getBalance(await attacker.getAddress())).to.equal(ONE);
    });

    it("收款方拒收 ETH 时整笔交易回滚，状态不变", async () => {
      const { escrow, freelancer } = await loadFixture(deployFixture);
      const Attacker = await ethers.getContractFactory("ReentrancyAttacker");
      const attacker = await Attacker.deploy(await escrow.getAddress());
      const deadline = BigInt(await time.latest()) + BigInt(DAY);
      await attacker.createJobAsClient(freelancer.address, DESC, deadline, { value: ONE });
      await attacker.setRejectEth(true);

      await time.increaseTo(deadline + 1n);
      await expect(attacker.refund(1n)).to.be.reverted;
      expect((await escrow.getJob(1n)).status).to.equal(Status.Funded);
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(ONE);
    });

    it("记账守恒：合约余额 = 未结束任务的托管额 + 已累计手续费", async () => {
      const { escrow, client, freelancer, arbitrator } = await loadFixture(deployFixture);
      const deadline = BigInt(await time.latest()) + BigInt(7 * DAY);
      const amounts = [ONE, 2n * ONE, 3n * ONE];
      for (const a of amounts) {
        await escrow.connect(client).createJob(freelancer.address, DESC, deadline, { value: a });
      }
      // 任务1：正常完成；任务2：争议后仲裁给发布方；任务3：保持 Funded
      await escrow.connect(freelancer).submitWork(1n, WORK);
      await escrow.connect(client).approveWork(1n);
      await escrow.connect(freelancer).submitWork(2n, WORK);
      await escrow.connect(freelancer).raiseDispute(2n);
      await escrow.connect(arbitrator).resolveDispute(2n, false);

      const open = amounts[2];
      const fees = await escrow.accruedFees();
      expect(await ethers.provider.getBalance(await escrow.getAddress())).to.equal(open + fees);
    });

    it("操作不存在的任务一律 revert", async () => {
      const { escrow, client } = await loadFixture(deployFixture);
      await expect(escrow.connect(client).submitWork(5n, WORK)).to.be.revertedWithCustomError(escrow, "JobNotFound");
      await expect(escrow.connect(client).approveWork(5n)).to.be.revertedWithCustomError(escrow, "JobNotFound");
      await expect(escrow.connect(client).claimPayment(5n)).to.be.revertedWithCustomError(escrow, "JobNotFound");
      await expect(escrow.connect(client).refundExpired(5n)).to.be.revertedWithCustomError(escrow, "JobNotFound");
      await expect(escrow.connect(client).raiseDispute(5n)).to.be.revertedWithCustomError(escrow, "JobNotFound");
      await expect(escrow.connect(client).resolveDispute(5n, true)).to.be.revertedWithCustomError(escrow, "JobNotFound");
    });
  });
});
