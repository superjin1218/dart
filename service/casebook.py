"""Build a portable, source-dated casebook using the same snapshots as the API."""
import argparse
import base64
import gzip
import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from .store import ROOT, now


def available_dates(value):
    """Collect public evidence cutoffs, without interpreting event dates as disclosure dates."""
    dates = set()
    if isinstance(value, list):
        for row in value:
            dates.update(available_dates(row))
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in {"available", "published", "available_from", "first_available"} and isinstance(item, str):
                day = item[:10]
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                    dates.add(day)
            elif isinstance(item, (dict, list)):
                dates.update(available_dates(item))
    return dates


def snapshot_payload(as_of=None):
    from . import atlas
    end = as_of or now()[:10]
    cases = []
    for summary in atlas.summaries(end):
        ident = summary["id"]
        latest = atlas.detail(ident, end)
        if not latest:
            continue
        dates = sorted(d for d in available_dates([summary, latest]) if d <= end)
        versions = []
        for day in dates:
            view = atlas.detail(ident, day)
            if view and (not versions or versions[-1][1] != view):
                versions.append([day, view])
        cases.append({"id": ident, "latest": latest, "versions": versions})
    return {"as_of": end, "cases": cases}


def _asset_stamp():
    from .case_audit import files as investigation_files
    files = list((ROOT / "research" / "atlas").glob("*.json"))
    files.extend(investigation_files())
    files.extend((ROOT / "web" / name) for name in ("casebook.html", "casebook.css", "casebook.js"))
    return tuple((str(p), p.stat().st_mtime_ns) for p in sorted(files))


@lru_cache(maxsize=3)
def _render(as_of, stamp, today):
    payload = json.dumps(snapshot_payload(as_of), ensure_ascii=False, separators=(",", ":")).encode()
    compressed = bytearray(gzip.compress(payload, mtime=0))
    compressed[9] = 255  # Python 3.11/3.12 otherwise include the compiling OS in the gzip header.
    archive = base64.b64encode(compressed).decode("ascii")
    web = ROOT / "web"
    template = (web / "casebook.html").read_text(encoding="utf-8")
    return (template.replace("/*CASEBOOK_CSS*/", (web / "casebook.css").read_text(encoding="utf-8"))
                    .replace("/*CASEBOOK_JS*/", (web / "casebook.js").read_text(encoding="utf-8"))
                    .replace("CASEBOOK_ARCHIVE", archive))


def html(as_of=None):
    return _render(as_of, _asset_stamp(), now()[:10])


def main():
    parser = argparse.ArgumentParser(description="검색 가능한 오프라인 사건 관계도 HTML 생성")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = html(args.as_of.isoformat() if args.as_of else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(output.encode("utf-8"))
    print(args.output)


if __name__ == "__main__":
    main()
