#!/usr/bin/env bash
# Keylogger + Focus Watchdog auto-start script
# Add this to your .bashrc or create a Windows Task Scheduler entry
#
# For .bashrc (runs when you open a terminal):
#   source ~/keylogger/startup.sh
#
# For systemd user service (runs at WSL boot):
#   See ~/keylogger/keylogger.service
#
# For Windows Task Scheduler (runs at Windows login):
#   See ~/keylogger/startup.vbs

KEYLOG_DIR="$HOME/keylogger"
DATA_DIR="$KEYLOG_DIR/data"
PYTHON="python3"
LOG_FILE="$DATA_DIR/startup.log"

mkdir -p "$DATA_DIR"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" >> "$LOG_FILE"
}

# Start capture daemon if not running
if [ ! -f "$DATA_DIR/daemon.pid" ] || ! kill -0 "$(cat "$DATA_DIR/daemon.pid" 2>/dev/null)" 2>/dev/null; then
    log "Starting capture daemon..."
    cd "$KEYLOG_DIR" && $PYTHON -m keylog.cli capture >> "$LOG_FILE" 2>&1
    log "Capture daemon started"
else
    log "Capture daemon already running (PID $(cat "$DATA_DIR/daemon.pid"))"
fi

# Start focus watchdog if not running
if [ ! -f "$DATA_DIR/watchdog.pid" ] || ! kill -0 "$(cat "$DATA_DIR/watchdog.pid" 2>/dev/null)" 2>/dev/null; then
    log "Starting focus watchdog..."
    cd "$KEYLOG_DIR" && $PYTHON -m keylog.cli focus watch >> "$LOG_FILE" 2>&1
    log "Focus watchdog started"
else
    log "Focus watchdog already running (PID $(cat "$DATA_DIR/watchdog.pid"))"
fi
