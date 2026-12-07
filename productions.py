"""Fetch the production of every performance that has no details yet.

A performance-detail response contains all performances of the same production
(`productions`), so one request covers many calendar entries.
"""

import glob
import json
import os

import requests
from tqdm import tqdm

from utils import data as data_folder
from utils import event_base_url, event_folder

production_folder = os.path.join(data_folder, "productions")
os.makedirs(production_folder, exist_ok=True)

with open(os.path.join(data_folder, "events.json"), "r", encoding="utf-8") as fp:
    calendar = json.load(fp)

covered = set()
for f in glob.glob(os.path.join(event_folder, "*.json")):
    with open(f, "r", encoding="utf-8") as fp:
        d = json.load(fp)
    covered.add(d["_id"])
    covered.update(p["_id"] for p in d["productions"])
for f in glob.glob(os.path.join(production_folder, "*.json")):
    with open(f, "r", encoding="utf-8") as fp:
        covered.update(p["_id"] for p in json.load(fp))

todo = sorted(i for i in calendar if i not in covered)
print(f"{len(todo)} performances without details")

bar = tqdm(total=len(todo))
for item_id in todo:
    if item_id in covered:
        bar.update(1)
        continue
    r = requests.get(f"{event_base_url}{item_id}", timeout=60)
    r.raise_for_status()
    d = r.json()
    performances = d["productions"] or [d]
    if item_id not in {p["_id"] for p in performances}:
        performances.append(d)
    save_path = os.path.join(production_folder, f"{item_id}.json")
    with open(save_path, "w", encoding="utf-8") as fp:
        json.dump(performances, fp, ensure_ascii=False, indent=2)
    covered.update(p["_id"] for p in performances)
    bar.update(1)
