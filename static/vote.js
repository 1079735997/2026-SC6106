const votePage = document.getElementById("vote");
const yesCount = document.getElementById("yes-count");
const noCount = document.getElementById("no-count");
const yesButton = document.getElementById("vote-yes");
const noButton = document.getElementById("vote-no");
const refreshButton = document.getElementById("refresh-results");
const statusMessage = document.getElementById("vote-status");
const { contractAddress, chainId } = votePage.dataset;

const abi = [
    {
        type: "function",
        name: "voteYes",
        inputs: [],
        outputs: [],
        stateMutability: "nonpayable",
    },
    {
        type: "function",
        name: "voteNo",
        inputs: [],
        outputs: [],
        stateMutability: "nonpayable",
    },
    {
        type: "function",
        name: "result",
        inputs: [],
        outputs: [
            { name: "noVotes", type: "uint256" },
            { name: "yesVotes", type: "uint256" },
        ],
        stateMutability: "view",
    },
];

function showStatus(message) {
    statusMessage.textContent = message;
}

function startVoting() {
    if (!contractAddress || !chainId) {
        return;
    }
    if (typeof window.Web3 !== "function") {
        showStatus("The voting library could not load. Reload the page to try again.");
        return;
    }
    if (!window.Web3.utils.isAddress(contractAddress) || !/^[1-9][0-9]*$/.test(chainId)) {
        showStatus("The voting contract address or network configuration is invalid.");
        return;
    }
    if (!window.ethereum) {
        showStatus("Open this page in a browser with an Ethereum wallet such as MetaMask.");
        return;
    }

    const provider = window.ethereum;
    const web3 = new window.Web3(provider);
    const contract = new web3.eth.Contract(abi, contractAddress);
    let busy = false;
    let ready = false;
    let networkVersion = 0;

    function updateButtons() {
        yesButton.disabled = noButton.disabled = busy || !ready;
        refreshButton.disabled = busy;
    }

    async function checkNetwork() {
        const currentChainId = await provider.request({ method: "eth_chainId" });
        if (BigInt(currentChainId) !== BigInt(chainId)) {
            throw new Error("Switch your wallet to the voting network (chain ID " + chainId + ").");
        }
    }

    async function loadResults() {
        const version = networkVersion;
        await checkNetwork();
        const results = await contract.methods.result().call();
        if (version !== networkVersion) {
            throw new Error("The wallet network changed. Refresh the results to continue.");
        }
        yesCount.textContent = results.yesVotes;
        noCount.textContent = results.noVotes;
        ready = true;
    }

    async function refreshResults() {
        busy = true;
        ready = false;
        updateButtons();
        showStatus("Loading voting results…");
        try {
            await loadResults();
            showStatus("Choose Yes or No to cast your vote.");
        } catch (error) {
            showStatus(error.message || "Could not load voting results.");
        } finally {
            busy = false;
            updateButtons();
        }
    }

    async function castVote(method) {
        if (busy || !ready) {
            return;
        }
        busy = true;
        updateButtons();
        let confirmed = false;
        try {
            await checkNetwork();
            showStatus("Connect your wallet to continue.");
            const [account] = await provider.request({ method: "eth_requestAccounts" });
            if (!account) {
                throw new Error("Select an account in your wallet to vote.");
            }
            await checkNetwork();
            showStatus("Approve the vote in your wallet and wait for confirmation.");
            await contract.methods[method]().send({ from: account });
            confirmed = true;
            ready = false;
            await loadResults();
            showStatus("Vote confirmed.");
        } catch (error) {
            if (confirmed) {
                showStatus("Vote confirmed. Use Refresh Results to update the totals.");
            } else if (error.code === 4001) {
                showStatus("The wallet request was cancelled.");
            } else {
                showStatus(error.message || "Could not submit the vote.");
            }
        } finally {
            busy = false;
            updateButtons();
        }
    }

    yesButton.addEventListener("click", () => castVote("voteYes"));
    noButton.addEventListener("click", () => castVote("voteNo"));
    refreshButton.addEventListener("click", refreshResults);
    provider.on("chainChanged", () => {
        networkVersion++;
        ready = false;
        yesCount.textContent = noCount.textContent = "—";
        if (!busy) {
            refreshResults();
        }
    });
    refreshResults();
}

startVoting();
