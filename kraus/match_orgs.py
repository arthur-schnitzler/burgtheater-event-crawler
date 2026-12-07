"""Find the PMB ids of the organizers and donation recipients in listorg.xml.

Writes kraus/data/orgs.csv: every institution linked from a reading that is not
a venue (those are in venues.csv) or in SKIP. An institution matches the PMB
organisation with its idno (#kraus_institution_<institution id>), one set by
hand in PMB_IDS, else one with the same name or name variant: one from Karl
Kraus: Rechtsakten (legalkraus) wins, then one in the city of its readings.
Similar names are listed as candidates to check by hand. An empty pmb_id means:
not in the PMB.

Also writes the import files: import-orgs.csv (add the idno to the
institutions in the PMB) and new-orgs.csv (create the others, see NEW_ORGS).

Run kraus/parse.py and kraus/match_places.py first.

    uv run kraus/match_orgs.py
"""

import csv
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from match_places import DATA_DIR, LISTPLACE, TEI, XML_ID, compact, km  # noqa: E402

LISTORG = LISTPLACE.parent / "listorg.xml"
SIMILAR = 0.8
MAX_KM = 25
# idno of an institution of this project in the PMB: ...#kraus_<role>_<institution id>
KRAUS_IDNO = re.compile(r"#kraus_[a-z_]+?_(\d+)$")
# PMB id set by hand: institution id -> PMB id.
PMB_IDS = {
    "20562": "37289",  # Allgemeines österr. israel. Taubstummeninstitut
    "20538": "36935",  # Blinden-Erziehungs-Institut Wien
    "20495": "37577",  # Fonds für die Befreiung von Kriegsgefangenen
    "19229": "37190",  # Kinderschutz- und Rettungsgesellschaft Wien
    "20550": "29450",  # Niederösterreichischer Landesverein für Jugend- und Kriegshinterbliebenenfürsorge
    "19135": "36889",  # Akademischer Verband für Literatur und Musik in Wien
    "20668": "36913",  # Wolff & Sachs (Konzertdirektion)
    "20627": "37531",  # Die Rote Hilfe (Wien)
    "19132": "341972",  # Österreichische Gesellschaft vom Roten Kreuz
    "19146": "46259",  # Neue akademische Vereinigung, Brünn
    "20492": "40063",  # Bund für Mutterschutz, Wien
    "20579": "333937",  # Verein Settlement (Ottakring)
}
# Not an institution: not matched, not created.
SKIP = {
    "20499",  # Anonym
    "20662",  # Steuerbehörde (anstelle von Spenden)
}
# Every other institution without a PMB id is to be created in the PMB:
# institution id -> (PMB type, PMB id of its place). Groups of people get no
# type, as in Karl Kraus: Rechtsakten.
NEW_ORGS = {
    "20696": ("Hilfsorganisation", "148064"),  # Arbeiterfürsorge in Bodenbach
    "20497": ("", ""),  # Arme des Erzgebirges
    "20697": ("Fonds", "148064"),  # Bildungsfonds ... Bodenbach
    "20552": ("Fonds", "50"),  # Ehrengabe an Frau Stephanie Nestroy
    "20472": ("Hilfsorganisation", "50"),  # Kinderausspeisung
    "20523": ("Kinderbetreuungseinrichtung", "50"),  # Kinderheim am Wilhelminenberg
    "20647": ("Hilfsorganisation", "50"),  # Kinderhilfswerk der Roten Hilfe
    "20572": ("Hilfsorganisation", "50"),  # Kinderhilfswerk »Ferienheim«
    "20695": ("Hilfsorganisation", "652"),  # Kinderschutz und Jugendfürsorge, Prag
    "19296": ("Schule", "50"),  # Kleinkinderpflegeschule
    "19337": ("Hilfsorganisation", "168"),  # Kriegsblindenheim Berlin
    "20590": ("", "50"),  # Kriegsopfer im Rainer-Spital
    "20606": ("Schule", "625411"),  # Landerziehungsheim der »Bereitschaft« Obritzberg
    "20524": ("Hilfsorganisation", "50"),  # Landesverband Wien der Kriegsinvaliden ...
    "20629": ("", "50"),  # Mutter des 90. Todesopfers der Polizei
    "20498": ("Hilfsorganisation", "50"),  # Niederösterreichisches Jugendhilfswerk
    "20673": ("", "168"),  # Notleidende Schauspieler
    "20628": ("", "50"),  # Opfer des 15. Juli
    "20594": ("", "90785"),  # Opfer von Grünbach: Grünbach am Schneeberg
    "19870": ("Hilfsorganisation", "50"),  # Organisation heimgekehrter mittelloser Studenten
    "19225": ("Hilfsorganisation", "50"),  # Rekonvaleszenzhäuser
    "20515": ("Kinderbetreuungseinrichtung", "50"),  # Rossauer Kinderhort
    "20529": ("Hilfsorganisation", "652"),  # Russische Aktion des Prager Tagblatt
    "19228": ("", "50"),  # Saalbedienstete des Wiener Konzerthauses
    "20539": ("Fonds", "50"),  # Sammlung altpensionierte Landärzte
    "20540": ("Fonds", "50"),  # Sammlung für ehemalige n.-ö. Gemeindeärzte ...
    "20522": ("Hilfsorganisation", "50"),  # Schwarzes Kreuz
    "19231": ("Hilfsorganisation", "1223"),  # Schweizerisches Rotes Kreuz, Bern
    "20553": ("Wohltätigkeitsverein", "50"),  # Societas
    "20613": ("Krankenhaus", "50"),  # St. Anna Kinderspital
    "20528": ("Hilfsorganisation", "50"),  # Städtisches Asyl und Werkhaus
    "20557": ("Hilfsorganisation", "50"),  # Taubstummenblindenheim
    "20612": ("Hilfsorganisation", "652"),  # Tuberkulösenfürsorge, Prag
    "20580": ("Verein", "50"),  # Unterrichtsverband der Arbeitervereine
    "20471": ("Wohltätigkeitsverein", "50"),  # Verein Kriegspatenschaft
    "20563": ("Wohltätigkeitsverein", "50"),  # Volksspeisehallen »Einheit«
    "20589": ("Hilfsorganisation", "50"),  # Vereinigte Österreichische Krankenkassen-Hilfe
    "20530": ("Hilfsorganisation", "50"),  # Österreichische Künstlerhilfe ... Rußland
    "19873": ("Politische Vereinigung", "58"),  # Sozialdemokratische Bezirksorganisation Josefstadt
    "20712": ("Verein", "652"),  # Klub moderních filologů
    "9892": ("Konzertdirektion", "45258"),  # Konzert Bureau Emil Gutmann, München
    "19150": ("Konzertdirektion", "860"),  # Konzertdirektion Seelig, Graz
    "20644": ("Literarische Vereinigung", "915"),  # Literarische Gesellschaft Dortmund
    "20597": ("Verein", "182"),  # Société pour la propagation ..., Paris
    "20646": ("Bücherei", "37367"),  # Stadtbücherei Hagen
}
KRAUS_URI = "https://www.kraus-vorleser.wienbibliothek.at/der-vorleser#kraus_institution_"
DOMAIN = "kraus-als-vorleser"


