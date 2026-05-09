"""Focus mode alert system with desktop notifications that bypass DND."""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass

from keylog.focus.config import FocusConfig
from keylog.focus.scorer import FocusSnapshot


@dataclass
class Alert:
    timestamp: float
    alert_type: str  # "rapid_switch", "distraction", "score_drop"
    message: str


class AlertDispatcher:
    """Checks focus snapshots for alert conditions and fires notifications."""

    # Cooldowns in seconds to avoid alert spam
    COOLDOWN_RAPID_SWITCH = 180   # 3 min
    COOLDOWN_DISTRACTION = 60     # 1 min
    COOLDOWN_SCORE_DROP = 300     # 5 min

    def __init__(self, config: FocusConfig) -> None:
        self.config = config
        self.alerts: list[Alert] = []
        self._last_alert_time: dict[str, float] = {}

    def check(self, snapshot: FocusSnapshot, prev_snapshot: FocusSnapshot | None = None) -> Alert | None:
        """Check snapshot for alert conditions. Returns alert if triggered."""
        now = time.time()

        # 1. Distraction alert (highest priority)
        if snapshot.is_distracting:
            if self._can_alert("distraction", now):
                app_name = snapshot.current_app.replace(".exe", "")
                alert = Alert(
                    timestamp=now,
                    alert_type="distraction",
                    message=f"You opened {app_name} -- get back to work!",
                )
                self._fire(alert, now)
                return alert

        # 2. Rapid context switching
        if snapshot.switch_rate > self.config.switch_alert_count / (self.config.switch_alert_window_sec / 60):
            if self._can_alert("rapid_switch", now):
                alert = Alert(
                    timestamp=now,
                    alert_type="rapid_switch",
                    message=f"Switching too fast ({snapshot.switch_rate:.1f}/min) -- pick one thing and stick with it",
                )
                self._fire(alert, now)
                return alert

        # 3. Score drop
        if snapshot.score < self.config.score_threshold:
            if self._can_alert("score_drop", now):
                alert = Alert(
                    timestamp=now,
                    alert_type="score_drop",
                    message=f"Focus score dropped to {snapshot.score} -- you're getting scattered",
                )
                self._fire(alert, now)
                return alert

        return None

    def _can_alert(self, alert_type: str, now: float) -> bool:
        cooldowns = {
            "rapid_switch": self.COOLDOWN_RAPID_SWITCH,
            "distraction": self.COOLDOWN_DISTRACTION,
            "score_drop": self.COOLDOWN_SCORE_DROP,
        }
        last = self._last_alert_time.get(alert_type, 0)
        return (now - last) >= cooldowns.get(alert_type, 60)

    def _fire(self, alert: Alert, now: float) -> None:
        self.alerts.append(alert)
        self._last_alert_time[alert.alert_type] = now

        if self.config.enable_notifications:
            _send_notification(alert.message, alert.alert_type)


def _send_notification(message: str, alert_type: str) -> None:
    """Send a notification that bypasses Windows DND/Focus Assist.

    Strategy:
    1. Urgent toast notification (scenario='urgent' bypasses DND on Win 10+)
    2. Always-on-top popup window as a guaranteed fallback -- DND cannot
       block this because it's a window, not a notification.
    """
    safe_msg = message.replace("'", "''").replace('"', '`"').replace("\n", " ")

    # Colors for the popup border
    colors = {
        "distraction": "#FF4444",
        "rapid_switch": "#FFAA00",
        "score_drop": "#FF4444",
    }
    border_color = colors.get(alert_type, "#FFAA00")

    # This script does TWO things:
    # 1. Fires an urgent toast (may or may not bypass DND depending on Windows version)
    # 2. Shows a WPF always-on-top popup that DND absolutely cannot block
    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'

# --- Method 1: Urgent toast notification ---
try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null

    $template = @'
<toast scenario="urgent" duration="long">
    <visual>
        <binding template="ToastGeneric">
            <text>Focus Mode</text>
            <text>{safe_msg}</text>
        </binding>
    </visual>
    <audio src="ms-winsoundevent:Notification.Looping.Alarm" loop="false"/>
</toast>
'@

    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($template)

    $appId = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId)
    $notification = [Windows.UI.Notifications.ToastNotification]::new($xml)
    $notification.Priority = [Windows.UI.Notifications.ToastNotificationPriority]::High
    $notifier.Show($notification)
}} catch {{}}

# --- Method 2: Always-on-top WPF popup (CANNOT be blocked by DND) ---
Add-Type -AssemblyName PresentationFramework

$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Focus Mode" Height="120" Width="420"
        WindowStyle="None" AllowsTransparency="True"
        Background="Transparent" Topmost="True"
        ShowInTaskbar="False" WindowStartupLocation="Manual">
    <Border CornerRadius="12" Background="#1a1a2e" BorderBrush="{border_color}"
            BorderThickness="2" Padding="16,12">
        <Grid>
            <Grid.RowDefinitions>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="*"/>
            </Grid.RowDefinitions>
            <TextBlock Grid.Row="0" Text="FOCUS MODE" FontSize="13"
                       FontWeight="Bold" Foreground="{border_color}" Margin="0,0,0,6"/>
            <TextBlock Grid.Row="1" Text="{safe_msg}"
                       FontSize="14" Foreground="#e0e0e0" TextWrapping="Wrap"/>
        </Grid>
    </Border>
</Window>
"@

$reader = [System.Xml.XmlReader]::Create([System.IO.StringReader]::new($xaml))
$window = [System.Windows.Markup.XamlReader]::Load($reader)

# Position: bottom-right corner, above taskbar
$screen = [System.Windows.SystemParameters]::WorkArea
$window.Left = $screen.Right - $window.Width - 16
$window.Top = $screen.Bottom - $window.Height - 16

# Auto-close after 6 seconds
$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromSeconds(6)
$timer.Add_Tick({{ $window.Close() }})
$timer.Start()

# Fade in
$window.Opacity = 0
$window.Show()

$fadeIn = New-Object System.Windows.Media.Animation.DoubleAnimation(0, 1, [TimeSpan]::FromMilliseconds(200))
$window.BeginAnimation([System.Windows.UIElement]::OpacityProperty, $fadeIn)

# Run the WPF dispatcher (blocks until window closes)
[System.Windows.Threading.Dispatcher]::Run()
"""

    try:
        subprocess.Popen(
            ["powershell.exe", "-WindowStyle", "Hidden", "-Command", ps_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        try:
            subprocess.Popen(
                ["notify-send", "Focus Mode", message, "--urgency=critical"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            pass
