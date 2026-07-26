# playrate

A dashboard that answers one question — **which game should I finish next, and why?** — using your own Backloggd shelves, your Steam history, and the pooled experience of everyone who has finished the same games.

It is not a tracker. There are plenty of those. It is an argument, built from your data, about why your backlog isn't shrinking and which single change would do the most about it.

Run `playrate collect && playrate serve` to see it. The page leads with a save slot — one game, its hours, its completion, when you last touched it — because that is the screen every game already shows you before you press continue.

## What it actually tells you

- **Finish next: one game.** The one closest to done, not the newest or the best-reviewed — because effort rises as a goal gets nearer.
- **Why finishing is slow.** Little's Law applied to your backlog: with four games on the go and a finish rate of six a year, the average game takes 7.7 months. Holding two at a time would make it 3.8 — without playing an extra hour.
- **When you'll actually finish it**, from your measured pace and the median completion time, calibrated by how much longer *you* take than most people.
- **Where you give up.** "You typically stop at 19% of a game, after 4.7 hours" is a specific, checkable habit rather than a vague sense of guilt. It also lists the abandoned games you were nearly finished with.
- **What can't be finished.** Fighting games, roguelikes and live-service games are detected and excluded, so they don't quietly wreck every completion statistic.

Every figure carries the number of observations behind it, and anything thin is visibly marked as thin. There is a **Method** section on the page listing the research each claim rests on — including the places the evidence is weaker than the confident tone suggests. See [docs/SCIENCE.md](docs/SCIENCE.md).

## Install

```bash
git clone https://github.com/<you>/playrate
cd playrate
pip install -r requirements.txt
python -m playwright install chromium
```

Python 3.10+.

## Set up

```bash
playrate setup --steam-api-key <key> --steam-id <64-bit id>
playrate login          # opens a browser; sign in to Backloggd once
```

- Steam key: <https://steamcommunity.com/dev/apikey>. Your profile's **Game details** must be Public.
- `login` saves cookies to `~/.playrate/backloggd_state.json`. Backloggd has no API and no export, so the only way to read your own data back is to render the site as you.
- If you already use the companion [steamlog](https://github.com/) auto-logger, playrate reuses its Steam credentials and Backloggd session automatically.
- IGDB genres are optional: `playrate setup --igdb-client-id <id> --igdb-client-secret <secret>` (free, via Twitch).

## Use

```bash
playrate collect     # fetch everything, save a snapshot, build the dashboard
playrate serve       # open it at http://127.0.0.1:8777
```

`collect` takes a few minutes the first time, mostly HowLongToBeat lookups; those are cached for 30 days, so later runs are quick. `playrate build` recomputes the dashboard from the last snapshot without touching the network.

Other commands:

| Command | What it does |
|---|---|
| `playrate status` | configuration, last run, per-source counts and errors |
| `playrate probe` | dump what the Backloggd scraper currently sees, with saved HTML |
| `playrate cache hltb` | clear cached third-party lookups |
| `playrate publish` | push the dashboard to GitHub Pages (see below) |

Tune the analysis in `~/.playrate/config.json`: `wip_target` (how many games you want in flight), `stall_days`, `exclude`, and `hltb_overrides` for titles the fuzzy matcher gets wrong.

## Your data stays yours

Personal data lives in `~/.playrate`, deliberately outside the repo, and `.gitignore` excludes the built dashboard data. Cloning or pushing this repo cannot leak your library.

`publish` is the only command that moves anything anywhere. It builds a single self-contained HTML file, tells you exactly what is about to become public — how many games, how many hours, which notes — and requires you to type `publish` to confirm. It pushes to an orphan `gh-pages` branch via a temporary worktree, so `main` never carries your data and your working tree is never touched.

```bash
gh repo create playrate --public --source . --push
playrate publish
```

A published commit stays in that branch's history even if you delete the file afterwards. If that isn't what you want, just use `playrate serve` — everything works locally.

## How it fits together

```
sources/          one adapter per service, each returning rows of the shared model
  backloggd.py    Playwright scrape: shelves, ratings, journal (no API exists)
  steam.py        GetOwnedGames + achievements — the decade of history
  hltb.py         completion times: the outside view
  igdb.py         genres (optional)
  steamlog.py     imports the companion logger's queue, if present
model.py          Game / PlaySession + the canonical title matching that joins them
metrics/          one module per question, each reporting its own confidence
  outcome.py      finished / dropped / in progress / endless
  playrate.py     velocity, session shape, day-of-week, discovery ratio
  wip.py          Little's Law
  forecast.py     reference-class completion forecasting
  coach.py        the ranking and the if-then plan
pipeline.py       collect (network) → snapshot → build (pure) → insights.json
web/              the dashboard: hand-rolled SVG, no framework, no CDN
```

`collect` and `build` are separate on purpose: the analysis can be reworked without re-scraping anything.

Snapshots are kept per run in `~/.playrate/history/`. Nothing records *when* a game moved from Playing to Played, so today the finish rate is inferred from progress; once there are a few months of snapshots it can be measured directly.

## Known limits

- **Backloggd exposes only four shelf filters** — playing, played, backlog, wishlist. Its richer per-log statuses (Completed, Retired, Shelved) aren't addressable from a URL; asking for one silently returns your entire library. playrate detects that case and refuses to import rather than mislabel 200 games.
- **Nothing records play *times*, only dates.** So there is no hour-of-day analysis; day-of-week is real and is what the if-then plan uses.
- **"Finished" is inferred**, since almost nobody marks completion. A game counts as finished at 80% of its median completion time, or 60% of achievements when no time exists.
- **Play-rate figures only reach back as far as your journal.** Steam supplies a decade of last-played dates, which is enough to date when games *stopped*, not when they started.
- Scraping breaks when a site redesigns. `playrate probe` exists to make that a ten-minute fix; all selectors live in one dict.

## Development

```bash
pip install pytest && python -m pytest tests -q
```

Tests cover the title matching, the Backloggd date-carry parsing, and the metrics maths. Several of them are regressions for bugs that shipped wrong numbers to the dashboard — the comments say which.

## Licence

MIT.
