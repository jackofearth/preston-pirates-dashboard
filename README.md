# Preston Pirates dashboard

Team overview and trends, a personal My stats page, leaders, season stats, fixtures and ladder for the Preston Pirates (VSBL Regional North East 2026/27). A static site on GitHub Pages. `index.html` reads everything from Supabase: the Team Overview (including its team-level Trends) is public, the other tabs need an approved Google or Apple login (see `Resources/Dev Learning/Supabase.md` in Jack's vault for the setup and decisions). **Player stats are not stored in this repo**: the raw GameChanger CSVs live in a private Supabase table (`private_csv`), and the stats built from them go straight to Supabase.

## Adding a new game (GameChanger stats)

1. In GameChanger, export the **season stats** CSV and the **game stats** CSV for the new game.
2. Give them to Claude (or insert them yourself in the Supabase SQL editor): each file is one row in `public.private_csv` with `name` = `season.csv` (replaces the old one) or `gameN.csv` (N = the round number; game 5 is `game5.csv`; skip washed-out rounds) and `content` = the whole file as text. `insert into public.private_csv (name, content) values ('game11.csv', $csv$...file text...$csv$) on conflict (name) do update set content = excluded.content, updated_at = now();`
3. Run **Actions > Refresh GameDay data > Run workflow**. It pulls the CSVs, runs `scripts/build_stats.py` (which checks that every game adds up to the season totals and refuses to build if it doesn't), and pushes the result to Supabase. The next scheduled refresh does the same, so a new file also appears by itself within the hour or the next scheduled run.

The CSVs are never committed here (`data/csv/` and `data/stats.json` are in `.gitignore`). To build locally you need them in `data/csv/` (e.g. `python3 scripts/csv_sync.py --pull` with `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` set), then `python3 scripts/build_stats.py`.

The game file must be a single game (GP 1), exported at the same time as the season file. A season export saved as a game file will not add up and the build will stop.

## Fixtures, results and ladder (GameDay)

`.github/workflows/refresh-gameday.yml` runs `scripts/scrape_gameday.py` every hour at :07 from Saturday 12:07pm to Tuesday 8:07pm Melbourne time, and twice a day (8:07am and 8:07pm) for the rest of the week and commits `data/gameday.json` (public GameDay information) before building the private stats and pushing everything to Supabase (`scripts/push_to_supabase.py`). After the scraper self-test it also checks forfeit winners against GameDay's ladder. The window is set in UTC for Melbourne summer time (+11), so it slides an hour when daylight saving ends in April 2027. An alert issue is raised after 6 failed runs in a row. If GameDay blocks GitHub's servers the job fails and the old data stays. You can also run the workflow by hand from the Actions tab. **These are the times the schedule asks for, not guarantees:** GitHub treats scheduled runs as best effort. Measured over 40 runs (Dec 2026), it started the job every 3 to 14 hours inside the Saturday to Tuesday window and up to about 26 hours outside it, with no failures. After a game, start it by hand: Actions > Refresh GameDay data > Run workflow.

The scraper reads the match list GameDay embeds in the page (`var matches = [...]`), not the rendered text. "Washed Out" matches are not counted in the record; 0-0 results with a winner are shown as forfeits.

**GameDay data quirks (learned the hard way).** GameDay's `WinnerID` is a number and `HomeID` is text, so compare them as strings. For a forfeit GameDay's ladder gives the winner 9 runs For and adds nothing to anyone's Against (the playing conditions say 0-9). Results can be missing or briefly wrong (a forfeit placeholder was later replaced by the real score), so refresh before reasoning about the ladder, and treat un-entered games as unknown rather than assuming a winner. The scraper's self-test (`--test`) uses the real ID types, and every refresh recounts standings from the match list and corrects forfeit winners if they disagree with the ladder.

## Overview page notes

- **Next game rolls over 3 hours after the start time** (`GAME_HOURS` in `index.html`). Once a game's GameChanger file is added, Last game shows that score straight away, labelled "score from GameChanger, not yet on GameDay" (before the file is in it says "Result pending"), and the record counts it. GameDay's own score replaces it as soon as GameDay posts one, even if it differs. The ladder only changes when GameDay has the result.
- **Forecast** on the next-game card comes straight from the browser to [Open-Meteo](https://open-meteo.com/) (free, no key, about 16 days ahead). It uses the venue coordinates from `data/venues.json`. Rain is the total from 12 hours before the start to halfway through a 2-hour game. If the request fails the forecast is simply hidden.
- My stats opens with a Last game card: a short celebratory note for each player written by Claude after each CSV (table `player_game_notes`), with the basic stat line underneath.
- Last game shows that game's team AVG, QAB%, FIP and S% from its `gameN.csv`.
- The next-game card on Team Overview has a "Scouting report" link that opens a report on the opponent (`scoutHtml` in `index.html`). Everyone sees GameDay results: home and away record, then their last five games. Approved users also see "Our games against them" (table `scouting_notes`, approved-only via RLS): plain-English notes organised by meeting, comparing our stats and theirs with the usual, written by hand shortly before a game against a team we have met, with GameChanger figures trusted over GameDay if they disagree. Everything is shown from the opponent's side (green = doing well for them, red = not), and the ladder chip is green when they sit above us and red when below. Forfeits and washouts are not counted as games. No footnotes.
- Team logos (`assets/teams/*.png`, 96px) are GameDay's own crests from the new GameDay results site (`gameday-app-api.mygameday.app/api/logos/t/<id>`; the old GameDay pages have none). They are matched by GameDay team name in `TLOGO` in `index.html` and shown on Overview (next and last game), My stats (last game) and the whole Ladder tab (not the game log). Logos sit straight on the page with no white tile, as on GameDay; the Greensborough one has its white background made transparent. A team with no entry just shows no logo. For a new team, download its logo, resize to 96px, save it in `assets/teams/` and add it to `TLOGO`. Waverley Black and Red share one club logo, as do Malvern Red and Blue, and Diamond Creek and S5.
- Leaders only ranks players with enough data (`MINS` in `index.html`): 1.5 plate appearances per team game for batting, 2 batters faced per team game for pitching, where team games = games with stats. Others sit under a dashed "More data needed" line, unranked, ordered by their stat; the cards carry no explanation of the minimum (Jack removed it). K/BB counts no walks as one walk (no ∞).

## Publishing

Settings → Pages → Deploy from a branch → `main` / root.

## Local preview

```
python3 -m http.server
```

## Pipeline safety checks

`scripts/verify_pipeline.py` runs inside every refresh:

- `--self-test` feeds the checks deliberately broken data and fails unless each break is caught.
- `--pre` runs before anything is uploaded: team totals must equal the sum of the players, batting averages must match hits/at-bats, no game or player may go missing, GameDay must have fixtures and a ladder, and nothing may shrink compared with what the site serves now. A failure stops the upload, so the site keeps the last good data.
- `--post` runs after the upload: it reads Supabase back and confirms every row equals what was built, and that no individual player stats leaked into the public overview.

A failing refresh feeds the existing "failed 6 times in a row" alert issue.

## Logins and player links

Google or Apple login, then an admin approves each person (Admin tab). Waiting and approved people each have a Remove button that opens one choice card: Remove access (keeps them out, restorable) or Delete permanently (`admin_delete_user`, works on any non-admin person other than yourself; they can sign up again as new), or they are approved straight away when their login name exactly matches one unlinked player (shown as "matched by name" for the admin to check). Admins also get a "View as" menu at the top of My stats to look at any player's page (in-memory only, resets on reload). Each approved account can link to one player, and each player can be linked to only one account (a unique index in the database). The first link is free (auto-match, confirm or pick; players already linked elsewhere are skipped). After that only an admin can change it: the person uses "Request a player change" and the admin approves or declines on the Admin tab, or sets the player directly. People who have been removed show in a Removed card with Restore access and Delete. Delete permanently erases their login and profile (a confirmation says so); it is only allowed for people already removed, never for admins or yourself, and is enforced by the database function `admin_delete_user`. A deleted person who logs in again appears as a new person waiting for approval. Supabase holds the rules (`profiles`, `player_change_requests`, and the functions `claimed_players`, `decide_player_request`, `admin_set_player`); the website only calls them. Details are in Jack's vault: `Areas/Sport/Baseball/team dashboard/Logins and My stats.md`.
