#!/usr/bin/env python
"""
Abgleich der IbsenStage-Daten (ibsen/data/) mit dem PMB-Export
(listevent.xml und listbibl.xml im Hauptordner, nicht in git).

Ausgabe in ibsen/data/pmb/:
  works.csv                 IbsenStage-Werke -> PMB-Werk (leer = anzulegen),
                            mit weiteren PMB-Einträgen desselben Werks
  dates.csv                 alle bekannten IbsenStage-Spieldaten (Premiere,
                            Letztdatum, Wiederaufnahmen, Daten aus dem Freitext)
                            und ob die PMB an diesem Tag eine Aufführung hat
  productions.csv           pro IbsenStage-Produktion: wie viele PMB-Aufführungen
                            in ihren Zeitraum fallen
  pmb_only.csv              PMB-Aufführungen ohne passenden IbsenStage-Termin
"""

import csv
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).parent
ROOT = HERE.parent
OUT = HERE / "data" / "pmb"

T = "{http://www.tei-c.org/ns/1.0}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
IBSEN = "person__11798"

# IbsenStage-Werk -> PMB-Werk, das in listevent.xml für Aufführungen verwendet
# wird (meist die deutsche Fassung); None = in der PMB nicht vorhanden
WORKS = {
    "8528": "pmb31395",  # A Doll's House – Nora oder ein Puppenheim
    "8529": "pmb630834",  # The Burial Mound – Das Hünengrab (Kjæmpehøien)
    "8532": "pmb164120",  # The Feast at Solhaug – Das Fest auf Solhaug
    "8534": "pmb164133",  # The Vikings at Helgeland – Nordische Heerfahrt
    "8535": "pmb32604",  # The Pretenders – Die Kronprätendenten
    "8536": "pmb335199",  # Brand
    "8537": "pmb77001",  # The League of Youth – Der Bund der Jugend
    "8538": "pmb29919",  # Love's Comedy – Komödie der Liebe
    "8539": "pmb31557",  # Peer Gynt
    "8540": "pmb195360",  # Pillars of Society – Die Stützen der Gesellschaft
    "8542": "pmb30027",  # Ghosts – Gespenster
    "8543": "pmb30445",  # An Enemy of the People – Ein Volksfeind
    "8544": "pmb29971",  # The Wild Duck – Die Wildente
    "8545": "pmb29955",  # Rosmersholm
    "8546": "pmb40061",  # The Lady from the Sea – Die Frau vom Meer
    "8547": "pmb29915",  # Hedda Gabler
    "8548": "pmb31157",  # The Master Builder – Baumeister Solness
    "8549": "pmb77003",  # Little Eyolf – Klein Eyolf
    "8551": "pmb257475",  # John Gabriel Borkman
    "8552": "pmb31403",  # When We Dead Awaken – Wenn wir Toten erwachen
}

# weitere PMB-Einträge für dasselbe Werk (Original, Dubletten)
OTHER_PMB = {
    "8528": ["pmb182278"],
    "8535": ["pmb182285"],
    "8536": ["pmb31889"],
    "8537": ["pmb164117"],
    "8538": ["pmb630588"],
    "8540": ["pmb77002"],
    "8542": ["pmb630582", "pmb164130"],
    "8543": ["pmb630579"],
    "8544": ["pmb190921"],
    "8546": ["pmb305947"],
    "8548": ["pmb182282"],
    "8551": ["pmb31489"],
}

# nach dem Export in der PMB angelegt: werden über die TEI-Schnittstelle
# geladen, solange sie in listbibl.xml / listevent.xml fehlen
NACHTRAG_WORKS = ["pmb630834"]  # Das Hünengrab
NACHTRAG_EVENTS = [
    "pmb630838",  # Das Hünengrab, Technikeraufführung, Volkstheater 24.2.1900
    "pmb630864",  # Die Stützen der Gesellschaft, Burgtheater 25.11.1894
    "pmb630868",  # Ein Puppenheim, Burgtheater 23.1.1936
]
PMB_TEI = "https://pmb.acdh.oeaw.ac.at/apis/tei/{kind}/{id}"

# geprüfte Abweichungen: (IbsenStage-Event, Datum) -> Befund
IBSENSTAGE_FEHLER = {
    ("79543", "1923-06-24"): "IbsenStage falsch, letzte Vorstellung 14.6.1923",
}
# geprüft: andere Veranstaltung am selben Tag, keine Dublette
VERSCHIEDEN = {
    ("79126", "1900-12-21"): "Gastspiel Agnes Sorma im Raimund-Theater; pmb182270 "
    "ist eine Vortragsübung der Schauspielschule des Konservatoriums",
}
# PMB-Aufführungen, die IbsenStage fehlen, aber geprüft und richtig sind
PMB_GEPRUEFT = {
    "pmb478720": "richtig, fehlt in IbsenStage (Gespenster, 7.6.1919)",
}

