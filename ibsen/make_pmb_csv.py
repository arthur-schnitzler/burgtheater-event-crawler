#!/usr/bin/env python
"""
Bereitet den PMB-Import der IbsenStage-Daten vor.

Ausgabe in ibsen/data/pmb/import/:
  persons_uri.csv    schon in der PMB, nur die IbsenStage-URI ergänzen
  persons_check.csv  möglicherweise in der PMB, von Hand entscheiden
  persons_new.csv    neu anzulegen
  (Entscheidungen von Hand: persons_decisions.csv aus pruefliste.html)
  places.csv         IbsenStage-Spielstätte -> PMB-Ort, mit URI
  works_uri.csv      IbsenStage-Werk -> PMB-Werk, URI ergänzen
  orgs.csv           IbsenStage-Organisationen (Ensembles) mit PMB-Kandidaten
  events_uri.csv     schon in der PMB: IbsenStage-URI ergänzen
  events_new.csv     neu anzulegende Aufführungen
  event_persons.csv  Besetzung: Person -> Aufführung (neu oder vorhanden),
                     ohne Verknüpfungen, die die PMB schon hat
  add-uris-to-pmb.csv  alle schon vorhandenen Entitäten (Personen, Werke, Orte,
                     Aufführungen), an die nur die IbsenStage-URI kommt

Eine IbsenStage-Produktion hat mehrere Termine (Premiere, Letztdatum, Daten aus
dem Freitext); jeder Termin ist eine PMB-Aufführung. Die URI ist die Event-Seite
plus '#pmb<id>' (schon in der PMB) oder '#<Datum>' (neu). Neue Aufführungen
heißen performance_id 'is<event>_<Datum>'; Personen ohne PMB-Nummer werden über
ihre IbsenStage-Nummer angegeben. Die Besetzung einer Produktion wird mit jedem
ihrer Termine verknüpft. Veranstalter (org_pmb_id) ist die Institution, die die
PMB bei Aufführungen an diesem Ort am häufigsten als 'veranstaltet von' führt.

Personenabgleich, absteigend nach Sicherheit:
  event      die PMB-Person ist mit einer PMB-Aufführung derselben Produktion
             verknüpft und hat denselben Nachnamen
  name+beruf genau ein Kandidat mit gleichem Nach- und Vornamen, einem
             Theaterberuf und Lebensdaten, die zur Zeit des Auftritts passen
  name       gleicher Nach- und Vorname, sonst nichts -> Prüfliste

Braucht ibsen/data/ (ibsenstage.py, abgleich_pmb.py) und listperson.xml,
listevent.xml, listorg.xml im Hauptordner.
"""

import csv
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
ROOT = HERE.parent
DATA = HERE / "data"
OUT = DATA / "pmb" / "import"
sys.path.insert(0, str(ROOT / "oper"))
from make_pmb_csv import name_tokens, split_full_name, surname_key, year  # noqa: E402

T = "{http://www.tei-c.org/ns/1.0}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
BASE = "https://ibsenstage.hf.uio.no/pages"
SEP = " | "

# IbsenStage-Events, die nicht importiert werden
IGNORE_EVENTS = {
    "100653",  # Gespenster 1918, Ort nur "Austria"
}

# IbsenStage-Person -> PMB-Nummer oder 'neu', von Hand festgelegt
PERSON_OVERRIDES = {
    "426902": "11798",  # Henrik Ibsen
    "437720": "neu",  # Schiff [I], Kinderdarsteller (Ivar), Volkstheater 1894
    "437721": "neu",  # Schiff [II], Kinderdarsteller (Bob), Volkstheater 1894
    "491906": "630995",  # Bruno Schönfeld (IbsenStage "Brune Schoenfeld")
}

# IbsenStage-Einträge, die keine Person sind
IGNORE_CONTRIBUTORS = {
    "444136",  # "Nach der Übersetzung der großen Gesamt-Ausgabe (1898-1904)"
}
# verdrehte Namen in IbsenStage: richtiger Sortiername "Nachname, Vorname"
NAME_FIXES = {
    "437720": "Schiff [I], ",  # IbsenStage "I, Schiff"
    "437721": "Schiff [II], ",  # IbsenStage "II, Schiff"
    "450176": "De Bosis, ",  # IbsenStage "Bosis, De, -"
    "491906": "Schoenfeld, Bruno",  # IbsenStage "Brune"
}

# Dubletten in IbsenStage: zweiter Eintrag -> Eintrag, unter dem die Person
# geführt wird (dessen URI kommt in other_uris)
SAME_PERSON = {
    "479272": "445843",  # Großmann, Fritz -> Grossmann, Fritz
    "443259": "442149",  # Herrmann, Paul (Graz 1907) -> Herrmann, Paul (Linz 1903)
}

