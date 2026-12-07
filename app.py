# blockchain application

import os

from flask import Flask, render_template, request

app = Flask(__name__)

@app.route("/", methods=["GET", "POST"])
def index():
    return (render_template("index.html"))

@app.route("/main", methods=["GET", "POST"])
def main():
    return (render_template("main.html"))

@app.route("/transferMoney", methods=["GET", "POST"])
def TransferMoney():
    return (render_template("TransferMoney.html"))


@app.route("/storeMoney", methods=["GET", "POST"])
def store_money():
    return render_template(
        "StoreMoney.html"
    )


@app.route("/vote")
def vote():
    return render_template(
        "Vote.html",
        contract_address=os.environ.get(
            "VOTE_CONTRACT_ADDRESS", "0x5d8c1bcb8048873a1e0747b07af982ee68fd84b4"
        ).strip(),
        chain_id=os.environ.get("VOTE_CHAIN_ID", "11155111").strip(),
    )


if __name__ == "__main__":
    app.run()
