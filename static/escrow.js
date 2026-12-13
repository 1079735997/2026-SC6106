// Escrow 页面逻辑：连接 MetaMask，通过 web3.js 调用合约；任务列表和链下内容来自 Flask 后端 /api。
// 所有用户输入的内容（标题、描述、交付说明）都只用 textContent 渲染，不会被当成 HTML 执行。

const ERROR_HINTS = {
    NotClient: "Only the client of this job can do that.",
    NotFreelancer: "Only the freelancer of this job can do that.",
    NotParty: "Only the client or the freelancer can do that.",
    NotArbitrator: "Only an account with the arbitrator role can rule on disputes.",
    ArbitratorIsParty: "An arbitrator cannot rule on a job they are a party to. Switch to another arbitrator account.",
    AccessControlUnauthorizedAccount: "Only an admin can do that. Switch to the admin account in your wallet.",
    LastArbitrator: "At least one arbitrator must remain. Add another arbitrator first.",
    LastAdmin: "At least one admin must remain.",
    ZeroAmount: "The payment must be greater than zero.",
    ZeroAddress: "An address is missing.",
    SelfDealing: "You cannot hire yourself.",
    InvalidDeadline: "The deadline must be in the future.",
    DeadlineExpired: "The deadline has passed; work can no longer be submitted.",
    DeadlineNotReached: "The deadline has not passed yet, so a refund is not available.",
    ReviewPeriodNotOver: "The 3-day review period is not over yet.",
    EmptyHash: "Content hash is empty.",
    InvalidStatus: "The job is not in the right state for this action. Refresh and try again.",
    JobNotFound: "This job does not exist on the connected network.",
    TransferFailed: "The ETH transfer failed.",
    NoFees: "There are no fees to withdraw.",
    FeeTooHigh: "Fee is above the 5% cap.",
};

let loadSeq = 0;        // 只采用最新一次 loadJobs 的结果，避免过期响应覆盖新数据
let lastJobsSignature = ""; // 数据没变时不重新渲染，避免打断用户输入

const state = {
    cfg: null,          // /api/config
    roles: { isAdmin: false, isArbitrator: false }, // 当前账号在合约里的角色（读链上，不是前端自己判断）
    web3: null,
    contract: null,
    account: null,
    walletChainId: null,
    filter: "all",
    busy: false,
};

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
        if (value === false || value == null) continue;
        if (key === "class") node.className = value;
        else if (key.startsWith("on")) node.addEventListener(key.slice(2).toLowerCase(), value);
        else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat()) {
        if (child === false || child == null) continue;
        node.append(child instanceof Node ? child : String(child));
    }
    return node;
}

const short = (value) => (value ? value.slice(0, 6) + "…" + value.slice(-4) : "");
const fmtTime = (ts) => (ts ? new Date(ts * 1000).toLocaleString() : "—");
const same = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase();

function showMessage(text, kind = "info") {
    const box = $("message");
    box.textContent = text;
    box.className = "message " + kind;
    box.hidden = !text;
}

function describeError(error) {
    if (!error) return "Unknown error.";
    if (error.code === 4001 || /user (rejected|denied)/i.test(error.message || "")) {
        return "The request was cancelled in your wallet.";
    }
    const text = (error.message || "") + " " + JSON.stringify(error.data || "");
    for (const [name, hint] of Object.entries(ERROR_HINTS)) {
        if (text.includes(name)) return hint;
    }
    return error.message || String(error);
}

async function api(path, options = {}) {
    const response = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
        body: options.body ? JSON.stringify(options.body) : undefined,
    });
    let data = {};
    try { data = await response.json(); } catch (_) { /* 非 JSON 响应 */ }
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
}

// ---------------------------------------------------------------- 钱包
function isOnRightChain() {
    return state.cfg && state.walletChainId !== null && Number(state.walletChainId) === Number(state.cfg.chainId);
}

async function readWalletChain() {
    if (!window.ethereum) return;
    state.walletChainId = parseInt(await window.ethereum.request({ method: "eth_chainId" }), 16);
}

