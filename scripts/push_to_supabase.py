#!/usr/bin/env python3
"""Copy the dashboard's data files into Supabase (idempotent: safe to run repeatedly).

Needs two environment variables (set as GitHub repo secrets, never in this file):
  SUPABASE_URL                e.g. https://xxxx.supabase.co
  SUPABASE_SERVICE_ROLE_KEY   the secret/service_role key (server-side only)

  python3 scripts/push_to_supabase.py --dry-run   # build everything, print counts, send nothing
  python3 scripts/push_to_supabase.py             # upload

What goes where:
  public_overview  one JSON blob that signed-out people can read: GameDay matches/ladder, config,
                   venues, ladder snapshots and TEAM-level totals only (no individual players).
  players, season_stats, game_stats, team_totals, site_config  readable only by approved users.
"""
import json, os, sys, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"
DRY = "--dry-run" in sys.argv


def load(name):
    return json.loads((D / name).read_text())


def build():
    stats, gd, cfg = load("stats.json"), load("gameday.json"), load("config.json")
    snaps = load("ladder_snapshots.json")
    venues = load("venues.json")
    now = datetime.now(timezone.utc).isoformat()

    # one row per player (season roster plus anyone who only appears in a game)
    seen = {}
    for p in stats["season"]["players"] + [p for g in stats["games"] for p in g["players"]]:
        key = (p["first"], p.get("last") or "")
        if key not in seen:
            seen[key] = {"number": str(p.get("number") or ""), "first_name": key[0], "last_name": key[1]}
    players = list(seen.values())

    def blob(p):
        return {"batting": p["batting"], "pitching": p["pitching"]}

    season = [(( p["first"], p.get("last") or ""), blob(p)) for p in stats["season"]["players"]]
    games = [(g["game"], (p["first"], p.get("last") or ""), blob(p)) for g in stats["games"] for p in g["players"]]
    totals = [{"scope": "season", "totals": stats["season"]["totals"], "updated_at": now}] + [
        {"scope": f"game-{g['game']}", "totals": g["totals"], "updated_at": now} for g in stats["games"]]
    config_rows = [{"key": k, "value": stats[k], "updated_at": now} for k in ("glossary", "verification", "note")]

    overview = {
        "stats": {  # same shape the page already uses, with the player lists left empty
            "built": stats.get("built"), "warnings": stats.get("warnings", []),
            "season": {"players": [], "totals": stats["season"]["totals"]},
            "games": [{"game": g["game"], "players": [], "totals": g["totals"]} for g in stats["games"]],
        },
        "gameday": gd, "config": cfg, "venues": venues.get("venues", {}), "ladder_snapshots": snaps,
    }
    return players, season, games, totals, config_rows, overview, now


def call(method, path, rows, prefer):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/" + path
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    req = urllib.request.Request(url, data=json.dumps(rows).encode(), method=method, headers={
        "apikey": key, "Authorization": "Bearer " + key,
        "Content-Type": "application/json", "Prefer": prefer})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return json.loads(body) if body else []
    except urllib.error.HTTPError as e:
        sys.exit(f"Supabase said {e.code} for {path}: {e.read().decode()[:500]}")


def upsert(table, rows, conflict, returning=False):
    pref = "resolution=merge-duplicates," + ("return=representation" if returning else "return=minimal")
    return call("POST", f"{table}?on_conflict={conflict}", rows, pref)


def main():
    players, season, games, totals, config_rows, overview, now = build()
    print(f"players {len(players)} | season rows {len(season)} | game rows {len(games)} | "
          f"team totals {len(totals)} | config {len(config_rows)} | overview {len(json.dumps(overview))//1024} KB")
    if DRY:
        print("dry run: nothing sent")
        return
    ids = {(r["first_name"], r["last_name"]): r["id"]
           for r in upsert("players", players, "first_name,last_name", returning=True)}
    upsert("season_stats", [{"player_id": ids[k], "stats": s, "updated_at": now} for k, s in season], "player_id")
    upsert("game_stats", [{"player_id": ids[k], "game_no": n, "stats": s, "updated_at": now} for n, k, s in games],
           "player_id,game_no")
    upsert("team_totals", totals, "scope")
    upsert("site_config", config_rows, "key")
    upsert("public_overview", [{"id": 1, "data": overview, "updated_at": now}], "id")
    print("done")


if __name__ == "__main__":
    main()
