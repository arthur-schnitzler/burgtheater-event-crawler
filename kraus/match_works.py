"""Find the works read in the programmes ("Programmzettel") in listbibl.xml.

Reads kraus/data/programme.csv (one row per line of a programme) and matches
each line against the titles and title variants of the works in listbibl.xml.
A line is tried as it is and in shorter forms: without "Aus", the part in
quotes, the title after "Author:", without "I. und II. Akt" and the like.

Of several works with the title: one by the author named in the line or in the
next lines ("... von Shakespeare") wins, else one by Karl Kraus (basis
"author" or "kraus", or "manual" from TITLE_IDS); a work by someone else whose name is not in the
programme is not taken. Of several the last one printed on or before the
reading's date wins (Die Fackel first), else the first one after (Kraus often
read a text before printing it). The others are listed as alternatives.
Column "sicher" marks the matches to trust (see sure() and read_authors).

Writes kraus/data/reading_works.csv (one row per matched line),
kraus/data/works.csv (one row per work) and kraus/data/programme_unmatched.csv
(the short lines without a match, with their count, to check by hand).

    uv run kraus/match_works.py
"""

import csv
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from match_places import DATA_DIR, LISTPLACE, TEI, XML_ID, norm  # noqa: E402

LISTBIBL = LISTPLACE.parent / "listbibl.xml"
KRAUS = "11988"
# title types that are no titles
NO_TITLE = {"werk_link", "werk_bibliografische-angabe"}
# lines that are no works even if a work has that title
NOT_WORKS = {
    "oder", "personen", "pause", "usw", "offenbach", "vorbemerkung", "notiz",
    "zum ersten male", "zum ersten mal", "zum erstenmal", "von karl kraus",
    "theater der dichtung", "nachwort", "einleitung", "programm", "fortsetzung",
    "schluss", "zugabe", "zugaben", "anhang", "aus", "vorlesungen karl kraus",
    "karl kraus",
}  # fmt: skip
MAX_LINE = 120
MAX_ALTERNATIVES = 4
# Titles in the programmes the PMB has under another name: title -> PMB id.
TITLE_IDS = {
    "Hannele Matterns Himmelfahrt": "31511",  # Hanneles Himmelfahrt (Hauptmann)
    "Der Talisman": "164523",  # Talisman (Nestroy)
    "Der böse Geist Lumpazivagabundus": "32850",  # ... Lumpacivagabundus (Nestroy)
    "Das liederliche Kleeblatt": "32850",
    "Der Revisor": "419693",  # Gogol
}
AUTHOR_HINT = re.compile(r"\bvon ([A-ZÄÖÜ][\w’'.-]+(?: [A-ZÄÖÜ][\w’'.-]+)*)")
QUOTED = re.compile(r"[»\"„“”«]([^»«\"„“”]{2,})[«\"“”»]")
PARTS = re.compile(
    r"[,:]?\s*\(?\b([IVX]+\.?|\d+\.)(\s*(und|bis|u\.|–|-)\s*([IVX]+\.?|\d+\.))?\s*"
    r"(Akt|Akte|Aufzug|Aufzüge|Teil|Teile|Szene|Szenen|Bild|Bilder|Abteilung)\b.*$"
)
TRAILING = re.compile(r"\s*(\([^()]*\)|\[[^\[\]]*\])\s*$|[\s:.,;*]+$")


def key(title: str) -> str:
    return norm(re.sub(r"^\[(.*)\]$", r"\1", title.strip()))


def title_keys(title: str) -> set[str]:
    """The title and its forms without the author: Die Fackel has
    "[KARL KRAUS: Der Traum ein Wiener Leben]", "[Das Ehrenkreuz. Von Karl Kraus]"."""
    inner = re.sub(r"^\[(.*)\]$", r"\1", title.strip())
    forms = {title, inner, re.sub(r"\s*\([^()]*\)$", "", inner)}
    # "Die Weber. Schauspiel aus den vierziger Jahren"
    if m := re.match(r"^(.{3,}?[a-zäöüß!?])\.\s+[A-ZÄÖÜ(]", inner):
        forms.add(m[1])
    if m := re.match(r"^(.+?)[.,]\s+[Vv]on [^.]+\.?$", inner):
        forms.add(m[1])
    if m := re.match(r"^([A-ZÄÖÜ][A-ZÄÖÜ .'’-]+):\s*(.+)$", inner):
        forms.add(m[2])
    return {key(f) for f in forms} - {""}


