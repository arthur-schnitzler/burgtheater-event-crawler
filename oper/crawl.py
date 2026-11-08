"""Download the raw HTML of "Spielplan der Wiener Oper 1869 bis 1955".

Fetches the overview pages, every year page and every work and person detail
page into oper/html/. Pages already on disk are skipped, so the script can be
re-run after an interruption. IDs linked from downloaded pages are followed
until nothing new turns up, which also catches entries missing from the lists.

    uv run oper/crawl.py
"""

import re
import time
from pathlib import Path

import requests

BASE_URL = "https://www.mdw.ac.at/imi/operapolitics/spielplan-wiener-oper/web"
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
            response = session.get(f"{BASE_URL}/{url_path}", timeout=120)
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


def linked_ids(html: str, kind: str) -> set[int]:
    return {int(i) for i in re.findall(rf'/web/{kind}/(\d+)"', html)}


def main() -> None:
    seen = {"opus": set(), "person": set()}
    todo = {"opus": set(), "person": set()}
    pages = []

    for overview in ("opus", "person", "performance"):
        html = fetch(f"{overview}/", HTML_DIR / f"{overview}.html")
        pages.append(html)

    years = sorted(set(re.findall(r"/performance/year/(\d+)", pages[-1])))
    print(f"{len(years)} years", flush=True)
    for year in years:
        pages.append(
            fetch(f"performance/year/{year}", HTML_DIR / "year" / f"{year}.html")
        )

    for html in pages:
        for kind in todo:
            todo[kind] |= linked_ids(html, kind)

    done = 0
    while todo["opus"] or todo["person"]:
        for kind in ("opus", "person"):
            while todo[kind]:
                item = todo[kind].pop()
                seen[kind].add(item)
                html = fetch(f"{kind}/{item}", HTML_DIR / kind / f"{item}.html")
                done += 1
                if done % 50 == 0:
                    print(f"{done} detail pages", flush=True)
                if html is None:
                    continue
                for other in todo:
                    todo[other] |= linked_ids(html, other) - seen[other]

    print(
        f"finished: {len(seen['opus'])} works, {len(seen['person'])} persons",
        flush=True,
    )


if __name__ == "__main__":
    main()
