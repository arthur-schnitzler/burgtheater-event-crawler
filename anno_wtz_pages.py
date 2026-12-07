"""Welche Seite eines mehrseitigen wtz-Zettels gehört zu welchem Haus?

1850-1898 stehen Burgtheater und Hofoper meist gemeinsam auf einem Bogen
(Seite 1). An manchen Tagen (z. B. mit Nachmittagsvorstellung) gibt es aber
getrennte Bögen, deren Reihenfolge wechselt. Für alle mehrseitigen wtz-Tage
wird deshalb die Kopfzeile jeder Seite per OCR gelesen und nach
"Burgtheater" bzw. "Operntheater/Kärnthnerthor" gesucht.

Benötigt tesseract und die Modelle deu + deu_latf (Fraktur) in TESSDATA_DIR.

Ergebnis: data/anno_wtz_seiten.csv (anno_id, haus, seite, methode)
  methode = ocr       Haus auf dieser Seite erkannt
            fallback  Haus auf keiner Seite erkannt -> Seite 1 (gemeinsamer Bogen)
"""

import csv
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import requests

CACHE = "data/anno_cache.json"
OCR_CACHE = "data/anno_wtz_ocr.json"
OUT = "data/anno_wtz_seiten.csv"
TESSDATA_DIR = os.environ.get("TESSDATA_DIR", "")
HEADER = "https://iiif.onb.ac.at/images/ANNO/{id}/{page:08d}/pct:0,0,100,22/1600,/0/default.jpg"

PATTERNS = {
    "Burgtheater": re.compile(r"urg.?th|urs.?th|Burg|National.?th", re.IGNORECASE),
    "Oper": re.compile(r"per.?nt|pern.?th|rnth|thnerth|Oper", re.IGNORECASE),
}


def ocr(anno_id, page, url=HEADER):
    r = requests.get(url.format(id=anno_id, page=page), timeout=60)
    r.raise_for_status()
    with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
        f.write(r.content)
        f.flush()
        cmd = ["tesseract", f.name, "-", "-l", "deu+deu_latf"]
        if TESSDATA_DIR:
            cmd += ["--tessdata-dir", TESSDATA_DIR]
        out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return " ".join(out.stdout.split())


def main():
    with open(CACHE, encoding="utf-8") as f:
        pages = json.load(f)
    texts = {}
    if os.path.exists(OCR_CACHE):
        with open(OCR_CACHE, encoding="utf-8") as f:
            texts = json.load(f)

    def save():
        with open(OCR_CACHE, "w", encoding="utf-8") as f:
            json.dump(texts, f, ensure_ascii=False, indent=0, sort_keys=True)

    todo = [
        f"{anno_id}/{p}"
        for anno_id, n in sorted(pages.items())
        if anno_id.startswith("wtz") and n > 1
        for p in range(1, n + 1)
        if f"{anno_id}/{p}" not in texts
    ]
    print(f"{len(todo)} Seiten per OCR lesen", flush=True)

    def work(key):
        anno_id, p = key.split("/")
        return key, ocr(anno_id, int(p))

    with ThreadPoolExecutor(4) as ex:
        for n, (key, text) in enumerate(ex.map(work, todo), 1):
            texts[key] = text
            if n % 100 == 0:
                print(n, flush=True)
                save()
    save()

    rows = []
    for anno_id, n in sorted(pages.items()):
        if not anno_id.startswith("wtz") or n < 2:
            continue
        found = {
            p: {h for h, pat in PATTERNS.items() if pat.search(texts[f"{anno_id}/{p}"])}
            for p in range(1, n + 1)
        }
        # Vorgeheftete Ankündigungen/Umbesetzungszettel nennen oft ein Haus:
        # der gemeinsame Bogen (beide Häuser) hat daher Vorrang.
        combined = next((p for p, hs in found.items() if len(hs) == 2), None)
        any_house = next((p for p, hs in found.items() if hs), None)
        for house in PATTERNS:
            other = next(h for h in PATTERNS if h != house)
            page = next((p for p, hs in found.items() if house in hs), None)
            # Haus nicht erkannt (Zierschrift im Kopf ist oft unlesbar):
            # erste Seite mit Text, auf der das andere Haus nicht steht
            unnamed = next(
                (
                    p
                    for p, hs in found.items()
                    if other not in hs and len(texts[f"{anno_id}/{p}"]) >= 12
                ),
                None,
            )
            if combined:
                page, method = combined, "ocr-gemeinsam"
            elif page:
                method = "ocr"
            elif unnamed:
                page, method = unnamed, "ocr-ohne-hausname"
            elif any_house:
                # vermutlich gemeinsamer Bogen, eine Hälfte nicht gelesen
                page, method = any_house, "ocr-anderes-haus"
            else:
                page, method = 1, "fallback"
            rows.append(
                {"anno_id": anno_id, "haus": house, "seite": page, "methode": method}
            )
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["anno_id", "haus", "seite", "methode"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} Zeilen -> {OUT}")


if __name__ == "__main__":
    main()
