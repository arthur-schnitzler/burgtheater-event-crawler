"""Build the two CSVs for the PMB import.

data/pmb_works.csv             one row per work, with its authors
data/pmb_work_performances.csv one row per performance, linked to its work
data/pmb_authors.csv           one row per author of those works, with authority data

The Burgtheater data does not model works, only productions with a title and
authors. A work is therefore identified by its normalized title plus the set of
authors. Performances are taken from data/events/ and data/productions/ and limited to
1850-1945.

Already in the PMB: persons are found through the Burgtheater id in listperson.xml,
works through listevent.xml (events that are linked to a work) or, failing that, through
title and author in listbibl.xml.
"""

import csv
import glob
import hashlib
import json
import os
import re
from collections import Counter, defaultdict

from lxml import etree

from utils import data as data_folder
from utils import event_folder

TEI = {"t": "http://www.tei-c.org/ns/1.0"}
EVENT_URL = "https://kulturerbe.burgtheater.at/event/"
SKIP_CATEGORIES = {"keine Vorstellung"}
FIRST_YEAR, LAST_YEAR = 1850, 1945
SEP = " | "

performances = {}
for f in glob.glob(os.path.join(event_folder, "*.json")):
    with open(f, "r", encoding="utf-8") as fp:
        d = json.load(fp)
    performances[d["_id"]] = d
    for p in d["productions"]:
        performances[p["_id"]] = p
for f in glob.glob(os.path.join(data_folder, "productions", "*.json")):
    with open(f, "r", encoding="utf-8") as fp:
        for p in json.load(fp):
            performances[p["_id"]] = p

# GNDs of the authors
gnds = {}
with open(
    os.path.join(data_folder, "persons_enriched.csv"), "r", encoding="utf-8"
) as fp:
    for row in csv.DictReader(fp):
        gnds[row["_id"]] = row["gnd"]

# Wikidata IDs of persons (matched via GND)
wikidata = {}
with open("burgschauspieler_with_ids.csv", "r", encoding="utf-8") as fp:
    for row in csv.DictReader(fp):
        if row["gnd"]:
            wikidata[row["gnd"]] = row["wikidata_id"]

# what PMB already knows: burgtheater event id -> (pmb event id, pmb work key)
pmb_events = {}
if os.path.exists("listevent.xml"):
    tree = etree.parse("listevent.xml")
    for ev in tree.findall(".//t:event", TEI):
        pmb_id = ev.get("{http://www.w3.org/XML/1998/namespace}id").removeprefix("event__")
        work = ev.find("t:listBibl/t:bibl/t:title", TEI)
        work_key = work.get("key").removeprefix("pmb") if work is not None else ""
        for idno in ev.findall('t:idno[@subtype="burgtheater"]', TEI):
            bt_id = idno.text.strip().rsplit("/", 1)[-1]
            pmb_events[bt_id] = (pmb_id, work_key)
else:
    # no listevent.xml at hand: keep what the previous run found
    print("listevent.xml missing, taking the PMB events from the previous CSV")
    with open(
        os.path.join(data_folder, "pmb_work_performances.csv"), "r", encoding="utf-8"
    ) as fp:
        for row in csv.DictReader(fp):
            if row["pmb_event_id"]:
                pmb_events[row["burgtheater_event_id"]] = (
                    row["pmb_event_id"],
                    row["pmb_work_id"],
                )


# PMB id of the persons, via the Burgtheater id in listperson.xml
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
pmb_persons = {}
for person in etree.parse("listperson.xml").iterfind(".//t:person", TEI):
    for idno in person.iterfind('t:idno[@subtype="burgtheater"]', TEI):
        pmb_persons[idno.text.strip().rsplit("/", 1)[-1]] = person.get(XML_ID).split(
            "__"
        )[1]


PSEUDONYM = re.compile(r"(?:,\s*)?\bPseud\.\s*(?:f\s*\.|für|v\.)\s*(.+)$", re.IGNORECASE)


def split_pseudonym(additional):
    """'1843-1902, Pseud. f. Foo' -> ('1843-1902', 'Foo')"""
    m = PSEUDONYM.search(additional)
    if not m:
        return additional, ""
    return additional[: m.start()].strip(" ,;"), m.group(1).strip()


