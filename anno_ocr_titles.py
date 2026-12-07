"""OCR der oberen Seitenhälfte aller mehrseitigen ANNO-Theaterzettel.

Dient dazu, einzelne Events (über den Werktitel) der richtigen Seite
zuzuordnen, z. B. wenn Nachmittags- und Abendvorstellung auf getrennten
Seiten stehen. Der Abgleich passiert in make_anno_event_csv.py.

Benötigt tesseract mit deu + deu_latf (TESSDATA_DIR, siehe anno_wtz_pages.py).

Ergebnis: data/anno_ocr_titles.json  {"<anno_id>/<seite>": "<text>"}
"""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import requests

from anno_wtz_pages import ocr

CACHE = "data/anno_cache.json"
OUT = "data/anno_ocr_titles.json"
TOP_HALF = "https://iiif.onb.ac.at/images/ANNO/{id}/{page:08d}/pct:0,0,100,50/2000,/0/default.jpg"
MAX_PAGES = 10  # z. B. ope19300130 ist ein 36-seitiges Programmheft


def main(anno_ids=None):
    with open(CACHE, encoding="utf-8") as f:
        pages = json.load(f)
    texts = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            texts = json.load(f)

    def save():
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(texts, f, ensure_ascii=False, indent=0, sort_keys=True)

    ids = anno_ids or [a for a, n in pages.items() if n > 1]
    todo = [
        f"{a}/{p}"
        for a in sorted(ids)
        for p in range(1, min(pages[a], MAX_PAGES) + 1)
        if f"{a}/{p}" not in texts
    ]
    print(f"{len(todo)} Seiten per OCR lesen", flush=True)

    def work(key):
        anno_id, p = key.split("/")
        try:
            return key, ocr(anno_id, int(p), url=TOP_HALF)
        except (requests.RequestException, subprocess.CalledProcessError) as e:
            print(f"Fehler {key}: {e}", flush=True)
            return key, None

    with ThreadPoolExecutor(4) as ex:
        for n, (key, text) in enumerate(ex.map(work, todo), 1):
            if text is not None:
                texts[key] = text
            if n % 200 == 0:
                print(n, flush=True)
                save()
    save()


if __name__ == "__main__":
    main()