# IbsenStage-Venue -> PMB-Ort (nur Wien und die in der PMB vorkommenden Orte)
VENUES = {
    "12456": "pmb520",  # Akademietheater
    "12472": "pmb118",  # Carl-Theater
    "13562": "pmb20",  # Deutsches Volkstheater
    "13728": "pmb185928",  # Johann Strauss Theater
    "14137": "pmb34399",  # Neue Wiener Bühne
    "14031": "pmb77",  # Raimund-Theater
    "12211": "pmb37",  # Theater an der Wien
    "13060": "pmb40",  # Theater in der Josefstadt
    "14343": "pmb195432",  # Stadttheater Salzburg – Salzburger Landestheater
}

MONTHS = {
    m: i
    for i, m in enumerate(
        "january february march april may june july august september "
        "october november december".split(),
        1,
    )
}
TRIGGER = re.compile(
    r"(?:also |were )?performed(?: also)?(?: on)?\s+(?=\d)|performances? on\s+|"
    r"performances season [\d/]+:\s*|repeated on\s+",
    re.I,
)


def dates_from_text(text):
    """Spieldaten aus Sätzen wie 'Also performed on 23, 25 February and
    1 March 1878' oder 'Performances season 1890/1891: 23, 24 October,
    7 December 1890, 22 January 1891'."""
    found = []
    for m in TRIGGER.finditer(text):
        chunk = re.split(r"\.(?!\d)|Sources?:|/", text[m.end() :])[0]
        days, pending = [], []
        for tok in re.findall(r"\d{4}|\d{1,2}|[A-Za-z]+", chunk):
            low = tok.lower()
            if len(tok) == 4 and tok.isdigit():
                found += [f"{tok}-{mo:02d}-{d:02d}" for d, mo in pending]
                pending = []
            elif tok.isdigit():
                days.append(int(tok))
            elif low in MONTHS:
                pending += [(d, MONTHS[low]) for d in days]
                days = []
            elif low not in ("and", "on", "the", "also"):
                break
    # '3 Vorstellungen (25.11. u.2.12.36)'
    for m in re.finditer(r"Vorstellungen \(([^)]*)\)", text):
        parts = re.findall(r"(\d{1,2})\.(\d{1,2})\.(\d{2})?", m.group(1))
        year = next((y for *_, y in reversed(parts) if y), "")
        found += [f"19{year}-{int(mo):02d}-{int(d):02d}" for d, mo, _ in parts]
    return found


def fetch_tei(kind, pmb_id):
    """Einzelnes PMB-Objekt als TEI; die Schnittstelle liefert es ohne
    Namensraum, der wird hier ergänzt."""
    r = requests.get(PMB_TEI.format(kind=kind, id=pmb_id[3:]), timeout=60)
    r.raise_for_status()
    xml = re.sub(r"^\s*<(\w+)", rf'<\1 xmlns="{T[1:-1]}"', r.text, count=1)
    return ET.fromstring(xml)


def read_pmb_works():
    works = {}
    bibls = list(ET.parse(ROOT / "listbibl.xml").getroot().iter(T + "bibl"))
    known = {"pmb" + b.get(XML_ID).split("__")[1] for b in bibls if b.get(XML_ID)}
    bibls += [fetch_tei("work", k) for k in NACHTRAG_WORKS if k not in known]
    for b in bibls:
        if b.get(XML_ID) and any(a.get("key") == IBSEN for a in b.findall(T + "author")):
            works["pmb" + b.get(XML_ID).split("__")[1]] = b.findtext(T + "title").strip()
    return works


def pmb_events():
    seen = set()
    for _, el in ET.iterparse(ROOT / "listevent.xml"):
        if el.tag == T + "event":
            seen.add("pmb" + el.get(XML_ID).split("__")[1])
            yield el
    for k in NACHTRAG_EVENTS:
        if k not in seen:
            yield fetch_tei("event", k)


def read_pmb_events(ibsen_works):
    rows = []
    for el in pmb_events():
        keys = [t.get("key") for t in el.iter(T + "title") if t.get("key")]
        hit = [k for k in keys if k in ibsen_works]
        if hit:
            places = [p for p in el.iter(T + "placeName") if p.get("key")]
            rows.append(
                {
                    "pmb_event": "pmb" + el.get(XML_ID).split("__")[1],
                    "date": el.get("when-iso") or "",
                    "pmb_work": hit[0],
                    "pmb_place": places[0].get("key") if places else "",
                    "place_name": places[0].text if places else "",
                    "eventname": (el.findtext(T + "eventName") or "").strip(),
                    "persons": sum(1 for _ in el.iter(T + "persName")),
                }
            )
        el.clear()
    return pd.DataFrame(rows)