function updateWalletUi() {
    const connected = !!state.account;
    $("wallet-info").textContent = connected ? short(state.account) : "Wallet not connected";
    $("connect-btn").hidden = connected;

    const badges = $("role-badges");
    badges.replaceChildren();
    if (connected && state.cfg) {
        if (state.roles.isAdmin) badges.append(el("span", { class: "badge owner" }, "Admin"));
        if (state.roles.isArbitrator) badges.append(el("span", { class: "badge arb" }, "Arbitrator"));
        if (!state.roles.isAdmin && !state.roles.isArbitrator) badges.append(el("span", { class: "badge" }, "User"));
    }

    const warn = $("network-warning");
    if (connected && state.cfg && !isOnRightChain()) {
        $("network-warning-text").textContent =
            `Your wallet is on chain ${state.walletChainId}, but this app uses chain ${state.cfg.chainId} (${state.cfg.network}).`;
        warn.hidden = false;
    } else {
        warn.hidden = true;
    }

    $("create-btn").disabled = !(connected && isOnRightChain()) || state.busy;
    $("admin-panel").hidden = !(connected && state.cfg && state.roles.isAdmin);
}

// 页面启动时先读取 /api/config；在它读完之前点"Connect"也要等，否则会在没有合约信息的状态下连上钱包
let markConfigReady;
const configReady = new Promise((resolve) => { markConfigReady = resolve; });

async function connectWallet() {
    await configReady;
    if (!window.ethereum) {
        showMessage("No Ethereum wallet found. Install MetaMask and reload the page.", "error");
        return;
    }
    try {
        const accounts = await window.ethereum.request({ method: "eth_requestAccounts" });
        await setAccount(accounts[0]);
        showMessage("");
    } catch (error) {
        showMessage(describeError(error), "error");
    }
}

async function setAccount(account) {
    await readWalletChain();   // 先读钱包所在链，再设账号，避免别处刷新界面时看到"已连接但链未知"的中间状态
    state.account = account || null;
    state.roles = { isAdmin: false, isArbitrator: false }; // 换账号后先按普通用户显示，等链上角色读回来再更新
    if (state.account && state.cfg && state.cfg.contractDeployed) {
        state.web3 = new window.Web3(window.ethereum);
        state.contract = new state.web3.eth.Contract(state.cfg.escrow.abi, state.cfg.escrow.address);
    }
    await loadRoles();
    await Promise.all([loadReputation(), loadAdmin(), loadJobs()]);
}

// 角色只存在链上：切换 MetaMask 账号后，重新读取这个账号是管理员、仲裁人还是普通用户
let roleSeq = 0;
async function loadRoles() {
    const seq = ++roleSeq;
    const account = state.account;
    let roles = { isAdmin: false, isArbitrator: false };
    if (account && state.cfg && state.cfg.contractDeployed) {
        try {
            const r = await api(`/api/roles/${account}`);
            roles = { isAdmin: !!r.isAdmin, isArbitrator: !!r.isArbitrator };
        } catch (_) { /* 节点暂时不可用时按普通用户显示，链上权限不受影响 */ }
    }
    if (seq !== roleSeq || account !== state.account) return; // 期间已切换账号或有更新的请求
    state.roles = roles;
    updateWalletUi();
}

async function switchNetwork() {
    const chainIdHex = "0x" + Number(state.cfg.chainId).toString(16);
    try {
        await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: chainIdHex }] });
    } catch (error) {
        if (error.code === 4902 && Number(state.cfg.chainId) === 31337) {
            await window.ethereum.request({
                method: "wallet_addEthereumChain",
                params: [{
                    chainId: chainIdHex,
                    chainName: "Hardhat Local",
                    nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
                    rpcUrls: ["http://127.0.0.1:8545"],
                }],
            });
        } else {
            showMessage(describeError(error), "error");
        }
    }
}

// ---------------------------------------------------------------- 发交易
function setBusy(busy) {
    state.busy = busy;
    document.querySelectorAll("button[data-tx]").forEach((b) => (b.disabled = busy || b.dataset.locked === "1"));
    updateWalletUi();
}

async function runTx(label, makeTx) {
    if (state.busy) return false;
    if (!state.account) { showMessage("Connect your wallet first.", "error"); return false; }
    if (!isOnRightChain()) { showMessage("Switch your wallet to the correct network first.", "error"); return false; }
    setBusy(true);
    showMessage(`${label}: confirm the transaction in your wallet…`, "info");
    try {
        const receipt = await makeTx();
        showMessage(`${label}: confirmed (tx ${short(receipt.transactionHash)}).`, "success");
        await api("/api/sync", { method: "POST" }).catch(() => {});
        await loadRoles();
        await Promise.all([loadJobs(), loadStats(), loadReputation(), loadAdmin()]);
        return true;
    } catch (error) {
        showMessage(`${label} failed: ${describeError(error)}`, "error");
        return false;
    } finally {
        setBusy(false);
    }
}

