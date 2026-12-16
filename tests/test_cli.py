from __future__ import annotations

import io
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alarm_cli.cli import main
from alarm_cli.models import AlarmStatus
from alarm_cli.storage import AlarmStore

IST = timezone(timedelta(hours=5, minutes=30))
START_TIME = datetime(2026, 12, 16, 14, 0, 0, tzinfo=IST)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self._now = current

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


def test_cli_add_and_list_round_trip(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    clock = FakeClock(START_TIME)
    out, err = io.StringIO(), io.StringIO()

    code = main(
        ["--store", str(store_path), "add", "+10s", "--label", "Tea Break"],
        clock=clock,
        out=out,
        err=err,
    )
    assert code == 0
    assert err.getvalue() == ""
    assert "Tea Break" in out.getvalue()
    assert "Today" in out.getvalue()
    assert "in 10s" in out.getvalue()

    out2, err2 = io.StringIO(), io.StringIO()
    code2 = main(
        ["list", "--store", str(store_path)],
        clock=clock,
        out=out2,
        err=err2,
    )
    assert code2 == 0
    assert "Tea Break" in out2.getvalue()
    assert "pending" in out2.getvalue()


def test_cli_add_past_time_shows_tomorrow_rollover(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    out, err = io.StringIO(), io.StringIO()

    code = main(
        ["add", "07:30", "--label", "Wake Up", "--store", str(store_path)],
        clock=FakeClock(START_TIME),
        out=out,
        err=err,
    )
    assert code == 0
    assert "Tomorrow at 07:30:00" in out.getvalue()


def test_cli_add_invalid_time_returns_exit_code_2(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    out, err = io.StringIO(), io.StringIO()

    code = main(
        ["--store", str(store_path), "add", "25:99"],
        clock=FakeClock(START_TIME),
        out=out,
        err=err,
    )
    assert code == 2
    assert "Error:" in err.getvalue()


def test_cli_delete_and_clear_commands(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    clock = FakeClock(START_TIME)

    main(["--store", str(store_path), "add", "+5m", "-l", "First"], clock=clock, out=io.StringIO())
    main(["--store", str(store_path), "add", "+10m", "-l", "Second"], clock=clock, out=io.StringIO())

    store = AlarmStore(store_path)
    alarms = store.list_alarms()
    first_id = alarms[0].id

    # Delete existing alarm
    out, err = io.StringIO(), io.StringIO()
    assert main(["--store", str(store_path), "delete", first_id], clock=clock, out=out, err=err) == 0
    assert f"Deleted alarm [{first_id}]" in out.getvalue()

    # Delete missing alarm -> exit code 1
    out2, err2 = io.StringIO(), io.StringIO()
    assert main(["--store", str(store_path), "delete", "missing1"], clock=clock, out=out2, err=err2) == 1
    assert "not found" in err2.getvalue()

    # Mark remaining alarm dismissed and clear only dismissed
    remaining = store.list_alarms()[0]
    remaining.status = AlarmStatus.DISMISSED
    store.update(remaining)

    out3 = io.StringIO()
    assert main(["--store", str(store_path), "clear", "--dismissed"], clock=clock, out=out3) == 0
    assert "Cleared 1 dismissed alarm." in out3.getvalue()
    assert store.list_alarms() == []


def test_cli_list_active_filter_hides_dismissed(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    clock = FakeClock(START_TIME)

    main(["--store", str(store_path), "add", "+5m", "-l", "Done"], clock=clock, out=io.StringIO())
    store = AlarmStore(store_path)
    alarm = store.list_alarms()[0]
    alarm.status = AlarmStatus.DISMISSED
    store.update(alarm)

    out = io.StringIO()
    assert main(["--store", str(store_path), "list", "--active"], clock=clock, out=out) == 0
    assert "No alarms found." in out.getvalue()


def test_cli_watch_snooze_then_dismiss_and_exit_when_idle(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    clock = FakeClock(START_TIME)

    main(["--store", str(store_path), "add", "+2s", "-l", "Standup"], clock=clock, out=io.StringIO())

    responses = iter(["s", "d"])
    out, err = io.StringIO(), io.StringIO()
    code = main(
        [
            "--store",
            str(store_path),
            "watch",
            "--snooze",
            "1",
            "--poll",
            "1",
            "--no-sound",
            "--exit-when-idle",
        ],
        clock=clock,
        out=out,
        err=err,
        input_fn=lambda _prompt: next(responses),
    )

    assert code == 0
    assert err.getvalue() == ""
    output = out.getvalue()
    assert "ALARM TRIGGERED: Standup" in output
    assert "Snoozed" in output
    assert "Dismissed" in output
    assert "Exiting watch mode." in output
    assert AlarmStore(store_path).list_alarms()[0].status == AlarmStatus.DISMISSED


def test_cli_watch_graceful_ctrl_c_exit(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"

    class InterruptClock(FakeClock):
        def sleep(self, seconds: float) -> None:
            raise KeyboardInterrupt

    out, err = io.StringIO(), io.StringIO()
    code = main(
        ["--store", str(store_path), "watch", "--no-sound"],
        clock=InterruptClock(START_TIME),
        out=out,
        err=err,
    )
    assert code == 0
    assert "Stopped watching alarms." in out.getvalue()


def test_cli_handles_corrupted_store_cleanly(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    store_path.write_text("{broken", encoding="utf-8")

    out, err = io.StringIO(), io.StringIO()
    code = main(
        ["--store", str(store_path), "list"],
        clock=FakeClock(START_TIME),
        out=out,
        err=err,
    )
    assert code == 1
    assert "Storage error:" in err.getvalue()


def test_cli_watch_rejects_invalid_snooze_value(tmp_path: Path) -> None:
    store_path = tmp_path / "alarms.json"
    out, err = io.StringIO(), io.StringIO()

    code = main(
        ["--store", str(store_path), "watch", "--snooze", "0", "--no-sound"],
        clock=FakeClock(START_TIME),
        out=out,
        err=err,
    )
    assert code == 2
    assert "Error: snooze_minutes" in err.getvalue()


def test_cli_subprocess_version_flag() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alarm_cli.cli", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "0.1.0" in result.stdout