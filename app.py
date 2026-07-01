"""
FIFA World Cup 2026 — Live Knockout Bracket Tracker
"""

import html as html_mod
from concurrent import futures
from datetime import datetime
from urllib.parse import quote

import pandas as pd
import requests
import streamlit as st

# ── Page config ────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="WC 2026 · Bracket",
    page_icon="⚽",
)

# ── Constants ──────────────────────────────────────────────────────────────────

ESPN_SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world"

SLUG_TO_ROUND = {
    "round-of-32"    : "Round of 32",
    "round-of-16"    : "Round of 16",
    "quarterfinals"  : "Quarterfinals",
    "semifinals"     : "Semifinals",
    "3rd-place-match": "3rd Place Playoff",
    "third-place"    : "3rd Place Playoff",
    "final"          : "Final",
}

ROUND_SHORT = {
    "Round of 32": "R32", "Round of 16": "R16",
    "Quarterfinals": "QF", "Semifinals": "SF", "Final": "Final",
}

GROUP_STAGE_DATES = "20260611-20260627"

# Verified from ESPN's "RD16 W#" placeholders in QF event data
R16_ORDER = [
    "760502", "760503",   # → QF 760510
    "760506", "760507",   # → QF 760511
    "760504", "760505",   # → QF 760512
    "760508", "760509",   # → QF 760513
]
QF_ORDER = ["760510", "760511", "760512", "760513"]
SF_ORDER = ["760514", "760515"]
FINAL_ID = "760517"

# Layout — total width ≈ 5×138 + 4×20 = 770px (fits iPhone landscape)
BRACKET_HEIGHT = 1300   # R32 slot = 81px, cards ~58px → plenty of room
COL_W          = 138
CONN_W         = 20

# ── API ────────────────────────────────────────────────────────────────────────

@st.cache_data(ttl=30)
def fetch_all_ko():
    try:
        r = requests.get(
            f"{ESPN_SITE}/scoreboard",
            params={"dates": "20260628-20260719", "limit": 200},
            timeout=10,
        )
        r.raise_for_status()
        return r.json().get("events", [])
    except Exception:
        return []


@st.cache_data(ttl=30)
def fetch_group_stage_events():
    try:
        r = requests.get(
            f"{ESPN_SITE}/scoreboard",
            params={"dates": GROUP_STAGE_DATES, "limit": 200},
            timeout=10,
        )
        r.raise_for_status()
        return r.json().get("events", [])
    except Exception:
        return []


@st.cache_data(ttl=60)
def fetch_top_scorers():
    try:
        r = requests.get(f"{ESPN_SITE}/statistics", timeout=10)
        r.raise_for_status()
        stats = r.json().get("stats", [])
        goals = next((s for s in stats if s.get("name") == "goalsLeaders"), {})
        return goals.get("leaders", [])
    except Exception:
        return []


@st.cache_data(ttl=86400)
def fetch_stadium_image(venue: str):
    """Stadium venue names match their Wikipedia article title directly for
    every WC26 venue — no manual name-to-slug mapping needed."""
    if not venue:
        return None
    try:
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(venue.replace(' ', '_'))}",
            headers={"User-Agent": "WC2026-bracket/1.0"},
            timeout=6,
        )
        return r.json().get("thumbnail", {}).get("source")
    except Exception:
        return None


@st.cache_data(ttl=86400)
def fetch_player_photo(name: str):
    """ESPN's headshot coverage for soccer is spotty — even stars like Mbappé
    or Ronaldo are often missing. TheSportsDB's cutout renders match ESPN's
    style (same studio-cutout-on-white look) for most current internationals.
    Its free key is shared globally, so it's often already throttled — fail
    fast on that (retrying a saturated shared quota mid-page-load just stalls
    the page) and fall through to a real, differently-styled Wikipedia photo."""
    if not name:
        return None
    try:
        r = requests.get(
            "https://www.thesportsdb.com/api/v1/json/3/searchplayers.php",
            params={"p": name},
            timeout=4,
        )
        if r.status_code == 200:
            players = r.json().get("player") or []
            cutout = players[0].get("strCutout") if players else None
            if cutout:
                return cutout
    except Exception:
        pass

    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(name.replace(' ', '_'))}"
    # One retry: under the parallel fan-out below, Wikipedia occasionally
    # blips (empty body / reset) and a bad result would otherwise sit in
    # the 24h cache.
    for _ in range(2):
        try:
            r = requests.get(url, headers={"User-Agent": "WC2026-bracket/1.0"}, timeout=6)
            return r.json().get("thumbnail", {}).get("source")
        except Exception:
            continue
    return None


