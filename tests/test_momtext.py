"""Tests for config parsing, message rotation, and crontab rendering."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dataclasses import replace  # noqa: E402

from momtext.config import ConfigError, parse  # noqa: E402
from momtext.crontab import BEGIN, END, merge, render_block  # noqa: E402
from momtext.messages import choose  # noqa: E402
from momtext.state import State  # noqa: E402


def make_raw(**overrides):
    raw = {
        "recipient": {"name": "Mom", "phone": "+15551234567"},
        "sender": {"backend": "console"},
        "schedules": [
            {"id": "morning", "cron": "0 8 * * *", "messages": ["a", "b", "c"]}
        ],
    }
    raw.update(overrides)
    return raw


class TestConfig:
    def test_parses_a_minimal_config(self):
        config = parse(make_raw())
        assert config.recipient.name == "Mom"
        assert config.backend == "console"
        assert config.slot("morning").pick == "random_no_repeat"

    def test_backend_options_exclude_the_backend_key(self):
        config = parse(make_raw(sender={"backend": "whatsapp_web", "headless": False}))
        assert config.backend_options == {"headless": False}

    @pytest.mark.parametrize("phone", ["5551234567", "+1 555 123 4567", "", "+0123"])
    def test_rejects_non_e164_numbers(self, phone):
        raw = make_raw()
        raw["recipient"]["phone"] = phone
        with pytest.raises(ConfigError, match="E.164"):
            parse(raw)

    def test_rejects_a_malformed_cron_expression(self):
        raw = make_raw()
        raw["schedules"][0]["cron"] = "0 8 * *"
        with pytest.raises(ConfigError, match="5-field"):
            parse(raw)

    def test_rejects_duplicate_slot_ids(self):
        raw = make_raw()
        raw["schedules"].append(dict(raw["schedules"][0]))
        with pytest.raises(ConfigError, match="Duplicate"):
            parse(raw)

    def test_rejects_a_slot_with_no_messages(self):
        raw = make_raw()
        raw["schedules"][0]["messages"] = []
        with pytest.raises(ConfigError, match="non-empty list"):
            parse(raw)

    def test_unknown_slot_lists_what_is_available(self):
        config = parse(make_raw())
        with pytest.raises(ConfigError, match="morning"):
            config.slot("evening")


class TestMessageChoice:
    def state(self, tmp_path):
        return State(tmp_path / "state.json")

    def test_sequential_cycles_in_order_and_wraps(self, tmp_path):
        slot = parse(make_raw()).slot("morning")
        slot = replace(slot, pick="sequential")
        state = self.state(tmp_path)
        picks = [choose(slot, state) for _ in range(4)]
        assert picks == ["a", "b", "c", "a"]

    def test_no_repeat_uses_every_message_before_repeating(self, tmp_path):
        slot = parse(make_raw()).slot("morning")
        state = self.state(tmp_path)
        rng = random.Random(0)
        picks = [choose(slot, state, rng) for _ in range(3)]
        assert sorted(picks) == ["a", "b", "c"]

    def test_no_repeat_never_sends_the_same_message_twice_running(self, tmp_path):
        slot = parse(make_raw()).slot("morning")
        state = self.state(tmp_path)
        rng = random.Random(7)
        picks = [choose(slot, state, rng) for _ in range(30)]
        assert all(a != b for a, b in zip(picks, picks[1:]))

    def test_rotation_survives_a_restart(self, tmp_path):
        slot = parse(make_raw()).slot("morning")
        first = self.state(tmp_path)
        seen = [choose(slot, first, random.Random(1))]
        first.save()

        second = self.state(tmp_path)
        seen.append(choose(slot, second, random.Random(1)))
        assert seen[0] != seen[1]

    def test_corrupt_state_does_not_stop_a_send(self, tmp_path):
        path = tmp_path / "state.json"
        path.write_text("{not json", encoding="utf-8")
        slot = parse(make_raw()).slot("morning")
        assert choose(slot, State(path)) in slot.messages


class TestState:
    def test_send_log_is_capped(self, tmp_path):
        state = State(tmp_path / "state.json")
        for i in range(600):
            state.record_send("morning", f"msg {i}", "console", ok=True)
        assert len(state.sends) == 500
        assert state.sends[-1]["message"] == "msg 599"

    def test_saves_and_reloads(self, tmp_path):
        path = tmp_path / "state.json"
        state = State(path)
        state.record_send("morning", "hi", "console", ok=False, detail="boom")
        state.save()

        reloaded = State(path).sends
        assert reloaded[-1]["ok"] is False
        assert reloaded[-1]["detail"] == "boom"


class TestCrontab:
    def test_renders_one_line_per_enabled_slot(self, tmp_path):
        raw = make_raw()
        raw["schedules"].append(
            {"id": "evening", "cron": "0 20 * * *", "messages": ["x"], "enabled": False}
        )
        block = render_block(parse(raw))
        assert "--slot morning" in block
        assert "0 8 * * * cd " in block
        # The disabled slot is commented out, not scheduled.
        assert "--slot evening" not in block
        assert "disabled" in block

    def test_merge_appends_when_no_block_exists(self):
        merged = merge("0 * * * * echo hi\n", render_block(parse(make_raw())))
        assert "0 * * * * echo hi" in merged
        assert merged.count(BEGIN) == 1

    def test_merge_replaces_an_existing_block(self):
        block = render_block(parse(make_raw()))
        once = merge("0 * * * * echo hi\n", block)
        twice = merge(once, block)
        assert twice.count(BEGIN) == 1
        assert twice.count(END) == 1
        assert "0 * * * * echo hi" in twice

    def test_merge_into_an_empty_crontab(self):
        merged = merge("", render_block(parse(make_raw())))
        assert merged.startswith(BEGIN)


class TestSendCommand:
    """The send path end-to-end, using the console backend."""

    def write_config(self, tmp_path, backend="console"):
        path = tmp_path / "config.yaml"
        path.write_text(
            "recipient:\n"
            "  name: Mom\n"
            '  phone: "+15551234567"\n'
            f"sender:\n  backend: {backend}\n"
            "schedules:\n"
            "  - id: morning\n"
            '    cron: "0 8 * * *"\n'
            "    pick: sequential\n"
            "    messages: [one, two, three]\n",
            encoding="utf-8",
        )
        return path

    def run(self, tmp_path, *extra, backend="console"):
        from momtext.cli import main

        config = self.write_config(tmp_path, backend)
        return main(
            ["-c", str(config), "--state", str(tmp_path / "state.json"), "send",
             "--slot", "morning", *extra]
        )

    def test_send_advances_the_rotation(self, tmp_path, capsys):
        assert self.run(tmp_path) == 0
        assert "one" in capsys.readouterr().out
        assert self.run(tmp_path) == 0
        assert "two" in capsys.readouterr().out

    def test_dry_run_does_not_use_the_real_backend(self, tmp_path, capsys):
        assert self.run(tmp_path, "--dry-run", backend="twilio") == 0
        assert "dry-run" in capsys.readouterr().out

    def test_explicit_message_overrides_the_rotation(self, tmp_path, capsys):
        assert self.run(tmp_path, "--message", "custom hello") == 0
        assert "custom hello" in capsys.readouterr().out

    def test_unknown_slot_fails_cleanly(self, tmp_path, capsys):
        from momtext.cli import main

        config = self.write_config(tmp_path)
        code = main(["-c", str(config), "send", "--slot", "nope"])
        assert code == 1
        assert "morning" in capsys.readouterr().err

    def test_a_failed_send_does_not_consume_the_message(self, tmp_path, capsys):
        # twilio with no credentials fails at construction time.
        assert self.run(tmp_path, backend="twilio") == 1
        capsys.readouterr()

        # The next attempt should offer the same message, not skip ahead.
        assert self.run(tmp_path) == 0
        assert "one" in capsys.readouterr().out

    def test_failures_are_recorded_in_history(self, tmp_path):
        assert self.run(tmp_path, backend="twilio") == 1
        assert State(tmp_path / "state.json").sends[-1]["ok"] is False
