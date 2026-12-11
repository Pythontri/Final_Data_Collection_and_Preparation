import json
import logging
from datetime import datetime, timezone

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from src.config import (
    BROWSER_CHANNEL,
    DATA_DIR,
    HEADLESS,
    MAX_LOAD_MORE_CLICKS,
    RAW_PATH,
    START_URL,
    TARGET_RECORDS,
)

logger = logging.getLogger(__name__)

TILE_SELECTOR = '[data-qa="discovery-media-list-item"]'
LOAD_MORE_SELECTORS = (
    '[data-qa="dlp-load-more-button"]',
    'button:has-text("Load more")',
)
COOKIE_SELECTORS = (
    "#onetrust-accept-btn-handler",
    "#accept-recommended-btn-handler",
    'button:has-text("Accept All")',
    'button:has-text("Allow All")',
    'button:has-text("Confirm My Choices")',
    'button:has-text("Continue")',
)
REMOVE_OVERLAYS_JS = """
() => {
  const nodes = document.querySelectorAll('#onetrust-consent-sdk, .onetrust-pc-dark-filter, #onetrust-banner-sdk, #onetrust-pc-sdk');
  nodes.forEach((node) => node.remove());
  if (document.body) document.body.style.overflow = 'auto';
  if (document.documentElement) document.documentElement.style.overflow = 'auto';
  return nodes.length;
}
"""
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

EXTRACT_TILES_JS = """
(selector) => {
  const CAPTION = '[data-qa="discovery-media-list-item-title"], [data-qa="discovery-media-list-item-start-date"], [slot="caption"], score-pairs-deprecated, score-pairs';
  const cardOf = (tile) => {
    let node = tile;
    for (let level = 0; level < 5 && node; level++) {
      if (node.querySelector && node.querySelector(CAPTION)) return node;
      node = node.parentElement;
    }
    return tile.parentElement || tile;
  };
  const text = (el) => (el ? el.textContent.replace(/\\s+/g, ' ').trim() || null : null);
  const absolute = (href) => (href ? new URL(href, window.location.origin).href : null);
  return Array.from(document.querySelectorAll(selector)).map((tile) => {
    const card = cardOf(tile);
    const find = (css) => card.querySelector(css);
    const pairs = find('score-pairs-deprecated, score-pairs');
    const img = tile.querySelector('rt-img[alt], img[alt]');
    const link = tile.closest('a[href]') || find('a[href*="/m/"]') || find('[href*="/m/"]');
    const emsNode = tile.closest('[data-ems-id]') || find('[data-ems-id]');
    return {
      ems_id: emsNode ? emsNode.getAttribute('data-ems-id') : tile.getAttribute('data-ems-id'),
      title: text(find('[data-qa="discovery-media-list-item-title"]')) || (img ? img.getAttribute('alt') : null),
      date_text: text(find('[data-qa="discovery-media-list-item-start-date"]')),
      critics_score: text(find('rt-text[slot="criticsScore"]')),
      audience_score: text(find('rt-text[slot="audienceScore"]')),
      critics_sentiment: pairs ? pairs.getAttribute('criticssentiment') : null,
      audience_sentiment: pairs ? pairs.getAttribute('audiencesentiment') : null,
      critics_certified: pairs ? pairs.getAttribute('criticscertified') : null,
      url: absolute(tile.getAttribute('media-url')) || absolute(link ? link.getAttribute('href') : null),
      raw_text: card.innerText ? card.innerText.replace(/\\s+/g, ' ').trim() : null
    };
  });
}
"""


def _click_first_visible(page, selectors, timeout_ms=3000):
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if locator.count() and locator.is_visible():
                locator.click(timeout=timeout_ms)
                return True
        except PlaywrightTimeoutError:
            continue
    return False


