"""Konkordanz Datum -> Theaterzettel-Digitalisat in ANNO (ÖNB).

ANNO selbst (anno.onb.ac.at) ist durch eine Cloudflare-Prüfung geschützt.
Ob es für einen Tag einen Zettel gibt, wird deshalb über das frei zugängliche
IIIF-Image-API der ÖNB ermittelt:

    https://iiif.onb.ac.at/images/ANNO/{aid}{yyyymmdd}/{seite:08d}/info.json

200 = Seite vorhanden, 400 = nicht vorhanden.

Titel:
    wtz  Theaterzettel der beiden k.k. Hoftheater (Burgtheater + Hofoper), bis 1898
    bth  Burgtheater, ab 1899
    ope  Hofoper/Staatsoper, ab 1899

Ergebnis: data/anno_theaterzettel.csv (eine Zeile je Datum und Haus). Ein
gemeinsamer wtz-Zettel steht daher zweimal drin, einmal für jedes Haus, mit
demselben Link.
"""

import csv
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

import requests
from tqdm import tqdm

IIIF = "https://iiif.onb.ac.at/images/ANNO/{id}/{page:08d}/info.json"
ANNO = "https://anno.onb.ac.at/cgi-content/anno?aid={aid}&datum={datum}&seite={seite}"
# Seitenzuordnung für mehrseitige wtz-Zettel (aus anno_wtz_pages.py)
WTZ_PAGES = os.path.join("data", "anno_wtz_seiten.csv")
CACHE = os.path.join("data", "anno_cache.json")
OUT = os.path.join("data", "anno_theaterzettel.csv")

# Bereiche mit etwas Überlappung, um die Grenzen sicher zu erfassen
TITLES = {
    "wtz": (date(1850, 1, 1), date(1899, 12, 31)),
    "bth": (date(1897, 1, 1), date(1945, 12, 31)),
    "ope": (date(1897, 1, 1), date(1945, 12, 31)),
}
HOUSES = {
    "wtz": ["Burgtheater", "Oper"],
    "bth": ["Burgtheater"],
    "ope": ["Oper"],
}
WORKERS = int(os.environ.get("ANNO_WORKERS", "4"))
MAX_MINUTES = float(os.environ.get("MAX_MINUTES", "0"))  # 0 = unbegrenzt
CHUNK = 200
MAX_PAGES = 200

_local = threading.local()


def session():
    if not hasattr(_local, "s"):
        s = requests.Session()
        s.headers["User-Agent"] = "theaterzettel-konkordanz/0.1 (research)"
        _local.s = s
    return _local.s


def exists(anno_id, page):
    url = IIIF.format(id=anno_id, page=page)
    for attempt in range(5):
        try:
            r = session().get(url, timeout=30)
        except requests.RequestException:
            time.sleep(2**attempt)
            continue
        if r.status_code == 200:
            return True
        if r.status_code in (400, 404):
            return False
        time.sleep(2**attempt)
    raise RuntimeError(f"keine eindeutige Antwort für {url}")


def count_pages(anno_id):
    """0 = kein Zettel, sonst Anzahl der Seiten."""
    if not exists(anno_id, 1):
        return 0
    n = 1
    while n < MAX_PAGES and exists(anno_id, n + 1):
        n += 1
    return n


def days(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def main():
    cache = {}
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            cache = json.load(f)

    todo = [
        f"{aid}{d:%Y%m%d}"
        for aid, (start, end) in TITLES.items()
        for d in days(start, end)
        if f"{aid}{d:%Y%m%d}" not in cache
    ]
    print(f"{len(cache)} im Cache, {len(todo)} abzufragen", flush=True)

    def save():
        tmp = CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            # eine Zeile pro Eintrag -> kleine Git-Diffs
            json.dump(cache, f, sort_keys=True, indent=0)
        os.replace(tmp, CACHE)

    # Zeitbudget (z. B. für GitHub Actions, max. 6 h pro Job)
    deadline = time.monotonic() + MAX_MINUTES * 60 if MAX_MINUTES else None
    bar = tqdm(total=len(todo), mininterval=30)
    with ThreadPoolExecutor(WORKERS) as ex:
        for i in range(0, len(todo), CHUNK):
            if deadline and time.monotonic() > deadline:
                print("Zeitbudget erschöpft, Abbruch nach Block", flush=True)
                break
            chunk = todo[i : i + CHUNK]
            futures = {ex.submit(count_pages, a): a for a in chunk}
            for fut in as_completed(futures):
                cache[futures[fut]] = fut.result()
                bar.update()
            save()
    bar.close()
    save()

    remaining = sum(1 for a in todo if a not in cache)
    complete = remaining == 0
    print(f"noch offen: {remaining}", flush=True)
    if gh_out := os.environ.get("GITHUB_OUTPUT"):
        with open(gh_out, "a") as f:
            f.write(f"complete={'true' if complete else 'false'}\n")

    write_csv(cache)


def write_csv(cache):
    page_of = {}
    if os.path.exists(WTZ_PAGES):
        with open(WTZ_PAGES, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                page_of[(r["anno_id"], r["haus"])] = int(r["seite"])
    rows = []
    for anno_id, pages in cache.items():
        if not pages:
            continue
        aid, datum = anno_id[:3], anno_id[3:]
        for house in HOUSES[aid]:
            page = page_of.get((anno_id, house), 1)
            rows.append(
                {
                    "datum": f"{datum[:4]}-{datum[4:6]}-{datum[6:]}",
                    "haus": house,
                    "aid": aid,
                    "anno_id": anno_id,
                    "seiten": pages,
                    "seite": page,
                    "anno_url": ANNO.format(aid=aid, datum=datum, seite=page),
                    "iiif_image": IIIF.format(id=anno_id, page=page).removesuffix(
                        "info.json"
                    )
                    + "full/full/0/default.jpg",
                }
            )
    rows.sort(key=lambda r: (r["datum"], r["haus"]))
    fields = [
        "datum",
        "haus",
        "aid",
        "anno_id",
        "seiten",
        "seite",
        "anno_url",
        "iiif_image",
    ]
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} Zeilen -> {OUT}")


if __name__ == "__main__":
    main()
