"""Backend registry."""

from __future__ import annotations

from typing import Any

from .base import SendError, Sender

BACKENDS = ("whatsapp_web", "twilio", "console")


def build(backend: str, options: dict[str, Any] | None = None) -> Sender:
    options = dict(options or {})
    if backend == "whatsapp_web":
        from .whatsapp_web import WhatsAppWebSender

        return WhatsAppWebSender(**options)
    if backend == "twilio":
        from .twilio_sender import TwilioWhatsAppSender

        return TwilioWhatsAppSender(**options)
    if backend == "console":
        from .console import ConsoleSender

        return ConsoleSender(**options)
    raise SendError(
        f"Unknown sender backend {backend!r}. Choose one of: {', '.join(BACKENDS)}."
    )


__all__ = ["BACKENDS", "SendError", "Sender", "build"]