FUNCTIONS = {
    "Actor": "Schauspieler", "Director": "Regisseur", "Designer": "Bühnenbildner",
    "Costume Designer": "Kostümbildner", "Composer": "Komponist",
    "Musical Director": "Musikalischer Leiter", "Conductor": "Dirigent",
    "Translator": "Übersetzer", "Adapter": "Bearbeiter",
}  # fmt: skip
# nicht mit der Aufführung verknüpft (über das Werk)
WORK_FUNCTIONS = {"Playwright", "Author"}
# Gastspiel eines Ensembles (fremde Produktion) bzw. Gastrolle eines Stars in
# einer Produktion des Hauses
ENSEMBLE_GUEST = re.compile(
    r"guest performance (?:by|of) (?:a |an |the )?(?:company|ensemble)|"
    r"\btour\b|touring|tour production",
    re.I,
)
STAR_GUEST = re.compile(r"guest perform|gastspiel", re.I)

THEATER_OCCUPATIONS = re.compile(
    r"Schauspieler|Regisseur|Sänger|Theater|Bühne|Intendant|Direktor|Dramaturg|"
    r"Kostüm|Komponist|Kapellmeister|Dirigent|Tänzer|Übersetzer|Schriftsteller",
    re.I,
)

# IbsenStage-Spielstätte -> PMB-Ort; None = neu anzulegen. Spielstätten, deren
# PMB-Ort vom Datum abhängt, stehen in VENUE_BY_DATE.
VENUE_PLACES = {
    "12211": ("37", "Theater an der Wien"),
    "12456": ("520", "Akademietheater"),
    "12472": ("118", "Carl-Theater"),
    "12489": ("630929", "Turnergasse 9 (Divadelní spolek Vlastenecká Omladina)"),
    "12808": ("630908", "Welser Stadttheater Hotel Greif"),
    "13060": ("40", "Theater in der Josefstadt"),
    "13112": ("630881", "Theater am Stadtpark Graz"),
    "13561": ("288828", "Landestheater Linz"),
    "13562": ("20", "Deutsches Volkstheater"),
    "13728": ("298", "Johann Strauß-Theater"),
    "13730": ("630883", "Redoutensäle Linz"),
    "13832": ("14", "Burgtheater"),
    "14031": ("77", "Raimund-Theater"),
    "14137": ("34399", "Neue Wiener Bühne"),
    "14141": ("280", "Volksbühne (Renaissancetheater), Neubau"),
    "14147": ("14", "Burgtheater"),
    "14343": ("195432", "Salzburger Landestheater"),
    "15770": ("630874", "Schauspielhaus Graz"),
    "15848": ("288777", "Opernhaus Graz (bis 1918 Stadttheater)"),
    "15864": ("630874", "Schauspielhaus Graz"),
    "15915": ("630878", "Tiroler Landestheater Innsbruck"),
    "16256": ("630874", "Schauspielhaus Graz"),
    "17600": ("630910", "k. k. Nationaltheater Salzburg"),
    "17603": ("630878", "Tiroler Landestheater Innsbruck"),
    "17777": ("630919", "Café Central [Bregenz]"),
    "18929": ("630874", "Schauspielhaus Graz"),
    "18951": ("60854", "Wiener Bürgertheater"),
    "20773": ("185621", "Altes Burgtheater"),
    "20806": ("630916", "Exl’s Kammerspiele"),
    "21438": ("288777", "Opernhaus Graz"),
    "21569": ("630923", "Vereinshaus [Dornbirn]"),
    "21576": ("630921", "Forstersaal"),
    "21577": ("630925", "Saalbau Feldkirch"),
    "21605": ("633", "Kammerspiele Wien"),
}
# Wiener Stadttheater: Seilerstätte bis zum Brand 1884 (später Ronacher),
# ab 1914 das Neue Wiener Stadttheater in der Laudongasse
# Stadttheater Klagenfurt: das alte Haus bis 21.9.1910, das neue ab 22.9.1910
VENUE_BY_DATE = {
    "13591": [("1884-05-16", "19", "Ronacher (Wiener Stadttheater, Seilerstätte)"),
              ("9999", "211373", "Neues Wiener Stadttheater, Josefstadt")],
    "12622": [("1910-09-21", "630889", "Stadttheater Klagenfurt, altes Haus"),
              ("9999", "630887", "Stadttheater Klagenfurt")],
}  # fmt: skip


# PMB-Ort -> Veranstalter-Institution, wo die PMB noch keine Aufführung dort
# hat oder Gastensembles überwiegen; sonst wird sie aus listevent.xml bestimmt
PLACE_ORGANISERS = {
    "298": ("288854", "Johann-Strauß-Theater"),
    "288828": ("288830", "Landestheater Linz"),
    "630883": ("630885", "Kleine Bühne Linz"),
    "630874": ("336028", "Schauspielhaus Graz"),
    "630878": ("630877", "Tiroler Landestheater Innsbruck"),
    "630887": ("630891", "Stadttheater Klagenfurt"),
    "630889": ("630891", "Stadttheater Klagenfurt"),
    "630916": ("630912", "Exl-Bühne"),
    "633": ("37179", "Kammerspiele Wien"),
    "280": ("339979", "Volksbühne (Wien)"),
}


# Spielstätte mit mehreren PMB-Orten: welcher Ort die URI bekommt
VENUE_URI_PLACE = {
    "12622": "630887",  # Stadttheater Klagenfurt: IbsenStage-Adresse Theaterplatz 4
    "13591": "19",  # Wiener Stadttheater: Seilerstätte (bis 1884)
}
DOMAIN = "ibsenstage"


