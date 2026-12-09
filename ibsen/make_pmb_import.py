#!/usr/bin/env python
"""
Importlisten für den CSV-Import der PMB (pmb-service, import-entities-to-pmb.md).

Liest die Arbeitslisten aus ibsen/data/pmb/import/ (make_pmb_csv.py) und die
PMB-Exporte im Hauptordner und schreibt nach ibsen/data/pmb/import/pmb-service/:

  ibsenstage_places.csv        vorhandene Orte: IbsenStage-URI ergänzen
  ibsenstage_persons.csv       vorhandene Personen (URI, fehlendes Geschlecht)
                               und neue Personen (Name, Geschlecht, Beruf)
  ibsenstage_works.csv         vorhandene Werke: URI ergänzen
  ibsenstage_institutions.csv  Ensembles/Veranstalter aus IbsenStage
  ibsenstage_events.csv        vorhandene Aufführungen (URI, fehlende Mitwirkende)
                               und neue Aufführungen mit Ort, Werk, Veranstalter,
                               Mitwirkenden

Vorhandene Entitäten stehen mit pmb_id und ihrem PMB-Namen in der Liste (name
ist Pflicht), damit sich am Namen nichts ändert. Neue Personen und
Institutionen werden in Beziehungen über ihre IbsenStage-URI (domain_uri)
angegeben.
"""

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).parent
ROOT = HERE.parent
IMPORT = HERE / "data" / "pmb" / "import"
OUT = IMPORT / "pmb-service"
DOMAIN = "ibsenstage"
BASE = "https://ibsenstage.hf.uio.no/pages"
T = "{http://www.tei-c.org/ns/1.0}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"

# Beziehungstypen der PMB
R_PERSON_EVENT = 1256  # mitwirkend
R_PLACE_EVENT = 1202  # Veranstaltungsort von
R_ORG_EVENT = 1351  # veranstaltet
R_PERFORMANCE = 1201  # ist Aufführung von
R_PREMIERE = 1206  # ist Premiere von

# IbsenStage-Funktion -> PMB-Beruf (Vokabular ProfessionType); ohne Eintrag:
# kein Beruf (Bearbeiter gibt es im Vokabular nicht)
PROFESSIONS = {
    "Actor": "Schauspieler/Schauspielerin",
    "Director": "Regisseur/Regisseurin",
    "Designer": "Bühnenbildner/Bühnenbildnerin",
    "Costume Designer": "Kostümbildner/Kostümbildnerin",
    "Composer": "Komponist/Komponistin",
    "Musical Director": "Kapellmeister/Kapellmeisterin",
    "Conductor": "Dirigent/Dirigentin",
    "Translator": "Übersetzer/Übersetzerin",
}

