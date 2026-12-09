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

`oper/data/pmb/` has, for persons, works and events: `*_uri.csv` (already in the PMB, add the Spielplan URI), `*_check.csv` (PMB candidates, decide by hand) and `*_new.csv` (to be created), plus `event_persons_new.csv`. New entries refer to PMB ids where known, otherwise to Spielplan ids (`opera:<id>`). Only performances up to March 1945 are included. The URI of an event is its work page plus `#pmb<event id>` (already in the PMB) or `#<performance_id>` (new).

* `works.csv`: works with composers, librettists, genre, languages, premiere; works entered twice on the site are merged (`MERGED_WORKS` in `parse.py`, listed in `merged_work_ids`)
* `work_titles.csv`: all titles of a work; `source` is `standard`, `performance`, `derived` (split from a title like `Don Juan (Don Giovanni)`), `note` or `comment`
* `persons.csv`, `work_persons.csv`: persons and their role in a work; `Unbekannt` and `Diverse` are placeholders (`is_placeholder`)
* `performances.csv`, `performance_persons.csv`: performances and their conductor, director, stage designer

The site has no IDs for performances, `performance_id` is built from date and work. A work listed twice on the same day is a double entry and merged into one row, except for real afternoon and evening performances (`REAL_DOUBLE_PERFORMANCES`, second one with suffix `_2`); performances that did not take place (`REMOVED_PERFORMANCES`), works without performances and persons linked to nothing are left out. The venue is only given in free-text comments, an empty `venue_from_comment` means unknown.


## Ibsen in Austria (IbsenStage)

All Ibsen productions in Austria 1850–1938 from [IbsenStage](https://ibsenstage.hf.uio.no) (306 events) are in `ibsen/`.

```bash
uv run ibsen/ibsenstage.py   # search via the site's AJAX endpoint, event pages cached in ibsen/html/
```

* `data/events.csv`: one row per production with first and last date, number of performances (only where given in *Further Information*), work, venue, status, genre, language, source
* `data/event_contributors.csv`: cast and crew with function and character
* `data/search.json`: the raw search result

The three IbsenStage venues for the Burgtheater (`Burgtheater`, `K. K. Hofburgtheater`, `K. K. Hof-Burgtheater`) are merged in `venue_merged` and linked in `pmb_place`: up to 1888-10-12 the old Burgtheater (`pmb185621`), after that the new one (`pmb14`). The Akademietheater stays a venue of its own.

```bash
uv run ibsen/abgleich_pmb.py   # needs listevent.xml and listbibl.xml from the PMB in the top folder
```

Compares IbsenStage with the PMB, output in `ibsen/data/pmb/`: `works.csv` (IbsenStage work → PMB work, empty = still to be created, plus other PMB entries of the same work), `dates.csv` (every known IbsenStage date – premiere, last date, reopenings, dates from *Further Information* – and whether the PMB has a performance of the work at that place on that day), `productions.csv` (PMB performances within the run of each production), `pmb_only.csv` (PMB performances without an IbsenStage date).

```bash
uv run ibsen/make_pmb_csv.py   # needs listperson.xml and listevent.xml in the top folder
```

Prepares the PMB import in `ibsen/data/pmb/import/` (needs `listperson.xml`, `listevent.xml`, `listorg.xml`):

* `persons_uri.csv` (in the PMB, add the IbsenStage URI), `persons_check.csv` (candidates, decide by hand), `persons_new.csv` (to be created; `needed_for_new_events` marks persons of productions with dates missing in the PMB). IbsenStage has no life dates, so a name alone is matched only when exactly one candidate has a theatre occupation and life dates that fit; with several equal PMB entries the lowest number is taken (`matched_by` says how).
* `places.csv` (IbsenStage venue → PMB place, mapping in `VENUE_PLACES` / `VENUE_BY_DATE`; `uri_unique` = 0 where one venue maps to several places), `works_uri.csv`, `orgs.csv` (IbsenStage companies with PMB candidates).
* `events_uri.csv` (PMB events of an IbsenStage date: add the URI, event page + `#pmb<id>`), `events_new.csv` (every other IbsenStage date: premiere, last date, reopenings, dates from *Further Information*; URI event page + `#<date>`, `performance_id` `is<event>_<date>`). `guest_performance` marks guest ensembles, `guest_star` a guest actor in a house production; the organiser is the institution in `PLACE_ORGANISERS` or the one the PMB uses for that place.
* `add-uris-to-pmb.csv` (`pmb,URI,domain`, domain `ibsenstage`): every entity already in the PMB that only gets the IbsenStage URI – persons, works, places, events. A venue spread over two PMB places gets its URI only where `VENUE_URI_PLACE` says so.

`ibsen/make_pmb_import.py` turns these lists into the five files of the PMB CSV import ([import-entities-to-pmb.md](https://github.com/arthur-schnitzler/pmb-service/blob/main/import-entities-to-pmb.md)) in `ibsen/data/pmb/import/pmb-service/`: `ibsenstage_places.csv`, `ibsenstage_persons.csv`, `ibsenstage_works.csv`, `ibsenstage_institutions.csv`, `ibsenstage_events.csv`. Existing entities carry `pmb_id` and their current PMB name; new persons and institutions are referenced in relations by their IbsenStage URI. Event relations: `r1256` (person, mitwirkend), `r1202` (place), `r1201`/`r1206` (work, Aufführung/Premiere), `r1351` (institution, veranstaltet), all dated. Cast with roles, guest performance, language and the IbsenStage comment go into `notes` of new events. IbsenStage organisations that already exist in the PMB are set in `ORG_PMB`.
* `event_persons.csv`: the cast of a production linked to each of its dates (new and existing events) as „hat mitwirkend“ with function and character, without links the PMB already has; persons without PMB id are given by their IbsenStage id.

Contributor pages are cached in `ibsen/html/contributors/` (not in git).

```bash
uv run ibsen/make_pruefliste.py   # builds ibsen/pruefliste.html
```

`ibsen/pruefliste.html` (open in a browser) goes through `persons_check.csv` and the unsure automatic matches (duplicates, other candidates without a theatre occupation): candidates with links to the PMB, the person's roles in IbsenStage, keys `1`–`9` (candidate), `N` (new), `L` (later). Decisions are kept in the browser and exported as `persons_decisions.csv`; put that file into `ibsen/data/pmb/import/` and rerun `ibsen/make_pmb_csv.py`, which moves the persons to `persons_uri.csv` (`matched_by` „von Hand“) or `persons_new.csv`.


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
