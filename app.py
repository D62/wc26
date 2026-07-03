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
                "abbr"  : t.get("abbreviation", ""),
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
                "abbr" : t.get("abbreviation", ""),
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


# ── Bracket builder (native widgets) ──────────────────────────────────────────
# Cards are pinned to fixed pixel heights (CARD_H_PX) and spaced with blank
# spacer blocks (round_spacing()), so — unlike a proportional CSS grid — each
# card's vertical position is a known pixel offset, the same at any viewport
# width. That makes it safe to draw literal connector lines again: a thin
# st.columns() slot between two rounds, filled with plain bordered <div>s
# whose `top` offsets come from that same pixel math (see card_top_y()) and
# whose widths are percentages, not raster pixels, so they stay correct next
# to their round's cards regardless of screen size.

# Every card is forced to the same fixed pixel height — content otherwise
# varies (a date/live caption, a two-team TBD placeholder with no footer),
# which broke the spacer math below since it assumes a uniform card size.
CARD_H_PX    = 112  # fixed content height passed to st.container(height=...) —
                     # tall enough for 2 team rows + a live/kickoff caption
                     # line, each clamped to one row by the ellipsis CSS rule
                     # in Main (no more occasional 2-line-wrapped team name),
                     # measured at ~108px natural content height for a
                     # 3-line card in a real browser — finished matches drop
                     # the caption line entirely so they render a bit shorter
                     # than the box, which is intentional (no "Full time"
                     # filler text wanted there)
CARD_UNIT_PX = 128  # CARD_H_PX + Streamlit's own inter-element margin (measured)
ELEM_MARGIN  = CARD_UNIT_PX - CARD_H_PX  # every element (card or spacer) adds this after itself


def _e(s):
    return html_mod.escape(str(s) if s else "")


