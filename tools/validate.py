#!/usr/bin/env python3
"""Validate catalog.json and README.md for Awesome GTA VI Mods.

1. JSON Schema: schema/mod-catalog.schema.json (Tequila's own schema).
2. Tequila catalog parser rules (launcher/src-tauri/src/marketplace/adapters/catalog.rs):
   a mod needs `title` (or name) and `id` (or homepage); a file needs a
   download_url, or a file_name/sha256 pointing at the mod page. Anything that
   Tequila would silently drop fails here instead.
3. This repo's own rules: ids unique, https download URLs, 64-hex SHA-256,
   files <= 2 GiB, category in CATEGORY_ORDER, every data/mods.json repo present,
   every mod linked in README.md, header badge count correct.

Exit code 0 = valid, 1 = problems (all printed).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "catalog.json"
DATA_PATH = ROOT / "data" / "mods.json"
SCHEMA_PATH = ROOT / "schema" / "mod-catalog.schema.json"
README_PATH = ROOT / "README.md"

MOD_EXTS = {"zip", "7z", "rar", "asi", "dll", "luau", "lua"}
MAX_FILE_BYTES = 2 * 1024 ** 3
HEX64 = re.compile(r"^[0-9a-f]{64}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")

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

errors: list[str] = []
warnings: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warnings.append(msg)


def check_url(value, where: str) -> None:
    if not isinstance(value, str) or not value.startswith("https://"):
        err(f"{where}: download_url must be an https URL, got {value!r}")


def check_file_entry(entry: dict, where: str, with_version: bool) -> None:
    url = entry.get("download_url")
    check_url(url, where)
    sha = entry.get("sha256")
    if not isinstance(sha, str) or not HEX64.match(sha):
        err(f"{where}: sha256 must be 64 lowercase hex chars, got {sha!r}")
    size = entry.get("size")
    if not isinstance(size, int) or size <= 0 or size > MAX_FILE_BYTES:
        err(f"{where}: size {size!r} is not 1..2GiB")
    name = entry.get("file_name") or (url or "").rsplit("/", 1)[-1]
    if "." not in name or name.rsplit(".", 1)[1].lower() not in MOD_EXTS:
        err(f"{where}: {name!r} is not a mod file Tequila can install")
    if with_version and not str(entry.get("version") or "").strip():
        err(f"{where}: version is required in `versions`")


def main() -> int:
    for path in (CATALOG_PATH, DATA_PATH, SCHEMA_PATH, README_PATH):
        if not path.exists():
            err(f"missing {path.relative_to(ROOT)}")
    if errors:
        print("\n".join(errors))
        return 1

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    readme = README_PATH.read_text(encoding="utf-8")

    # 1. JSON Schema ---------------------------------------------------------
    try:
        import jsonschema  # type: ignore

        validator = jsonschema.Draft202012Validator(schema)
        for problem in sorted(validator.iter_errors(catalog), key=lambda e: list(e.path)):
            where = "/".join(str(p) for p in problem.path) or "(root)"
            err(f"schema: {where}: {problem.message}")
    except ImportError:
        warn("jsonschema is not installed; skipping the JSON Schema pass (pip install jsonschema)")

    # 2. Tequila parser rules + repo rules -----------------------------------
    mods = catalog.get("mods")
    if not isinstance(mods, list) or not mods:
        err("catalog.mods must be a non-empty array")
        mods = []

    seen_ids: set[str] = set()
    seen_pages: set[str] = set()
    category_counts = Counter()
    all_urls: set[str] = set()
    total_versions = 0

    for index, mod in enumerate(mods):
        where = f"mods[{index}] {mod.get('id') if isinstance(mod, dict) else ''}".strip()
        if not isinstance(mod, dict):
            err(f"{where}: not an object")
            continue
        mid = mod.get("id")
        title = mod.get("title")
        if not something(title):
            err(f"{where}: Tequila needs a non-empty title")
        if not something(mid):
            err(f"{where}: Tequila needs an id (or homepage)")
        if mid in seen_ids:
            err(f"{where}: duplicate id")
        seen_ids.add(mid)
        where = f"mods[{index}] {mid}"

        home = mod.get("homepage")
        if home:
            if home in seen_pages:
                warn(f"{where}: duplicate homepage {home}")
            seen_pages.add(home)

        cats = mod.get("categories") or []
        if len(cats) != 1 or cats[0] not in CATEGORY_ORDER:
            err(f"{where}: categories must be exactly one of the known categories, got {cats!r}")
        else:
            category_counts[cats[0]] += 1
        if len(mod.get("tags") or []) > 12:
            err(f"{where}: more than 12 tags")
        if len(mod.get("requires") or []) > 6:
            err(f"{where}: more than 6 requirements")

        updated = mod.get("updated_at")
        if updated and not DATE.match(str(updated)):
            err(f"{where}: updated_at {updated!r} is not YYYY-MM-DD")

        check_file_entry(mod, where, with_version=False)

        versions = mod.get("versions")
        if not isinstance(versions, list) or not versions:
            err(f"{where}: versions must be a non-empty array")
            continue
        seen_file_keys: set[tuple] = set()
        for vi, ver in enumerate(versions):
            vwhere = f"{where}.versions[{vi}]"
            if not isinstance(ver, dict):
                err(f"{vwhere}: not an object")
                continue
            check_file_entry(ver, vwhere, with_version=True)
            key = (ver.get("download_url"), ver.get("version"))
            if key in seen_file_keys:
                err(f"{vwhere}: duplicate download_url+version {key}")
            seen_file_keys.add(key)
            if ver.get("download_url") in all_urls:
                warn(f"{vwhere}: download_url appears in another mod too: {ver.get('download_url')}")
            all_urls.add(ver.get("download_url"))
            total_versions += 1

        # the headline file has to be the first (newest) version entry
        top_url = mod.get("download_url")
        if top_url and versions and versions[0].get("download_url") != top_url:
            err(f"{where}: top-level download_url is not versions[0] (newest release should be first)")

    # 3. data/mods.json vs catalog -----------------------------------------
    listed = {str(e.get("repo", "")).lower() for e in data.get("mods", [])}
    in_catalog = {str(m.get("homepage", "")).lower() for m in mods}
    for repo in sorted(listed):
        url = f"https://github.com/{repo}"
        if url.lower() not in in_catalog and not any(repo in u for u in in_catalog):
            err(f"data/mods.json lists {repo} but it is not in catalog.json")
    for url in in_catalog:
        if not url.startswith("https://github.com/"):
            err(f"catalog homepage is not a GitHub repo: {url!r}")

    # 4. README consistency --------------------------------------------------
    if f"mods-{len(mods)}-" not in readme:
        err(f"README badge does not show mods-{len(mods)}")
    missing_links = [m for m in mods if m.get("homepage") and m["homepage"] not in readme]
    if missing_links:
        err(f"README is missing {len(missing_links)} mod links, e.g. {missing_links[0].get('homepage')}")
    for cat in category_counts:
        if f"## {cat}" not in readme:
            err(f"README has no section for category {cat!r}")
    if "## Most starred" not in readme:
        err("README has no 'Most starred' table")

    # 5. stats.json + the sortable page ---------------------------------------
    stats_path = ROOT / "stats.json"
    if not stats_path.exists():
        err("missing stats.json (tools/build_catalog.py writes it)")
    else:
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        smods = stats.get("mods") or {}
        missing = [m.get("id") for m in mods if m.get("id") not in smods]
        if missing:
            err(f"stats.json is missing {len(missing)} catalog mods, e.g. {missing[0]}")
        bad_stars = [mid for mid, s in smods.items() if not isinstance(s.get("stars"), int)]
        if bad_stars:
            err(f"stats.json has non-integer stars for {bad_stars[0]}")
    index_path = ROOT / "index.html"
    if not index_path.exists():
        err("missing index.html (sortable browser view)")
    elif "catalog.json" not in index_path.read_text(encoding="utf-8"):
        err("index.html does not load catalog.json")

    # report -----------------------------------------------------------------
    if warnings:
        print(f"{len(warnings)} warning(s):")
        for line in warnings[:25]:
            print("  ! " + line)
    if errors:
        print(f"\nINVALID: {len(errors)} error(s):")
        for line in errors[:60]:
            print("  - " + line)
        if len(errors) > 60:
            print(f"  ... and {len(errors) - 60} more")
        return 1
    print(f"OK: catalog.json is valid — {len(mods)} mods, {total_versions} file versions, "
          f"{CATALOG_PATH.stat().st_size / 1024:.0f} KB")
    for cat in CATEGORY_ORDER:
        if category_counts[cat]:
            print(f"  {cat}: {category_counts[cat]}")
    return 0


def something(value) -> bool:
    return value is not None and str(value).strip() != ""


if __name__ == "__main__":
    sys.exit(main())