def place_for(venueid, date):
    if venueid in VENUE_BY_DATE:
        for until, pmb, name in VENUE_BY_DATE[venueid]:
            if date <= until:
                return pmb, name
    return VENUE_PLACES[venueid]


def read_pmb_persons():
    persons = {}
    for _, p in ET.iterparse(ROOT / "listperson.xml"):
        if p.tag != T + "person":
            continue
        pmb_id = p.get(XML_ID).split("__")[1]
        main = p.find(T + "persName")
        surname = (main.findtext(T + "surname") or "").strip()
        forename = (main.findtext(T + "forename") or "").strip()
        names = {(surname, forename)}
        variants = {}
        for alt in p.findall(T + "persName[@type]"):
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
        birth = p.find(T + "birth/" + T + "date")
        death = p.find(T + "death/" + T + "date")
        persons[pmb_id] = {
            "label": f"{surname}, {forename}".strip(", "),
            "names": names,
            "birth": year(birth.get("when-iso")) if birth is not None else None,
            "death": year(death.get("when-iso")) if death is not None else None,
            "occupations": [o.text or "" for o in p.findall(T + "occupation")],
            "burgtheater": any(
                i.get("subtype") == "burgtheater" for i in p.findall(T + "idno")
            ),
            "sex": (p.find(T + "sex").get("value") if p.find(T + "sex") is not None
                    else ""),
            "forename": forename,
        }
        p.clear()
    return persons


def read_pmb_events(event_ids):
    """Personen und Namen der gesuchten PMB-Aufführungen; dazu je Ort die
    Institution, die die PMB dort am häufigsten als Veranstalter führt."""
    persons, names = {}, {}
    organisers = defaultdict(Counter)
    for _, el in ET.iterparse(ROOT / "listevent.xml"):
        if el.tag != T + "event":
            continue
        eid = "pmb" + el.get(XML_ID).split("__")[1]
        if eid in event_ids:
            persons[eid] = {
                p.get("key")[3:] for p in el.iter(T + "persName") if p.get("key")
            }
            names[eid] = (el.findtext(T + "eventName") or "").strip()
        places = [p.get("key")[3:] for p in el.iter(T + "placeName") if p.get("key")]
        for org in el.iter(T + "org"):
            o = org.find(T + "orgName")
            if org.get("role") == "veranstaltet von" and o is not None and places:
                organisers[places[0]][(o.get("key")[3:], o.text)] += 1
        el.clear()
    return persons, names, organisers


def organiser_for(place_name, counter):
    """Die häufigste Veranstalter-Institution am Ort, deren Name zum Ort passt
    (Gastensembles scheiden so aus); sonst keine."""
    words = set(name_tokens(place_name)) - {"theater", "wien", "wiener", "stadt"}
    for (key, name), _ in counter.most_common():
        if words & set(name_tokens(name or "")):
            return key, name
    return "", ""


def read_pmb_orgs():
    orgs = {}
    for _, el in ET.iterparse(ROOT / "listorg.xml"):
        if el.tag == T + "org" and el.get(XML_ID):
            orgs[el.get(XML_ID).split("__")[1]] = [
                (n.text or "").strip() for n in el.findall(T + "orgName")
            ]
            el.clear()
    return orgs


ORG_GENERIC = {
    "theater", "theatre", "teatro", "buhne", "buhnen", "ensemble", "compagnia",
    "company", "gastspiel", "das", "die", "der", "und", "mit", "aus", "unter",
    "leitung", "des", "direktors", "stadtische", "vereinigte", "deutsches", "neues",
    "tournee", "internationale", "di", "citta", "drammatica", "verein",
}  # fmt: skip


def match_orgs(event_orgs, pmb_orgs):
    """Kandidaten: gleicher Name (auch zusammengeschrieben), sonst gemeinsame
    unterscheidende Wörter (z. B. 'Duse', 'Lessing')."""
    rows = []
    norm = {k: [name_tokens(n) for n in v if n] for k, v in pmb_orgs.items()}
    joined = {k: {"".join(t) for t in v} for k, v in norm.items()}
    for (oid, name), g in event_orgs.groupby(["organisationid", "organisation"]):
        key = name_tokens(name)
        exact = sorted(
            (k for k in norm if key in norm[k] or "".join(key) in joined[k]), key=int
        )
        words = {t for t in key if len(t) > 3 and t not in ORG_GENERIC}
        scored = []
        for k, v in norm.items():
            if k in exact or not words:
                continue
            flat = set().union(*map(set, v)) if v else set()
            flat |= {w for j in joined[k] for w in words if w in j}
            hit = len(words & flat)
            if hit:
                scored.append((-hit, int(k)))
        loose = [str(k) for _, k in sorted(scored)[:5]]
        rows.append(
            {
                "ibsenstage_id": oid,
                "uri": f"{BASE}/organisation/{oid}",
                "name": name,
                "functions": SEP.join(sorted(set(g.function))),
                "events": g.eventid.nunique(),
                "pmb_same_name": SEP.join(f"{k}: {pmb_orgs[k][0]}" for k in exact),
                "pmb_candidates": SEP.join(f"{k}: {pmb_orgs[k][0]}" for k in loose),
            }
        )
    return pd.DataFrame(rows).sort_values("name")


