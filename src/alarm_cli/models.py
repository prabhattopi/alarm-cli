from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Any
from uuid import uuid4

_RELATIVE_RE = re.compile(r"^\+(\d+)([smhSMH])$")
_ABSOLUTE_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_MAX_LABEL_LENGTH = 100


class AlarmStatus(str, Enum):
    PENDING = "pending"
    SNOOZED = "snoozed"
    DISMISSED = "dismissed"


@dataclass(frozen=False)
class Alarm:
    id: str
    trigger_at: datetime
    label: str
    status: AlarmStatus
    created_at: datetime

    @property
    def is_active(self) -> bool:
        return self.status in (AlarmStatus.PENDING, AlarmStatus.SNOOZED)

    def is_due(self, now: datetime) -> bool:
        return self.is_active and now >= self.trigger_at

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "trigger_at": self.trigger_at.isoformat(),
            "label": self.label,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Alarm:
        if not isinstance(data, dict):
            raise ValueError("Alarm record must be a JSON object.")

        try:
            alarm_id = str(data["id"]).strip()
            if not alarm_id:
                raise ValueError("Alarm id cannot be empty.")

            trigger_at = datetime.fromisoformat(str(data["trigger_at"]))
            created_at = datetime.fromisoformat(str(data["created_at"]))
            if trigger_at.tzinfo is None or created_at.tzinfo is None:
                raise ValueError("Alarm timestamps must be timezone-aware.")

            status = AlarmStatus(str(data["status"]))
            label = str(data.get("label", "Alarm")).strip() or "Alarm"
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid alarm record: {exc}") from exc

        return cls(
            id=alarm_id,
            trigger_at=trigger_at,
            label=label,
            status=status,
            created_at=created_at,
        )


def validate_label(label: str | None) -> str:
    cleaned = (label or "").strip()
    if not cleaned:
        return "Alarm"
    if len(cleaned) > _MAX_LABEL_LENGTH:
        raise ValueError(f"Label must be at most {_MAX_LABEL_LENGTH} characters.")
    return cleaned


def parse_alarm_time(spec: str, now: datetime) -> datetime:
    """Parse '+10s' / '+5m' / '+2h' or 24-hour 'HH:MM[:SS]' into a future datetime."""
    if now.tzinfo is None:
        raise ValueError("Reference time 'now' must be timezone-aware.")

    raw = spec.strip()
    if not raw:
        raise ValueError("Time specification cannot be empty.")

    rel_match = _RELATIVE_RE.match(raw)
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2).lower()
        if amount <= 0:
            raise ValueError("Relative duration must be greater than zero.")

        delta = {
            "s": timedelta(seconds=amount),
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
        }[unit]
        return (now + delta).replace(microsecond=0)

    abs_match = _ABSOLUTE_RE.match(raw)
    if abs_match:
        hour = int(abs_match.group(1))
        minute = int(abs_match.group(2))
        second = int(abs_match.group(3) or 0)

        if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
            raise ValueError(
                f"Invalid 24-hour time '{raw}'. Use HH:MM or HH:MM:SS (00:00–23:59)."
            )

        target = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target

    raise ValueError(
        f"Unrecognized time format '{raw}'. Use HH:MM, HH:MM:SS, or +10s / +5m / +2h."
    )


def create_alarm(time_spec: str, now: datetime, label: str | None = None) -> Alarm:
    return Alarm(
        id=uuid4().hex[:8],
        trigger_at=parse_alarm_time(time_spec, now),
        label=validate_label(label),
        status=AlarmStatus.PENDING,
        created_at=now.replace(microsecond=0),
    )