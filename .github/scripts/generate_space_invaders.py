import datetime
import json
import os
import sys
import urllib.request

USERNAME = os.environ.get("GH_USERNAME", "miguelmarqs")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
OUT_SVG = os.environ.get("SVG_OUTPUT_PATH", "space-invaders.svg")
OUT_STATS = os.environ.get("STATS_OUTPUT_PATH", "stats-card.svg")

DARK_COLOR_MAP = {
    "#ebedf0": "#161b22",
    "#9be9a8": "#0e4429",
    "#40c463": "#006d32",
    "#30a14e": "#26a641",
    "#216e39": "#39d353",
}


def fetch_github_data(local_json_path=None):
    if local_json_path and os.path.exists(local_json_path):
        with open(local_json_path, "r", encoding="utf-8-sig") as f:
            payload = json.load(f)
        return payload["data"]["user"]

    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN / GH_TOKEN is required to query GitHub GraphQL API.")

    query = """
    query($login: String!) {
      user(login: $login) {
        followers { totalCount }
        pullRequests(states: MERGED) { totalCount }
        issues { totalCount }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                color
              }
            }
          }
        }
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node {
                  name
                  color
                }
              }
            }
          }
        }
      }
    }
    """
    body = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "commit-defender-svg-generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if "errors" in payload:
        raise RuntimeError(f"GraphQL errors: {payload['errors']}")
    return payload["data"]["user"]


def map_color(raw_color, count):
    c = (raw_color or "").lower()
    if c in DARK_COLOR_MAP:
        return DARK_COLOR_MAP[c]
    if count <= 0:
        return "#161b22"
    if count <= 2:
        return "#0e4429"
    if count <= 5:
        return "#006d32"
    if count <= 10:
        return "#26a641"
    return "#39d353"


def pick_targets(weeks, max_targets=8):
    active_by_col = {}
    all_active = []
    for c, week in enumerate(weeks):
        for r, day in enumerate(week["contributionDays"]):
            cnt = int(day["contributionCount"])
            if cnt > 0:
                col_color = map_color(day.get("color"), cnt)
                item = (c, r, cnt, col_color)
                all_active.append(item)
                if c not in active_by_col or cnt > active_by_col[c][2]:
                    active_by_col[c] = item

    if not all_active:
        return [(26, 3, 1, "#39d353")]

    cols = sorted(active_by_col.keys())
    if len(cols) <= max_targets:
        selected = [active_by_col[c] for c in cols]
        used = {(x[0], x[1]) for x in selected}
        extras = sorted(
            [x for x in all_active if (x[0], x[1]) not in used],
            key=lambda x: (-x[2], x[0]),
        )
        for ex in extras:
            if len(selected) >= max_targets:
                break
            selected.append(ex)
        return sorted(selected, key=lambda x: (x[0], x[1]))

    selected = []
    n = len(cols)
    for b in range(max_targets):
        lo = int(b * n / max_targets)
        hi = int((b + 1) * n / max_targets)
        bucket_cols = cols[lo:hi] if hi > lo else [cols[lo]]
        best = max((active_by_col[c] for c in bucket_cols), key=lambda x: x[2])
        selected.append(best)
    return sorted(selected, key=lambda x: (x[0], x[1]))


