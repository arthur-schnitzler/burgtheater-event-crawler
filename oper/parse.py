"""Turn the HTML from crawl.py into CSV files in oper/data/ and check them.

The site has no IDs for performances, so performance_id is built from the date
and the work (op_1869-05-25_117). A work listed twice on the same day is a double
entry, so those rows are merged into one, except for the afternoon and evening
performances in REAL_DOUBLE_PERFORMANCES, whose second row gets the suffix _2.

    uv run oper/parse.py
"""

import csv
import html as html_lib
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

BASE_URL = "https://www.mdw.ac.at/imi/operapolitics/spielplan-wiener-oper/web"
HERE = Path(__file__).parent
HTML_DIR = HERE / "html"
DATA_DIR = HERE / "data"

FLAGS = {
    "Uraufführung": "world_premiere",
    "Erstaufführung": "first_performance",
    "Erstaufführung im Haus am Ring": "first_performance_ring",
    "Neuinszenierung": "new_production",
    "Neueinstudierung": "revival",
}
# "Unbekannt" and "Diverse": placeholders, removed from all links.
PLACEHOLDER_PERSONS = {202, 203}
ARTICLES = "Der|Die|Das|Des|Ein|Eine|Le|La|Les|L'|L’|Il|Lo|I|Gli|El|Los|Las|The|A|Un|Una|Une|Uno|Un'|Un’"
# Bracketed text that distinguishes a work or version rather than naming it differently.
NOT_A_VARIANT = re.compile(r"Fassung|fassung|^als Ballett$|^nach |^\d{4}$")
# Titles whose brackets replace or add a single word, so no rule can expand them.
EXPANDED_TITLES = {
    "Maskenball, Der (Ein)": ["Maskenball, Der", "Ein Maskenball"],
    "Iphigenia in (auf) Tauris": ["Iphigenia in Tauris", "Iphigenia auf Tauris"],
    "Übelgehütete (bzw. schlecht gehütete) Mädchen, Das": [
        "Übelgehütete Mädchen, Das",
        "Schlecht gehütete Mädchen, Das",
    ],
    "Weiße Frau (Dame), Die": ["Weiße Frau, Die", "Weiße Dame, Die"],
    "Kriegsgefangene (Briseïs), Die": ["Kriegsgefangene, Die", "Briseïs"],
    "Ritter Pasman (Pazmann)": ["Ritter Pasman", "Ritter Pazmann"],
    "Tage der Gefahr, Die (Graf Armand, Der Wasserträger)": [
        "Tage der Gefahr, Die",
        "Graf Armand",
        "Wasserträger, Der",
    ],
}
# Titles named only in the free text of a work's note or a performance's comment.
TITLES_FROM_NOTES = {
    16: [("Stradella", "comment")],
    100: [("Weibertreue", "note"), ("So machen es alle", "note")],
    402: [("Marie, die Tochter des Regiments", "note")],
}
# The same work entered twice: duplicate -> kept work. Every performance of the
# duplicate falls on a day the kept work was also played, so they are merged.
MERGED_WORKS = {
    334: 225,  # Il matrimonio segreto (Cimarosa)
    546: 191,  # Fünfundzwanzig Mädchen und kein Mann (Suppé)
}
# Duplicates whose title (and other data) is an error, so it is not kept as a variant.
WRONG_DUPLICATES = {546}  # "Zehn Mädchen und kein Mann" is a different Suppé work
# Performances that did not take place.
REMOVED_PERFORMANCES = {
    # Ammenmärchen, commented "??? (Eintragung im Buch ist fehlerhaft)"
    "op_1925-09-11_20",
    "op_1925-09-22_20",
    "op_1925-09-30_20",
}
# (date, work) played twice that day, afternoon and evening; not double entries.
REAL_DOUBLE_PERFORMANCES = {
    ("1919-09-21", 90),  # Cavalleria rusticana
    ("1931-12-26", 23),  # An der schönen blauen Donau
    ("1943-06-12", 491),  # Tosca
    ("1943-07-04", 491),  # Tosca
    ("1943-12-26", 398),  # Die Puppenfee
}
ROLE_ORDER = ["Komponist", "Librettist", "Dirigent", "Regisseur", "Bühnenbildner"]
VENUES = [
    (re.compile(r"\bim alten Haus\b"), "Altes Haus (Kärntnertortheater)"),
    (
        re.compile(r"\bim neuen Opernhaus\b|\bim Haus am Ring\b|\bin der Staatsoper\b"),
        "Haus am Ring",
    ),
    (re.compile(r"\bim Theater an der Wien\b"), "Theater an der Wien"),
    (re.compile(r"\bin der Volksoper\b"), "Volksoper"),
    (re.compile(r"\bim Redoutensaal\b"), "Redoutensaal"),
    (re.compile(r"\bim Schlosstheater Schönbrunn\b"), "Schlosstheater Schönbrunn"),
    (
        re.compile(r"\bvor (dem )?Schlo(ss|ß) Schönbrunn\b"),
        "Schloss Schönbrunn (Freilicht)",
    ),
    (re.compile(r"\bim Burgtheater\b"), "Burgtheater"),
    (re.compile(r"\bim Großen Konzerthaussaal\b"), "Großer Konzerthaussaal"),
]
GUEST = re.compile(r"Gastspiel\s+(?:(?:in der|in den|an der|in|im)\s+)?([^(]*)")

