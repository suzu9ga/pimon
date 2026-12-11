#!/bin/bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
sudo ln -sf "$DIR/pimon.py" /usr/local/bin/pimon
echo "installed: pimon"