async function createJob(event) {
    event.preventDefault();
    const title = $("title").value.trim();
    const description = $("description").value.trim();
    const freelancer = $("freelancer").value.trim();
    const amountText = $("amount").value.trim();
    const deadline = Math.floor(new Date($("deadline").value).getTime() / 1000);

    if (!window.Web3.utils.isAddress(freelancer)) return showMessage("Freelancer address is not valid.", "error");
    if (same(freelancer, state.account)) return showMessage("You cannot hire yourself.", "error");
    let wei;
    try { wei = window.Web3.utils.toWei(amountText, "ether"); } catch (_) { wei = "0"; }
    if (wei === "0") return showMessage("Enter a payment amount greater than zero.", "error");
    if (!Number.isFinite(deadline) || deadline <= Date.now() / 1000 + 60) {
        return showMessage("Pick a deadline at least a minute in the future.", "error");
    }

    const ok = await runTx("Create job", async () => {
        const { descriptionHash } = await api("/api/jobs/prepare", {
            method: "POST", body: { title, description, address: state.account },
        });
        return state.contract.methods.createJob(freelancer, descriptionHash, deadline)
            .send({ from: state.account, value: wei });
    });
    if (ok) {
        $("create-form").reset();
        setDefaultDeadline();
    }
}

async function submitWork(job, note) {
    if (!note.trim()) return showMessage("Describe what you are delivering first.", "error");
    await runTx(`Submit work for job #${job.id}`, async () => {
        const { workHash } = await api(`/api/jobs/${job.id}/delivery/prepare`, {
            method: "POST", body: { note: note.trim(), address: state.account },
        });
        return state.contract.methods.submitWork(job.id, workHash).send({ from: state.account });
    });
}

const simpleTx = (label, method, ...args) => () =>
    runTx(label, async () => state.contract.methods[method](...args).send({ from: state.account }));

// ---------------------------------------------------------------- 展示
function actionsFor(job) {
    const me = state.account;
    const isClient = same(me, job.client);
    const isFreelancer = same(me, job.freelancer);
    const isArbiter = state.roles.isArbitrator && !isClient && !isFreelancer;
    const now = Math.floor(Date.now() / 1000);
    const out = [];
    if (!me) return out;

    if (job.status === 1) {
        if (isFreelancer && now <= job.deadline) out.push({ type: "deliver" });
        if (isClient) {
            const ready = now > job.deadline;
            out.push({
                label: "Refund (deadline passed)", disabled: !ready,
                hint: ready ? "" : `Available after ${fmtTime(job.deadline)}`,
                run: simpleTx(`Refund job #${job.id}`, "refundExpired", job.id),
            });
        }
    }
    if (job.status === 2) {
        if (isClient) {
            out.push({
                label: "Approve & release payment", primary: true,
                confirm: "Release the payment to the freelancer? This cannot be undone.",
                run: simpleTx(`Approve job #${job.id}`, "approveWork", job.id),
            });
        }
        if (isFreelancer) {
            const ready = job.claimableAt && now >= job.claimableAt;
            out.push({
                label: "Claim payment", disabled: !ready,
                hint: ready ? "" : `Client review period ends ${fmtTime(job.claimableAt)}`,
                run: simpleTx(`Claim payment for job #${job.id}`, "claimPayment", job.id),
            });
        }
        if (isClient || isFreelancer) {
            out.push({
                label: "Raise dispute", danger: true,
                confirm: "Raise a dispute? The arbitrator will decide who receives the funds.",
                run: simpleTx(`Dispute job #${job.id}`, "raiseDispute", job.id),
            });
        }
    }
    if (job.status === 4 && isArbiter) {
        out.push({
            label: "Rule for freelancer (pay out)",
            confirm: "Rule in favour of the freelancer? Funds are paid to them (minus the platform fee).",
            run: simpleTx(`Rule for freelancer on job #${job.id}`, "resolveDispute", job.id, true),
        });
        out.push({
            label: "Rule for client (refund)", danger: true,
            confirm: "Rule in favour of the client? The full amount is refunded.",
            run: simpleTx(`Rule for client on job #${job.id}`, "resolveDispute", job.id, false),
        });
    }
    return out;
}

