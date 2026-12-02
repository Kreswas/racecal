# racecal

Backend for a personal motorsport calendar app. Each series has one or more sources that turn
their data (API, open dataset or hand-written YAML) into one shared format; the iOS app and the
`.ics` feeds only read that format.

## Setup

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows (source .venv/bin/activate elsewhere)
pip install -e ".[dev]"
pytest
```

## Usage

```bash
python -m racecal.cli update f2 --season 2027    # one series -> data/2027/f2.json
python -m racecal.cli update all --season 2027   # every series that has data
python -m racecal.cli ics --season 2026 2027     # one feed per series covering both seasons (+ specials.ics)
```

A failing source prints `FAILED`, keeps its previous file, and doesn't stop the other series.

## Where data comes from

`racecal/pipeline.py` lists each series' sources in priority order; the first one with data wins.

| Series | Sources |
|---|---|
| F1 | Jolpica API, then manual |
| F2, F3 | f1calendar dataset on GitHub (sportstimes/f1), then manual |
| WEC | fiawec.com race pages (schema.org data), then manual |
| IMSA | manual only: imsa.com blocks automated requests |
| GT World Challenge Europe | gt-world-challenge-europe.com timetables, then manual |
| DTM | api.dtm.com (the JSON API behind dtm.com), then manual |
| NASCAR Cup | cf.nascar.com race list feed (used by nascar.com's schedule page), then manual |
| Supercars | manual only: supercars.com loads timetables through a private content API |
| IndyCar, Porsche Supercup, Specials | manual |

## Files you edit

```
sources/circuits.yaml            every venue once: name, country, IANA time zone, aliases
sources/<series>/<season>.yaml   hand-written schedules, times in TRACK-LOCAL time
sources/overrides/<season>.yaml  fixes on top of any source (times, cancellations, special tags)
data/series.json                 the series in the lineup
```

The manual format is documented at the top of `racecal/adapters/manual.py`. In short:

```yaml
series: dtm
season: 2027
events:
  - round: 1
    name: Spielberg
    circuit: red_bull_ring
    sessions:
      - {type: race, name: Race 1, start: "2027-05-08 13:30", duration: 1h}
      - {type: race, name: Race 2, date: 2027-05-09}          # time TBC
  - {round: 2, name: Zandvoort, circuit: zandvoort, dates: [2027-05-21, 2027-05-23]}
```

## Format rules

- All stored times are UTC; each circuit carries an IANA time zone for "track time".
- IDs are `<series>-<season>-r<round>-<suffix>` and must never change: they are the `.ics` UIDs.
- `timeConfirmed: false` = date known, time TBC (all-day in calendars).
- "live" is not stored; the app derives it from `startUtc`/`endUtc`.
- An event is special if tagged `special` or if it belongs to the `specials` series.

## Hosting (GitHub Actions + Pages)

`.github/workflows/update.yml` runs every 6 hours (and on every push, and on demand from the
Actions tab). It runs the tests, updates this season and next, commits changed `data/`, builds
`public/` and deploys it to GitHub Pages.

- Feeds: `https://<user>.github.io/<repo>/ics/<series>.ics` (the site's index page has webcal links)
- App data: `https://<user>.github.io/<repo>/data/<season>/<series>.json`
- A failing source still publishes everything else, but marks the run red, so GitHub emails you.
- `data/` is committed on purpose: it is what keeps `updatedAt` stable between runs.

One-time setup: Settings > Pages > Source: GitHub Actions.

## License

The **code** is Copyright (c) 2026 Melih, all rights reserved; see [LICENSE](LICENSE).
Third-party **data** keeps its own license:

| Data | Source | License |
|---|---|---|
| F1 schedules (`data/*/f1.json` from Jolpica, published F1 feed/JSON) | [Jolpica-F1 API](https://github.com/jolpica/jolpica-f1) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): non-commercial, share-alike, see [licenses/](licenses/jolpica-CC-BY-NC-SA-4.0.txt) |
| F2/F3 schedules (`data/*/f2.json`, `f3.json`, test fixture) | [f1calendar.com dataset](https://github.com/sportstimes/f1) by Andrew Yates, Si Jobling, Andy Higgs | MIT, see [licenses/](licenses/f1calendar-MIT.txt) |
| WEC schedules (`data/*/wec.json`, test fixture) | [fiawec.com](https://www.fiawec.com) | Dates and times are facts |
| GT World Challenge Europe schedules (`data/*/gtwce.json`) | [gt-world-challenge-europe.com](https://www.gt-world-challenge-europe.com) | Dates and times are facts |
| DTM schedules (`data/*/dtm.json`) | [dtm.com](https://www.dtm.com) | Dates and times are facts |
| NASCAR schedules (`data/*/nascar-cup.json`) | [nascar.com](https://www.nascar.com) | Dates and times are facts |
| Hand-written schedules (`sources/`) | Official calendar announcements by the series and the FIA | Dates and times are facts |

Because of the Jolpica terms, the F1 data here may only be used non-commercially. Anything
commercial (for example a paid App Store app) would need Jolpica's permission or another F1 source.

## Credits

- **[Jolpica-F1](https://github.com/jolpica/jolpica-f1)**: volunteer-run successor to the Ergast API, source of F1 data.
- **[f1calendar.com / sportstimes/f1](https://github.com/sportstimes/f1)**: open F1, F2, F3 and Formula E schedule data.
- **[motorsport-calendar](https://pypi.org/project/motorsport-calendar/)**: its source code showed where
  several series publish their schedules (no code copied).
- **[IANA Time Zone Database](https://www.iana.org/time-zones)** via [tzdata](https://pypi.org/project/tzdata/), and
  **[timezonefinder](https://github.com/jannikmi/timezonefinder)** for looking up circuit time zones.
- Built with [httpx](https://www.python-httpx.org/), [Pydantic](https://docs.pydantic.dev/),
  [PyYAML](https://pyyaml.org/) and [pytest](https://pytest.org/).

## Disclaimer

racecal is an unofficial personal project. It is not affiliated with, endorsed by, or connected to
Formula 1, the FIA, Formula 2, Formula 3, IndyCar, IMSA, the WEC, SRO, DTM, Supercars, NASCAR or any
other series, team or rights holder. Series names and marks belong to their owners and are used only
to identify the schedules. Times can change at short notice; check official sources before travelling.
