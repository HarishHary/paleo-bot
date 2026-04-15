import os
import sys
import time
import click
import requests
from scrappeycom.scrappey import Scrappey
from bs4 import BeautifulSoup
from loguru import logger
import backoff

TICKETS_URL = "https://bourse.paleo.ch/list/otherProducts"


def setup_logging(verbose: bool, log_file: str | None) -> None:
    logger.remove()
    level = "DEBUG" if verbose else "INFO"

    logger.add(
        sink=sys.stderr,
        level=level,
        colorize=True,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level:<8}</level> | <level>{message}</level>",
    )

    if log_file:
        logger.add(
            sink=log_file,
            level=level,
            rotation="500 KB",
            retention="10 days",
            enqueue=True,
            format="{time:YYYY-MM-DD HH:mm:ss} | {level:<8} | {message}",
        )
        logger.info(f"File logging enabled → {log_file}")


def make_scrappey_client() -> Scrappey:
    api_key = os.environ.get("SCRAPPEY_API_KEY", "")
    if not api_key:
        raise click.UsageError("SCRAPPEY_API_KEY environment variable is not set.")
    return Scrappey(api_key)


@backoff.on_exception(
    backoff.expo,
    Exception,
    max_tries=4,
    jitter=backoff.full_jitter,
    on_backoff=lambda details: logger.warning(
        f"Retrying get_tickets (attempt {details['tries']}) after {details['wait']:.1f}s — {details['exception']}"  # type: ignore
    ),
)
def get_tickets(scrappey: Scrappey, season: str) -> list[dict]:
    logger.info("Fetching tickets...")
    result = scrappey.get({
        "cmd": "request.get",
        "url": TICKETS_URL,
        "whitelistedDomains": ["secutix.com", "bourse.paleo.ch", "paleo.ch", "amazonaws.com"],
        "datadomeBypass": True,
        "premiumProxy": True,
        "retries": 2,
        "mouseMovements": True,
        "automaticallySolveCaptchas": True,
    })

    soup = BeautifulSoup(result["solution"]["response"], "html.parser")
    tickets = []

    for row in soup.find_all("section", class_=f"product_season_{season}"):
        if not row.find("h4") or not row.find("div", class_="description"):
            logger.warning("Skipping row: missing date or description.")
            logger.debug(f"Row content: {row}")
            continue

        date = row.find("h4").text.strip()  # type: ignore
        description = (
            row.find("div", class_="description")
            .text.strip()  # type: ignore
            .replace("\n", "")
            .replace("  ", "")
        )
        available = bool(row.find("span", class_="button action_buttons_0"))
        tickets.append({"date": date, "description": description, "available": available})

    logger.info(f"Found {len(tickets)} ticket entries.")
    logger.debug(f"Tickets: {tickets}")
    return tickets


def add_to_cart(date: str, season: str) -> bool:
    """Use Playwright to navigate to the ticket page and click 'Add to Cart' for the given date."""
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
    except ImportError:
        logger.error("Playwright is not installed. Run: pip install playwright && playwright install chromium")
        return False

    logger.info(f"Launching browser to add ticket for {date!r} to cart...")

    proxy_server = os.environ.get("PLAYWRIGHT_PROXY")

    with sync_playwright() as p:
        launch_kwargs: dict = {"headless": True}
        if proxy_server:
            launch_kwargs["proxy"] = {"server": proxy_server}
            logger.debug(f"Using proxy: {proxy_server}")

        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
            locale="fr-CH",
            timezone_id="Europe/Zurich",
            extra_http_headers={
                "Accept-Language": "fr-CH,fr;q=0.9,en;q=0.8",
            },
        )
        page = context.new_page()

        try:
            logger.debug(f"Navigating to {TICKETS_URL}")
            page.goto(TICKETS_URL, wait_until="domcontentloaded", timeout=30_000)

            # Wait for ticket sections to be present
            page.wait_for_selector(f"section.product_season_{season}", timeout=15_000)

            sections = page.query_selector_all(f"section.product_season_{season}")
            logger.debug(f"Found {len(sections)} ticket section(s) on page.")

            for section in sections:
                h4 = section.query_selector("h4")
                if not h4:
                    continue
                section_date = h4.inner_text().strip()
                if section_date != date:
                    continue

                btn = section.query_selector("span.button.action_buttons_0")
                if not btn:
                    logger.warning(f"'Add to Cart' button not found for {date!r} — ticket may no longer be available.")
                    return False

                logger.info(f"Clicking 'Add to Cart' for {date!r}...")
                btn.click()

                # Wait briefly for the cart action to complete
                page.wait_for_timeout(3_000)
                logger.success(f"Successfully clicked 'Add to Cart' for {date!r}.")
                return True

            logger.warning(f"Date {date!r} not found among ticket sections.")
            return False

        except PlaywrightTimeoutError as err:
            logger.error(f"Playwright timed out: {err}")
            return False
        except Exception as err:
            logger.error(f"Playwright error: {err}")
            return False
        finally:
            browser.close()


