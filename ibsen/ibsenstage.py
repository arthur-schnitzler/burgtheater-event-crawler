#!/usr/bin/env python
"""
Lädt alle Ibsen-Aufführungen in Österreich bis 1938 aus IbsenStage
(https://ibsenstage.hf.uio.no) und schreibt sie als CSV.

1. Suche über den AJAX-Endpunkt der Suchseite (Land Austria, 1850–1938)
2. Jede Event-Seite wird geladen (Cache in ibsen/html/) und geparst
3. Ausgabe:
   - ibsen/data/events.csv             eine Zeile pro Produktion
   - ibsen/data/event_contributors.csv Besetzung und Mitwirkende
   - ibsen/data/event_organisations.csv beteiligte Ensembles und Bühnen
   - ibsen/data/contributors.csv       Angaben der Personenseiten (Cache in
                                       ibsen/html/contributors/)

Die verschiedenen Einträge für das Burgtheater werden zusammengeführt und
mit der PMB verknüpft: bis einschließlich 1888-10-12 das alte Burgtheater
am Michaelerplatz (pmb185621), danach das neue Haus am Ring (pmb14).
"""

import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://ibsenstage.hf.uio.no"
COUNTRY_AUSTRIA = 13
YEAR_FROM, YEAR_TO = 1850, 1938

HERE = Path(__file__).parent
HTML_DIR = HERE / "html"
DATA_DIR = HERE / "data"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; BurgtheaterBot/1.0; "
        "+https://github.com/arthur-schnitzler)"
    )
}

# IbsenStage-Venue-IDs, die das Burgtheater bezeichnen
# (das Akademietheater, 12456, bleibt eine eigene Spielstätte)
BURGTHEATER_VENUES = {
    14147: "Burgtheater",
    13832: "K. K. Hofburgtheater",
    20773: "K. K. Hof-Burgtheater",
}
BURGTHEATER_ALT = "pmb185621"
BURGTHEATER_NEU = "pmb14"
LETZTER_TAG_ALT = "1888-10-12"


def search():
    data = {
        "workid": "",
        "event": "",
        "eventtime": f"{YEAR_FROM};{YEAR_TO}",
        "languageid": "",
        "primarygenreid": "",
        "secondarygenreid": "",
        "venue": "",
        "countryid": COUNTRY_AUSTRIA,
        "contributor": "",
        "functionid": "",
        "roleid": "",
        "organization": "",
        "other": "",
        "p": 1,
    }
    r = requests.post(
        f"{BASE}/pages/search/ajaxsearch",
        data=data,
        headers={**HEADERS, "X-Requested-With": "XMLHttpRequest"},
        timeout=60,
    )
    r.raise_for_status()
    result = r.json()
    hits = result["hits"]
    assert len(hits) == result["hitscount"], "mehr als eine Ergebnisseite"
    return hits


# Henrik Ibsen (pmb11798): die Seite ist zu groß, der Server bricht ab
SKIP_CONTRIBUTORS = {"426902"}
CONTRIBUTOR_SKIP_FIELDS = {"Events, Date", "Resources", "Add information"}


def fetch_contributor(cid):
    path = HTML_DIR / "contributors" / f"{cid}.html"
    if path.exists():
        return path.read_text(encoding="utf-8")
    for attempt in range(3):
        try:
            r = requests.get(
                f"{BASE}/pages/contributor/{cid}", headers=HEADERS, timeout=120
            )
            r.raise_for_status()
            break
        except requests.RequestException as err:
            print(f"  Person {cid}: {err}")
            time.sleep(5 * (attempt + 1))
    else:
        return None
    path.write_text(r.text, encoding="utf-8")
    time.sleep(0.5)
    return r.text


def parse_contributor(cid, html):
    soup = BeautifulSoup(html, "html.parser")
    row = {"contributorid": cid}
    for th in soup.select("th.record-label"):
        label = clean(th.get_text(" "))
        td = th.find_next_sibling("td")
        if td is None or label in CONTRIBUTOR_SKIP_FIELDS:
            continue
        if td.find("li"):
            value = "; ".join(clean(li.get_text(" ")) for li in td.find_all("li"))
        else:
            value = clean(td.get_text(" "))
        row[label] = value
    return row


def load_contributors(contributor_rows):
    (HTML_DIR / "contributors").mkdir(exist_ok=True)
    ids = sorted({c["contributorid"] for c in contributor_rows}, key=int)
    rows, failed = [], []
    for n, cid in enumerate(ids, 1):
        if cid in SKIP_CONTRIBUTORS:
            continue
        html = fetch_contributor(cid)
        if html is None:
            failed.append(cid)
            continue
        rows.append(parse_contributor(cid, html))
        if n % 100 == 0:
            print(f"  Personen {n}/{len(ids)}")
    fields = ["contributorid"]
    for r in rows:
        fields += [k for k in r if k not in fields]
    with open(DATA_DIR / "contributors.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} Personen, nicht geladen: {failed or 'keine'}")


def fetch_event(eventid):
    path = HTML_DIR / f"{eventid}.html"
    if path.exists():
        return path.read_text(encoding="utf-8")
    r = requests.get(f"{BASE}/pages/event/{eventid}", headers=HEADERS, timeout=60)
    r.raise_for_status()
    path.write_text(r.text, encoding="utf-8")
    time.sleep(0.5)
    return r.text