def read_decisions():
    """persons_decisions.csv aus pruefliste.html: IbsenStage-Person ->
    (PMB-Nummer | 'neu' | 'später' | '', Notiz)."""
    path = OUT / "persons_decisions.csv"
    if not path.exists():
        return {}
    d = pd.read_csv(path, dtype=str).fillna("")
    return {r.ibsenstage_id: (r.decision.strip(), r.note) for r in d.itertuples()}


def names_of(c):
    """(Nachname, Vorname) aus IbsenStage: Sortiername und 'Other Names'."""
    names = {split_full_name(c["sortname"])}
    for alt in filter(None, (c.get("Other Names") or "").split(";")):
        names.add(split_full_name(alt.strip()))
    return names


# IbsenStage setzt bei unbekanntem Vornamen oft eine Anrede ein
TITLES = {"mr", "mrs", "ms", "miss", "fr", "frl", "hr", "herr", "frau", "fraulein",
          "mme", "mlle", "sig", "sgra", "signora", "signor"}  # fmt: skip


# Anreden, die IbsenStage statt eines Vornamens setzt; 'M.' ist dort eine
# Initiale (M. Pelagatti spielt die Helene), kein 'Monsieur'
TITLE_GENDER = {
    "frl.": "female", "frk.": "female", "fr.": "female", "frau": "female",
    "mrs.": "female", "ms.": "female", "miss": "female", "mme.": "female",
    "mlle.": "female", "sgra.": "female", "signora": "female",
    "mr.": "male", "hr.": "male", "herr": "male", "sig.": "male", "signor": "male",
}  # fmt: skip
PMB_SEX = {"male": "male", "female": "female", "transgender": "other"}
# von Hand, wo keine andere Quelle greift (eindeutige Vornamen, die in der PMB
# zu selten vorkommen)
GENDER_OVERRIDES = {
    "446793": "female",  # Sonja Ambach
    "443408": "female",  # Helmine Fick
    "460974": "female",  # Ila Gerold
    "444024": "female",  # Bella Gerzhofer
    "460704": "female",  # Herma Hart
    "445056": "male",  # Ingo Krauß
    "460705": "female",  # Lia Lussin
    "515924": "female",  # Fanni Mannjung
    "503847": "female",  # Lia Meinrad
    "515920": "female",  # Adeline Nicoletti
    "460620": "female",  # Lottie Rothe
    "442741": "male",  # Rudi Stehle
    "445070": "male",  # Edi Wolf
    "440451": "female",  # Auguste Zinck
    "491993": "male",  # Friedl Haaß
}


def strip_title(forename):
    """'Frl. Anna' -> ('Anna', 'female'); '-' -> ''."""
    gender, kept = "", []
    for tok in forename.split():
        g = TITLE_GENDER.get(tok.lower())
        if g:
            gender = gender or g
        else:
            kept.append(tok)
    rest = " ".join(kept)
    return ("" if rest in ("-", "?") else rest), gender


def forename_genders(pmb):
    """Erster Vorname -> 'male'/'female', wenn er in der PMB bei mindestens
    drei Personen und zu 90 % bei einem Geschlecht vorkommt."""
    counts = defaultdict(Counter)
    for q in pmb.values():
        toks = name_tokens(q["forename"])
        if toks and q["sex"] in ("male", "female"):
            counts[toks[0]][q["sex"]] += 1
    out = {}
    for name, c in counts.items():
        sex, n = c.most_common(1)[0]
        if sum(c.values()) >= 3 and n / sum(c.values()) >= 0.9:
            out[name] = sex
    return out


ROLE_GENDER = [
    (re.compile(r"\b(Mrs|Miss|Madame|Mme|Frau|Fräulein|Fru|Frøken|Signora)\b", re.I), "female"),
    (re.compile(r"\b(Mr|Herr|Monsieur|Signor)\b", re.I), "male"),
]


def gender_of(pmb_id, title_gender, forename, characters, pmb, by_forename):
    if pmb_id and PMB_SEX.get(pmb.get(pmb_id, {}).get("sex", "")):
        return PMB_SEX[pmb[pmb_id]["sex"]], "PMB"
    if title_gender:
        return title_gender, "Anrede"
    toks = name_tokens(forename)
    if toks and toks[0] in by_forename:
        return by_forename[toks[0]], "Vorname"
    votes = Counter(
        g for ch in characters for rx, g in ROLE_GENDER if rx.search(ch or "")
    )
    if len(votes) == 1:
        return next(iter(votes)), "Rolle"
    return "", ""


def forename_relation(a, b):
    a = tuple(t for t in name_tokens(a) if t not in TITLES)
    b = tuple(t for t in name_tokens(b) if t not in TITLES)
    if not a or not b:
        return "missing"
    if a == b or a[0] == b[0]:
        return "same"
    if a[0][0] == b[0][0] and (len(a[0]) <= 2 or len(b[0]) <= 2):
        return "initial"
    return "different"


