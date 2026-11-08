"""Find PMB opera events in listevent.xml whose date is one or two days off the Spielplan.

An event at the Vienna opera house is matched to Spielplan works by title. If
the work was not played on the event's date but one or two days before or
after, the event is listed in oper/data/listevent_date_check.csv for checking
by hand. Run oper/parse.py first.

    uv run oper/check_listevent.py
"""

import csv
import difflib
import html
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE / "data"
LISTEVENT = HERE.parent / "listevent.xml"
OPERA_ORGS = {"pmb36689", "pmb36687"}  # K.K. Hof-Oper, Staatsoper
OPERA_PLACE = "pmb15"  # Oper
# Not part of the Spielplan; a rehearsal a day or two before a premiere would look misdated.
NOT_PERFORMANCES = {
    "Generalprobe", "Probe", "Konzert", "Orchesterkonzert", "Liederkonzert", "Redoute",
    "Maskenball",
}  # fmt: skip
FIRST_DAY, LAST_DAY = "1869-05-25", "1955-11-05"
MAX_OFFSET = 2
FUZZY_CUTOFF = 0.85
LEADING_ARTICLE = re.compile(
    r"^(der|die|das|des|ein|eine|le|la|les|l'|l’|il|lo|gli|el|los|las|the|un|una|une) ",
    re.I,
)


def normalise(title: str) -> str:
    """Lowercase letters and digits only: 'Josephs-Legende' and 'Josephslegende' agree."""
    title = unicodedata.normalize("NFKD", title.replace("ß", "ss")).lower()
    title = "".join(c for c in title if not unicodedata.combining(c))
    title = re.sub(r"\[.*?\]|\(.*?\)|,? op\. ?\d+.*$", " ", title)
    title = LEADING_ARTICLE.sub("", title.strip())
    return re.sub(r"[\W_]+", "", title)


def title_keys(title: str) -> set[str]:
    """The full title, the main title before a subtitle ('Elektra. Tragödie ...',
    'Coppelia oder Das Mädchen ...') and the part after a colon ('Der Ring des
    Nibelungen. Dritter Tag: Götterdämmerung'), and any title in brackets."""
    parts = [title, re.split(r"\. |: | – | - | ou | oder | ossia ", title)[0]]
    if ": " in title:
        parts.append(title.rsplit(": ", 1)[1])
    parts += re.findall(r"\(([^()]*)\)", title)  # 'Otello (Othello)'
    return {normalise(p) for p in parts} - {""}


def read_events() -> list[dict]:
    text = LISTEVENT.read_text(encoding="utf-8")
    events = []
    for raw in re.findall(r"<event .*?</event>", text, re.S):
        orgs = set(re.findall(r'<orgName[^>]*key="([^"]*)"', raw))
        places = set(re.findall(r'<placeName[^>]*key="([^"]*)"', raw))
        if not (orgs & OPERA_ORGS or OPERA_PLACE in places):
            continue
        name = re.search(r'<eventName n="([^"]*)">(.*?)</eventName>', raw, re.S)
        events.append(
            {
                "id": re.search(r'xml:id="event__(\d+)"', raw)[1],
                "date": re.search(r'when-iso="([^"]*)"', raw)[1],
                "type": html.unescape(html.unescape(name[1])),
                "name": html.unescape(name[2]).strip(),
                "works": [
                    (key, html.unescape(title).strip())
                    for key, title in re.findall(
                        r'<title key="([^"]*)">(.*?)</title>', raw, re.S
                    )
                ],
            }
        )
    return events


def read_csv(name: str) -> list[dict]:
    with (DATA_DIR / name).open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def main() -> None:
    works = {w["work_id"]: w for w in read_csv("works.csv")}
    by_key = defaultdict(set)
    for row in read_csv("work_titles.csv"):
        for title in (row["title"], row["title_natural_order"]):
            for key in title_keys(title):
                by_key[key].add(row["work_id"])
    dates = defaultdict(set)
    programme = defaultdict(list)
    for row in read_csv("performances.csv"):
        dates[row["work_id"]].add(row["date"])
        programme[row["date"]].append(row["title"])

    status = Counter()
    unmatched = []
    findings = []
    for event in read_events():
        if not FIRST_DAY <= event["date"] <= LAST_DAY:
            status["outside 1869-05-25 to 1955-11-05"] += 1
            continue
        if event["type"] in NOT_PERFORMANCES:
            status[f"not a performance ({event['type']})"] += 1
            continue
        if not event["works"]:
            status["no work linked"] += 1
            continue
        event_day = date.fromisoformat(event["date"])
        for pmb_key, pmb_title in event["works"]:
            keys = title_keys(pmb_title)
            matched = set().union(*(by_key.get(k, set()) for k in keys))
            how = "title"
            if not matched:
                close = {
                    hit
                    for k in keys
                    if len(k) >= 5
                    for hit in difflib.get_close_matches(
                        k, by_key, n=3, cutoff=FUZZY_CUTOFF
                    )
                }
                matched = set().union(*(by_key[k] for k in close))
                how = "similar title"
            if not matched:
                status["work not found in Spielplan"] += 1
                unmatched.append((event["id"], event["date"], pmb_title))
                continue
            if any(event["date"] in dates[w] for w in matched):
                status["same day in Spielplan"] += 1
                continue
            near = sorted(
                ((date.fromisoformat(d) - event_day).days, w, d)
                for w in matched
                for d in dates[w]
                if abs((date.fromisoformat(d) - event_day).days) <= MAX_OFFSET
            )
            if not near:
                status[f"work not played within {MAX_OFFSET} days"] += 1
                continue
            status[f"work played {MAX_OFFSET} days or less off"] += 1
            for offset, work_id, spielplan_date in near:
                findings.append(
                    {
                        "pmb_event_id": event["id"],
                        "pmb_url": f"https://pmb.acdh.oeaw.ac.at/entity/{event['id']}/",
                        "pmb_date": event["date"],
                        "pmb_event_name": event["name"],
                        "pmb_event_type": event["type"],
                        "pmb_work_id": pmb_key.removeprefix("pmb"),
                        "pmb_work_title": pmb_title,
                        "spielplan_work_id": work_id,
                        "spielplan_title": works[work_id]["performance_title"],
                        "matched_by": how,
                        "spielplan_date": spielplan_date,
                        "offset_days": f"{offset:+d}",
                        "spielplan_on_pmb_date": " | ".join(programme[event["date"]]),
                        "spielplan_year_url": "https://www.mdw.ac.at/imi/operapolitics/"
                        f"spielplan-wiener-oper/web/performance/year/{event['date'][:4]}",
                    }
                )

    with (DATA_DIR / "listevent_date_check.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(findings[0]) if findings else ["pmb_event_id"]
        )
        writer.writeheader()
        writer.writerows(findings)

    for label, count in status.most_common():
        print(f"{count:4}  {label}")
    print(f"\nlistevent_date_check.csv: {len(findings)} rows")
    print("\nworks not found in Spielplan:")
    for event_id, day, title in unmatched:
        print(f"  {event_id} {day} {title}")


if __name__ == "__main__":
    main()
