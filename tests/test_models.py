from datetime import datetime, timedelta, timezone

import pytest

from alarm_cli.models import (
    Alarm,
    AlarmStatus,
    create_alarm,
    parse_alarm_time,
    validate_label,
)

IST = timezone(timedelta(hours=5, minutes=30))
FIXED_NOW = datetime(2026, 12, 15, 14, 0, 0, tzinfo=IST)


def test_parse_future_absolute_time_same_day() -> None:
    result = parse_alarm_time("16:30", FIXED_NOW)
    assert result == datetime(2026, 12, 15, 16, 30, 0, tzinfo=IST)


def test_parse_past_absolute_time_rolls_to_next_day() -> None:
    result = parse_alarm_time("07:15", FIXED_NOW)
    assert result == datetime(2026, 12, 16, 7, 15, 0, tzinfo=IST)


def test_parse_exact_current_time_rolls_to_next_day() -> None:
    result = parse_alarm_time("14:00", FIXED_NOW)
    assert result == datetime(2026, 12, 16, 14, 0, 0, tzinfo=IST)


def test_parse_absolute_time_with_seconds() -> None:
    result = parse_alarm_time("14:00:30", FIXED_NOW)
    assert result == datetime(2026, 12, 15, 14, 0, 30, tzinfo=IST)


@pytest.mark.parametrize(
    ("spec", "expected_delta"),
    [
        ("+10s", timedelta(seconds=10)),
        ("+5m", timedelta(minutes=5)),
        ("+2h", timedelta(hours=2)),
        (" +15S ", timedelta(seconds=15)),
    ],
)
def test_parse_relative_time(spec: str, expected_delta: timedelta) -> None:
    result = parse_alarm_time(spec, FIXED_NOW)
    assert result == FIXED_NOW + expected_delta


@pytest.mark.parametrize(
    "bad_spec",
    ["", "   ", "25:00", "12:60", "12:00:61", "+0s", "-5m", "+10d", "noon"],
)
def test_parse_invalid_time_raises(bad_spec: str) -> None:
    with pytest.raises(ValueError):
        parse_alarm_time(bad_spec, FIXED_NOW)


def test_alarm_round_trip_serialization() -> None:
    alarm = create_alarm("+5m", FIXED_NOW, label="Standup")
    restored = Alarm.from_dict(alarm.to_dict())
    assert restored == alarm
    assert len(restored.id) == 8


def test_alarm_from_dict_rejects_naive_timestamp() -> None:
    bad = {
        "id": "abcd1234",
        "trigger_at": "2026-12-15T14:05:00",
        "label": "Test",
        "status": "pending",
        "created_at": "2026-12-15T14:00:00",
    }
    with pytest.raises(ValueError, match="timezone-aware"):
        Alarm.from_dict(bad)


def test_alarm_is_due_respects_status() -> None:
    alarm = create_alarm("+10s", FIXED_NOW)
    assert not alarm.is_due(FIXED_NOW + timedelta(seconds=9))
    assert alarm.is_due(FIXED_NOW + timedelta(seconds=10))

    alarm.status = AlarmStatus.DISMISSED
    assert not alarm.is_due(FIXED_NOW + timedelta(seconds=20))


def test_validate_label_defaults_and_rejects_too_long() -> None:
    assert validate_label("") == "Alarm"
    assert validate_label("   ") == "Alarm"
    assert validate_label("  Coffee  ") == "Coffee"
    with pytest.raises(ValueError):
        validate_label("x" * 101)