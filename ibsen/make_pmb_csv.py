#!/usr/bin/env python
"""
Bereitet den PMB-Import der IbsenStage-Daten vor: zuerst Personen und Orte.

Ausgabe in ibsen/data/pmb/import/:
  persons_uri.csv    schon in der PMB, nur die IbsenStage-URI ergänzen
  persons_check.csv  möglicherweise in der PMB, von Hand entscheiden
  persons_new.csv    neu anzulegen
  places.csv         IbsenStage-Spielstätte -> PMB-Ort (leer = neu anzulegen)

Personenabgleich, absteigend nach Sicherheit:
  event      die PMB-Person ist mit einer PMB-Aufführung derselben Produktion
             verknüpft und hat denselben Nachnamen
  name+beruf genau ein Kandidat mit gleichem Nach- und Vornamen, einem
             Theaterberuf und Lebensdaten, die zur Zeit des Auftritts passen
  name       gleicher Nach- und Vorname, sonst nichts -> Prüfliste

Braucht ibsen/data/ (ibsenstage.py, abgleich_pmb.py) und listperson.xml,
listevent.xml im Hauptordner.
"""

import csv
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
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

# IbsenStage-Person -> PMB, von Hand festgelegt
PERSON_OVERRIDES = {
    "426902": "11798",  # Henrik Ibsen
}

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
    "13728": ("298", "Johann Strauß-Theater (Dublette: pmb185928)"),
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
# Stadttheater Klagenfurt: das alte Haus bis 1907, das neue ab 22.9.1910;
# für Februar 1910 ist der Spielort unklar
VENUE_BY_DATE = {
    "13591": [("1884-05-16", "19", "Ronacher (Wiener Stadttheater, Seilerstätte)"),
              ("9999", "211373", "Neues Wiener Stadttheater, Josefstadt")],
    "12622": [("1907-12-31", "630889", "Stadttheater Klagenfurt [bis 1907]"),
              ("1910-09-21", None, "unklar: altes Stadttheater geschlossen, neues noch nicht eröffnet"),
              ("9999", "630887", "Stadttheater Klagenfurt")],
}  # fmt: skip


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
        }
        p.clear()
    return persons


def read_pmb_event_persons(event_ids):
    result = {}
    for _, el in ET.iterparse(ROOT / "listevent.xml"):
        if el.tag != T + "event":
            continue
        eid = "pmb" + el.get(XML_ID).split("__")[1]
        if eid in event_ids:
            result[eid] = {
                p.get("key")[3:] for p in el.iter(T + "persName") if p.get("key")
            }
        el.clear()
    return result


def names_of(c):
    """(Nachname, Vorname) aus IbsenStage: Sortiername und 'Other Names'."""
    names = {split_full_name(c["sortname"])}
    for alt in filter(None, (c.get("Other Names") or "").split(";")):
        names.add(split_full_name(alt.strip()))
    return names


# IbsenStage setzt bei unbekanntem Vornamen oft eine Anrede ein
TITLES = {"mr", "mrs", "ms", "miss", "fr", "frl", "hr", "herr", "frau", "fraulein",
          "mme", "mlle", "sig", "sgra", "signora", "signor"}  # fmt: skip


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
    events = events[~events.eventid.isin(IGNORE_EVENTS)]
    ec = ec[~ec.eventid.isin(IGNORE_EVENTS)]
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
    places.to_csv(OUT / "places.csv", index=False)

    # welche Produktionen werden (teilweise) neu angelegt?
    to_import = set(dates[dates.status == "fehlt in PMB"].eventid)
    matched_events = dates[dates.status == "in PMB"].groupby("eventid").pmb_event.agg(set)

    pmb = read_pmb_persons()
    event_persons = read_pmb_event_persons(set().union(*matched_events))
    by_surname = defaultdict(set)
    for pid, cand in pmb.items():
        for s, _ in cand["names"]:
            if surname_key(s):
                by_surname[surname_key(s)].add(pid)

    info = info.set_index("contributorid")
    year_of = events.set_index("eventid").first_date.str[:4].astype(int)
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
        base = {
            "ibsenstage_id": cid,
            "uri": f"{BASE}/contributor/{cid}",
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

        if cid in PERSON_OVERRIDES:
            p = PERSON_OVERRIDES[cid]
            out["uri"].append({"pmb_id": p, **base, "pmb_name": pmb[p]["label"],
                               "matched_by": "override"})  # fmt: skip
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
                               "other_candidates": SEP.join(ok[1:])})  # fmt: skip
            continue
        # nur einer der passenden Kandidaten hat einen Theaterberuf
        if len(ok) > 1 and len(theatre) == 1:
            p = theatre[0]
            out["uri"].append({"pmb_id": p, **base, "pmb_name": pmb[p]["label"],
                               "matched_by": "name+beruf, weitere ohne Theaterberuf",
                               "other_candidates": SEP.join(
                                   q for q in ok if q != p)})  # fmt: skip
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

            def describe(p):
                q = pmb[p]
                life = f"{q['birth'] or '?'}–{q['death'] or '?'}"
                occ = ", ".join(o.split("/")[0] for o in q["occupations"][:3])
                return f"{p}: {q['label']} ({life}{'; ' + occ if occ else ''})"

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

    def write(kind, rows, first):
        df = pd.DataFrame(rows)
        cols = first + [c for c in df.columns if c not in first]
        df[cols].sort_values(["surname", "forename"]).to_csv(
            OUT / f"persons_{kind}.csv", index=False, quoting=csv.QUOTE_MINIMAL
        )
        print(f"persons_{kind}.csv: {len(df)}, davon für neue Events "
              f"{df.needed_for_new_events.sum()}")  # fmt: skip

    write("uri", out["uri"], ["pmb_id", "ibsenstage_id", "uri", "surname", "forename",
                              "pmb_name", "matched_by"])  # fmt: skip
    write("check", out["check"], ["ibsenstage_id", "uri", "surname", "forename",
                                  "matched_by", "pmb_candidates"])  # fmt: skip
    write("new", out["new"], ["ibsenstage_id", "uri", "surname", "forename"])
    print("\nOrte:")
    print(places[["venueid", "pmb_place_id", "pmb_or_new_name", "events"]]
          .to_string(index=False))  # fmt: skip


if __name__ == "__main__":
    main()