# ── Parsing ────────────────────────────────────────────────────────────────────

def parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def fmt_dt(dt):
    if not dt:
        return ""
    return dt.astimezone().strftime("%b %d · %H:%M")


EVENT_ICONS = {"Goal": "⚽", "Yellow Card": "🟨", "Red Card": "🟥"}


def parse_match_events(details, home_id):
    """Goals/cards come from ESPN's own `details` array on the competition —
    no extra API call needed. Returns a list sorted by match clock, each with
    an `athletes` name list (used to look up player photos on the match page)."""
    out = []
    for d in details or []:
        icon = EVENT_ICONS.get(d.get("type", {}).get("text", ""))
        if not icon:
            continue
        athletes = [a.get("shortName", a.get("displayName", "?"))
                    for a in d.get("athletesInvolved", [])]
        clock = d.get("clock", {})
        out.append({
            "icon"    : icon,
            "min"     : clock.get("displayValue", ""),
            "athletes": athletes,
            "is_home" : d.get("team", {}).get("id") == home_id,
            "_sort"   : clock.get("value", 0),
        })
    out.sort(key=lambda e: e["_sort"])
    return out


def parse_events(raw):
    out = {}
    for evt in raw:
        eid = str(evt.get("id", ""))
        if not eid or eid in out:
            continue
        comp = evt.get("competitions", [{}])[0]
        cx = comp.get("competitors", [])
        if len(cx) < 2:
            continue
        home = next((c for c in cx if c.get("homeAway") == "home"), cx[0])
        away = next((c for c in cx if c.get("homeAway") == "away"), cx[1])
        status = comp.get("status", {})
        state  = status.get("type", {}).get("state", "pre")
        clock  = status.get("displayClock", "")
        if clock in ("0'", "0", ""):
            clock = ""
        slug  = evt.get("season", {}).get("slug", "")
        venue = comp.get("venue", {})
        addr  = venue.get("address", {})

        def team(c):
            t = c.get("team", {})
            return {
                "id"    : t.get("id", ""),
                "name"  : t.get("shortDisplayName", t.get("displayName", "?")),
                "logo"  : t.get("logo", ""),
                "score" : c.get("score", "") if state != "pre" else "",
                "winner": c.get("winner", False),
            }

        home_t = team(home)
        out[eid] = {
            "id"    : eid,
            "round" : SLUG_TO_ROUND.get(slug, slug),
            "date"  : parse_dt(comp.get("date")),
            "state" : state,
            "clock" : clock,
            "home"  : home_t,
            "away"  : team(away),
            "venue" : venue.get("fullName", ""),
            "city"  : addr.get("city", ""),
            "events": parse_match_events(comp.get("details"), home_t["id"]),
        }
    return out


def parse_group_events(raw):
    """Groups group-stage matches by "Group A".."Group L", sorted by date,
    chunked into matchdays of 2 games each (every team plays once per date)."""
    groups: dict = {}
    for evt in raw:
        comp = evt.get("competitions", [{}])[0]
        note = comp.get("altGameNote", "")
        if "Group" not in note:
            continue
        grp = note.split(",")[-1].strip()
        cx = comp.get("competitors", [])
        if len(cx) < 2:
            continue
        home = next((c for c in cx if c.get("homeAway") == "home"), cx[0])
        away = next((c for c in cx if c.get("homeAway") == "away"), cx[1])
        status = comp.get("status", {})
        state  = status.get("type", {}).get("state", "pre")
        venue  = comp.get("venue", {})
        addr   = venue.get("address", {})

        def team(c):
            t = c.get("team", {})
            return {
                "id"   : t.get("id", ""),
                "name" : t.get("shortDisplayName", t.get("displayName", "?")),
                "logo" : t.get("logo", ""),
                "score": c.get("score", "") if state != "pre" else "",
            }

        home_t = team(home)
        groups.setdefault(grp, []).append({
            "id"    : str(evt.get("id", "")),
            "round" : f"Group Stage · {grp}",
            "group" : grp,
            "date"  : parse_dt(comp.get("date")),
            "state" : state,
            "home"  : home_t,
            "away"  : team(away),
            "events": parse_match_events(comp.get("details"), home_t["id"]),
            "venue" : venue.get("fullName", ""),
            "city"  : addr.get("city", ""),
        })

    for matches in groups.values():
        matches.sort(key=lambda m: m["date"])
        for i, m in enumerate(matches):
            m["matchday"] = i // 2 + 1
    return groups


