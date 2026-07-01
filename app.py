"""
FIFA World Cup 2026 — Live Knockout Bracket Tracker
"""

import html as html_mod
from concurrent import futures
from datetime import datetime

import requests
import streamlit as st

# ── Page config ────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="WC 2026 · Bracket",
    page_icon="⚽",
    layout="wide",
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

STADIUM_WIKI = {
    "MetLife Stadium"                 : "MetLife_Stadium",
    "Rose Bowl Stadium"               : "Rose_Bowl_Stadium",
    "Rose Bowl"                       : "Rose_Bowl_Stadium",
    "SoFi Stadium"                    : "SoFi_Stadium",
    "AT&T Stadium"                    : "AT%26T_Stadium",
    "NRG Stadium"                     : "NRG_Stadium",
    "Arrowhead Stadium"               : "Arrowhead_Stadium",
    "GEHA Field at Arrowhead Stadium" : "GEHA_Field_at_Arrowhead_Stadium",
    "Levi's Stadium"                  : "Levi%27s_Stadium",
    "Lumen Field"                     : "Lumen_Field",
    "Allegiant Stadium"               : "Allegiant_Stadium",
    "Lincoln Financial Field"         : "Lincoln_Financial_Field",
    "Gillette Stadium"                : "Gillette_Stadium",
    "Mercedes-Benz Stadium"           : "Mercedes-Benz_Stadium",
    "Hard Rock Stadium"               : "Hard_Rock_Stadium",
    "Empower Field at Mile High"      : "Empower_Field_at_Mile_High",
    "Estadio Azteca"                  : "Estadio_Azteca",
    "Estadio BBVA"                    : "Estadio_BBVA",
    "Estadio Akron"                   : "Estadio_Akron",
    "BC Place"                        : "BC_Place",
    "BMO Field"                       : "BMO_Field",
}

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
    wiki = STADIUM_WIKI.get(venue)
    if not wiki:
        vl = venue.lower()
        for k, v in STADIUM_WIKI.items():
            if k.lower() in vl or vl in k.lower():
                wiki = v
                break
    if not wiki:
        return None
    try:
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{wiki}",
            headers={"User-Agent": "WC2026-bracket/1.0"},
            timeout=6,
        )
        return r.json().get("thumbnail", {}).get("source")
    except Exception:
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
                "name"  : t.get("shortDisplayName", t.get("displayName", "?")),
                "logo"  : t.get("logo", ""),
                "score" : c.get("score", "") if state != "pre" else "",
                "winner": c.get("winner", False),
            }

        out[eid] = {
            "id"   : eid,
            "round": SLUG_TO_ROUND.get(slug, slug),
            "date" : parse_dt(comp.get("date")),
            "state": state,
            "clock": clock,
            "home" : team(home),
            "away" : team(away),
            "venue": venue.get("fullName", ""),
            "city" : addr.get("city", ""),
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

        def team(c):
            t = c.get("team", {})
            return {
                "name" : t.get("shortDisplayName", t.get("displayName", "?")),
                "logo" : t.get("logo", ""),
                "score": c.get("score", "") if state != "pre" else "",
            }

        groups.setdefault(grp, []).append({
            "date" : parse_dt(comp.get("date")),
            "state": state,
            "home" : team(home),
            "away" : team(away),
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
* { box-sizing: border-box; margin: 0; padding: 0; }
.bwrap { overflow-x: auto; padding: 6px 2px 16px; }

/* Header row — above the bracket body */
.hrow {
    display: flex; min-width: max-content; margin-bottom: 4px;
    align-items: flex-end;
}
.hcell {
    flex-shrink: 0; text-align: center;
    font-size: 9px; font-weight: 700; color: #f0c040;
    text-transform: uppercase; letter-spacing: 1.2px;
    padding-bottom: 3px;
    border-bottom: 1.5px solid rgba(240,192,64,0.45);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.hgap { flex-shrink: 0; }

/* Bracket body */
.brow { display: flex; min-width: max-content; align-items: flex-start; }

/* Connector lines between round columns — plain divs, not an embedded
   vector graphic, since st.html() strips that element out entirely. */
.connector { position: relative; }
.cl { position: absolute; }
.cl.ch { border-top: 1.5px solid #5566cc; height: 0; }
.cl.cv { border-left: 1.5px solid #5566cc; width: 0; }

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
.slot.tbd .mc {
    opacity: 0.22;
    border-color: rgba(50,50,100,0.18) !important;
    box-shadow: none !important;
}

/* Match card */
.mc {
    width: 100%;
    border: 1px solid rgba(55,55,125,0.50);
    border-radius: 5px; padding: 3px 5px;
    position: relative; overflow: hidden;
    background-color: #13203a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.mc::before {
    content: ''; position: absolute; inset: 0;
    background: linear-gradient(150deg, rgba(8,16,40,0.72) 0%, rgba(2,5,18,0.86) 100%);
}
.mc > * { position: relative; z-index: 1; }
.mc.live { border-color: #00cc44; box-shadow: 0 0 8px rgba(0,204,68,0.30); }
.mc.done { opacity: 0.88; }

/* Click-to-reveal details — .mc-face (teams/score) and .mc-info (venue/ref)
   live inside the same summary element, swapped via [open] so the card keeps
   its footprint and clicking the summary again (still the only visible
   target) toggles it closed. */
.mc-details { position: relative; width: 100%; }
.mc-details summary { display: block; cursor: pointer; list-style: none; }
.mc-details summary::-webkit-details-marker { display: none; }
.mc-details summary::marker { display: none; content: ""; }
.mc-details summary:hover { filter: brightness(1.15); }
.mc-info { display: none; }
.mc-details[open] .mc-face { display: none; }
.mc-details[open] .mc-info { display: flex; flex-direction: column; gap: 2px; }
.mi-ref {
    font-size: 8px; font-weight: 700; color: #f0c040;
    text-transform: uppercase; letter-spacing: 0.6px;
}
.mi-loc { font-size: 8.5px; color: rgba(255,255,255,0.75); line-height: 1.25; }
.mi-img { width: 100%; height: 32px; object-fit: cover; border-radius: 3px; margin: 2px 0; }

.live-dot {
    position: absolute; top: 2px; right: 4px; z-index: 2;
    color: #00cc44; font-size: 7px; font-weight: bold;
    animation: blink 1.2s step-start infinite;
}
@keyframes blink { 50% { opacity: 0; } }

.clock { font-size: 8px; color: #00cc44; text-align: right; }
.team-row {
    display: flex; align-items: center; gap: 4px;
    padding: 1px 1px; border-radius: 2px;
}
.team-row + .team-row { border-top: 1px solid rgba(255,255,255,0.05); }
.team-row.W  { background: rgba(0,180,0,0.18); font-weight: 700; }
.team-row.LD { background: rgba(30,130,255,0.18); }
.flag { width: 20px; height: 13px; object-fit: cover; border-radius: 2px; flex-shrink: 0; }
.nf   { width: 20px; height: 13px; background: rgba(255,255,255,0.06); border-radius: 2px; flex-shrink: 0; }
.tn   { flex: 1; font-size: 10.5px; color: rgba(255,255,255,0.92);
        overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.tn.t { color: rgba(255,255,255,0.20); font-style: italic; font-size: 9px; }
.ts   { font-size: 12px; font-weight: 700; color: #fff; min-width: 13px; text-align: right; }
.mcd  { font-size: 8px; color: rgba(255,255,255,0.33); text-align: center; margin-top: 1px; }
.third-hdr {
    margin-top: 14px; padding-top: 8px;
    border-top: 1px dashed rgba(205,127,50,0.4);
    font-size: 9px; font-weight: 700; color: #cd7f32;
    text-transform: uppercase; letter-spacing: 1.2px;
    text-align: center; margin-bottom: 4px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}

/* Top scorers grid */
.scw { display: flex; flex-wrap: wrap; gap: 10px; padding: 6px 2px 16px; }
.sc-card {
    width: 128px; border: 1px solid rgba(55,55,125,0.50);
    border-radius: 8px; padding: 8px; position: relative; overflow: hidden;
    background-color: #13203a; text-align: center;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.sc-card::before {
    content: ''; position: absolute; inset: 0;
    background: linear-gradient(150deg, rgba(8,16,40,0.72) 0%, rgba(2,5,18,0.86) 100%);
}
.sc-card > * { position: relative; z-index: 1; }
.sc-rank {
    position: absolute; top: 4px; left: 6px; z-index: 2;
    font-size: 10px; font-weight: 700; color: #f0c040;
}
.sc-photo {
    display: block; width: 60px; height: 60px; margin: 6px auto 6px;
    border-radius: 50%; object-fit: cover; background: rgba(255,255,255,0.08);
}
.sc-name {
    font-size: 11px; font-weight: 700; color: rgba(255,255,255,0.92);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.sc-flagrow { display: flex; align-items: center; justify-content: center; gap: 4px; margin: 3px 0; }
.sc-team { font-size: 9px; color: rgba(255,255,255,0.55); }
.sc-goals { font-size: 19px; font-weight: 800; color: #fff; line-height: 1.1; }
.sc-goals-lbl { font-size: 8px; text-transform: uppercase; letter-spacing: 1px; color: rgba(255,255,255,0.35); }

/* Group standings + matchday list */
.gwrap { padding: 6px 2px 16px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
.gtable { border-collapse: collapse; font-size: 11.5px; max-width: 560px; width: 100%; }
.gtable th {
    text-align: left; font-size: 9px; font-weight: 700; color: #f0c040;
    text-transform: uppercase; letter-spacing: 1px; padding: 4px 8px 6px;
    border-bottom: 1.5px solid rgba(240,192,64,0.45);
}
.gtable td { padding: 6px 8px; border-bottom: 1px solid rgba(255,255,255,0.06); color: rgba(255,255,255,0.85); }
.gtable td.gt-team { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
.gtable tr.adv td { background: rgba(0,180,0,0.10); font-weight: 700; }
.gtable tr.adv td:first-child { box-shadow: inset 3px 0 0 #00cc44; }
.gmd-hdr {
    margin: 16px 0 6px; font-size: 9px; font-weight: 700; color: #f0c040;
    text-transform: uppercase; letter-spacing: 1.2px;
}
.gmd-list { display: flex; flex-direction: column; gap: 6px; max-width: 300px; }

/* Light mode — kept last so equal-specificity rules above don't win the
   cascade and silently cancel these overrides. */
@media (prefers-color-scheme: light) {
    .mc { background-color: #e4edf8; }
    .mc::before {
        background: linear-gradient(150deg, rgba(220,235,255,0.80) 0%, rgba(195,218,255,0.90) 100%);
    }
    .tn   { color: #12203a !important; }
    .tn.t { color: rgba(18,32,58,0.28) !important; }
    .ts   { color: #080f28 !important; }
    .mcd  { color: rgba(18,32,58,0.42) !important; }
    .mi-loc { color: rgba(18,32,58,0.65) !important; }
    /* Stadium photos are shot/graded for a dark card and read as muddy
       against the light pastel background — lift them to match. */
    .mi-img { filter: brightness(1.18) saturate(1.08); }
    .live-dot, .clock { color: #006820 !important; }
    .mc.live { border-color: #006820; box-shadow: 0 0 8px rgba(0,104,32,0.2); }
    .team-row.W  { background: rgba(0,100,0,0.13) !important; }
    .team-row.LD { background: rgba(0,80,180,0.10) !important; }
    .hcell { color: #8b6010; border-color: rgba(139,96,16,0.45); }
    .third-hdr { color: #7a4e00 !important; border-color: rgba(122,78,0,0.30) !important; }
    .cl.ch { border-top-color: #8899ee !important; }
    .cl.cv { border-left-color: #8899ee !important; }
    .sc-card { background-color: #e4edf8; }
    .sc-card::before {
        background: linear-gradient(150deg, rgba(220,235,255,0.80) 0%, rgba(195,218,255,0.90) 100%);
    }
    .sc-name { color: #12203a !important; }
    .sc-team { color: rgba(18,32,58,0.55) !important; }
    .sc-goals { color: #080f28 !important; }
    .sc-goals-lbl { color: rgba(18,32,58,0.40) !important; }
    .sc-photo { filter: brightness(1.1); }
    .gtable td { color: rgba(18,32,58,0.85); border-color: rgba(18,32,58,0.10); }
    .gtable tr.adv td { background: rgba(0,100,0,0.10); }
    .gmd-hdr { color: #8b6010; }
}
</style>
"""


def _e(s):
    return html_mod.escape(str(s) if s else "")


def mc_html(evt, img=None, ref=None, feeders=(None, None)):
    """Returns a .mc-details<summary> (click reveals venue/ref) or a plain
    .mc for TBD slots, which have nothing to reveal.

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
    any_w = h["winner"] or a["winner"]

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
        rc    = "W" if t["winner"] else ("LD" if lead else "")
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

    face = (
        f'<div class="mc-face">{badge}'
        f'{row(h, is_lead(h["score"], a["score"]), feeders[0])}'
        f'{row(a, is_lead(a["score"], h["score"]), feeders[1])}'
        f'{clk}{dt}</div>'
    )

    loc   = f'{evt["venue"]} · {evt["city"]}' if evt.get("city") else evt.get("venue", "")
    thumb = f'<img class="mi-img" src="{img}">' if img else ""
    info  = (
        '<div class="mc-info">'
        f'<div class="mi-ref">{_e(ref)}</div>{thumb}'
        + (f'<div class="mi-loc">{_e(loc)}</div>' if loc else "")
        + '</div>'
    )

    cls = "mc" + (" live" if state == "in" else " done" if state == "post" else "")
    return (
        f'<details class="mc-details"><summary class="{cls}">{face}{info}</summary></details>'
    )


def slot_html(evt, img=None, ref=None, feeders=(None, None)):
    """Returns .slot > .mc(-details) for use in a CSS grid column."""
    tbd = evt is None
    return f'<div class="{"slot tbd" if tbd else "slot"}">{mc_html(evt, img, ref, feeders)}</div>'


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
    # Prefetch all venue images in parallel
    venues = {e["venue"] for e in events_by_id.values() if e.get("venue")}
    with futures.ThreadPoolExecutor(max_workers=8) as ex:
        ex.map(fetch_stadium_image, venues)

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
            img = fetch_stadium_image(evt["venue"]) if evt and evt.get("venue") else None
            ref = short if rnd == "Final" else f"{short} · {idx + 1}"
            refs.append(ref)
            feeders = (prev_refs[2 * idx], prev_refs[2 * idx + 1]) if prev_refs else (None, None)
            cards += slot_html(evt, img, ref, feeders)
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
        img    = fetch_stadium_image(third["venue"]) if third.get("venue") else None
        offset = (len(rounds) - 1) * (COL_W + CONN_W)  # align under the Final column
        third_html = (
            f'<div style="margin-left:{offset}px;width:{COL_W}px">'
            f'<div class="third-hdr">🥉 3rd Place</div>'
            f'{slot_html(third, img, "3rd Place")}'
            f'</div>'
        )

    return CSS + '<div class="bwrap">' + header + body + third_html + "</div>"


# ── Top scorers ────────────────────────────────────────────────────────────────

def scorer_card_html(rank: int, entry: dict) -> str:
    ath   = entry.get("athlete", {})
    team  = ath.get("team", {})
    photo = ath.get("headshot", {}).get("href")
    flag  = (team.get("logos") or [{}])[0].get("href", "")
    name  = ath.get("shortName") or ath.get("displayName", "?")
    goals = int(entry.get("value", 0))

    photo_html = f'<img class="sc-photo" src="{photo}">' if photo else '<div class="sc-photo"></div>'
    flag_html  = f'<img src="{flag}" class="flag">' if flag else '<div class="nf"></div>'

    return (
        f'<div class="sc-card"><div class="sc-rank">#{rank}</div>'
        f'{photo_html}'
        f'<div class="sc-name">{_e(name)}</div>'
        f'<div class="sc-flagrow">{flag_html}<span class="sc-team">{_e(team.get("abbreviation", ""))}</span></div>'
        f'<div class="sc-goals">{goals}</div><div class="sc-goals-lbl">Goals</div>'
        f'</div>'
    )


def build_scorers(scorers: list) -> str:
    cards = "".join(scorer_card_html(i + 1, s) for i, s in enumerate(scorers))
    return CSS + f'<div class="scw">{cards}</div>'


# ── Group stage ────────────────────────────────────────────────────────────────

def group_match_html(m: dict) -> str:
    h, a = m["home"], m["away"]

    def flag(url):
        return f'<img src="{url}" class="flag">' if url else '<div class="nf"></div>'

    def row(t):
        sc = f'<span class="ts">{_e(t["score"])}</span>' if t["score"] != "" else ""
        return f'<div class="team-row">{flag(t["logo"])}<span class="tn">{_e(t["name"])}</span>{sc}</div>'

    cls = "mc" + (" live" if m["state"] == "in" else " done" if m["state"] == "post" else "")
    dt  = (f'<div class="mcd">{_e(fmt_dt(m["date"]))}</div>'
           if m["date"] and m["state"] == "pre" else "")
    return f'<div class="{cls}" style="width:100%">{row(h)}{row(a)}{dt}</div>'


def group_standings_html(entries: list) -> str:
    head = ('<tr><th>#</th><th>Team</th><th>P</th><th>W</th><th>D</th><th>L</th>'
            '<th>F</th><th>A</th><th>GD</th><th>Pts</th></tr>')
    rows = []
    for e in entries:
        cls  = "adv" if e["advanced"] else ""
        flag = f'<img src="{e["logo"]}" class="flag">' if e["logo"] else '<div class="nf"></div>'
        rows.append(
            f'<tr class="{cls}"><td>{e["rank"]}</td>'
            f'<td class="gt-team">{flag}<span>{_e(e["name"])}</span></td>'
            f'<td>{e["gp"]}</td><td>{e["w"]}</td><td>{e["d"]}</td><td>{e["l"]}</td>'
            f'<td>{e["gf"]}</td><td>{e["ga"]}</td><td>{e["gd"]:+d}</td><td><b>{e["pts"]}</b></td></tr>'
        )
    return f'<table class="gtable">{head}{"".join(rows)}</table>'


def build_group_view(standings: list, matches: list) -> str:
    table = group_standings_html(standings)

    by_matchday: dict = {}
    for m in matches:
        by_matchday.setdefault(m["matchday"], []).append(m)

    md_html = ""
    for md in sorted(by_matchday):
        cards = "".join(group_match_html(m) for m in by_matchday[md])
        md_html += f'<div class="gmd-hdr">Matchday {md}</div><div class="gmd-list">{cards}</div>'

    return CSS + f'<div class="gwrap">{table}{md_html}</div>'


# ── Main ───────────────────────────────────────────────────────────────────────

st.subheader("⚽ WC 2026")

c1, c2 = st.columns([6, 1])
with c1:
    st.caption(f"Last updated: {datetime.now().strftime('%H:%M:%S')}")
with c2:
    if st.button("🔄 Refresh"):
        st.cache_data.clear()
        st.rerun()

st.divider()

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
        with st.spinner("Building standings…"):
            st.html(build_group_view(standings.get(selected, []), events_by_group.get(selected, [])))
    else:
        st.info("No group-stage data yet.")

with tab_scorers:
    with st.spinner("Loading…"):
        scorers = fetch_top_scorers()

    if scorers:
        with st.spinner("Building leaderboard…"):
            st.html(build_scorers(scorers))
    else:
        st.info("No scorer data yet.")
