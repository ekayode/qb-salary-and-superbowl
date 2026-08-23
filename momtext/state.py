"""Persistent state: which messages have been used, and what we have sent."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def default_state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".local" / "state"
    return root / "momtext"


class State:
    """A small JSON file tracking per-slot message rotation and a send log.

    Writes are atomic (temp file + rename) so a crash mid-send cannot leave a
    truncated file behind that would reset every slot's rotation.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path).expanduser() if path else default_state_dir() / "state.json"
        self._data = self._read()

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"slots": {}, "sends": []}
        try:
            with self.path.open(encoding="utf-8") as handle:
                data = json.load(handle)
        except (json.JSONDecodeError, OSError):
            # A corrupt state file should not stop today's message going out.
            return {"slots": {}, "sends": []}
        data.setdefault("slots", {})
        data.setdefault("sends", [])
        return data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.path.parent, delete=False
        )
        try:
            with handle:
                json.dump(self._data, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            os.replace(handle.name, self.path)
        except BaseException:
            Path(handle.name).unlink(missing_ok=True)
            raise

    def slot(self, slot_id: str) -> dict[str, Any]:
        return self._data["slots"].setdefault(slot_id, {})

    def record_send(
        self, slot_id: str, message: str, backend: str, ok: bool, detail: str = ""
    ) -> None:
        entry = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "slot": slot_id,
            "backend": backend,
            "ok": ok,
            "message": message,
        }
        if detail:
            entry["detail"] = detail
        sends = self._data["sends"]
        sends.append(entry)
        # Keep the log useful without letting it grow without bound.
        del sends[:-500]

    @property
    def sends(self) -> list[dict[str, Any]]:
        return list(self._data["sends"])
