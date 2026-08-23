"""WhatsApp via a logged-in WhatsApp Web session driven by Playwright.

Free and no business account needed: you scan the QR code once with your phone
(`momtext login`) and the session is kept in a browser profile directory. Every
later send reuses that profile.

Tradeoffs, honestly: this drives the normal web client, so it depends on
WhatsApp's DOM and on your phone-linked session staying valid (WhatsApp expires
linked devices after a stretch of inactivity). It is fine for a personal
message-your-mum script and is not something to build a product on.
"""

from __future__ import annotations

import urllib.parse
from pathlib import Path

from .base import SendError, require

WHATSAPP_URL = "https://web.whatsapp.com"

# WhatsApp ships obfuscated class names and renames test ids, so every element
# gets several candidate selectors, tried in order.
LOGGED_OUT_SELECTORS = (
    "canvas[aria-label*='crypt']",
    "[data-testid='qrcode']",
    "canvas[aria-label*='QR']",
)
COMPOSER_SELECTORS = (
    "div[aria-label='Type a message']",
    "footer div[contenteditable='true'][role='textbox']",
    "div[data-testid='conversation-compose-box-input']",
    "footer div[contenteditable='true']",
)
SEND_SELECTORS = (
    "button[aria-label='Send']",
    "span[data-icon='send']",
    "[data-testid='send']",
)
INVALID_SELECTORS = (
    "text=Phone number shared via url is invalid",
    "text=isn't on WhatsApp",
)


def default_profile_dir() -> Path:
    return Path.home() / ".local" / "share" / "momtext" / "browser-profile"


class WhatsAppWebSender:
    name = "whatsapp_web"

    def __init__(
        self,
        profile_dir: str | None = None,
        headless: bool = True,
        timeout_seconds: int = 90,
        executable_path: str | None = None,
        **_options: object,
    ) -> None:
        self.profile_dir = (
            Path(profile_dir).expanduser() if profile_dir else default_profile_dir()
        )
        self.headless = headless
        self.timeout_ms = max(timeout_seconds, 15) * 1000
        self.executable_path = executable_path

    def _launch(self, playwright, headless: bool):
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        kwargs = {
            "user_data_dir": str(self.profile_dir),
            "headless": headless,
            # WhatsApp Web refuses to load for some default automation UAs.
            "user_agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like "
                "Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
            "viewport": {"width": 1280, "height": 900},
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        if self.executable_path:
            kwargs["executable_path"] = self.executable_path
        return playwright.chromium.launch_persistent_context(**kwargs)

    def login(self) -> str:
        """Open a visible browser so you can scan the QR code once."""
        sync_api = require("playwright.sync_api", "playwright && playwright install chromium")
        with sync_api.sync_playwright() as playwright:
            context = self._launch(playwright, headless=False)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(WHATSAPP_URL, timeout=self.timeout_ms)
                print("Scan the QR code with WhatsApp on your phone:")
                print("  Settings -> Linked devices -> Link a device")
                self._wait_for_login(page, timeout_ms=5 * 60 * 1000)
            finally:
                context.close()
        return f"session saved to {self.profile_dir}"

    def _wait_for_login(self, page, timeout_ms: int) -> None:
        """Block until the chat list appears, meaning we are logged in."""
        selector = ", ".join(("div[aria-label='Chat list']", "#pane-side"))
        page.wait_for_selector(selector, timeout=timeout_ms, state="attached")

    def send(self, phone: str, message: str) -> str:
        sync_api = require("playwright.sync_api", "playwright && playwright install chromium")
        if not self.profile_dir.exists():
            raise SendError(
                f"No WhatsApp Web session at {self.profile_dir}. "
                "Run 'momtext login' once and scan the QR code."
            )

        query = urllib.parse.urlencode({"phone": phone.lstrip("+"), "text": message})
        url = f"{WHATSAPP_URL}/send?{query}"

        with sync_api.sync_playwright() as playwright:
            context = self._launch(playwright, headless=self.headless)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.set_default_timeout(self.timeout_ms)
                page.goto(url, timeout=self.timeout_ms)
                self._guard_logged_out(page)
                self._guard_invalid_number(page, phone)
                composer = self._find(page, COMPOSER_SELECTORS, "message box")
                composer.click()
                # The deep link prefills the composer; Enter sends it. If the
                # prefill was dropped, type the message ourselves first.
                if not (composer.inner_text() or "").strip():
                    composer.type(message, delay=10)
                page.keyboard.press("Enter")
                self._wait_until_sent(page)
            except sync_api.TimeoutError as exc:
                raise SendError(
                    "Timed out driving WhatsApp Web. If this keeps happening, run "
                    "'momtext send --slot ... --headed' to watch what it is doing."
                ) from exc
            except sync_api.Error as exc:
                first_line = str(exc).splitlines()[0] if str(exc) else "unknown error"
                raise SendError(f"WhatsApp Web automation failed: {first_line}") from exc
            finally:
                context.close()
        return "sent via WhatsApp Web"

    def _guard_logged_out(self, page) -> None:
        for selector in LOGGED_OUT_SELECTORS:
            if page.locator(selector).count():
                raise SendError(
                    "WhatsApp Web is asking for a QR code, so the saved session "
                    "expired. Run 'momtext login' again to re-link."
                )

    def _guard_invalid_number(self, page, phone: str) -> None:
        for selector in INVALID_SELECTORS:
            if page.locator(selector).count():
                raise SendError(
                    f"WhatsApp says {phone} is not a reachable WhatsApp number. "
                    "Check the country code in config.yaml."
                )

    def _find(self, page, selectors: tuple[str, ...], label: str):
        page.wait_for_selector(", ".join(selectors), state="visible")
        for selector in selectors:
            locator = page.locator(selector).first
            if locator.count() and locator.is_visible():
                return locator
        raise SendError(
            f"Could not find the {label} on WhatsApp Web. The page layout may have "
            "changed; update the selectors in momtext/senders/whatsapp_web.py."
        )

    def _wait_until_sent(self, page) -> None:
        """Wait for the outgoing message to leave the composer.

        A delivered message shows a status tick; we settle for the composer
        emptying plus a short grace period, which is what actually indicates
        WhatsApp accepted the send.
        """
        composer = page.locator(", ".join(COMPOSER_SELECTORS)).first
        page.wait_for_function(
            """(selectors) => {
                const el = document.querySelector(selectors);
                return el !== null && el.innerText.trim() === '';
            }""",
            arg=", ".join(COMPOSER_SELECTORS),
            timeout=self.timeout_ms,
        )
        del composer
        page.wait_for_timeout(2500)
