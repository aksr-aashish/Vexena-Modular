#!/bin/bash

cd ~/Vexena-Modular || exit

while true; do
    echo "✦ Checking internet connection..."
    until ping -c 1 -W 3 api.telegram.org >/dev/null 2>&1; do
        echo "Network down hai... 5 second mein dubara check kar raha hoon."
        sleep 5
    done

    echo "✦ Network UP! Starting Vexena..."
    git pull --quiet
    python bot.py

    echo "Bot band hua ya crash hua. 5 second mein auto-restart..."
    sleep 5
done
