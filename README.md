# Pingly

Personal SMS scheduling via Twilio. Web UI + CLI, SQLite, dry-run by default.

> **Personal use only.** This is built for sending small numbers of texts to people you personally know — not for marketing or bulk campaigns.

## Features

- Schedule SMS by recipient name, phone, message, and send time
- Web UI: dashboard, new message (with preview/confirm), CSV import, message detail
- Cancel pending, retry failed
- CLI for everything the web does
- Worker process polls every 30 seconds for due messages
- Dry-run by default — set `ENABLE_LIVE_SENDS=true` to send real SMS
- Duplicate-send safe: messages claim `pending → sending → sent/failed`

## Project layout

```
pingly/
├── app.py                  CLI entry
├── pingly/                 application code
│   ├── config.py           env vars
│   ├── db.py               SQLite layer + safe status transitions
│   ├── twilio_client.py    send (and dry-run)
│   ├── worker.py           polling loop
│   ├── web.py              Flask app
│   ├── csv_import.py       CSV → DB
│   └── validators.py
├── templates/              Jinja templates
├── static/style.css
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── .env.example
```

## Setup (local)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # then edit
python app.py init-db
```

Edit `.env` with your Twilio creds. Keep `ENABLE_LIVE_SENDS=false` until you're sure.

### Run the web UI

```bash
python app.py web
# open http://localhost:5000
```

### Run the worker

```bash
python app.py worker
# or force dry-run regardless of the env var:
python app.py worker --dry-run
```

Run the web and the worker in **two separate terminals**. The worker is what
actually sends scheduled messages — the web UI only queues them.

## CLI

```bash
# init the SQLite db
python app.py init-db

# queue one message
python app.py add \
  --to "+14355551212" \
  --name "Pete" \
  --message "Hey Pete, quick reminder about tomorrow." \
  --send-at "2026-05-18 09:00"

# bulk import
python app.py import-csv messages.csv

# list everything / by status
python app.py list
python app.py list --status pending

# cancel a pending message
python app.py cancel --id 12

# scheduler/worker (this is what actually sends)
python app.py worker
python app.py worker --dry-run

# web UI
python app.py web
```

### CSV format

```
name,phone,message,send_at
Pete,+14355551212,"Hey Pete, quick reminder about tomorrow.","2026-05-18 09:00"
Jane,+14155551212,"Lunch Friday?","2026-05-20 11:30"
```

Header row required. `send_at` is `YYYY-MM-DD HH:MM` (local time of the host).

## Configuration

All settings are environment variables (see `.env.example`).

| Variable              | Purpose                                                |
|-----------------------|--------------------------------------------------------|
| `TWILIO_ACCOUNT_SID`  | Twilio account SID                                     |
| `TWILIO_AUTH_TOKEN`   | Twilio auth token                                      |
| `TWILIO_FROM_NUMBER`  | Sender number in E.164, e.g. `+15555550123`            |
| `ENABLE_LIVE_SENDS`   | `true` to actually send SMS; anything else = dry-run   |
| `PINGLY_DB`           | SQLite file path (default `pingly.db`)                 |
| `FLASK_HOST`/`FLASK_PORT` | Web UI bind                                        |

The web UI shows a banner indicating whether live sending is enabled.

## Docker

```bash
cp .env.example .env       # then edit
docker compose up --build
# web at http://localhost:8080; worker runs as a sibling container
```

The first `docker compose up` automatically creates the schema on first DB access
via `init-db` from the host, or you can run it inside the container:

```bash
docker compose run --rm web python app.py init-db
```

Data persists in the `pingly-data` named volume.

## Safety notes

- Default is dry-run; the worker prints `[DRY-RUN]` when not actually sending.
- The web banner reads **LIVE sending is ENABLED** when `ENABLE_LIVE_SENDS=true`.
- Credentials are read only on the server; nothing Twilio is exposed to the browser.
- A message can only be claimed from `pending` once; if the worker crashes
  mid-send, the message ends up in `sending` and won't be re-sent. To recover,
  inspect the row and `UPDATE messages SET status='pending'` if you're sure no
  SMS went out, or `'failed'` if you want to flag it.

## License

Private/personal. Do whatever — at your own risk.
