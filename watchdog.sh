#!/bin/sh
# Restart the bot if it exits, until the race ends. Key via env only.
cd "$(dirname "$0")" || exit 1
while :; do
  python3 bot.py >> bot-stdout.log 2>&1
  code=$?
  echo "$(date -u +%FT%TZ) bot exited code=$code; restarting in 30s" >> bot-stdout.log
  sleep 30
done
