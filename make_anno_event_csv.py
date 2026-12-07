"""PMB-Events (listevent.xml) -> ANNO-Theaterzettel (data/anno_theaterzettel.csv).

Zugeordnet werden nur Events, die im Burgtheater (Altes und Neues Haus) oder
in der Hofoper/Staatsoper stattfanden. Ausgenommen sind:

- Proben aller Art (Probe, Generalprobe, Kostümprobe, ...) -> kein Zettel
- nicht-öffentliche Anlässe (Private Lesung, Redoute, Maskenball)
- Akademietheater, Schönbrunn, Redoutensaal usw.: Diese Spielstätten hatten
  eigene Zettel. Die ANNO-Zettel (wtz, bth, ope) gelten nur für die Haupthäuser.

Seite: Standard ist die Seite des Hauses aus data/anno_theaterzettel.csv. Hat
der Zettel mehrere Seiten, wird der Werktitel des Events mit dem OCR-Text der
Seiten (data/anno_ocr_titles.json) abgeglichen. Steht der Titel nicht auf der
Standardseite, aber deutlich auf einer anderen, wird diese verlinkt (z. B.
Nachmittags- und Abendvorstellung auf getrennten Seiten).

URI: Damit jede URI eindeutig ist (mehrere Events auf einem Blatt), bekommt
sie ein Fragment aus Haus und Werktitel, z. B. ...&seite=1#burgtheater-paracelsus.
ANNO ignoriert das Fragment, der Link öffnet weiterhin die Seite. Bleibt eine
Kollision (meist Dubletten in PMB), wird -2, -3 ... angehängt.

Ausgabe:
  data/pmb_anno_theaterzettel.csv  (pmb-nummer, uri, domain)
  data/pmb_anno_seitenabgleich.csv (Protokoll des Titelabgleichs)
"""

import csv
import json
import os
import re
import unicodedata
from collections import Counter

from lxml import etree
from rapidfuzz import fuzz

NS = {"t": "http://www.tei-c.org/ns/1.0"}
LISTEVENT = "listevent.xml"
ANNO_CSV = "data/anno_theaterzettel.csv"
OCR_TITLES = "data/anno_ocr_titles.json"
OUT = "data/pmb_anno_theaterzettel.csv"
LOG = "data/pmb_anno_seitenabgleich.csv"
DOMAIN = "anno-theaterzettel"
ANNO = "https://anno.onb.ac.at/cgi-content/anno?aid={aid}&datum={datum}&seite={seite}"

VENUES = {
    "pmb14": "Burgtheater",
    "pmb185621": "Burgtheater",  # Altes Burgtheater
    "pmb15": "Oper",
}
EXCLUDE_TYPES = {"Private Lesung", "Redoute", "Maskenball"}

MATCH = 85  # Titel gilt als auf der Seite gefunden
MARGIN = 10  # Vorsprung, den eine andere Seite vor der Standardseite braucht
MIN_LEN = 6  # kürzere Titel matchen zu leicht zufällig


def is_rehearsal(event_type):
    return "probe" in (event_type or "").lower()


def norm(s):
    s = s.replace("ſ", "s").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return " ".join(s.split())


def title_variants(ev):
    """Werktitel des Events in mehreren Varianten (Haupttitel, Klammertitel)."""
    raw = [t.text for t in ev.iterfind("t:listBibl/t:bibl/t:title", NS) if t.text]
    name = ev.findtext("t:eventName", namespaces=NS) or ""
    m = re.match(r"^\w+ von (.+), \d+\.\d+\.\d{4}$", name)
    if m:
        raw.append(m.group(1))
    out = set()
    for t in raw:
        parts = [t, re.sub(r"\(.*?\)", "", t)]
        parts += re.findall(r"\((.*?)\)", t)
        parts += [p.split(". ")[0] for p in list(parts)]
        out |= {norm(p) for p in parts}
    return {v for v in out if len(v) >= MIN_LEN}


def slug(s, maxlen=60):
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe")):
        s = s.replace(a, b)
    s = norm(s.replace("Ü", "Ue")).replace(" ", "-")
    if len(s) > maxlen:
        s = s[:maxlen].rsplit("-", 1)[0]
    return s