def write(df, name):
    df.to_csv(OUT / name, index=False, quoting=csv.QUOTE_MINIMAL)
    print(f"{name}: {len(df)}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    events = pd.read_csv(HERE / "data" / "events.csv", dtype=str).fillna("")
    pmb_works = read_pmb_works()
    pmb = read_pmb_events(pmb_works)

    # Werke
    rows = []
    for (wid, title), g in events.groupby(["workids", "worktitles"]):
        target = WORKS[wid]
        rows.append(
            {
                "ibsenstage_workid": wid,
                "ibsenstage_title": title,
                "titles_in_events": " | ".join(sorted(set(g.eventname))),
                "events": len(g),
                "pmb_work": target or "",
                "pmb_title": pmb_works.get(target, "") if target else "",
                "other_pmb_entries": "; ".join(
                    f"{k} ({pmb_works[k]})" for k in OTHER_PMB.get(wid, [])
                ),
                "pmb_events_with_this_work": int((pmb.pmb_work == target).sum())
                if target
                else 0,
                "url": f"https://ibsenstage.hf.uio.no/pages/work/{wid}",
            }
        )
    write(pd.DataFrame(rows).sort_values("events", ascending=False), "works.csv")

    # PMB-Ort und -Werk je IbsenStage-Event
    events["pmb_work"] = events.workids.map(WORKS).fillna("")
    events["pmb_place"] = [
        p or VENUES.get(v, "") for p, v in zip(events.pmb_place, events.venueid)
    ]

    # alle bekannten Spieldaten
    dates = []
    for _, e in events.iterrows():
        known = {e.first_date: "first_date"}
        if len(e.last_date) == 10:
            known.setdefault(e.last_date, "last_date")
        for d in dates_from_text(e.further_information):
            known.setdefault(d, "further_information")
        for d, kind in sorted(known.items()):
            dates.append({"eventid": e.eventid, "date": d, "kind": kind})
    dates = pd.DataFrame(dates).merge(
        events[["eventid", "eventname", "venue_merged", "pmb_place", "pmb_work"]],
        on="eventid",
    )

    by_work_date = defaultdict(list)
    for _, p in pmb.iterrows():
        by_work_date[(p.pmb_work, p.date)].append(p)
    matched = set()
    res = []
    for _, d in dates.iterrows():
        hits = by_work_date.get((d.pmb_work, d.date), [])
        same_place = [p for p in hits if p.pmb_place == d.pmb_place]
        best = (same_place or hits or [None])[0]
        if same_place:
            matched.add(best.pmb_event)
        res.append(
            {
                **d.to_dict(),
                "pmb_event": best.pmb_event if same_place else "",
                "pmb_event_place": best.place_name if same_place else "",
                "status": "in PMB"
                if same_place
                else IBSENSTAGE_FEHLER.get((d.eventid, d.date), "fehlt in PMB"),
                # Aufführung desselben Werks am selben Tag an einem anderen Ort:
                # eine andere Veranstaltung, kein Treffer
                "note": ""
                if same_place or not hits
                else VERSCHIEDEN.get(
                    (d.eventid, d.date),
                    "am selben Tag in der PMB an anderem Ort: "
                    + ", ".join(f"{p.pmb_event} ({p.place_name})" for p in hits),
                ),
            }
        )
    dates = pd.DataFrame(res)
    write(dates, "dates.csv")

    # Produktionen: PMB-Aufführungen im Zeitraum (bis zur nächsten Produktion
    # desselben Werks am selben Ort, Wiederaufnahmen zählen nicht als neue)
    child = set()
    for _, e in events.iterrows():
        if "Reopening of a production" in e.further_information:
            child.add(e.eventid)
    prods = []
    for (work, place), g in events[events.pmb_place != ""].groupby(
        ["pmb_work", "pmb_place"]
    ):
        g = g[~g.eventid.isin(child)].sort_values("first_date")
        starts = list(g.first_date) + ["9999"]
        for i, (_, e) in enumerate(g.iterrows()):
            sel = pmb[
                (pmb.pmb_work == work)
                & (pmb.pmb_place == place)
                & (pmb.date >= e.first_date)
                & (pmb.date < starts[i + 1])
            ]
            prods.append(
                {
                    "eventid": e.eventid,
                    "eventname": e.eventname,
                    "venue": e.venue_merged,
                    "pmb_place": place,
                    "first_date": e.first_date,
                    "last_date": e.last_date,
                    "ibsenstage_performances": e.performances,
                    "pmb_performances": len(sel),
                    "pmb_first": sel.date.min() if len(sel) else "",
                    "pmb_last": sel.date.max() if len(sel) else "",
                    "premiere_in_pmb": e.first_date in set(sel.date),
                }
            )
    write(pd.DataFrame(prods), "productions.csv")

    only = pmb[~pmb.pmb_event.isin(matched)].sort_values("date")
    only["note"] = only.pmb_event.map(PMB_GEPRUEFT).fillna("")
    write(only, "pmb_only.csv")

    # Zusammenfassung
    print()
    print(dates.groupby(["status"]).size().to_string())
    b = dates[dates.venue_merged == "Burgtheater"]
    print("\nBurgtheater:\n" + b.groupby(["kind", "status"]).size().to_string())
    print(
        f"\nPMB-Aufführungen gesamt {len(pmb)}, davon Burgtheater "
        f"{pmb.pmb_place.isin(['pmb14', 'pmb185621']).sum()}; "
        f"ohne IbsenStage-Termin {len(only)}"
    )


if __name__ == "__main__":
    main()
