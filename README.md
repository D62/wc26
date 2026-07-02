# ⚽ WC 2026 · Bracket Tracker

A live knockout bracket, group-stage standings, and top-scorers tracker for the
2026 FIFA World Cup, built as a single-file [Streamlit](https://streamlit.io)
app. No API keys, no build step — point it at ESPN's public scoreboard API and
run.

![Bracket screenshot](screenshot.png)

## Features

- **Live bracket, Round of 32 → Final.** Cards re-derive which winner feeds
  which slot from actual results, since ESPN's own placeholder labels
  ("RD32 W11") follow FIFA's official match numbering rather than the
  position a team ends up occupying in the visual tree. Includes the 3rd
  place playoff.
- **Click any match for a full detail page** — score, kickoff time, a stadium
  photo, and the goal/card timeline with each player's photo next to their
  name.
- **Groups tab** with auto-computed standings (W/D/L/GD/Pts, highlighting the
  top 2 per group plus the 8 best third-placed teams) and every match grouped
  by matchday.
- **Top scorers** leaderboard with player photos.
- **Follows your Streamlit theme** — light/dark, whichever you have active —
  since the whole UI is built from native Streamlit widgets rather than
  injected HTML/CSS.
- Live matches, scores, and events refresh automatically (30s cache) or on
  demand with the Refresh button.

## Data sources

Everything comes from ESPN's public (unofficial, unauthenticated) soccer
API, with a couple of small fallbacks for images:

| Data                     | Source                                             |
| ------------------------ | --------------------------------------------------- |
| Fixtures, scores, events | ESPN scoreboard API                                  |
| Top scorers              | ESPN statistics API                                  |
| Stadium photos           | Wikipedia (via venue name)                           |
| Player photos            | ESPN headshot → TheSportsDB → Wikipedia, first hit wins |

This is an unofficial project, not affiliated with FIFA or ESPN. ESPN's API
is unauthenticated and undocumented, so it can change or go away without
notice — and since the 2026 tournament hasn't happened yet, fixtures/groups
reflect whatever ESPN currently has published, which may still change before
kickoff.

## Running locally

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate      # .venv\Scripts\activate on Windows
pip install -r requirements.txt
streamlit run app.py
```

Then open the local URL Streamlit prints (typically http://localhost:8501).

## Deploying

This is a stock Streamlit app with no secrets or external services to
configure, so it deploys as-is to
[Streamlit Community Cloud](https://streamlit.io/cloud) (or any host that
can run `streamlit run app.py`) — point it at this repo with `app.py` as the
entrypoint.

## Project structure

```
app.py             # the entire app: data fetching, parsing, and UI
requirements.txt   # streamlit, requests, pandas
```

## Known limitations

- Group standings tiebreaks use points → goal difference → goals scored
  only; head-to-head results aren't factored in, so this can occasionally
  disagree with FIFA's official tiebreak in a 3-way-or-more tie.
- Player/stadium photo lookups are best-effort against free, rate-limited
  APIs — some players or venues may show no photo.
