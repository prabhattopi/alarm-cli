import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from alarm_cli.models import AlarmStatus, create_alarm
from alarm_cli.storage import (
    ENV_STORE_PATH,
    SCHEMA_VERSION,
    AlarmStore,
    StorageError,
    default_store_path,
)

IST = timezone(timedelta(hours=5, minutes=30))
FIXED_NOW = datetime(2026, 12, 15, 14, 0, 0, tzinfo=IST)


def test_load_missing_file_returns_empty_list(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "missing" / "alarms.json")
    assert store.load() == []


def test_add_and_list_returns_alarms_sorted_by_trigger_time(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    later = create_alarm("+30m", FIXED_NOW, label="Later")
    sooner = create_alarm("+5m", FIXED_NOW, label="Sooner")

    store.add(later)
    store.add(sooner)

    loaded = store.list_alarms()
    assert [a.label for a in loaded] == ["Sooner", "Later"]


def test_save_creates_parent_dirs_and_writes_versioned_schema(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "dir" / "alarms.json"
    store = AlarmStore(target)
    alarm = create_alarm("+10s", FIXED_NOW, label="Demo")

    store.add(alarm)

    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw["version"] == SCHEMA_VERSION
    assert len(raw["alarms"]) == 1
    assert raw["alarms"][0]["id"] == alarm.id


def test_update_and_delete_alarm(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    alarm = create_alarm("+10m", FIXED_NOW, label="Standup")
    store.add(alarm)

    alarm.status = AlarmStatus.DISMISSED
    assert store.update(alarm) is True
    assert store.list_alarms()[0].status == AlarmStatus.DISMISSED

    assert store.delete(alarm.id) is True
    assert store.delete("nonexistent") is False
    assert store.list_alarms() == []


def test_clear_only_dismissed_vs_all(tmp_path: Path) -> None:
    store = AlarmStore(tmp_path / "alarms.json")
    active = create_alarm("+10m", FIXED_NOW, label="Active")
    done = create_alarm("+20m", FIXED_NOW, label="Done")
    done.status = AlarmStatus.DISMISSED
    store.save([active, done])

    removed_dismissed = store.clear(only_dismissed=True)
    assert removed_dismissed == 1
    assert [a.label for a in store.list_alarms()] == ["Active"]

    removed_all = store.clear(only_dismissed=False)
    assert removed_all == 1
    assert store.list_alarms() == []


def test_corrupted_json_raises_storage_error_without_overwriting(tmp_path: Path) -> None:
    target = tmp_path / "alarms.json"
    target.write_text("{corrupt json", encoding="utf-8")
    store = AlarmStore(target)

    with pytest.raises(StorageError, match="corrupted JSON"):
        store.load()

    # Original corrupted file must remain untouched so nothing is silently lost.
    assert target.read_text(encoding="utf-8") == "{corrupt json"


def test_invalid_schema_raises_storage_error(tmp_path: Path) -> None:
    target = tmp_path / "alarms.json"
    target.write_text(json.dumps({"version": 99, "alarms": []}), encoding="utf-8")
    store = AlarmStore(target)

    with pytest.raises(StorageError, match="Unsupported alarm store schema version"):
        store.load()


def test_atomic_write_preserves_previous_file_and_cleans_temp_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "alarms.json"
    store = AlarmStore(target)
    original = create_alarm("+5m", FIXED_NOW, label="Original")
    store.add(original)

    def fail_replace(src: Path, dst: Path) -> None:
        raise OSError("Simulated crash during rename")

    monkeypatch.setattr(os, "replace", fail_replace)

    with pytest.raises(OSError, match="Simulated crash"):
        store.add(create_alarm("+10m", FIXED_NOW, label="New"))

    # Temp file should be cleaned up and original file should remain intact.
    leftover_tmp = list(tmp_path.glob(".alarms-*.tmp"))
    assert leftover_tmp == []
    assert [a.label for a in store.list_alarms()] == ["Original"]


def test_default_store_path_respects_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom_alarms.json"
    monkeypatch.setenv(ENV_STORE_PATH, str(custom))
    assert default_store_path() == custom