# IbsenStage-Organisation -> PMB-Institution, wo es sie schon gibt. Die übrigen
# werden neu angelegt. Mehrere IbsenStage-Einträge für dieselbe neue
# Institution: NEW_ORG_SAME (zweiter -> erster).
ORG_PMB = {
    "32678": "36247",  # Burgtheater
    "32843": "36247",  # K. K. Hof-Burgtheater
    "32597": "35597",  # Deutsches Theater -> Deutsches Theater Berlin
    "33854": "35053",  # Lessingtheater -> Lessing-Theater
    "34781": "39689",  # Theater in der Josefstadt
    "33213": "29767",  # Akademischer Verein für Kunst und Literatur
    "33584": "169129",  # Stadttheater Salzburg -> Salzburger Stadttheater
    "33044": "630885",  # Landestheater Linz (Kleine Bühne) -> Kleine Bühne Linz
    "33081": "211366",  # Compagnia di Roma città Drammatica
    "33168": "200360",  # Compagnia Ermete Zacconi -> Ermete Zacconi mit Gesellschaft
    # 2026-12-09 von Hand in der PMB angelegt oder zugeordnet
    "33210": "631014",  # Agnes Sorma Ensemble
    "33209": "142554",  # Berliner Secessionsbühne -> Secessionsbühne
    "33192": "211366",  # Compagnia Eleonora Duse -> Compagnia Drammatica della Città di Roma
    "32953": "631016",  # Das Ibsen-Ensemble
    "35106": "631018",  # Das Ibsen-Ensemble (Ludwig Stärk)
    "33212": "631020",  # Das Ibsen-Theater aus Berlin
    "36699": "37114",  # Die Robertgesellschaft -> Robert-Bühnen
    "33189": "631022",  # Dr. Carl Heines Ibsen-Theater
    "33687": "631024",  # Emma Gramatica mit Ensemble
    "36611": "631026",  # Ensemble-Gastspiel der deutschösterreichischen Bühnen Wiens
    "32955": "631028",  # Ensemble-Gastspiel der königlich württembergischen Hoffschauspieler
    "33068": "631030",  # Ensemble-Gastspiel unter Leitung des Direktors Julius Fiala
    "33596": "631014",  # Gastspiel Agnes Symra (Tippfehler) -> Agnes-Sorma-Ensemble
    "33211": "631035",  # Gustav Lindemanns Ibsen-Theater
    "33220": "631037",  # Internationale Tournee Maria Rehoff
    "33830": "631040",  # Landes-Theater Graz
    "33587": "631043",  # Münchner Hoftheater-Ensemble -> Königlich Bayerische Hoftheater
    "33174": "45434",  # Neues Theater Berlin -> Neues Theater [Berlin]
    "32696": "631045",  # Suzanne Després Company -> Suzanne-Desprès-Gesellschaft
    "33882": "631047",  # Vereinigte städtische Theater Graz
    "33912": "631047",  # Vereinigte Städtische Bühnen Graz
}
# IbsenStage-Namen, die als Namensvariante an die PMB-Institution gehen
ORG_VARIANT = {"33912"}
NEW_ORG_SAME = {}

LANGUAGES = {"Italian": "Italienisch", "French": "Französisch", "Czech": "Tschechisch",
             "Polish": "Polnisch", "English": "Englisch", "Norwegian": "Norwegisch"}  # fmt: skip

SEP = " | "


def read(name):
    return pd.read_csv(IMPORT / name, dtype=str).fillna("")


def split(value):
    return [v for v in value.split(SEP) if v] if value else []


def rel(rid, target, date=""):
    return f"r{rid}:{target}" + (f"{{{date}}}" if date else "")


