from __future__ import annotations

import os

from flask import Flask, jsonify, request

from bots import BotError, get_bot, list_bots

app = Flask(__name__)
DEFAULT_BOT = os.environ.get("DEFAULT_BOT", "redaktion")


def trigger_bot(slug: str):
    descriptor = get_bot(slug)
    if not descriptor:
        return jsonify({"error": f"unknown bot '{slug}'"}), 404
    try:
        result = descriptor.run()
    except BotError as exc:
        return jsonify(exc.payload), exc.status_code
    except Exception as exc:  # unexpected errors
        return jsonify({"error": str(exc)}), 500
    return jsonify(result), 200


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "GET":
        return jsonify({"status": "ok", "bots": list_bots(), "default_bot": DEFAULT_BOT})
    return trigger_bot(DEFAULT_BOT)


@app.route("/bots/<slug>", methods=["GET", "POST"])
def bot_handler(slug: str):
    if request.method == "GET":
        descriptor = get_bot(slug)
        if not descriptor:
            return jsonify({"error": f"unknown bot '{slug}'"}), 404
        return jsonify({"bot": slug, "description": descriptor.description})
    return trigger_bot(slug)


@app.route("/health", methods=["GET"])
def health():
    return {"status": "ok"}, 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