def load_works() -> tuple[dict[str, list[dict]], dict[str, dict]]:
    by_title, by_id = defaultdict(list), {}
    for el in ET.parse(LISTBIBL).getroot().iter(f"{TEI}bibl"):
        wid = el.get(XML_ID)
        if not wid:
            continue
        titles = [
            t.text.strip()
            for t in el.findall(f"{TEI}title")
            if t.text and t.get("type") not in NO_TITLE
        ]
        if not titles:
            continue
        date = el.find(f"{TEI}date")
        fackel = el.find(f"{TEI}idno[@subtype='fackel']")
        authors = el.findall(f"{TEI}author")
        work = {
            "pmb_id": wid.removeprefix("work__"),
            "title": titles[0],
            "authors": [a.text or "" for a in authors],
            "author_ids": {a.get("key", "").removeprefix("person__") for a in authors},
            "date": (date.get("when-iso") or date.get("notBefore-iso") or "")
            if date is not None
            else "",
            "fackel": fackel.text if fackel is not None else "",
        }
        by_id[work["pmb_id"]] = work
        for k in set().union(*(title_keys(t) for t in titles)):
            by_title[k].append(work)
    return by_title, by_id


def variants(line: str) -> list[tuple[str, str, str]]:
    """(title, author named in the line, origin) to look up, longest first.
    origin is "line" for the whole line (without "Aus", "Author:", "II. Akt",
    a trailing note in brackets), "quoted" or "part" for a piece of it."""
    out, seen = [], set()

    def add(title: str, author: str = "", origin: str = "line") -> None:
        title = title.strip()
        for _ in range(3):
            title = TRAILING.sub("", title).strip()
        if title and (title, author) not in seen:
            seen.add((title, author))
            out.append((title, author, origin))
        if (short := PARTS.sub("", title).strip()) and short != title:
            add(short, author, origin)

    add(line)
    line = re.sub(r"^(Aus|Aus dem|Aus der|Szenen aus|Szene aus)\b:?\s*", "", line)
    add(line)
    # "Hauptmann: Die Weber"
    if m := re.match(r"^([A-ZÄÖÜ][\w’'.-]+(?: [A-ZÄÖÜ][\w’'.-]+){0,2}):\s+(.+)$", line):
        add(m[2], m[1])
    for quoted in QUOTED.findall(line):
        add(quoted, "", "quoted")
    # "Vorbemerkung. Hauptmann: Die Weber" and the like
    for part in re.split(r"(?<=[a-zäöüß])\.\s+|\s+[–—]\s+|\s+/\s+", line):
        if part != line:
            for title, author, _ in variants(part):
                add(title, author, "part")
    return out


def pick(
    works: list[dict], author: str, hint: str, date: str
) -> tuple[dict, list[dict], str] | None:
    """The work, the others with the title and the basis of the choice: "author"
    (by the author named in the line or the next lines) or "kraus". None if no
    work is by the author named in the line, or none is by Kraus and the
    programme names no author of one of them."""
    pool, basis = [], ""
    for name, strict in ((author, True), (hint, False)):
        if not name:
            continue
        surname = norm(name.split()[-1])
        named = [w for w in works if any(surname in norm(a) for a in w["authors"])]
        if strict and not named:
            return None
        if named:
            pool, basis = named, "author"
            break
    if not pool:
        pool, basis = [w for w in works if KRAUS in w["author_ids"]], "kraus"
    if not pool:
        return None
    # the last printed by the reading's date, else the first after; texts in
    # Die Fackel first
    pool = sorted(pool, key=lambda w: (bool(w["fackel"]), w["date"]))
    before = [w for w in pool if w["date"] and w["date"] <= date]
    if before:
        best = max(before, key=lambda w: (w["date"][:7], bool(w["fackel"])))
    else:
        best = min(pool, key=lambda w: (not w["fackel"], w["date"] or "9999"))
    return best, [w for w in works if w is not best], basis