def compute_group_standings(events_by_group: dict) -> dict:
    """Returns {"Group A": [entries sorted by rank]}, computed from finished
    group-stage results (ESPN's /standings endpoint returns nothing once the
    tournament has moved past the group stage). Ties are broken by points,
    then goal difference, then goals scored — head-to-head isn't factored in,
    so this can occasionally disagree with FIFA's official tiebreak.

    Each entry carries an "advanced" flag: true for the top 2 in the group,
    plus the 8 best third-placed teams across all groups (the format for the
    12-group, 48-team 2026 tournament — 24 automatic + 8 best-third = 32)."""
    groups: dict = {}
    for grp, matches in events_by_group.items():
        teams: dict = {}
        for m in matches:
            if m["state"] != "post":
                continue
            h, a = m["home"], m["away"]
            try:
                hs, as_ = int(h["score"]), int(a["score"])
            except (ValueError, TypeError):
                continue
            for t, gf, ga in ((h, hs, as_), (a, as_, hs)):
                e = teams.setdefault(t["name"], {
                    "name": t["name"], "logo": t["logo"],
                    "gp": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0,
                })
                e["gp"] += 1
                e["gf"] += gf
                e["ga"] += ga
                if gf > ga:
                    e["w"] += 1
                elif gf < ga:
                    e["l"] += 1
                else:
                    e["d"] += 1
        for t in teams.values():
            t["gd"]  = t["gf"] - t["ga"]
            t["pts"] = t["w"] * 3 + t["d"]
        ranked = sorted(teams.values(), key=lambda t: (-t["pts"], -t["gd"], -t["gf"], t["name"]))
        for i, t in enumerate(ranked):
            t["rank"]     = i + 1
            t["advanced"] = i < 2
        groups[grp] = ranked

    thirds = [(grp, g[2]) for grp, g in groups.items() if len(g) > 2]
    thirds.sort(key=lambda gt: (-gt[1]["pts"], -gt[1]["gd"], -gt[1]["gf"]))
    for _, t in thirds[:8]:
        t["advanced"] = True

    return groups


def build_match_index() -> dict:
    """Every match (knockout + group stage), keyed by ESPN event id — lets the
    match detail page look a match up regardless of which tab linked to it."""
    idx = dict(parse_events(fetch_all_ko()))
    for matches in parse_group_events(fetch_group_stage_events()).values():
        for gm in matches:
            if gm.get("id"):
                idx[gm["id"]] = gm
    return idx


# ── Dynamic R32 ordering ───────────────────────────────────────────────────────
# Traces each R32 winner back to the R16 slot they appear in.
# Unknown / future matches fall back to remaining R32 events in ID order.

def _is_placeholder(name: str) -> bool:
    if not name:
        return True
    n = name.upper()
    return n in ("TBD", "", "?") or n.startswith("RD32") or n.startswith("RD16")


def build_r32_order(events_by_id: dict) -> list:
    r32_eids = sorted(
        [eid for eid, e in events_by_id.items() if e["round"] == "Round of 32"]
    )
    placed: set = set()
    slots: list = []

    for r16_eid in R16_ORDER:
        r16 = events_by_id.get(r16_eid)
        teams = [r16["home"], r16["away"]] if r16 else []
        pair: list = []

        for team in teams:
            tname = team["name"] if team else ""
            if _is_placeholder(tname):
                pair.append(None)
                continue
            found = None
            for r32_eid in r32_eids:
                if r32_eid in placed:
                    continue
                r32 = events_by_id[r32_eid]
                h, a = r32["home"], r32["away"]
                if (h["winner"] and h["name"] == tname) or \
                   (a["winner"] and a["name"] == tname):
                    found = r32_eid
                    break
            if found:
                placed.add(found)
            pair.append(found)

        while len(pair) < 2:
            pair.append(None)
        slots.extend(pair)

    # Fill None placeholders with remaining unplaced R32 events
    unplaced = [eid for eid in r32_eids if eid not in placed]
    result, ui = [], 0
    for slot in slots:
        if slot is None:
            result.append(unplaced[ui] if ui < len(unplaced) else None)
            ui += 1
        else:
            result.append(slot)
    return result


