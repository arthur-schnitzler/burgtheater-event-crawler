#!/usr/bin/env python
"""
Baut ibsen/pruefliste.html, eine Seite zum Durcharbeiten der Personen-Prüfliste.

Enthält persons_check.csv und die unsicheren automatischen Zuordnungen aus
persons_uri.csv (Dubletten, weitere Kandidaten ohne Theaterberuf). Die Seite
speichert die Entscheidungen im Browser und exportiert sie als
persons_decisions.csv; die Datei nach ibsen/data/pmb/import/ legen, dann
übernimmt make_pmb_csv.py sie beim nächsten Lauf.

    uv run ibsen/make_pruefliste.py
"""

import json
import re
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
DATA = HERE / "data"
IMPORT = DATA / "pmb" / "import"
SEP = " | "
CANDIDATE = re.compile(r"^(\d+): (.*?) \((.*)\)$")


def candidates(text):
    out = []
    for part in filter(None, text.split(SEP)):
        m = CANDIDATE.match(part.strip())
        if m:
            out.append({"id": m[1], "label": m[2], "info": m[3]})
    return out


def main():
    check = pd.read_csv(IMPORT / "persons_check.csv", dtype=str).fillna("")
    uri = pd.read_csv(IMPORT / "persons_uri.csv", dtype=str).fillna("")
    ec = pd.read_csv(DATA / "event_contributors.csv", dtype=str).fillna("")
    events = pd.read_csv(DATA / "events.csv", dtype=str).fillna("").set_index("eventid")
    def roles(cid):
        rows = []
        for r in ec[ec.contributorid == cid].itertuples():
            e = events.loc[r.eventid]
            rows.append(
                {
                    "date": e.first_date,
                    "title": e.eventname,
                    "venue": e.venue_merged,
                    "function": r.function,
                    "character": r.character,
                    "url": e.url,
                }
            )
        return sorted(rows, key=lambda x: x["date"])

    def base(r):
        return {
            "id": r.ibsenstage_id,
            "uri": r.uri,
            "surname": r.surname,
            "forename": r.forename,
            "other_names": r.other_names,
            "nationality": r.nationality,
            "viaf": r.viaf,
            "functions": r.functions,
            "years": r.years,
            "venues": r.venues,
            "needed": r.needed_for_new_events == "1",
            "roles": roles(r.ibsenstage_id),
        }

    people = []
    for r in check.itertuples():
        people.append(
            {
                **base(r),
                "group": "pruefen",
                "reason": r.matched_by,
                "candidates": candidates(r.pmb_candidates),
                "preset": "",
            }
        )
    unsure = uri[uri.matched_by.str.contains("Dubletten|weitere")]
    for r in unsure.itertuples():
        # gewählter Kandidat zuerst, dann die übrigen
        cands = candidates(r.pmb_candidates)
        people.append(
            {
                **base(r),
                "group": "unsicher",
                "reason": r.matched_by,
                "candidates": cands,
                "preset": r.pmb_id,
            }
        )
    people.sort(key=lambda p: (p["group"] != "pruefen", p["surname"], p["forename"]))

    if not people:
        print("Prüfliste leer: alle Personen sind entschieden, pruefliste.html bleibt "
              "unverändert (Entscheidungen ändern: Seite öffnen, ggf. Import der CSV).")
        return
    data = json.dumps(people, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("__DATA__", data)
    out = HERE / "pruefliste.html"
    out.write_text(html, encoding="utf-8")
    print(f"{out}: {len(people)} Personen "
          f"({(check.shape[0])} Prüfliste, {len(unsure)} unsicher)")  # fmt: skip


TEMPLATE = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<title>IbsenStage → PMB: Prüfliste Personen</title>
<style>
  :root {
    --bg: #f6f5f2; --panel: #fff; --ink: #1f2328; --muted: #656d76; --line: #d8d6d0;
    --accent: #2f5d8a; --ok: #2e7d4f; --new: #a35a00; --later: #7a6f9b; --sel: #e8f0f8;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
         color: var(--ink); background: var(--bg); display: grid;
         grid-template-columns: 320px 1fr; height: 100vh; }
  aside { border-right: 1px solid var(--line); display: flex; flex-direction: column;
          min-height: 0; background: var(--panel); }
  .bar { padding: 12px; border-bottom: 1px solid var(--line); display: grid; gap: 8px; }
  .bar select, .bar input:not([type=checkbox]) { width: 100%; padding: 6px 8px; font: inherit;
          border: 1px solid var(--line); border-radius: 6px; background: #fff; }
  .progress { font-size: 13px; color: var(--muted); }
  .meter { height: 6px; background: #eceae4; border-radius: 3px; overflow: hidden; }
  .meter div { height: 100%; background: var(--ok); width: 0; transition: width .2s; }
  ul#list { list-style: none; margin: 0; padding: 0; overflow-y: auto; flex: 1; }
  ul#list li { padding: 7px 12px; border-bottom: 1px solid #efede8; cursor: pointer;
          display: flex; gap: 8px; align-items: baseline; }
  ul#list li:hover { background: #faf9f6; }
  ul#list li.active { background: var(--sel); }
  .dot { width: 9px; height: 9px; border-radius: 50%; flex: none; background: #cfccc4;
         transform: translateY(1px); }
  .dot.pmb { background: var(--ok); } .dot.neu { background: var(--new); }
  .dot.spaeter { background: var(--later); }
  .li-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .li-tag { font-size: 11px; color: var(--muted); }
  main { overflow-y: auto; padding: 24px 32px 80px; }
  h1 { font-size: 24px; margin: 0 0 2px; }
  .sub { color: var(--muted); margin-bottom: 16px; }
  .sub a { color: var(--accent); }
  .facts { display: grid; grid-template-columns: max-content 1fr; gap: 3px 16px;
           background: var(--panel); border: 1px solid var(--line); border-radius: 8px;
           padding: 12px 16px; margin-bottom: 18px; }
  .facts dt { color: var(--muted); } .facts dd { margin: 0; }
  .badge { display: inline-block; font-size: 12px; padding: 1px 8px; border-radius: 10px;
           background: #eceae4; color: var(--ink); margin-left: 6px; vertical-align: 3px; }
  .badge.unsicher { background: #f3e7c9; } .badge.needed { background: #dbe9f6; }
  h2 { font-size: 15px; text-transform: uppercase; letter-spacing: .04em;
       color: var(--muted); margin: 22px 0 8px; }
  .cands { display: grid; gap: 8px; }
  .cand { display: grid; grid-template-columns: 34px 1fr auto; gap: 12px;
          align-items: center; background: var(--panel); border: 1px solid var(--line);
          border-radius: 8px; padding: 10px 12px; cursor: pointer; }
  .cand:hover { border-color: var(--accent); }
  .cand.chosen { border: 2px solid var(--ok); padding: 9px 11px; background: #f1f8f3; }
  .key { font: 600 13px ui-monospace, monospace; color: var(--muted); text-align: center;
         border: 1px solid var(--line); border-radius: 5px; padding: 2px 0; }
  .cand .lbl { font-weight: 600; } .cand .info { color: var(--muted); font-size: 13px; }
  .cand a { color: var(--accent); font-size: 13px; white-space: nowrap; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; align-items: center; }
  button { font: inherit; padding: 7px 14px; border-radius: 6px; cursor: pointer;
           border: 1px solid var(--line); background: #fff; }
  button:hover { border-color: var(--accent); }
  button.on { color: #fff; }
  button.neu.on { background: var(--new); border-color: var(--new); }
  button.spaeter.on { background: var(--later); border-color: var(--later); }
  .other { display: flex; gap: 6px; align-items: center; }
  .other input { width: 130px; padding: 7px 8px; font: inherit; border: 1px solid var(--line);
          border-radius: 6px; }
  textarea { width: 100%; min-height: 54px; font: inherit; padding: 8px;
             border: 1px solid var(--line); border-radius: 6px; margin-top: 8px; }
  table { border-collapse: collapse; width: 100%; background: var(--panel);
          border: 1px solid var(--line); border-radius: 8px; overflow: hidden; font-size: 14px; }
  th, td { text-align: left; padding: 5px 10px; border-bottom: 1px solid #efede8; }
  th { background: #faf9f6; font-weight: 600; color: var(--muted); }
  td a { color: var(--accent); }
  .help { color: var(--muted); font-size: 13px; margin-top: 26px; }
  kbd { font: 12px ui-monospace, monospace; border: 1px solid var(--line); border-bottom-width: 2px;
        border-radius: 4px; padding: 0 5px; background: #fff; }
  .foot { padding: 10px 12px; border-top: 1px solid var(--line); display: flex; gap: 6px; }
  .foot button { flex: 1; padding: 6px; font-size: 13px; }
  .status { margin-left: auto; font-size: 13px; color: var(--muted); }
</style>
</head>
<body>
<aside>
  <div class="bar">
    <select id="filter">
      <option value="offen">offen</option>
      <option value="alle">alle</option>
      <option value="pruefen">nur Prüfliste</option>
      <option value="unsicher">nur unsichere Zuordnungen</option>
      <option value="spaeter">später</option>
      <option value="entschieden">entschieden</option>
    </select>
    <input id="search" placeholder="Name suchen …">
    <label class="progress"><input type="checkbox" id="neededOnly"> nur für neue Aufführungen nötig</label>
    <div class="meter"><div id="meter"></div></div>
    <div class="progress" id="progress"></div>
  </div>
  <ul id="list"></ul>
  <div class="foot">
    <button id="export" title="persons_decisions.csv herunterladen">Export CSV</button>
    <button id="import" title="früher exportierte Entscheidungen laden">Import</button>
    <input type="file" id="file" accept=".csv" hidden>
  </div>
</aside>
<main id="main"></main>
<script>
const PEOPLE = __DATA__;
const STORE = "ibsenstage-pruefliste-v1";
const PMB = "https://pmb.acdh.oeaw.ac.at/entity/";
const PMB_SEARCH = "https://pmb.acdh.oeaw.ac.at/apis/entities/entity/person/list/?name=";
let decisions = JSON.parse(localStorage.getItem(STORE) || "{}");
let current = 0, visible = [];

// unsichere Zuordnungen: automatische Wahl gilt, solange nichts anderes entschieden ist
const decisionOf = p => decisions[p.id] || (p.preset ? {choice: p.preset, auto: true} : null);
const state = p => {
  const d = decisionOf(p);
  if (!d || !d.choice) return "offen";
  if (d.auto) return "offen";
  return d.choice === "neu" ? "neu" : d.choice === "später" ? "spaeter" : "pmb";
};
const save = () => localStorage.setItem(STORE, JSON.stringify(decisions));
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

function applyFilter() {
  const f = document.getElementById("filter").value;
  const q = document.getElementById("search").value.trim().toLowerCase();
  const needed = document.getElementById("neededOnly").checked;
  const keep = visible[current]?.id;
  visible = PEOPLE.filter(p => {
    const s = state(p);
    if (needed && !p.needed) return false;
    if (q && !(`${p.surname} ${p.forename} ${p.other_names}`.toLowerCase().includes(q))) return false;
    if (f === "offen") return s === "offen";
    if (f === "spaeter") return s === "spaeter";
    if (f === "entschieden") return s === "pmb" || s === "neu";
    if (f === "pruefen" || f === "unsicher") return p.group === f;
    return true;
  });
  const i = visible.findIndex(p => p.id === keep);
  current = i >= 0 ? i : Math.min(current, Math.max(visible.length - 1, 0));
  renderList(); renderMain(); renderProgress();
}

function renderProgress() {
  const done = PEOPLE.filter(p => ["pmb", "neu"].includes(state(p))).length;
  document.getElementById("meter").style.width = (100 * done / PEOPLE.length) + "%";
  document.getElementById("progress").textContent =
    `${done} von ${PEOPLE.length} entschieden · ${visible.length} in der Liste`;
}

function renderList() {
  const ul = document.getElementById("list");
  ul.innerHTML = visible.map((p, i) => `
    <li data-i="${i}" class="${i === current ? "active" : ""}">
      <span class="dot ${state(p)}"></span>
      <span class="li-name">${esc(p.surname)}, ${esc(p.forename)}</span>
      <span class="li-tag">${p.group === "unsicher" ? "unsicher" : esc(p.years)}</span>
    </li>`).join("");
  ul.querySelector(".active")?.scrollIntoView({block: "nearest"});
}

function renderMain() {
  const m = document.getElementById("main");
  const p = visible[current];
  if (!p) { m.innerHTML = `<p class="sub">Keine Einträge für diesen Filter.</p>`; return; }
  const d = decisionOf(p) || {};
  const cands = p.candidates.map((c, i) => `
    <div class="cand ${d.choice === c.id ? "chosen" : ""}" data-id="${c.id}">
      <div class="key">${i + 1}</div>
      <div><span class="lbl">${esc(c.label || "(Name in der PMB prüfen)")}</span>
        <span class="info">pmb${c.id}${c.info ? " · " + esc(c.info) : ""}</span></div>
      <a href="${PMB}${c.id}/" target="_blank" onclick="event.stopPropagation()">PMB öffnen ↗</a>
    </div>`).join("");
  const isOther = d.choice && !["neu", "später"].includes(d.choice) && !p.candidates.some(c => c.id === d.choice);
  const roles = p.roles.map(r => `<tr><td>${esc(r.date)}</td><td><a href="${r.url}" target="_blank">${esc(r.title)}</a></td>
      <td>${esc(r.venue)}</td><td>${esc(r.function)}</td><td>${esc(r.character)}</td></tr>`).join("");
  m.innerHTML = `
    <h1>${esc(p.forename)} ${esc(p.surname)}
      <span class="badge ${p.group}">${p.group === "unsicher" ? "unsichere Zuordnung" : "Prüfliste"}</span>
      ${p.needed ? `<span class="badge needed">für neue Aufführungen</span>` : ""}</h1>
    <div class="sub">${esc(p.reason)} ·
      <a href="${p.uri}" target="_blank">IbsenStage ↗</a> ·
      <a href="${PMB_SEARCH}${encodeURIComponent(p.surname)}" target="_blank">PMB-Suche „${esc(p.surname)}“ ↗</a></div>
    <dl class="facts">
      <dt>Funktion</dt><dd>${esc(p.functions)}</dd>
      <dt>Aktiv</dt><dd>${esc(p.years)} · ${p.roles.length} Produktion(en)</dd>
      <dt>Bühnen</dt><dd>${esc(p.venues)}</dd>
      ${p.other_names ? `<dt>Andere Namen</dt><dd>${esc(p.other_names)}</dd>` : ""}
      ${p.nationality ? `<dt>Nationalität</dt><dd>${esc(p.nationality)}</dd>` : ""}
      ${p.viaf ? `<dt>VIAF</dt><dd><a href="https://viaf.org/viaf/${esc(p.viaf)}/" target="_blank">${esc(p.viaf)} ↗</a></dd>` : ""}
    </dl>
    <h2>PMB-Kandidaten</h2>
    <div class="cands">${cands || `<p class="sub">keine Kandidaten</p>`}</div>
    <div class="actions">
      <button class="neu ${d.choice === "neu" && !d.auto ? "on" : ""}" data-act="neu">Neu anlegen <kbd>N</kbd></button>
      <button class="spaeter ${d.choice === "später" ? "on" : ""}" data-act="später">Später <kbd>L</kbd></button>
      <span class="other">andere PMB-Nr.
        <input id="otherId" placeholder="z. B. 12345" value="${isOther ? esc(d.choice) : ""}">
        <button data-act="other">übernehmen</button></span>
      <button data-act="reset">zurücksetzen</button>
      <span class="status">${d.choice && !d.auto ? "Entscheidung: " + esc(d.choice === "neu" || d.choice === "später" ? d.choice : "pmb" + d.choice) : d.auto ? "automatisch: pmb" + esc(d.choice) + " (bestätigen mit Klick oder Taste)" : "offen"}</span>
    </div>
    <textarea id="note" placeholder="Notiz (wird mit exportiert)">${esc(d.note || "")}</textarea>
    <h2>Rollen in IbsenStage</h2>
    <table><tr><th>Datum</th><th>Produktion</th><th>Bühne</th><th>Funktion</th><th>Rolle</th></tr>${roles}</table>
    <p class="help"><kbd>1</kbd>–<kbd>9</kbd> Kandidat wählen · <kbd>N</kbd> neu anlegen ·
      <kbd>L</kbd> später · <kbd>←</kbd> <kbd>→</kbd> bzw. <kbd>J</kbd> <kbd>K</kbd> blättern ·
      <kbd>I</kbd> IbsenStage öffnen · nach einer Entscheidung geht es zur nächsten Person.</p>`;
  m.scrollTop = 0;
  m.querySelectorAll(".cand").forEach(el => el.onclick = () => decide(el.dataset.id));
  m.querySelectorAll("button[data-act]").forEach(b => b.onclick = () => {
    const a = b.dataset.act;
    if (a === "other") {
      const v = document.getElementById("otherId").value.replace(/\D/g, "");
      if (v) decide(v);
    } else if (a === "reset") { delete decisions[p.id]; save(); applyFilter(); }
    else decide(a);
  });
  // eine Notiz allein bestätigt keine automatische Wahl
  document.getElementById("note").oninput = e => {
    decisions[p.id] = {choice: "", auto: false, ...(decisionOf(p) || {}), note: e.target.value};
    save();
  };
}

function decide(choice) {
  const p = visible[current];
  const note = document.getElementById("note")?.value || "";
  decisions[p.id] = {choice, note, auto: false};
  save();
  const f = document.getElementById("filter").value;
  // bei 'offen' verschwindet die Person aus der Liste, sonst weiter zur nächsten
  if (f !== "offen" && f !== "spaeter") current = Math.min(current + 1, visible.length - 1);
  applyFilter();
}

function move(delta) {
  current = Math.max(0, Math.min(visible.length - 1, current + delta));
  renderList(); renderMain();
}

function csvCell(v) { v = String(v ?? ""); return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; }

document.getElementById("export").onclick = () => {
  const rows = [["ibsenstage_id", "name", "decision", "note"]];
  for (const p of PEOPLE) {
    const d = decisionOf(p);
    if (!d || (d.auto && !d.note) || (!d.choice && !d.note)) continue;
    rows.push([p.id, `${p.surname}, ${p.forename}`, d.auto ? "" : d.choice || "", d.note || ""]);
  }
  const blob = new Blob([rows.map(r => r.map(csvCell).join(",")).join("\n") + "\n"], {type: "text/csv"});
  const a = Object.assign(document.createElement("a"), {href: URL.createObjectURL(blob), download: "persons_decisions.csv"});
  a.click(); URL.revokeObjectURL(a.href);
};
document.getElementById("import").onclick = () => document.getElementById("file").click();
document.getElementById("file").onchange = async e => {
  const text = await e.target.files[0].text();
  const lines = text.trim().split(/\r?\n/).slice(1);
  let n = 0;
  for (const line of lines) {
    const cells = [...line.matchAll(/("([^"]|"")*"|[^,]*)(,|$)/g)].map(m => m[1].replace(/^"|"$/g, "").replace(/""/g, '"'));
    const [id, , choice, note] = cells;
    const p = PEOPLE.find(x => x.id === id);
    if (!p) continue;
    decisions[id] = choice ? {choice, note, auto: false}
                           : {choice: p.preset, note, auto: !!p.preset};
    n++;
  }
  save(); applyFilter(); alert(`${n} Entscheidungen geladen.`);
};

document.addEventListener("keydown", e => {
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  const p = visible[current]; if (!p) return;
  if (/^[1-9]$/.test(e.key) && p.candidates[+e.key - 1]) decide(p.candidates[+e.key - 1].id);
  else if (e.key === "n" || e.key === "N") decide("neu");
  else if (e.key === "l" || e.key === "L") decide("später");
  else if (e.key === "ArrowDown" || e.key === "ArrowRight" || e.key === "j") move(1);
  else if (e.key === "ArrowUp" || e.key === "ArrowLeft" || e.key === "k") move(-1);
  else if (e.key === "i" || e.key === "I") window.open(p.uri, "_blank");
  else return;
  e.preventDefault();
});
document.getElementById("list").onclick = e => {
  const li = e.target.closest("li"); if (li) { current = +li.dataset.i; renderList(); renderMain(); }
};
["filter", "search", "neededOnly"].forEach(id => document.getElementById(id).oninput = applyFilter);
applyFilter();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
