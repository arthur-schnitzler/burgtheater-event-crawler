"""Turn the HTML from crawl.py into CSV files in kraus/data/.

A reading's venue is taken from its linked institutions of type
"Vortragslokalität"; organizers ("Veranstalter") and the institutions the
proceeds went to are kept apart in reading_institutions.csv. The bracketed
editorial note "[Karl Kraus las im ...]" is kept as venue_note, as it names the
hall even where no institution is linked. The programme ("Programmzettel") goes
line by line to programme.csv.

    uv run kraus/parse.py
"""

import csv
import html as html_lib
import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

BASE_URL = "https://www.kraus-vorleser.wienbibliothek.at"
HERE = Path(__file__).parent
HTML_DIR = HERE / "html"
DATA_DIR = HERE / "data"
VENUE_TYPE = "Vortragslokalität"
# Institutions without a type on the site that are halls.
UNTYPED_VENUES = {20614}  # Neuer Sofiensaal
# Entered twice on the site with the same data: duplicate node -> kept node.
DUPLICATE_READINGS = {20878: 8358}  # 508. Vorlesung am 04.06.1929
# Venues the rules below miss, taken from the reading's text (venue_source "manual").
VENUE_FIXES = {
    7638: 19131,  # 143.: "[Karl Kraus las,] Großer Konzerthaussaal"
    7774: 20516,  # 213.: "las in der Sezession", Berlin
    8238: 20634,  # 448.: "las im Bildungsheim Hietzing", on the site a Spendenempfänger
}
# Halls in Vienna named in the note "[Karl Kraus las im ...]". The note quotes
# Die Fackel and wins: a reading without a linked venue gets it from here, a
# linked venue that differs is replaced and kept in venue_linked.
NOTE_VENUES_WIEN = {
    r"Konzerthaus": 19131,  # Wiener Konzerthaus
    r"Musikverein": 20719,  # Musikverein
    r"Gewerbe": 20615,  # Festsaal des N.-Ö. Gewerbevereines
    r"Architektenverein": 9901,  # Festsaal des Ingenieur- und Architektenvereines
    r"Offenbach-Saal": 20704,  # Offenbach-Saal
    r"Sofiensaal": 20614,  # Neuer Sofiensaal
}


def text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>|</p>", "\n", fragment)
    fragment = html_lib.unescape(re.sub(r"<[^>]+>", "", fragment)).replace("\xa0", " ")
    lines = (re.sub(r"\s+", " ", line).strip() for line in fragment.split("\n"))
    return "\n".join(line for line in lines if line)


def field(page: str, name: str) -> str | None:
    """Inner HTML of the field's items, None if the page has no such field."""
    match = re.search(
        rf'<div class="field field-name-{name} [^"]*">(.*?)</div></div></div>',
        page,
        re.DOTALL,
    )
    return match.group(1) if match else None


def article(page: str) -> str:
    return re.search(r"<article .*?</article>", page, re.DOTALL).group(0)


def node_id(page: str) -> int:
    return int(re.search(r'<article class="node-(\d+) ', page).group(1))


def page_title(page: str) -> str:
    return text(
        re.search(
            r'<h1 class="page__title[^"]*"[^>]*>(.*?)</h1>', page, re.DOTALL
        ).group(1)
    )


def iso_date(raw: str) -> str:
    """13.01.1910 -> 1910-01-13; partial dates keep only what is given."""
    if m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", raw):
        return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    if m := re.fullmatch(r"(\d{1,2})\.(\d{4})", raw):
        return f"{m[2]}-{int(m[1]):02d}"
    if re.fullmatch(r"\d{4}", raw):
        return raw
    return ""


def parse_institutions() -> dict[str, dict]:
    institutions = {}
    for path in sorted((HTML_DIR / "institution").glob("*.html")):
        page = path.read_text(encoding="utf-8")
        body = article(page)
        types = re.findall(r">([^<]+)</a>", field(body, "field-institution-type") or "")
        institutions[path.stem] = {
            "institution_id": node_id(page),
            "name": page_title(page),
            "type": " | ".join(types),
            "description": text(field(body, "body") or ""),
            "url": f"{BASE_URL}/content/{path.stem}",
        }
    return institutions


def reading_slugs() -> list[str]:
    """Slugs in the order of the list pages."""
    slugs = []
    pages = sorted((HTML_DIR / "list").glob("*.html"), key=lambda p: int(p.stem))
    for path in pages:
        page = path.read_text(encoding="utf-8")
        for slug in re.findall(r'node-event[^"]*" about="/content/([^"]+)"', page):
            slug = unquote(slug)
            if slug not in slugs:
                slugs.append(slug)
    return slugs


def note_venue(note: str) -> int | None:
    for pattern, institution_id in NOTE_VENUES_WIEN.items():
        if re.search(pattern, note):
            return institution_id
    return None