def parse_date(value):
    """'26th October 1876' -> '1876-10-26', 'October 1876' -> '1876-10', '1876'."""
    value = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", value.strip())
    for fmt, out in (("%d %B %Y", "%Y-%m-%d"), ("%B %Y", "%Y-%m"), ("%Y", "%Y")):
        try:
            return datetime.strptime(value, fmt).strftime(out)
        except ValueError:
            pass
    return value


def clean(text):
    return re.sub(r"\s+", " ", text).strip()


def parse_event(eventid, html):
    soup = BeautifulSoup(html, "html.parser")
    fields = {}
    contributors = []
    works = []
    organisations = []
    venueid = ""
    for tr in soup.select("table.record-table > tbody > tr"):
        th = tr.find("th", class_="record-label", recursive=False)
        td = tr.find("td", recursive=False)
        if th is None or td is None:
            continue
        label = clean(th.get_text())
        if label == "Event":
            fields["Event"] = clean(td.get_text())
        elif label == "Venue":
            a = td.find("a")
            venueid = a["href"].rsplit("/", 1)[-1] if a else ""
            fields["Venue"] = clean(td.get_text())
        elif label == "Organisations":
            for li in td.find_all("li"):
                a = li.find("a")
                if a is None:
                    continue
                organisations.append(
                    {
                        "eventid": eventid,
                        "organisationid": a["href"].rsplit("/", 1)[-1],
                        "organisation": clean(a.get_text()),
                        "function": clean(li.get_text()).rsplit(",", 1)[-1].strip(),
                    }
                )
        elif label == "Works":
            for a in td.find_all("a"):
                works.append((a["href"].rsplit("/", 1)[-1], clean(a.get_text())))
        elif label == "Contributors":
            for row in td.select("table tr"):
                cells = row.find_all("td")
                if len(cells) < 7:
                    continue
                contributors.append(
                    {
                        "eventid": eventid,
                        "contributorid": clean(cells[0].get_text()),
                        "sortname": clean(cells[1].get_text()),
                        "name": clean(cells[2].get_text()),
                        "functionid": clean(cells[3].get_text()),
                        "function": clean(cells[4].get_text()),
                        "character": clean(cells[5].get_text()),
                        "notes": clean(cells[6].get_text()),
                    }
                )
        elif td.find("li"):
            fields[label] = "; ".join(
                clean(li.get_text()) for li in td.find_all("li") if not li.find("li")
            )
        else:
            fields[label] = clean(td.get_text())
    return fields, venueid, works, contributors, organisations


def pmb_place(venueid, first_date):
    if int(venueid) not in BURGTHEATER_VENUES:
        return ""
    return BURGTHEATER_ALT if first_date <= LETZTER_TAG_ALT else BURGTHEATER_NEU


def main():
    HTML_DIR.mkdir(exist_ok=True)
    DATA_DIR.mkdir(exist_ok=True)

    hits = search()
    (DATA_DIR / "search.json").write_text(
        json.dumps(hits, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"{len(hits)} Treffer")

    events, all_contributors, all_organisations = [], [], []
    for n, hit in enumerate(sorted(hits, key=lambda h: h["first_date"]), 1):
        eventid = hit["eventid"]
        fields, venueid, works, contributors, organisations = parse_event(
            eventid, fetch_event(eventid)
        )
        first_date = parse_date(fields.get("First Date", "")) or hit["first_date"]
        last_date = parse_date(fields.get("Last Date", ""))
        further = fields.get("Further Information", "")
        m = re.search(r"(\d+)\s+Performances?", further, re.I)
        burg = int(venueid) in BURGTHEATER_VENUES
        events.append(
            {
                "eventid": eventid,
                "eventname": fields.get("Event", hit["eventname"]),
                "first_date": first_date,
                "last_date": last_date,
                "performances": m.group(1) if m else "",
                "workids": "; ".join(w[0] for w in works),
                "worktitles": "; ".join(w[1] for w in works),
                "venueid": venueid,
                "venue": fields.get("Venue", ""),
                "venue_merged": "Burgtheater" if burg else hit["venuename"].strip(),
                "pmb_place": pmb_place(venueid, first_date),
                "status": fields.get("Status", ""),
                "primary_genre": fields.get("Primary Genre", ""),
                "secondary_genre": fields.get("Secondary Genre", ""),
                "language": fields.get("Performance language", ""),
                "nationality": fields.get("Production Nationality", ""),
                "contributors": len(contributors),
                "further_information": further,
                "source": fields.get("Source", ""),
                "url": f"{BASE}/pages/event/{eventid}",
            }
        )
        all_contributors.extend(contributors)
        all_organisations.extend(organisations)
        if n % 50 == 0:
            print(f"  {n}/{len(hits)}")

    with open(DATA_DIR / "events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(events[0]))
        w.writeheader()
        w.writerows(events)
    with open(
        DATA_DIR / "event_contributors.csv", "w", newline="", encoding="utf-8"
    ) as f:
        w = csv.DictWriter(f, fieldnames=list(all_contributors[0]))
        w.writeheader()
        w.writerows(all_contributors)
    with open(
        DATA_DIR / "event_organisations.csv", "w", newline="", encoding="utf-8"
    ) as f:
        w = csv.DictWriter(f, fieldnames=list(all_organisations[0]))
        w.writeheader()
        w.writerows(all_organisations)
    print(f"{len(events)} Events, {len(all_contributors)} Mitwirkende")
    load_contributors(all_contributors)


if __name__ == "__main__":
    main()
