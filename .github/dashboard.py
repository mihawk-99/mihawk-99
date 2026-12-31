"""Refresh Mihawk's public portfolio. Requires Python 3 and the GitHub CLI."""
import adoption
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
OWNER = "mihawk-99"
COMPAT = "MihawkOS-Compatibility"
REPOS = {
    "PS5_Vulkan": "PS5 Vulkan",
    "PS5_Mariachii": "Mariachii",
    "PS5_RetroArch": "RetroArch",
    "PS5_MihawkOS": "MihawkOS",
    "PS5_MihawkGen": "MihawkGen",
    "PS5_VulkanTemplate": "Vulkan Template",
}
START, END = "<!-- dashboard:start -->", "<!-- dashboard:end -->"


def api(path, *options):
    raw = subprocess.check_output(["gh", "api", f"repos/{OWNER}/{path}", *options], timeout=90)
    return json.loads(raw)


def games_tested(data):
    if data.get("examples") is not False or not data.get("reports"):
        raise ValueError("No published compatibility reports. Keeping the last good dashboard.")
    # Match the grouping on the MihawkOS Compatibility page.
    return len({("app", str(r["appid"])) if r.get("appid") else ("name", r["game"].lower())
                for r in data["reports"]})


def project(repo):
    meta = api(repo)
    if meta["private"] or meta["full_name"] != f"{OWNER}/{repo}":
        raise ValueError(f"Unexpected repository: {repo}")
    pages = api(f"{repo}/releases?per_page=100", "--paginate", "--slurp")
    releases = [r for page in pages for r in page if r["published_at"] and not r["draft"]]
    latest = max(releases, key=lambda r: r["published_at"], default=None)
    downloads = sum(a["download_count"] for r in releases for a in r["assets"])
    return dict(repo=repo, name=REPOS[repo], stars=meta["stargazers_count"], downloads=downloads,
                latest=latest, pushed=datetime.fromisoformat(meta["pushed_at"].replace("Z", "+00:00")))


def project_link(p):
    return f'<a href="https://github.com/{OWNER}/{p["repo"]}">{p["name"]}</a>'


def release_link(p, include_name=False):
    release = p["latest"]
    if not release:
        return "—"
    tag = release["tag_name"]
    url = f'https://github.com/{OWNER}/{p["repo"]}/releases/tag/{quote(tag, safe="")}'
    short = re.sub(r"-preview\.\d+\.(\d+)\.g[0-9a-f]+$", r" preview #\1", tag)
    label = escape(short if len(short) < 30 else short[:26] + "…")
    prefix = p["name"] + " " if include_name else ""
    return f'<a href="{url}">{prefix}{label}</a>'


def render(projects, games, today, built):
    stars = sum(p["stars"] for p in projects)
    downloads = sum(p["downloads"] for p in projects)
    ordered = sorted(projects, key=lambda p: p["pushed"], reverse=True)
    active = [p for p in ordered if today - p["pushed"].date() < timedelta(days=30)]
    released = sorted((p for p in projects if p["latest"]),
                      key=lambda p: p["latest"]["published_at"], reverse=True)
    divider = " &nbsp;·&nbsp; "
    alt = f"{stars:,} project stars, {downloads:,} release asset downloads, 🦋 Built on My Work — {built:,} public repositories"
    text = [
        '<p align="center">',
        f'  <a href="https://github.com/{OWNER}/{OWNER}/blob/main/BUILT-ON.md"><img src="./dashboard.svg" width="100%" alt="{alt}"></a>',
        '</p>', '',
    ]
    if released:
        latest = divider.join(release_link(p, True) for p in released[:3])
        text += ['<p align="center">', f'  <strong>Latest releases</strong> &nbsp; {latest}', '</p>', '']
    text += ['<details>', '<summary>Project activity, credits and MihawkOS compatibility</summary>', '']
    if active:
        text += ['**Updated in the last 30 days** &nbsp; ' +
                 divider.join(project_link(p) for p in active), '']
    text += [
        '<table>',
        '<tr><th>Project</th><th>Latest release</th><th>Downloads</th><th>Stars</th><th>Last push</th></tr>',
    ]
    for p in ordered:
        text.append(f'<tr><td>{project_link(p)}</td><td>{release_link(p)}</td>'
                    f'<td align="right">{p["downloads"]:,}</td><td align="right">{p["stars"]:,}</td>'
                    f'<td>{p["pushed"]:%Y-%m-%d}</td></tr>')
    text += [
        '</table>', '',
        f'[🦋 {built:,} public repositories credit or use my work](https://github.com/{OWNER}/{OWNER}/blob/main/BUILT-ON.md)', '',
        f'[MihawkOS compatibility · {games:,} games reported](https://mihawk-99.github.io/{COMPAT}/) · '
        f'[Report a game](https://mihawk-99.github.io/{COMPAT}/report/)', '',
        'Stars and release asset downloads cover the six projects above, including prereleases. '
        'Games are grouped by Steam App ID or title from approved MihawkOS reports.', '',
        '</details>',
    ]
    return "\n".join(text), stats_svg(stars, downloads, built, alt)


