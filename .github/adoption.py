"""Collect publicly documented reuse and attribution. Never check out or run external code."""
import json
import re
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parents[1]
OWNER = "mihawk-99"
NAME = re.compile(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+")
# Repository searches also match hyphens and spaces. Verify the actual identifier later.
SCOPE = f"in:readme is:public fork:false -user:{OWNER}"
CODE_FILTERS = ("filename:.gitmodules", "filename:CREDITS", "filename:NOTICE",
                "filename:Makefile", "extension:sh")
README = "README.md"


class CodeSearchLimited(RuntimeError):
    pass


def gh(*args):
    for attempt in range(6):
        p = subprocess.run(["gh", "api", *args], capture_output=True, timeout=100)
        if p.returncode == 0:
            return json.loads(p.stdout)
        # Public repositories can be removed or renamed between scans.
        if args[0] == "graphql" and p.stdout.startswith(b"{"):
            result = json.loads(p.stdout)
            if result.get("data") and result.get("errors") and all(
                error.get("type") == "NOT_FOUND" for error in result["errors"]
            ):
                return {"data": result["data"]}
        if attempt == 5 or b"HTTP 401" in p.stderr:
            raise RuntimeError(p.stderr.decode(errors="replace")[:300])
        retry = re.search(rb"try again in ([0-9.]+)s", p.stderr, re.I)
        if retry:
            delay = float(retry[1]) + 3
        elif b"rate limit" in p.stderr.lower() or b"HTTP 429" in p.stderr:
            delay = 65 * (attempt + 1)
        else:
            delay = 5 * (attempt + 1)
        if args[0] == "search/code" and (delay > 30 or attempt >= 1):
            raise CodeSearchLimited
        print(f"GitHub requested a retry. Waiting {delay:.1f}s", flush=True)
        time.sleep(delay)


def graphql(query, **args):
    result = gh("graphql", "-f", "query=" + query, *[v for k,s in args.items() for v in ("-f", f"{k}={s}")])
    if result.get("errors"):
        raise RuntimeError("Incomplete public repository metadata")
    return result["data"]


def external(name):
    if not NAME.fullmatch(name):
        return False
    owner, repo = name.lower().split("/")
    return owner not in (OWNER, repo) and repo != ".github" and not repo.startswith("awesome-")


def readme_search(terms):
    query = " OR ".join(f'"{t}"' for t in terms) + " " + SCOPE
    cursor = {}
    seen = set()
    while True:
        result = graphql("""query($q:String!, $after:String) {
          search(query:$q, type:REPOSITORY, first:100, after:$after) {
            repositoryCount pageInfo {hasNextPage endCursor}
            nodes {... on Repository {nameWithOwner isPrivate isFork}}
          }
        }""", q=query, **cursor)["search"]
        if result["repositoryCount"] > 1000:
            if len(terms) == 1:
                raise RuntimeError(f"Search needs partitioning for {terms}")
            mid = len(terms)//2
            return readme_search(terms[:mid]) | readme_search(terms[mid:])
        for repo in result["nodes"]:
            if repo and not repo["isPrivate"] and not repo["isFork"]:
                seen.add(repo["nameWithOwner"])
        if not result["pageInfo"]["hasNextPage"]:
            break
        cursor["after"] = result["pageInfo"]["endCursor"]
    if len(seen) != result["repositoryCount"]:
        raise RuntimeError(f"Incomplete README search for {terms}")
    return seen


def code_search():
    # GitHub permits ten authenticated code searches per minute.
    last = 0
    for selector in CODE_FILTERS:
        page = 1
        while True:
            time.sleep(max(0, last+12-time.monotonic()))
            data = gh("search/code", "-X", "GET", "-f", f"q={OWNER} in:file {selector} -user:{OWNER}",
                      "-F", "per_page=100", "-F", f"page={page}")
            last = time.monotonic()
            if data["incomplete_results"] or data["total_count"] > 1000:
                raise RuntimeError(f"Incomplete code search for {selector}")
            for item in data["items"]:
                repo = item["repository"]
                if not repo["private"] and not repo["fork"] and external(repo["full_name"]):
                    yield repo["full_name"], item["path"]
            if page*100 >= data["total_count"]:
                break
            page += 1


def discover(projects):
    paths = defaultdict(set)
    terms = [OWNER, *sorted(name for name in projects if name.startswith("PS5_"))]
    for i in range(0,len(terms),5):
        for name in readme_search(terms[i:i+5]):
            if external(name):
                paths[name].add(README)
    print(f"Found {len(paths)} README candidates", flush=True)
    # Keep known paths discoverable even when public code search is throttled.
    # Each file is fetched again from HEAD and the evidence has to match again.
    previous = ROOT / "metrics.json"
    if previous.exists():
        for row in json.loads(previous.read_text())["community"]:
            if external(row["repo"]):
                path = unquote(row["evidence"].split("/", 1)[1].rsplit("#L", 1)[0])
                paths[row["repo"]].add(path)
    try:
        for name, path in code_search():
            paths[name].add(path)
    except CodeSearchLimited:
        print("::warning::Code search throttled. Checking known paths and fresh README matches.", flush=True)
    print(f"Checking {len(paths)} repositories", flush=True)
    return paths


def files(paths, metadata):
    """Read text and pin each citation to its corresponding revision."""
    names = sorted(paths)
    for start in range(0, len(names), 18):
        batch = names[start:start+18]
        fields = []
        for i, name in enumerate(batch):
            owner, repo = name.split("/")
            blobs = " ".join('f%d:object(expression:%s){... on Blob{text isTruncated}}' %
                             (j,json.dumps("HEAD:"+path)) for j,path in enumerate(sorted(paths[name])))
            fields.append('r%d:repository(owner:%s,name:%s){databaseId nameWithOwner isFork isPrivate '
                          'stargazerCount primaryLanguage{name} defaultBranchRef{target{oid}} %s}' % (i,json.dumps(owner),json.dumps(repo),blobs))
        data = graphql("query {" + " ".join(fields) + "}")
        for i,name in enumerate(batch):
            row = data[f"r{i}"]
            if not row or row["isPrivate"] or row["isFork"] or not external(row["nameWithOwner"]):
                continue
            metadata[row["nameWithOwner"]] = (row["stargazerCount"], (row["primaryLanguage"] or {}).get("name", ""))
            for j,path in enumerate(sorted(paths[name])):
                blob = row[f"f{j}"]
                if blob and blob.get("text") and not blob["isTruncated"]:
                    yield (row["databaseId"], row["nameWithOwner"], row["defaultBranchRef"]["target"]["oid"],
                           path, blob["text"])


def public_projects():
    return {repo["name"] for page in gh(f"users/{OWNER}/repos?per_page=100","--paginate","--slurp")
            for repo in page if not repo["private"]}


# Standalone names, not fragments of other handles or similar repo names.
HANDLE = re.compile(r"(?<![\w-])mihawk-99(?![\w-])", re.I)
AUTHOR = re.compile(r"\bmihawk(?:-99)?\b", re.I)
CREDIT = re.compile(r"credits?|thanks|acknowledg|attribution|copyright|contribut|licen[cs]|crédit|agradeci|致谢", re.I)
USE = re.compile(r"\b(?:built|build\w*|uses?|using|based|powered|requires?|depends?|dependencies|"
                 r"submodules?|links?|linked|toolchain|stack|port|foundation|driver|template|"
                 r"RADV|ps5vk|bootstrap|supplies|provides|checkout|clone|fork|patches|from|via|library)\b", re.I)
NEGATIVE = re.compile(r"also have a look|see also|related to|instead of|does not use|no longer uses?|"
                      r"not (?:built|based) on|reports sent to|alternative to|/releases/download/", re.I)
NON_PROJECTS = {
    # Catalogues, link collections and releases mirrored without integrating the project.
    "c-price-tech/ps5-homebrew-directory",
    "harmannbitte/game-modding-research-corpora-", "axxx503/ps5-ultimate-home-console-guide",
    "elmonomalvad0/portworld-ps5", "andyholst/trending-local-llms", "juanmendonca-gl1tch3/ps5-14xx-payloads-hub",
    "obl1vn/unlock-ps5-pro-memory", "nexgen999/evox-coreos",
}


def identifier(names):
    if not names:
        raise ValueError("Missing public project list")
    return re.compile(r"(?<![\w-])(?:"+"|".join(map(re.escape,sorted(names, key=len, reverse=True)))+
                      r")(?![\w-])", re.I)


def evidence(path, text, projects, distinct):
    """Prefer direct dependencies over attribution or distinctive dependency names."""
    rows = text.splitlines()
    credit_section = "credit" in path.lower() or "notice" in path.lower()
    for index, line in enumerate(rows):
        if path == README and line.startswith("#"):
            credit_section = bool(CREDIT.search(line))
        if not (AUTHOR.search(line) or distinct.search(line)):
            continue
        nearby = " ".join(rows[max(0,index-1):index+2])
        if NEGATIVE.search(line):
            continue
        direct = re.search(r"\bmihawk-99/([a-z0-9_.-]+)", line,re.I)
        if direct and direct[1].lower().removesuffix(".git").rstrip(".") in projects:
            if path != README or USE.search(nearby) or credit_section or CREDIT.search(nearby):
                yield 0, index+1, "Project reference"
        if path.endswith(".sh") and re.search(r"github.com[:/]mihawk-99/\$",line,re.I):
            yield 0, index+1, "Build reference"
        if HANDLE.search(line) and (credit_section or CREDIT.search(nearby) or USE.search(nearby)
                                    or re.search(r"mihawk-99['’]s", line,re.I)):
            yield 1, index+1, "Attribution"
        if path != README:
            continue
        if AUTHOR.search(line) and re.search(r"\b(?:Vulkan|RADV|ps5vk|MihawkGen|PS5_Mesa)\b",nearby,re.I):
            yield 2, index+1, "Attribution"
        if distinct.search(line) and (USE.search(nearby) or credit_section or CREDIT.search(nearby)):
            if not re.search(r"github\.com/(?!mihawk-99/)[^/\s]+/PS5_",line,re.I):
                yield 3, index+1, "Named dependency"


def count_projects(projects, documents):
    names = {p.lower() for p in projects}
    distinct = identifier({p for p in names if p.startswith("ps5_") and p not in {"ps5_android", "ps5_llvm", "ps5_payloadsdk"}})
    hits = {}
    for key, repo, sha, path, text in documents:
        if not external(repo) or repo.lower() in NON_PROJECTS:
            continue
        for score, line, reason in evidence(path, text, names, distinct):
            candidate = (score, repo, sha, path, line, reason)
            if key not in hits or candidate < hits[key]:
                hits[key] = candidate
    return sorted(hits.values(),key=lambda h:h[1].lower())


def ranked(hits, metadata):
    records = []
    for _, repo, sha, path, line, reason in hits:
        stars, language = metadata[repo]
        records.append(dict(repo=repo, stars=stars, language=language, evidence=f"{sha}/{quote(path)}#L{line}", kind=reason))
    return sorted(records, key=lambda r: (-r["stars"], r["repo"].lower()))


def report(hits):
    if not hits:
        raise ValueError("No public evidence returned. Keeping the last successful dashboard.")
    rows = [
        "# 🦋 Built on My Work", "",
        f"**{len(hits):,} public GitHub repositories** credit [Mihawk](https://github.com/{OWNER}) "
        "or document use of one of my projects. Each link in the evidence column opens the file at the matching line.", "",
        "The [daily scan](.github/workflows/profile.yml) looks for my handle and PS5 project names in "
        "READMEs, plus my handle in submodules, credits, notices, Makefiles and shell scripts. "
        "It checks the surrounding text for attribution or use and counts each GitHub repository ID once. "
        "My repositories, GitHub forks, personal profile repositories and known link lists are excluded.", "",
        "This measures public documentation. It can miss private work, unindexed files and reuse without "
        "attribution. A credit can acknowledge a contribution even when the repository has no direct dependency. "
        "Separate repositories for the same app can each qualify.", "",
        "| Repository | Evidence |", "| --- | --- |",
    ]
    for _, repo, sha, path, line, reason in hits:
        if not NAME.fullmatch(repo) or not re.fullmatch("[a-f0-9]{40}",sha):
            raise ValueError("Unexpected GitHub permalink")
        url = f"https://github.com/{repo}"
        rows.append(f"| [{repo}]({url}) | [{reason}]({url}/blob/{sha}/{quote(path)}#L{line}) |")
    return "\n".join(rows)+"\n"


def scan():
    projects = public_projects()
    paths = discover(projects)
    metadata = {}
    hits = count_projects(projects, files(paths, metadata))
    output = report(hits)
    destination = ROOT / "BUILT-ON.md"
    if destination.exists():
        previous = destination.read_text().count("\n| [")
        if len(hits) < previous * 0.9:
            raise RuntimeError("Public count dropped over 10%. Check search coverage before publishing.")
    destination.write_text(output)
    return ranked(hits, metadata)
