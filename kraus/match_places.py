"""Find the PMB ids of the cities and venues of the readings in listplace.xml.

Writes kraus/data/places.csv (the cities, field "Orte" on the site) and
kraus/data/venues.csv (the halls). A city matches a settlement with the same
name or name variant; site names that the PMB has under another name are looked
up via CITY_NAMES. A venue matches the PMB place with its idno
(kraus_veranstaltungsort_<institution id>), else a PMB place with the same name
within MAX_KM of its city; similar names there are listed as candidates to
check by hand. An empty pmb_id means: not in the PMB.

Run kraus/parse.py first.

    uv run kraus/match_places.py
"""

import csv
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE / "data"
LISTPLACE = HERE.parent / "listplace.xml"
TEI = "{http://www.tei-c.org/ns/1.0}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
MAX_KM = 25
SIMILAR = 0.75
# idno of the venues created in the PMB for this project: ...#kraus_veranstaltungsort_<institution id>
KRAUS_IDNO = re.compile(r"kraus_veranstaltungsort_(\d+)$")
KRAUS_URI = "https://www.kraus-vorleser.wienbibliothek.at/der-vorleser#kraus_veranstaltungsort_"
DOMAIN = "kraus-als-vorleser"

# Site name -> further names to look for in the PMB.
CITY_NAMES = {
    "Agram": ["Zagreb"],
    "Aussig": ["Ústí nad Labem", "Aussig an der Elbe"],
    "Bielsko-Biała": ["Bielitz", "Bielsko", "Bielitz-Biala"],
    "Bodenbach": ["Podmokly", "Děčín"],  # Podmokly, part of Děčín since 1942
    "Brünn": ["Brno"],
    "Czernowitz": ["Chernivtsi", "Černivci", "Czerniowce", "Cernăuți"],
    "Gablonz": ["Jablonec nad Nisou", "Gablonz an der Neiße"],
    "Karlsbad": ["Karlovy Vary"],
    "Königsberg": ["Kaliningrad", "Königsberg in Preußen"],
    "Mährisch-Ostrau": ["Ostrava", "Mährisch Ostrau"],
    "Olmütz": ["Olomouc"],
    "Pilsen": ["Plzeň"],
    "Prag": ["Praha"],
    "Pressburg": ["Bratislava", "Preßburg", "Pozsony"],
    "Pula": ["Pola"],
    "Teplitz-Schönau": ["Teplice", "Teplitz"],
    "Triest": ["Trieste", "Trst"],
    "Troppau": ["Opava"],
    "Zürich": ["Zurich"],
}
# Venue name on the site -> its name in the PMB.
VENUE_NAMES = {
    "Festsaal des N.-Ö. Gewerbevereines": "Saal des Niederösterreichischen Gewerbevereins",
}
# PMB id set by hand: institution id -> PMB id.
PMB_IDS = {
    "20643": "407174",  # Weigl's Dreherpark, note: "Altdeutscher Saal" -> Weigl’s altdeutscher Festsaal
}
SETTLEMENT = re.compile(r"^P\.PPL|^A\.ADM|Besiedelter Ort|A\.BSO\)")


# Words in front of a hall's name that the PMB usually leaves out.
PREFIXES = re.compile(
    r"^(gro(ss|ß)er |kleiner |mittlerer )?(fest|lese|konzert|hör)?saal (des |der |im |zum )?"
)


def compact(name: str) -> str:
    return norm(name).replace(" ", "")


def cores(venue: str, city_names: list[str]) -> set[str]:
    """The venue name, without its city and without "Festsaal des" and the like."""
    name = norm(venue)
    for city in city_names:
        name = re.sub(rf"\b{re.escape(norm(city))}\b", "", name).strip()
    return {compact(venue), compact(name), compact(PREFIXES.sub("", name))} - {""}


def norm(name: str) -> str:
    name = unicodedata.normalize("NFC", name).lower().replace("ß", "ss")
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]", " ", name)).strip()


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(h))


def load_places() -> list[dict]:
    places = []
    for el in ET.parse(LISTPLACE).getroot().iter(f"{TEI}place"):
        names = [n.text.strip() for n in el.findall(f"{TEI}placeName") if n.text]
        if not names:
            continue
        kind = el.find(f"{TEI}desc[@type='entity_type']")
        geo = el.find(f"{TEI}location[@type='coords']/{TEI}geo")
        coords = None
        if geo is not None and geo.text:
            try:
                lat, lon = (float(x.replace(",", ".")) for x in geo.text.split())
                coords = (lat, lon)
            except ValueError:
                pass
        places.append(
            {
                "pmb_id": el.get(XML_ID).removeprefix("place__"),
                "name": names[0],
                "names": {norm(n) for n in names},
                "compact": {compact(n) for n in names},
                "in": {
                    n.get("key", "").removeprefix("place__")
                    for n in el.findall(
                        f"{TEI}location[@type='located_in_place']/{TEI}placeName"
                    )
                },
                "type": kind.text if kind is not None else "",
                "coords": coords,
                "idnos": len(el.findall(f"{TEI}idno")),
                "kraus": {
                    m.group(1)
                    for i in el.findall(f"{TEI}idno")
                    if (m := KRAUS_IDNO.search(i.text or ""))
                },
            }
        )
    return places


