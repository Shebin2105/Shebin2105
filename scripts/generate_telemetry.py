#!/usr/bin/env python3
"""Generate assets/telemetry-board.svg directly from the GitHub API.

Uses Python standard library only (zero pip dependencies).
Reads GITHUB_TOKEN and GITHUB_USER (defaults to Shebin2105).
Falls back cleanly to public REST stats if GraphQL is unavailable.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USER", "Shebin2105").strip()
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUTPUT_PATH = Path("assets/telemetry-board.svg")

LANG_COLORS = {
    "Python": "#22D3EE",
    "Java": "#F59E0B",
    "TypeScript": "#60A5FA",
    "JavaScript": "#FACC15",
    "HTML": "#FB7185",
    "CSS": "#A78BFA",
    "Shell": "#10B981",
    "Jupyter Notebook": "#F97316",
    "SQL": "#38BDF8",
    "Go": "#2DD4BF",
    "C++": "#818CF8",
    "Rust": "#EA580C",
}

HEATMAP_PALETTE = ["#0E1726", "#0D2A33", "#0E4F5E", "#10B981", "#22D3EE"]
MONO = "'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"


def _req(url: str, method: str = "GET", payload: dict | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "shebin-profile-telemetry",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_graphql_contributions() -> dict | None:
    if not TOKEN:
        return None
    query = (
        "query($login: String!) { "
        "user(login: $login) { "
        "repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) { "
        "totalCount nodes { stargazerCount "
        "languages(first: 6, orderBy: {field: SIZE, direction: DESC}) { "
        "edges { size node { name color } } } } } "
        "contributionsCollection { contributionCalendar { "
        "totalContributions weeks { contributionDays { date contributionCount } } } } } }"
    )
    try:
        res = _req("https://api.github.com/graphql", "POST", {"query": query, "variables": {"login": USERNAME}})
        if isinstance(res, dict) and "data" in res and res["data"].get("user"):
            return res["data"]["user"]
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
        print(f"[telemetry] GraphQL fallback triggered: {exc}")
    return None


def fetch_rest_fallback() -> dict:
    user = _req(f"https://api.github.com/users/{USERNAME}")
    repos = _req(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner&sort=updated")
    public_repos = int(user.get("public_repos", 0)) if isinstance(user, dict) else 0
    stars = 0
    lang_counts: dict[str, int] = {}
    if isinstance(repos, list):
        for r in repos:
            if not isinstance(r, dict) or r.get("fork"):
                continue
            stars += int(r.get("stargazers_count", 0))
            lang = r.get("language")
            if lang:
                lang_counts[lang] = lang_counts.get(lang, 0) + max(1, int(r.get("size", 1)))
    return {
        "public_repos": public_repos,
        "stars": stars,
        "total_contributions": None,
        "longest_streak": None,
        "days": [],
        "langs": sorted(lang_counts.items(), key=lambda kv: kv[1], reverse=True)[:5],
    }


def compute_streak(days: list[dict]) -> int:
    best = 0
    cur = 0
    for d in days:
        if int(d.get("contributionCount", 0)) > 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def collect_metrics() -> dict:
    gql = fetch_graphql_contributions()
    if not gql:
        return fetch_rest_fallback()
    repos = gql["repositories"]
    nodes = repos.get("nodes", [])
    stars = sum(int(n.get("stargazerCount", 0)) for n in nodes)
    lang_bytes: dict[str, int] = {}
    for n in nodes:
        for edge in n.get("languages", {}).get("edges", []):
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge.get("size", 0))
    cal = gql["contributionsCollection"]["contributionCalendar"]
    all_days = [d for w in cal.get("weeks", []) for d in w.get("contributionDays", [])]
    return {
        "public_repos": int(repos.get("totalCount", len(nodes))),
        "stars": stars,
        "total_contributions": int(cal.get("totalContributions", 0)),
        "longest_streak": compute_streak(all_days),
        "days": all_days,
        "langs": sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5],
    }


def bucket_level(count: int, max_count: int) -> int:
    if count <= 0:
        return 0
    if max_count <= 4:
        return min(4, count)
    ratio = count / max_count
    if ratio < 0.22:
        return 1
    if ratio < 0.48:
        return 2
    if ratio < 0.75:
        return 3
    return 4


def render_svg(m: dict) -> str:
    w, h = 1200, 275
    cols, rows_n = 48, 7
    cell, gap = 11.0, 3.0
    gx0, gy0 = 38, 92
    days = m["days"]
    last_n = days[-(cols * rows_n):] if days else []
    pad = cols * rows_n - len(last_n)
    padded = ([{"contributionCount": 0, "date": ""}] * pad) + last_n
    max_c = max((int(d.get("contributionCount", 0)) for d in padded), default=0)

    col_groups = []
    for c in range(cols):
        rects = []
        for r in range(rows_n):
            idx = c * rows_n + r
            cnt = int(padded[idx].get("contributionCount", 0))
            lvl = bucket_level(cnt, max_c)
            x = gx0 + c * (cell + gap)
            y = gy0 + r * (cell + gap)
            rects.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell}" height="{cell}" rx="2.4" fill="{HEATMAP_PALETTE[lvl]}"/>')
        delay = f"{c * 0.05:.2f}s"
        col_groups.append(f'<g opacity="0.92"><animate attributeName="opacity" values="0.72;1;0.72" dur="5.2s" begin="{delay}" repeatCount="indefinite"/>' + "".join(rects) + "</g>")

    repos_txt = str(m["public_repos"])
    contribs_txt = f"{m['total_contributions']:,}" if m["total_contributions"] is not None else "N/A"
    streak_txt = f"{m['longest_streak']}d" if m["longest_streak"] is not None else "N/A"
    stars_txt = f"{m['stars']:,}"
    kpis = [
        ("PUBLIC REPOS", repos_txt, "#22D3EE"),
        ("COMMITS · 1Y", contribs_txt, "#10B981"),
        ("LONGEST STREAK", streak_txt, "#F59E0B"),
        ("TOTAL STARS", stars_txt, "#818CF8"),
    ]
    kpi_parts = []
    for i, (lbl, val, col) in enumerate(kpis):
        kx = 746 + (i % 2) * 212
        ky = 64 + (i // 2) * 66
        kpi_parts.append(
            f'<rect x="{kx}" y="{ky}" width="200" height="56" rx="8" fill="#0B111E" stroke="#1E2B42" stroke-width="1"/>'
            f'<rect x="{kx}" y="{ky+10}" width="3" height="36" rx="1.5" fill="{col}"/>'
            f'<text x="{kx+16}" y="{ky+22}" class="mono" font-size="8.0" fill="#64748B" letter-spacing="1.0">{html.escape(lbl)}</text>'
            f'<text x="{kx+16}" y="{ky+44}" class="mono" font-size="18" font-weight="700" fill="#F8FAFC" letter-spacing="0.4">{html.escape(val)}</text>'
            f'<circle cx="{kx+184}" cy="{ky+16}" r="2.3" fill="{col}" class="pulse"/>'
        )

    langs = m["langs"]
    total_lang = sum(v for _, v in langs) or 1
    bar_w = 412.0
    bx = 746.0
    lang_rects = []
    legend_parts = []
    lx = 746.0
    for name, val in langs:
        pct = (val / total_lang) * 100.0
        sw = max(4.0, (val / total_lang) * bar_w)
        col = LANG_COLORS.get(name, "#94A3B8")
        lang_rects.append(f'<rect x="{bx:.1f}" y="220" width="{sw:.1f}" height="10" rx="2" fill="{col}" opacity="0.9"/>')
        bx += sw
        if lx < 1100:
            short = name if len(name) <= 12 else name[:10] + ".."
            legend_parts.append(f'<circle cx="{lx+3:.1f}" cy="245" r="3" fill="{col}"/>')
            legend_parts.append(f'<text x="{lx+10:.1f}" y="248" class="mono" font-size="7.8" fill="#94A3B8">{html.escape(short)} {pct:.0f}%</text>')
            lx += max(72.0, len(short) * 5.6 + 38.0)

    synced = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    clip_note = "CONTRIBUTION MATRIX · 48-WEEK ROLLING" if days else "PUBLIC REPOSITORY TELEMETRY"
    user_esc = html.escape(USERNAME)
    user_up = html.escape(USERNAME.upper())
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="GitHub Telemetry Board for {user_esc}">',
        f'  <title>GitHub Telemetry Board — {user_esc}</title>',
        '  <defs>',
        '    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">',
        '      <stop offset="0%" stop-color="#070A11"/>',
        '      <stop offset="55%" stop-color="#0A101B"/>',
        '      <stop offset="100%" stop-color="#070B13"/>',
        '    </linearGradient>',
        '    <linearGradient id="borderShine" x1="0%" y1="0%" x2="100%" y2="100%">',
        '      <stop offset="0%" stop-color="#22D3EE" stop-opacity="0.42"/>',
        '      <stop offset="28%" stop-color="#1E293B" stop-opacity="0.8"/>',
        '      <stop offset="72%" stop-color="#1E293B" stop-opacity="0.8"/>',
        '      <stop offset="100%" stop-color="#10B981" stop-opacity="0.42"/>',
        '    </linearGradient>',
        '    <pattern id="dotGrid" width="24" height="24" patternUnits="userSpaceOnUse">',
        '      <circle cx="1" cy="1" r="0.85" fill="#1E2D45" opacity="0.55"/>',
        '    </pattern>',
        '    <clipPath id="langClip"><rect x="746" y="220" width="412" height="10" rx="5"/></clipPath>',
        '  </defs>',
        '  <style>',
        f'    .mono {{ font-family: {MONO}; }}',
        '    @keyframes softPulse { 0%, 100% { opacity: 0.5; } 50% { opacity: 1; } }',
        '    .pulse { animation: softPulse 2.8s ease-in-out infinite; }',
        '  </style>',
        f'  <rect x="0.75" y="0.75" width="{w-1.5}" height="{h-1.5}" rx="14" fill="url(#bg)" stroke="url(#borderShine)" stroke-width="1.25"/>',
        f'  <rect x="1.5" y="1.5" width="{w-3}" height="{h-3}" rx="13" fill="url(#dotGrid)" opacity="0.65"/>',
        f'  <line x1="20" y1="36" x2="{w-20}" y2="36" stroke="#1A2438" stroke-width="1"/>',
        '  <circle cx="30" cy="20" r="3" fill="#10B981" class="pulse"/>',
        '  <circle cx="43" cy="20" r="3" fill="#F59E0B" opacity="0.65"/>',
        '  <circle cx="56" cy="20" r="3" fill="#334155" opacity="0.8"/>',
        f'  <text x="72" y="23.5" class="mono" font-size="9.5" fill="#94A3B8" letter-spacing="1.4">TELEMETRY://GITHUB.{user_up}  ·  SELF-HOSTED SYNC</text>',
        f'  <text x="{w-28}" y="23.5" class="mono" font-size="9.2" fill="#10B981" text-anchor="end" letter-spacing="1.1">SYNCED: {synced}</text>',
        '  <g stroke="#10B981" stroke-width="1.2" fill="none" opacity="0.55">',
        '    <path d="M 10 20 L 10 10 L 20 10"/><path d="M 1180 10 L 1190 10 L 1190 20"/>',
        '    <path d="M 10 255 L 10 265 L 20 265"/><path d="M 1180 265 L 1190 265 L 1190 255"/>',
        '  </g>',
        f'  <text x="38" y="68" class="mono" font-size="9.0" fill="#94A3B8" letter-spacing="1.2">{clip_note}</text>',
        '  <text x="706" y="68" class="mono" font-size="8.2" fill="#22D3EE" text-anchor="end">LIVE GITHUB DATA</text>',
        '  <line x1="38" y1="78" x2="706" y2="78" stroke="#182336" stroke-width="1"/>',
        "  " + "".join(col_groups),
        '  <text x="38" y="218" class="mono" font-size="8.0" fill="#64748B">SOURCE: GITHUB API · AUTO-UPDATED EVERY 12H</text>',
        '  <text x="580" y="218" class="mono" font-size="8.0" fill="#64748B" text-anchor="end">LESS</text>',
        '  <rect x="590" y="209" width="11" height="11" rx="2" fill="#0E1726"/>',
        '  <rect x="605" y="209" width="11" height="11" rx="2" fill="#0D2A33"/>',
        '  <rect x="620" y="209" width="11" height="11" rx="2" fill="#0E4F5E"/>',
        '  <rect x="635" y="209" width="11" height="11" rx="2" fill="#10B981"/>',
        '  <rect x="650" y="209" width="11" height="11" rx="2" fill="#22D3EE"/>',
        '  <text x="670" y="218" class="mono" font-size="8.0" fill="#64748B">MORE</text>',
        "  " + "".join(kpi_parts),
        '  <text x="746" y="210" class="mono" font-size="8.4" fill="#94A3B8" letter-spacing="1.0">LANGUAGE MIX</text>',
        '  <text x="1158" y="210" class="mono" font-size="8.0" fill="#64748B" text-anchor="end">BY REPO BYTES</text>',
        '  <rect x="746" y="220" width="412" height="10" rx="5" fill="#111A2B"/>',
        '  <g clip-path="url(#langClip)">' + "".join(lang_rects) + "</g>",
        "  " + "".join(legend_parts),
        '</svg>',
    ]
    return "\n".join(svg) + "\n"


def main() -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics = collect_metrics()
    svg = render_svg(metrics)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(f"[telemetry] Wrote {OUTPUT_PATH} ({len(svg)} bytes) for {USERNAME}")


if __name__ == "__main__":
    main()
