#!/usr/bin/env python3
"""Keep the raw GameChanger CSVs in Supabase (private) instead of in this public repo.

  python3 scripts/csv_sync.py --pull    download every CSV from Supabase into data/csv/ (not committed)
  python3 scripts/csv_sync.py --seed    one-off: upload the CSVs currently in data/csv/ to Supabase

Needs SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (GitHub repo secrets). The table `private_csv` has no
website access at all, so only this server-side job can read or write it.
"""
import json, os, re, sys, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

CSV_DIR = Path(__file__).resolve().parent.parent / "data" / "csv"
NAME_RE = re.compile(r"^(season|game[0-9]+)\.csv$")


def call(method, path, body=None, prefer=None):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/" + path
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    headers = {"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"}
    if prefer:
        headers["Prefer"] = prefer
    req = urllib.request.Request(url, method=method, headers=headers,
                                 data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else []
    except urllib.error.HTTPError as e:
        sys.exit(f"Supabase said {e.code} for {path}: {e.read().decode()[:300]}")


def pull():
    rows = call("GET", "private_csv?select=name,content")
    if not any(r["name"] == "season.csv" for r in rows):
        sys.exit("No season.csv in Supabase private_csv, refusing to continue with no data.")
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    for old in CSV_DIR.glob("*.csv"):
        old.unlink()
    for r in rows:
        if NAME_RE.match(r["name"]):
            (CSV_DIR / r["name"]).write_text(r["content"], newline="")
    print(f"pulled {len(rows)} CSV files into {CSV_DIR}")


def seed():
    now = datetime.now(timezone.utc).isoformat()
    rows = [{"name": p.name, "content": p.read_text(), "updated_at": now}
            for p in sorted(CSV_DIR.glob("*.csv")) if NAME_RE.match(p.name)]
    if not rows:
        sys.exit("No CSV files found in data/csv/ to upload.")
    call("POST", "private_csv?on_conflict=name", rows, "resolution=merge-duplicates,return=minimal")
    print(f"uploaded {len(rows)} CSV files")


if __name__ == "__main__":
    if "--pull" in sys.argv:
        pull()
    elif "--seed" in sys.argv:
        seed()
    else:
        sys.exit(__doc__)
