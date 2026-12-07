"""Download the raw HTML of the readings in "Karl Kraus. Der Vorleser".

Fetches the 71 list pages of "700 Vorlesungen", every reading's detail page and
every institution page linked from a reading (to tell venues from organizers)
into kraus/html/. Pages already on disk are skipped, so the script can be re-run
after an interruption.

    uv run kraus/crawl.py
"""

import re
import time
from pathlib import Path
from urllib.parse import unquote

import requests

BASE_URL = "https://www.kraus-vorleser.wienbibliothek.at"
LIST_PATH = "/der-vorleser/700%20Vorlesungen"
HTML_DIR = Path(__file__).parent / "html"
HEADERS = {"User-Agent": "burgtheater-event-crawler (PMB research import)"}
DELAY = 0.5
MAX_ATTEMPTS = 5

session = requests.Session()
session.headers.update(HEADERS)


def fetch(url_path: str, target: Path) -> str | None:
    """Return the page, from disk if present. None means the server has no such page."""
    if target.exists():
        return target.read_text(encoding="utf-8")
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = session.get(f"{BASE_URL}{url_path}", timeout=120)
            if response.status_code == 404:
                print(f"404: {url_path}", flush=True)
                return None
            response.raise_for_status()
            break
        except requests.RequestException as error:
            if attempt == MAX_ATTEMPTS:
                raise
            print(f"retry {attempt} for {url_path}: {error}", flush=True)
            time.sleep(10 * attempt)
    response.encoding = "utf-8"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(response.text, encoding="utf-8")
    temporary.rename(target)
    time.sleep(DELAY)
    return response.text


def slug_file(directory: str, slug: str) -> Path:
    return HTML_DIR / directory / f"{unquote(slug)}.html"


def main() -> None:
    first = fetch(LIST_PATH, HTML_DIR / "list" / "0.html")
    last = max(int(n) for n in re.findall(r"700%20Vorlesungen\?page=0%2C(\d+)", first))
    readings = []
    for page in range(last + 1):
        html = fetch(f"{LIST_PATH}?page=0%2C{page}", HTML_DIR / "list" / f"{page}.html")
        for slug in re.findall(
            r'<article class="node-\d+ node node-event[^"]*" about="/content/([^"]+)"',
            html,
        ):
            if slug not in readings:
                readings.append(slug)
    print(f"{last + 1} list pages, {len(readings)} readings", flush=True)

    institutions = set()
    for done, slug in enumerate(readings, 1):
        html = fetch(f"/content/{slug}", slug_file("reading", slug))
        if html is None:
            continue
        block = re.search(
            r"field-name-field-related-institutionen.*?</div></div></div>",
            html,
            re.DOTALL,
        )
        if block:
            institutions |= set(re.findall(r'href="/content/([^"]+)"', block.group(0)))
        if done % 50 == 0:
            print(f"{done} readings", flush=True)

    for slug in sorted(institutions):
        fetch(f"/content/{slug}", slug_file("institution", slug))
    print(
        f"finished: {len(readings)} readings, {len(institutions)} institutions",
        flush=True,
    )


if __name__ == "__main__":
    main()
