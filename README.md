# burgtheater-event-crawler

Repo to store code and data to crawl [https://kulturerbe.burgtheater.at/](https://kulturerbe.burgtheater.at/)

## howto

### list of years
(adapt `year_range = range(1850, 1880)`)
```bash
uv run years.py
```

### list of perfomances
```bash
uv run events.py
```

### list of persons
```bash
uv run persons.py
```


## Wiener Oper

Code and data for the [Spielplan der Wiener Oper 1869 bis 1955](https://www.mdw.ac.at/imi/operapolitics/spielplan-wiener-oper/web/) are in `oper/`.

```bash
uv run oper/crawl.py   # raw HTML to oper/html/ (not in git, skips existing files)
uv run oper/parse.py   # CSVs to oper/data/, checks year, work and person pages against each other
uv run oper/check_listevent.py   # opera events in listevent.xml one or two days off the Spielplan
uv run oper/make_pmb_csv.py      # PMB import plan in oper/data/pmb/
```

`oper/data/pmb/` has the four import files: `add-uris-to-pmb.csv` (`pmb-nummer`, `uri`, `domain`) for persons, works and events already in the PMB, and `new-persons.csv`, `new-works.csv`, `new-events.csv` for the entries to be created. New entries refer to PMB ids where known (`pmb:<id>`), otherwise to the new entry by its Spielplan id (`opera:<id>`, column `opera_id`). Only performances up to March 1945 are included. The URI of an event is its work page plus `#pmb<event id>` (already in the PMB) or `#<performance_id>` (new). `oper/data/pmb/details/` has how each entry was matched, `*_check.csv` lists PMB candidates still to decide by hand (currently none).

* `works.csv`: works with composers, librettists, genre, languages, premiere; works entered twice on the site are merged (`MERGED_WORKS` in `parse.py`, listed in `merged_work_ids`)
* `work_titles.csv`: all titles of a work; `source` is `standard`, `performance`, `derived` (split from a title like `Don Juan (Don Giovanni)`), `note` or `comment`
* `persons.csv`, `work_persons.csv`: persons and their role in a work; the placeholders `Unbekannt` (202) and `Diverse` (203) are left out
* `performances.csv`, `performance_persons.csv`: performances and their conductor, director, stage designer

The site has no IDs for performances, `performance_id` is built from date and work. A work listed twice on the same day is a double entry and merged into one row, except for real afternoon and evening performances (`REAL_DOUBLE_PERFORMANCES`, second one with suffix `_2`); performances that did not take place (`REMOVED_PERFORMANCES`), works without performances and persons linked to nothing are left out. The venue is only given in free-text comments, an empty `venue_from_comment` means unknown.


## entrypoints

### list-view by year
https://kulturerbe-import.burgtheater.at/api/api/v1/calendar/1776

### performance-detail-view
https://kulturerbe-import.burgtheater.at/api/api/v1/performance/6671cd3dcd334071f77645a3

### person-detail-view
https://kulturerbe-import.burgtheater.at/api/api/v1/person/6504166ba47588ad6024a95e




## what to do with the data

* enrich persons with GNDs (Werkvertrag)
* import persons to PMB (with Burgtheater URI)
* import events to PMB (with Burgtheater URI)
* link event to
  * persons (the data has roles "authors", "crew" "cast")
  * place/institution (I think it is either Burgtheater or Akademietheater)
  * to work (this is tricky because afaik the works are not modelled in data)
    * check if this is actually true
* call it a day and go for a beer


## Karl Kraus, Der Vorleser

The 700 readings of [Karl Kraus. Der Vorleser](https://www.kraus-vorleser.wienbibliothek.at/der-vorleser/700%20Vorlesungen) (Wienbibliothek) are in `kraus/`.

```bash
uv run kraus/crawl.py   # raw HTML of list pages, readings and linked institutions to kraus/html/ (not in git)
uv run kraus/parse.py   # CSVs to kraus/data/
uv run kraus/match_places.py   # PMB ids of cities and venues from listplace.xml
uv run kraus/match_orgs.py   # PMB ids of organizers and donation recipients from listorg.xml
uv run kraus/match_works.py   # PMB ids of the works in the programmes from listbibl.xml
uv run kraus/make_events.py   # PMB import file for the readings
```

* `readings.csv`: one row per reading (1910-01-13 to 1936-04-02) with number, `jubilee` (e.g. `100. Wiener Vorlesung`), date, city (`place`), venue, the editorial note `[Karl Kraus las im ...]` (`venue_note`) and the *Fackel* reference. `reading_id` is the Drupal node id of the site.
* `institutions.csv`: all institutions linked from a reading with their type on the site (`Vortragslokalität`, `Veranstalter`, `Spendenempfänger`)
* `reading_institutions.csv`: every link between a reading and an institution
* `programme.csv`: the programme ("Programmzettel") of each reading, one row per line (`reading_id`, `line`, `text`)
* `places.csv`, `venues.csv`: the cities and halls with their PMB id (`listplace.xml`). A venue created in the PMB for this project carries the idno `https://www.kraus-vorleser.wienbibliothek.at/der-vorleser#kraus_veranstaltungsort_<institution id>`, which `match_places.py` uses first; otherwise the venue is matched by name. `candidates` = similar PMB places nearby, to check by hand (possible duplicates); PMB ids set by hand are in `PMB_IDS` in `match_places.py`
* `import-venues.csv`: import file for the PMB, one row per venue whose PMB place does not carry the idno yet: `pmb-nummer`, `id` (temporary, `kraus_veranstaltungsort_<institution id>`), `name`, `place`, `uri` (the idno above) and `domain` (`kraus-als-vorleser`)
* `orgs.csv`: the other institutions (organizers, donation recipients) with their PMB id (`listorg.xml`), matched by the idno `…#kraus_institution_<institution id>`, by hand (`PMB_IDS` in `match_orgs.py`) or by name, preferring entries from *Karl Kraus: Rechtsakten* (`legalkraus`). `Anonym` and `Steuerbehörde (anstelle von Spenden)` are left out (`SKIP`)
* `import-orgs.csv`: import file for the PMB, the institutions already there without the idno: `pmb-nummer`, `id` (temporary, `kraus_institution_<institution id>`), `name`, `uri`, `domain`
* `new-orgs.csv`: the institutions to be created in the PMB: `id`, `name`, `typ` (PMB type from `listorg.xml`; groups of people have none, as in *Rechtsakten*), `liegt_in_pmb`, `liegt_in`, `uri`, `domain` (by hand, `NEW_ORGS` in `match_orgs.py`)
* `reading_works.csv`: the lines of the programmes that name a work in `listbibl.xml`, with the PMB work, its Fackel link and `basis`: `kraus` (a text by Kraus with the title), `author` (by the author named in the line or the next lines, e.g. `Shakespeare: …`, `… von Jacques Offenbach`) or `manual` (`TITLE_IDS` in `match_works.py`). A work by someone else whose name is not in the programme is not taken. Of several texts with the title the last printed by the reading's date wins (*Die Fackel* first; else the first after); `alternatives`/`other_pmb_ids` = the other works with the title (many for `Glossen`, `Inschriften`, `Aphorismen`, `Jugend`, `Vorwort`). `origin`: `line` (the whole line, without `Aus`, `Author:`, `II. Akt`, a note in brackets), `quoted` or `part` (a piece of it). `sicher` = `ja` if the origin is `line`, there are at most 4 alternatives, the work was not printed more than a year after the reading and, for a text by Kraus, no work with the title is by an author whose works are matched by `author` (Hauptmann: *Der Biberpelz*, Nestroy: *Der Zerrissene*). Only these should go to the PMB; the others are to check by hand
* `works.csv`: one row per work with the number of readings (`sicher`: of these sure), first and last date
* `programme_unmatched.csv`: the short programme lines without a work, with their count: notes (`10 Minuten Pause`, `Begleitung: …`), but also texts not in `listbibl.xml`, mostly scenes from *Die letzten Tage der Menschheit* (`Bei Udine`, `Die Grüngekleideten`) and poems (`Der sterbende Soldat`, `Vor einem Springbrunnen`)
* `import-events.csv`: the PMB import file for the 700 readings (all new, none in `listevent.xml`): `id` (`kraus_vorlesung_<reading_id>`), `uri` (the reading's page), `domain`, `date`, `event_name` (`Vorlesung von Karl Kraus, 13.1.1910`), `event_type` (`Vorlesung`), `mitwirkend` (Kraus, 11988), `work`/`work_title` ("ist Lesung von", only `sicher` works of `reading_works.csv`), `place_pmb_id`/`place_name` (the venue, else the city), `org_pmb_id`/`org_name` (Veranstalter), `beneficiary_pmb_id`/`beneficiary_name` (Spendenempfänger), `comment` (title of the reading, jubilee, *Fackel* reference). Several values are separated by `|`. The PMB ids of the institutions created in the PMB come from `PMB Import Kraus als Vorleser Institutionen - Tabellenblatt1.csv` in the top folder (PMB number in the first column)

The venue is the linked institution of type `Vortragslokalität`. For readings in Vienna the hall named in the note wins (`venue_source` = `note`, see `NOTE_VENUES_WIEN` in `parse.py`): it fills the venue where none is linked and replaces a linked venue that differs, which is kept in `venue_linked` (8 readings, e.g. `Wiener Konzerthaus` for 1912, before the Konzerthaus opened). Three venues are set by hand from the reading's text (`VENUE_FIXES`, `venue_source` = `manual`). Six readings have no venue: four name none, for two (Arbeiterheim Favoriten, Börsensaal Essen) the site has no institution. The site often links only `Wiener Konzerthaus`; `venue_note` tells the hall (Großer, Mittlerer, Kleiner Konzerthaussaal).