def sure(origin: str, best: dict, others: list[dict], date: str) -> str:
    """"ja" if the whole line is the title, it has at most MAX_ALTERNATIVES other
    works and the work was not printed more than a year after the reading
    (see also read_authors in main)."""
    late = best["date"][:4] and int(best["date"][:4]) > int(date[:4]) + 1
    return "ja" if origin == "line" and len(others) <= MAX_ALTERNATIVES and not late else ""


def main() -> None:
    def read(name: str) -> list[dict]:
        with open(DATA_DIR / name, encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    readings = {r["reading_id"]: r for r in read("readings.csv")}
    lines = defaultdict(list)
    for row in read("programme.csv"):
        lines[row["reading_id"]].append(row)
    by_title, by_id = load_works()
    manual = {key(t): by_id[i] for t, i in TITLE_IDS.items()}

    rows, unmatched = [], Counter()
    for reading_id, programme in lines.items():
        date = readings[reading_id]["date"]
        for i, row in enumerate(programme):
            text = row["text"]
            if (
                len(text) > MAX_LINE
                or key(text) in NOT_WORKS
                or re.fullmatch(r"\(?[IVXL]+\.?\)?|\d+\.?", text)
            ):
                continue
            # "Tragödie in fünf Aufzügen von Shakespeare" in the next lines
            hint = next(
                (
                    m[1]
                    for nxt in programme[i + 1 : i + 3]
                    if (m := AUTHOR_HINT.search(nxt["text"]))
                ),
                "",
            )
            for title, author, origin in variants(text):
                k = key(title)
                if k in manual:
                    best, others, basis = manual[k], [], "manual"
                elif k in NOT_WORKS or len(k) < 3 or k not in by_title:
                    continue
                elif picked := pick(by_title[k], author, hint, date):
                    best, others, basis = picked
                else:
                    continue
                rows.append(
                    {
                        "reading_id": reading_id,
                        "date": date,
                        "line": row["line"],
                        "text": text,
                        "title": title,
                        "author_hint": author or hint,
                        "basis": basis,
                        "origin": origin,
                        "pmb_id": best["pmb_id"],
                        "pmb_title": best["title"],
                        "pmb_author": " | ".join(best["authors"]),
                        "pmb_date": best["date"],
                        "fackel": best["fackel"],
                        "alternatives": len(others),
                        "sicher": sure(origin, best, others, date),
                        "_others": others,
                        "other_pmb_ids": " | ".join(
                            f"{w['pmb_id']} ({w['date'][:4] or '?'})" for w in others[:8]
                        ),
                    }
                )
                break
            else:
                if len(text) <= 80 and re.search(r"[A-Za-zÄÖÜäöü]{3}", text):
                    unmatched[text] += 1

    # a text by Kraus is not sure if a work with the title is by an author
    # whose works he read (Hauptmann: Der Biberpelz, Nestroy: Der Zerrissene)
    read_authors = {
        a for r in rows if r["basis"] == "author" for a in by_id[r["pmb_id"]]["authors"]
    } - {a for w in by_id.values() if KRAUS in w["author_ids"] for a in w["authors"]}
    for r in rows:
        others = r.pop("_others")
        if r["basis"] == "kraus" and any(
            a in read_authors for w in others for a in w["authors"]
        ):
            r["sicher"] = ""
    write_csv("reading_works.csv", rows)
    works = {}
    for r in rows:
        w = works.setdefault(
            r["pmb_id"],
            {
                "pmb_id": r["pmb_id"],
                "title": r["pmb_title"],
                "author": r["pmb_author"],
                "date": r["pmb_date"],
                "fackel": r["fackel"],
                "readings": 0,
                "sicher": 0,
                "first": r["date"],
                "last": r["date"],
            },
        )
        w["readings"] += 1
        w["sicher"] += bool(r["sicher"])
        w["first"], w["last"] = min(w["first"], r["date"]), max(w["last"], r["date"])
    write_csv("works.csv", sorted(works.values(), key=lambda w: -w["readings"]))
    write_csv(
        "programme_unmatched.csv",
        [{"text": t, "count": n} for t, n in unmatched.most_common()],
    )


def write_csv(name: str, rows: list[dict]) -> None:
    with open(DATA_DIR / name, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
