"""Command line entry point for momtext."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, config as config_module, crontab
from .config import Config, ConfigError
from .crontab import CrontabUnavailable
from .messages import choose
from .senders import SendError, build
from .state import State


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (ConfigError, SendError, CrontabUnavailable) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        # Someone piped us into `head`; that is not a failure.
        return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="momtext", description="Send scheduled WhatsApp messages to your mom."
    )
    parser.add_argument("--version", action="version", version=f"momtext {__version__}")
    parser.add_argument(
        "-c", "--config", help="Path to config.yaml (default: ./config.yaml)"
    )
    parser.add_argument("--state", help="Path to the state file")
    sub = parser.add_subparsers(dest="command", required=True)

    send = sub.add_parser("send", help="Send the message for one schedule slot")
    send.add_argument("--slot", required=True, help="Schedule id from config.yaml")
    send.add_argument(
        "-n", "--dry-run", action="store_true", help="Print the message, send nothing"
    )
    send.add_argument(
        "--headed", action="store_true", help="Show the browser (whatsapp_web backend)"
    )
    send.add_argument("--message", help="Send this exact text instead of picking one")
    send.set_defaults(handler=_cmd_send)

    login = sub.add_parser("login", help="Link WhatsApp Web by scanning a QR code")
    login.set_defaults(handler=_cmd_login)

    show = sub.add_parser("list", help="Show configured schedules and next run times")
    show.set_defaults(handler=_cmd_list)

    history = sub.add_parser("history", help="Show recent sends")
    history.add_argument("-n", "--limit", type=int, default=15)
    history.set_defaults(handler=_cmd_history)

    cron = sub.add_parser("install-cron", help="Write the schedules into your crontab")
    cron.add_argument(
        "--apply", action="store_true", help="Actually install (default: preview only)"
    )
    cron.add_argument("--log-file", help="Where cron output should be appended")
    cron.set_defaults(handler=_cmd_install_cron)

    return parser


def _load(args: argparse.Namespace) -> Config:
    return config_module.load(args.config)


def _cmd_send(args: argparse.Namespace) -> int:
    config = _load(args)
    slot = config.slot(args.slot)
    state = State(args.state)

    if not slot.enabled and not args.dry_run:
        print(f"slot {slot.id!r} is disabled in config.yaml; nothing sent")
        return 0

    message = args.message or choose(slot, state)
    backend = "console" if args.dry_run else config.backend
    options = dict(config.backend_options)
    if args.headed:
        options["headless"] = False

    try:
        # Building the sender can fail too (missing credentials, no saved
        # session); under cron that failure needs to reach the log as well.
        detail = build(backend, options).send(config.recipient.phone, message)
    except SendError as exc:
        # Log the failure, but discard the rotation advance `choose` made, so the
        # message we could not deliver comes up again next time rather than being
        # silently skipped. Reloading gives us the on-disk rotation back.
        failed = State(args.state)
        failed.record_send(slot.id, message, backend, ok=False, detail=str(exc))
        failed.save()
        raise

    state.record_send(slot.id, message, backend, ok=True, detail=detail)
    state.save()
    print(f"sent to {config.recipient.name} ({config.recipient.phone}): {message}")
    print(f"  {detail}")
    return 0


def _cmd_login(args: argparse.Namespace) -> int:
    config = _load(args)
    if config.backend != "whatsapp_web":
        print(
            f"backend is {config.backend!r}; login is only needed for 'whatsapp_web'",
            file=sys.stderr,
        )
        return 1
    sender = build(config.backend, config.backend_options)
    print(sender.login())
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    config = _load(args)
    print(f"recipient: {config.recipient.name} <{config.recipient.phone}>")
    print(f"backend:   {config.backend}")
    if config.timezone:
        print(f"timezone:  {config.timezone} (cron uses the machine's local time)")
    print()
    for slot in config.slots:
        flag = "" if slot.enabled else "  [disabled]"
        print(f"{slot.id}{flag}")
        print(f"  cron:     {slot.cron}  ({_describe(slot.cron)})")
        print(f"  pick:     {slot.pick}")
        print(f"  messages: {len(slot.messages)}")
        next_run = _next_run(slot.cron)
        if next_run:
            print(f"  next:     {next_run}")
    return 0


def _cmd_history(args: argparse.Namespace) -> int:
    state = State(args.state)
    sends = state.sends[-args.limit :]
    if not sends:
        print("no sends recorded yet")
        return 0
    for entry in sends:
        mark = "ok " if entry.get("ok") else "FAIL"
        print(f"{mark} {entry['at']}  {entry['slot']:<16} {entry['message']}")
        if not entry.get("ok") and entry.get("detail"):
            print(f"      {entry['detail']}")
    return 0


def _cmd_install_cron(args: argparse.Namespace) -> int:
    config = _load(args)
    log_file = Path(args.log_file).expanduser() if args.log_file else None
    block = crontab.render_block(config, log_file=log_file)

    if not args.apply:
        print("Preview only. Re-run with --apply to install.\n")
        print(block, end="")
        return 0

    crontab.install(crontab.merge(crontab.read_crontab(), block))
    print("crontab updated:\n")
    print(block, end="")
    return 0


DAY_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def _describe(expression: str) -> str:
    """A rough plain-English gloss. `momtext list` shows the exact next run too."""
    minute, hour, dom, month, dow = expression.split()
    if not (minute.isdigit() and hour.isdigit()) or dom != "*" or month != "*":
        return "custom schedule"
    at = f"{int(hour):02d}:{int(minute):02d}"
    if dow == "*":
        return f"daily at {at}"
    return f"{_days(dow)} at {at}"


def _days(dow: str) -> str:
    names = []
    for part in dow.split(","):
        if "-" in part:
            start, _, stop = part.partition("-")
            if start.isdigit() and stop.isdigit():
                names.append(f"{DAY_NAMES[int(start) % 7]}-{DAY_NAMES[int(stop) % 7]}")
                continue
        if part.isdigit():
            names.append(DAY_NAMES[int(part) % 7])
        else:
            return f"day-of-week {dow}"
    return ", ".join(names)


def _next_run(expression: str) -> str | None:
    try:
        from croniter import croniter
    except ImportError:
        return None
    from datetime import datetime

    return croniter(expression, datetime.now()).get_next(datetime).strftime("%a %Y-%m-%d %H:%M")


if __name__ == "__main__":
    raise SystemExit(main())
