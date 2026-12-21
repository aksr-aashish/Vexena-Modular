#!/bin/bash

start_bot() {
    python bot.py &
    BOT_PID=$!
    echo "✦ Bot started with PID: $BOT_PID"
}

git pull
start_bot

while true; do
    sleep 60
    git fetch origin main > /dev/null 2>&1

    LOCAL=$(git rev-parse HEAD)
    REMOTE=$(git rev-parse origin/main)

    if [ "$LOCAL" != "$REMOTE" ]; then
        echo "⚡ Naya code mila! Redeploy ho raha hai..."
        kill $BOT_PID
        wait $BOT_PID 2>/dev/null
        git pull origin main
        pip install -r requirements.txt --quiet
        start_bot
    fi
done