def stats_svg(stars, downloads, built, alt):
    star = '<path d="m12 2 3 6.4 7 1-5 5 1.1 7L12 18l-6.1 3.4 1.1-7-5-5 7-1z"/>'
    arrow = '<path d="M12 2v13m-5-5 5 5 5-5M3 15v4q0 2 2 2h14q2 0 2-2v-4"/>'
    butterfly = ('<path stroke="none" fill="#64cfff" d="M11.4 11C8 5 1 1 1 5c0 4 1 7 6 8-5 1-3 8 1 7 2-.5 3-3 3.4-6ZM12.6 11C16 5 23 1 23 5c0 4-1 7-6 8 5 1 3 8-1 7-2-.5-3-3-3.4-6Z"/>'
                 '<path stroke-width="1.35" d="M12 16V9m0 1-2-5m2 5 2-5"/>')
    parts = [f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="132" viewBox="0 0 900 132" role="img">
  <title>{alt}</title>
  <defs>
    <linearGradient id="sky" x2=".85" y2="1">
      <stop stop-color="#101e38"/><stop offset=".55" stop-color="#050d20"/><stop offset="1" stop-color="#0b1d39"/>
    </linearGradient>
    <radialGradient id="glow"><stop stop-color="#0c7cf1" stop-opacity=".3"/><stop offset="1" stop-color="#0474f0" stop-opacity="0"/></radialGradient>
    <clipPath id="bounds"><rect x="1" y="1" width="898" height="130" rx="15"/></clipPath>
  </defs>
  <g clip-path="url(#bounds)">
    <rect width="900" height="132" fill="url(#sky)"/>
    <ellipse cx="450" cy="143" rx="390" ry="80" fill="url(#glow)"/>
    <path d="M0 121Q110 95 273 123T602 121T900 100M0 113Q123 98 265 121T632 125T900 107" stroke="#47bfff" stroke-opacity=".14" fill="none"/>
    <path d="M300 30v72M600 30v72" stroke="#829fcd" opacity=".26"/>
  </g>
  <rect x="1" y="1" width="898" height="130" rx="15" fill="none" stroke="#273958"/>"""]
    items = [(stars, "Project stars", star, "#ffd381"),
             (downloads, "Release downloads", arrow, "#79ceff"),
             (built, "Built on My Work", butterfly, "#b3ebff")]
    for index, (value, label, symbol, color) in enumerate(items):
        parts.append(f"""  <g transform="translate({150+300*index} 0)" font-family="Arial, sans-serif" text-anchor="middle">
    <text y="61" font-size="37" fill="#f3f8ff" font-weight="bold">{value:,}</text>
    <g transform="translate({-len(label)*4.5-14} 79) scale(.85)" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{symbol}</g>
    <text x="15" y="96" font-size="18" fill="#c6dcf8">{label}</text>
  </g>""")
    return "\n".join(parts) + "\n</svg>\n"


def main():
    readme = ROOT / "README.md"
    old = readme.read_text()
    if old.count(START) != 1 or old.count(END) != 1 or old.index(END) < old.index(START):
        raise ValueError("Expected one dashboard section in README.md")
    games = games_tested(api(f"{COMPAT}/contents/data/reports.json", "-H", "Accept: application/vnd.github.raw+json"))
    rows = [project(repo) for repo in REPOS]
    ranked = adoption.scan()
    built = len(ranked)
    data = {"projects": [{k:p[k] for k in ("repo","name","stars","downloads")} for p in rows], "community": ranked}
    (ROOT / "metrics.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    text, svg = render(rows, games, datetime.now(timezone.utc).date(), built)
    (ROOT / "dashboard.svg").write_text(svg)
    readme.write_text(old.split(START)[0] + START + "\n" + text + "\n" + END + old.split(END)[1])


if __name__ == "__main__":
    main()
