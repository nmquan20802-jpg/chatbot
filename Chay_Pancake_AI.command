#!/bin/bash
cd "$(dirname "$0")"
echo "=========================================="
echo "  PANCAKE AI CHATBOT - DANG KHOI CHAY..."
echo "=========================================="
(sleep 1.5 && open "http://127.0.0.1:8787") &
python3 run.py
