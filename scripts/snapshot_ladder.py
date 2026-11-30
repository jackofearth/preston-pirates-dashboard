#!/usr/bin/env python3
"""Save GameDay's ladder each time a round is complete, so the site can hold the ladder at the last good round
if GameDay later disagrees with GameChanger about one of our results.

Runs after scrape_gameday.py and build_stats.py. Writes data/ladder_snapshots.json.
A round's snapshot is taken only when: it is the latest round with any result, every match in it is final or
washed out, and none of our results in it is in dispute (listed in config gamechanger_score_rounds with a
different score, or a different winner from the GameChanger CSV).
    python3 scripts/snapshot_ladder.py --test
"""
import json, sys
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "data"
sign = lambda x: (x > 0) - (x < 0)


def round_to_snapshot(gd, stats, cfg, team):
    ms = gd["matches"]
    played = [m["round"] for m in ms if m["status"] != "upcoming"]
    if not played:
        return None
    r = max(played)
    if any(m["status"] == "upcoming" for m in ms if m["round"] == r):
        return None
    games = {g["game"]: g for g in stats.get("games", [])}
    for m in ms:
        if m["round"] != r or m["status"] != "final" or team not in (m["home"], m["away"]) or r not in games:
            continue
        t = games[r].get("totals", {})
        us, them = t.get("batting", {}).get("R"), t.get("pitching", {}).get("R")
        if us is None or them is None:
            continue
        home = m["home"] == team
        gu, gt = (m["home_score"], m["away_score"]) if home else (m["away_score"], m["home_score"])
        if sign(gu - gt) != sign(us - them) or (r in cfg.get("gamechanger_score_rounds", []) and (gu, gt) != (us, them)):
            return None
    return r


def self_test():
    gd = {"matches": [
        {"round": 1, "status": "final", "home": "Preston", "away": "X", "home_score": 5, "away_score": 4},
        {"round": 2, "status": "final", "home": "Preston", "away": "X", "home_score": 10, "away_score": 9},
        {"round": 2, "status": "no_result", "home": "A", "away": "B"},
        {"round": 3, "status": "upcoming", "home": "A", "away": "B"}]}
    st = {"games": [{"game": 1, "totals": {"batting": {"R": 5}, "pitching": {"R": 4}}},
                    {"game": 2, "totals": {"batting": {"R": 9}, "pitching": {"R": 10}}}]}
    assert round_to_snapshot(gd, st, {}, "Preston") is None          # round 2 disputed
    st["games"][1]["totals"] = {"batting": {"R": 10}, "pitching": {"R": 9}}
    assert round_to_snapshot(gd, st, {}, "Preston") == 2             # agrees
    gd["matches"][2]["status"] = "upcoming"
    assert round_to_snapshot(gd, st, {}, "Preston") is None          # round not complete
    print("snapshot self-test OK")


def main():
    if "--test" in sys.argv:
        return self_test()
    gd = json.loads((D / "gameday.json").read_text())
    stats = json.loads((D / "stats.json").read_text())
    cfg = json.loads((D / "config.json").read_text())
    r = round_to_snapshot(gd, stats, cfg, cfg["team"])
    if r is None:
        print("no snapshot taken (latest round incomplete or disputed)")
        return
    f = D / "ladder_snapshots.json"
    snaps = json.loads(f.read_text()) if f.exists() else {"rounds": {}}
    new = {"uploaded": gd.get("uploaded"), "ladder": gd["ladder"]}
    if snaps["rounds"].get(str(r)) != new:
        snaps["rounds"][str(r)] = new
        f.write_text(json.dumps(snaps, indent=1) + "\n")
        print(f"saved ladder snapshot after round {r}")
    else:
        print(f"snapshot for round {r} unchanged")


if __name__ == "__main__":
    main()