PARTICLES = {"von", "van", "de", "zu", "der"}
BIRTH_NAME_OVERRIDES = {
    "Kotzebue d. J.": ("", "Kotzebue d. J."),
    "Dr. Mosing": ("", "Mosing"),
    "Herzog von Oldenburg": ("", "Herzog von Oldenburg"),
    "Elimar Herzog von Oldenburg": ("Elimar", "Herzog von Oldenburg"),
    "Eligius Freiherr von Münch-Bellinghausen": ("Eligius", "von Münch-Bellinghausen"),
    "Leonhard Kohl von Kohlenegg": ("Leonhard", "Kohl von Kohlenegg"),
    "Aurore Dudevant, geb. Dupin": ("Aurore", "Dupin"),
    "Laurencin, Auguste François Zephyrin dit Chapelle": (
        "Auguste François Zephyrin",
        "Laurencin",
    ),
}


def split_birth_name(name):
    """'Pseud. f. <name>' -> (first name, last name) of the birth name"""
    if name in BIRTH_NAME_OVERRIDES:
        return BIRTH_NAME_OVERRIDES[name]
    if "," in name:
        last, first = (x.strip() for x in name.split(",", 1))
        return first, last
    tokens = name.split()
    if len(tokens) == 1:
        return "", name
    cut = next((i for i, t in enumerate(tokens) if i and t in PARTICLES), -1)
    if cut == -1:
        cut = len(tokens) - 1
    return " ".join(tokens[:cut]), " ".join(tokens[cut:])


def norm(s):
    return re.sub(r"\W+", " ", (s or "").lower()).strip()


ARTICLE = re.compile(r"^(?:der|die|das|ein|eine|the|le|la|les)\s+")
LEADING_NUMBER = re.compile(r"^\d+\s+")
GENRE = re.compile(
    r"(?:lustspiel|schauspiel|trauerspiel|komödie|posse|drama|dramatisch|volksstück|"
    r"singspiel|oper|operette|märchen|zaubermärchen|tragödie|charakterbild|"
    r"original|sittenbild|dichtung|ein|eine|in)\b"
)


def title_key(s):
    return ARTICLE.sub("", LEADING_NUMBER.sub("", norm(s)))


# works in the PMB: normalized title -> [(pmb work id, ids of its authors)]
pmb_bibl = defaultdict(list)
TITLE_TYPES = {"main", "werk_namensvariante", "werk_arbeitstitel", "namensvariante"}
for bibl in etree.parse("listbibl.xml").iterfind(".//t:bibl", TEI):
    if not bibl.get(XML_ID):
        continue
    entry = (
        bibl.get(XML_ID).split("__")[1],
        {a.get("key").split("__")[1] for a in bibl.iterfind("t:author", TEI) if a.get("key")},
    )
    for t in bibl.iterfind("t:title", TEI):
        if t.get("type") in TITLE_TYPES and t.text:
            pmb_bibl[title_key(t.text)].append(entry)


def find_pmb_works(title, subtitle, author_pmb_ids):
    """PMB works with the same title (or title + subtitle) and a common author"""
    wanted = {a for a in author_pmb_ids if a}
    keys = {title_key(title), title_key(f"{title} {subtitle}")} - {""}
    found = set()
    for key in keys:
        for pmb_id, authors in pmb_bibl.get(key, []):
            if authors & wanted:
                found.add(pmb_id)
    if not found:
        # PMB titles often carry the genre: "Das Konzert Lustspiel in drei Akten"
        key = title_key(title)
        for pmb_key, entries in pmb_bibl.items():
            if pmb_key.startswith(key + " ") and GENRE.match(pmb_key[len(key) + 1 :]):
                found |= {i for i, authors in entries if authors & wanted}
    return found


def work_key(p):
    author_ids = tuple(sorted(a["_id"] for a in p["authors"]))
    if author_ids:
        return norm(p["title"]), author_ids
    return norm(p["title"]), norm(p["subtitle"])


works = defaultdict(list)
for p in performances.values():
    if p["category"] in SKIP_CATEGORIES or not norm(p["title"]):
        continue
    if not FIRST_YEAR <= int(p["date"][:4]) <= LAST_YEAR:
        continue
    works[work_key(p)].append(p)


def work_id(key):
    return "bt_work_" + hashlib.sha1(repr(key).encode("utf-8")).hexdigest()[:10]


def most_common(values):
    values = [v for v in values if v]
    return Counter(values).most_common(1)[0][0] if values else ""


