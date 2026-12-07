"""List the Burgtheater performances of 1850-1945 that are not yet in the PMB.

data/pmb_missing_events.csv     one row per performance without a PMB event
data/pmb_possible_duplicates.csv the same, but a hand-made PMB event may be the same
                                 performance (see below)

Reads the CSVs of make_work_csv.py (run that first) and listevent.xml. A performance
counts as in the PMB when an event in listevent.xml carries its Burgtheater id.
Events that someone entered by hand (without Burgtheater id) are not found that way;
if one lies on the same day and belongs to the same work, its id is given in
pmb_possible_event_ids and the performance goes to the second file.
"""

import csv
import glob
import json
import os
from collections import defaultdict

from lxml import etree

from utils import data as data_folder
from utils import event_folder

TEI = {"t": "http://www.tei-c.org/ns/1.0"}
SEP = " | "
# places in listplace.xml; the Burgtheater moved into the new building on 1888-10-14
OLD_BURGTHEATER, NEW_BURGTHEATER = "185621", "14"
LAST_DAY_OLD_BURGTHEATER = "1888-10-12"
PMB_PLACES = {
    "Akademietheater": "520",
    "Hofoperntheater": "407015",  # k.k. Hofoperntheater
    "Staatsoper": "15",
    "Schönbrunner Schlosstheater": "44649",
    "Stadt-Theater in Baden": "190818",
    "Theater an der Wien": "37",
    "Privates Theater in der Josefstadt": "40",  # Theater in der Josefstadt
    "Großer Konzerthaussaal": "240",  # Wiener Konzerthaus
    "Redoutensaal": "405823",  # Großer Redoutensaal [Hofburg]
    "Redoutensaal der Hofburg": "405823",
}


def pmb_place(location, date):
    if location == "Burgtheater":
        return OLD_BURGTHEATER if date <= LAST_DAY_OLD_BURGTHEATER else NEW_BURGTHEATER
    return PMB_PLACES.get(location, "")


NOT_PERFORMANCES = {"Probe", "Generalprobe", "Kostümprobe", "Feier"}

# PMB events without Burgtheater id: date -> [(pmb event id, pmb work id)]
manual_events = defaultdict(list)
for ev in etree.parse("listevent.xml").iterfind(".//t:event", TEI):
    if ev.find('t:idno[@subtype="burgtheater"]', TEI) is not None:
        continue
    kind = ev.find("t:eventName", TEI).get("n", "")
    if kind in NOT_PERFORMANCES:
        continue
    work = ev.find("t:listBibl/t:bibl/t:title", TEI)
    if work is None or not work.get("key"):
        continue
    pmb_id = ev.get("{http://www.w3.org/XML/1998/namespace}id").removeprefix("event__")
    manual_events[ev.get("when-iso", "")[:10]].append(
        (pmb_id, work.get("key").removeprefix("pmb"))
    )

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

with open(os.path.join(data_folder, "pmb_works.csv"), "r", encoding="utf-8") as fp:
    works = {r["work_id"]: r for r in csv.DictReader(fp)}

rows = []
with open(
    os.path.join(data_folder, "pmb_work_performances.csv"), "r", encoding="utf-8"
) as fp:
    for link in csv.DictReader(fp):
        if link["pmb_event_id"]:
            continue
        p = performances[link["burgtheater_event_id"]]
        work = works[link["work_id"]]
        possible = [
            e
            for e, w in manual_events.get(link["date"], [])
            if work["pmb_work_id"] and w == work["pmb_work_id"]
        ]
        rows.append(
            {
                "burgtheater_event_id": link["burgtheater_event_id"],
                "burgtheater_event_url": link["burgtheater_event_url"],
                "date": link["date"],
                "location": p["location"],
                "pmb_place_id": pmb_place(p["location"], link["date"]),
                "category": p["category"],
                "season": p["season"],
                "title": p["title"].strip(),
                "subtitle": p["subtitle"].strip(),
                "author_names": work["author_names"],
                "author_pmb_ids": work["author_pmb_ids"],
                "work_id": work["work_id"],
                "pmb_work_id": work["pmb_work_id"],
                "pmb_possible_event_ids": SEP.join(possible),
                "production_id": link["production_id"],
            }
        )

rows.sort(key=lambda r: (r["date"], r["location"], r["burgtheater_event_id"]))


def write(name, rows):
    path = os.path.join(data_folder, name)
    with open(path, "w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{path}: {len(rows)} rows")


unmapped = {r["location"] for r in rows if not r["pmb_place_id"]}
if unmapped:
    print("no PMB place for:", sorted(unmapped))
write("pmb_missing_events.csv", [r for r in rows if not r["pmb_possible_event_ids"]])
write("pmb_possible_duplicates.csv", [r for r in rows if r["pmb_possible_event_ids"]])
