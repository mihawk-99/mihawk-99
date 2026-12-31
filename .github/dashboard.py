"""Refresh Mihawk's public portfolio. Requires Python 3 and the GitHub CLI."""
import adoption
import community
import json
import re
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
    return adoption.gh(f"repos/{OWNER}/{path}", *options)


def repositories():
    pages = adoption.gh(f"users/{OWNER}/repos?per_page=100&type=owner", "--paginate", "--slurp")
    return [r for page in pages for r in page if not r["private"] and r["owner"]["login"] == OWNER]


def games_tested(data):
    if data.get("examples") is not False or not data.get("reports"):
        raise ValueError("No published compatibility reports. Keeping the last good dashboard.")
    # Match the grouping on the MihawkOS Compatibility page.
    return len({("app", str(r["appid"])) if r.get("appid") else ("name", r["game"].lower())
                for r in data["reports"]})


def project(meta):
    repo = meta["name"]
    if meta["private"] or meta["full_name"] != f"{OWNER}/{repo}":
        raise ValueError(f"Unexpected repository: {repo}")
    pages = api(f"{repo}/releases?per_page=100", "--paginate", "--slurp")
    releases = [r for page in pages for r in page if r["published_at"] and not r["draft"]]
    latest = max(releases, key=lambda r: r["published_at"], default=None)
    assets = {}
    for release in releases:
        files = release["assets"]
        if len(files) >= 30:
            batches = api(f"{repo}/releases/{release['id']}/assets?per_page=100", "--paginate", "--slurp")
            files = [asset for batch in batches for asset in batch]
        assets.update({a["id"]:a["download_count"] for a in files})
    downloads = sum(assets.values())
    return dict(repo=repo, name=REPOS.get(repo,repo), releases=len(releases), stars=meta["stargazers_count"], downloads=downloads,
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


def render(projects, games, today, ranked):
    built = len(ranked)
    community_stars = sum(p["stars"] for p in ranked)
    community_downloads = sum(p["downloads"] for p in ranked)
    community_releases = sum(p["releases"] for p in ranked)
    publishing = sum(p["releases"] > 0 for p in ranked)
    stars = sum(p["stars"] for p in projects if p["repo"] in REPOS)
    downloads = sum(p["downloads"] for p in projects)
    display = [p for p in projects if p["repo"] in REPOS or p["latest"]]
    ordered = sorted(display, key=lambda p: p["pushed"], reverse=True)
    active = [p for p in ordered if today - p["pushed"].date() < timedelta(days=30)]
    released = sorted((p for p in projects if p["latest"]),
                      key=lambda p: p["latest"]["published_at"], reverse=True)
    divider = " &nbsp;·&nbsp; "
    alt = f"{stars:,} project stars, {downloads:,} release asset downloads, 🦋 Built on My Work — {built:,} public repositories"
    metrics = (("stars", f"{stars:,} project stars"), ("downloads", f"{downloads:,} Total Downloads"),
               ("built-on", f"🦋 Built on My Work — {built:,} public repositories"))
    reach = (("community-stars", f"{community_stars:,} total stars across projects that credit my work"),
             ("community-downloads", f"{community_downloads:,} total downloads across projects that credit my work"))
    alt += ", " + ", ".join(label for key, label in reach)

    def links(group, size):
        return "".join(f'<a href="https://{OWNER}.github.io/#{key}"><img src="./{key}.svg" width="{size}%" alt="{label}"></a>'
                       for key, label in group)

    text = [
        '<p align="center">',
        "  " + links(metrics, 33) + "<br>",
        "  " + links(reach, 49.5),
        '</p>', '',
    ]
    if released:
        latest = divider.join(release_link(p, True) for p in released[:3])
        text += ['<p align="center">', f'  <strong>Latest releases</strong> &nbsp; {latest}', '</p>', '']
    site = f"https://{OWNER}.github.io"
    docs = f"https://github.com/{OWNER}/{OWNER}/blob/main"
    stamp = f"{today:%b} {today.day}, {today.year}"
    text += ['<details>', '<summary><strong>Project activity</strong></summary>', '', '<table>']
    if active:
        recent = divider.join(project_link(p) for p in active[:3])
        text.append(f'<tr><th align="left">🛠️ &nbsp; Last 30 days</th><td>{recent}</td></tr>')
    text += [
        f'<tr><th align="left">🦋 &nbsp; Community</th><td><a href="{site}/#built-on">{built:,} projects</a>'
        f'{divider}<a href="{docs}/BUILT-ON.md">Credits</a></td></tr>',
        f'<tr><th align="left">🎮 &nbsp; MihawkOS</th><td><a href="{site}/{COMPAT}/">{games:,} games reported</a>'
        f'{divider}<a href="{site}/{COMPAT}/report/">Report a game</a></td></tr>',
        '</table>', '',
        f'<sub><a href="{docs}/STATS.md">Full stats &amp; sources ↗</a>{divider}Updated {stamp}</sub>',
        '', '</details>',
    ]
    details = [
        '# Project stats', '',
        f'Updated {stamp} · [Daily refresh](.github/workflows/profile.yml) · [View the rankings]({site}/#built-on)', '',
        '## My projects', '',
        'Pinned projects and repositories with published releases, ordered by last push.', '',
        '| Project | Latest release | Downloads | Stars | Last push |',
        '| --- | --- | ---: | ---: | --- |',
    ]
    for p in ordered:
        details.append(f'| {project_link(p)} | {release_link(p)} | {p["downloads"]:,} | '
                       f'{p["stars"]:,} | {p["pushed"]:%Y-%m-%d} |')
    details += [
        '', '## How the totals work', '',
        f'- [Project stars]({site}/#stars) adds up the stars on my six featured profile repositories.',
        f'- [Total Downloads]({site}/#downloads) counts release asset downloads from all '
        f'{sum(p["releases"] for p in projects):,} published releases and prereleases across my '
        f'{len(projects)} public repositories. One person can download several files.',
        f'- [Built on My Work](BUILT-ON.md) lists {built:,} public repositories that credit me or '
        'document use of my projects. Each entry links to the evidence.',
        f'- [Community stars]({site}/#community-stars) counts stars earned by those projects.',
        f'- [Community downloads]({site}/#community-downloads) covers {community_releases:,} releases '
        f'and prereleases in {publishing:,} of those repositories. This includes all platforms and '
        'versions that may predate my contribution.',
        f'- [MihawkOS compatibility]({site}/{COMPAT}/) groups approved reports by Steam App ID '
        'or game title. Reports include unsuccessful tests.', '',
        '[Download the data](metrics.json)',
    ]
    (ROOT / "STATS.md").write_text("\n".join(details)+"\n")
    svg = stats_svg(stars, downloads, built, community_stars, community_downloads, alt)
    for group, width, top, height in ((metrics, 300, 0, 132), (reach, 450, 132, 124)):
        for idx, (key, label) in enumerate(group):
            tile = svg.replace('width="900" height="256" viewBox="0 0 900 256"',
                               f'width="{width}" height="{height}" viewBox="{idx*width} {top} {width} {height}"')
            (ROOT / f"{key}.svg").write_text(tile.replace(alt, label))
    return "\n".join(text), svg


def stats_svg(stars, downloads, built, community_stars, community_downloads, alt):
    star = '<path d="m12 2 3 6.4 7 1-5 5 1.1 7L12 18l-6.1 3.4 1.1-7-5-5 7-1z"/>'
    arrow = '<path d="M12 2v13m-5-5 5 5 5-5M3 15v4q0 2 2 2h14q2 0 2-2v-4"/>'
    butterfly = ('<path stroke="none" fill="#64cfff" d="M11.4 11C8 5 1 1 1 5c0 4 1 7 6 8-5 1-3 8 1 7 2-.5 3-3 3.4-6ZM12.6 11C16 5 23 1 23 5c0 4-1 7-6 8 5 1 3 8-1 7-2-.5-3-3-3.4-6Z"/>'
                 '<path stroke-width="1.35" d="M12 16V9m0 1-2-5m2 5 2-5"/>')
    parts = [f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="256" viewBox="0 0 900 256" role="img">
  <title>{alt}</title>
  <defs>
    <linearGradient id="sky" x2=".85" y2="1">
      <stop stop-color="#101e38"/><stop offset=".55" stop-color="#050d20"/><stop offset="1" stop-color="#0b1d39"/>
    </linearGradient>
    <radialGradient id="glow"><stop stop-color="#0c7cf1" stop-opacity=".3"/><stop offset="1" stop-color="#0474f0" stop-opacity="0"/></radialGradient>
    <clipPath id="bounds"><rect x="1" y="1" width="898" height="254" rx="15"/></clipPath>
  </defs>
  <g clip-path="url(#bounds)">
    <rect width="900" height="256" fill="url(#sky)"/>
    <ellipse cx="450" cy="259" rx="390" ry="80" fill="url(#glow)"/>
    <path transform="translate(0 124)" d="M0 121Q110 95 273 123T602 121T900 100M0 113Q123 98 265 121T632 125T900 107" stroke="#47bfff" stroke-opacity=".14" fill="none"/>
    <path d="M300 30v72M600 30v72M35 132h830M450 153v82" stroke="#829fcd" opacity=".26"/>
  </g>
  <rect x="1" y="1" width="898" height="254" rx="15" fill="none" stroke="#273958"/>"""]
    items = [(stars, "Project stars", star, "#ffd381"),
             (downloads, "Total Downloads", arrow, "#79ceff"),
             (built, "Built on My Work", butterfly, "#b3ebff")]
    for index, (value, label, symbol, color) in enumerate(items):
        parts.append(f"""  <g transform="translate({150+300*index} 0)" font-family="Arial, sans-serif" text-anchor="middle">
    <text y="61" font-size="37" fill="#f3f8ff" font-weight="bold">{value:,}</text>
    <g transform="translate({-len(label)*4.5-14} 79) scale(.85)" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{symbol}</g>
    <text x="15" y="96" font-size="18" fill="#c6dcf8">{label}</text>
  </g>""")
    for x, count, title, symbol, color in (
        (225, community_stars, "Total stars", star, "#ffd381"),
        (675, community_downloads, "Total downloads", arrow, "#79ceff"),
    ):
        parts.append(f"""  <g transform="translate({x} 132)" font-family="Arial, sans-serif" text-anchor="middle">
    <text y="45" font-size="33" fill="#f3f8ff" font-weight="bold">{count:,}</text>
    <g transform="translate({-len(title)*4.4-14} 59) scale(.78)" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">{symbol}</g>
    <text x="13" y="75" font-size="18" fill="#c6dcf8">{title}</text>
    <text y="98" font-size="16" fill="#a9c6ed">across projects that credit my work</text>
  </g>""")
    return "\n".join(parts) + "\n</svg>\n"


def main():
    readme = ROOT / "README.md"
    old = readme.read_text()
    if old.count(START) != 1 or old.count(END) != 1 or old.index(END) < old.index(START):
        raise ValueError("Expected one dashboard section in README.md")
    games = games_tested(api(f"{COMPAT}/contents/data/reports.json", "-H", "Accept: application/vnd.github.raw+json"))
    rows = [project(meta) for meta in repositories()]
    if not set(REPOS).issubset({p["repo"] for p in rows}):
        raise ValueError("Incomplete repository listing")
    ranked = adoption.scan()
    community.enrich(ranked)
    data = {
        "projects": [{k:p[k] for k in ("repo","name","stars","downloads")} for p in rows if p["repo"] in REPOS],
        "downloads": [{k:p[k] for k in ("repo","name","releases","downloads")} for p in rows if p["latest"]],
        "repositoryCount": len(rows),
        "community": ranked,
    }
    (ROOT / "metrics.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    text, svg = render(rows, games, datetime.now(timezone.utc).date(), ranked)
    (ROOT / "dashboard.svg").write_text(svg)
    readme.write_text(old.split(START)[0] + START + "\n" + text + "\n" + END + old.split(END)[1])


if __name__ == "__main__":
    main()
