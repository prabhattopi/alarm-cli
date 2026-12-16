from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from alarm_cli.models import Alarm, AlarmStatus, create_alarm
from alarm_cli.notifier import TerminalNotifier
from alarm_cli.scheduler import (
    AlarmScheduler,
    TriggerAction,
    prompt_trigger_action,
)
from alarm_cli.storage import AlarmStore

IST = timezone(timedelta(hours=5, minutes=30))
START_TIME = datetime(2026, 12, 15, 14, 0, 0, tzinfo=IST)


class FakeClock:
    """Deterministic clock for fast, sleep-free scheduler tests."""

    def __init__(self, current: datetime) -> None:
        self._now = current
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self._now += timedelta(seconds=seconds)

    def advance(self, delta: timedelta) -> None:
        self._now += delta


class RecordingNotifier:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, datetime]] = []

    def notify(self, alarm: Alarm, now: datetime) -> None:
        self.events.append((alarm.id, alarm.label, now))


def test_run_once_ignores_future_and_dismissed_alarms(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    clock = FakeClock(START_TIME)
    notifier = RecordingNotifier()

    future = create_alarm("+5m", START_TIME, label="Future")
    already_done = create_alarm("+1s", START_TIME, label="Done")
    already_done.status = AlarmStatus.DISMISSED
    store.save([future, already_done])

    clock.advance(timedelta(seconds=30))
    scheduler = AlarmScheduler(store, clock, notifier)

    assert scheduler.run_once() == []
    assert notifier.events == []


def test_run_once_triggers_due_alarm_and_dismisses(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    clock = FakeClock(START_TIME)
    notifier = RecordingNotifier()

    alarm = create_alarm("+10s", START_TIME, label="Tea")
    store.add(alarm)

    clock.advance(timedelta(seconds=10))
    scheduler = AlarmScheduler(store, clock, notifier)
    triggered = scheduler.run_once()

    assert [a.id for a in triggered] == [alarm.id]
    assert len(notifier.events) == 1
    assert store.list_alarms()[0].status == AlarmStatus.DISMISSED
    # Running again must not re-trigger the dismissed alarm.
    assert scheduler.run_once() == []


def test_snooze_reschedules_and_retriggers_after_snooze_window(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    clock = FakeClock(START_TIME)
    notifier = RecordingNotifier()

    alarm = create_alarm("+10s", START_TIME, label="Standup")
    store.add(alarm)

    actions = iter([TriggerAction.SNOOZE, TriggerAction.DISMISS])
    scheduler = AlarmScheduler(
        store,
        clock,
        notifier,
        action_prompt=lambda _a: next(actions),
        snooze_minutes=5,
    )

    # First trigger at +10s -> snoozed for 5 minutes
    clock.advance(timedelta(seconds=10))
    assert len(scheduler.run_once()) == 1
    snoozed = store.list_alarms()[0]
    assert snoozed.status == AlarmStatus.SNOOZED
    assert snoozed.trigger_at == START_TIME + timedelta(seconds=10, minutes=5)

    # 4m 59s later -> still not due
    clock.advance(timedelta(minutes=4, seconds=59))
    assert scheduler.run_once() == []

    # 1s later -> due again and dismissed
    clock.advance(timedelta(seconds=1))
    assert len(scheduler.run_once()) == 1
    assert store.list_alarms()[0].status == AlarmStatus.DISMISSED
    assert len(notifier.events) == 2


def test_watch_picks_up_alarm_added_mid_loop(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    notifier = RecordingNotifier()

    class ExternalAddClock(FakeClock):
        def sleep(self, seconds: float) -> None:
            super().sleep(seconds)
            # Simulate another CLI terminal adding an alarm after the first tick.
            if len(self.sleeps) == 1:
                store.add(create_alarm("+1s", self.now(), label="Added Live"))

    clock = ExternalAddClock(START_TIME)
    scheduler = AlarmScheduler(store, clock, notifier, poll_interval=1.0)

    count = scheduler.watch(max_ticks=4)
    assert count == 1
    assert [label for _, label, _ in notifier.events] == ["Added Live"]


def test_watch_detects_missed_alarm_after_clock_jump(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    clock = FakeClock(START_TIME)
    notifier = RecordingNotifier()

    store.add(create_alarm("+5m", START_TIME, label="Missed Meeting"))
    # Simulate laptop waking up 2 hours later.
    clock.advance(timedelta(hours=2))

    scheduler = AlarmScheduler(store, clock, notifier, poll_interval=1.0)
    count = scheduler.watch(exit_when_idle=True)

    assert count == 1
    assert notifier.events[0][1] == "Missed Meeting"


def test_watch_exits_when_idle_flag_enabled(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    clock = FakeClock(START_TIME)
    notifier = RecordingNotifier()

    store.add(create_alarm("+2s", START_TIME, label="Quick"))
    scheduler = AlarmScheduler(store, clock, notifier, poll_interval=1.0)

    count = scheduler.watch(exit_when_idle=True)
    assert count == 1
    # Should have exited immediately after alarm was dismissed without extra sleeps.
    assert len(clock.sleeps) == 2


def test_terminal_notifier_formats_normal_and_delayed_alerts() -> None:
    buf = io.StringIO()
    notifier = TerminalNotifier(sound=False, out=buf)
    alarm = create_alarm("+10s", START_TIME, label="Deploy")

    notifier.notify(alarm, alarm.trigger_at)
    first_output = buf.getvalue()
    assert "ALARM TRIGGERED: Deploy" in first_output
    assert "delayed by" not in first_output

    buf.truncate(0)
    buf.seek(0)
    notifier.notify(alarm, alarm.trigger_at + timedelta(minutes=3, seconds=5))
    delayed_output = buf.getvalue()
    assert "delayed by 3m 5s" in delayed_output


def test_prompt_trigger_action_handles_inputs_and_eof() -> None:
    alarm = create_alarm("+10s", START_TIME, label="Break")
    buf = io.StringIO()

    # Invalid input followed by 's' -> snooze
    responses = iter(["maybe", "s"])
    action = prompt_trigger_action(
        alarm,
        snooze_minutes=5,
        input_fn=lambda _p: next(responses),
        out=buf,
    )
    assert action == TriggerAction.SNOOZE
    assert "Please enter 'd' to dismiss or 's' to snooze." in buf.getvalue()

    # Empty input -> default dismiss
    assert (
        prompt_trigger_action(alarm, input_fn=lambda _p: "", out=buf)
        == TriggerAction.DISMISS
    )

    # EOF (non-interactive stdin) -> safe dismiss
    def raise_eof(_p: str) -> str:
        raise EOFError

    assert prompt_trigger_action(alarm, input_fn=raise_eof, out=buf) == TriggerAction.DISMISS


def test_scheduler_rejects_invalid_config(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    clock = FakeClock(START_TIME)
    notifier = RecordingNotifier()

    with pytest.raises(ValueError, match="snooze_minutes"):
        AlarmScheduler(store, clock, notifier, snooze_minutes=0)

    with pytest.raises(ValueError, match="poll_interval"):
        AlarmScheduler(store, clock, notifier, poll_interval=0)