#!/usr/bin/env python3
"""Send scheduled iMessages to a recipient from macOS.

Subcommands:
    send      Send one message for a named schedule (this is what cron runs).
    list      Show the configured schedules and the cron lines they map to.
    install   Write this config's cron entries into the user's crontab.
    uninstall Remove those cron entries again.

Only the standard library is used, so the system python3 that ships with the
macOS Command Line Tools is enough.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "config.json"

CRON_BEGIN = "# >>> mom-texter begin >>>"
CRON_END = "# <<< mom-texter end <<<"

# Sent with `osascript - <phone> <text> <service>`; arguments arrive in argv so
# nothing in the message body needs escaping.
APPLESCRIPT = """
on run argv
    set phoneNumber to item 1 of argv
    set messageText to item 2 of argv
    set serviceName to item 3 of argv
    tell application "Messages"
        try
            if serviceName is "SMS" then
                set targetService to 1st account whose service type = SMS
            else
                set targetService to 1st account whose service type = iMessage
            end if
            set targetBuddy to participant phoneNumber of targetService
            send messageText to targetBuddy
        on error
            -- Older Messages versions, and accounts where the participant
            -- lookup fails, still accept a plain buddy reference.
            send messageText to buddy phoneNumber
        end try
    end tell
end run
"""


class ConfigError(Exception):
    pass


def load_config(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(
            f"No config at {path}. Copy config.example.json to config.json and edit it."
        )
    with path.open() as fh:
        config = json.load(fh)

    if not config.get("recipient"):
        raise ConfigError(f"{path}: 'recipient' is required (e.g. \"+15551234567\").")

    schedules = config.get("schedules")
    if not schedules:
        raise ConfigError(f"{path}: at least one entry under 'schedules' is required.")

    seen = set()
    for entry in schedules:
        name = entry.get("name")
        if not name:
            raise ConfigError(f"{path}: every schedule needs a 'name'.")
        if name in seen:
            raise ConfigError(f"{path}: duplicate schedule name {name!r}.")
        seen.add(name)
        if len(str(entry.get("cron", "")).split()) != 5:
            raise ConfigError(
                f"{path}: schedule {name!r} needs a 5-field 'cron' expression, "
                "e.g. \"0 8 * * *\"."
            )
        if not entry.get("messages"):
            raise ConfigError(f"{path}: schedule {name!r} has no 'messages'.")

    return config


def find_schedule(config: dict, name: str) -> dict:
    for entry in config["schedules"]:
        if entry["name"] == name:
            return entry
    known = ", ".join(e["name"] for e in config["schedules"])
    raise ConfigError(f"Unknown schedule {name!r}. Configured: {known}")


def state_dir(config: dict) -> Path:
    return Path(os.path.expanduser(config.get("state_dir", "~/.mom-texter")))


def read_state(config: dict) -> dict:
    path = state_dir(config) / "state.json"
    try:
        with path.open() as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def write_state(config: dict, state: dict) -> None:
    directory = state_dir(config)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "state.json").open("w") as fh:
        json.dump(state, fh, indent=2)


def pick_message(config: dict, schedule: dict) -> str:
    """Choose a random message, avoiding the one used last time."""
    messages = schedule["messages"]
    if len(messages) == 1:
        return messages[0]

    state = read_state(config)
    last = state.get("last_message", {}).get(schedule["name"])
    choices = [m for m in messages if m != last] or messages
    return random.choice(choices)


def record_send(config: dict, schedule_name: str, message: str) -> None:
    state = read_state(config)
    state.setdefault("last_message", {})[schedule_name] = message
    state.setdefault("last_sent_at", {})[schedule_name] = datetime.now().isoformat(
        timespec="seconds"
    )
    write_state(config, state)


def log(config: dict, line: str) -> None:
    directory = state_dir(config)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    with (directory / "sent.log").open("a") as fh:
        fh.write(f"{stamp} {line}\n")


def send_imessage(recipient: str, message: str, service: str) -> None:
    if sys.platform != "darwin":
        raise RuntimeError(
            "Sending requires macOS with the Messages app. Use --dry-run elsewhere."
        )
    result = subprocess.run(
        ["osascript", "-", recipient, message, service],
        input=APPLESCRIPT,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "osascript failed")


def cmd_send(args, config: dict) -> int:
    schedule = find_schedule(config, args.schedule)
    message = args.message or pick_message(config, schedule)
    recipient = config["recipient"]
    service = config.get("service", "iMessage")

    if args.dry_run:
        print(f"[dry-run] {service} to {recipient}: {message}")
        return 0

    jitter = int(schedule.get("jitter_minutes", config.get("jitter_minutes", 0)))
    if jitter > 0:
        delay = random.randint(0, jitter * 60)
        log(config, f"{args.schedule}: sleeping {delay}s (jitter)")
        time.sleep(delay)

    try:
        send_imessage(recipient, message, service)
    except RuntimeError as exc:
        log(config, f"{args.schedule}: FAILED: {exc}")
        print(f"Failed to send: {exc}", file=sys.stderr)
        return 1

    record_send(config, args.schedule, message)
    log(config, f"{args.schedule}: sent to {recipient}: {message}")
    print(f"Sent to {recipient}: {message}")
    return 0


def cron_lines(config: dict, config_path: Path) -> list[str]:
    python = sys.executable or "/usr/bin/python3"
    script = Path(__file__).resolve()
    lines = []
    for entry in config["schedules"]:
        command = (
            f"{python} {script} send --schedule {entry['name']} "
            f"--config {config_path}"
        )
        lines.append(f"{entry['cron']} {command}")
    return lines


def cmd_list(args, config: dict) -> int:
    print(f"Recipient: {config['recipient']} via {config.get('service', 'iMessage')}")
    print(f"State/log: {state_dir(config)}")
    print()
    for entry, line in zip(config["schedules"], cron_lines(config, args.config)):
        count = len(entry["messages"])
        print(f"{entry['name']}  ({entry['cron']}, {count} message variants)")
        for message in entry["messages"]:
            print(f"    - {message}")
        print(f"    cron: {line}")
        print()
    return 0


def current_crontab() -> str:
    result = subprocess.run(["crontab", "-l"], text=True, capture_output=True)
    # An empty crontab exits non-zero with "no crontab for <user>" on macOS.
    return result.stdout if result.returncode == 0 else ""


def strip_block(crontab: str) -> str:
    kept, inside = [], False
    for line in crontab.splitlines():
        if line.strip() == CRON_BEGIN:
            inside = True
            continue
        if line.strip() == CRON_END:
            inside = False
            continue
        if not inside:
            kept.append(line)
    return "\n".join(kept).strip()


def write_crontab(content: str) -> None:
    body = content.strip() + "\n" if content.strip() else ""
    result = subprocess.run(["crontab", "-"], input=body, text=True, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "crontab failed")


def cmd_install(args, config: dict) -> int:
    block = [CRON_BEGIN, *cron_lines(config, args.config), CRON_END]
    if args.print_only:
        print("\n".join(block))
        return 0

    existing = strip_block(current_crontab())
    updated = "\n".join(filter(None, [existing, "\n".join(block)]))
    write_crontab(updated)
    print(f"Installed {len(config['schedules'])} cron entries. Current crontab:\n")
    print(current_crontab())
    return 0


def cmd_uninstall(args, config: dict) -> int:
    crontab = current_crontab()
    if CRON_BEGIN not in crontab:
        print("No mom-texter entries found in the crontab.")
        return 0
    write_crontab(strip_block(crontab))
    print("Removed mom-texter cron entries.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    # --config lives on a shared parent so it is accepted both before and after
    # the subcommand; SUPPRESS keeps the subparser from clobbering a value that
    # was given up front. The real default is applied after parsing.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        type=lambda p: Path(p).expanduser().resolve(),
        default=argparse.SUPPRESS,
        help=f"Path to the config file (default: {DEFAULT_CONFIG})",
    )

    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], parents=[common]
    )
    sub = parser.add_subparsers(dest="command", required=True)

    send = sub.add_parser("send", parents=[common], help="Send one message for a schedule")
    send.add_argument("--schedule", required=True, help="Schedule name from the config")
    send.add_argument("--message", help="Send this exact text instead of picking one")
    send.add_argument(
        "--dry-run", action="store_true", help="Print what would be sent and exit"
    )
    send.set_defaults(func=cmd_send)

    listing = sub.add_parser(
        "list", parents=[common], help="Show schedules and their cron lines"
    )
    listing.set_defaults(func=cmd_list)

    install = sub.add_parser("install", parents=[common], help="Install cron entries")
    install.add_argument(
        "--print-only",
        action="store_true",
        help="Print the cron block instead of installing it",
    )
    install.set_defaults(func=cmd_install)

    uninstall = sub.add_parser(
        "uninstall", parents=[common], help="Remove the cron entries"
    )
    uninstall.set_defaults(func=cmd_uninstall)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not hasattr(args, "config"):
        args.config = DEFAULT_CONFIG
    try:
        config = load_config(args.config)
        return args.func(args, config)
    except (ConfigError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
