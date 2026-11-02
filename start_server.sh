#!/usr/bin/env bash
# BTC Spot Intelligence Hub - Server Launcher
cd "$(dirname "$0")"
echo "Starting BTC Spot Intelligence Hub on http://127.0.0.1:8765..."
python3 backend/server.py
