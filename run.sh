#!/bin/bash

cd ~/Vexena-Modular || exit

CHECK_INTERVAL=30   # Har 30 second mein GitHub check karega

while true; do
    echo "✦ Checking internet connection..."
    until ping -c 1 -W 3 api.telegram.org >/dev/null 2>&1; do
        echo "Network down hai... 5 second mein dubara check kar raha hoon."
        sleep 5
    done

    echo "✦ Network UP! Pulling latest code..."
    git pull --quiet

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
    sleep 3
done