def load_orgs() -> list[dict]:
    orgs = []
    for el in ET.parse(LISTORG).getroot().iter(f"{TEI}org"):
        names = [n.text.strip() for n in el.findall(f"{TEI}orgName") if n.text]
        if not names:
            continue
        kind = el.find(f"{TEI}desc[@type='entity_type']")
        places, coords = set(), []
        for loc in el.findall(f"{TEI}location[@type='located_in_place']"):
            name = loc.find(f"{TEI}placeName")
            if name is not None:
                places.add(name.get("key", "").removeprefix("place__"))
            geo = loc.find(f"{TEI}geo")
            if geo is not None and geo.text:
                try:
                    coords.append(tuple(float(x.replace(",", ".")) for x in geo.text.split()))
                except ValueError:
                    pass
        orgs.append(
            {
                "pmb_id": el.get(XML_ID).removeprefix("org__"),
                "name": names[0],
                "compact": {compact(n) for n in names} - {""},
                "type": kind.text if kind is not None else "",
                "places": places,
                "coords": coords,
                "idnos": len(el.findall(f"{TEI}idno")),
                # Karl Kraus: Rechtsakten has most organizers and recipients
                "legalkraus": el.find(f"{TEI}idno[@subtype='legalkraus']") is not None,
                "kraus": {
                    m.group(1)
                    for i in el.findall(f"{TEI}idno")
                    if (m := KRAUS_IDNO.search(i.text or ""))
                },
            }
        )
    return orgs


def city_coords() -> dict[str, tuple[str, tuple | None]]:
    """Site city name -> (PMB id, coords)."""
    coords = {}
    for el in ET.parse(LISTPLACE).getroot().iter(f"{TEI}place"):
        geo = el.find(f"{TEI}location[@type='coords']/{TEI}geo")
        if geo is not None and geo.text:
            try:
                coords[el.get(XML_ID).removeprefix("place__")] = tuple(
                    float(x.replace(",", ".")) for x in geo.text.split()
                )
            except ValueError:
                pass
    with open(DATA_DIR / "places.csv", encoding="utf-8") as handle:
        return {
            r["place"]: (r["pmb_id"], coords.get(r["pmb_id"]))
            for r in csv.DictReader(handle)
        }


def in_city(org: dict, city: tuple[str, tuple | None]) -> bool:
    pmb_id, coords = city
    return pmb_id in org["places"] or bool(
        coords and any(km(c, coords) <= MAX_KM for c in org["coords"])
    )


