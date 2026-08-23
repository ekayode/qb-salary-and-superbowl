"""Generating and installing the crontab block for the configured schedules."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

from .config import Config

BEGIN = "# >>> momtext >>>"
END = "# <<< momtext <<<"


def render_block(config: Config, log_file: Path | None = None) -> str:
    """Build the marker-delimited crontab block for every enabled slot."""
    python = shlex.quote(sys.executable)
    config_path = shlex.quote(str(Path(config.source_path or "config.yaml").resolve()))
    project = shlex.quote(str(Path(__file__).resolve().parent.parent))
    log = shlex.quote(str((log_file or Path.home() / ".local/state/momtext/cron.log").expanduser()))

    lines = [BEGIN, "# Managed by 'momtext install-cron'. Edits here get overwritten."]
    for slot in config.slots:
        if not slot.enabled:
            lines.append(f"# {slot.cron}  (slot '{slot.id}' is disabled in config.yaml)")
            continue
        command = (
            f"cd {project} && {python} -m momtext.cli send --slot {shlex.quote(slot.id)} "
            f"--config {config_path} >> {log} 2>&1"
        )
        lines.append(f"{slot.cron} {command}")
    lines.append(END)
    return "\n".join(lines) + "\n"


class CrontabUnavailable(RuntimeError):
    """The `crontab` command is not on this machine."""


def read_crontab() -> str:
    try:
        result = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, check=False
        )
    except FileNotFoundError as exc:
        raise CrontabUnavailable(
            "No 'crontab' command found on this machine. On macOS and most Linux "
            "distros it is built in; in a container you may need to install cron "
            "(e.g. 'apt-get install cron'). You can still copy the preview above "
            "into whatever scheduler you use."
        ) from exc
    # An empty crontab exits non-zero on most platforms; that is not an error.
    return result.stdout if result.returncode == 0 else ""


def merge(existing: str, block: str) -> str:
    """Replace an existing momtext block, or append a new one."""
    lines = existing.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == BEGIN), None)
    if start is None:
        prefix = existing if existing.endswith("\n") or not existing else existing + "\n"
        return prefix + block

    stop = next(
        (i for i in range(start + 1, len(lines)) if lines[i].strip() == END), len(lines) - 1
    )
    kept = lines[:start] + lines[stop + 1 :]
    body = "\n".join(kept).strip("\n")
    return (body + "\n\n" if body else "") + block


def install(content: str) -> None:
    subprocess.run(["crontab", "-"], input=content, text=True, check=True)