function renderActions(job) {
    const specs = actionsFor(job);
    if (!specs.length) return { node: null, needsAction: false };
    const box = el("div", { class: "actions" });
    let needsAction = false;

    for (const spec of specs) {
        if (spec.type === "deliver") {
            needsAction = true;
            const textarea = el("textarea", {
                class: "deliver", rows: "2", maxlength: "2000", "data-note-for": job.id,
                placeholder: "Describe or link your deliverable (stored off-chain, its hash goes on-chain)",
            });
            const button = el("button", { type: "button", class: "btn primary-lite", "data-tx": "1" }, "Submit work");
            button.addEventListener("click", () => submitWork(job, textarea.value));
            box.append(textarea, button);
            continue;
        }
        if (!spec.disabled) needsAction = needsAction || !!spec.primary || spec.label.startsWith("Rule");
        const button = el(
            "button",
            { type: "button", class: "btn" + (spec.danger ? " danger" : ""), "data-tx": "1", title: spec.hint || false },
            spec.label,
        );
        if (spec.disabled) { button.disabled = true; button.dataset.locked = "1"; }
        button.addEventListener("click", () => {
            if (spec.confirm && !window.confirm(spec.confirm)) return;
            spec.run();
        });
        box.append(button);
        if (spec.disabled && spec.hint) box.append(el("span", { class: "hint" }, spec.hint));
    }
    return { node: box, needsAction };
}

function renderJob(job) {
    const { node: actions, needsAction } = renderActions(job);
    const card = el("article", { class: "job" + (needsAction ? " needs-action" : ""), "data-job": job.id });

    card.append(
        el("div", { class: "job-head" },
            el("h3", { class: "job-title" },
                el("span", { class: "id" }, `#${job.id} `),
                job.title || "(description not available)",
                needsAction ? el("span", { class: "action-flag" }, "Action needed") : null),
            el("span", { class: `pill status-${job.status}` }, job.statusLabel)),
        el("div", { class: "job-desc" + (job.description ? "" : " missing") },
            job.description || "The description for this job was not registered with the backend."),
        el("div", { class: "meta" },
            el("div", {}, "Payment: ", el("b", {}, `${job.amountEth} ETH`)),
            el("div", {}, "Deadline: ", el("b", {}, fmtTime(job.deadline))),
            el("div", {}, "Client: ", el("b", { class: "mono" }, job.client), same(job.client, state.account) ? " (you)" : ""),
            el("div", {}, "Freelancer: ", el("b", { class: "mono" }, job.freelancer), same(job.freelancer, state.account) ? " (you)" : ""),
            job.submittedAt ? el("div", {}, "Submitted: ", el("b", {}, fmtTime(job.submittedAt))) : null,
            job.createdAt ? el("div", {}, "Created: ", el("b", {}, fmtTime(job.createdAt))) : null),
    );
    if (job.workNote) {
        card.append(el("div", { class: "note" }, el("span", { class: "k" }, "Delivery note"), job.workNote));
    }
    if (actions) card.append(actions);

    const history = el("div", { class: "history", hidden: true });
    const toggle = el("button", { type: "button", class: "btn small", style: "margin-top:10px" }, "History");
    toggle.addEventListener("click", async () => {
        if (!history.hidden) { history.hidden = true; return; }
        try {
            const data = await api(`/api/jobs/${job.id}`);
            history.replaceChildren(el("ul", {}, data.events.map((e) =>
                el("li", {}, `${fmtTime(e.timestamp)} — ${e.name} `, el("span", { class: "mono" }, `(block ${e.blockNumber}, tx ${short(e.txHash)})`)))));
            history.hidden = false;
        } catch (error) {
            showMessage(describeError(error), "error");
        }
    });
    card.append(toggle, history);
    return card;
}

function jobsQuery() {
    const params = new URLSearchParams();
    if (state.filter === "client" && state.account) params.set("client", state.account);
    if (state.filter === "freelancer" && state.account) params.set("freelancer", state.account);
    if (state.filter === "disputed") params.set("status", "disputed");
    return params.toString();
}

function captureDrafts() {
    const drafts = {};
    document.querySelectorAll("textarea[data-note-for]").forEach((t) => {
        if (t.value) drafts[t.dataset.noteFor] = t.value;
    });
    return drafts;
}

function restoreDrafts(drafts) {
    for (const [jobId, value] of Object.entries(drafts)) {
        const t = document.querySelector(`textarea[data-note-for="${CSS.escape(jobId)}"]`);
        if (t) t.value = value;
    }
}

