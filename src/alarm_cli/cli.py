from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import TextIO

from alarm_cli import __version__
from alarm_cli.clock import Clock, SystemClock
from alarm_cli.models import Alarm, AlarmStatus, create_alarm
from alarm_cli.notifier import TerminalNotifier
from alarm_cli.scheduler import AlarmScheduler, TriggerAction, prompt_trigger_action
from alarm_cli.storage import AlarmStore, StorageError


def _format_day_label(target: datetime, now: datetime) -> str:
    target_date = target.date()
    today = now.date()
    if target_date == today:
        return "Today"
    if target_date == today + timedelta(days=1):
        return "Tomorrow"
    return target.strftime("%Y-%m-%d")


def _format_countdown(target: datetime, now: datetime) -> str:
    total_seconds = int((target - now).total_seconds())
    if total_seconds <= 0:
        return "due now"

    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)

    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if not parts or (days == 0 and hours == 0 and seconds > 0):
        parts.append(f"{seconds}s")
    return " ".join(parts)


def _add_store_option(parser: argparse.ArgumentParser, *, is_subparser: bool) -> None:
    default_val = argparse.SUPPRESS if is_subparser else None
    parser.add_argument(
        "--store",
        type=Path,
        default=default_val,
        help="Path to the JSON alarm store (overrides ALARM_CLI_STORE).",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="alarm",
        description="A clean, CLI-only alarm clock with atomic JSON storage.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    _add_store_option(parser, is_subparser=False)

    subparsers = parser.add_subparsers(dest="command", required=True)

    # alarm add
    add_parser = subparsers.add_parser(
        "add",
        help="Schedule a new alarm (e.g. '07:30', '14:00:30', '+10s', '+5m').",
    )
    add_parser.add_argument(
        "time",
        help="Trigger time as 24-hour HH:MM[:SS] or relative +10s / +5m / +2h.",
    )
    add_parser.add_argument(
        "-l",
        "--label",
        default=None,
        help="Optional alarm label (default: 'Alarm').",
    )
    _add_store_option(add_parser, is_subparser=True)

    # alarm list
    list_parser = subparsers.add_parser(
        "list",
        help="List scheduled alarms.",
    )
    list_parser.add_argument(
        "--active",
        action="store_true",
        help="Show only active (pending or snoozed) alarms.",
    )
    _add_store_option(list_parser, is_subparser=True)

    # alarm delete
    delete_parser = subparsers.add_parser(
        "delete",
        help="Delete an alarm by its ID.",
    )
    delete_parser.add_argument("id", help="Alarm ID to delete.")
    _add_store_option(delete_parser, is_subparser=True)

    # alarm clear
    clear_parser = subparsers.add_parser(
        "clear",
        help="Remove all alarms, or only dismissed ones.",
    )
    clear_parser.add_argument(
        "--dismissed",
        action="store_true",
        help="Remove only dismissed alarms.",
    )
    _add_store_option(clear_parser, is_subparser=True)

    # alarm watch
    watch_parser = subparsers.add_parser(
        "watch",
        help="Monitor alarms in the foreground and trigger when due.",
    )
    watch_parser.add_argument(
        "--snooze",
        type=int,
        default=5,
        help="Snooze duration in minutes (default: 5).",
    )
    watch_parser.add_argument(
        "--poll",
        type=float,
        default=0.5,
        help="Polling interval in seconds (default: 0.5).",
    )
    watch_parser.add_argument(
        "--no-sound",
        action="store_true",
        help="Disable alert sound and show terminal banners only.",
    )
    watch_parser.add_argument(
        "--exit-when-idle",
        action="store_true",
        help="Exit automatically once no active alarms remain.",
    )
    _add_store_option(watch_parser, is_subparser=True)

    return parser


def _handle_add(
    args: argparse.Namespace, store: AlarmStore, clock: Clock, out: TextIO
) -> int:
    now = clock.now()
    alarm = create_alarm(args.time, now, label=args.label)
    store.add(alarm)

    day_label = _format_day_label(alarm.trigger_at, now)
    time_str = alarm.trigger_at.strftime("%H:%M:%S %Z")
    countdown = _format_countdown(alarm.trigger_at, now)
    out.write(
        f"Scheduled alarm [{alarm.id}] '{alarm.label}' for "
        f"{day_label} at {time_str} (in {countdown}).\n"
    )
    return 0


def _handle_list(
    args: argparse.Namespace, store: AlarmStore, clock: Clock, out: TextIO
) -> int:
    alarms = store.list_alarms()
    if args.active:
        alarms = [alarm for alarm in alarms if alarm.is_active]

    if not alarms:
        out.write(
            "No alarms found. Use 'alarm add +10s --label \"Demo\"' to schedule one.\n"
        )
        return 0

    now = clock.now()
    header = f"{'ID':<10} {'STATUS':<10} {'TRIGGER AT':<22} {'IN':<12} LABEL\n"
    out.write(header)
    out.write("-" * (len(header) + 10) + "\n")

    for alarm in alarms:
        when = alarm.trigger_at.strftime("%Y-%m-%d %H:%M:%S")
        remaining = (
            _format_countdown(alarm.trigger_at, now)
            if alarm.is_active
            else "-"
        )
        out.write(
            f"{alarm.id:<10} {alarm.status.value:<10} {when:<22} "
            f"{remaining:<12} {alarm.label}\n"
        )
    return 0


def _handle_delete(
    args: argparse.Namespace, store: AlarmStore, out: TextIO, err: TextIO
) -> int:
    if store.delete(args.id):
        out.write(f"Deleted alarm [{args.id}].\n")
        return 0

    err.write(f"Error: Alarm '{args.id}' not found.\n")
    return 1


def _handle_clear(args: argparse.Namespace, store: AlarmStore, out: TextIO) -> int:
    removed = store.clear(only_dismissed=args.dismissed)
    scope = "dismissed " if args.dismissed else ""
    noun = "alarm" if removed == 1 else "alarms"
    out.write(f"Cleared {removed} {scope}{noun}.\n")
    return 0


def _handle_watch(
    args: argparse.Namespace,
    store: AlarmStore,
    clock: Clock,
    out: TextIO,
    input_fn: Callable[[str], str],
) -> int:
    active_count = sum(1 for alarm in store.list_alarms() if alarm.is_active)
    out.write(
        f"Watching {store.path} ({active_count} active alarm(s), "
        f"snooze={args.snooze}m). Press Ctrl+C to stop.\n"
    )
    out.flush()

    def interactive_prompt(alarm: Alarm) -> TriggerAction:
        action = prompt_trigger_action(
            alarm,
            snooze_minutes=args.snooze,
            input_fn=input_fn,
            out=out,
        )
        if action == TriggerAction.SNOOZE:
            out.write(f"  -> Snoozed [{alarm.id}] for {args.snooze}m.\n")
        else:
            out.write(f"  -> Dismissed [{alarm.id}].\n")
        out.flush()
        return action

    notifier = TerminalNotifier(sound=not args.no_sound, out=out)
    scheduler = AlarmScheduler(
        store=store,
        clock=clock,
        notifier=notifier,
        action_prompt=interactive_prompt,
        snooze_minutes=args.snooze,
        poll_interval=args.poll,
    )

    try:
        scheduler.watch(exit_when_idle=args.exit_when_idle)
    except KeyboardInterrupt:
        out.write("\nStopped watching alarms.\n")
        out.flush()
        return 0

    if args.exit_when_idle:
        out.write("No active alarms remaining. Exiting watch mode.\n")
        out.flush()
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    clock: Clock | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    input_fn: Callable[[str], str] = input,
) -> int:
    out_stream = out if out is not None else sys.stdout
    err_stream = err if err is not None else sys.stderr
    active_clock = clock if clock is not None else SystemClock()

    parser = build_parser()
    args = parser.parse_args(argv)
    store = AlarmStore(getattr(args, "store", None))

    try:
        if args.command == "add":
            return _handle_add(args, store, active_clock, out_stream)
        if args.command == "list":
            return _handle_list(args, store, active_clock, out_stream)
        if args.command == "delete":
            return _handle_delete(args, store, out_stream, err_stream)
        if args.command == "clear":
            return _handle_clear(args, store, out_stream)
        if args.command == "watch":
            return _handle_watch(args, store, active_clock, out_stream, input_fn)
    except ValueError as exc:
        err_stream.write(f"Error: {exc}\n")
        return 2
    except StorageError as exc:
        err_stream.write(f"Storage error: {exc}\n")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())