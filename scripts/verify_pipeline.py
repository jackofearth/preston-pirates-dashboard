#!/usr/bin/env python3
"""Safety checks for the data pipeline. Stdlib only.

  python3 scripts/verify_pipeline.py --self-test   # proves the checks catch deliberately broken data (offline)
  python3 scripts/verify_pipeline.py --pre         # BEFORE upload: is the freshly built data sane?
  python3 scripts/verify_pipeline.py --post        # AFTER upload: does Supabase hold exactly what was built?

--pre and --post read data/*.json (built earlier in the same run). --post, and the "did anything go
backwards" part of --pre, also read Supabase with SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY (GitHub secrets).

Any failure exits non-zero. In the hourly workflow --pre runs before the upload, so a bad build stops
the upload and the site keeps showing the last good data; the existing "failed 6 times in a row" alert
then tells you. --post catches an upload that did not land intact.
"""
import json, os, sys, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"

# Counting stats where team total must equal the sum of the players. (Runs are left out on purpose:
# GameChanger's own season row can disagree with its player rows, build_stats already reports that.)
BAT_SUMS = ["PA", "AB", "H", "BB", "SO", "RBI", "HR", "SB"]
PIT_SUMS = ["BF", "#P", "SO", "BB", "H"]


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def check_build(stats, gd):
    """Return a list of problems found in a freshly built stats dict and GameDay dict (empty = fine)."""
    bad = []
    season = stats.get("season") or {}
    players, games = season.get("players") or [], stats.get("games") or []
    if not players:
        bad.append("no players in the season stats")
    if not games:
        bad.append("no games in the stats")
    nums = [g.get("game") for g in games]
    if len(nums) != len(set(nums)):
        bad.append(f"duplicate game numbers: {nums}")

    def sums(label, plist, totals):
        for sec, keys in (("batting", BAT_SUMS), ("pitching", PIT_SUMS)):
            for k in keys:
                have, want = num(totals.get(sec, {}).get(k)), sum(num(p.get(sec, {}).get(k)) for p in plist)
                if abs(have - want) > 1e-6:
                    bad.append(f"{label}: team {sec} {k} is {have} but the players add up to {want}")

    sums("season", players, season.get("totals") or {})
    for g in games:
        sums(f"game {g.get('game')}", g.get("players") or [], g.get("totals") or {})
    for p in players:
        b = p.get("batting", {})
        ab, h, avg = num(b.get("AB")), num(b.get("H")), b.get("AVG")
        if ab > 0 and isinstance(avg, (int, float)) and abs(avg - h / ab) > 0.0011:
            bad.append(f"{p.get('name')}: AVG {avg} does not match H/AB {h}/{ab}")
        if ab > 0 and not isinstance(avg, (int, float)):
            bad.append(f"{p.get('name')}: AVG missing")
    season_gp = num((season.get("totals") or {}).get("batting", {}).get("GP"))
    if games and season_gp != len(games):
        bad.append(f"season GP is {season_gp} but there are {len(games)} games")
    if not (gd.get("matches") or []):
        bad.append("GameDay has no matches")
    if not (gd.get("ladder") or []):
        bad.append("GameDay has no ladder")
    if not gd.get("uploaded"):
        bad.append("GameDay has no 'uploaded' timestamp")
    return bad