def text(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def pmb_names(kind, ids):
    """Namen der PMB-Entitäten aus dem Export, fehlende über die TEI-API."""
    file, tag = {
        "person": ("listperson.xml", "person"),
        "place": ("listplace.xml", "place"),
        "work": ("listbibl.xml", "bibl"),
        "org": ("listorg.xml", "org"),
        "event": ("listevent.xml", "event"),
    }[kind]
    ids, names = set(ids), {}

    # '|' trennt in der Import-CSV Werte und darf in keinem Namen stehen
    # (ein Werktitel der PMB endet auf ' |')
    def name_of(el, ns):
        if kind == "person":
            pn = el.find(f"{ns}persName")
            return (text(pn.find(f"{ns}surname")), text(pn.find(f"{ns}forename")))
        child = {"place": "placeName", "work": "title", "org": "orgName",
                 "event": "eventName"}[kind]  # fmt: skip
        return text(el.find(f"{ns}{child}")).strip(" |")

    for _, el in ET.iterparse(ROOT / file):
        if el.tag == T + tag:
            pid = el.get(XML_ID, "").split("__")[-1]
            if pid in ids:
                names[pid] = name_of(el, T)
            el.clear()
    api = {"org": "institution"}.get(kind, kind)
    for pid in sorted(ids - names.keys()):
        r = requests.get(f"https://pmb.acdh.oeaw.ac.at/apis/tei/{api}/{pid}", timeout=60)
        r.raise_for_status()
        el = ET.fromstring(r.content)
        ns = T if el.tag.startswith(T) else ""
        names[pid] = name_of(el, ns)
        print(f"{kind} {pid} nicht im Export, von der API: {names[pid]}")
    return names


def write(name, rows, columns):
    df = pd.DataFrame(rows, columns=columns).fillna("")
    for c in df.columns:
        assert not df[c].astype(str).str.startswith("=").any(), (name, c)
    df.to_csv(OUT / f"{DOMAIN}_{name}.csv", index=False, encoding="utf-8")
    print(f"{DOMAIN}_{name}.csv: {len(df)}")
    return df


COMMON = ["domain", "domain_uri", "pmb_id", "name"]
RELATIONS = ["uris", "person", "place", "work", "institution", "event"]
TAIL = ["collection", "notes", "references", "img_url"]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    places = read("places.csv")
    persons_uri = read("persons_uri.csv")
    persons_new = read("persons_new.csv")
    works = read("works_uri.csv")
    orgs = read("orgs.csv")
    events_uri = read("events_uri.csv")
    events_new = read("events_new.csv")
    links = read("event_persons.csv")
    assert read("persons_check.csv").empty, "Prüfliste ist nicht abgearbeitet"

    # Orte: die Zuordnung Spielstätte -> Ort aus add-uris-to-pmb.csv (eine
    # Spielstätte mit mehreren PMB-Orten nur bei einem, VENUE_URI_PLACE)
    add = read("add-uris-to-pmb.csv")
    p = add[add.URI.str.startswith(f"{BASE}/venue/")].set_axis(
        ["pmb_place_id", "uri", "domain"], axis=1)
    assert set(p.uri) <= set(places.uri)
    names = pmb_names("place", p.pmb_place_id)
    rows = [
        {"domain": DOMAIN, "domain_uri": "|".join(g.uri), "pmb_id": pid,
         "name": names[pid]}
        for pid, g in p.groupby("pmb_place_id", sort=False)
    ]  # fmt: skip
    write("places", rows, COMMON + ["kind", "coordinates", "start_date_written",
                                    "end_date_written"] + RELATIONS + TAIL)  # fmt: skip

    # Personen
    names = pmb_names("person", persons_uri.pmb_id)
    rows = []
    # mehrere IbsenStage-Einträge für dieselbe PMB-Person: eine Zeile
    for pid, g in persons_uri.groupby("pmb_id", sort=False):
        surname, forename = names[pid]
        r = g.iloc[0]
        viaf = [v for v in g.viaf if v]
        rows.append({
            "domain": DOMAIN,
            "domain_uri": "|".join(u for x in g.itertuples()
                                   for u in [x.uri] + split(x.other_uris)),
            "pmb_id": pid, "name": surname, "first_name": forename,
            # Geschlecht nur, wo die PMB keines hat
            "gender": r.gender if r.gender_source != "PMB" else "",
            "uris": "|".join(f"https://viaf.org/viaf/{v}" for v in dict.fromkeys(viaf)),
        })  # fmt: skip
    for r in persons_new.itertuples():
        variants = [
            o.removesuffix(" " + r.surname) for o in split(r.other_names)
            if o.endswith(" " + r.surname)
        ]  # fmt: skip
        rows.append({
            "domain": DOMAIN,
            "domain_uri": "|".join([r.uri] + split(r.other_uris)),
            "name": r.surname, "first_name": r.forename, "gender": r.gender,
            "profession": "|".join(dict.fromkeys(
                PROFESSIONS[f] for f in split(r.functions) if f in PROFESSIONS)),
            "uris": f"https://viaf.org/viaf/{r.viaf}" if r.viaf else "",
            "label_person_namensvariante_vorname": "|".join(variants),
        })  # fmt: skip
    write("persons", rows, COMMON + ["first_name", "gender", "profession", "title",
                                     "start_date_written", "end_date_written"]
          + RELATIONS + ["label_person_namensvariante_vorname"] + TAIL)  # fmt: skip

    # Werke
    names = pmb_names("work", works.pmb_work_id)
    rows = [
        {"domain": DOMAIN, "domain_uri": "|".join(g.uri), "pmb_id": pid,
         "name": names[pid]}
        for pid, g in works.groupby("pmb_work_id", sort=False)
    ]  # fmt: skip
    write("works", rows, COMMON + ["kind", "start_date_written", "end_date_written"]
          + RELATIONS + TAIL)  # fmt: skip

    # Institutionen
    org_ref = {}  # IbsenStage-Organisation -> PMB-Nummer oder IbsenStage-URI
    names = pmb_names("org", set(ORG_PMB.values()))
    rows, new_rows = {}, {}
    for o in orgs.itertuples():
        if o.ibsenstage_id in ORG_PMB:
            pid = ORG_PMB[o.ibsenstage_id]
            org_ref[o.name] = pid
            row = rows.setdefault(pid, {"domain": DOMAIN, "domain_uri": [],
                                        "pmb_id": pid, "name": names[pid]})  # fmt: skip
            if o.ibsenstage_id in ORG_VARIANT:
                row["label_institution_namensvariante"] = o.name
        else:
            main_id = NEW_ORG_SAME.get(o.ibsenstage_id, o.ibsenstage_id)
            main = orgs[orgs.ibsenstage_id == main_id].iloc[0]
            org_ref[o.name] = main.uri
            row = new_rows.setdefault(main_id, {"domain": DOMAIN, "domain_uri": [],
                                                "name": main["name"]})  # fmt: skip
            if o.name != main["name"]:
                row["label_institution_namensvariante"] = o.name
        row["domain_uri"].append(o.uri)
    rows = [{**r, "domain_uri": "|".join(r["domain_uri"])}
            for r in [*rows.values(), *new_rows.values()]]  # fmt: skip
    write("institutions", rows, COMMON + ["kind", "start_date_written",
                                          "end_date_written"] + RELATIONS
          + ["label_institution_namensvariante"] + TAIL)  # fmt: skip

    # Aufführungen
    person_ref = lambda r: r.person_pmb_id or f"{BASE}/contributor/{r.person_ibsenstage_id}"  # noqa: E731
    cast = defaultdict(list)
    for r in links.itertuples():
        cast[r.event_ref].append(r)
    names = pmb_names("event", events_uri.pmb_event_id)
    rows = []
    # ein PMB-Event kann Termin zweier Produktionen sein (Letztdatum der einen,
    # Wiederaufnahme der anderen): eine Zeile mit beiden URIs
    for pid, g in events_uri.groupby("pmb_event_id", sort=False):
        ref = f"pmb{pid}"
        rows.append({
            "domain": DOMAIN, "domain_uri": "|".join(g.uri), "pmb_id": pid,
            "name": names[pid],
            "person": "|".join(rel(R_PERSON_EVENT, person_ref(c), c.date)
                               for c in cast[ref]),
        })  # fmt: skip
    for e in events_new.itertuples():
        d = e.date
        orgs_of = [e.org_pmb_id] if e.org_pmb_id else []
        for comp in split(e.companies):
            o = org_ref[re.sub(r" \([^()]*\)$", "", comp)]
            if o not in orgs_of:
                orgs_of.append(o)
        roles = [
            f"{c.person_name} ({c.character})" if c.character
            else f"{c.person_name} ({c.function})" if c.function != "Schauspieler"
            else c.person_name
            for c in cast[e.performance_id]
        ]  # fmt: skip
        notes = []
        if roles:
            notes.append("Mitwirkende: " + "; ".join(roles) + ".")
        if e.guest_performance == "1":
            notes.append("Gastspiel.")
        if e.guest_star == "1":
            notes.append("Mit Gastrolle.")
        if e.premiere == "Wiederaufnahme":
            notes.append("Wiederaufnahme.")
        if e.language != "German":
            notes.append(f"Sprache: {LANGUAGES.get(e.language, e.language)}.")
        if e.comment:
            notes.append(f"IbsenStage: {e.comment}")
        rows.append({
            "domain": DOMAIN, "domain_uri": e.uri, "name": e.event_name,
            "kind": e.event_type, "start_date_written": d,
            "person": "|".join(rel(R_PERSON_EVENT, person_ref(c), d)
                               for c in cast[e.performance_id]),
            "place": rel(R_PLACE_EVENT, e.place_pmb_id, d),
            "work": rel(R_PREMIERE if e.event_type == "Theaterpremiere"
                        else R_PERFORMANCE, e.work_pmb_id, d),
            "institution": "|".join(rel(R_ORG_EVENT, o, d) for o in orgs_of),
            "notes": " ".join(notes).replace("|", "/"),
        })  # fmt: skip
    write("events", rows, COMMON + ["kind", "start_date_written", "end_date_written"]
          + RELATIONS + TAIL)  # fmt: skip


if __name__ == "__main__":
    main()
