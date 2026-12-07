"""Build the PMB import file for the readings of Karl Kraus.

One row per reading in kraus/data/readings.csv, all new to the PMB (no event
in listevent.xml has Kraus reading on one of these dates). Like the PMB's
other readings: type "Vorlesung", name "Vorlesung von Karl Kraus, 13.1.1910",
Kraus "hat mitwirkend", the works "ist Lesung von", the venue "veranstaltet in"
and the organizers "veranstaltet von". Several values in a field are
separated by "|".

PMB ids from kraus/data/venues.csv (venues), kraus/data/places.csv (the city
if the venue is unknown), kraus/data/orgs.csv (institutions already in the
PMB), the sheet with the institutions created in the PMB (NEW_ORGS_PMB, PMB
number in the first column) and kraus/data/reading_works.csv (only the works
with "sicher" = "ja").

Writes kraus/data/import-events.csv.

    uv run kraus/make_events.py
"""

import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from match_places import DATA_DIR, LISTPLACE  # noqa: E402

NEW_ORGS_PMB = LISTPLACE.parent / "PMB Import Kraus als Vorleser Institutionen - Tabellenblatt1.csv"
DOMAIN = "kraus-als-vorleser"
KRAUS = "11988"
EVENT_TYPE = "Vorlesung"
SEP = "|"
ORGANIZER, BENEFICIARY = "Veranstalter", "Spendenempfänger"


def read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def org_ids() -> dict[str, str]:
    """institution id -> PMB id, for the institutions and the venues."""
    ids = {r["institution_id"]: r["pmb_id"] for r in read(DATA_DIR / "orgs.csv") if r["pmb_id"]}
    for r in read(NEW_ORGS_PMB):
        pmb = (r.get("") or r.get("pmb-nummer") or "").strip()
        if pmb:
            ids[r["id"].removeprefix("kraus_institution_")] = pmb
    for r in read(DATA_DIR / "venues.csv"):
        ids.setdefault(r["institution_id"], r["pmb_id"])
    return ids


def main() -> None:
    readings = read(DATA_DIR / "readings.csv")
    ids = org_ids()
    venues = {r["institution_id"]: r for r in read(DATA_DIR / "venues.csv")}
    cities = {r["place"]: r for r in read(DATA_DIR / "places.csv")}

    roles = defaultdict(lambda: defaultdict(dict))  # reading -> role -> pmb -> name
    missing = set()
    for r in read(DATA_DIR / "reading_institutions.csv"):
        for role in (ORGANIZER, BENEFICIARY):
            if role not in r["type"]:
                continue
            if pmb := ids.get(r["institution_id"]):
                roles[r["reading_id"]][role][pmb] = r["name"]
            else:
                missing.add((r["institution_id"], r["name"]))

    works = defaultdict(dict)  # reading -> pmb -> title, in programme order
    for r in read(DATA_DIR / "reading_works.csv"):
        if r["sicher"]:
            works[r["reading_id"]].setdefault(r["pmb_id"], r["pmb_title"])

    rows = []
    for r in readings:
        y, m, d = r["date"].split("-")
        venue = venues.get(r["venue_ids"])
        if venue:
            place_id, place_name = venue["pmb_id"], venue["pmb_name"]
        else:  # venue unknown: the city
            place_id, place_name = cities[r["place"]]["pmb_id"], cities[r["place"]]["pmb_name"]
        org, ben = roles[r["reading_id"]][ORGANIZER], roles[r["reading_id"]][BENEFICIARY]
        work = works[r["reading_id"]]
        rows.append(
            {
                "id": f"kraus_vorlesung_{r['reading_id']}",
                "uri": r["url"],
                "domain": DOMAIN,
                "date": r["date"],
                "event_name": f"{EVENT_TYPE} von Karl Kraus, {int(d)}.{int(m)}.{y}",
                "event_type": EVENT_TYPE,
                "mitwirkend": KRAUS,
                "work": SEP.join(work),
                "work_title": SEP.join(re.sub(r"\s+", " ", t) for t in work.values()),
                "place_pmb_id": place_id,
                "place_name": place_name,
                "org_pmb_id": SEP.join(org),
                "org_name": SEP.join(org.values()),
                "beneficiary_pmb_id": SEP.join(ben),
                "beneficiary_name": SEP.join(ben.values()),
                "comment": "; ".join(filter(None, [r["title"], r["jubilee"], r["fackel"]])),
            }
        )

    for iid, name in sorted(missing):
        print(f"no PMB id: {iid} {name}")
    path = DATA_DIR / "import-events.csv"
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{path.name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
