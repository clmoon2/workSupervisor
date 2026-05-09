"""Focus mode configuration."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_PATH = Path.home() / "keylogger" / "data" / "focus_config.json"

# Apps classified as distracting by default
DEFAULT_DISTRACTING = [
    "steam", "steamwebhelper",
    "geometrydash", "cs2",
    "epicgameslauncher", "turing complete",
]

# Window title patterns that indicate distraction (substring match)
DEFAULT_DISTRACTING_TITLES = [
    "youtube", "reddit", "twitter", "tiktok",
    "netflix", "twitch", "instagram",
    "uber eats", "doordash", "grubhub",
    "friday night funkin",
]

# Apps classified as productive by default
DEFAULT_PRODUCTIVE = [
    "windowsterminal", "code", "vim", "nvim", "neovim",
    "alacritty", "wezterm", "kitty", "tmux",
    "cursor", "jetbrains", "pycharm", "intellij",
    "firefox", "powershell", "discord",
    "winword", "excel", "powerpnt", "outlook", "teams",
    "onenote", "onedrive", "whatsapp", "spotify",
    "explorer", "virtualbox", "vmware", "playne",
]

# Window title patterns that count as productive (substring match on title)
# Switching between these does NOT count as a context switch
DEFAULT_PRODUCTIVE_TITLES = [
    "claude", "chatgpt", "cursor", "github",
    "stack overflow", "stackoverflow",
    "docs.python", "developer.mozilla", "docs.rs",
    "localhost", "supabase",
    # Google suite
    "google docs", "google sheets", "google slides", "google drive",
    "google calendar", "google meet", "gmail",
    "docs.google", "sheets.google", "slides.google",
    "drive.google", "calendar.google", "meet.google", "mail.google",
    # Microsoft suite
    "microsoft word", "microsoft excel", "microsoft powerpoint",
    "microsoft teams", "microsoft outlook", "onedrive",
    "sharepoint", "onenote",
    # Startup
    "applyfinch.com", "test.applyfinch.com", "applyeasy",
]


@dataclass
class FocusConfig:
    duration_minutes: int = 25
    break_minutes: int = 5
    score_threshold: int = 40
    switch_alert_count: int = 5
    switch_alert_window_sec: int = 120
    poll_interval_sec: float = 5.0
    distracting_apps: list[str] = field(default_factory=lambda: list(DEFAULT_DISTRACTING))
    distracting_titles: list[str] = field(default_factory=lambda: list(DEFAULT_DISTRACTING_TITLES))
    productive_apps: list[str] = field(default_factory=lambda: list(DEFAULT_PRODUCTIVE))
    productive_titles: list[str] = field(default_factory=lambda: list(DEFAULT_PRODUCTIVE_TITLES))
    enable_notifications: bool = True

    def save(self, path: Path = DEFAULT_CONFIG_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "duration_minutes": self.duration_minutes,
            "break_minutes": self.break_minutes,
            "score_threshold": self.score_threshold,
            "switch_alert_count": self.switch_alert_count,
            "switch_alert_window_sec": self.switch_alert_window_sec,
            "poll_interval_sec": self.poll_interval_sec,
            "distracting_apps": self.distracting_apps,
            "distracting_titles": self.distracting_titles,
            "productive_apps": self.productive_apps,
            "productive_titles": self.productive_titles,
            "enable_notifications": self.enable_notifications,
        }
        path.write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, path: Path = DEFAULT_CONFIG_PATH) -> FocusConfig:
        if not path.exists():
            cfg = cls()
            cfg.save(path)
            return cfg
        data = json.loads(path.read_text())
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