def describe(place: dict) -> str:
    return f"{place['pmb_id']} {place['name']} ({place['type'] or '?'})"


def match_cities(cities: Counter, places: list[dict]) -> tuple[list[dict], dict]:
    by_name = defaultdict(list)
    for place in places:
        if SETTLEMENT.search(place["type"]):
            for name in place["names"]:
                by_name[name].append(place)
    rows, found = [], {}
    for city, count in sorted(cities.items()):
        # the site's name before the other names, then the best documented entry
        candidates = []
        for name in [city, *CITY_NAMES.get(city, [])]:
            for place in sorted(by_name[norm(name)], key=lambda p: -p["idnos"]):
                if place not in candidates:
                    candidates.append(place)
        best = candidates[0] if candidates else None
        if best:
            found[city] = best
        rows.append(
            {
                "place": city,
                "readings": count,
                "pmb_id": best["pmb_id"] if best else "",
                "pmb_name": best["name"] if best else "",
                "pmb_type": best["type"] if best else "",
                "other_candidates": " | ".join(describe(p) for p in candidates[1:]),
            }
        )
    return rows, found


def match_venues(
    venues: dict[str, dict], cities: dict, places: list[dict]
) -> list[dict]:
    by_kraus = {vid: p for p in places for vid in p["kraus"]}
    by_id = {p["pmb_id"]: p for p in places}
    rows = []
    for venue in sorted(venues.values(), key=lambda v: (v["place"], v["name"])):
        city = cities.get(venue["place"])
        near = [
            p
            for p in places
            if city and p is not city
            and (
                city["pmb_id"] in p["in"]
                or (city["coords"] and p["coords"] and km(p["coords"], city["coords"]) <= MAX_KM)
            )
        ]  # fmt: skip
        city_names = [venue["place"], *CITY_NAMES.get(venue["place"], [])]
        if city:
            city_names.append(city["name"])
        targets = cores(VENUE_NAMES.get(venue["name"], venue["name"]), city_names)
        exact = [p for p in near if targets & p["compact"]]
        scored = []
        for p in near:
            if p in exact:
                continue
            score = max(
                1.0
                if len(t) >= 6
                and any(t in n or (len(n) >= 6 and n in t) for n in p["compact"])
                else SequenceMatcher(None, t, n).ratio()
                for t in targets
                for n in p["compact"]
            )
            if score >= SIMILAR:
                scored.append((score, p))
        scored.sort(key=lambda x: (-x[0], -x[1]["idnos"]))
        exact.sort(key=lambda p: -p["idnos"])
        # a PMB id set by hand wins, then a place with the venue's idno
        manual = PMB_IDS.get(venue["institution_id"])
        if linked := by_id[manual] if manual else by_kraus.get(venue["institution_id"]):
            exact = [linked] + [p for p in exact if p is not linked]
            scored = [(s, p) for s, p in scored if p is not linked]
        best = exact[0] if exact else None
        rows.append(
            {
                "institution_id": venue["institution_id"],
                "venue": venue["name"],
                "place": venue["place"],
                "readings": venue["readings"],
                "pmb_id": best["pmb_id"] if best else "",
                "pmb_name": best["name"] if best else "",
                "pmb_type": best["type"] if best else "",
                "candidates": " | ".join(
                    describe(p) for p in exact[1:] + [p for _, p in scored[:6]]
                ),
            }
        )
    return rows


def write_csv(name: str, rows: list[dict]) -> None:
    with open(DATA_DIR / name, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(
        f"{name}: {len(rows)} rows, {sum(1 for r in rows if not r.get('pmb_id', r.get('pmb-nummer')))} without pmb_id"
    )


def main() -> None:
    with open(DATA_DIR / "readings.csv", encoding="utf-8") as handle:
        readings = list(csv.DictReader(handle))
    cities = Counter(r["place"] for r in readings if r["place"])
    venues = {}
    for r in readings:
        if not r["venue_ids"]:
            continue
        for vid, name in zip(r["venue_ids"].split(" | "), r["venue"].split(" | ")):
            venue = venues.setdefault(
                vid,
                {
                    "institution_id": vid,
                    "name": name,
                    "place": r["place"],
                    "readings": 0,
                },
            )
            venue["readings"] += 1

    places = load_places()
    city_rows, found = match_cities(cities, places)
    write_csv("places.csv", city_rows)
    venue_rows = match_venues(venues, found, places)
    write_csv("venues.csv", venue_rows)
    # only venues whose PMB place does not carry the idno yet
    linked = {vid for p in places for vid in p["kraus"]}
    write_csv(
        "import-venues.csv",
        [
            {
                "pmb-nummer": r["pmb_id"],
                "id": f"kraus_veranstaltungsort_{r['institution_id']}",
                "name": r["venue"],
                "place": r["place"],
                "uri": KRAUS_URI + r["institution_id"],
                "domain": DOMAIN,
            }
            for r in venue_rows
            if r["institution_id"] not in linked
        ],
    )


if __name__ == "__main__":
    main()
