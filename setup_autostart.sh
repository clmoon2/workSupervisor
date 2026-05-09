#!/usr/bin/env bash
# Sets up auto-start for the keylogger + focus watchdog via Windows Task Scheduler
# This runs at Windows login -- no terminal needed.
#
# Usage: bash ~/keylogger/setup_autostart.sh

set -e

KEYLOG_DIR="$HOME/keylogger"
WIN_KEYLOG_DIR="/mnt/c/Users/carlu/keylogger"

echo "Setting up auto-start..."

# 1. Copy the VBS launcher to the Windows side
mkdir -p "$WIN_KEYLOG_DIR"
cp "$KEYLOG_DIR/startup.vbs" "$WIN_KEYLOG_DIR/startup.vbs"
echo "  Copied startup.vbs to $WIN_KEYLOG_DIR"

# 2. Create the Windows Task Scheduler entry
WIN_VBS_PATH='C:\Users\carlu\keylogger\startup.vbs'

powershell.exe -Command "
\$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument '$WIN_VBS_PATH'
\$trigger = New-ScheduledTaskTrigger -AtLogOn
\$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
\$principal = New-ScheduledTaskPrincipal -UserId \$env:USERNAME -LogonType Interactive -RunLevel Limited

# Remove existing task if present
Unregister-ScheduledTask -TaskName 'KeyloggerFocusWatchdog' -Confirm:\$false -ErrorAction SilentlyContinue

Register-ScheduledTask -TaskName 'KeyloggerFocusWatchdog' -Action \$action -Trigger \$trigger -Settings \$settings -Principal \$principal -Description 'Keylogger capture + focus watchdog auto-start'

Write-Host 'Task Scheduler entry created: KeyloggerFocusWatchdog'
"

echo ""
echo "Done! Auto-start is configured:"
echo "  - .bashrc: starts when you open a terminal"
echo "  - Task Scheduler: starts at Windows login (even without a terminal)"
echo ""
echo "To verify: restart your PC, then run:"
echo "  keylog status"
echo "  keylog focus status"
