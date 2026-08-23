"""WhatsApp via the Twilio API.

Twilio relays through the official WhatsApp Business API, so this is the
reliable, ToS-clean option -- with one significant catch documented in the
README: outside a 24-hour window after your recipient messages you, WhatsApp
only permits pre-approved message templates. See README "The 24-hour rule".
"""

from __future__ import annotations

import os

from .base import SendError, require


class TwilioWhatsAppSender:
    name = "twilio"

    def __init__(
        self,
        from_: str | None = None,
        account_sid_env: str = "TWILIO_ACCOUNT_SID",
        auth_token_env: str = "TWILIO_AUTH_TOKEN",
        content_sid: str | None = None,
        **_options: object,
    ) -> None:
        self.from_ = from_ or os.environ.get("TWILIO_WHATSAPP_FROM")
        if not self.from_:
            raise SendError(
                "Set 'sender.from_' in config.yaml (or TWILIO_WHATSAPP_FROM) to your "
                "Twilio WhatsApp number, e.g. '+14155238886' for the sandbox."
            )
        self.account_sid = os.environ.get(account_sid_env)
        self.auth_token = os.environ.get(auth_token_env)
        if not self.account_sid or not self.auth_token:
            raise SendError(
                f"Missing Twilio credentials. Export {account_sid_env} and "
                f"{auth_token_env} before running (cron does not read your shell "
                "profile -- see README 'Secrets under cron')."
            )
        self.content_sid = content_sid

    @staticmethod
    def _address(phone: str) -> str:
        return phone if phone.startswith("whatsapp:") else f"whatsapp:{phone}"

    def send(self, phone: str, message: str) -> str:
        rest = require("twilio.rest", "twilio")
        client = rest.Client(self.account_sid, self.auth_token)
        params = {"from_": self._address(self.from_), "to": self._address(phone)}
        if self.content_sid:
            # Template send: the body travels as template variables.
            params["content_sid"] = self.content_sid
            params["content_variables"] = _as_variables(message)
        else:
            params["body"] = message
        try:
            created = client.messages.create(**params)
        except Exception as exc:  # twilio raises its own exception types
            raise SendError(f"Twilio rejected the message: {exc}") from exc
        return f"twilio sid={created.sid} status={created.status}"


def _as_variables(message: str) -> str:
    import json

    return json.dumps({"1": message})
