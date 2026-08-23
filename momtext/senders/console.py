"""A backend that prints instead of sending. Useful for dry runs and tests."""

from __future__ import annotations


class ConsoleSender:
    name = "console"

    def __init__(self, **_options: object) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, phone: str, message: str) -> str:
        self.sent.append((phone, message))
        print(f"[dry-run] to {phone}: {message}")
        return "printed to stdout, nothing was actually sent"
