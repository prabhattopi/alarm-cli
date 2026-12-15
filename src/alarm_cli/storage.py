from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from alarm_cli.models import Alarm, AlarmStatus

SCHEMA_VERSION = 1
ENV_STORE_PATH = "ALARM_CLI_STORE"


class StorageError(Exception):
    """Raised when the alarm storage file cannot be read or validated."""


def default_store_path() -> Path:
    override = os.environ.get(ENV_STORE_PATH, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".alarm_cli" / "alarms.json"


class AlarmStore:
    """JSON file store with atomic writes and explicit corruption handling."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else default_store_path()

    def load(self) -> list[Alarm]:
        if not self.path.exists():
            return []

        try:
            raw_text = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StorageError(f"Could not read alarm store at {self.path}: {exc}") from exc

        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise StorageError(
                f"Alarm store at {self.path} contains corrupted JSON: {exc.msg}"
            ) from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("alarms"), list):
            raise StorageError(
                f"Alarm store at {self.path} has an invalid schema (expected object with 'alarms' list)."
            )

        version = payload.get("version")
        if version != SCHEMA_VERSION:
            raise StorageError(
                f"Unsupported alarm store schema version '{version}' at {self.path}."
            )

        try:
            alarms = [Alarm.from_dict(item) for item in payload["alarms"]]
        except ValueError as exc:
            raise StorageError(f"Invalid alarm entry in {self.path}: {exc}") from exc

        return sorted(alarms, key=lambda item: item.trigger_at)

    def save(self, alarms: list[Alarm]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        ordered = sorted(alarms, key=lambda item: item.trigger_at)
        payload = {
            "version": SCHEMA_VERSION,
            "alarms": [alarm.to_dict() for alarm in ordered],
        }

        fd, tmp_name = tempfile.mkstemp(
            prefix=".alarms-",
            suffix=".tmp",
            dir=self.path.parent,
        )
        tmp_path = Path(tmp_name)

        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def add(self, alarm: Alarm) -> Alarm:
        alarms = self.load()
        alarms.append(alarm)
        self.save(alarms)
        return alarm

    def list_alarms(self) -> list[Alarm]:
        return self.load()

    def update(self, updated: Alarm) -> bool:
        alarms = self.load()
        for idx, existing in enumerate(alarms):
            if existing.id == updated.id:
                alarms[idx] = updated
                self.save(alarms)
                return True
        return False

    def delete(self, alarm_id: str) -> bool:
        alarms = self.load()
        remaining = [alarm for alarm in alarms if alarm.id != alarm_id]
        if len(remaining) == len(alarms):
            return False
        self.save(remaining)
        return True

    def clear(self, *, only_dismissed: bool = False) -> int:
        alarms = self.load()
        if only_dismissed:
            remaining = [
                alarm for alarm in alarms if alarm.status != AlarmStatus.DISMISSED
            ]
        else:
            remaining = []

        removed = len(alarms) - len(remaining)
        if removed > 0:
            self.save(remaining)
        return removed