def parse_reading(
    slug: str, institutions: dict[str, dict]
) -> tuple[dict, list[dict], list[dict]] | None:
    page = (HTML_DIR / "reading" / f"{slug}.html").read_text(encoding="utf-8")
    body = article(page)
    title = page_title(page)
    if " Vorlesung am " not in title:  # the overview page "Der Vorleser"
        return None
    if node_id(page) in DUPLICATE_READINGS:
        return None
    date_raw = text(field(body, "field-biodate") or "")
    body_text = text(field(body, "body") or "")
    # "169. Vorlesung am ..." or "100. Wiener Vorlesung am ... [169.]"
    number = re.match(r"(\d+)\.\s*Vorlesung", title) or re.search(r"\[(\d+)\.\]", title)
    jubilee = re.match(r"(\d+\. \w+ Vorlesung) am", title)
    note = re.search(r"\[(Karl Kraus las[^\]\n]*)", body_text)
    note = re.sub(r"[\s,:.]*(\bam)?$", "", note.group(1).strip()) if note else ""
    sources = re.findall(r"\[(Die Fackel[^\]\n]*)\]", body_text)

    links = []
    for inst_slug in re.findall(
        r'href="/content/([^"]+)"', field(body, "field-related-institutionen") or ""
    ):
        inst = institutions[unquote(inst_slug)]
        links.append(
            {
                "institution_id": inst["institution_id"],
                "name": inst["name"],
                "type": inst["type"],
            }
        )
    venues = [
        link
        for link in links
        if VENUE_TYPE in link["type"].split(" | ")
        or link["institution_id"] in UNTYPED_VENUES
    ]
    place = text(field(body, "field-place-text") or "")
    from_note = note_venue(note) if place == "Wien" else None
    venue_source = "institution" if venues else ""
    linked = ""
    if from_note and from_note not in {v["institution_id"] for v in venues}:
        if venues:
            linked = " | ".join(f"{v['name']} ({v['institution_id']})" for v in venues)
        inst = next(
            i for i in institutions.values() if i["institution_id"] == from_note
        )
        venues = [{"institution_id": from_note, "name": inst["name"]}]
        venue_source = "note"
    if fix := VENUE_FIXES.get(node_id(page)):
        inst = next(i for i in institutions.values() if i["institution_id"] == fix)
        venues = [{"institution_id": fix, "name": inst["name"]}]
        venue_source = "manual"

    reading = {
        "reading_id": node_id(page),
        "number": number.group(1) if number else "",
        "jubilee": jubilee.group(1) if jubilee else "",
        "title": title,
        "date": iso_date(date_raw),
        "date_raw": date_raw,
        "place": place,
        "venue": " | ".join(v["name"] for v in venues),
        "venue_ids": " | ".join(str(v["institution_id"]) for v in venues),
        "venue_source": venue_source,
        "venue_note": note,
        "venue_linked": linked,
        "organizer": " | ".join(
            link["name"] for link in links if "Veranstalter" in link["type"]
        ),
        "fackel": " | ".join(s.strip() for s in sources),
        "url": f"{BASE_URL}/content/{slug}",
    }
    rows = [{"reading_id": reading["reading_id"], **link} for link in links]
    # the "Programmzettel", one row per line
    programme = [
        {"reading_id": reading["reading_id"], "line": n, "text": line}
        for n, line in enumerate(text(field(body, "field-content") or "").split("\n"), 1)
        if line
    ]
    return reading, rows, programme


def write_csv(name: str, rows: list[dict]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    with open(DATA_DIR / name, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{name}: {len(rows)} rows")


def main() -> None:
    institutions = parse_institutions()
    readings, links, programme = [], [], []
    for slug in reading_slugs():
        parsed = parse_reading(slug, institutions)
        if parsed is None:
            continue
        reading, rows, lines = parsed
        readings.append(reading)
        links += rows
        programme += lines

    write_csv("readings.csv", readings)
    write_csv("reading_institutions.csv", links)
    write_csv("programme.csv", programme)
    write_csv(
        "institutions.csv",
        sorted(institutions.values(), key=lambda i: i["institution_id"]),
    )

    # checks
    numbers = Counter(r["number"] for r in readings if r["number"])
    for number, count in numbers.items():
        if count > 1:
            print(f"number {number} used {count} times")
    expected = set(range(1, max(map(int, numbers)) + 1))
    missing = sorted(expected - set(map(int, numbers)))
    if missing:
        print(f"numbers missing: {missing}")
    for r in readings:
        if not r["number"]:
            print(f"no number: {r['title']}")
        if not r["date"]:
            print(f"no date: {r['title']} ({r['date_raw']!r})")
        elif (m := re.search(r" am (\S+)", r["title"])) and r["date"] != iso_date(m[1]):
            print(f"title and date differ: {r['title']} / {r['date_raw']}")
        if not r["venue"]:
            print(f"no venue: {r['title']} ({r['venue_note']!r})")
        elif r["venue_ids"].count("|") > 0:
            print(f"several venues: {r['title']}: {r['venue']}")
    print(Counter(i["type"] for i in institutions.values()))


if __name__ == "__main__":
    main()
