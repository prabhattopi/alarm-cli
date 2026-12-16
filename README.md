# alarm-cli

> A clean, modular, zero-database Python CLI alarm clock built with only the Python standard library at runtime and a deterministic `pytest` suite.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Dependencies: Zero Runtime](https://img.shields.io/badge/runtime%20deps-stdlib%20only-brightgreen.svg)
![Tests: 50 Passing](https://img.shields.io/badge/tests-50%20passing-success.svg)
![Platforms: Windows | macOS | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

---

## Table of Contents

- [Quickstart](#quickstart)
- [CLI Usage](#cli-usage)
- [Custom Storage Location](#custom-storage-location)
- [Exit Codes](#exit-codes)
- [Architecture](#architecture)
- [Key Engineering Decisions](#key-engineering-decisions)
- [Edge Cases Handled](#edge-cases-handled)
- [Trade-offs & What I'd Build Next](#trade-offs--what-id-build-next)

---

## Quickstart

Requires **Python 3.10+**.

```bash
git clone https://github.com/prabhattopi/alarm-cli.git
cd alarm-cli

python -m venv .venv

# Windows (Git Bash)
source .venv/Scripts/activate

# Windows (PowerShell)
# .\.venv\Scripts\Activate.ps1

# macOS / Linux
# source .venv/bin/activate

pip install -e ".[dev]"
pytest -v
```

---

## CLI Usage

```bash
# Schedule alarms using relative offsets or 24-hour time (past times roll over to tomorrow)
alarm add +10s --label "Stretch"
alarm add +5m --label "Tea Break"
alarm add 07:30 --label "Morning Standup"
alarm add 18:45:30 --label "Wrap Up"

# List all alarms, or only active (pending / snoozed) alarms
alarm list
alarm list --active

# Start the foreground watcher (prompts to [d]ismiss or [s]nooze on trigger)
alarm watch
alarm watch --snooze 5 --poll 0.5
alarm watch --no-sound --exit-when-idle

# Remove alarms
alarm delete <alarm_id>
alarm clear --dismissed
alarm clear
```

### Command Reference

| Command | Options & Arguments | Description |
| :--- | :--- | :--- |
| `alarm add <time>` | `-l`, `--label TEXT` | Schedule an alarm (`HH:MM`, `HH:MM:SS`, or `+10s` / `+5m` / `+2h`). |
| `alarm list` | `--active` | List all alarms, or filter to pending/snoozed alarms only. |
| `alarm watch` | `--snooze MIN` (`5`), `--poll SEC` (`0.5`), `--no-sound`, `--exit-when-idle` | Monitor alarms in the foreground and trigger banners/audio when due. |
| `alarm delete <id>` | — | Delete a specific alarm by its ID. |
| `alarm clear` | `--dismissed` | Remove all alarms, or only dismissed ones. |
| Global flags | `--store PATH`, `--version` | Override JSON storage path or print the installed version. |

---

## Custom Storage Location

By default, alarms are stored at `~/.alarm_cli/alarms.json`. You can override this path per command or via environment variable:

```bash
alarm --store ./demo_alarms.json add +10s --label "Isolated Demo"
ALARM_CLI_STORE=./demo_alarms.json alarm list
```

---

## Exit Codes

| Code | Meaning |
| :---: | :--- |
| `0` | Success (including graceful `Ctrl+C` exit in `watch` mode). |
| `1` | Runtime error (missing alarm ID or storage read/corruption error). |
| `2` | Invalid user input (malformed time format, invalid snooze/poll config, or invalid CLI arguments). |

---

## Architecture

The codebase separates domain logic, persistence, side effects, scheduling, and CLI orchestration into focused modules:

```text
alarm-cli/
├── pyproject.toml
├── README.md
├── src/alarm_cli/
│   ├── __init__.py     # Package version
│   ├── clock.py        # Clock protocol (SystemClock in prod, FakeClock in tests)
│   ├── models.py       # Alarm dataclass, status enum, time parser & validation
│   ├── storage.py      # Versioned JSON store with atomic writes & corruption errors
│   ├── notifier.py     # Terminal banner + cross-platform audio fallback
│   ├── scheduler.py    # Polling loop, trigger/snooze/dismiss transitions
│   └── cli.py          # Thin argparse composition root & output formatting
└── tests/
    ├── test_smoke.py
    ├── test_models.py
    ├── test_storage.py
    ├── test_scheduler.py
    └── test_cli.py
```

---

## Key Engineering Decisions

- **Zero Runtime Dependencies (`argparse` stdlib):** Keeps setup friction minimal for reviewers across Windows, macOS, and Linux. `pytest` is the only dev dependency.
- **Atomic JSON Persistence (`mkstemp` + `fsync` + `os.replace`):** Without a database, writing directly to `alarms.json` risks half-written files on crashes or interrupts. `AlarmStore.save()` writes to a temporary file in the same directory, flushes to disk with `os.fsync()`, closes the descriptor, and atomically swaps it via `os.replace()`.
- **Fail-Loudly on Corrupted State:** If `alarms.json` contains malformed JSON, an unsupported schema version, or invalid entries, `AlarmStore.load()` raises `StorageError` and leaves the file untouched instead of silently resetting user data.
- **Timezone-Aware Timestamps Throughout:** `SystemClock.now()` attaches the local timezone offset (`datetime.now().astimezone()`). `parse_alarm_time()` and `Alarm.from_dict()` reject naive datetimes early, avoiding offset-naive vs. offset-aware comparison errors.
- **Injectable Dependencies for Fast, Deterministic Tests:** `Clock`, `Notifier`, streams (`out`/`err`), and `input_fn` are injected rather than hardcoded. All 50 tests—including midnight rollover, 5-minute snooze windows, 2-hour clock jumps, simulated rename failures, and `Ctrl+C` handling—run without real sleeps.
- **Short-Interval Reload Polling in `watch`:** Rather than sleeping for the full remaining duration of the next alarm, `AlarmScheduler` polls and reloads state every `0.5s` by default. Alarms added or deleted from another terminal are picked up promptly, and missed alarms after laptop sleep/hibernate trigger immediately with a delay notice.

---

## Edge Cases Handled

- **Past-time rollover:** Setting `07:30` when it is `14:00` schedules for tomorrow at `07:30` and prints `Tomorrow` explicitly.
- **Exact current minute:** Setting the exact current `HH:MM` rolls forward to tomorrow instead of firing immediately.
- **Corrupted or incompatible store:** Surfaces a clean `Storage error:` message on `stderr` with exit code `1` and preserves the original file.
- **Interrupted atomic writes:** Cleans up leftover `.tmp` files and keeps the previous valid `alarms.json` intact.
- **Non-interactive stdin (`EOF`) & `Ctrl+C`:** Defaults safely to dismiss on `EOFError` and exits cleanly with code `0` on `KeyboardInterrupt`.
- **Cross-platform alert sound:** Uses `winsound.Beep` on Windows, `afplay` on macOS, and falls back to the terminal bell (`\a`) on Linux or headless terminals.

---

## Trade-offs & What I'd Build Next

- **Polling vs. Event-Driven Wakeups:** Short-interval polling (`0.5s`) keeps a zero-dependency foreground CLI simple, but frequent CPU wakeups are suboptimal for long-running battery-powered sessions. For a production daemon, I would sleep until the earliest alarm deadline and wake early on store mutations via OS file events (`inotify` / `FSEvents` / `ReadDirectoryChangesW`) or IPC—or delegate scheduling to OS-native timers (`systemd` timers, `launchd`, Windows Task Scheduler) so alarms fire even when the terminal is closed.
- **Single-Watcher Concurrency:** Atomic `os.replace` protects against file corruption, but running two `alarm watch` processes simultaneously can still trigger the same alarm twice (last-write-wins). Adding a watcher PID lockfile or advisory file locking (`fcntl` / `msvcrt`) would enforce single-active-watcher ownership.
- **CLI Ergonomics:** Machine-readable `--json` output for scripting, short ID prefix matching (e.g., `alarm delete 9253`), `SIGTERM` handling, and recurring schedules (`--repeat daily|weekdays`).