def same(a, b, path="", tol=1e-9):
    """Deep compare, treating 1 and 1.0 as equal; returns list of differences."""
    if isinstance(a, bool) or isinstance(b, bool):
        return [] if a == b else [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return [] if abs(a - b) <= tol else [f"{path}: {a} != {b}"]
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}/{k}: only on one side")
            else:
                out += same(a[k], b[k], f"{path}/{k}", tol)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in same(x, y, f"{path}[{i}]", tol)]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def expected_rows(stats, gd, cfg, snaps, venues):
    """What should be in Supabase, built the same way push_to_supabase.py builds it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import push_to_supabase as P
    return P.build()


def get(table, query="select=*"):
    url = os.environ["SUPABASE_URL"].rstrip("/") + f"/rest/v1/{table}?{query}"
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    req = urllib.request.Request(url, headers={"apikey": key, "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"Supabase said {e.code} reading {table}: {e.read().decode()[:300]}")


def check_not_backwards(stats, gd):
    """Compare with what the site currently serves: games, players and fixtures should never shrink."""
    bad = []
    old_games = len(get("team_totals", "select=scope&scope=like.game-*"))
    old_players = len(get("season_stats", "select=player_id"))
    if len(stats["games"]) < old_games:
        bad.append(f"new build has {len(stats['games'])} games, the live site has {old_games}")
    if len(stats["season"]["players"]) < old_players:
        bad.append(f"new build has {len(stats['season']['players'])} season players, the live site has {old_players}")
    ov = get("public_overview", "select=data&id=eq.1")
    if ov:
        old = ov[0]["data"].get("gameday", {})
        if len(gd.get("matches", [])) < 0.8 * len(old.get("matches", [])):
            bad.append(f"GameDay matches dropped from {len(old.get('matches', []))} to {len(gd.get('matches', []))}")
        if old.get("ladder") and not gd.get("ladder"):
            bad.append("GameDay ladder disappeared")
    return bad


def check_uploaded(players, season, games, totals, config_rows, overview):
    """Read Supabase back and compare with what was just built."""
    bad = []
    pl = {r["id"]: (r["first_name"], r["last_name"]) for r in get("players")}
    got_season = {pl[r["player_id"]]: r["stats"] for r in get("season_stats")}
    got_games = {(r["game_no"], pl[r["player_id"]]): r["stats"] for r in get("game_stats")}
    want_season, want_games = dict(season), {(n, k): s for n, k, s in games}
    if len(got_season) != len(want_season):
        bad.append(f"season rows: Supabase has {len(got_season)}, expected {len(want_season)}")
    if len(got_games) != len(want_games):
        bad.append(f"game rows: Supabase has {len(got_games)}, expected {len(want_games)}")
    for k, s in want_season.items():
        d = same(s, got_season.get(k), f"season {k}")
        bad += d[:3]
    for k, s in want_games.items():
        d = same(s, got_games.get(k), f"game {k}")
        bad += d[:3]
    got_tot = {r["scope"]: r["totals"] for r in get("team_totals")}
    for t in totals:
        bad += same(t["totals"], got_tot.get(t["scope"]), f"totals {t['scope']}")[:3]
    got_cfg = {r["key"]: r["value"] for r in get("site_config")}
    for c in config_rows:
        bad += same(c["value"], got_cfg.get(c["key"]), f"config {c['key']}")[:3]
    ov = get("public_overview", "select=data,updated_at&id=eq.1")
    if not ov:
        bad.append("public_overview row missing")
    else:
        for part in ("gameday", "config", "venues", "ladder_snapshots", "stats"):
            bad += same(overview[part], ov[0]["data"].get(part), f"overview.{part}")[:3]
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(ov[0]["updated_at"])).total_seconds()
        if age > 600:
            bad.append(f"public_overview was last written {int(age)} seconds ago, not just now")
    # the player lists must never leak into the public blob
    if any(g.get("players") for g in (ov[0]["data"]["stats"].get("games") or [])) or ov[0]["data"]["stats"]["season"].get("players"):
        bad.append("public_overview contains individual player stats")
    return bad


def self_test():
    """Feed the checks good data, then deliberately broken data, and make sure each break is caught."""
    import copy
    stats, gd = json.loads((D / "stats.json").read_text()), json.loads((D / "gameday.json").read_text())
    ok = []

    def expect(name, problems, should_fail):
        passed = bool(problems) == should_fail
        ok.append(passed)
        print(("PASS" if passed else "FAIL"), "-", name, ("" if passed else f"-> {problems[:2]}"))

    expect("real data is accepted", check_build(stats, gd), False)
    s = copy.deepcopy(stats); s["season"]["players"][0]["batting"]["H"] += 5
    expect("a player's hits changed so totals no longer add up", check_build(s, gd), True)
    s = copy.deepcopy(stats); s["season"]["players"][1]["batting"]["AVG"] = 0.999
    expect("a batting average that disagrees with H/AB", check_build(s, gd), True)
    s = copy.deepcopy(stats); s["games"][2]["players"].pop()
    expect("a player missing from one game", check_build(s, gd), True)
    s = copy.deepcopy(stats); s["games"].append(copy.deepcopy(s["games"][0]))
    expect("a game counted twice", check_build(s, gd), True)
    s = copy.deepcopy(stats); s["season"]["players"] = []
    expect("empty player list", check_build(s, gd), True)
    g = copy.deepcopy(gd); g["ladder"] = []
    expect("GameDay ladder empty", check_build(stats, g), True)
    g = copy.deepcopy(gd); g["matches"] = []
    expect("GameDay fixtures empty", check_build(stats, g), True)
    expect("same() ignores 1 vs 1.0", same({"a": 1}, {"a": 1.0}), False)
    expect("same() catches a changed number", same({"a": {"b": [1, 2]}}, {"a": {"b": [1, 3]}}), True)
    if not all(ok):
        sys.exit("self-test FAILED")
    print(f"self-test passed ({len(ok)} checks)")


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--self-test":
        return self_test()
    stats = json.loads((D / "stats.json").read_text())
    gd = json.loads((D / "gameday.json").read_text())
    if arg == "--pre":
        bad = check_build(stats, gd)
        if "SUPABASE_URL" in os.environ:
            bad += check_not_backwards(stats, gd)
        else:
            print("(no Supabase credentials here: skipped the 'did anything go backwards' check)")
    elif arg == "--post":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import push_to_supabase as P
        players, season, games, totals, config_rows, overview, _now = P.build()
        bad = check_uploaded(players, season, games, totals, config_rows, overview)
    else:
        sys.exit(__doc__)
    if bad:
        print(f"{arg[2:]} check FAILED ({len(bad)} problems):")
        for b in bad[:25]:
            print("  -", b)
        sys.exit(1)
    print(f"{arg[2:]} check passed")


if __name__ == "__main__":
    main()
