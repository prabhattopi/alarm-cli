from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import timedelta
from enum import Enum
from typing import TextIO

from alarm_cli.clock import Clock
from alarm_cli.models import Alarm, AlarmStatus
from alarm_cli.notifier import Notifier
from alarm_cli.storage import AlarmStore


class TriggerAction(str, Enum):
    DISMISS = "dismiss"
    SNOOZE = "snooze"


ActionPrompt = Callable[[Alarm], TriggerAction]


def prompt_trigger_action(
    alarm: Alarm,
    *,
    snooze_minutes: int = 5,
    input_fn: Callable[[str], str] = input,
    out: TextIO | None = None,
) -> TriggerAction:
    """Ask the user whether to dismiss or snooze a triggered alarm."""
    stream = out if out is not None else sys.stdout
    prompt = f"[{alarm.id}] [d]ismiss / [s]nooze {snooze_minutes}m (default: d): "

    while True:
        try:
            raw = input_fn(prompt).strip().lower()
        except EOFError:
            return TriggerAction.DISMISS

        if raw in ("", "d", "dismiss"):
            return TriggerAction.DISMISS
        if raw in ("s", "snooze"):
            return TriggerAction.SNOOZE

        stream.write("Please enter 'd' to dismiss or 's' to snooze.\n")
        stream.flush()


class AlarmScheduler:
    """Polls the alarm store on a short interval and triggers due alarms."""

    def __init__(
        self,
        store: AlarmStore,
        clock: Clock,
        notifier: Notifier,
        *,
        action_prompt: ActionPrompt | None = None,
        snooze_minutes: int = 5,
        poll_interval: float = 0.5,
    ) -> None:
        if snooze_minutes <= 0:
            raise ValueError("snooze_minutes must be greater than zero.")
        if poll_interval <= 0:
            raise ValueError("poll_interval must be greater than zero.")

        self.store = store
        self.clock = clock
        self.notifier = notifier
        self.snooze_minutes = snooze_minutes
        self.poll_interval = poll_interval
        self.action_prompt = action_prompt or (lambda _alarm: TriggerAction.DISMISS)

    def run_once(self) -> list[Alarm]:
        """Reload alarms, trigger any that are due, and persist state transitions."""
        now = self.clock.now()
        due_alarms = [alarm for alarm in self.store.load() if alarm.is_due(now)]
        triggered: list[Alarm] = []

        for alarm in due_alarms:
            self.notifier.notify(alarm, now)
            action = self.action_prompt(alarm)

            if action == TriggerAction.SNOOZE:
                alarm.status = AlarmStatus.SNOOZED
                alarm.trigger_at = (
                    self.clock.now() + timedelta(minutes=self.snooze_minutes)
                ).replace(microsecond=0)
            else:
                alarm.status = AlarmStatus.DISMISSED

            self.store.update(alarm)
            triggered.append(alarm)

        return triggered

    def watch(
        self,
        *,
        exit_when_idle: bool = False,
        max_ticks: int | None = None,
    ) -> int:
        """Continuously monitor alarms until interrupted, idle (optional), or max_ticks."""
        total_triggered = 0
        ticks = 0

        while max_ticks is None or ticks < max_ticks:
            triggered = self.run_once()
            total_triggered += len(triggered)
            ticks += 1

            if exit_when_idle:
                active = [alarm for alarm in self.store.load() if alarm.is_active]
                if not active:
                    break

            if max_ticks is None or ticks < max_ticks:
                self.clock.sleep(self.poll_interval)

        return total_triggered