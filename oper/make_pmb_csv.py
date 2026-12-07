"""Plan the PMB import of the Spielplan der Wiener Oper as CSV files in oper/data/pmb/.

For persons, works and events (performances) there are three kinds of file:

    *_uri.csv    already in the PMB: only the Spielplan URI has to be added
    *_check.csv  possibly in the PMB: decide by hand (candidates are listed)
    *_new.csv    not in the PMB: to be created

Only performances up to March 1945 are imported (the house on the Ring was bombed
on 1945-03-12); new and unclear persons and works are limited to those these
performances need. The URI of an event is its work page plus '#pmb<event id>' for
an event already in the PMB, '#<performance_id>' for a new one. Where several PMB
entries fit, the composer's musical work comes first, then the lowest number.

and event_persons_new.csv links the new events to conductor, director and stage
designer. New works and events refer to persons and works by their PMB id when
it is known, otherwise by their Spielplan id (opera_person_id, opera_work_id).

Matching:
- events: a PMB event at the opera house on the same day whose work has a title
  of the Spielplan work (or a very similar one; only that day's programme is compared)
- works: the PMB work of such matched events, otherwise a PMB work with one of the
  titles and a common author (by surname)
- persons: surname, forename and birth or death year; failing that, the author
  of a matched work with the same surname

Run oper/parse.py first; reads listperson.xml, listbibl.xml and listevent.xml.

    uv run oper/make_pmb_csv.py
"""

import csv
import difflib
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import xml.etree.ElementTree as etree

from check_listevent import title_keys

HERE = Path(__file__).parent
DATA_DIR = HERE / "data"
OUT_DIR = DATA_DIR / "pmb"  # the four import files
DETAIL_DIR = OUT_DIR / "details"  # matching details and the lists to check by hand
DOMAIN = "spielplan-oper_1869–1945"
ROOT = HERE.parent
TEI = {"t": "http://www.tei-c.org/ns/1.0"}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
SEP = " | "
SPIELPLAN = "https://www.mdw.ac.at/imi/operapolitics/spielplan-wiener-oper/web"