# ── HTML / CSS ─────────────────────────────────────────────────────────────────

CSS = """
<style>
/* Colors/fonts/radii below read Streamlit's own theme via its `--st-*`
   custom properties (see the developing-with-streamlit skill docs), so the
   bracket recolors itself with whatever theme (light/dark/custom) the user
   has active instead of a separately hand-picked palette. The literal value
   in each var() is just the fallback for older Streamlit builds that don't
   set these — the light-mode block below only overrides those fallbacks. */
* { box-sizing: border-box; margin: 0; padding: 0; }
.bwrap {
    overflow-x: auto; padding: 6px 2px 16px;
    font-family: var(--st-font, "Source Sans Pro", sans-serif);
}

/* Header row — above the bracket body */
.hrow {
    display: flex; min-width: max-content; margin-bottom: 4px;
    align-items: flex-end;
}
.hcell {
    flex-shrink: 0; text-align: center;
    font-size: 9px; font-weight: 700; color: var(--st-primary-color, #ff2b2b);
    text-transform: uppercase; letter-spacing: 1.2px;
    padding-bottom: 3px;
    border-bottom: 1.5px solid var(--st-primary-color, #ff2b2b);
}
.hgap { flex-shrink: 0; }

/* Bracket body */
.brow { display: flex; min-width: max-content; align-items: flex-start; }

/* Connector lines between round columns — plain divs, not an embedded
   vector graphic, since st.html() strips that element out entirely. */
.connector { position: relative; }
.cl { position: absolute; }
.cl.ch { border-top: 1.5px solid var(--st-border-color, #4a4a4a); height: 0; }
.cl.cv { border-left: 1.5px solid var(--st-border-color, #4a4a4a); width: 0; }

/* Round column — CSS grid so slot i center = H*(2i+1)/(2n),
   matching the SVG connector formula exactly */
.rc { flex-shrink: 0; display: grid; }

/* Slot: centers card vertically in its equal-height cell.
   min-height:0 is critical — without it, CSS grid rows expand beyond H/n
   when card content overflows, breaking alignment and causing overlaps. */
.slot {
    display: flex; align-items: center; padding: 3px 2px;
    min-height: 0; overflow: hidden;
}
.slot.tbd .mc { opacity: 0.35; box-shadow: none !important; cursor: default; }

/* Match card — a plain link, styled like a compact bordered container so it
   reads as one clickable unit (whole card navigates to the match page). */
.mc {
    width: 100%; display: block;
    border: 1px solid var(--st-border-color, rgba(250,250,250,0.2));
    border-radius: var(--st-base-radius, 0.5rem);
    padding: 3px 5px;
    position: relative;
    background-color: var(--st-secondary-background-color, #262730);
    text-decoration: none;
}
.mc:hover { filter: brightness(1.15); }
.mc.live { border-color: var(--st-green-color, #21c354); box-shadow: 0 0 8px var(--st-green-background-color, rgba(33,195,84,0.35)); }
.mc.done { opacity: 0.88; }

.live-dot {
    position: absolute; top: 2px; right: 4px; z-index: 2;
    color: var(--st-green-color, #21c354); font-size: 7px; font-weight: bold;
    animation: blink 1.2s step-start infinite;
}
@keyframes blink { 50% { opacity: 0; } }

.clock { font-size: 8px; color: var(--st-green-color, #21c354); text-align: right; }
.team-row {
    display: flex; align-items: center; gap: 4px;
    padding: 1px 1px; border-radius: 2px;
}
.team-row + .team-row { border-top: 1px solid var(--st-border-color-light, rgba(250,250,250,0.1)); }
.team-row.W  { background: var(--st-green-background-color, rgba(33,195,84,0.18)); font-weight: 700; }
.team-row.LD { background: var(--st-blue-background-color, rgba(28,131,225,0.18)); }
.flag { width: 20px; height: 13px; object-fit: cover; border-radius: 2px; flex-shrink: 0; }
.nf   { width: 20px; height: 13px; background: var(--st-secondary-background-color, rgba(250,250,250,0.08)); border-radius: 2px; flex-shrink: 0; }
.tn   { flex: 1; font-size: 10.5px; color: var(--st-text-color, #fafafa);
        overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.tn.t { color: var(--st-text-color, rgba(250,250,250,0.35)); opacity: 0.5; font-style: italic; font-size: 9px; }
.ts   { font-size: 12px; font-weight: 700; color: var(--st-text-color, #fafafa); min-width: 13px; text-align: right; }
.mcd  { font-size: 8px; color: var(--st-text-color, rgba(250,250,250,0.5)); opacity: 0.7; text-align: center; margin-top: 1px; }
.third-hdr {
    margin-top: 14px; padding-top: 8px;
    border-top: 1px dashed var(--st-orange-color, #ffa421);
    font-size: 9px; font-weight: 700; color: var(--st-orange-color, #ffa421);
    text-transform: uppercase; letter-spacing: 1.2px;
    text-align: center; margin-bottom: 4px;
}

/* Group-stage match list (Groups tab) — same card language as the bracket,
   stacked full-width instead of packed into a grid column. */
.gc { display: block; margin-bottom: 6px; }
.gc .mc { padding: 5px 8px; }

/* Light mode fallback — only matters when the `--st-*` variables above are
   unavailable (older Streamlit); otherwise both branches resolve identically
   and this block is a no-op. */
@media (prefers-color-scheme: light) {
    .mc { background-color: var(--st-secondary-background-color, #f0f2f6); }
    .tn   { color: var(--st-text-color, #31333f); }
    .tn.t { color: var(--st-text-color, #31333f); }
    .ts   { color: var(--st-text-color, #31333f); }
    .mcd  { color: var(--st-text-color, #31333f); }
    .hcell { color: var(--st-primary-color, #ff4b4b); border-color: var(--st-primary-color, #ff4b4b); }
    .third-hdr { color: var(--st-orange-color, #ffa421); border-color: var(--st-orange-color, #ffa421); }
    .cl.ch { border-top-color: var(--st-border-color, #d5d6d8); }
    .cl.cv { border-left-color: var(--st-border-color, #d5d6d8); }
}
</style>
"""


