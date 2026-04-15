# paleo-bot

Polls [bourse.paleo.ch](https://bourse.paleo.ch/list/otherProducts) for available Paleo Festival tickets and sends a push notification via [ntfy.sh](https://ntfy.sh) when a ticket matching your target date becomes available. I want some tickets mate... This was quickly designed to run as a systemd service.

## Requirements

- Python 3.14+
- A [Scrappey](https://scrappey.com) API key
- The [ntfy iOS/Android app](https://ntfy.sh) installed on your phone
- [Playwright](https://playwright.dev/python/) + Chromium (only needed for `--add-to-cart`)

## Installation

### Clone and enter the repo

```bash
git clone https://github.com/harishhary/paleo-bot.git
cd paleo-bot
```

### Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Install dependencies

```bash
pip install click requests loguru backoff scrappeycom beautifulsoup4 playwright
playwright install chromium
```

> `playwright` and `playwright install chromium` are only required if you use `--add-to-cart`.

## Usage

```bash
python paleo_bot.py [OPTIONS]

Options:
  --name TEXT         Your name (used in logs).            [required]
  --date TEXT         Date to watch, e.g. "Thursday 23 July 2026". [required]
  --ntfy-topic TEXT   ntfy.sh topic to publish alerts to.  [required]
  --log-file PATH     Path to log file.
  -v, --verbose       Enable DEBUG-level logging.
  --interval INTEGER  Polling interval in seconds.  [default: 300]
  --once              Run a single poll then exit (useful for cron).
  --add-to-cart       Automatically click 'Add to Cart' via Playwright when a ticket is found.
  --help              Show this message and exit.
```

### Single poll (test / cron)

```bash
export SCRAPPEY_API_KEY=your_key_here

python paleo-bot.py \
  --name "Harish" \
  --date "Thursday 23 July 2026" \
  --ntfy-topic "paleo-harish-x7k2q" \
  --once \
  --verbose
```

### Continuous polling with auto-cart

When `--add-to-cart` is set, Playwright launches Chromium in headless mode, navigates to the ticket page, and clicks the "Add to Cart" button automatically as soon as a ticket for your date is detected. The ntfy notification will confirm whether the cart click succeeded.

```bash
python paleo-bot.py \
  --name "Harish" \
  --date "Thursday 23 July 2026" \
  --ntfy-topic "paleo-harish-x7k2q" \
  --log-file paleo-bot.log \
  --interval 300 \
  --add-to-cart
```

> **Proxy support**: if the ticket site blocks headless Chromium, set `PLAYWRIGHT_PROXY=http://user:pass@host:port` and Playwright will route through that proxy.

### Continuous polling (notify only)

```bash
python paleo-bot.py \
  --name "Harish" \
  --date "Thursday 23 July 2026" \
  --ntfy-topic "paleo-harish-x7k2q" \
  --log-file paleo-bot.log \
  --interval 300
```

## Running as a systemd service

### Copy files

```bash
cp paleo-bot.py /home/pi/paleo-bot/
cp paleo-bot.service /etc/systemd/system/
```

### Set your API key (preferred: override drop-in, avoids editing the unit file)

```bash
sudo systemctl edit paleo-bot

# Add the following two lines, save, and close:
#   [Service]
#   Environment="SCRAPPEY_API_KEY=your_key_here"
```

### Enable and start

```bash
sudo systemctl daemon-reload
sudo systemctl enable paleo-bot
sudo systemctl start paleo-bot
```

### Check status

```bash
sudo systemctl status paleo-bot
sudo journalctl -u paleo-bot -f
```

To update the watched date or ntfy topic, edit the `ExecStart` line in
`/etc/systemd/system/paleo-bot.service` (or the override drop-in), then:

```bash
sudo systemctl daemon-reload
sudo systemctl restart paleo-bot
```

## ntfy setup

1. Install the ntfy app on your iPhone: [App Store](https://apps.apple.com/app/ntfy/id1625396347)
2. Tap **+** and subscribe to your topic name (e.g. `paleo-harish-x7k2q`)
3. Make the topic name non-guessable - ntfy.sh topics are public by default.
   If privacy matters, [self-host ntfy](https://docs.ntfy.sh/install/).

## Environment variables

| Variable            | Required | Description                                              |
| ------------------- | -------- | -------------------------------------------------------- |
| `SCRAPPEY_API_KEY`  | Yes      | Your Scrappey API key                                    |
| `PLAYWRIGHT_PROXY`  | No       | Proxy URL for Playwright, e.g. `http://user:pass@host:port` |

## Cron alternative

If you prefer cron over a persistent service:

```bash
# Every 5 minutes
*/5 * * * * /home/pi/paleo-bot/.venv/bin/python /home/pi/paleo-bot/paleo-bot.py \
  --name "Harish" \
  --date "Thursday 23 July 2026" \
  --ntfy-topic "paleo-harish-x7k2q" \
  --once >> /home/pi/paleo-bot/paleo-bot.log 2>&1
```