def plausible(candidate, years, functions):
    """Lebensdaten passen zur Zeit der Mitwirkung (nur für Bühnenpersonal)."""
    if functions <= {"Translator", "Adapter", "Author", "Playwright", "Composer"}:
        return True
    b, d = candidate["birth"], candidate["death"]
    if b and b > min(years) - 8:
        return False
    if d and d < max(years):
        return False
    return True


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    events = pd.read_csv(DATA / "events.csv", dtype=str).fillna("")
    ec = pd.read_csv(DATA / "event_contributors.csv", dtype=str).fillna("")
    info_file = DATA / "contributors.csv"
    info = (
        pd.read_csv(info_file, dtype=str).fillna("")
        if info_file.exists()
        else pd.DataFrame(columns=["contributorid"])
    )
    dates = pd.read_csv(DATA / "pmb" / "dates.csv", dtype=str).fillna("")
    works = pd.read_csv(DATA / "pmb" / "works.csv", dtype=str).fillna("")
    eorgs = pd.read_csv(DATA / "event_organisations.csv", dtype=str).fillna("")
    eorgs = eorgs[~eorgs.eventid.isin(IGNORE_EVENTS)]
    events = events[~events.eventid.isin(IGNORE_EVENTS)]
    ec = ec[~ec.eventid.isin(IGNORE_EVENTS)
            & ~ec.contributorid.isin(IGNORE_CONTRIBUTORS)].copy()
    for cid, sortname_fixed in NAME_FIXES.items():
        ec.loc[ec.contributorid == cid, "sortname"] = sortname_fixed
    merged_from = defaultdict(list)
    for dup, main_id in SAME_PERSON.items():
        merged_from[main_id].append(dup)
    sortname = dict(zip(ec.contributorid, ec.sortname))
    ec["contributorid"] = ec.contributorid.replace(SAME_PERSON)
    ec["sortname"] = ec.contributorid.map(sortname)
    dates = dates[~dates.eventid.isin(IGNORE_EVENTS)]

    # Orte
    rows = []
    for (vid, venue), g in events.groupby(["venueid", "venue"]):
        for _, e in g.sort_values("first_date").iterrows():
            pmb, name = place_for(vid, e.first_date)
            rows.append(
                {
                    "venueid": vid,
                    "venue": venue,
                    "pmb_place_id": pmb or "",
                    "pmb_or_new_name": name,
                    "date": e.first_date,
                }
            )
    places = (
        pd.DataFrame(rows)
        .groupby(["venueid", "venue", "pmb_place_id", "pmb_or_new_name"])
        .date.agg(["min", "max", "size"])
        .reset_index()
        .rename(columns={"min": "first", "max": "last", "size": "events"})
    )
    places["uri"] = BASE + "/venue/" + places.venueid
    # eine Spielstätte mit mehreren PMB-Orten: URI nur einem Ort geben
    places["uri_unique"] = (
        ~places.venueid.duplicated(keep=False) & (places.pmb_place_id != "")
    ).astype(int)
    places.to_csv(OUT / "places.csv", index=False)

    # Werke
    w = works[works.pmb_work != ""].copy()
    w["pmb_work_id"] = w.pmb_work.str[3:]
    w[["pmb_work_id", "url", "ibsenstage_workid", "ibsenstage_title",
       "titles_in_events", "pmb_title", "events"]].rename(
        columns={"url": "uri"}).to_csv(OUT / "works_uri.csv", index=False)  # fmt: skip

    # welche Produktionen werden (teilweise) neu angelegt?
    to_import = set(dates[dates.status == "fehlt in PMB"].eventid)
    matched_events = dates[dates.status == "in PMB"].groupby("eventid").pmb_event.agg(set)

    pmb = read_pmb_persons()
    event_persons, pmb_event_names, organiser = read_pmb_events(
        set().union(*matched_events)
    )
    by_surname = defaultdict(set)
    for pid, cand in pmb.items():
        for s, _ in cand["names"]:
            if surname_key(s):
                by_surname[surname_key(s)].add(pid)

    info = info.set_index("contributorid")
    year_of = events.set_index("eventid").first_date.str[:4].astype(int)
    def describe(p):
        q = pmb[p]
        life = f"{q['birth'] or '?'}–{q['death'] or '?'}"
        occ = ", ".join(o.split("/")[0] for o in q["occupations"][:3])
        return f"{p}: {q['label']} ({life}{'; ' + occ if occ else ''})"

    decisions = read_decisions()
    by_forename = forename_genders(pmb)
    clean_name = {}
    out = {"uri": [], "check": [], "new": []}
    for cid, g in ec.groupby("contributorid"):
        first = g.iloc[0]
        c = {
            "sortname": first.sortname,
            **(info.loc[cid].to_dict() if cid in info.index else {}),
        }
        names = names_of(c)
        functions = set(g.function)
        years = [year_of[e] for e in g.eventid]
        evs = sorted(set(g.eventid), key=int)
        surname, forename = split_full_name(first.sortname)
        forename, title_gender = strip_title(forename)
        clean_name[cid] = f"{surname}, {forename}".strip(", ")
        base = {
            "ibsenstage_id": cid,
            "uri": f"{BASE}/contributor/{cid}",
            "other_uris": SEP.join(f"{BASE}/contributor/{d}" for d in merged_from[cid]),
            "surname": surname,
            "forename": forename,
            "other_names": c.get("Other Names", ""),
            "nationality": c.get("Nationality", ""),
            "viaf": c.get("VIAF", ""),
            "functions": SEP.join(sorted(functions)),
            "years": f"{min(years)}–{max(years)}" if min(years) != max(years)
            else str(min(years)),
            "events": len(evs),
            "venues": SEP.join(
                sorted(set(events.set_index("eventid").loc[evs].venue_merged))
            ),
            "needed_for_new_events": int(bool(set(evs) & to_import)),
        }

        if PERSON_OVERRIDES.get(cid) == "neu":
            out["new"].append(base)
            continue
        if cid in PERSON_OVERRIDES:
            p = PERSON_OVERRIDES[cid]
            # die Nummer kann neuer sein als der Export
            out["uri"].append({"pmb_id": p, **base,
                               "pmb_name": pmb.get(p, {}).get("label", ""),
                               "matched_by": "override"})  # fmt: skip
            continue
        # Entscheidungen aus der Prüfliste (pruefliste.html)
        choice, note = decisions.get(cid, ("", ""))
        if choice == "neu":
            out["new"].append({**base, "note": note})
            continue
        if choice.isdigit():
            label = pmb[choice]["label"] if choice in pmb else ""
            out["uri"].append({"pmb_id": choice, **base, "pmb_name": label,
                               "matched_by": "von Hand", "note": note})  # fmt: skip
            continue

        cands = set().union(*(by_surname.get(surname_key(s), set()) for s, _ in names))
        # 1. über verknüpfte PMB-Aufführungen derselben Produktion
        linked = set()
        for e in evs:
            for pe in matched_events.get(e, ()):
                linked |= event_persons.get(pe, set())
        via_event = [
            p for p in cands & linked
            if any(forename_relation(f, pf) != "different"
                   for _, f in names for _, pf in pmb[p]["names"])
        ]  # fmt: skip
        if len(via_event) == 1:
            p = via_event[0]
            out["uri"].append({"pmb_id": p, **base, "pmb_name": pmb[p]["label"],
                               "matched_by": "event"})  # fmt: skip
            continue

        same = sorted(
            (p for p in cands
             if any(surname_key(s) == surname_key(ps)
                    and forename_relation(f, pf) == "same"
                    for s, f in names for ps, pf in pmb[p]["names"])),
            key=int,
        )  # fmt: skip
        ok = [p for p in same if plausible(pmb[p], years, functions)]
        theatre = [
            p for p in ok
            if any(THEATER_OCCUPATIONS.search(o) for o in pmb[p]["occupations"])
            or pmb[p]["burgtheater"]
        ]  # fmt: skip
        if len(ok) == 1 and len(theatre) == 1:
            p = theatre[0]
            out["uri"].append({"pmb_id": p, **base, "pmb_name": pmb[p]["label"],
                               "matched_by": "name+beruf"})  # fmt: skip
            continue
        # PMB-Dubletten: alle passenden Kandidaten heißen gleich und haben einen
        # Theaterberuf -> im Zweifel die niedrigere PMB-Nummer
        if len(ok) > 1 and len(theatre) == len(ok) and len(
            {name_tokens(pmb[p]["label"]) for p in ok}
        ) == 1:
            p = ok[0]
            out["uri"].append({"pmb_id": p, **base, "pmb_name": pmb[p]["label"],
                               "matched_by": "name+beruf, Dubletten",
                               "other_candidates": SEP.join(ok[1:]),
                               "pmb_candidates": SEP.join(map(describe, ok))})  # fmt: skip
            continue
        # nur einer der passenden Kandidaten hat einen Theaterberuf
        if len(ok) > 1 and len(theatre) == 1:
            p = theatre[0]
            out["uri"].append({"pmb_id": p, **base, "pmb_name": pmb[p]["label"],
                               "matched_by": "name+beruf, weitere ohne Theaterberuf",
                               "other_candidates": SEP.join(
                                   q for q in ok if q != p),
                               "pmb_candidates": SEP.join(
                                   map(describe, [p] + [q for q in ok if q != p]))})  # fmt: skip
            continue

        # Kandidaten für die Prüfliste: gleicher Vorname, sonst gleiche Initiale
        # oder fehlender Vorname
        loose = sorted(
            (p for p in cands
             if any(surname_key(s) == surname_key(ps)
                    and forename_relation(f, pf) in ("initial", "missing")
                    for s, f in names for ps, pf in pmb[p]["names"])
             and plausible(pmb[p], years, functions)
             and (any(THEATER_OCCUPATIONS.search(o) for o in pmb[p]["occupations"])
                  or pmb[p]["burgtheater"])),
            key=int,
        )  # fmt: skip
        shown = (via_event or ok or same or loose)[:8]
        if shown:
            out["check"].append(
                {
                    **base,
                    "matched_by": "event (mehrere)" if via_event
                    else "name" if ok
                    else "name, Lebensdaten passen nicht" if same
                    else "nur Initiale/Nachname",
                    "pmb_candidates": SEP.join(describe(p) for p in shown),
                }
            )
        else:
            out["new"].append(base)

    # Geschlecht: PMB (bei zugeordneten Personen), Anrede, Vorname, Rollen
    characters = ec.groupby("contributorid").character.agg(list)
    for kind, rows in out.items():
        for r in rows:
            _, title_gender = strip_title(
                split_full_name(
                    ec[ec.contributorid == r["ibsenstage_id"]].sortname.iloc[0]
                )[1]
            )
            r["gender"], r["gender_source"] = gender_of(
                r.get("pmb_id", ""), title_gender, r["forename"],
                characters.get(r["ibsenstage_id"], []), pmb, by_forename,
            )  # fmt: skip
    # Rollen, die nur von Frauen bzw. nur von Männern gespielt wurden (nach den
    # Personen mit bekanntem Geschlecht), bestimmen das Geschlecht der übrigen
    role_key = lambda ch: " ".join(name_tokens(re.sub(r"\(.*?\)", "", ch)))  # noqa: E731
    by_role = defaultdict(Counter)
    rows = [r for v in out.values() for r in v]
    for r in rows:
        if r["gender"] in ("male", "female") and r["gender_source"] != "Rolle":
            for ch in characters.get(r["ibsenstage_id"], []):
                if role_key(ch):
                    by_role[role_key(ch)][r["gender"]] += 1
    for r in rows:
        if r["gender"]:
            continue
        votes = Counter()
        for ch in characters.get(r["ibsenstage_id"], []):
            c = by_role.get(role_key(ch))
            if c and len(c) == 1 and sum(c.values()) >= 2:
                votes[next(iter(c))] += 1
        if len(votes) == 1:
            r["gender"], r["gender_source"] = next(iter(votes)), "Rolle"
    for r in rows:
        if not r["gender"] and r["ibsenstage_id"] in GENDER_OVERRIDES:
            r["gender"] = GENDER_OVERRIDES[r["ibsenstage_id"]]
            r["gender_source"] = "von Hand"

    def write(kind, rows, first):
        # eine leere Liste (z. B. Prüfliste ganz abgearbeitet) behält ihre Spalten
        df = pd.DataFrame(rows, columns=None if rows else first + ["needed_for_new_events"])
        cols = first + [c for c in df.columns if c not in first]
        df[cols].sort_values(["surname", "forename"]).to_csv(
            OUT / f"persons_{kind}.csv", index=False, quoting=csv.QUOTE_MINIMAL
        )
        print(f"persons_{kind}.csv: {len(df)}, davon für neue Events "
              f"{df.needed_for_new_events.sum()}")  # fmt: skip

    write("uri", out["uri"], ["pmb_id", "ibsenstage_id", "uri", "surname", "forename",
                              "gender", "gender_source", "pmb_name", "matched_by"])  # fmt: skip
    write("check", out["check"], ["ibsenstage_id", "uri", "surname", "forename", "gender",
                                  "gender_source", "matched_by", "pmb_candidates"])  # fmt: skip
    write("new", out["new"], ["ibsenstage_id", "uri", "surname", "forename", "gender",
                              "gender_source"])  # fmt: skip

    # Organisationen
    pmb_orgs = read_pmb_orgs()
    orgs = match_orgs(eorgs, pmb_orgs)
    orgs.to_csv(OUT / "orgs.csv", index=False)
    print(f"orgs.csv: {len(orgs)}, davon mit gleichnamigem PMB-Eintrag "
          f"{(orgs.pmb_same_name != '').sum()}")  # fmt: skip
    companies = eorgs.groupby("eventid").apply(
        lambda g: SEP.join(f"{r.organisation} ({r.function})" for r in g.itertuples()),
        include_groups=False,
    )

    # Aufführungen
    ev = events.set_index("eventid")
    work_title = dict(zip(works.pmb_work, works.pmb_title))
    person_pmb = {r["ibsenstage_id"]: r["pmb_id"] for r in out["uri"]}
    person_state = {r["ibsenstage_id"]: k for k, rows in out.items() for r in rows}
    events_uri, events_new, links = [], [], []
    # Ist ein PMB-Event Termin zweier Produktionen (Letztdatum der einen =
    # Wiederaufnahme der anderen), gilt für die Besetzung die mit dem
    # genaueren Termin (nicht das Letztdatum)
    in_pmb = dates[dates.status == "in PMB"]
    cast_from = (
        in_pmb.assign(rank=(in_pmb.kind == "last_date").astype(int))
        .sort_values(["pmb_event", "rank"])
        .drop_duplicates("pmb_event")
        .set_index("pmb_event")
        .eventid
    )
    for _, d in dates.iterrows():
        e = ev.loc[d.eventid]
        reopening = "Reopening of a production" in e.further_information
        guest = bool(ENSEMBLE_GUEST.search(e.further_information)) or (
            e.nationality not in ("", "Austria")
        ) or "Touring Company" in companies.get(d.eventid, "")
        star = not guest and bool(STAR_GUEST.search(e.further_information))
        dmy = f"{int(d.date[8:])}.{int(d.date[5:7])}.{d.date[:4]}"
        if d.status == "in PMB":
            ref = d.pmb_event
            events_uri.append(
                {
                    "pmb_event_id": d.pmb_event[3:],
                    "uri": f"{BASE}/event/{d.eventid}#{d.pmb_event}",
                    "ibsenstage_eventid": d.eventid,
                    "date": d.date,
                    "date_kind": d.kind,
                    "ibsenstage_title": e.eventname,
                    "pmb_event_name": pmb_event_names.get(d.pmb_event, ""),
                    "pmb_work_id": d.pmb_work[3:],
                }
            )
        elif d.status == "fehlt in PMB":
            premiere = (
                "Wiederaufnahme" if reopening and d.kind == "first_date"
                else "Premiere" if d.kind == "first_date" and not guest
                else ""
            )  # fmt: skip
            place, place_name = place_for(e.venueid, d.date)
            org = PLACE_ORGANISERS.get(place) or organiser_for(
                place_name, organiser.get(place, Counter())
            )
            ref = f"is{d.eventid}_{d.date}"
            events_new.append(
                {
                    "performance_id": ref,
                    "uri": f"{BASE}/event/{d.eventid}#{d.date}",
                    "date": d.date,
                    "event_name": f"{'Premiere' if premiere == 'Premiere' else 'Aufführung'}"
                    f" von {e.eventname}, {dmy}",
                    "event_type": "Theaterpremiere" if premiere == "Premiere"
                    else "Theateraufführung",
                    "premiere": premiere,
                    "guest_performance": int(guest),
                    "guest_star": int(star),
                    "work_pmb_id": d.pmb_work[3:],
                    "work_title": work_title.get(d.pmb_work, ""),
                    "place_pmb_id": place,
                    "place_name": place_name,
                    "org_pmb_id": org[0],
                    "org_name": org[1] or "",
                    "companies": companies.get(d.eventid, ""),
                    "ibsenstage_eventid": d.eventid,
                    "date_kind": d.kind,
                    "language": e.language,
                    "comment": e.further_information,
                }
            )  # fmt: skip
        else:
            continue
        if d.status == "in PMB" and cast_from[ref] != d.eventid:
            continue
        existing = event_persons.get(ref, set())
        for c in ec[ec.eventid == d.eventid].itertuples():
            if c.function in WORK_FUNCTIONS:
                continue
            pid = person_pmb.get(c.contributorid, "")
            if pid and pid in existing:
                continue
            links.append(
                {
                    "event_ref": ref,
                    "event_is_new": int(d.status != "in PMB"),
                    "person_pmb_id": pid,
                    "person_ibsenstage_id": "" if pid else c.contributorid,
                    "person_status": person_state.get(c.contributorid, ""),
                    "person_name": clean_name.get(c.contributorid, c.sortname),
                    "relation": "hat mitwirkend",
                    "function": FUNCTIONS.get(c.function, c.function),
                    "character": c.character,
                    "date": d.date,
                    "event_title": e.eventname,
                }
            )

    # dieselbe PMB-Person zweimal an einer Aufführung (Dubletten in IbsenStage):
    # einmal verknüpfen, Rollen zusammenführen
    lk = pd.DataFrame(links)
    key = lk.person_pmb_id.where(lk.person_pmb_id != "", "is" + lk.person_ibsenstage_id)
    lk = lk.assign(_k=key).groupby(["event_ref", "_k"], sort=False, as_index=False).agg(
        {**{c: "first" for c in lk.columns if c not in ("character",)},
         "character": lambda x: " / ".join(dict.fromkeys(v for v in x if v))}
    )[list(pd.DataFrame(links).columns)]
    links = lk.to_dict("records")

    for name, rows in (("events_uri", events_uri), ("events_new", events_new),
                       ("event_persons", links)):  # fmt: skip
        pd.DataFrame(rows).to_csv(OUT / f"{name}.csv", index=False)
        print(f"{name}.csv: {len(rows)}")

    # nur URIs ergänzen: Personen, Werke, Orte, Aufführungen
    place_rows = places[places.pmb_place_id != ""]
    place_rows = place_rows[
        (place_rows.uri_unique == 1)
        | (place_rows.pmb_place_id == place_rows.venueid.map(VENUE_URI_PLACE))
    ]
    uris = pd.concat(
        [
            pd.DataFrame(out["uri"])[["pmb_id", "uri"]],
            w[["pmb_work_id", "url"]].set_axis(["pmb_id", "uri"], axis=1),
            place_rows[["pmb_place_id", "uri"]].set_axis(["pmb_id", "uri"], axis=1),
            pd.DataFrame(events_uri)[["pmb_event_id", "uri"]].set_axis(
                ["pmb_id", "uri"], axis=1
            ),
        ]
    ).drop_duplicates()
    assert not uris.uri.duplicated().any(), "eine URI für mehrere PMB-Entitäten"
    uris.set_axis(["pmb", "URI"], axis=1).assign(domain=DOMAIN).to_csv(
        OUT / "add-uris-to-pmb.csv", index=False
    )
    print(f"add-uris-to-pmb.csv: {len(uris)}")
    print("\nOrte:")
    print(places[["venueid", "pmb_place_id", "pmb_or_new_name", "events"]]
          .to_string(index=False))  # fmt: skip


if __name__ == "__main__":
    main()