async function loadJobs() {
    const seq = ++loadSeq;
    const box = $("jobs");
    if ((state.filter === "client" || state.filter === "freelancer") && !state.account) {
        lastJobsSignature = "";
        box.replaceChildren(el("div", { class: "empty" }, "Connect your wallet to use this filter."));
        return;
    }
    try {
        const data = await api("/api/jobs?" + jobsQuery());
        if (seq !== loadSeq) return; // 已经有更新的请求
        if (!data.synced) showMessage("The blockchain node is not reachable; showing the last synced data.", "error");

        // 按钮是否可用取决于当前时间，所以把“分钟”也算进签名
        const signature = JSON.stringify([state.account, state.filter, data.jobs, state.roles, Math.floor(Date.now() / 60000)]);
        if (signature === lastJobsSignature) return;
        lastJobsSignature = signature;

        if (!data.jobs.length) {
            box.replaceChildren(el("div", { class: "empty" }, "No jobs yet."));
            return;
        }
        const drafts = captureDrafts();
        box.replaceChildren(...data.jobs.map(renderJob));
        restoreDrafts(drafts);
    } catch (error) {
        if (seq !== loadSeq) return;
        lastJobsSignature = "";
        box.replaceChildren(el("div", { class: "empty" }, describeError(error)));
    }
}

async function loadStats() {
    try {
        const s = await api("/api/stats");
        const items = [
            ["Jobs", s.totalJobs],
            ["Total escrowed", `${s.totalEscrowedEth} ETH`],
            ["Paid out (completed)", `${s.completedVolumeEth} ETH`],
            ["Dispute rate", `${Math.round(s.disputeRate * 100)}%`],
            ["Avg. time to payment", s.avgSecondsToPayment == null ? "—" : formatDuration(s.avgSecondsToPayment)],
        ];
        $("stats").replaceChildren(...items.map(([k, v]) =>
            el("div", { class: "stat" }, el("div", { class: "v" }, v), el("div", { class: "k" }, k))));
    } catch (error) {
        $("stats").replaceChildren(el("div", { class: "hint" }, describeError(error)));
    }
}

function formatDuration(seconds) {
    if (seconds < 90) return `${seconds}s`;
    if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
    if (seconds < 172800) return `${(seconds / 3600).toFixed(1)} h`;
    return `${(seconds / 86400).toFixed(1)} days`;
}

async function loadReputation() {
    const box = $("reputation");
    if (!state.account) {
        box.textContent = "Connect your wallet to see your on-chain reputation.";
        return;
    }
    try {
        const r = await api(`/api/reputation/${state.account}`);
        const eth = window.Web3 ? window.Web3.utils.fromWei(r.totalVolumeWei, "ether") : r.totalVolumeWei;
        const cell = (k, v) => el("div", { class: "stat" }, el("div", { class: "v" }, v), el("div", { class: "k" }, k));
        box.replaceChildren(el("div", { class: "rep-grid" },
            cell("Completed jobs", r.completedJobs), cell("Volume (ETH)", eth),
            cell("Disputes won", r.disputesWon), cell("Disputes lost", r.disputesLost)));
    } catch (error) {
        box.textContent = describeError(error);
    }
}

async function loadAdmin() {
    if (!state.account || !state.cfg || !state.roles.isAdmin) return;
    try {
        const cfg = await api("/api/config");
        state.cfg = cfg;
        const fees = window.Web3.utils.fromWei(cfg.accruedFeesWei, "ether");
        $("admin-info").textContent = `Platform fee: ${cfg.feeBps / 100}% · Accrued fees: ${fees} ETH`;
        $("withdraw-btn").disabled = state.busy || cfg.accruedFeesWei === "0";
        renderRoleList("arbitrator", cfg.arbitrators);
        renderRoleList("admin", cfg.admins);
    } catch (error) {
        $("admin-info").textContent = describeError(error);
    }
}

// 仲裁人和管理员共用同一套"名单 + 添加 + 移除"界面，只是角色不同
const ROLE_UI = {
    arbitrator: { listId: "arbitrator-list", inputId: "arbitrator-input", roleMethod: "ARBITRATOR_ROLE", label: "arbitrator" },
    admin: { listId: "admin-list", inputId: "admin-input", roleMethod: "DEFAULT_ADMIN_ROLE", label: "admin" },
};