ROW = re.compile(r'<tr class="performance">(.*?)</tr>', re.S)
FIELD = re.compile(
    r'class="col-lg-6 description">\s*(.*?)\s*</div>\s*<div class="col-lg-6[^"]*">(.*?)</div>',
    re.S,
)
PERSON_LINK = re.compile(r'/web/person/(\d+)">(.*?)</a>', re.S)
OPUS_LINK = re.compile(r'/web/opus/(\d+)">(.*?)</a>', re.S)


def clean(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def natural_title(title: str) -> str:
    """'Zigeunerbaron, Der' -> 'Der Zigeunerbaron', keeping anything after the article."""
    match = re.fullmatch(rf"(.*), ({ARTICLES})()", title, re.I) or re.fullmatch(
        rf"(.*?), ({ARTICLES})( .*)", title
    )
    if not match:
        return title
    article = match[2][0].upper() + match[2][1:]
    if article in ("Le", "La") and match[1][0] in "AEIOUÉÈÊaeiouéèê":
        article = "L'"
    joiner = "" if article.endswith(("'", "’")) else " "
    return f"{article}{joiner}{match[1]}{match[3]}"


def title_variants(title: str, composer_last_names: set[str]) -> list[str]:
    """The separate names inside a title like 'Don Juan (Don Giovanni)' or 'Demon/Демон'."""
    if title in EXPANDED_TITLES:
        return EXPANDED_TITLES[title]
    variants = []
    for part in re.split(r"\s*/\s*", title):
        match = re.fullmatch(r"(.*?) \(([^()]*)\)", part)
        if not match:
            variants.append(part)
            continue
        variants.append(match[1])
        if not NOT_A_VARIANT.search(match[2]) and match[2] not in composer_last_names:
            variants.append(match[2])
    return variants if variants != [title] else []


def venue_from_comment(comment: str) -> tuple[str, int]:
    """Venue named in a performance comment, and whether it was a guest performance."""
    guest = GUEST.search(comment)
    for pattern, venue in VENUES:
        if pattern.search(comment):
            return venue, int(bool(guest))
    if guest:
        return guest[1].strip(), 1
    return "", 0


def parse_rows(page: str) -> list[dict]:
    rows = []
    for raw in ROW.findall(page):
        comment = re.search(r'title="([^"]*)"', raw)
        title = re.search(r'/web/opus/(\d+)">\s*<b>(.*?)</b>', raw, re.S)
        block = raw[raw.index('class="separated"') :]
        flags = [clean(s) for s in re.findall(r"<span>([^<]*)</span>", block)]
        unknown = set(flags) - set(FLAGS)
        if unknown:
            raise ValueError(f"unknown performance flag: {unknown}")
        persons = []
        for person_id, text in PERSON_LINK.findall(block):
            name, role = re.fullmatch(r"(.*) \((\w+)\)", clean(text)).groups()
            persons.append((int(person_id), name, role))
        rows.append(
            {
                "date": clean(re.search(r'class="date">(.*?)</td>', raw, re.S)[1]),
                "comment": clean(comment[1]) if comment else "",
                "work_id": int(title[1]) if title else None,
                "title": clean(title[2]) if title else "",
                "flags": flags,
                "persons": persons,
            }
        )
    return rows


def parse_years() -> list[dict]:
    rows = []
    for path in sorted((HTML_DIR / "year").glob("*.html")):
        for row in parse_rows(read(path)):
            row["page_year"] = path.stem
            rows.append(row)
    return rows


def assign_ids(rows: list[dict]) -> None:
    occurrence = Counter()
    for row in rows:
        key = (row["date"], row["work_id"])
        occurrence[key] += 1
        suffix = f"_{occurrence[key]}" if occurrence[key] > 1 else ""
        row["performance_id"] = f"op_{row['date']}_{row['work_id']}{suffix}"


def parse_premiere(raw: str) -> tuple[str, str, str]:
    """'1916 / Wien , Hof-/Staatsoper Wien' -> year, place, venue."""
    year, _, rest = raw.partition("/")
    place, _, venue = rest.partition(" , ")
    return year.strip(), place.strip(), venue.strip()


def parse_work(path: Path) -> dict:
    page = read(path)
    fields = {}
    persons = {"Komponist": [], "Librettist": []}
    for label, value in FIELD.findall(page):
        if label in persons:
            persons[label] = [(int(i), clean(n)) for i, n in PERSON_LINK.findall(value)]
        else:
            fields[label] = clean(value)
    premiere = parse_premiere(fields.get("Jahr/Ort der Uraufführung", ""))
    premiere_2 = parse_premiere(
        fields.get("Jahr/Ort der Uraufführung (2. Fassung)", "")
    )
    return {
        "work_id": int(path.stem),
        "performance_title": clean(re.search(r"<h2>(.*?)</h2>", page, re.S)[1]),
        "standard_title": fields.get("Standardtitel", ""),
        "composers": persons["Komponist"],
        "librettists": persons["Librettist"],
        "genre": fields.get("Genre", ""),
        "original_language": fields.get("Originalsprache", ""),
        "performance_language": fields.get("Aufführungssprache", ""),
        "premiere_year": premiere[0],
        "premiere_place": premiere[1],
        "premiere_venue": premiere[2],
        "premiere_year_v2": premiere_2[0],
        "premiere_place_v2": premiere_2[1],
        "premiere_venue_v2": premiere_2[2],
        "first_vienna_opera_year": fields.get(
            "Jahr der Erstaufführung an der Wiener Hof- bzw. Staatsoper", ""
        ),
        "first_vienna_opera_year_v2": fields.get(
            "Jahr der Erstaufführung an der Wiener Hof- bzw. Staatsoper (2. Fassung)",
            "",
        ),
        "note": fields.get("Anmerkung", ""),
        "rows": parse_rows(page),
    }


def parse_person(path: Path) -> dict:
    page = read(path)
    fields = {label: clean(value) for label, value in FIELD.findall(page)}
    name = clean(re.search(r"<h2>(.*?)</h2>", page, re.S)[1])
    name_note = ""
    match = re.fullmatch(r"(.*?) \((.*)\)", name)
    if match:
        name, name_note = match.groups()
    last, _, first = name.partition(", ")
    lifespan = fields.get("Lebensdaten", "")
    years = re.fullmatch(r"(\d{4})?-(\d{4})?", lifespan)
    sections = {}
    for role, body in re.findall(r"<h3>\s*(.*?)\s*</h3>\s*<ul>(.*?)</ul>", page, re.S):
        items = []
        for item in re.findall(r"<li>(.*?)</li>", body, re.S):
            work_id = int(OPUS_LINK.search(item)[1])
            when = re.sub(r"\s+", "", item[: item.index("<a")])
            items.append((when, work_id))
        sections[role] = items
    return {
        "person_id": int(path.stem),
        "name": clean(re.search(r"<h2>(.*?)</h2>", page, re.S)[1]),
        "last_name": last,
        "first_name": first,
        "name_note": name_note,
        "birth_year": years[1] or "" if years else "",
        "death_year": years[2] or "" if years else "",
        "lifespan": lifespan,
        "note": fields.get("Anmerkung", ""),
        "literature": fields.get("Literaturnachweis", ""),
        "sections": sections,
    }


def write_csv(name: str, fieldnames: list[str], rows: list[dict]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    with (DATA_DIR / name).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{name}: {len(rows)} rows")


def row_signature(row: dict) -> tuple:
    return (
        row["date"],
        row["comment"],
        tuple(sorted(row["flags"])),
        tuple(sorted((p[0], p[2]) for p in row["persons"])),
    )


def check(rows: list[dict], works: dict, persons: dict) -> list[str]:
    problems = []

    for row in rows:
        try:
            parsed = date.fromisoformat(row["date"])
        except ValueError:
            problems.append(
                f"invalid date {row['date']!r} on year page {row['page_year']}"
            )
            continue
        if str(parsed.year) != row["page_year"]:
            problems.append(f"{row['date']} is on year page {row['page_year']}")
        if row["work_id"] is None:
            problems.append(f"{row['date']}: row without a work ({row['comment']!r})")
        elif row["work_id"] not in works:
            problems.append(f"{row['date']}: unknown work {row['work_id']}")
        elif row["title"] != works[row["work_id"]]["performance_title"]:
            problems.append(
                f"{row['date']}: title {row['title']!r} differs from work "
                f"{works[row['work_id']]['performance_title']!r}"
            )
        for person_id, name, _ in row["persons"]:
            if person_id not in persons:
                problems.append(f"{row['date']}: unknown person {person_id} {name!r}")

    by_work = defaultdict(Counter)
    for row in rows:
        by_work[row["work_id"]][row_signature(row)] += 1
    for work_id, work in works.items():
        on_work_page = Counter(row_signature(r) for r in work["rows"])
        if on_work_page != by_work[work_id]:
            missing = sum((on_work_page - by_work[work_id]).values())
            extra = sum((by_work[work_id] - on_work_page).values())
            problems.append(
                f"work {work_id}: {missing} rows only on work page, {extra} only on year pages"
            )

    linked = defaultdict(Counter)
    for row in rows:
        for person_id, _, role in row["persons"]:
            linked[person_id, role][(row["date"], row["work_id"])] += 1
    for work_id, work in works.items():
        for role, key in (("Komponist", "composers"), ("Librettist", "librettists")):
            for person_id, _ in work[key]:
                linked[person_id, role][("", work_id)] += 1
    for person_id, person in persons.items():
        for role, items in person["sections"].items():
            on_person_page = Counter(items)
            if on_person_page != linked[person_id, role]:
                missing = sum((on_person_page - linked[person_id, role]).values())
                extra = sum((linked[person_id, role] - on_person_page).values())
                problems.append(
                    f"person {person_id} {role}: {missing} only on person page, "
                    f"{extra} only on work/year pages"
                )
    return problems


def collect_titles(works: dict) -> list[dict]:
    """One row per distinct title of a work; titles from the source come before derived ones."""
    rows = []
    for work_id, work in works.items():
        by_title = {}

        def add(title: str, source: str, derived_from: str = "") -> None:
            entry = by_title.setdefault(
                title,
                {
                    "work_id": work_id,
                    "title": title,
                    "title_natural_order": natural_title(title),
                    "source": source,
                    "derived_from": derived_from,
                },
            )
            if source not in entry["source"].split("|"):
                entry["source"] += f"|{source}"

        pairs = [(work["standard_title"], work["performance_title"])]
        pairs += [
            (m["standard_title"], m["performance_title"])
            for m in work["merged"]
            if m["work_id"] not in WRONG_DUPLICATES
        ]
        last_names = {name.split(",")[0] for _, name in work["composers"]}
        for standard, performance in pairs:
            add(standard, "standard")
            add(performance, "performance")
        for standard, performance in pairs:
            for source_title in (standard, performance):
                for variant in title_variants(source_title, last_names):
                    add(variant, "derived", source_title)
        for title, source in TITLES_FROM_NOTES.get(work_id, []):
            add(title, source)
        rows.extend(by_title.values())
    return rows


def merge_works(rows: list[dict], works: dict) -> list[dict]:
    """Fold each duplicate of MERGED_WORKS into the kept work, combining same-day rows."""
    for work in works.values():
        work["merged"] = []
    for duplicate, kept in MERGED_WORKS.items():
        kept_rows = {r["date"]: r for r in rows if r["work_id"] == kept}
        for row in (r for r in rows if r["work_id"] == duplicate):
            twin = kept_rows.get(row["date"])
            if twin is None:
                raise ValueError(
                    f"work {duplicate} on {row['date']} has no twin in {kept}"
                )
            absorb(twin, row)
        rows = [r for r in rows if r["work_id"] != duplicate]
        works[kept]["merged"].append(works.pop(duplicate))
    return rows


def absorb(kept: dict, duplicate: dict) -> None:
    """Add the comment, flags and persons of a duplicate row to the kept row."""
    comments = [c for c in (kept["comment"], duplicate["comment"]) if c]
    kept["comment"] = "; ".join(dict.fromkeys(comments))
    kept["flags"] = list(dict.fromkeys(kept["flags"] + duplicate["flags"]))
    kept["persons"] = list(dict.fromkeys(kept["persons"] + duplicate["persons"]))


def clean_up(rows: list[dict], works: dict, persons: dict) -> list[dict]:
    """Merge same-day double entries, drop performances that did not take place,
    then drop works without performances, the placeholder persons and persons
    linked to nothing."""
    by_key = {}
    for row in rows:
        key = (row["date"], row["work_id"])
        if key in REAL_DOUBLE_PERFORMANCES:
            key = row["performance_id"]
        if key in by_key:
            absorb(by_key[key], row)
        else:
            by_key[key] = row
    counts = Counter((r["date"], r["work_id"]) for r in by_key.values())
    not_double = {k for k in REAL_DOUBLE_PERFORMANCES if counts[k] != 2}
    if not_double:
        raise ValueError(f"listed as played twice, but not two rows: {not_double}")
    unknown = REMOVED_PERFORMANCES - {r["performance_id"] for r in by_key.values()}
    if unknown:
        raise ValueError(f"performances to remove not found: {unknown}")
    rows = [
        r for r in by_key.values() if r["performance_id"] not in REMOVED_PERFORMANCES
    ]

    played = {r["work_id"] for r in rows}
    for work_id in [w for w in works if w not in played]:
        print(
            f"removed work without performances: {work_id} {works.pop(work_id)['performance_title']}"
        )

    for work in works.values():
        for key in ("composers", "librettists"):
            work[key] = [p for p in work[key] if p[0] not in PLACEHOLDER_PERSONS]
    for row in rows:
        row["persons"] = [p for p in row["persons"] if p[0] not in PLACEHOLDER_PERSONS]

    roles = defaultdict(set)
    for work in works.values():
        for role, key in (("Komponist", "composers"), ("Librettist", "librettists")):
            for person_id, _ in work[key]:
                roles[person_id].add(role)
    for row in rows:
        for person_id, _, role in row["persons"]:
            roles[person_id].add(role)
    for person_id in [p for p in persons if p not in roles]:
        print(
            f"removed person without links: {person_id} {persons.pop(person_id)['name']}"
        )
    for person_id, person in persons.items():
        person["roles"] = [r for r in ROLE_ORDER if r in roles[person_id]]
    return rows


def main() -> None:
    rows = parse_years()
    assign_ids(rows)
    works = {
        w["work_id"]: w
        for w in map(parse_work, sorted((HTML_DIR / "opus").glob("*.html")))
    }
    persons = {
        p["person_id"]: p
        for p in map(parse_person, sorted((HTML_DIR / "person").glob("*.html")))
    }
    # Check the pages against each other as published, before merging anything.
    problems = check(rows, works, persons)
    rows = merge_works(rows, works)
    rows = clean_up(rows, works, persons)

    dates_by_work = defaultdict(list)
    for row in rows:
        dates_by_work[row["work_id"]].append(row["date"])

    write_csv(
        "works.csv",
        [
            "work_id",
            "url",
            "standard_title",
            "performance_title",
            "composer_ids",
            "composer_names",
            "librettist_ids",
            "librettist_names",
            "genre",
            "original_language",
            "performance_language",
            "premiere_year",
            "premiere_place",
            "premiere_venue",
            "premiere_year_v2",
            "premiere_place_v2",
            "premiere_venue_v2",
            "first_vienna_opera_year",
            "first_vienna_opera_year_v2",
            "note",
            "performance_count",
            "first_performance",
            "last_performance",
            "merged_work_ids",
        ],  # fmt: skip
        [
            {
                **{
                    k: v
                    for k, v in w.items()
                    if k not in ("composers", "librettists", "rows", "merged")
                },
                "merged_work_ids": "|".join(str(m["work_id"]) for m in w["merged"]),
                "url": f"{BASE_URL}/opus/{w['work_id']}",
                "composer_ids": "|".join(str(i) for i, _ in w["composers"]),
                "composer_names": "|".join(n for _, n in w["composers"]),
                "librettist_ids": "|".join(str(i) for i, _ in w["librettists"]),
                "librettist_names": "|".join(n for _, n in w["librettists"]),
                "performance_count": len(dates_by_work[w["work_id"]]),
                "first_performance": min(dates_by_work[w["work_id"]], default=""),
                "last_performance": max(dates_by_work[w["work_id"]], default=""),
            }
            for w in works.values()
        ],
    )

    write_csv(
        "work_titles.csv",
        ["work_id", "title", "title_natural_order", "source", "derived_from"],
        collect_titles(works),
    )

    write_csv(
        "work_persons.csv",
        ["work_id", "person_id", "person_name", "role"],
        [
            {"work_id": w["work_id"], "person_id": i, "person_name": n, "role": role}
            for w in works.values()
            for role, key in (("Komponist", "composers"), ("Librettist", "librettists"))
            for i, n in w[key]
        ],
    )

    write_csv(
        "persons.csv",
        [
            "person_id",
            "url",
            "name",
            "last_name",
            "first_name",
            "name_note",
            "birth_year",
            "death_year",
            "lifespan",
            "note",
            "literature",
            "roles",
        ],  # fmt: skip
        [
            {
                **{k: v for k, v in p.items() if k not in ("sections", "roles")},
                "url": f"{BASE_URL}/person/{p['person_id']}",
                "roles": "|".join(p["roles"]),
            }
            for p in persons.values()
        ],
    )

    write_csv(
        "performances.csv",
        [
            "performance_id",
            "date",
            "work_id",
            "title",
            "year_url",
            "work_url",
            "comment",
            "venue_from_comment",
            "guest_performance",
            *FLAGS.values(),
        ],  # fmt: skip
        [
            {
                "performance_id": r["performance_id"],
                "date": r["date"],
                "work_id": r["work_id"],
                "title": r["title"],
                "year_url": f"{BASE_URL}/performance/year/{r['page_year']}",
                "work_url": f"{BASE_URL}/opus/{r['work_id']}",
                "comment": r["comment"],
                "venue_from_comment": venue_from_comment(r["comment"])[0],
                "guest_performance": venue_from_comment(r["comment"])[1],
                **{column: int(flag in r["flags"]) for flag, column in FLAGS.items()},
            }
            for r in rows
        ],
    )

    write_csv(
        "performance_persons.csv",
        ["performance_id", "person_id", "person_name", "role"],
        [
            {
                "performance_id": r["performance_id"],
                "person_id": i,
                "person_name": n,
                "role": role,
            }
            for r in rows
            for i, n, role in r["persons"]
        ],
    )

    print(f"\n{len(problems)} problems")
    for problem in problems:
        print(" ", problem)


if __name__ == "__main__":
    main()