def round_spacing(round_index: int) -> tuple:
    """(top_spacer_px, between_spacer_px) for the n-th round after R32 (0 =
    R32 itself). Standard tournament-bracket spacing: each round's cards are
    twice as far apart as the previous round's, so that card i is centered
    on the midpoint of the two cards feeding it in the previous round.

    Each spacer is itself a Streamlit element, so it carries the same
    trailing ELEM_MARGIN a card does — subtracted here so the *realized* gap
    (spacer height + its automatic margin) matches the formula's span, not
    the formula's span *plus* an extra margin.
    """
    span = CARD_UNIT_PX * (2 ** round_index - 1)
    top = max(0, span // 2 - ELEM_MARGIN) if span else 0
    between = max(0, span - ELEM_MARGIN) if span else 0
    return top, between


def render_spacer(px: int) -> None:
    if px > 0:
        st.container(height=px, border=False)


def card_top_y(round_index: int, idx: int) -> float:
    """Pixel offset of card `idx`'s top edge within round `round_index`'s
    column, measured from the same reference point every round column
    shares (right after its header line) — i.e. the *actual* rendered
    position, unlike round_spacing()'s margin-corrected spacer heights."""
    span = CARD_UNIT_PX * (2 ** round_index - 1)
    period = CARD_UNIT_PX * (2 ** round_index)
    return span // 2 + idx * period


def connector_html(n_from: int, round_index: int) -> str:
    """Lines joining round `round_index`'s n_from cards, pairwise, to the
    n_from/2 cards of the next round — a thin <div> per line segment,
    positioned with the same pixel math as the cards themselves so they
    meet the card edges exactly, and sized with percentage widths so they
    stay correct at any viewport width."""
    total_h = card_top_y(round_index, n_from - 1) + CARD_H_PX
    mx = 50  # midpoint, in %
    color = "rgba(120,120,120,0.55)"
    lines = []
    for j in range(n_from // 2):
        yt = card_top_y(round_index, 2 * j) + CARD_H_PX / 2
        yb = card_top_y(round_index, 2 * j + 1) + CARD_H_PX / 2
        ym = (yt + yb) / 2
        lines += [
            f'<div style="position:absolute;top:{yt:.1f}px;left:0;width:{mx}%;border-top:1.5px solid {color}"></div>',
            f'<div style="position:absolute;top:{yb:.1f}px;left:0;width:{mx}%;border-top:1.5px solid {color}"></div>',
            f'<div style="position:absolute;top:{yt:.1f}px;left:{mx}%;height:{yb - yt:.1f}px;border-left:1.5px solid {color}"></div>',
            f'<div style="position:absolute;top:{ym:.1f}px;left:{mx}%;width:{100 - mx}%;border-top:1.5px solid {color}"></div>',
        ]
    return f'<div style="position:relative;height:{total_h:.1f}px">' + "".join(lines) + "</div>"


def render_match_card(evt, feeders=(None, None), card_key: str = "mctbd-third") -> None:
    """One native bordered card per match, clickable as a whole (an invisible
    st.html() anchor is overlaid on the container via a CSS class hook — see
    the `st-key-mc-*` rule injected in Main) — st.markdown() links get
    intercepted by Streamlit's router and never navigate, and a separate
    visible "Details" link doesn't fit these narrow columns.

    `feeders` are the previous round's ref labels (e.g. ("R32 · 5", "R32 ·
    6")); TBD slots show "R32 · 5" instead of ESPN's raw placeholder text
    ("Winner " is dropped to keep it to one line at this column width),
    since ESPN's own labels use FIFA's official match numbering, which
    doesn't match the position these teams occupy in *our* re-ordered bracket.

    Every card — TBD or real — gets a `key`, all containing "mc" somewhere in
    the name, so the padding/gap-tightening CSS rule in Main can target every
    card alike, while the click-overlay/hover rules (scoped to the "mc-"
    real-match prefix specifically — TBD keys use "mctbd-" instead, which
    doesn't match) only ever apply to real, clickable matches.
    """
    if evt is None:
        fh, fa = feeders
        with st.container(border=True, height=CARD_H_PX, gap="xxsmall", key=card_key):
            st.caption(fh or "TBD")
            st.caption(fa or "TBD")
        return

    h, a = evt["home"], evt["away"]
    state = evt["state"]

    with st.container(border=True, height=CARD_H_PX, gap="xxsmall", key=f"mc-{evt['id']}"):
        st.html(f'<a class="mc-cover" href="?match={_e(evt["id"])}"></a>')
        for t, feeder in ((h, feeders[0]), (a, feeders[1])):
            tbd  = _is_placeholder(t["name"])
            name = feeder if tbd and feeder else (t["abbr"] or t["name"] or "TBD")
            score = f"  {t['score']}" if t["score"] != "" else ""
            c1, c2 = st.columns([1, 3], vertical_alignment="center", gap="xxsmall")
            with c1:
                if t["logo"]:
                    st.image(t["logo"], width=18)
            with c2:
                if tbd:
                    st.caption(name)
                else:
                    st.markdown((f"**{name}**" if t.get("winner") else name) + score)

        if state == "in":
            st.caption("🟢 LIVE" + (f" · ⏱ {evt['clock']}" if evt.get("clock") else ""))
        elif state == "pre" and evt.get("date"):
            st.caption(fmt_dt(evt["date"]))


def render_bracket(events_by_id: dict) -> None:
    r32_order = build_r32_order(events_by_id)

    rounds = [
        ("Round of 32",   r32_order),
        ("Round of 16",   R16_ORDER),
        ("Quarterfinals", QF_ORDER),
        ("Semifinals",    SF_ORDER),
        ("Final",        [FINAL_ID]),
    ]

    # Round columns and thin connector columns interleaved: round i lives at
    # cols[2i], the connector between round i and i+1 at cols[2i+1].
    spec = []
    for i in range(len(rounds)):
        spec.append(10)
        if i < len(rounds) - 1:
            spec.append(2)

    third = next(
        (e for e in events_by_id.values() if e.get("round") == "3rd Place Playoff"),
        None,
    )

    # Below ~640px Streamlit's own responsive CSS wraps st.columns() onto
    # separate lines (each round stacked full-width, one under the other)
    # instead of keeping them side by side — which destroys the bracket's
    # tree shape entirely on a phone. Wrapping the row in this keyed
    # container lets the "bracket-scroll" CSS rule (in Main) force the row
    # to stay horizontal and scroll sideways instead of wrapping.
    with st.container(key="bracket-scroll"):
        cols = st.columns(spec, gap="xsmall")

        # `prev_refs` are the previous round's ref labels; slot j in this
        # round is fed by prev_refs[2j] / prev_refs[2j+1] — see
        # render_match_card's feeders.
        prev_refs: list = []
        for i, (rnd, slot_ids) in enumerate(rounds):
            short = ROUND_SHORT.get(rnd, rnd)
            top_spacer, between_spacer = round_spacing(i)
            refs = []
            with cols[2 * i]:
                st.markdown(f"**:red[{short}]**")
                render_spacer(top_spacer)
                for idx, eid in enumerate(slot_ids):
                    if idx > 0:
                        render_spacer(between_spacer)
                    evt = events_by_id.get(eid) if eid else None
                    ref = short if rnd == "Final" else f"{short} · {idx + 1}"
                    refs.append(ref)
                    feeders = (prev_refs[2 * idx], prev_refs[2 * idx + 1]) if prev_refs else (None, None)
                    render_match_card(evt, feeders, card_key=f"mctbd-r{i}-{idx}")

                # Rendered right under the Final card, in the same column,
                # rather than as its own row below — a separate row would
                # start only after R32's much taller column ends, stranding
                # it far below the Final match instead of directly underneath.
                if rnd == "Final" and third:
                    st.divider()
                    st.markdown("**:orange[🥉 3rd Place]**")
                    render_match_card(third)
            prev_refs = refs

            if i < len(rounds) - 1:
                with cols[2 * i + 1]:
                    st.markdown("&nbsp;")  # matches the round header's own line height
                    st.html(connector_html(len(slot_ids), i))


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
                # `from`/`group` let the match page send "← Back" here
                # instead of defaulting to the Bracket tab.
                href = f'?match={_e(m["id"])}&from=groups&group={quote(m.get("group", ""))}'
                st.html(f'<div style="text-align:right"><a href="{href}">Details →</a></div>')


# ── Match detail page ─────────────────────────────────────────────────────────

def render_match_page(match_id: str) -> None:
    """Full-info page for a single match — teams, score/kickoff, venue photo,
    and the goal/card timeline with each scorer's photo next to their name."""
    # A real <a> via st.html() — st.markdown()'s own links get intercepted by
    # Streamlit's router and never navigate. If this match was opened from a
    # group's match list, send "Back" there (with that group re-selected)
    # instead of defaulting to the Bracket tab.
    if st.query_params.get("from") == "groups" and st.query_params.get("group"):
        back_href = f'?tab=groups&group={quote(st.query_params["group"])}'
    else:
        back_href = "?"
    st.html(f'<a href="{back_href}">← Back</a>')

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

# Streamlit's own markdown text defaults to overflow-wrap:break-word, which
# forces ugly mid-word breaks ("Netherlan-ds") in the bracket's narrow round
# columns. Relaxing it to `normal` only changes wrapping behavior — team
# names simply wrap at spaces (or, rarely, overflow slightly) instead —
# nothing here depends on theme/color, so it's safe regardless of light/dark.
#
# The second/third rules make whole bracket cards clickable: st.container(
# key=...) gets a "st-key-<key>" class, so a full-cover <a> (itself rendered
# via st.html() — st.markdown() links get intercepted by Streamlit's router
# and never navigate) can be absolutely positioned over it. The anchor has no
# visible content, so it only intercepts clicks — the card's real content
# paints normally underneath. Every element Streamlit renders is auto-wrapped
# in its own `.stElementContainer`, which is itself `position: relative` —
# that would otherwise become the anchor's containing block instead of the
# card, sizing it to the wrapper's own collapsed (0×0) box. Forcing those
# wrappers back to `static` lets positioning bubble up to the card itself.
#
# The next rule shrinks Streamlit's default bordered-container padding
# (15px) down for every bracket card, TBD or real — CARD_H_PX is calibrated
# against this exact value, so if it changes here it must change there too.
#
# The rule after that clamps every card's team-name line to one row — an
# unabbreviated country name (no ESPN `abbr`) would otherwise wrap to two
# lines and, doubled across both teams, forced CARD_H_PX up to 156 just to
# fit that rare case without an internal scrollbar. Ellipsis-truncating
# instead keeps every card's content the same three-row height, so the
# fixed box can shrink to match it instead of leaving empty space below
# for the common one-line case.
st.html(
    '<style>'
    '[data-testid="stMarkdownContainer"] p '
    '{ overflow-wrap: normal !important; word-break: normal !important; }'
    'div[class*="st-key-mc-"] { position: relative; cursor: pointer; }'
    'div[class*="st-key-mc-"]:hover { filter: brightness(1.12); }'
    'div[class*="st-key-mc-"] .stElementContainer { position: static !important; }'
    'a.mc-cover { position: absolute; inset: 0; z-index: 5; }'
    'div[class*="st-key-mc"] { padding: 6px 8px !important; }'
    'div[class*="st-key-mc"] [data-testid="stMarkdownContainer"] p, '
    'div[class*="st-key-mc"] [data-testid="stCaptionContainer"] p '
    '{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }'
    # Below Streamlit's own ~640px breakpoint it wraps st.columns() onto
    # separate lines instead of keeping them side by side, which would stack
    # every round full-width instead of preserving the bracket's tree shape.
    # The round row's columns normally get percentage-based flex-basis
    # (relative to the row's own box) — inside an overflow-x:auto ancestor
    # that percentage basis has nothing stable to resolve against and blows
    # up to thousands of pixels, so each column is pinned to a fixed pixel
    # width instead (round columns wider than the connector columns between
    # them, matching the 10:2 weight `spec` passed to st.columns() below).
    # That gives the row a fixed total content width wider than any phone
    # screen, and the keyed wrapper's own overflow-x turns the excess into a
    # swipeable scroll area rather than letting it wrap.
    '.st-key-bracket-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; padding-bottom: 6px; }'
    '.st-key-bracket-scroll > div > [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; width: max-content; }'
    # Streamlit's own responsive rule sets each column's min-width to
    # ~100% of the row (its mobile-stacking mechanism) — that has to be
    # overridden too, or it wins over the fixed flex-basis below and every
    # column still renders full-row-width regardless of the 114/17px flex.
    '.st-key-bracket-scroll > div > [data-testid="stHorizontalBlock"] > '
    '[data-testid="stColumn"]:nth-child(odd) '
    '{ flex: 0 0 114px !important; width: 114px !important; min-width: 114px !important; }'
    '.st-key-bracket-scroll > div > [data-testid="stHorizontalBlock"] > '
    '[data-testid="stColumn"]:nth-child(even) '
    '{ flex: 0 0 17px !important; width: 17px !important; min-width: 17px !important; }'
    '</style>'
)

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

TAB_LABELS = ["🏆 Bracket", "🌍 Groups", "👟 Top Scorers"]
default_tab = TAB_LABELS[1] if st.query_params.get("tab") == "groups" else TAB_LABELS[0]
tab_bracket, tab_groups, tab_scorers = st.tabs(TAB_LABELS, default=default_tab)

with tab_bracket:
    with st.spinner("Loading…"):
        raw = fetch_all_ko()

    events_by_id = parse_events(raw)

    if any(e["state"] == "in" for e in events_by_id.values()):
        st.success("🟢 Match in progress — hit Refresh for latest")

    if events_by_id:
        with st.spinner("Building bracket…"):
            render_bracket(events_by_id)
    else:
        st.info("No knockout data yet.")

with tab_groups:
    with st.spinner("Loading…"):
        group_raw = fetch_group_stage_events()

    events_by_group = parse_group_events(group_raw)

    if events_by_group:
        standings    = compute_group_standings(events_by_group)
        group_names  = sorted(events_by_group.keys())
        requested    = st.query_params.get("group")
        default_idx  = group_names.index(requested) if requested in group_names else 0
        selected     = st.selectbox("Group", group_names, index=default_idx)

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