function renderRoleList(kind, list) {
    const ui = ROLE_UI[kind];
    const box = $(ui.listId);
    box.replaceChildren(...list.map((addr) => {
        const remove = el("button", { type: "button", class: "btn small", "data-tx": "1" }, "Remove");
        remove.disabled = state.busy || list.length <= 1; // 合约也不允许删掉最后一位
        remove.title = list.length <= 1 ? `At least one ${ui.label} must remain` : "";
        remove.addEventListener("click", () => changeRole(kind, addr, false));
        return el("li", {}, el("span", { class: "mono", title: addr }, short(addr)), same(addr, state.account) ? " (you)" : "", " ", remove);
    }));
}

async function changeRole(kind, address, grant) {
    const ui = ROLE_UI[kind];
    if (!window.Web3.utils.isAddress(address)) return showMessage(`The ${ui.label} address is not valid.`, "error");
    const verb = grant ? "Grant" : "Revoke";
    let question = `${verb} the ${ui.label} role ${grant ? "to" : "from"} ${address}?`;
    if (!grant && same(address, state.account)) question += "\nThis is your own account: you will lose access to the admin tools.";
    if (kind === "admin" && grant) question += "\nAdmins can add and remove other admins and arbitrators.";
    if (!window.confirm(question)) return;
    const ok = await runTx(`${verb} ${ui.label}`, async () => {
        const role = await state.contract.methods[ui.roleMethod]().call();
        const method = grant ? "grantRole" : "revokeRole";
        return state.contract.methods[method](role, address).send({ from: state.account });
    });
    if (ok && grant) $(ui.inputId).value = "";
}

async function withdrawFees() {
    if (!window.confirm("Withdraw all accrued fees to your wallet?")) return;
    await runTx("Withdraw fees", async () =>
        state.contract.methods.withdrawFees(state.account).send({ from: state.account }));
}

// ---------------------------------------------------------------- 启动
function setDefaultDeadline() {
    const d = new Date(Date.now() + 7 * 86400 * 1000);
    d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    $("deadline").value = d.toISOString().slice(0, 16);
}

function isEditing() {
    const active = document.activeElement;
    if (active && $("jobs").contains(active)) return true;
    return [...document.querySelectorAll("textarea[data-note-for]")].some((t) => t.value.trim());
}

async function init() {
    setDefaultDeadline();
    $("connect-btn").addEventListener("click", connectWallet);
    $("switch-btn").addEventListener("click", switchNetwork);
    $("create-form").addEventListener("submit", createJob);
    $("withdraw-btn").addEventListener("click", withdrawFees);
    $("grant-arbitrator-btn").addEventListener("click", () => changeRole("arbitrator", $("arbitrator-input").value.trim(), true));
    $("grant-admin-btn").addEventListener("click", () => changeRole("admin", $("admin-input").value.trim(), true));
    $("refresh-btn").addEventListener("click", () => Promise.all([loadJobs(), loadStats()]));
    document.querySelectorAll(".chip[data-filter]").forEach((chip) =>
        chip.addEventListener("click", () => {
            state.filter = chip.dataset.filter;
            document.querySelectorAll(".chip[data-filter]").forEach((c) => c.classList.toggle("active", c === chip));
            loadJobs();
        }));

    try {
        state.cfg = await api("/api/config");
    } catch (error) {
        showMessage(describeError(error), "error");
        $("jobs").replaceChildren(el("div", { class: "empty" }, "Contracts are not available."));
        markConfigReady();
        return;
    }
    markConfigReady();
    if (!state.cfg.rpcOnline) {
        showMessage("The blockchain node is not reachable. Start it with: npx hardhat node", "error");
    } else if (!state.cfg.contractDeployed) {
        showMessage("The contracts are not deployed on this chain. Run: npx hardhat run scripts/deploy.js --network localhost", "error");
    }

    if (window.ethereum) {
        window.ethereum.on("accountsChanged", (accounts) => setAccount(accounts[0]));
        window.ethereum.on("chainChanged", () => setAccount(state.account));
        const accounts = await window.ethereum.request({ method: "eth_accounts" }).catch(() => []);
        if (accounts.length) await setAccount(accounts[0]);
    }
    updateWalletUi();
    await Promise.all([loadJobs(), loadStats()]);

    setInterval(() => {
        if (document.hidden || state.busy || isEditing()) return;
        loadRoles();
        loadJobs();
        loadStats();
    }, 15000);
}

window.addEventListener("DOMContentLoaded", () => {
    init().catch((error) => showMessage(describeError(error), "error"));
});
