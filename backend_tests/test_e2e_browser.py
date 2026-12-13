"""端到端浏览器测试：真实的 Flask + 真实的 Hardhat 链 + 无头 Chrome。

用一个转发到本地链的“模拟钱包”代替 MetaMask（Hardhat 的账户是已解锁的，不需要签名弹窗），
其余代码路径（页面脚本、web3.js、后端 API、合约）都是真实的。

需要 Playwright 和一个 Chrome/Chromium：
    pip install playwright && playwright install chromium
没有安装时这些测试会自动跳过。环境变量：CHROME_PATH 指定浏览器可执行文件，WEB3_JS 指定本地 web3.min.js
（默认从 CDN 加载）。
"""
import os
import threading

import pytest
import requests
from web3 import Web3

from conftest import RPC

pw = pytest.importorskip("playwright.sync_api")
from werkzeug.serving import make_server  # noqa: E402

WALLET_SHIM = """
(() => {
  const ACCOUNT = "%(account)s";
  const CHAIN_ID = "%(chain_id)s";
  let connected = false;
  window.ethereum = {
    isMetaMask: true,
    request: async ({ method, params }) => {
      if (method === "eth_requestAccounts") { connected = true; return [ACCOUNT]; }
      if (method === "eth_accounts") return connected ? [ACCOUNT] : [];
      if (method === "eth_chainId") return CHAIN_ID;
      if (method === "wallet_switchEthereumChain") return null;
      return await window.__rpc(method, params || []);
    },
    on() {}, removeListener() {},
  };
})();
"""


def rpc_call(method, params):
    r = requests.post(RPC, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=30).json()
    if "error" in r:
        raise Exception(r["error"].get("message", "rpc error"))
    return r["result"]