HOFOPER, STAATSOPER = "36689", "36687"  # K.K. Hof-Oper, Staatsoper (organisations)
LAST_DAY_HOFOPER = "1918-11-11"
OPERA_PLACES = {"15", "407015"}  # Oper, k.k. Hofoperntheater
HAUS_AM_RING = "15"
LAST_EVENT_DAY = "1945-03-31"
VENUE_PLACES = {
    "Haus am Ring": "15",
    "Altes Haus (Kärntnertortheater)": "511006",
    "Theater an der Wien": "37",
    "Volksoper": "28",
    "Redoutensaal": "405823",
    "Schlosstheater Schönbrunn": "44649",
    "Schloss Schönbrunn (Freilicht)": "21799",
    "Burgtheater": "14",
    "Großer Konzerthaussaal": "240",
    "Hofburg": "320",
    "Brüssel": "862",
    "Wiesbaden": "883",
    "Paris": "182",
    "Opera Comique, Paris": "182",
    "Opéra Comique, Paris": "182",
    "London": "224",
    "Florenz": "263",
    "Graz": "860",
    "Amsterdam": "40709",
    "Baden": "662",
    "Stadtheater Baden": "190818",
    "Nizza": "926",
    "Antwerpen": "995",
    "Mailland": "886",
    "Haag": "58810",
    "Wiener Neustadt": "587",
    "Wr. Neustadt": "587",
}
CREW_ORDER = ["Dirigent", "Regisseur", "Bühnenbildner"]
EVENT_TYPES = {
    "Operette": "Operettenaufführung",
    "Ballett": "Ballett",
    "Divertissement": "Ballett",
    "Kantate": "Konzert",
    "Oratorium": "Konzert",
    "Melodram": "Theateraufführung",
    "sonstige": "Theateraufführung",
}  # everything else (ernst, komisch, Singspiel): Opernaufführung
# A world premiere or first performance (in Vienna) replaces name and type of
# any genre, ballets get their own types; "Erstaufführung im Haus am Ring" is
# not one.
PREMIERE_EVENTS = (
    ("world_premiere", "Uraufführung", "Opernuraufführung", "Balletturaufführung"),
    ("first_performance", "Premiere", "Opernpremiere", "Ballettpremiere"),
)
WORK_KINDS = {
    "ernst": "Oper",
    "komisch": "Oper",
    "Operette": "Operette",
    "Singspiel": "Singspiel",
    "Ballett": "Ballett",
    "Divertissement": "Ballett",
    "Kantate": "Kantate",
    "Oratorium": "Oratorium",
    "Melodram": "Melodram",
    "sonstige": "",
}
MUSICAL_KINDS = {"Oper", "Operette", "Singspiel", "Ballett", "Kantate", "Oratorium"}
OCCUPATIONS = {
    "Komponist": "Komponist/Komponistin",
    "Librettist": "Librettist/Librettistin",
    "Dirigent": "Dirigent/Dirigentin",
    "Regisseur": "Regisseur/Regisseurin",
    "Bühnenbildner": "Bühnenbildner/Bühnenbildnerin",
}
# Decided by hand; the ids are newer than the PMB exports.
WORK_OVERRIDES = {
    "291": "511011",  # Der Landfriede (Brüll), not Bauernfeld's play
    "34": "201611",  # Armide (Gluck); the PMB event 207424 pointed to Rossini's Armida
    "23": "164948",  # An der schönen blauen Donau, the waltz op. 314 (Strauss Sohn)
    "293": "511019",  # Der liebe Augustin (Steinbrecher)
    "304": "201536",  # Loreley (Mendelssohn Bartholdy), PMB title "Die Lorelei"
}
PERSON_OVERRIDES = {
    "946": "511013",  # Ulrich Roller (the Spielplan has Alfred's dates)
    "969": "8748",  # Fritz Löhner-Beda (not Richard Lányi)
    # same surname and years, forename spelled differently; confirmed
    "488": "5971",  # Alwin, Carl / Karl Oskar
    "522": "308602",  # Fels, Roderich / Siegfried
    "556": "2736",  # Godlewski, Karl / Carl
    "572": "195239",  # Telle, Carl / Karl
    "737": "347053",  # Krásnohorská, Eliška / Pechová, Eliška
    "801": "195248",  # Gondinet, Pierre Edmond Julien / Edmond
    "932": "3557",  # Widmann, Viktor Josef / Joseph Victor
    "950": "355443",  # Wailly, Léon de / Armand de
    "951": "355440",  # Barbier, Henri-Auguste / Auguste
}
# Works left to decide by hand although a candidate was found.
UNDECIDED_WORKS: set[str] = set()
# Match kinds that are taken as settled; with several candidates the first of rank().
SETTLED_PERSONS = {
    "name+year",
    "name+year (several)",
    "name only",
    "author of matched work",
}
SETTLED_WORKS = {
    "event", "event (several PMB works)", "event (other authors)", "title+author",
    "title+author (several)",
}  # fmt: skip
# PMB events whose date was corrected after the export of listevent.xml (2026-10-21);
# can go once listevent.xml is exported again.
CORRECTED_EVENT_DATES = {}
NOT_PERFORMANCES = {
    "Generalprobe", "Probe", "Konzert", "Orchesterkonzert", "Liederkonzert", "Redoute",
    "Maskenball",
}  # fmt: skip
SAME_DAY_SIMILARITY = 0.8
PARTICLES = {
    "von", "van", "de", "der", "den", "di", "da", "du", "d", "la", "le", "zu", "y", "del",
    "della", "dall", "jun", "sen", "graf", "freiherr", "ritter", "edler", "dr",
}  # fmt: skip