def send_notification(ntfy_topic: str, message: str) -> None:
    url = f"https://ntfy.sh/{ntfy_topic}"
    logger.info(f"Sending ntfy notification → topic '{ntfy_topic}'")
    try:
        response = requests.post(
            url,
            data=message.encode("utf-8"),
            headers={
                "Title": "Paleo Ticket Alert",
                "Priority": "urgent",
                "Tags": "ticket,paleo",
            },
            timeout=10,
        )
        response.raise_for_status()
        logger.success(f"Notification sent (HTTP {response.status_code}).")
    except requests.RequestException as err:
        logger.error(f"Failed to send ntfy notification: {err}")


def build_message(date: str, description: str, cart_success: bool | None = None) -> str:
    if cart_success is True:
        cart_line = "Ticket automatically added to your cart!"
    elif cart_success is False:
        cart_line = "Auto-cart FAILED — act fast and book manually."
    else:
        cart_line = f"Book here: {TICKETS_URL}"

    return (
        f"Hello, a Paleo ticket is available for {date}.\n\n"
        f"Artists: {description}\n\n"
        f"{cart_line}\n\n"
        f"— Paleo Bot"
    )


def run_once(scrappey: Scrappey, watch: dict, ntfy_topic: str, season: str, auto_cart: bool) -> None:
    try:
        tickets = get_tickets(scrappey, season)
    except Exception as err:
        logger.error(f"All retry attempts failed: {err}")
        return

    if not tickets:
        logger.warning("No tickets retrieved.")
        return

    available_by_date = {t["date"]: t for t in tickets if t["available"]}
    logger.debug(f"Available dates: {list(available_by_date.keys()) or 'none'}")

    date = watch["date"]
    name = watch["name"]

    if date not in available_by_date:
        logger.info(f"No ticket available for {date!r}...")
        return

    ticket = available_by_date[date]
    logger.success(f"Ticket found for {date!r} — notifying {name}.")

    cart_success: bool | None = None
    if auto_cart:
        cart_success = add_to_cart(date, season)

    send_notification(ntfy_topic, build_message(date, ticket["description"], cart_success))


@click.command()
@click.option("--name", required=True, help="Your name (used in logs).")
@click.option("--date", required=True, help='Date to watch, e.g. "Thursday 23 July 2026".')
@click.option("--ntfy-topic", required=True, help="ntfy.sh topic to publish alerts to.")
@click.option("--log-file", default=None, type=click.Path(dir_okay=False, writable=True), help="Path to log file.")
@click.option("-v", "--verbose", is_flag=True, help="Enable DEBUG-level logging.")
@click.option("--interval", default=300, show_default=True, help="Polling interval in seconds.")
@click.option("--once", is_flag=True, help="Run a single poll then exit (useful for cron).")
@click.option("--add-to-cart", "auto_cart", is_flag=True, help="Automatically click 'Add to Cart' via Playwright when a ticket is found.")
def main(name: str, date: str, ntfy_topic: str, log_file: str | None, verbose: bool, interval: int, once: bool, auto_cart: bool) -> None:
    """Paleo ticket monitor — polls bourse.paleo.ch and sends ntfy alerts."""
    setup_logging(verbose=verbose, log_file=log_file)

    api_key = os.environ.get("SCRAPPEY_API_KEY", "")
    if not api_key:
        raise click.UsageError("SCRAPPEY_API_KEY environment variable is not set.")

    scrappey = Scrappey(api_key)

    watch = {"name": name, "date": date}

    if auto_cart:
        logger.info("Auto-cart mode enabled — Playwright will click 'Add to Cart' on ticket detection.")

    logger.info(f"Starting Paleo Bot | watching: {date!r} | ntfy topic: {ntfy_topic}")

    season = date.split()[-1]  # Extract season from date
    if once:
        run_once(scrappey, watch, ntfy_topic, season, auto_cart)
        return

    logger.info(f"Polling every {interval}s. Press Ctrl+C to stop.")
    try:
        while True:
            run_once(scrappey, watch, ntfy_topic, season, auto_cart)
            logger.debug(f"Sleeping {interval}s...")
            time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("Interrupted. Exiting.")


if __name__ == "__main__":
    main()  # type: ignore
