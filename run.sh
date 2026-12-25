#!/bin/bash

cd ~/Vexena-Modular || exit

CHECK_INTERVAL=60   # Har 60 second mein GitHub check karega

check_net() {
    if command -v curl >/dev/null 2>&1; then
        curl -fsS --max-time 5 https://api.telegram.org >/dev/null 2>&1 && return 0
    fi
    python - <<'PY' >/dev/null 2>&1
import socket
try:
    with socket.create_connection(("api.telegram.org", 443), timeout=5):
        raise SystemExit(0)
except OSError:
    raise SystemExit(1)
PY
}

while true; do
    echo "✦ Checking internet connection..."
    until check_net; do
        echo "Network down hai... 5 second mein dubara check kar raha hoon."
        sleep 5
    done

    echo "✦ Network UP! Pulling latest code..."
    git pull --quiet

    if ! python -m compileall -q bot.py vexena; then
        echo "⚠️ Syntax/compile error mila! 30s baad dubara try karunga."
        sleep 30
        continue
    fi

    echo "✦ Starting Vexena..."
    python bot.py &
    BOT_PID=$!

    while kill -0 "$BOT_PID" 2>/dev/null; do
        sleep "$CHECK_INTERVAL"

        # GitHub par naya commit check karo
        git fetch --quiet origin 2>/dev/null
        LOCAL=$(git rev-parse HEAD 2>/dev/null)
        REMOTE=$(git rev-parse @{u} 2>/dev/null)

        if [ -n "$LOCAL" ] && [ -n "$REMOTE" ] && [ "$LOCAL" != "$REMOTE" ]; then
            echo "✦ Naya GitHub update mila! Redeploying Vexena..."
            kill "$BOT_PID" 2>/dev/null
            wait "$BOT_PID" 2>/dev/null
            break
        fi
    done

    echo "Bot restart ho raha hai..."
    sleep 5
done
