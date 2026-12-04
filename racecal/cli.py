"""Command line entry point.

    python -m racecal.cli update f1 --season 2027      # one series -> data/2027/f1.json
    python -m racecal.cli update all --season 2027     # every series that has a source
    python -m racecal.cli ics --season 2026 2027       # public/ics/*.ics, one feed per series
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from racecal import ics, pipeline, store
from racecal.adapters.base import Context
from racecal.circuits import CircuitRegistry

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "public"


def make_context() -> Context:
    return Context(root=ROOT, circuits=CircuitRegistry.load(ROOT / "sources" / "circuits.yaml"))


def cmd_update(args: argparse.Namespace) -> int:
    ctx = make_context()
    targets = list(pipeline.SOURCES) if args.series == "all" else [args.series]
    failed = 0
    try:
        for sid in targets:
            try:
                result = pipeline.run(sid, args.season, ctx)
            except Exception as exc:
                failed += 1
                print(f"{sid} {args.season}: FAILED ({type(exc).__name__}: {exc}); existing file kept")
                continue
            if result is None:
                if args.series != "all":
                    print(f"{sid} {args.season}: no source has data for this season yet")
                continue
            path, changed = store.write_season(DATA_DIR, sid, args.season, result.source, result.events)
            print(f"{sid} {args.season}: {len(result.events)} events, {changed} new/changed "
                  f"[{result.source}] -> {path.relative_to(ROOT)}")
    finally:
        ctx.close()
    for w in ctx.warnings:
        print(f"  warning: {w}")
    return 1 if failed else 0


def cmd_ics(args: argparse.Namespace) -> int:
    seasons = sorted(set(args.season))
    series = store.load_series(DATA_DIR)
    out = OUT_DIR / "ics"
    out.mkdir(parents=True, exist_ok=True)
    everything = []
    feeds: list[tuple[str, str]] = []
    for sid, s in series.items():
        pairs = []
        for season in seasons:
            sf = store.load_season(store.season_path(DATA_DIR, season, sid))
            if sf is not None:
                pairs += [(s, e) for e in sf.events]
        everything += pairs
        if not pairs or sid == "specials":  # the specials series only feeds specials.ics
            continue
        (out / f"{sid}.ics").write_text(ics.build_calendar(s.shortName, pairs), encoding="utf-8", newline="")
        feeds.append((sid, s.name))
        print(f"wrote ics/{sid}.ics ({sum(len(e.sessions) for _, e in pairs)} sessions, seasons {seasons})")
    specials = [(s, e) for s, e in everything if e.is_special]
    if specials:
        (out / "specials.ics").write_text(ics.build_calendar("Crown Jewels", specials), encoding="utf-8", newline="")
        print(f"wrote ics/specials.ics ({len(specials)} events)")
        feeds.append(("specials", "Crown Jewel Races (Le Mans, Daytona, Indy 500, ...)"))
    _copy_data(seasons)
    _write_index(feeds)
    return 0


def _copy_data(seasons: list[int]) -> None:
    dest = OUT_DIR / "data"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DATA_DIR / "series.json", dest / "series.json")
    files: dict[str, list[str]] = {}
    for season in seasons:
        src = DATA_DIR / str(season)
        if src.is_dir():
            shutil.copytree(src, dest / str(season), dirs_exist_ok=True)
            files[str(season)] = sorted(f.stem for f in src.glob("*.json"))
    index = {"seasons": seasons, "files": files, "generatedAt": datetime.now(timezone.utc).isoformat()}
    (dest / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


def _write_index(feeds: list[tuple[str, str]]) -> None:
    items = "\n".join(
        f'    <li><a class="sub" data-feed="ics/{sid}.ics" href="ics/{sid}.ics">{html.escape(name)}</a></li>'
        for sid, name in feeds)
    repo = os.environ.get("GITHUB_REPOSITORY")
    source_link = (f' <a href="https://github.com/{html.escape(repo)}#license">Source and licenses</a>.'
                   if repo else "")
    (OUT_DIR / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>racecal feeds</title>
<style>body{{font-family:-apple-system,system-ui,sans-serif;max-width:32rem;margin:2rem auto;padding:0 1rem;line-height:1.5}}
li{{margin:.6rem 0}}a{{color:#d40000}}small{{color:#666}}</style></head>
<body><h1>racecal</h1>
<p>Tap a series on your iPhone to subscribe in Calendar. Times show in your own time zone.</p>
<ul>
{items}
</ul>
<p><small>Updated automatically every few hours. Unofficial; not affiliated with any series.<br>
Data: F1 from <a href="https://github.com/jolpica/jolpica-f1">Jolpica-F1</a> (<a href="https://creativecommons.org/licenses/by-nc-sa/4.0/">CC BY-NC-SA 4.0</a>), F2/F3 from <a href="https://github.com/sportstimes/f1">f1calendar.com</a> (MIT), others from official calendars. {source_link}</small></p>
<script>
for (const a of document.querySelectorAll("a.sub")) {{
  a.href = new URL(a.dataset.feed, location.href).href.replace(/^https?:/, "webcal:");
}}
</script></body></html>
""", encoding="utf-8")
    print(f"wrote index.html ({len(feeds)} feeds)")


def main() -> None:
    p = argparse.ArgumentParser(prog="racecal")
    sub = p.add_subparsers(required=True)

    u = sub.add_parser("update", help="fetch series data and write season files")
    u.add_argument("series", choices=["all", *pipeline.SOURCES])
    u.add_argument("--season", type=int, required=True)
    u.set_defaults(func=cmd_update)

    i = sub.add_parser("ics", help="generate .ics feeds (one file per series, all given seasons)")
    i.add_argument("--season", type=int, nargs="+", required=True, help="e.g. --season 2026 2027")
    i.set_defaults(func=cmd_ics)

    args = p.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