@pytest.fixture()
def live_server(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(
                headless=True, executable_path=os.environ.get("CHROME_PATH") or None, args=["--no-sandbox"]
            )
        except Exception as exc:  # 没装浏览器
            pytest.skip(f"无法启动浏览器: {exc}")
        yield b
        b.close()


@pytest.fixture()
def open_page(browser, live_server):
    pages = []

    def _open(account=None, chain_id="0x7a69"):
        ctx = browser.new_context()
        page = ctx.new_page()
        page.on("dialog", lambda d: d.accept())
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.errors = errors
        web3_js = os.environ.get("WEB3_JS")
        if web3_js:
            page.route("**/cdn.jsdelivr.net/**", lambda route: route.fulfill(path=web3_js, content_type="application/javascript"))
        if account:
            page.expose_function("__rpc", rpc_call)
            page.add_init_script(WALLET_SHIM % {"account": account, "chain_id": chain_id})
        page.goto(live_server + "/escrow")
        pages.append(ctx)
        return page

    yield _open
    for c in pages:
        c.close()


def connect(page):
    page.click("#connect-btn")
    page.wait_for_selector("#connect-btn", state="hidden")


def wait_confirmed(page, text="confirmed"):
    try:
        page.wait_for_function(
            "(t) => { const m = document.getElementById('message'); return !m.hidden && m.classList.contains('success') && m.textContent.includes(t); }",
            arg=text,
            timeout=30000,
        )
    except pw.TimeoutError:  # 失败时把页面上实际显示的提示带出来，方便排查
        raise AssertionError(f"没有等到 {text!r}；页面提示: {page.inner_text('#message')!r}；脚本错误: {page.errors}")


def wait_status(page, job_id, status):
    """交易确认后，列表会随后刷新；等卡片显示出新状态。"""
    page.wait_for_function(
        "([id, s]) => { const c = document.querySelector(`article.job[data-job=\"${id}\"] .pill`); return c && c.textContent === s; }",
        arg=[job_id, status],
        timeout=15000,
    )


def create_job_in_ui(page, chain, title="Logo design", description="Design a logo", amount="0.5"):
    page.fill("#title", title)
    page.fill("#description", description)
    page.fill("#freelancer", chain.freelancer)
    page.fill("#amount", amount)
    page.click("#create-btn")
    wait_confirmed(page, "Create job: confirmed")
    # 成功后页面会清空表单并刷新列表；等它做完，免得下一次填表被清掉
    page.wait_for_function("document.getElementById('title').value === ''")


def card(page, job_id):
    return page.locator(f'article.job[data-job="{job_id}"]')


def test_read_only_mode_without_wallet(live_server, open_page):
    page = open_page()
    page.wait_for_selector("#stats .stat")
    assert "No jobs yet" in page.inner_text("#jobs")
    assert page.is_disabled("#create-btn")
    page.click("#connect-btn")
    assert "No Ethereum wallet" in page.inner_text("#message")
    assert page.errors == []


def test_wrong_network_blocks_actions(chain, open_page):
    page = open_page(account=chain.client, chain_id="0x1")
    connect(page)
    assert page.is_visible("#network-warning")
    assert page.is_disabled("#create-btn")


def test_happy_path_in_browser(chain, open_page):
    w3 = chain.w3
    client_page = open_page(account=chain.client)
    connect(client_page)
    assert client_page.inner_text("#wallet-info").startswith(chain.client[:6])
    assert not client_page.is_visible("#network-warning")

    # 1. 发布任务（描述里放 HTML，验证不会被当成代码执行）
    xss = "<img src=x onerror=\"window.__xss=1\"><b>bold</b>"
    create_job_in_ui(client_page, chain, title="Logo design", description=xss)
    c = card(client_page, 1)
    c.wait_for()
    assert "Funded" in c.inner_text()
    assert xss in c.inner_text()                          # 原样显示成文字
    assert client_page.evaluate("window.__xss") is None   # 没有被执行
    assert c.locator("img").count() == 0
    assert chain.escrow.functions.getJob(1).call()[2] == Web3.to_wei(0.5, "ether")

    # 2. 接单方登录，提交成果
    free_page = open_page(account=chain.freelancer)
    connect(free_page)
    free_page.click('.chip[data-filter="freelancer"]')
    fc = card(free_page, 1)
    fc.wait_for()
    assert "Action needed" in fc.inner_text()
    fc.locator("textarea[data-note-for]").fill("Final files: example.com/logo.zip")
    fc.get_by_role("button", name="Submit work").click()
    wait_confirmed(free_page, "Submit work for job #1: confirmed")
    wait_status(free_page, 1, "Submitted")
    assert "example.com/logo.zip" in card(free_page, 1).inner_text()

    # 3. 发布方确认放款
    client_page.click("#refresh-btn")
    cc = card(client_page, 1)
    cc.get_by_role("button", name="Approve & release payment").wait_for()
    before = w3.eth.get_balance(chain.freelancer)
    cc.get_by_role("button", name="Approve & release payment").click()
    wait_confirmed(client_page, "Approve job #1: confirmed")
    wait_status(client_page, 1, "Completed")
    assert w3.eth.get_balance(chain.freelancer) - before == Web3.to_wei(0.5, "ether") * 99 // 100

    # 4. 信誉和统计
    client_page.wait_for_function("document.getElementById('reputation').textContent.includes('Completed jobs')")
    assert client_page.locator("#reputation .stat").first.inner_text().startswith("1")
    assert "0.5 ETH" in client_page.inner_text("#stats")

    # 5. 历史记录
    card(client_page, 1).get_by_role("button", name="History").click()
    card(client_page, 1).locator(".history li").first.wait_for()
    history = card(client_page, 1).locator(".history").inner_text()
    assert "JobCreated" in history and "WorkSubmitted" in history and "PaymentReleased" in history
    assert client_page.errors == [] and free_page.errors == []


def test_dispute_and_arbitration_in_browser(chain, open_page):
    client_page = open_page(account=chain.client)
    connect(client_page)
    create_job_in_ui(client_page, chain, title="Disputed job", amount="1")

    free_page = open_page(account=chain.freelancer)
    connect(free_page)
    fc = card(free_page, 1)
    fc.wait_for()
    fc.locator("textarea[data-note-for]").fill("done")
    fc.get_by_role("button", name="Submit work").click()
    wait_confirmed(free_page, "Submit work for job #1: confirmed")

    client_page.click("#refresh-btn")
    card(client_page, 1).get_by_role("button", name="Raise dispute").click()
    wait_confirmed(client_page, "Dispute job #1: confirmed")
    wait_status(client_page, 1, "Disputed")

    # 当事人看不到裁决按钮
    assert card(client_page, 1).get_by_role("button", name="Rule for client (refund)").count() == 0

    arb_page = open_page(account=chain.arbitrator)
    connect(arb_page)
    assert "Arbitrator" in arb_page.inner_text("#role-badges")
    arb_page.click('.chip[data-filter="disputed"]')
    ac = card(arb_page, 1)
    ac.wait_for()
    assert "Action needed" in ac.inner_text()
    before = chain.w3.eth.get_balance(chain.client)
    ac.get_by_role("button", name="Rule for client (refund)").click()
    wait_confirmed(arb_page, "Rule for client on job #1: confirmed")
    assert chain.w3.eth.get_balance(chain.client) - before == Web3.to_wei(1, "ether")
    arb_page.click('.chip[data-filter="all"]')
    wait_status(arb_page, 1, "Resolved")


def test_wrong_role_sees_no_actions_and_errors_are_friendly(chain, open_page):
    client_page = open_page(account=chain.client)
    connect(client_page)
    create_job_in_ui(client_page, chain, title="First", amount="0.1")
    create_job_in_ui(client_page, chain, title="Second", amount="0.2")
    ids = client_page.eval_on_selector_all("article.job", "els => els.map(e => e.dataset.job)")
    assert ids == ["2", "1"]  # 新的在前
    assert "Second" in card(client_page, 2).inner_text()

    stranger_page = open_page(account=chain.stranger)
    connect(stranger_page)
    sc = card(stranger_page, 1)
    sc.wait_for()
    assert sc.locator("button", has_text="Approve").count() == 0
    assert sc.locator("textarea").count() == 0

    # 发布方在截止前点“退款”是禁用的
    cc = card(client_page, 1)
    assert cc.get_by_role("button", name="Refund (deadline passed)").is_disabled()

    # 表单校验
    client_page.fill("#title", "x")
    client_page.fill("#description", "y")
    client_page.fill("#freelancer", chain.client)  # 雇自己
    client_page.fill("#amount", "1")
    client_page.click("#create-btn")
    assert "cannot hire yourself" in client_page.inner_text("#message")
    client_page.fill("#freelancer", "0x123")
    client_page.click("#create-btn")
    assert "not valid" in client_page.inner_text("#message")
