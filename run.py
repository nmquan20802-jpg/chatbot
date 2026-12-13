#!/usr/bin/env python3
"""Run Pancake AI Sales Analyzer & Negotiation Chatbot server."""

import argparse
import sys

from app.config import DEFAULT_HOST, DEFAULT_PORT
from app.server import create_server


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Pancake AI Sales Analyzer & Negotiation Chatbot")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind host (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Bind port (default: {DEFAULT_PORT})")
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    print(f"\n🚀 Pancake AI Chatbot đang chạy tại: http://{args.host}:{args.port}")
    print(f"🔗 Pancake Webhook URL:               http://{args.host}:{args.port}/webhook/pancake")
    print("Nhấn Ctrl+C để dừng.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng server.")
        server.server_close()
        sys.exit(0)


if __name__ == "__main__":
    main()