def _e(s):
    return html_mod.escape(str(s) if s else "")


def match_card_html(evt, feeders=(None, None)):
    """Returns a clickable `.mc` card linking to `?match=<id>` (the match
    detail page), or a plain non-clickable `.mc` for TBD slots — there's
    nothing to link to yet.

    `feeders` are the refs of the two slots in the previous round that feed
    this match (e.g. ("R32 · 5", "R32 · 6")), used to relabel placeholder
    team names — ESPN's own placeholder text (e.g. "RD32 W11") uses FIFA's
    official match numbering, which doesn't match the position these teams
    occupy in *our* re-ordered bracket, so it points at the wrong slot.
    """
    if evt is None:
        fh, fa = feeders
        ph = f"Winner {fh}" if fh else "TBD"
        pa = f"Winner {fa}" if fa else "TBD"
        return (
            '<div class="mc">'
            f'<div class="team-row"><div class="nf"></div><span class="tn t">{_e(ph)}</span></div>'
            f'<div class="team-row"><div class="nf"></div><span class="tn t">{_e(pa)}</span></div>'
            '</div>'
        )
    h, a  = evt["home"], evt["away"]
    state = evt["state"]
    any_w = h.get("winner") or a.get("winner")

    def is_lead(me, them):
        if state != "in" or any_w:
            return False
        try:
            return int(me) > int(them)
        except Exception:
            return False

    def flag(url):
        return f'<img src="{url}" class="flag">' if url else '<div class="nf"></div>'

    def row(t, lead, feeder):
        tbd   = _is_placeholder(t["name"])
        rc    = "W" if t.get("winner") else ("LD" if lead else "")
        nc    = "tn t" if tbd else "tn"
        label = (f"Winner {feeder}" if tbd and feeder else (t["name"] or "TBD"))
        sc    = f'<span class="ts">{_e(t["score"])}</span>' if t["score"] else ""
        return (
            f'<div class="team-row {rc}">{flag(t["logo"])}'
            f'<span class="{nc}">{_e(label)}</span>{sc}</div>'
        )

    badge = '<span class="live-dot">● LIVE</span>' if state == "in" else ""
    clk   = (f'<div class="clock">⏱ {_e(evt["clock"])}</div>'
             if evt["clock"] and state == "in" else "")
    dt    = (f'<div class="mcd">{_e(fmt_dt(evt["date"]))}</div>'
             if evt["date"] and state == "pre" else "")

    cls = "mc" + (" live" if state == "in" else " done" if state == "post" else "")
    return (
        f'<a class="{cls}" href="?match={quote(evt["id"])}">{badge}'
        f'{row(h, is_lead(h["score"], a["score"]), feeders[0])}'
        f'{row(a, is_lead(a["score"], h["score"]), feeders[1])}'
        f'{clk}{dt}</a>'
    )


