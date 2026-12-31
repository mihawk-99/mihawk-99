"""Measure release asset downloads of the repositories in the attribution list."""
import json

import adoption


def all_assets(full_name):
    """Use paginated REST for repositories that exceed either nested GraphQL page."""
    base = f"repos/{full_name}/releases"
    pages = adoption.gh(base + "?per_page=100", "--paginate", "--slurp")
    releases = set()
    counts = {}
    for page in pages:
        for release in page:
            if release["draft"] or not release["published_at"]:
                continue
            releases.add(release["id"])
            files = release["assets"]
            if len(files) >= 30:
                batches = adoption.gh(f"{base}/{release['id']}/assets?per_page=100",
                                      "--paginate", "--slurp")
                files = [a for group in batches for a in group]
            for asset in files:
                counts[asset["id"]] = asset["download_count"]
    return len(releases), sum(counts.values())


def totals(name, connection):
    releases = connection["nodes"]
    if connection["totalCount"] != len(releases):
        return all_assets(name)
    published = [r for r in releases if r["publishedAt"] and not r["isDraft"]]
    counts = {}
    for release in published:
        assets = release["releaseAssets"]
        if assets["totalCount"] != len(assets["nodes"]):
            return all_assets(name)
        for asset in assets["nodes"]:
            counts[asset["id"]] = asset["downloadCount"]
    return len(published), sum(counts.values())


def enrich(rows):
    """Fail the refresh on missing data rather than treating failed lookups as zeros."""
    seen = set()
    for start in range(0, len(rows), 8):
        batch = rows[start:start+8]
        fields = []
        for i, item in enumerate(batch):
            name = item["repo"]
            if not adoption.external(name) or name.lower() in seen:
                raise ValueError(f"Unexpected community repository {name}")
            seen.add(name.lower())
            owner, repo = name.split("/")
            fields.append('r%d:repository(owner:%s,name:%s){nameWithOwner isPrivate isFork '
                          'releases(first:10){totalCount nodes{isDraft publishedAt '
                          'releaseAssets(first:8){totalCount nodes{id downloadCount}}}}}' %
                          (i,json.dumps(owner),json.dumps(repo)))
        result = adoption.graphql("query {" + " ".join(fields) + "}")
        for i, item in enumerate(batch):
            repo = result[f"r{i}"]
            if not repo or repo["isPrivate"] or repo["isFork"] or repo["nameWithOwner"] != item["repo"]:
                raise ValueError(f"Community repository changed during scan: {item['repo']}")
            item["releases"], item["downloads"] = totals(item["repo"], repo["releases"])
        print(f"Checked release assets for {start+len(batch)}/{len(rows)} repositories",flush=True)