def generate_space_invaders_svg(calendar):
    weeks = calendar["weeks"]
    total_contribs = int(calendar["totalContributions"])
    num_cols = len(weeks)

    WIDTH = 840
    HEIGHT = 240
    CELL = 10
    GAP = 3.5
    STEP = CELL + GAP
    grid_w = num_cols * STEP - GAP
    START_X = (WIDTH - grid_w) / 2.0
    START_Y = 56.0
    LASER_START_Y = 186.0

    targets = pick_targets(weeks, max_targets=8)
    target_coords = {(t[0], t[1]) for t in targets}

    cells_svg = []
    month_labels = []
    last_month = None
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    for c, week in enumerate(weeks):
        days = week["contributionDays"]
        if days:
            dt = datetime.date.fromisoformat(days[0]["date"])
            if dt.month != last_month and (c == 0 or c < num_cols - 1):
                mx = START_X + c * STEP
                month_labels.append(f'    <text x="{mx:.1f}" y="48">{month_names[dt.month - 1]}</text>')
                last_month = dt.month

        for r, day in enumerate(days):
            if (c, r) in target_coords:
                continue
            x = START_X + c * STEP
            y = START_Y + r * STEP
            cnt = int(day["contributionCount"])
            color = map_color(day.get("color"), cnt)
            cells_svg.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="{CELL}" height="{CELL}" rx="2" ry="2" fill="{color}"/>'
            )

    n_targets = len(targets)
    CYCLE_SEC = max(10.0, n_targets * 2.0)
    SLOT = 100.0 / n_targets

    ship_kf = []
    target_kf_css = []
    laser_kf_css = []
    ring_kf_css = []
    target_rects = []
    lasers_svg = []
    rings_svg = []

    first_cx = START_X + targets[0][0] * STEP + CELL / 2.0
    ship_kf.append(f"        0.00% {{ transform: translateX({first_cx:.1f}px); }}")

    for idx, (tc, tr, cnt, base_color) in enumerate(targets):
        cx = START_X + tc * STEP + CELL / 2.0
        cy = START_Y + tr * STEP + CELL / 2.0
        tx = START_X + tc * STEP
        ty = START_Y + tr * STEP

        t0 = idx * SLOT
        t_arrive = t0 + SLOT * 0.36
        t_fire_start = t0 + SLOT * 0.42
        t_impact = t0 + SLOT * 0.62
        t_explode_peak = t0 + SLOT * 0.70
        t_gone = t0 + SLOT * 0.82
        t_leave = t0 + SLOT * 0.84

        ship_kf.append(f"        {t_arrive:.2f}% {{ transform: translateX({cx:.1f}px); }}")
        ship_kf.append(f"        {t_leave:.2f}% {{ transform: translateX({cx:.1f}px); }}")

        travel_y = cy - LASER_START_Y
        laser_kf_css.append(f"""      @keyframes laser{idx} {{
        0.00%, {max(0.0, t_fire_start - 0.1):.2f}% {{ opacity: 0; transform: translateY(0px); }}
        {t_fire_start:.2f}% {{ opacity: 1; transform: translateY(0px); }}
        {t_impact:.2f}% {{ opacity: 1; transform: translateY({travel_y:.1f}px); }}
        {min(99.9, t_impact + 0.3):.2f}%, 100.00% {{ opacity: 0; transform: translateY({travel_y:.1f}px); }}
      }}""")

        lasers_svg.append(
            f'    <g style="animation: laser{idx} {CYCLE_SEC:.0f}s linear infinite;">\n'
            f'      <line x1="{cx - 3:.1f}" y1="{LASER_START_Y:.1f}" x2="{cx - 3:.1f}" y2="{LASER_START_Y - 12:.1f}" class="laser-beam"/>\n'
            f'      <line x1="{cx + 3:.1f}" y1="{LASER_START_Y:.1f}" x2="{cx + 3:.1f}" y2="{LASER_START_Y - 12:.1f}" class="laser-beam"/>\n'
            f'    </g>'
        )

        target_kf_css.append(f"""      @keyframes blast{idx} {{
        0.00%, {max(0.0, t_impact - 0.1):.2f}% {{ opacity: 1; transform: scale(1); fill: {base_color}; }}
        {t_impact:.2f}% {{ opacity: 1; transform: scale(1.45); fill: #ffffff; }}
        {t_explode_peak:.2f}% {{ opacity: 0.9; transform: scale(1.85); fill: #ff2e88; }}
        {t_gone:.2f}%, 97.50% {{ opacity: 0.18; transform: scale(1); fill: #161b22; }}
        100.00% {{ opacity: 1; transform: scale(1); fill: {base_color}; }}
      }}""")

        target_rects.append(
            f'    <rect x="{tx:.1f}" y="{ty:.1f}" width="{CELL}" height="{CELL}" rx="2" ry="2" '
            f'style="animation: blast{idx} {CYCLE_SEC:.0f}s linear infinite; transform-origin: {cx:.1f}px {cy:.1f}px; filter: drop-shadow(0 0 3px #39d353);"/>'
        )

        ring_kf_css.append(f"""      @keyframes ring{idx} {{
        0.00%, {max(0.0, t_impact - 0.1):.2f}% {{ opacity: 0; transform: scale(0.3); }}
        {t_impact:.2f}% {{ opacity: 1; transform: scale(0.6); }}
        {t_gone:.2f}% {{ opacity: 0; transform: scale(2.4); }}
        100.00% {{ opacity: 0; transform: scale(0.3); }}
      }}""")

        rings_svg.append(
            f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="8" fill="none" stroke="#ff2e88" stroke-width="1.8" '
            f'style="animation: ring{idx} {CYCLE_SEC:.0f}s ease-out infinite; transform-origin: {cx:.1f}px {cy:.1f}px;"/>'
        )

    ship_kf.append(f"        100.00% {{ transform: translateX({first_cx:.1f}px); }}")

    stars = [
        (45, 58, 1.0, 0.30), (112, 168, 1.2, 0.25), (210, 46, 0.9, 0.35),
        (305, 174, 1.1, 0.22), (420, 170, 1.3, 0.28), (540, 44, 0.9, 0.30),
        (650, 172, 1.2, 0.26), (760, 50, 1.0, 0.35), (805, 166, 1.1, 0.25),
    ]
    stars_svg = [
        f'    <circle cx="{sx}" cy="{sy}" r="{sr}" fill="#8b949e" opacity="{so}"/>'
        for sx, sy, sr, so in stars
    ]

    total_fmt = f"{total_contribs:,}"
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" height="{HEIGHT}">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#0d1117"/>
      <stop offset="100%" stop-color="#090d13"/>
    </linearGradient>
    <style>
      @keyframes shipPatrol {{
{chr(10).join(ship_kf)}
      }}
      @keyframes thruster {{
        0%, 100% {{ opacity: 0.95; transform: scaleY(1); }}
        50% {{ opacity: 0.45; transform: scaleY(0.65); }}
      }}
      @keyframes pulseDot {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.35; }}
      }}
{chr(10).join(laser_kf_css)}
{chr(10).join(target_kf_css)}
{chr(10).join(ring_kf_css)}
      .ship-body {{ fill: #00f5d4; filter: drop-shadow(0 0 6px #00f5d4); }}
      .ship-cockpit {{ fill: #ffffff; }}
      .ship-thruster {{ fill: #ff2e88; filter: drop-shadow(0 0 5px #ff2e88); animation: thruster 0.25s infinite; transform-origin: 13px 17px; }}
      .laser-beam {{ stroke: #ff2e88; stroke-width: 2.4; stroke-linecap: round; filter: drop-shadow(0 0 5px #ff2e88); }}
      .hud-text {{ font-family: "Courier New", Courier, monospace; font-size: 11px; fill: #8b949e; font-weight: bold; letter-spacing: 0.4px; }}
      .hud-val {{ fill: #00f5d4; font-weight: bold; }}
      .hud-green {{ fill: #39d353; font-weight: bold; }}
      .live-dot {{ fill: #39d353; animation: pulseDot 1.6s infinite; }}
    </style>
  </defs>

  <rect width="{WIDTH}" height="{HEIGHT}" rx="12" ry="12" fill="url(#bgGrad)" stroke="#30363d" stroke-width="1.2"/>
  <g id="stars">
{chr(10).join(stars_svg)}
  </g>

  <g transform="translate(28, 25)">
    <text x="0" y="0" class="hud-text">ARCADE: <tspan class="hud-val">COMMIT DEFENDER</tspan></text>
    <text x="245" y="0" class="hud-text">CONTRIBUTIONS (1Y): <tspan class="hud-green">{total_fmt}</tspan></text>
    <circle cx="695" cy="-4" r="3.5" class="live-dot"/>
    <text x="705" y="0" class="hud-text">LIVE <tspan class="hud-green">24/7</tspan></text>
  </g>
  <line x1="28" y1="35" x2="{WIDTH - 28}" y2="35" stroke="#21262d" stroke-width="1"/>

  <g font-family="Courier New, monospace" font-size="9" fill="#8b949e">
{chr(10).join(month_labels)}
  </g>
  <g id="commit-grid">
{chr(10).join(cells_svg)}
  </g>
  <g id="targets">
{chr(10).join(target_rects)}
  </g>
  <g id="shockwaves">
{chr(10).join(rings_svg)}
  </g>
  <g id="lasers">
{chr(10).join(lasers_svg)}
  </g>

  <line x1="28" y1="184" x2="{WIDTH - 28}" y2="184" stroke="#21262d" stroke-dasharray="4 4" stroke-width="1"/>

  <g id="defender-ship" style="animation: shipPatrol {CYCLE_SEC:.0f}s ease-in-out infinite;">
    <g transform="translate(-13, 188)">
      <polygon points="10,16 13,24 16,16" class="ship-thruster"/>
      <polygon points="13,0 10,6 6,7 4,12 0,16 6,15 10,13 13,8 16,13 20,15 26,16 22,12 20,7 16,6" class="ship-body"/>
      <polygon points="11,7 15,7 14,11 12,11" class="ship-cockpit"/>
    </g>
  </g>

  <g transform="translate(28, 224)">
    <text x="0" y="0" font-family="Courier New, monospace" font-size="10" fill="#58a6ff">REAL COMMIT HISTORY • AUTO-SYNCED VIA GITHUB ACTIONS</text>
    <text x="640" y="0" font-family="Courier New, monospace" font-size="10" fill="#8b949e">SYNC: {now_utc}</text>
  </g>
</svg>
'''


def generate_stats_svg(user):
    cal = user["contributionsCollection"]["contributionCalendar"]
    total_contribs = int(cal["totalContributions"])
    merged_prs = int(user["pullRequests"]["totalCount"])
    followers = int(user["followers"]["totalCount"])
    repos = user["repositories"]
    public_repos = int(repos["totalCount"])
    total_stars = sum(int(n["stargazerCount"]) for n in repos["nodes"])

    lang_totals = {}
    lang_colors = {}
    for repo in repos["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            size = int(edge["size"])
            color = edge["node"].get("color") or "#58a6ff"
            lang_totals[name] = lang_totals.get(name, 0) + size
            lang_colors[name] = color

    top_langs = sorted(lang_totals.items(), key=lambda x: -x[1])[:6]
    total_bytes = sum(sz for _, sz in top_langs) or 1

    # Stacked progress bar for top languages (width 360px at x=452, y=58)
    bar_x = 452.0
    bar_w = 360.0
    bar_segs = []
    cur_x = bar_x
    for name, sz in top_langs:
        seg_w = (sz / total_bytes) * bar_w
        bar_segs.append(
            f'    <rect x="{cur_x:.1f}" y="58" width="{max(2.0, seg_w):.1f}" height="10" fill="{lang_colors[name]}"/>'
        )
        cur_x += seg_w

    # 2-column legend for top 6 languages
    legend_svg = []
    for idx, (name, sz) in enumerate(top_langs):
        pct = (sz / total_bytes) * 100.0
        col = idx % 2
        row = idx // 2
        lx = 452 + col * 185
        ly = 94 + row * 24
        legend_svg.append(
            f'    <circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{lang_colors[name]}"/>\n'
            f'    <text x="{lx + 16}" y="{ly}" class="label">{name}</text>\n'
            f'    <text x="{lx + 168}" y="{ly}" text-anchor="end" class="pct">{pct:.1f}%</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 175" width="100%" height="175">
  <defs>
    <clipPath id="barClip">
      <rect x="452" y="58" width="360" height="10" rx="5" ry="5"/>
    </clipPath>
    <style>
      .card-bg {{ fill: #0d1117; stroke: #30363d; stroke-width: 1.2; }}
      .heading {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; font-size: 14px; font-weight: 700; fill: #00f5d4; letter-spacing: 0.4px; }}
      .label {{ font-family: "Courier New", Courier, monospace; font-size: 12px; fill: #c9d1d9; }}
      .val {{ font-family: "Courier New", Courier, monospace; font-size: 13px; font-weight: 700; fill: #ffffff; }}
      .val-green {{ fill: #39d353; }}
      .val-pink {{ fill: #ff2e88; }}
      .pct {{ font-family: "Courier New", Courier, monospace; font-size: 11px; fill: #8b949e; }}
    </style>
  </defs>

  <!-- Left Card: GitHub Stats -->
  <rect x="0.6" y="0.6" width="410" height="173.8" rx="12" ry="12" class="card-bg"/>
  <text x="24" y="32" class="heading">GITHUB ANALYTICS</text>
  <line x1="24" y1="43" x2="386" y2="43" stroke="#21262d" stroke-width="1"/>

  <text x="24" y="70" class="label">Contributions (1Y)</text>
  <text x="386" y="70" text-anchor="end" class="val val-green">{total_contribs:,}</text>

  <text x="24" y="96" class="label">Merged Pull Requests</text>
  <text x="386" y="96" text-anchor="end" class="val val-pink">{merged_prs:,}</text>

  <text x="24" y="122" class="label">Public Repositories</text>
  <text x="386" y="122" text-anchor="end" class="val">{public_repos:,}</text>

  <text x="24" y="148" class="label">Total Stars / Followers</text>
  <text x="386" y="148" text-anchor="end" class="val">{total_stars:,} ★ · {followers:,}</text>

  <!-- Right Card: Top Languages -->
  <rect x="428.6" y="0.6" width="410.8" height="173.8" rx="12" ry="12" class="card-bg"/>
  <text x="452" y="32" class="heading">TOP LANGUAGES</text>
  <line x1="452" y1="43" x2="812" y2="43" stroke="#21262d" stroke-width="1"/>

  <rect x="452" y="58" width="360" height="10" rx="5" ry="5" fill="#161b22"/>
  <g clip-path="url(#barClip)">
{chr(10).join(bar_segs)}
  </g>

  <g>
{chr(10).join(legend_svg)}
  </g>
</svg>
'''


if __name__ == "__main__":
    local_file = sys.argv[1] if len(sys.argv) > 1 else None
    user_data = fetch_github_data(local_file)
    cal = user_data["contributionsCollection"]["contributionCalendar"]

    svg_content = generate_space_invaders_svg(cal)
    with open(OUT_SVG, "w", encoding="utf-8") as f:
        f.write(svg_content)

    stats_content = generate_stats_svg(user_data)
    with open(OUT_STATS, "w", encoding="utf-8") as f:
        f.write(stats_content)

    print(f"Generated {OUT_SVG} ({len(svg_content)}B) & {OUT_STATS} ({len(stats_content)}B) for {USERNAME}.")
