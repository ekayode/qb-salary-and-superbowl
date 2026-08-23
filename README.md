# momtext

A small scheduler that sends WhatsApp messages to your mom at times you choose.
You define slots in a YAML file — each with a cron time and a pool of messages —
and cron fires the script. It rotates through the pool so she doesn't get the
same line every Monday.

```
$ momtext list
recipient: Mom <+15551234567>
backend:   whatsapp_web

weekday_morning
  cron:     0 8 * * 1-5  (Mon-Fri at 08:00)
  pick:     random_no_repeat
  messages: 4
  next:     Mon 2026-08-24 08:00
```

## Setup

```bash
pip install -e .                   # gives you the `momtext` command
playwright install chromium        # only for the whatsapp_web backend
cp config.example.yaml config.yaml # then edit it
```

Without installing, every command below also works as
`python3 -m momtext.cli ...` from the project directory.

Edit `config.yaml`: put your mom's number in E.164 form (`+15551234567` — country
code, no spaces), then write your schedules. `config.yaml` is gitignored, so her
number and your messages stay off GitHub.

Link WhatsApp once, and check it works:

```bash
momtext login                              # scan the QR with your phone
momtext send --slot weekday_morning -n     # -n prints, sends nothing
momtext send --slot weekday_morning        # for real
```

Then install the schedule:

```bash
momtext install-cron           # preview the crontab lines
momtext install-cron --apply   # install them
```

`install-cron` writes a marker-delimited block into your crontab, so re-running it
updates that block in place and leaves your other cron jobs alone.

## Picking a backend

**`whatsapp_web`** (the default) drives a logged-in WhatsApp Web session with
Playwright. Free, no business account, messages come from your own number. You
scan a QR code once (`momtext login`) and the session lives in a browser profile
under `~/.local/share/momtext/`.

The honest caveats: it depends on WhatsApp's page structure, so a redesign can
break it (the selectors are all in one place, `momtext/senders/whatsapp_web.py`,
with several fallbacks each). WhatsApp also expires linked devices after a long
idle stretch, at which point you re-run `momtext login`. And automating the web
client isn't something WhatsApp formally supports — fine for messaging your own
mother, not something to build a product on. Run `momtext history` now and then,
or check the cron log, so a silently expired session doesn't go unnoticed.

**`twilio`** goes through the official WhatsApp Business API. Reliable and fully
supported, at roughly half a cent per message, but see the next section.

### The 24-hour rule

This is the thing that surprises people, and it applies to Twilio and to Meta's
Cloud API alike: WhatsApp only lets a business send **free-form** text within 24
hours of the recipient's last message. Outside that window you may only send
**pre-approved templates**.

For a daily good-morning text where your mom doesn't reply every day, that means
you need an approved template, and every message has to fit it. A template with a
variable — `Hi Mom, {{1}}` — lets you vary the text, and `sender.content_sid` in
the config sends through one. Twilio's WhatsApp **sandbox** is free and good for
testing, but it needs the recipient to re-join by messaging a code every 72 hours,
so it isn't a fit for an unattended schedule.

This constraint is the reason `whatsapp_web` is the default despite being scrappier.

## How messages are chosen

Each slot has a `pick` strategy:

- **`random_no_repeat`** (default) — shuffles the pool and draws without
  replacement, reshuffling when empty. Every message gets used before any repeats,
  and it won't send the same one twice in a row across a reshuffle.
- **`random`** — plain random each time; repeats are possible.
- **`sequential`** — straight through the list in order, then wraps.

Rotation state lives in `~/.local/state/momtext/state.json`, along with a log of
the last 500 sends. A send that *fails* doesn't consume its message — the same one
comes up again next time rather than being silently skipped.

## Secrets under cron

Cron does not read your shell profile, so `TWILIO_ACCOUNT_SID` and friends won't
be set. Put them at the top of your crontab:

```
TWILIO_ACCOUNT_SID=ACxxxxxxxx
TWILIO_AUTH_TOKEN=xxxxxxxx
```

## Timing gotchas

- **Cron uses the machine's local time.** The `timezone` field in the config is a
  note to yourself, not something cron reads. If you travel or your laptop changes
  timezone, the sends move with it.
- **Cron only fires while the machine is awake.** On a laptop that sleeps at
  night, an 8am job may fire late or not at all. On macOS, `launchd` handles this
  better than cron — a `StartCalendarInterval` job runs at the next wake if it was
  missed. macOS also requires giving `cron` Full Disk Access under System Settings
  → Privacy & Security before it can run reliably.
- The `whatsapp_web` backend takes 15–30 seconds per send, since it starts a
  browser and waits for WhatsApp to load.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "WhatsApp Web is asking for a QR code" | Session expired — run `momtext login` again. |
| "Could not find the message box" | WhatsApp changed its layout; update the selectors in `momtext/senders/whatsapp_web.py`. |
| Timeouts, and you want to see why | `momtext send --slot X --headed` shows the browser. |
| "Executable doesn't exist at …" | Your Playwright and Chromium versions disagree. Run `playwright install chromium`, or point `sender.executable_path` at a Chromium binary you already have. |
| Nothing happens at the scheduled time | Check the cron log (`~/.local/state/momtext/cron.log`) and `momtext history`. |

## Commands

| Command | What it does |
| --- | --- |
| `send --slot ID` | Send that slot's message. `-n` for a dry run, `--message` to override the text, `--headed` to watch the browser. |
| `login` | Scan the QR code to link WhatsApp Web. |
| `list` | Show every schedule and its next run time. |
| `history [-n N]` | Recent sends, with failures and their reasons. |
| `install-cron [--apply]` | Preview or install the crontab block. |

## Tests

```bash
python3 -m pytest tests/ -q
```

Covers config validation, the rotation strategies, state persistence, crontab
merging, and the send path with a console backend. The WhatsApp Web automation
itself isn't covered by tests — it needs a live logged-in session.