def fragment_title(ev):
    """Werktitel für das URI-Fragment (aus eventName, sonst erster bibl-Titel)."""
    name = ev.findtext("t:eventName", namespaces=NS) or ""
    m = re.match(r"^\w+ von (.+), \d+\.\d+\.\d{4}$", name)
    if m:
        return m.group(1)
    title = ev.findtext("t:listBibl/t:bibl/t:title", namespaces=NS)
    if title:
        return title
    return re.sub(r",? (am )?\d+\.\d+\.\d{4}$", "", name)


def score(variants, text):
    if not variants or not text:
        return 0
    return max(fuzz.partial_ratio(v, text) for v in variants)


def main():
    zettel = {}
    with open(ANNO_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            zettel[(row["datum"], row["haus"])] = row
    ocr = {}
    if os.path.exists(OCR_TITLES):
        with open(OCR_TITLES, encoding="utf-8") as f:
            ocr = {k: norm(v) for k, v in json.load(f).items()}

    doc = etree.parse(LISTEVENT)
    stats = Counter()
    rows, log = [], []
    for ev in doc.iterfind(".//t:event", NS):
        houses = {
            VENUES[p.get("key")]
            for p in ev.iterfind("t:listPlace//t:placeName", NS)
            if p.get("key") in VENUES
        }
        if not houses:
            continue
        stats["Burgtheater/Oper"] += 1
        event_type = ev.find("t:eventName", NS).get("n")
        if is_rehearsal(event_type):
            stats["ausgeschlossen: Probe"] += 1
            continue
        if event_type in EXCLUDE_TYPES:
            stats[f"ausgeschlossen: {event_type}"] += 1
            continue
        datum = ev.get("when-iso")
        if not datum:
            stats["ohne Datum"] += 1
            continue
        pmb = ev.findtext("t:idno[@subtype='pmb']", namespaces=NS)
        m = re.search(r"/entity/(\d+)", pmb or "")
        pmb_id = (
            m.group(1)
            if m
            else ev.get("{http://www.w3.org/XML/1998/namespace}id").removeprefix(
                "event__"
            )
        )
        found = [zettel[(datum, h)] for h in sorted(houses) if (datum, h) in zettel]
        if not found:
            stats["kein Zettel in ANNO"] += 1
            continue
        variants = None
        urls = set()
        for z in found:
            default, n = int(z["seite"]), int(z["seiten"])
            page = default
            if n > 1:
                if variants is None:
                    variants = title_variants(ev)
                scores = {
                    p: score(variants, ocr.get(f"{z['anno_id']}/{p}"))
                    for p in range(1, n + 1)
                    if f"{z['anno_id']}/{p}" in ocr
                }
                best = max(scores, key=lambda p: (scores[p], -p), default=default)
                s_def = scores.get(default, 0)
                if (
                    s_def < MATCH
                    and scores.get(best, 0) >= MATCH
                    and scores[best] - s_def >= MARGIN
                ):
                    page = best
                    stats["Seite per Titel-OCR geändert"] += 1
                log.append(
                    {
                        "pmb-nummer": pmb_id,
                        "anno_id": z["anno_id"],
                        "haus": z["haus"],
                        "titel": " | ".join(sorted(variants)),
                        "seite_standard": default,
                        "seite": page,
                        "scores": " ".join(f"{p}:{s:.0f}" for p, s in scores.items()),
                    }
                )
            url = ANNO.format(aid=z["aid"], datum=z["anno_id"][3:], seite=page)
            urls.add(f"{url}#{z['haus'].lower()}-{slug(fragment_title(ev))}")
        for url in sorted(urls):
            rows.append((int(pmb_id), url))
        stats["zugeordnet"] += 1

    # Jede URI eindeutig machen: Kollisionen (gleiches Blatt, Haus und Titel)
    # bekommen in PMB-Reihenfolge ein -2, -3 ...
    rows.sort()
    seen = Counter()
    for i, (pmb_id, url) in enumerate(rows):
        seen[url] += 1
        if seen[url] > 1:
            rows[i] = (pmb_id, f"{url}-{seen[url]}")
            stats["Fragment mit Zähler"] += 1
    assert len({u for _, u in rows}) == len(rows)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pmb-nummer", "uri", "domain"])
        for pmb_id, url in rows:
            w.writerow([pmb_id, url, DOMAIN])
    with open(LOG, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(log[0]) if log else ["pmb-nummer"])
        w.writeheader()
        w.writerows(log)

    for k, v in stats.most_common():
        print(f"{v:>7}  {k}")
    print(f"{len(rows):>7}  Zeilen -> {OUT}")


if __name__ == "__main__":
    main()
