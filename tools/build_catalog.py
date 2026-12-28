#!/usr/bin/env python3
"""Build catalog.json and README.md for Awesome GTA VI Mods.

Reads data/mods.json (the curated list), queries the GitHub API for each repo's
metadata and releases, and writes:

  catalog.json   Tequila Marketplace catalog (mod-catalog.schema.json)
  README.md      the awesome list, generated from templates/header.md + body + templates/footer.md

Only release assets with a GitHub-recorded sha256 digest and a mod file
extension (.zip .7z .asi .dll .luau .lua) are kept. Source/SDK/Linux/macOS/test
assets are skipped, and the newest stable release with files becomes the mod's
headline version. The digest is what Tequila verifies before installing.

Usage:
    python tools/build_catalog.py [--refresh] [--no-readme]

Token: $GITHUB_TOKEN, or the token of the locally logged-in `gh` CLI.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "data" / "mods.json"
CATALOG_PATH = ROOT / "catalog.json"
README_PATH = ROOT / "README.md"
STATS_PATH = ROOT / "stats.json"
CACHE_DIR = ROOT / ".cache" / "gh"

REPO_SLUG = "Zcc09/awesome-gta6-mods"
PAGES_HOST = "zcc09.github.io/awesome-gta6-mods"

CATALOG_NAME = "Awesome GTA VI Mods"
MAX_RELEASES = 10          # newest releases that keep their files in `versions`
MAX_VERSIONS_ENTRIES = 60  # hard cap on file entries per mod
MAX_CHANGELOG = 280        # characters of plain-text release notes
MAX_SUMMARY = 400          # characters of the repo description kept as summary
MIN_PUBLISHED = "2026-01-01"

MOD_EXTS = {"zip", "7z", "rar", "asi", "dll", "luau", "lua"}
# Assets that are never useful to a Tequila player.
NO_AUDIENCE = re.compile(
    r"(^|[-_. ])(sources?|src|sdk|symbols?|pdb|debug|tests?|linux|macos|mac|darwin|"
    r"arm64|aarch64|devkit|dev-kit|dev)([-_. ]|$)",
    re.I,
)
# Stop a file at the installer's 2 GiB limit (Tequila refuses bigger files).
MAX_ASSET_BYTES = 2 * 1024 ** 3

CATEGORY_ORDER = [
    "Mod menus and trainers",
    "Gameplay and scripts",
    "Quality of life",
    "Appearance and characters",
    "Vehicles and driving",
    "Audio and radio",
    "Graphics and weather",
    "Interface and HUD",
    "Localization and subtitles",
    "Co-op and multiplayer",
    "Utilities and fixes",
]
CATEGORY_ALIASES = {
    "Mod menus & trainers": "Mod menus and trainers",
    "Gameplay & scripts": "Gameplay and scripts",
    "Appearance & characters": "Appearance and characters",
    "Vehicles & driving": "Vehicles and driving",
    "Audio & radio": "Audio and radio",
    "Graphics & weather": "Graphics and weather",
    "Interface & HUD": "Interface and HUD",
    "Localization & subtitles": "Localization and subtitles",
    "Co-op & multiplayer": "Co-op and multiplayer",
    "Utilities & fixes": "Utilities and fixes",
}

# ------------------------------------------------------------------ GitHub API


class GitHub:
    def __init__(self, token: str, refresh: bool):
        self.token = token
        self.refresh = refresh
        self.prefetched: set[str] = set()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _cache_file(self, key: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
        return CACHE_DIR / safe

    def _request(self, path: str):
        url = "https://api.github.com/" + path
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "awesome-gta6-mods-builder",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        last = None
        for attempt in range(5):
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=40) as res:
                    return json.loads(res.read().decode("utf-8"))
            except urllib.error.HTTPError as err:
                last = err
                if err.code == 404:
                    return None
                if err.code in (403, 429):
                    retry = err.headers.get("Retry-After")
                    wait = int(retry) if retry and retry.isdigit() else 5 * (attempt + 1)
                    time.sleep(wait)
                    continue
                raise
            except Exception as err:  # network hiccup
                last = err
                time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"GitHub request failed for {path}: {last}")

    def get(self, path: str, cache_key: str | None = None):
        cache = self._cache_file(cache_key) if cache_key else None
        if cache and cache.exists() and (not self.refresh or cache_key in self.prefetched):
            try:
                return json.loads(cache.read_text(encoding="utf-8"))
            except Exception:
                pass
        data = self._request(path)
        if cache:
            cache.write_text(json.dumps(data), encoding="utf-8")
        return data

    def repo(self, full_name: str):
        return self.get(f"repos/{full_name}", f"repo__{full_name}")

    def prefetch_repos(self, names: list[str]) -> None:
        """Fill the repo cache with batched GraphQL calls (40 repos per request).

        GitHub's REST quota for an Actions GITHUB_TOKEN is 1,000 requests/hour per repo;
        491 repos x (metadata + releases) would sit right at that edge, so metadata is
        fetched in batches. Any repo the batch could not resolve falls back to REST.
        """
        query = (
            "query{ %s }"
        )
        alias = (
            'r{i}: repository(owner:"{owner}", name:"{name}")'
            "{{ nameWithOwner description url stargazerCount forkCount pushedAt"
            " repositoryTopics(first:20){{nodes{{topic{{name}}}}}} licenseInfo{{spdxId}} owner{{login}} }}"
        )
        for start in range(0, len(names), 40):
            batch = names[start:start + 40]
            parts = []
            for i, full in enumerate(batch):
                owner, name = full.split("/", 1)
                parts.append(alias.format(i=i, owner=owner, name=name))
            body = json.dumps({"query": query % " ".join(parts)}).encode("utf-8")
            req = urllib.request.Request(
                "https://api.github.com/graphql", data=body,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                    "User-Agent": "awesome-gta6-mods-builder",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as res:
                    payload = json.loads(res.read().decode("utf-8"))
            except Exception as err:  # noqa: BLE001
                print(f"  (GraphQL metadata batch failed: {err}; will use REST)", file=sys.stderr)
                continue
            data = payload.get("data") or {}
            for i, full in enumerate(batch):
                node = data.get(f"r{i}")
                if not node:
                    continue
                lic = (node.get("licenseInfo") or {}).get("spdxId")
                topics = [
                    ((t or {}).get("topic") or {}).get("name")
                    for t in ((node.get("repositoryTopics") or {}).get("nodes") or [])
                ]
                info = {
                    "full_name": node.get("nameWithOwner") or full,
                    "name": full.split("/", 1)[1],
                    "description": node.get("description") or "",
                    "html_url": node.get("url"),
                    "stargazers_count": node.get("stargazerCount") or 0,
                    "forks_count": node.get("forkCount") or 0,
                    "pushed_at": node.get("pushedAt") or "",
                    "topics": [t for t in topics if t],
                    "license": {"spdx_id": lic} if lic else None,
                    "owner": {"login": (node.get("owner") or {}).get("login") or full.split("/", 1)[0]},
                }
                cache = self._cache_file(f"repo__{full}")
                cache.write_text(json.dumps(info), encoding="utf-8")
                self.prefetched.add(f"repo__{full}")

    def _graphql(self, query: str):
        body = json.dumps({"query": query}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.github.com/graphql", data=body,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "awesome-gta6-mods-builder",
            },
        )
        with urllib.request.urlopen(req, timeout=90) as res:
            payload = json.loads(res.read().decode("utf-8"))
        if payload.get("errors"):
            raise RuntimeError(payload["errors"][0].get("message", "GraphQL error"))
        return payload.get("data") or {}

    def prefetch_releases(self, names: list[str], batch_size: int = 20, workers: int = 4) -> None:
        """Fill the releases cache for many repos: batched GraphQL, REST fallback.

        Releases(first: 10) x releaseAssets(first: 40) per repo keeps the GraphQL
        point cost around 1,500/hour for all 500+ repos, so an hourly refresh fits
        and does not touch the REST 1,000/hour Actions budget. Any batch GraphQL
        cannot resolve is fetched with threaded REST as before.
        """
        template = (
            'r{i}: repository(owner:"{owner}", name:"{name}")'
            "{{ releases(first:30, orderBy:{{field:CREATED_AT, direction:DESC}}){{ nodes{{"
            " tagName isDraft isPrerelease publishedAt createdAt description"
            " releaseAssets(first:25){{ nodes{{ name size digest downloadUrl downloadCount }} }}"
            " }} }} }}"
        )

        def to_rest(node: dict) -> dict:
            assets = []
            for a in ((node.get("releaseAssets") or {}).get("nodes") or []):
                if not a:
                    continue
                assets.append({
                    "name": a.get("name") or "",
                    "size": a.get("size") or 0,
                    "digest": a.get("digest"),
                    "browser_download_url": a.get("downloadUrl"),
                    "url": a.get("downloadUrl"),
                    "download_count": a.get("downloadCount") or 0,
                })
            return {
                "tag_name": node.get("tagName") or "",
                "name": node.get("tagName") or "",
                "draft": bool(node.get("isDraft")),
                "prerelease": bool(node.get("isPrerelease")),
                "published_at": node.get("publishedAt"),
                "created_at": node.get("createdAt"),
                "body": node.get("description") or "",
                "assets": assets,
            }

        failed: list[str] = []
        done = 0
        for start in range(0, len(names), batch_size):
            batch = names[start:start + batch_size]
            parts = []
            for i, full in enumerate(batch):
                owner, name = full.split("/", 1)
                parts.append(template.format(i=i, owner=owner, name=name))
            try:
                data = self._graphql("query{ %s }" % " ".join(parts))
            except Exception as err:  # noqa: BLE001
                print(f"  (GraphQL releases batch failed: {err}; REST fallback for {len(batch)} repos)",
                      file=sys.stderr)
                failed.extend(batch)
                continue
            for i, full in enumerate(batch):
                node = data.get(f"r{i}")
                if node is None:
                    failed.append(full)
                    continue
                releases = [to_rest(r) for r in ((node.get("releases") or {}).get("nodes") or []) if r]
                cache = self._cache_file(f"releases__{full}")
                cache.write_text(json.dumps(releases), encoding="utf-8")
                self.prefetched.add(f"releases__{full}")
                done += 1

        if failed:
            from concurrent.futures import ThreadPoolExecutor

            def fetch(full: str) -> str:
                data = self._request(f"repos/{full}/releases?per_page=100") or []
                if not isinstance(data, list):
                    data = []
                self._cache_file(f"releases__{full}").write_text(json.dumps(data), encoding="utf-8")
                return full

            with ThreadPoolExecutor(max_workers=workers) as pool:
                for fut in [pool.submit(fetch, name) for name in failed]:
                    try:
                        name = fut.result()
                        self.prefetched.add(f"releases__{name}")
                        done += 1
                    except Exception as err:  # noqa: BLE001
                        print(f"  ! releases fetch failed: {err}", file=sys.stderr)
        print(f"  filled releases cache for {done}/{len(names)} repos")

    def releases(self, full_name: str):
        data = self.get(f"repos/{full_name}/releases?per_page=100", f"releases__{full_name}")
        return data if isinstance(data, list) else []


def github_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    gh = shutil.which("gh")
    if gh:
        result = subprocess.run([gh, "auth", "token"], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    # MSYS: gh is a shell function on PATH but not a Windows executable for subprocess
    result = subprocess.run(["bash", "-lc", "gh auth token"], capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    sys.exit("No GitHub token: set GITHUB_TOKEN or run `gh auth login`.")


# ------------------------------------------------------------------- helpers


def clean_text(text: str | None) -> str:
    if not text:
        return ""
    text = str(text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)          # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)           # links
    text = re.sub(r"<[^>]+>", " ", text)                           # html tags
    text = re.sub(r"\s*\|\s*", " — ", text)                          # table/pipe separators read as dashes
    text = re.sub(r"[`*_#>]", "", text)                            # md punctuation
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clip(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:-") + "…"


def slug(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9 -]", "", text)
    return re.sub(r"\s+", "-", text).strip("-")


def is_mod_asset(name: str, size: int, digest: str | None) -> bool:
    if not name or "." not in name:
        return False
    ext = name.rsplit(".", 1)[1].lower()
    if ext not in MOD_EXTS:
        return False
    if not digest or not digest.startswith("sha256:") or len(digest) != 7 + 64:
        return False
    if size is None or size <= 0 or size > MAX_ASSET_BYTES:
        return False
    if NO_AUDIENCE.search(name):
        return False
    return True


def main_asset_score(name: str) -> int:
    n = name.lower()
    score = 0
    if "tequila" in n:
        score += 8
    if "larp" in n:
        score += 5
    if "vodka" in n:
        score += 5
    if "lmb" in n or "larp-more-better" in n:
        score += 3
    if any(k in n for k in ("vise", "vicehook", "kerosene")):
        score += 2
    if re.search(r"win(dows|64|-x64|x64)?|x64|(^|[-_.])pc([-_.]|$)|universal", n):
        score += 2
    if n.endswith(".zip") or n.endswith(".7z"):
        score += 1
    for word, penalty in (
        ("pengvin", -4), ("victory", -3), ("darner", -2), ("linux", -12),
        ("macos", -12), ("mac", -12), ("source", -12), ("sdk", -12),
        ("symbol", -12), ("arm64", -8), ("aarch64", -8), ("hotfix", -2),
        ("patch", -1), ("alpha", -1), ("beta", -1), ("rc", -1), ("x86", -6),
        ("32", -4), ("dev", -8), ("test", -8),
    ):
        if word in n:
            score += penalty
    return score


def clean_version(tag: str | None) -> str:
    tag = str(tag or "").strip()
    return re.sub(r"^[vV](?=\d)", "", tag) or tag


def release_date(rel: dict) -> str:
    value = rel.get("published_at") or rel.get("created_at") or ""
    return value[:10]


TITLE_WORDS = {
    "gta6": "GTA6", "gta": "GTA", "vi": "VI", "vise": "VISE", "larp": "LARP",
    "vodka": "VODKA", "hud": "HUD", "ui": "UI", "ai": "AI", "mc": "MC",
    "qol": "QoL", "vr": "VR", "npc": "NPC", "atm": "ATM", "gps": "GPS",
    "nvidia": "NVIDIA", "nvidia": "NVIDIA", "vice": "Vice", "vicehook": "ViceHook",
    "kerosene": "Kerosene", "tequila": "Tequila", "pc": "PC", "iv": "IV", "ii": "II",
    "hd": "HD", "id": "ID", "mods": "Mods", "mod": "Mod", "menu": "Menu",
}


def pretty_title(name: str) -> str:
    """Turn a lowercase repo slug into a readable title; leave mixed-case names alone."""
    if not name or any(ch.isupper() for ch in name):
        return name
    pieces = []
    for token in re.split(r"[-_ ]+", name):
        if not token:
            continue
        if token in TITLE_WORDS:
            pieces.append(TITLE_WORDS[token])
            continue
        m = re.match(r"^(gta6|gta|vise|vice)([a-z].*)$", token)
        if m:
            pieces.append(TITLE_WORDS.get(m.group(1), m.group(1).capitalize()))
            pieces.append(m.group(2).capitalize())
        elif token[:1].isdigit() or token[:1] == "m" and token[1:2].isdigit():
            pieces.append(token[:1].upper() + token[1:])
        else:
            pieces.append(token[:1].upper() + token[1:])
    return " ".join(pieces) or name


def variant_of(name: str, version: str) -> str:
    stem = name.rsplit(".", 1)[0]
    if version:
        stem = stem.replace("-" + version, "").replace("_" + version, "").replace(" " + version, "")
        if stem.endswith(version):
            stem = stem[: -len(version)]
    return stem.strip(" -_.") or name


def build_file(name: str, url: str, size: int, digest: str, version: str, date: str) -> dict:
    return {
        "version": version,
        "variant": variant_of(name, version),
        "download_url": url,
        "file_name": name,
        "sha256": digest[len("sha256:"):].lower(),
        "size": size,
        "updated_at": date,
    }


def build_mod(entry: dict, repo: dict, releases: list) -> dict | None:
    full_name = repo.get("full_name") or entry["repo"]
    category = CATEGORY_ALIASES.get(entry.get("category", ""), entry.get("category", ""))
    if category not in CATEGORY_ORDER:
        print(f"  ! {full_name}: unknown category {category!r}, skipping", file=sys.stderr)
        return None

    usable = []  # (release, [asset...])
    for rel in releases:
        if rel.get("draft"):
            continue
        if (rel.get("published_at") or "")[:10] < MIN_PUBLISHED:
            continue
        assets = [
            a for a in (rel.get("assets") or [])
            if is_mod_asset(a.get("name", ""), a.get("size") or 0, a.get("digest"))
        ]
        if assets:
            usable.append((rel, assets))
    if not usable:
        print(f"  ! {full_name}: no release with a SHA-256-pinned mod file, skipping", file=sys.stderr)
        return None

    # newest first
    usable.sort(key=lambda pair: release_date(pair[0]), reverse=True)

    # headline release: the newest release that ships an installable file
    headline_rel, headline_assets = usable[0]
    headline_assets = sorted(
        headline_assets,
        key=lambda a: (-main_asset_score(a["name"]), -a.get("size", 0), a["name"].lower()),
    )
    main = headline_assets[0]

    versions: list[dict] = []
    downloads = 0
    file_count = 0
    for rel, assets in usable[:MAX_RELEASES]:
        version = clean_version(rel.get("tag_name") or rel.get("name") or "")
        date = release_date(rel)
        notes = clip(clean_text(rel.get("body")), MAX_CHANGELOG)
        assets = sorted(assets, key=lambda a: (-main_asset_score(a["name"]), -a.get("size", 0), a["name"].lower()))
        first_in_release = True
        for asset in assets:
            if len(versions) >= MAX_VERSIONS_ENTRIES:
                break
            item = build_file(asset["name"], asset["browser_download_url"], asset["size"], asset["digest"], version, date)
            if first_in_release and notes:
                item["changelog"] = notes
            first_in_release = False
            versions.append(item)
            file_count += 1
    for rel in releases:
        for asset in rel.get("assets") or []:
            downloads += int(asset.get("download_count") or 0)

    if not versions:
        return None

    owner = (repo.get("owner") or {}).get("login") or full_name.split("/")[0]
    description = clean_text(repo.get("description"))
    lic = (repo.get("license") or {}).get("spdx_id")
    if lic in (None, "", "NOASSERTION", "OTHER"):
        lic = None

    tags = []
    for topic in repo.get("topics") or []:
        t = str(topic).strip().lower()
        if t and t not in tags:
            tags.append(t)
    for extra_tag in entry.get("tags") or []:
        t = str(extra_tag).strip().lower()
        if t and t not in tags:
            tags.append(t)

    # Only real dependencies belong in `requires`; runner names from the READMEs
    # (VODKA, LARP, VIctory, ...) are compatibility notes, not requirements.
    allowed_requires = ("VISE", "ViceHook", "Kerosene", "ScriptHookVI", "Veyra", "OpenSix")
    requires = []
    for req in entry.get("requires") or []:
        req = clean_text(str(req))[:60]
        match = next((name for name in allowed_requires if name.lower() == req.lower()), None)
        if match and match not in requires:
            requires.append(match)
    # fall back to what the description/topics say when the curated list is empty
    if not requires:
        low = (description + " " + " ".join(tags)).lower()
        for name, marker in (("VISE", "vise"), ("ViceHook", "vicehook"), ("Kerosene", "kerosene")):
            if marker in low and name not in requires:
                requires.append(name)

    mod = {
        "id": full_name.lower().replace("/", "--"),
        "title": entry.get("title") or pretty_title(full_name.split("/")[1]),
        "author": entry.get("author") or owner,
        "version": clean_version(headline_rel.get("tag_name") or ""),
        "summary": clip(description, MAX_SUMMARY) or f"GTA VI mod by {owner}.",
        "description": description or f"Source and releases: {repo.get('html_url', '')}",
        "categories": [category],
        "tags": tags[:10],
        "license": lic,
        "homepage": repo.get("html_url") or f"https://github.com/{full_name}",
        "updated_at": release_date(headline_rel),
        "download_url": main["browser_download_url"],
        "file_name": main["name"],
        "sha256": main["digest"][len("sha256:"):].lower(),
        "size": main["size"],
        "downloads": downloads,
        "versions": versions,
    }
    if requires:
        mod["requires"] = requires[:6]
    mod = {k: v for k, v in mod.items() if v not in (None, "", [], {})}
    # keep key order pleasant in the JSON file
    order = ["id", "title", "author", "version", "summary", "description", "categories", "tags",
             "requires", "license", "homepage", "updated_at", "download_url", "file_name", "sha256",
             "size", "downloads", "versions"]
    mod = {k: mod[k] for k in order if k in mod}
    stars = int(repo.get("stargazers_count") or 0)
    return {
        "mod": mod,
        "stars": stars,
        "forks": int(repo.get("forks_count") or 0),
        "pushed_at": (repo.get("pushed_at") or "")[:10],
        "files": file_count,
    }


# ------------------------------------------------------------------- README


def render_readme(built: list[dict], data: dict) -> str:
    header = (ROOT / "templates" / "header.md").read_text(encoding="utf-8")
    footer = (ROOT / "templates" / "footer.md").read_text(encoding="utf-8")

    counts = {c: 0 for c in CATEGORY_ORDER}
    for item in built:
        counts[item["mod"]["categories"][0]] += 1

    toc_lines = []
    for cat in CATEGORY_ORDER:
        if counts[cat]:
            toc_lines.append(f"- [{cat}](#{slug(cat)}) · {counts[cat]}")
    toc = "\n".join(toc_lines)

    # Top 25 by GitHub stars, for people who skim the README
    top_rows = sorted(built, key=lambda it: (-it["stars"], it["mod"]["title"].lower()))[:25]
    top_lines = [
        "| # | Mod | Category | GitHub stars | Downloads | Version |",
        "|--:|---|---|--:|--:|---|",
    ]
    for n, item in enumerate(top_rows, 1):
        mod = item["mod"]
        top_lines.append(
            f"| {n} | [{mod['title']}]({mod['homepage']}) | {mod['categories'][0]} | "
            f"{item['stars']:,} | {mod.get('downloads', 0):,} | {mod.get('version', '')} |"
        )
    top = "\n".join(top_lines)

    sections = []
    for cat in CATEGORY_ORDER:
        rows = [item for item in built if item["mod"]["categories"][0] == cat]
        if not rows:
            continue
        rows.sort(key=lambda item: (-item["stars"], item["mod"]["title"].lower()))
        lines = [f"## {cat}", ""]
        for item in rows:
            mod = item["mod"]
            title = mod["title"]
            home = mod["homepage"]
            desc = clip(clean_text(mod.get("summary") or ""), 170)
            meta = [f"v{mod['version']}" if mod.get("version") else "", f"★ {item['stars']}"]
            if mod.get("requires"):
                meta.append("needs " + ", ".join(mod["requires"]))
            line = f"- [{title}]({home})"
            if desc:
                line += f" — {desc}"
            line += " <sub>" + " · ".join(m for m in meta if m) + "</sub>"
            lines.append(line)
        sections.append("\n".join(lines))
    body = "\n\n".join(sections)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    text = header.replace("{{COUNT}}", str(len(built))).replace("{{UPDATED}}", today)
    text = text.replace("{{REPO}}", REPO_SLUG).replace("{{PAGES_HOST}}", PAGES_HOST).replace("{{TOC}}", toc)
    text = text.replace("{{TOP}}", top).replace("{{MODS}}", body)
    return text + "\n\n" + footer.strip() + "\n"


# --------------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="ignore the local API cache")
    ap.add_argument("--no-readme", action="store_true", help="skip regenerating README.md")
    args = ap.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    gh = GitHub(github_token(), refresh=args.refresh)

    built: list[dict] = []
    skipped: list[str] = []
    failures: list[str] = []
    entries = data.get("mods", [])
    print(f"Building catalog for {len(entries)} repos...")
    names = [e.get("repo", "").strip() for e in entries if e.get("repo") and "/" in e["repo"]]
    if args.refresh:
        print(f"Refreshing metadata + releases for {len(names)} repos...")
        gh.prefetch_repos(names)
        gh.prefetch_releases(names)
    else:
        uncached_meta = [n for n in names if not gh._cache_file(f"repo__{n}").exists()]
        if len(uncached_meta) > 20:
            print(f"Fetching metadata for {len(uncached_meta)} repos via GraphQL batches...")
            gh.prefetch_repos(uncached_meta)
        uncached_rel = [n for n in names if not gh._cache_file(f"releases__{n}").exists()]
        if len(uncached_rel) > 20:
            print(f"Fetching releases for {len(uncached_rel)} repos (4 at a time)...")
            gh.prefetch_releases(uncached_rel)
    for i, entry in enumerate(entries, 1):
        full_name = entry.get("repo", "").strip()
        if not full_name or "/" not in full_name:
            failures.append(f"{full_name!r}: not owner/repo")
            continue
        try:
            repo = gh.repo(full_name)
            if not repo or repo.get("message"):
                skipped.append(full_name)
                print(f"  - {full_name}: repository not found")
                continue
            releases = gh.releases(full_name)
            item = build_mod(entry, repo, releases)
        except Exception as err:  # noqa: BLE001 - keep building the rest
            failures.append(f"{full_name}: {err}")
            print(f"  ! {full_name}: {err}", file=sys.stderr)
            continue
        if item is None:
            skipped.append(full_name)
            continue
        built.append(item)
        if i % 50 == 0:
            print(f"  ... {i}/{len(entries)}")

    # catalog order: GitHub stars first (Tequila's "first" order and the default
    # page show the most popular mods at the top), then title.
    built.sort(key=lambda it: (-it["stars"], it["mod"]["title"].lower()))

    catalog = {"name": CATALOG_NAME, "mods": [it["mod"] for it in built]}
    CATALOG_PATH.write_text(json.dumps(catalog, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {CATALOG_PATH.name}: {len(catalog['mods'])} mods, "
          f"{sum(len(m['versions']) for m in catalog['mods'])} file versions, "
          f"{CATALOG_PATH.stat().st_size / 1024:.0f} KB")

    stats = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mods": {
            it["mod"]["id"]: {
                "stars": it["stars"],
                "forks": it["forks"],
                "pushed_at": it["pushed_at"],
                "updated_at": it["mod"].get("updated_at", ""),
                "downloads": it["mod"].get("downloads", 0),
                "category": it["mod"]["categories"][0],
            }
            for it in built
        },
    }
    STATS_PATH.write_text(json.dumps(stats, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {STATS_PATH.name}: {len(stats['mods'])} mods")
    if skipped:
        print(f"Skipped {len(skipped)} repos (no installable release asset): {', '.join(skipped[:12])}"
              + ("..." if len(skipped) > 12 else ""))
    if failures:
        print(f"{len(failures)} failures:", file=sys.stderr)
        for line in failures:
            print("  " + line, file=sys.stderr)

    if not args.no_readme:
        README_PATH.write_text(render_readme(built, data), encoding="utf-8")
        print(f"Wrote {README_PATH.name} ({len(built)} entries, {README_PATH.stat().st_size / 1024:.0f} KB)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