def describe(org: dict) -> str:
    mark = ", legalkraus" if org["legalkraus"] else ""
    return f"{org['pmb_id']} {org['name']} ({org['type'] or '?'}{mark})"


def main() -> None:
    def read(name: str) -> list[dict]:
        with open(DATA_DIR / name, encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    venues = {r["institution_id"] for r in read("venues.csv")}
    readings = {r["reading_id"]: r for r in read("readings.csv")}
    cities = defaultdict(Counter)
    for link in read("reading_institutions.csv"):
        cities[link["institution_id"]][readings[link["reading_id"]]["place"]] += 1

    orgs = load_orgs()
    by_id = {o["pmb_id"]: o for o in orgs}
    by_kraus = {vid: o for o in orgs for vid in o["kraus"]}
    known = city_coords()
    rows = []
    for inst in read("institutions.csv"):
        iid = inst["institution_id"]
        if iid in venues or iid not in cities or iid in SKIP:
            continue
        inst_cities = [known[c] for c in cities[iid] if c in known]
        target = compact(inst["name"])
        local = lambda o: any(in_city(o, c) for c in inst_cities)  # noqa: E731
        exact = [o for o in orgs if target in o["compact"]]
        exact.sort(key=lambda o: (not o["legalkraus"], not local(o), -o["idnos"]))
        scored = []
        for o in orgs:
            if o in exact:
                continue
            score = max(
                1.0
                if min(len(target), len(n)) >= 8 and (target in n or n in target)
                else SequenceMatcher(None, target, n).ratio()
                for n in o["compact"]
            )
            if score >= SIMILAR:
                scored.append((score, o))
        scored.sort(key=lambda x: (-x[0], not x[1]["legalkraus"], not local(x[1])))
        manual = PMB_IDS.get(iid)
        best = by_id[manual] if manual else by_kraus.get(iid)
        if not best and exact:
            best = exact[0]
        others = [o for o in exact if o is not best] + [
            o for _, o in scored if o is not best
        ]
        rows.append(
            {
                "institution_id": iid,
                "name": inst["name"],
                "type": inst["type"],
                "description": " ".join(inst["description"].split()),
                "cities": " | ".join(c for c, _ in cities[iid].most_common()),
                "readings": sum(cities[iid].values()),
                "pmb_id": best["pmb_id"] if best else "",
                "pmb_name": best["name"] if best else "",
                "pmb_type": best["type"] if best else "",
                "in_city": ("1" if local(best) else "0") if best else "",
                "legalkraus": ("1" if best["legalkraus"] else "0") if best else "",
                "candidates": " | ".join(describe(o) for o in others[:6]),
            }
        )
    rows.sort(key=lambda r: (r["type"], r["name"]))
    write_csv("orgs.csv", rows)

    # institutions in the PMB without the idno yet: add it
    write_csv(
        "import-orgs.csv",
        [
            {
                "pmb-nummer": r["pmb_id"],
                "id": f"kraus_institution_{r['institution_id']}",
                "name": r["name"],
                "uri": KRAUS_URI + r["institution_id"],
                "domain": DOMAIN,
            }
            for r in rows
            if r["pmb_id"] and r["institution_id"] not in by_kraus
        ],
    )

    missing = {r["institution_id"] for r in rows if not r["pmb_id"]}
    if unknown := set(NEW_ORGS) - missing:
        raise ValueError(f"NEW_ORGS: has a PMB id or is no institution: {sorted(unknown)}")
    if unknown := missing - set(NEW_ORGS):
        raise ValueError(f"NEW_ORGS: missing: {sorted(unknown)}")
    if unknown := {t for t, _ in NEW_ORGS.values()} - {o["type"] for o in orgs}:
        raise ValueError(f"NEW_ORGS: types not in listorg.xml: {unknown}")
    place_names = {r["pmb_id"]: r["pmb_name"] for r in read("places.csv")}
    place_names.update({"50": "Wien", "58": "VIII., Josefstadt", "90785": "Grünbach am Schneeberg", "1223": "Bern", "625411": "Obritzberg"})
    write_csv(
        "new-orgs.csv",
        [
            {
                "id": f"kraus_institution_{r['institution_id']}",
                "name": r["name"],
                "typ": NEW_ORGS[r["institution_id"]][0],
                "liegt_in_pmb": NEW_ORGS[r["institution_id"]][1],
                "liegt_in": place_names[NEW_ORGS[r["institution_id"]][1]]
                if NEW_ORGS[r["institution_id"]][1]
                else "",
                "uri": KRAUS_URI + r["institution_id"],
                "domain": DOMAIN,
            }
            for r in rows
            if not r["pmb_id"]
        ],
    )


def write_csv(name: str, rows: list[dict]) -> None:
    with open(DATA_DIR / name, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