def slot_html(evt, feeders=(None, None)):
    """Returns .slot > .mc for use in a CSS grid column."""
    tbd = evt is None
    return f'<div class="{"slot tbd" if tbd else "slot"}">{match_card_html(evt, feeders)}</div>'


def connector_svg(n_from: int) -> str:
    """
    Bracket connector between two adjacent round columns, built from
    positioned divs (st.html() strips <svg> content, so plain borders
    are used instead of an actual SVG).

    For a column with n items at slot-centers H*(2i+1)/(2n), the midpoint
    of consecutive pair (2i, 2i+1) is H*(2i+1)/(2*(n//2)) — exactly the
    center of slot i in the next column with n//2 items. So the lines land
    pixel-perfectly on card centers when using CSS grid repeat(n, 1fr).
    """
    H, W = BRACKET_HEIGHT, CONN_W
    mx   = W / 2
    lns  = []
    for i in range(n_from // 2):
        yt = H * (4 * i + 1) / (2 * n_from)
        yb = H * (4 * i + 3) / (2 * n_from)
        ym = (yt + yb) / 2
        lns += [
            f'<div class="cl ch" style="top:{yt:.1f}px;left:0;width:{mx:.1f}px"></div>',
            f'<div class="cl ch" style="top:{yb:.1f}px;left:0;width:{mx:.1f}px"></div>',
            f'<div class="cl cv" style="top:{yt:.1f}px;left:{mx:.1f}px;height:{yb - yt:.1f}px"></div>',
            f'<div class="cl ch" style="top:{ym:.1f}px;left:{mx:.1f}px;width:{W - mx:.1f}px"></div>',
        ]
    return (
        f'<div class="connector" style="flex-shrink:0;width:{W}px;height:{H}px">'
        + "".join(lns) + "</div>"
    )


# ── Bracket builder ────────────────────────────────────────────────────────────

def build_bracket(events_by_id: dict) -> str:
    r32_order = build_r32_order(events_by_id)

    rounds = [
        ("Round of 32",   r32_order),
        ("Round of 16",   R16_ORDER),
        ("Quarterfinals", QF_ORDER),
        ("Semifinals",    SF_ORDER),
        ("Final",        [FINAL_ID]),
    ]

    # Header row
    hparts = []
    for i, (rnd, _) in enumerate(rounds):
        lbl = ROUND_SHORT.get(rnd, rnd)
        hparts.append(f'<div class="hcell" style="width:{COL_W}px">{lbl}</div>')
        if i < len(rounds) - 1:
            hparts.append(f'<div class="hgap" style="width:{CONN_W}px"></div>')
    header = '<div class="hrow">' + "".join(hparts) + "</div>"

    # Body columns — CSS grid repeat(n, 1fr) for pixel-perfect slot alignment.
    # `prev_refs` are the previous round's ref labels; slot j in this round is
    # fed by prev_refs[2j] / prev_refs[2j+1] — used to relabel TBD placeholder
    # teams with a ref that matches *our* bracket instead of ESPN's raw text.
    cols = []
    prev_refs: list = []
    for i, (rnd, slot_ids) in enumerate(rounds):
        n = len(slot_ids)
        short = ROUND_SHORT.get(rnd, rnd)
        cards = ""
        refs = []
        for idx, eid in enumerate(slot_ids):
            evt = events_by_id.get(eid) if eid else None
            ref = short if rnd == "Final" else f"{short} · {idx + 1}"
            refs.append(ref)
            feeders = (prev_refs[2 * idx], prev_refs[2 * idx + 1]) if prev_refs else (None, None)
            cards += slot_html(evt, feeders)
        prev_refs = refs

        cols.append(
            f'<div class="rc" style="width:{COL_W}px;height:{BRACKET_HEIGHT}px;'
            f'grid-template-rows:repeat({n},1fr)">' + cards + "</div>"
        )
        if i < len(rounds) - 1:
            cols.append(connector_svg(n))

    body = f'<div class="brow" style="height:{BRACKET_HEIGHT}px">' + "".join(cols) + "</div>"

    # 3rd Place Playoff — below the main bracket
    third = next(
        (e for e in events_by_id.values() if e.get("round") == "3rd Place Playoff"),
        None,
    )
    third_html = ""
    if third:
        offset = (len(rounds) - 1) * (COL_W + CONN_W)  # align under the Final column
        third_html = (
            f'<div style="margin-left:{offset}px;width:{COL_W}px">'
            f'<div class="third-hdr">🥉 3rd Place</div>'
            f'{slot_html(third)}'
            f'</div>'
        )

    return CSS + '<div class="bwrap">' + header + body + third_html + "</div>"


# ── Top scorers ────────────────────────────────────────────────────────────────

def scorers_dataframe(scorers: list) -> pd.DataFrame:
    rows = []
    for s in scorers:
        ath  = s.get("athlete", {})
        team = ath.get("team", {})
        photo = ath.get("headshot", {}).get("href") or fetch_player_photo(ath.get("displayName"))
        rows.append({
            "Photo" : photo or "",
            "Player": ath.get("shortName") or ath.get("displayName", "?"),
            "Flag"  : (team.get("logos") or [{}])[0].get("href", ""),
            "Team"  : team.get("abbreviation", ""),
            "Goals" : int(s.get("value", 0)),
        })
    df = pd.DataFrame(rows)
    df.index = range(1, len(df) + 1)
    return df


# ── Group stage ────────────────────────────────────────────────────────────────

def standings_dataframe(entries: list) -> pd.DataFrame:
    df = pd.DataFrame([{
        "Flag": e["logo"], "Team": e["name"], "P": e["gp"], "W": e["w"], "D": e["d"],
        "L": e["l"], "F": e["gf"], "A": e["ga"], "GD": e["gd"], "Pts": e["pts"],
        "Adv": e["advanced"],
    } for e in entries])
    df.index = range(1, len(df) + 1)
    return df


def _highlight_advanced(row):
    style = "background-color: rgba(0,180,0,0.16); font-weight: 600" if row["Adv"] else ""
    return [style] * len(row)


def render_group_match_row(m: dict) -> None:
    """One native row per match — flags/names/score plus a link to the full
    match detail page (kickoff time, venue photo, scorer photos, etc.)."""
    h, a = m["home"], m["away"]
    mid = fmt_dt(m["date"]) if m["state"] == "pre" else f"{h['score']} – {a['score']}"

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([4, 2, 4, 2], vertical_alignment="center")
        with c1:
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                if h["logo"]:
                    st.image(h["logo"], width=22)
                st.write(h["name"])
        with c2:
            label = "🟢 LIVE" if m["state"] == "in" else mid
            st.markdown(f"**{label}**", text_alignment="center")
        with c3:
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                if a["logo"]:
                    st.image(a["logo"], width=22)
                st.write(a["name"])
        with c4:
            if m.get("id"):
                # A real <a> via st.html() — st.markdown()'s own links get
                # intercepted by Streamlit's router and never navigate.
                st.html(f'<div style="text-align:right"><a href="?match={_e(m["id"])}">Details →</a></div>')


# ── Match detail page ─────────────────────────────────────────────────────────

def render_match_page(match_id: str) -> None:
    """Full-info page for a single match — teams, score/kickoff, venue photo,
    and the goal/card timeline with each scorer's photo next to their name."""
    # A real <a> via st.html() — st.markdown()'s own links get intercepted by
    # Streamlit's router and never navigate.
    st.html('<a href="?">← Back</a>')

    with st.spinner("Loading match…"):
        m = build_match_index().get(match_id)

    if not m:
        st.error("Match not found — it may not be scheduled yet.")
        return

    h, a = m["home"], m["away"]
    state = m["state"]

    meta = m.get("round", "")
    if m.get("matchday"):
        meta += f" · Matchday {m['matchday']}"
    if meta:
        st.caption(meta)

    if state == "in":
        st.success("🟢 LIVE" + (f" · ⏱ {m['clock']}" if m.get("clock") else ""))
    elif state == "post":
        st.caption("Full time")
    elif m.get("date"):
        st.caption(f"🕒 Kickoff {fmt_dt(m['date'])}")

    c1, c2, c3 = st.columns([4, 2, 4], vertical_alignment="center")
    with c1:
        if h["logo"]:
            st.image(h["logo"], width=72)
        st.subheader(h["name"])
    with c2:
        score = f"{h['score'] or '–'} : {a['score'] or '–'}"
        st.markdown(f"## {score}", text_alignment="center")
    with c3:
        if a["logo"]:
            st.image(a["logo"], width=72)
        st.subheader(a["name"], text_alignment="right")

    st.divider()

    loc = f'{m["venue"]} · {m["city"]}' if m.get("city") else m.get("venue", "")
    if loc:
        st.caption(f"📍 {loc}")
    img = fetch_stadium_image(m["venue"]) if m.get("venue") else None
    if img:
        st.image(img, width="stretch")

    events = m.get("events") or []
    if events:
        st.divider()
        st.write("**Match events**")

        names = {n for e in events for n in e.get("athletes", [])}
        with futures.ThreadPoolExecutor(max_workers=8) as ex:
            ex.map(fetch_player_photo, names)

        for e in events:
            athletes = e.get("athletes") or []
            if not athletes:
                st.caption(f"{e['icon']} {e['min']}′")
                continue
            for i, name in enumerate(athletes):
                pc, nc = st.columns([1, 10], vertical_alignment="center")
                with pc:
                    photo = fetch_player_photo(name)
                    if photo:
                        st.image(photo, width=36)
                with nc:
                    prefix = f"{e['icon']} {e['min']}′ " if i == 0 else "↳ "
                    st.write(f"{prefix}**{name}**")


# ── Main ───────────────────────────────────────────────────────────────────────

st.subheader("⚽ WC 2026")

match_id = st.query_params.get("match")

if not match_id:
    c1, c2 = st.columns([6, 1])
    with c1:
        st.caption(f"Last updated: {datetime.now().strftime('%b %d · %H:%M:%S')}")
    with c2:
        if st.button("🔄 Refresh"):
            st.cache_data.clear()
            st.rerun()

st.divider()

if match_id:
    render_match_page(match_id)
    st.stop()

tab_bracket, tab_groups, tab_scorers = st.tabs(["🏆 Bracket", "🌍 Groups", "👟 Top Scorers"])

with tab_bracket:
    with st.spinner("Loading…"):
        raw = fetch_all_ko()

    events_by_id = parse_events(raw)

    if any(e["state"] == "in" for e in events_by_id.values()):
        st.success("🟢 Match in progress — hit Refresh for latest")

    if events_by_id:
        with st.spinner("Building bracket…"):
            st.html(build_bracket(events_by_id))
    else:
        st.info("No knockout data yet.")

with tab_groups:
    with st.spinner("Loading…"):
        group_raw = fetch_group_stage_events()

    events_by_group = parse_group_events(group_raw)

    if events_by_group:
        standings   = compute_group_standings(events_by_group)
        group_names = sorted(events_by_group.keys())
        selected    = st.selectbox("Group", group_names)

        st.dataframe(
            standings_dataframe(standings.get(selected, [])).style.apply(_highlight_advanced, axis=1),
            width="stretch",
            column_config={"Flag": st.column_config.ImageColumn(""), "Adv": None},
        )

        selected_matches = events_by_group.get(selected, [])

        by_matchday: dict = {}
        for m in selected_matches:
            by_matchday.setdefault(m["matchday"], []).append(m)
        for md in sorted(by_matchday):
            st.caption(f"Matchday {md}")
            for m in by_matchday[md]:
                render_group_match_row(m)
    else:
        st.info("No group-stage data yet.")

with tab_scorers:
    with st.spinner("Loading…"):
        scorers = fetch_top_scorers()

    if scorers:
        missing = {
            s["athlete"]["displayName"]
            for s in scorers
            if not s.get("athlete", {}).get("headshot", {}).get("href")
            and s.get("athlete", {}).get("displayName")
        }
        with futures.ThreadPoolExecutor(max_workers=8) as ex:
            ex.map(fetch_player_photo, missing)

        st.dataframe(
            scorers_dataframe(scorers),
            width="stretch",
            column_config={
                "Photo": st.column_config.ImageColumn(""),
                "Flag" : st.column_config.ImageColumn(""),
                "Goals": st.column_config.NumberColumn("⚽"),
            },
        )
    else:
        st.info("No scorer data yet.")
