# mom-texter

Sends scheduled iMessages from your Mac using the Messages app, fired by cron.
Messages come from your own number, so they look exactly like you typing them.
No API keys, no accounts, no per-message cost.

Requires: a Mac that is awake and signed into iMessage, and Python 3 (the one
from the Xcode Command Line Tools is fine).

## Setup

1. **Create your config.**

   ```sh
   cd mom-texter
   cp config.example.json config.json
   ```

   Edit `config.json`: set `recipient` to your mom's number in E.164 form
   (`+15551234567` — the same string Messages shows in the conversation), then
   write your own schedules and message variants.

2. **Test one send by hand**, before any cron is involved:

   ```sh
   python3 mom_texter.py send --schedule weekday-morning --dry-run   # prints only
   python3 mom_texter.py send --schedule weekday-morning             # really sends
   ```

   The first real send triggers a macOS automation permission prompt — allow
   Terminal to control Messages. Until you accept it, sends fail.

3. **Install the cron entries.**

   ```sh
   python3 mom_texter.py install
   ```

   This writes one cron line per schedule, fenced between `# >>> mom-texter`
   markers, and leaves the rest of your crontab alone. Re-running it replaces
   the block rather than duplicating it. `python3 mom_texter.py install
   --print-only` shows the lines without touching anything.

4. **Grant cron Full Disk Access** — System Settings → Privacy & Security →
   Full Disk Access → `+` → press <kbd>⌘⇧G</kbd>, enter `/usr/sbin/cron`, add
   it. Without this, cron jobs cannot drive Messages and every scheduled send
   silently fails while manual runs keep working. This is the single most
   common reason the thing "just stops working."

## Configuration

```jsonc
{
  "recipient": "+15551234567",   // E.164 number, or the Apple ID email
  "service": "iMessage",         // or "SMS" (needs Text Message Forwarding)
  "state_dir": "~/.mom-texter",  // where the log and state file live
  "jitter_minutes": 0,           // default jitter for all schedules

  "schedules": [
    {
      "name": "weekday-morning", // used by cron; must be unique
      "cron": "0 8 * * 1-5",     // min hour day-of-month month day-of-week
      "jitter_minutes": 10,      // optional, overrides the top-level value
      "messages": [              // one is picked at random per send
        "Morning Mom! Hope today treats you well ❤️",
        "Good morning! Thinking of you. Have a great day."
      ]
    }
  ]
}
```

Cron times are your Mac's local time and follow daylight saving automatically.

`jitter_minutes` delays the send by a random 0–N minutes so the texts don't
arrive at a robotic 8:00:00 every day. The cron job just sleeps for that long
before sending.

Message variants rotate: the script never picks the same message two runs in a
row for a given schedule (tracked in `~/.mom-texter/state.json`).

## Day-to-day use

```sh
python3 mom_texter.py list                              # schedules + cron lines
python3 mom_texter.py send --schedule sunday-call-nudge --message "Custom text"
python3 mom_texter.py uninstall                         # remove the cron block
tail -f ~/.mom-texter/sent.log                          # what was sent, and failures
```

Every send appends to `~/.mom-texter/sent.log` with a timestamp, the schedule,
and the exact text — that log is the place to look when something seems off.

## Gotchas worth knowing

- **The Mac has to be awake.** A sleeping or shut-down Mac skips the job
  entirely; cron does not catch up on missed runs. Schedule wakeups with
  `sudo pmset repeat wakeorpoweron MTWRFSU 07:55:00` a few minutes before your
  earliest send.
- **Messages must be signed in.** If you sign out of iMessage the AppleScript
  falls back to a plain buddy send, which may fail; check the log.
- **Number formatting matters.** If sends fail, open the conversation in
  Messages and copy the number exactly as shown there into `recipient`.
- **`config.json` is gitignored** since it holds a real phone number. Only
  `config.example.json` is committed.
- If you ever want these to run when your Mac is asleep or off, that needs a
  cloud SMS service (Twilio) instead of iMessage — a different sender, same
  config/schedule structure.