def _dismiss_overlays(page):
    try:
        _click_first_visible(page, COOKIE_SELECTORS, timeout_ms=2000)
        removed = page.evaluate(REMOVE_OVERLAYS_JS)
    except PlaywrightError as error:
        logger.warning("Could not remove cookie overlay yet: %s", str(error).splitlines()[0])
        return
    if removed:
        logger.info("Removed %d cookie consent overlay elements", removed)


def _click_load_more(page, button):
    try:
        button.click(timeout=5000)
    except PlaywrightTimeoutError:
        logger.warning("Load more click was blocked, removing overlays and clicking with JavaScript")
        _dismiss_overlays(page)
        button.evaluate("(el) => el.click()")


def _open_page(page, url, attempts=3):
    for attempt in range(1, attempts + 1):
        try:
            page.goto(url, wait_until="commit", timeout=90000)
            page.wait_for_selector(TILE_SELECTOR, state="attached", timeout=60000)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=30000)
            except PlaywrightTimeoutError:
                logger.warning("Page is still loading, continuing with the tiles already on it")
            return
        except PlaywrightTimeoutError:
            logger.warning("Page did not load in time (attempt %d of %d)", attempt, attempts)
            if attempt == attempts:
                raise
            page.wait_for_timeout(5000)


def _find_load_more(page):
    for selector in LOAD_MORE_SELECTORS:
        locator = page.locator(selector).first
        if locator.count() and locator.is_visible() and locator.is_enabled():
            return locator
    return None


def _tile_count(page):
    return page.locator(TILE_SELECTOR).count()


def _snapshot(page):
    try:
        return page.evaluate(EXTRACT_TILES_JS, TILE_SELECTOR)
    except PlaywrightError as error:
        logger.warning("Could not read tiles: %s", str(error).splitlines()[0])
        return []


def _load_tiles(page, target):
    best = _snapshot(page)
    stalls = 0
    clicks = 0
    while clicks < MAX_LOAD_MORE_CLICKS:
        before = _tile_count(page)
        logger.info("Tiles on page: %d (target %d)", before, target)
        if before < len(best):
            logger.warning("Tile count dropped from %d to %d, the page was reset; keeping saved tiles", len(best), before)
            break
        if before >= target:
            break
        button = _find_load_more(page)
        if button is None:
            page.mouse.wheel(0, 20000)
            page.wait_for_timeout(1500)
            button = _find_load_more(page)
        if button is None:
            logger.warning("Load more button not found, stopping at %d tiles", before)
            break
        _dismiss_overlays(page)
        button.scroll_into_view_if_needed()
        _click_load_more(page, button)
        clicks += 1
        try:
            page.wait_for_function(
                "([sel, n]) => document.querySelectorAll(sel).length > n",
                arg=[TILE_SELECTOR, before],
                timeout=20000,
            )
            stalls = 0
            page.wait_for_timeout(800)
            current = _snapshot(page)
            if len(current) > len(best):
                best = current
        except PlaywrightTimeoutError:
            stalls += 1
            logger.warning("No new tiles after click %d (stall %d)", clicks, stalls)
            if stalls >= 3:
                break
    current = _snapshot(page)
    if len(current) > len(best):
        best = current
    logger.info("Load more clicks performed: %d, tiles saved: %d", clicks, len(best))
    return best


def scrape(target=TARGET_RECORDS, url=START_URL, output_path=RAW_PATH):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("Starting scrape of %s", url)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS, channel=BROWSER_CHANNEL)
        context = browser.new_context(
            user_agent=USER_AGENT,
            locale="en-US",
            viewport={"width": 1366, "height": 900},
        )
        page = context.new_page()
        try:
            _open_page(page, url)
            page.wait_for_timeout(2000)
            _dismiss_overlays(page)
            records = _load_tiles(page, target)
        finally:
            context.close()
            browser.close()

    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for record in records:
        record["scraped_at"] = scraped_at
        record["source_url"] = url

    if not records:
        raise RuntimeError("No movie tiles were extracted from the page")

    output_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Scraped %d raw records -> %s", len(records), output_path)
    return output_path


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    scrape()
