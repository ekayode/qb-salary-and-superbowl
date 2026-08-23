"""Sender interface shared by every backend."""

from __future__ import annotations

from typing import Any, Protocol


class SendError(RuntimeError):
    """Raised when a backend could not deliver the message."""


class Sender(Protocol):
    name: str

    def send(self, phone: str, message: str) -> str:
        """Deliver `message` to `phone`. Return a short human-readable detail.

        Raise SendError if delivery failed.
        """


def require(module: str, extra: str) -> Any:
    """Import an optional dependency with an actionable error message."""
    import importlib

    try:
        return importlib.import_module(module)
    except ImportError as exc:  # pragma: no cover - depends on install state
        raise SendError(
            f"This backend needs the '{module}' package. Install it with: "
            f"pip install {extra}"
        ) from exc
