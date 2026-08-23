"""Loading and validation for the momtext YAML config."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

E164 = re.compile(r"^\+[1-9]\d{7,14}$")
CRON_FIELD_COUNT = 5

DEFAULT_CONFIG_PATHS = (
    Path("config.yaml"),
    Path.home() / ".config" / "momtext" / "config.yaml",
)

PICK_STRATEGIES = ("random_no_repeat", "random", "sequential")


class ConfigError(ValueError):
    """Raised when the config file is missing something we need."""


@dataclass(frozen=True)
class Recipient:
    name: str
    phone: str


@dataclass(frozen=True)
class Slot:
    id: str
    cron: str
    messages: tuple[str, ...]
    pick: str = "random_no_repeat"
    enabled: bool = True


@dataclass(frozen=True)
class Config:
    recipient: Recipient
    slots: tuple[Slot, ...]
    backend: str = "console"
    timezone: str | None = None
    backend_options: dict[str, Any] = field(default_factory=dict)
    source_path: Path | None = None

    def slot(self, slot_id: str) -> Slot:
        for slot in self.slots:
            if slot.id == slot_id:
                return slot
        known = ", ".join(s.id for s in self.slots) or "(none defined)"
        raise ConfigError(f"No slot named {slot_id!r}. Known slots: {known}")


def find_config(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Return the config path to use, or raise if we cannot find one."""
    if explicit is not None:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ConfigError(f"Config file not found: {path}")
        return path
    for candidate in DEFAULT_CONFIG_PATHS:
        if candidate.is_file():
            return candidate
    looked = ", ".join(str(p) for p in DEFAULT_CONFIG_PATHS)
    raise ConfigError(
        f"No config file found. Looked in: {looked}. "
        "Copy config.example.yaml to config.yaml to get started."
    )


def load(explicit: str | os.PathLike[str] | None = None) -> Config:
    path = find_config(explicit)
    with path.open(encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} should contain a YAML mapping at the top level.")
    return parse(raw, source_path=path)


def parse(raw: dict[str, Any], source_path: Path | None = None) -> Config:
    recipient = _parse_recipient(raw.get("recipient"))
    slots = _parse_slots(raw.get("schedules"))

    sender = raw.get("sender") or {}
    if not isinstance(sender, dict):
        raise ConfigError("'sender' should be a mapping.")
    backend = sender.get("backend", "console")
    if not isinstance(backend, str):
        raise ConfigError("'sender.backend' should be a string.")
    options = {k: v for k, v in sender.items() if k != "backend"}

    timezone = raw.get("timezone")
    if timezone is not None and not isinstance(timezone, str):
        raise ConfigError("'timezone' should be a string like 'America/New_York'.")

    return Config(
        recipient=recipient,
        slots=slots,
        backend=backend,
        timezone=timezone,
        backend_options=options,
        source_path=source_path,
    )


def _parse_recipient(raw: Any) -> Recipient:
    if not isinstance(raw, dict):
        raise ConfigError("'recipient' is required and should be a mapping.")
    phone = raw.get("phone")
    if not isinstance(phone, str) or not E164.match(phone.strip()):
        raise ConfigError(
            "'recipient.phone' must be in E.164 format, e.g. '+15551234567' "
            "(country code, no spaces or dashes)."
        )
    name = raw.get("name", "Mom")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError("'recipient.name' should be a non-empty string.")
    return Recipient(name=name.strip(), phone=phone.strip())


def _parse_slots(raw: Any) -> tuple[Slot, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("'schedules' is required and should be a non-empty list.")

    slots: list[Slot] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ConfigError(f"schedules[{index}] should be a mapping.")

        slot_id = entry.get("id")
        if not isinstance(slot_id, str) or not slot_id.strip():
            raise ConfigError(f"schedules[{index}].id is required.")
        slot_id = slot_id.strip()
        if slot_id in seen:
            raise ConfigError(f"Duplicate schedule id {slot_id!r}.")
        seen.add(slot_id)

        cron = entry.get("cron")
        if not isinstance(cron, str) or len(cron.split()) != CRON_FIELD_COUNT:
            raise ConfigError(
                f"schedules[{slot_id}].cron must be a 5-field cron expression, "
                "e.g. '0 8 * * *' for 8:00am daily."
            )

        raw_messages = entry.get("messages")
        if not isinstance(raw_messages, list) or not raw_messages:
            raise ConfigError(f"schedules[{slot_id}].messages must be a non-empty list.")
        messages: list[str] = []
        for message in raw_messages:
            if not isinstance(message, str) or not message.strip():
                raise ConfigError(
                    f"schedules[{slot_id}].messages entries must be non-empty strings."
                )
            messages.append(message.strip())

        pick = entry.get("pick", "random_no_repeat")
        if pick not in PICK_STRATEGIES:
            raise ConfigError(
                f"schedules[{slot_id}].pick must be one of {', '.join(PICK_STRATEGIES)}."
            )

        slots.append(
            Slot(
                id=slot_id,
                cron=cron.strip(),
                messages=tuple(messages),
                pick=pick,
                enabled=bool(entry.get("enabled", True)),
            )
        )
    return tuple(slots)