work_rows = []
link_rows = []
author_rows = {}
conflicts = []
for key, perfs in works.items():
    wid = work_id(key)
    perfs.sort(key=lambda p: p["date"])
    authors = {a["_id"]: a for a in perfs[0]["authors"]}
    for p in perfs:
        authors.update({a["_id"]: a for a in p["authors"]})
    for aid, a in authors.items():
        additional, pseudonym = split_pseudonym((a.get("additional") or "").strip())
        birth_first, birth_last = split_birth_name(pseudonym) if pseudonym else ("", "")
        # "Pseud. f. X": the author is listed under the pseudonym, X is the birth name
        first_name, last_name = a["firstName"].strip(), a["lastName"].strip()
        row = author_rows.setdefault(
            aid,
            {
                "burgtheater_id": aid,
                "pmb": pmb_persons.get(aid, ""),
                "last_name": a["lastName"].strip(),
                "first_name": a["firstName"].strip(),
                "additional": additional,
                "pseudonym": pseudonym,
                "Person_Geburtsname_Vorname": birth_first,
                "Person_Geburtsname_Nachname": birth_last,
                "Person_Pseudonym": f"{first_name} {last_name}".strip()
                if pseudonym
                else "",
                "gnd": gnds.get(aid, ""),
                "wikidata_id": wikidata.get(gnds.get(aid, ""), ""),
                "work_count": 0,
                "performance_count": 0,
                "first_performance": perfs[0]["date"][:10],
                "last_performance": perfs[-1]["date"][:10],
            },
        )
        row["work_count"] += 1
        row["performance_count"] += len(perfs)
        row["first_performance"] = min(row["first_performance"], perfs[0]["date"][:10])
        row["last_performance"] = max(row["last_performance"], perfs[-1]["date"][:10])
    pmb_works = Counter(
        pmb_events[p["_id"]][1]
        for p in perfs
        if p["_id"] in pmb_events and pmb_events[p["_id"]][1]
    )
    if len(pmb_works) > 1:
        conflicts.append((wid, perfs[0]["title"], dict(pmb_works)))
    title = most_common(p["title"].strip() for p in perfs)
    subtitle = most_common(
        p["subtitle"].strip() for p in perfs if p["title"].strip() == title
    )
    pmb_work_id, pmb_work_match, pmb_work_candidates = "", "", set()
    if pmb_works:
        pmb_work_id, pmb_work_match = pmb_works.most_common(1)[0][0], "event"
    else:
        matches = find_pmb_works(
            title, subtitle, [pmb_persons.get(i, "") for i in authors]
        )
        if len(matches) == 1:
            pmb_work_id, pmb_work_match = next(iter(matches)), "title+author"
        else:
            pmb_work_candidates = matches
    work_rows.append(
        {
            "work_id": wid,
            "title": title,
            "subtitle": subtitle,
            "author_burgtheater_ids": SEP.join(authors),
            "author_pmb_ids": SEP.join(pmb_persons.get(i, "") for i in authors),
            "author_names": SEP.join(a["fullName"] for a in authors.values()),
            "author_gnds": SEP.join(gnds.get(i, "") for i in authors),
            "pmb_work_id": pmb_work_id,
            "pmb_work_match": pmb_work_match,
            "pmb_work_candidates": SEP.join(sorted(pmb_work_candidates, key=int)),
            "performance_count": len(perfs),
            "first_performance": perfs[0]["date"][:10],
            "last_performance": perfs[-1]["date"][:10],
        }
    )
    for p in perfs:
        pmb_event_id = pmb_events.get(p["_id"], ("", ""))[0]
        link_rows.append(
            {
                "work_id": wid,
                "work_title": title,
                "burgtheater_event_id": p["_id"],
                "burgtheater_event_url": f"{EVENT_URL}{p['_id']}",
                "pmb_event_id": pmb_event_id,
                "pmb_work_id": work_rows[-1]["pmb_work_id"],
                "date": p["date"][:10],
                "location": p["location"],
                "production_id": p["productionId"],
            }
        )

work_rows.sort(key=lambda r: (norm(r["title"]), r["work_id"]))
link_rows.sort(key=lambda r: (r["date"], r["burgtheater_event_id"]))


def write(name, rows):
    path = os.path.join(data_folder, name)
    with open(path, "w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{path}: {len(rows)} rows")


author_list = sorted(
    author_rows.values(), key=lambda r: (norm(r["last_name"]), norm(r["first_name"]))
)
write("pmb_authors.csv", author_list)
write("pmb_works.csv", work_rows)
write("pmb_work_performances.csv", link_rows)
print(f"{len(performances)} performances known, {len(works)} works")
print(f"{sum(1 for r in work_rows if not r['author_names'])} works without authors")
print(f"{len(conflicts)} works with conflicting pmb works: {conflicts[:5]}")