def read_csv(name: str) -> list[dict]:
    with (DATA_DIR / name).open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(
    name: str, rows: list[dict], fieldnames: list[str], folder: Path = DETAIL_DIR
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{name}: {len(rows)} rows")


def name_tokens(name: str) -> tuple[str, ...]:
    name = unicodedata.normalize("NFKD", name.replace("ß", "ss")).lower()
    name = "".join(c for c in name if not unicodedata.combining(c))
    tokens = re.sub(r"[^a-z0-9]+", " ", name).split()
    return tuple(t for t in tokens if t not in PARTICLES and len(t) > 1)


def surname_key(surname: str) -> str:
    """'Strauss (Sohn)' and 'Hellmesberger jun.' -> the bare surname."""
    return " ".join(name_tokens(re.sub(r"\(.*?\)", " ", surname)))


def split_full_name(full: str) -> tuple[str, str]:
    """'Surname, Forename' or 'Forename Surname' -> (surname, forename)."""
    if "," in full:
        surname, forename = full.split(",", 1)
        return surname.strip(), forename.strip()
    tokens = full.split()
    return (tokens[-1], " ".join(tokens[:-1])) if tokens else ("", "")


def year(value: str | None) -> int | None:
    match = re.match(r"-?\d{4}", value or "")
    return int(match[0]) if match else None


# ---------------------------------------------------------------- PMB exports


def read_pmb_persons() -> dict[str, dict]:
    persons = {}
    for person in etree.parse(str(ROOT / "listperson.xml")).iterfind(
        ".//t:person", TEI
    ):
        pmb_id = person.get(XML_ID).split("__")[1]
        main = person.find("t:persName", TEI)
        surname = (main.findtext("t:surname", "", TEI) or "").strip()
        forename = (main.findtext("t:forename", "", TEI) or "").strip()
        names = {(surname, forename)}
        variants = {}
        for alt in person.iterfind("t:persName[@type]", TEI):
            kind, text = alt.get("type"), (alt.text or "").strip()
            if not text:
                continue
            if kind in ("legacy-name-merge", "person_pseudonym", "alternative-name"):
                names.add(split_full_name(text))
            else:
                variants[kind] = text
        for prefix in ("person_geburtsname", "person_namensvariante"):
            if f"{prefix}_nachname" in variants:
                names.add(
                    (
                        variants[f"{prefix}_nachname"],
                        variants.get(f"{prefix}_vorname", forename),
                    )
                )
        birth = person.find("t:birth/t:date", TEI)
        death = person.find("t:death/t:date", TEI)
        persons[pmb_id] = {
            "pmb_id": pmb_id,
            "label": f"{surname}, {forename}".strip(", "),
            "names": names,
            "birth": year(birth.get("when-iso")) if birth is not None else None,
            "death": year(death.get("when-iso")) if death is not None else None,
        }
    return persons


def read_pmb_works() -> dict[str, dict]:
    works = {}
    for bibl in etree.parse(str(ROOT / "listbibl.xml")).iterfind(
        ".//t:listBibl/t:bibl", TEI
    ):
        if not bibl.get(XML_ID):
            continue
        titles = [
            t.text.strip()
            for t in bibl.iterfind("t:title", TEI)
            if t.text
            and t.get("type") not in ("werk_bibliografische-angabe", "werk_link")
        ]
        authors = [
            (a.get("key", "").split("__")[-1], (a.text or "").strip())
            for a in bibl.iterfind("t:author", TEI)
        ]
        works[bibl.get(XML_ID).split("__")[1]] = {
            "title": titles[0] if titles else "",
            "titles": titles,
            "authors": authors,
            "author_surnames": {surname_key(split_full_name(n)[0]) for _, n in authors},
            "kind": bibl.findtext("t:note[@type='work_kind']", "", TEI),
        }
    return works


def read_pmb_events() -> list[dict]:
    events = []
    for event in etree.parse(str(ROOT / "listevent.xml")).iterfind(".//t:event", TEI):
        pmb_id = event.get(XML_ID).removeprefix("event__")
        name = event.find("t:eventName", TEI)
        orgs = {
            o.get("key", "").removeprefix("pmb")
            for o in event.iterfind(".//t:orgName", TEI)
        }
        places = {
            p.get("key", "").removeprefix("pmb")
            for p in event.iterfind(".//t:placeName", TEI)
        }
        if not ({HOFOPER, STAATSOPER} & orgs or OPERA_PLACES & places):
            continue
        if name is not None and name.get("n") in NOT_PERFORMANCES:
            continue
        works = [
            (t.get("key", "").removeprefix("pmb"), (t.text or "").strip())
            for t in event.iterfind("t:listBibl/t:bibl/t:title", TEI)
        ]
        events.append(
            {
                "pmb_id": pmb_id,
                "date": CORRECTED_EVENT_DATES.get(
                    pmb_id, event.get("when-iso", "")[:10]
                ),
                "name": (name.text or "").strip() if name is not None else "",
                "works": works,
            }
        )
    return events


# ---------------------------------------------------------------- matching


def match_events(pmb_events, pmb_works, performances, work_keys):
    """(pmb event id, performance id) pairs, and PMB work votes per Spielplan work."""
    programme = defaultdict(list)
    for p in performances:
        programme[p["date"]].append(p)
    pairs, votes, taken = [], defaultdict(Counter), set()
    for event in pmb_events:
        for pmb_work_id, title in event["works"]:
            titles = [title] + pmb_works.get(pmb_work_id, {}).get("titles", [])
            keys = set().union(*(title_keys(t) for t in titles))
            day = [
                p
                for p in programme.get(event["date"], [])
                if p["performance_id"] not in taken
            ]
            hits = [p for p in day if keys & work_keys[p["work_id"]]]
            if not hits:
                hits = [
                    p
                    for p in day
                    if any(
                        difflib.SequenceMatcher(None, k, w).ratio()
                        >= SAME_DAY_SIMILARITY
                        for k in keys
                        for w in work_keys[p["work_id"]]
                    )
                ]
            if hits:
                hit = hits[0]
                taken.add(hit["performance_id"])
                pairs.append((event, hit, pmb_work_id))
                if pmb_work_id:
                    votes[hit["work_id"]][pmb_work_id] += 1
    return pairs, votes


def rank(candidates, pmb_works: dict, composers: set[str]) -> list[str]:
    """Best first: the composer among the authors, then a musical work kind (not the
    play or story an opera is based on), then no kind, then the lowest number."""

    def key(c: str) -> tuple:
        work = pmb_works[c]
        kind = 0 if work["kind"] in MUSICAL_KINDS else 1 if not work["kind"] else 2
        return (not work["author_surnames"] & composers, kind, int(c))

    return sorted(candidates, key=key)


def match_works(works, work_keys, pmb_works, votes, opera_surnames, composer_surnames):
    by_key = defaultdict(set)
    for pmb_id, work in pmb_works.items():
        for title in work["titles"]:
            for key in title_keys(title):
                by_key[key].add(pmb_id)
    result = {}
    for work_id, work in works.items():
        candidates = set().union(*(by_key.get(k, set()) for k in work_keys[work_id]))
        composers = composer_surnames[work_id]
        # a common librettist alone may just be the author of the literary source
        common = {
            c
            for c in candidates
            if pmb_works[c]["author_surnames"] & composers
            or (
                pmb_works[c]["author_surnames"] & opera_surnames[work_id]
                and pmb_works[c]["kind"] in MUSICAL_KINDS
            )
        }
        if votes[work_id]:
            ranked = rank(votes[work_id], pmb_works, composers)
            pmb_surnames = pmb_works[ranked[0]]["author_surnames"] - {""}
            if len(ranked) > 1:
                how = "event (several PMB works)"
            elif (
                pmb_surnames
                and opera_surnames[work_id]
                and not pmb_surnames & opera_surnames[work_id]
            ):
                how = "event (other authors)"  # e.g. the play an opera is based on
            else:
                how = "event"
            result[work_id] = (how, ranked)
        elif len(common) == 1:
            result[work_id] = ("title+author", sorted(common))
        elif common:
            result[work_id] = (
                "title+author (several)",
                rank(common, pmb_works, composers),
            )
        else:
            musical = {c for c in candidates if pmb_works[c]["kind"] in MUSICAL_KINDS}
            result[work_id] = (
                ("title only", sorted(musical, key=int)) if musical else ("", [])
            )
    return result


def opera_names(person: dict) -> set[tuple[str, str]]:
    names = {(person["last_name"], person["first_name"])}
    for alt in re.findall(
        r"(?:eigentl\.|Pseud\.(?: von)?|geb\.|ehem\.|auch|genannt|urspr\.)\s+([^;,]+)",
        person["name_note"],
    ):
        if " " in alt.strip():
            names.add(split_full_name(alt.strip()))
    return names


def known_years(person: dict, candidate: dict) -> list[tuple[int, int]]:
    births = (year(person["birth_year"]), candidate["birth"])
    deaths = (year(person["death_year"]), candidate["death"])
    return [(a, b) for a, b in (births, deaths) if a and b]


def years_conflict(person: dict, candidate: dict) -> bool:
    """Birth or death year more than one year apart."""
    return any(abs(a - b) > 1 for a, b in known_years(person, candidate))


def compare(person: dict, candidate: dict) -> str:
    """'strong', 'medium', 'weak' or '' for a PMB person with the same surname."""
    if years_conflict(person, candidate):
        return ""
    same_years = len(known_years(person, candidate))
    forenames = set()
    for surname, forename in opera_names(person):
        for pmb_surname, pmb_forename in candidate["names"]:
            if surname_key(surname) and surname_key(surname) == surname_key(
                pmb_surname
            ):
                a, b = name_tokens(forename), name_tokens(pmb_forename)
                if not a or not b:
                    forenames.add("missing")
                elif a == b or a[0] == b[0]:
                    forenames.add("same")
                elif a[0][0] == b[0][0]:
                    forenames.add("initial")
                else:
                    forenames.add("different")
    if "same" in forenames and same_years:
        return "strong"
    if "same" in forenames or ({"initial", "missing"} & forenames and same_years):
        return "medium"
    if "different" in forenames and same_years == 2:
        return "weak"  # e.g. father and son, or the wrong person with the same dates
    return ""


def match_persons(persons, pmb_persons):
    by_surname = defaultdict(set)
    for pmb_id, candidate in pmb_persons.items():
        for surname, _ in candidate["names"]:
            if surname_key(surname):
                by_surname[surname_key(surname)].add(pmb_id)
    result = {}
    for person_id, person in persons.items():
        candidates = set().union(
            *(by_surname.get(surname_key(s), set()) for s, _ in opera_names(person))
        )
        grades = defaultdict(list)
        for c in candidates:
            grade = compare(person, pmb_persons[c])
            if grade:
                grades[grade].append(c)
        if len(grades["strong"]) == 1:
            result[person_id] = ("name+year", grades["strong"])
        elif grades["strong"]:
            result[person_id] = (
                "name+year (several)",
                sorted(grades["strong"], key=int),
            )
        elif grades["medium"]:
            result[person_id] = ("name only", sorted(grades["medium"], key=int))
        elif grades["weak"]:
            result[person_id] = ("surname+years only", sorted(grades["weak"], key=int))
        else:
            result[person_id] = ("", [])
    return result


# ---------------------------------------------------------------- main


def main() -> None:
    works = {w["work_id"]: w for w in read_csv("works.csv")}
    persons = {p["person_id"]: p for p in read_csv("persons.csv")}
    performances = read_csv("performances.csv")
    work_persons = read_csv("work_persons.csv")
    performance_persons = read_csv("performance_persons.csv")
    titles = defaultdict(list)
    for row in read_csv("work_titles.csv"):
        titles[row["work_id"]].append(row)
    work_keys = {
        w: set().union(
            *(
                title_keys(t["title"]) | title_keys(t["title_natural_order"])
                for t in titles[w]
            )
        )
        for w in works
    }
    authors = defaultdict(list)
    for row in work_persons:
        if row["person_id"] in persons:
            authors[row["work_id"]].append(row)
    opera_surnames = {
        w: {surname_key(persons[a["person_id"]]["last_name"]) for a in authors[w]}
        for w in works
    }

    print("reading PMB exports ...")
    pmb_persons = read_pmb_persons()
    pmb_works = read_pmb_works()
    pmb_events = read_pmb_events()

    pairs, votes = match_events(pmb_events, pmb_works, performances, work_keys)
    composer_surnames = {
        w: {
            surname_key(persons[a["person_id"]]["last_name"])
            for a in authors[w]
            if a["role"] == "Komponist"
        }
        for w in works
    }
    work_match = match_works(
        works, work_keys, pmb_works, votes, opera_surnames, composer_surnames
    )
    person_match = match_persons(persons, pmb_persons)

    # an author of a matched work with the same surname settles an unclear person
    for work_id, (how, candidates) in work_match.items():
        if how not in SETTLED_WORKS or work_id in UNDECIDED_WORKS:
            continue
        for author in authors[work_id]:
            person_id = author["person_id"]
            if person_match[person_id][0] == "name+year":
                continue
            person = persons[person_id]
            same = {
                pmb_id
                for pmb_id, name in pmb_works[candidates[0]]["authors"]
                if pmb_id in pmb_persons
                and surname_key(split_full_name(name)[0])
                == surname_key(person["last_name"])
                and not years_conflict(person, pmb_persons[pmb_id])
            }
            if len(same) == 1:
                person_match[person_id] = ("author of matched work", sorted(same))

    sure_person = {
        p: min(c, key=int)
        for p, (how, c) in person_match.items()
        if how in SETTLED_PERSONS
    }
    sure_person.update(PERSON_OVERRIDES)
    sure_work = {
        w: c[0]
        for w, (how, c) in work_match.items()
        if how in SETTLED_WORKS and w not in UNDECIDED_WORKS
    }
    sure_work.update(WORK_OVERRIDES)

    # only performances up to March 1945, and what they need
    performances = [p for p in performances if p["date"] <= LAST_EVENT_DAY]
    pairs = [x for x in pairs if x[1]["date"] <= LAST_EVENT_DAY]
    needed_works = {p["work_id"] for p in performances}
    played = {p["performance_id"] for p in performances}
    needed_persons = {a["person_id"] for w in needed_works for a in authors[w]} | {
        r["person_id"] for r in performance_persons if r["performance_id"] in played
    }

    # ------------------------------------------------------------ persons
    person_rows = {"uri": [], "check": [], "new": []}
    for person_id, person in persons.items():
        how, candidates = person_match[person_id]
        base = {
            "opera_person_id": person_id,
            "uri": person["url"],
            "name": person["name"],
            "birth_year": person["birth_year"],
            "death_year": person["death_year"],
            "roles": person["roles"],
        }
        if person_id in sure_person:
            pmb_id = sure_person[person_id]
            pmb = pmb_persons.get(pmb_id, {})
            person_rows["uri"].append(
                {**base, "pmb_person_id": pmb_id, "pmb_name": pmb.get("label", ""),
                 "pmb_birth": pmb.get("birth") or "", "pmb_death": pmb.get("death") or "",
                 "matched_by": "by hand" if person_id in PERSON_OVERRIDES else how}
            )  # fmt: skip
        elif person_id not in needed_persons:
            continue
        elif candidates:
            person_rows["check"].append(
                {**base, "matched_by": how, "pmb_candidates": SEP.join(
                    f"{c} {pmb_persons[c]['label']} ({pmb_persons[c]['birth'] or '?'}-{pmb_persons[c]['death'] or '?'})"
                    for c in candidates)}
            )  # fmt: skip
        else:
            person_rows["new"].append(
                {
                    **base,
                    "surname": person["last_name"],
                    "forename": person["first_name"],
                    "name_note": person["name_note"],
                    "occupations": SEP.join(
                        OCCUPATIONS[r] for r in person["roles"].split("|") if r
                    ),
                    "note": person["note"],
                    "is_workshop": int(person["name_note"] == "Atelier"),
                }
            )

    def person_ref(person_id: str) -> tuple[str, str]:
        """(PMB id, '') for a person in the PMB, else ('', Spielplan id)."""
        if person_id in sure_person:
            return sure_person[person_id], ""
        return "", person_id

    def prefixed_ref(person_id: str) -> str:
        """'pmb:<id>' for a person in the PMB, else 'opera:<Spielplan id>'."""
        pmb_id, opera_id = person_ref(person_id)
        return f"pmb:{pmb_id}" if pmb_id else f"opera:{opera_id}"

    write_csv("persons_uri.csv", person_rows["uri"], [
        "pmb_person_id", "uri", "opera_person_id", "name", "birth_year", "death_year",
        "pmb_name", "pmb_birth", "pmb_death", "matched_by", "roles"])  # fmt: skip
    write_csv("persons_check.csv", person_rows["check"], [
        "opera_person_id", "uri", "name", "birth_year", "death_year", "roles", "matched_by",
        "pmb_candidates"])  # fmt: skip
    write_csv("persons_new.csv", person_rows["new"], [
        "opera_person_id", "uri", "surname", "forename", "name_note", "birth_year",
        "death_year", "occupations", "note", "is_workshop", "name", "roles"])  # fmt: skip

    # ------------------------------------------------------------ works
    work_rows = {"uri": [], "check": [], "new": []}
    for work_id, work in works.items():
        how, candidates = work_match[work_id]
        composers = [a for a in authors[work_id] if a["role"] == "Komponist"]
        librettists = [a for a in authors[work_id] if a["role"] == "Librettist"]
        base = {
            "opera_work_id": work_id,
            "uri": work["url"],
            "standard_title": work["standard_title"],
            "performance_title": work["performance_title"],
            "composers": SEP.join(a["person_name"] for a in composers),
            "librettists": SEP.join(a["person_name"] for a in librettists),
        }
        if work_id in sure_work:
            pmb = pmb_works.get(sure_work[work_id], {})
            work_rows["uri"].append(
                {**base, "pmb_work_id": sure_work[work_id], "pmb_title": pmb.get("title", ""),
                 "pmb_authors": SEP.join(n for _, n in pmb.get("authors", [])),
                 "matched_by": "by hand" if work_id in WORK_OVERRIDES else how}
            )  # fmt: skip
        elif work_id not in needed_works:
            continue
        elif candidates:
            work_rows["check"].append(
                {**base, "matched_by": how, "pmb_candidates": SEP.join(
                    f"{c} {pmb_works[c]['title']} ({'; '.join(n for _, n in pmb_works[c]['authors'])})"
                    for c in candidates)}
            )  # fmt: skip
        else:
            own = {t["title_natural_order"] for t in titles[work_id]}
            main_title = next(
                t["title_natural_order"]
                for t in titles[work_id]
                if "standard" in t["source"]
            )
            work_rows["new"].append(
                {
                    **base,
                    "title": main_title,
                    "title_variants": SEP.join(sorted(own - {main_title})),
                    "work_kind": WORK_KINDS.get(work["genre"], ""),
                    "date": work["premiere_year"],
                    "premiere_place": work["premiere_place"],
                    "composer_ids": SEP.join(
                        prefixed_ref(a["person_id"]) for a in composers
                    ),
                    "librettist_ids": SEP.join(
                        prefixed_ref(a["person_id"]) for a in librettists
                    ),
                    "note": work["note"],
                }
            )
    write_csv("works_uri.csv", work_rows["uri"], [
        "pmb_work_id", "uri", "opera_work_id", "standard_title", "performance_title",
        "pmb_title", "composers", "librettists", "pmb_authors", "matched_by"])  # fmt: skip
    write_csv("works_check.csv", work_rows["check"], [
        "opera_work_id", "uri", "standard_title", "performance_title", "composers",
        "librettists", "matched_by", "pmb_candidates"])  # fmt: skip
    write_csv("works_new.csv", work_rows["new"], [
        "opera_work_id", "uri", "title", "title_variants", "work_kind", "date",
        "premiere_place", "composer_ids", "librettist_ids", "composers", "librettists",
        "note", "standard_title", "performance_title"])  # fmt: skip

    # ------------------------------------------------------------ events
    event_uri = []
    matched = {}
    for event, performance, pmb_work_id in pairs:
        matched[performance["performance_id"]] = event["pmb_id"]
        event_uri.append(
            {
                "pmb_event_id": event["pmb_id"],
                "uri": f"{performance['work_url']}#pmb{event['pmb_id']}",
                "performance_id": performance["performance_id"],
                "date": performance["date"],
                "spielplan_title": performance["title"],
                "pmb_event_name": event["name"],
                "pmb_work_id": pmb_work_id,
                "date_corrected_after_export": int(
                    event["pmb_id"] in CORRECTED_EVENT_DATES
                ),
            }
        )
    persons_of = defaultdict(list)
    for row in performance_persons:
        if row["person_id"] in persons:
            persons_of[row["performance_id"]].append(row)

    event_new, event_persons = [], []
    for p in performances:
        if p["performance_id"] in matched:
            continue
        work = works[p["work_id"]]
        day = date.fromisoformat(p["date"])
        venue = p["venue_from_comment"] or "Haus am Ring"
        premieres = [
            label
            for column, label in (
                ("world_premiere", "Uraufführung"),
                ("first_performance", "Erstaufführung"),
                ("first_performance_ring", "Erstaufführung im Haus am Ring"),
                ("new_production", "Neuinszenierung"),
                ("revival", "Neueinstudierung"),
            )
            if p[column] == "1"
        ]
        event_type = EVENT_TYPES.get(work["genre"], "Opernaufführung")
        name, event_type = next(
            (
                (name, ballet if event_type == "Ballett" else opera)
                for column, name, opera, ballet in PREMIERE_EVENTS
                if p[column] == "1"
            ),
            ("Aufführung", event_type),
        )
        title = next(
            (
                t["title_natural_order"]
                for t in titles[p["work_id"]]
                if t["title"] == p["title"]
            ),
            p["title"],
        )
        event_new.append(
            {
                "performance_id": p["performance_id"],
                "uri": f"{p['work_url']}#{p['performance_id']}",
                "date": p["date"],
                "event_name": f"{name} von {title}, {day.day}.{day.month}.{day.year}",
                "event_type": event_type,
                "premiere": SEP.join(premieres),
                "work_pmb_id": sure_work.get(p["work_id"], ""),
                "work_opera_id": "" if p["work_id"] in sure_work else p["work_id"],
                "work_title": p["title"],
                "place_pmb_id": VENUE_PLACES.get(venue, ""),
                "place_name": venue,
                "org_pmb_id": HOFOPER if p["date"] <= LAST_DAY_HOFOPER else STAATSOPER,
                "guest_performance": p["guest_performance"],
                "comment": p["comment"],
            }
        )
        for row in persons_of[p["performance_id"]]:
            pmb_id, opera_id = person_ref(row["person_id"])
            event_persons.append(
                {
                    "performance_id": p["performance_id"],
                    "person_pmb_id": pmb_id,
                    "person_opera_id": opera_id,
                    "person_name": row["person_name"],
                    "role": row["role"],
                }
            )
    write_csv("events_uri.csv", event_uri, list(event_uri[0]))
    write_csv("events_new.csv", event_new, list(event_new[0]))
    write_csv("event_persons_new.csv", event_persons, list(event_persons[0]))

    # ------------------------------------------------------------ import files
    add_uris = [
        {"pmb-nummer": row[key], "uri": row["uri"], "domain": DOMAIN}
        for rows, key in (
            (person_rows["uri"], "pmb_person_id"),
            (work_rows["uri"], "pmb_work_id"),
            (event_uri, "pmb_event_id"),
        )
        for row in rows
    ]
    uris = Counter(row["uri"] for row in add_uris)
    if max(uris.values()) > 1:
        raise ValueError(f"URI given twice: {[u for u, n in uris.items() if n > 1]}")
    write_csv("add-uris-to-pmb.csv", add_uris, ["pmb-nummer", "uri", "domain"], OUT_DIR)

    write_csv("new-persons.csv", [
        {"opera_id": r["opera_person_id"], "uri": r["uri"], "domain": DOMAIN,
         "surname": r["surname"], "forename": r["forename"], "name_note": r["name_note"],
         "birth_year": r["birth_year"], "death_year": r["death_year"],
         "occupations": r["occupations"], "is_workshop": r["is_workshop"], "note": r["note"]}
        for r in person_rows["new"]
    ], ["opera_id", "uri", "domain", "surname", "forename", "name_note", "birth_year",
        "death_year", "occupations", "is_workshop", "note"], OUT_DIR)  # fmt: skip

    write_csv("new-works.csv", [
        {"opera_id": r["opera_work_id"], "uri": r["uri"], "domain": DOMAIN,
         "title": r["title"], "title_variants": r["title_variants"],
         "work_kind": r["work_kind"], "date": r["date"],
         "premiere_place": r["premiere_place"], "composers": r["composer_ids"],
         "composer_names": r["composers"], "librettists": r["librettist_ids"],
         "librettist_names": r["librettists"], "note": r["note"]}
        for r in work_rows["new"]
    ], ["opera_id", "uri", "domain", "title", "title_variants", "work_kind", "date",
        "premiere_place", "composers", "composer_names", "librettists",
        "librettist_names", "note"], OUT_DIR)  # fmt: skip

    # conductor, director, stage designer in one column, in this order
    crew = defaultdict(list)
    for row in sorted(event_persons, key=lambda r: CREW_ORDER.index(r["role"])):
        ref = (
            f"pmb:{row['person_pmb_id']}"
            if row["person_pmb_id"]
            else f"opera:{row['person_opera_id']}"
        )
        if ref not in crew[row["performance_id"]]:
            crew[row["performance_id"]].append(ref)
    write_csv("new-events.csv", [
        {"opera_id": e["performance_id"], "uri": e["uri"], "domain": DOMAIN,
         "date": e["date"], "event_name": e["event_name"], "event_type": e["event_type"],
         "work": f"pmb:{e['work_pmb_id']}" if e["work_pmb_id"] else f"opera:{e['work_opera_id']}",
         "work_title": e["work_title"], "place_pmb_id": e["place_pmb_id"],
         "place_name": e["place_name"], "org_pmb_id": e["org_pmb_id"],
         "mitwirkend": SEP.join(crew[e["performance_id"]]),
         "guest_performance": e["guest_performance"], "comment": e["comment"]}
        for e in event_new
    ], ["opera_id", "uri", "domain", "date", "event_name", "event_type", "work",
        "work_title", "place_pmb_id", "place_name", "org_pmb_id", "mitwirkend",
        "guest_performance", "comment"], OUT_DIR)  # fmt: skip

    unmatched = [
        e
        for e in pmb_events
        if e["pmb_id"] not in {x["pmb_event_id"] for x in event_uri}
    ]
    print(
        f"\n{len(pmb_events)} PMB events at the opera, {len(pairs)} matched, {len(unmatched)} not"
    )
    print(Counter(how for how, _ in work_match.values()))
    print(Counter(how for how, _ in person_match.values()))
    print(
        "places without PMB id:",
        Counter(r["place_name"] for r in event_new if not r["place_pmb_id"]),
    )


if __name__ == "__main__":
    main()
