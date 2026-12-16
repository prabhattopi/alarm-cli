from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from typing import Protocol, TextIO

from alarm_cli.models import Alarm


class Notifier(Protocol):
    """Abstraction for alerting the user when an alarm triggers."""

    def notify(self, alarm: Alarm, now: datetime) -> None: ...


class TerminalNotifier:
    """Prints a clear terminal banner and plays a best-effort OS alert sound."""

    def __init__(self, *, sound: bool = True, out: TextIO | None = None) -> None:
        self.sound = sound
        self.out = out if out is not None else sys.stdout

    def notify(self, alarm: Alarm, now: datetime) -> None:
        delay_seconds = int((now - alarm.trigger_at).total_seconds())
        delay_note = ""
        if delay_seconds >= 60:
            delay_note = f" (delayed by {delay_seconds // 60}m {delay_seconds % 60}s)"

        scheduled_str = alarm.trigger_at.strftime("%Y-%m-%d %H:%M:%S %Z")
        banner = (
            "\n"
            "========================================\n"
            f"  ALARM TRIGGERED: {alarm.label}\n"
            f"  ID: {alarm.id} | Scheduled: {scheduled_str}{delay_note}\n"
            "========================================\n"
        )
        self.out.write(banner)
        self.out.flush()

        if self.sound:
            self._play_sound()

    def _play_sound(self) -> None:
        try:
            if sys.platform == "win32":
                import winsound  # type: ignore[import-not-found]

                for _ in range(3):
                    winsound.Beep(1000, 250)
                return

            if sys.platform == "darwin":
                subprocess.run(
                    ["afplay", "/System/Library/Sounds/Glass.aiff"],
                    check=False,
                    timeout=2,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
        except (OSError, RuntimeError, subprocess.SubprocessError):
            pass

        # Universal fallback (Linux terminals or headless environments)
        self.out.write("\a")
        self.out.flush()