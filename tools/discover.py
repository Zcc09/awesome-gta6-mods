#!/usr/bin/env python3
"""Discover new GitHub-hosted GTA VI PC mods and append them to data/mods.json.

Runs a fixed list of GitHub repository searches ("gta 6 mod", "vise gta",
"topic:gta6", ...), keeps only repos that look like a GTA VI PC mod for the
Tequila / larp-family ecosystem, verifies each has a GitHub release carrying a
SHA-256-pinned installable file, guesses a category, and (with --update) adds
the survivors to data/mods.json. The normal `tools/build_catalog.py` pass then
publishes them.

Conservative on purpose: a repo is only added when the description, the repo
and the release files all agree it is an installable mod. Launchers, runners,
tools, save editors, PS5-only and VIper-only projects are skipped.

Usage:
    python tools/discover.py            # dry run: print what would be added
    python tools/discover.py --update   # append new repos to data/mods.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import build_catalog as bc  # noqa: E402

ROOT = bc.ROOT
DATA_PATH = ROOT / "data" / "mods.json"

QUERIES = [
    "gta 6 mod in:name,description,readme",
    "gta vi mod in:name,description,readme",
    "gta6 mod in:name,description,readme",
    "gta 6 trainer",
    "gta 6 mod menu",
    "gta 6 script",
    "gta 6 vehicle mod",
    "gta 6 radio",
    "vise gta",
    "vicehook gta",
    "tequila gta",
    "larp gta mod",
    "vodka gta 6",
    "gta6 luau",
    "topic:gta6",
    "topic:gta-vi",
]

GTA6 = re.compile(r"(gta\s*6|gta\s*vi|gta6|grand theft auto (vi|6)|1\.0\.2\.1)", re.I)
PC = re.compile(
    r"\b(pc|windows|win64|x64|steam|vise|vicehook|vodka|larp|larpcity|tequila|"
    r"pengvin|victory|darner|kerosene|vicex|mfg|\.asi|asi|luau|lua|script hook|scripthook)\b",
    re.I,
)
MOD = re.compile(
    r"\b(mod|mods|trainer|script|menu|plugin|asi|luau|lua|vehicle|vehicles|car|cars|"
    r"outfit|outfits|wardrobe|radio|weather|graphics|hud|gameplay|mission|missions|heist|"
    r"zombie|zombies|emote|emotes|character|texture|audio|music|companion|garage|taxi|"
    r"police|subtitle|subtitles|translation|localization|co-?op|coop|photography|camera|"
    r"vr|aim|inventory|shop|property|stock|crypto|pets?|fight|weapon|weapons|gore|ragdoll|"
    r"save|ability|abilities|hud|overlay|app|apps|drone|siren|headlights|siren|speedometer)\b",
    re.I,
)
HARD_EXCLUDE = re.compile(
    r"\b(launcher|launchers|runtime|recompil\w*|static recomp\w*|compatibility layer|hle|"
    r"translation layer|save editor|save manager|save converter|mod manager|mod loader|"
    r"update checker|asset extractor|extractor|archive explorer|explorer|toolkit|benchmark|"
    r"remote play|spoiler|simulator|prank|encyclopedia|collectible tracker|interactive map|"
    r"database|dedicated server|multiplayer platform|server browser|host your own|fivem|qbox|mta|"
    r"fastermp|companion app|android phone|ios app|apple silicon|winmac|second screen|"
    r"gta (iv|v|4|5)\b|san andreas|vice city nextgen|red dead|rdr2|xbox 360|ps2|psp)\b",
    re.I,
)
NAME_EXCLUDE = re.compile(
    r"(launcher|runtime|recompil|manager|checker|\bsdk\b|loader\b|toolkit|\bserver\b|"
    r"\bport\b|companion|winmac|save[- ]?editor|save[- ]?manager)",
    re.I,
)
SEO = re.compile(
    r"(portable (x64 )?package|isolated config|independent profile|predictable startup|"
    r"no account|no drm|full game|pre-?installed|repack|crack|torrent|keygen|free download)",
    re.I,
)
PS_ONLY = re.compile(r"\b(ps5|playstation|ppsa38500|jailbreak|etahen|ps5 payload)\b", re.I)

# Extra safety: repos that look like a mod by keyword but are not (add here on review).
DENY = {
    "viper-mods",                 # owner: mods need the VIper loader
    "viper-community",
    "NinjaSeaBreak/gta-6-texture-pack",
    "novahammerexpiate/gta-6-trainer-mod-menu",
    "MetalShipper/gta-6-pc",
    "gta6mods-site/sdk",
    # frameworks, loaders and runners — listed in the README's dependency table instead
    "letilav0/vise",
    "0x000null/vicehook",
    "0x000null/vicerpf-modloader",
    "outcome/vi-dll-loader",
    "nanoeray/scripthookvi",
    "dazacode/keystone",
    "recompdev/tequila",
    "build-tequila/tequila",
    "acdevkit/kerosene-installer",
    "gamingwithhomie/larp",
    "larpcity/larp",
    "skuza-oss/vodka",
    # reviewed and rejected: desktop garage tool, mod installer/updater, fan-fiction project
    "6naaa/6na-garage",
    "tnqaquocanh-vn/bum-mods",
    "71s95/gta-vi-esref-tek-edition",
}

CATEGORY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("Mod menus and trainers", re.compile(
        r"\b(trainer|mod ?menu|modmenu|cheat menu|spawn menu|menu for|in-game menu|menu\b.*\btrainer|"
        r"trainer\b.*\bmenu|mod menu)\b", re.I)),
    ("Co-op and multiplayer", re.compile(
        r"\b(co-?op|coop|split[- ]?screen|multiplayer|online co-op|play with a friend|duo)\b", re.I)),
    ("Localization and subtitles", re.compile(
        r"\b(translat\w*|locali[sz]ation|locali[sz]e|subtitle[s]?|türkçe|çeviri|language pack|"
        r"tiếng việt|한국어|русск|україн|العربية|arabic)\b", re.I)),
    ("Appearance and characters", re.compile(
        r"\b(outfit[s]?|wardrobe|cloth\w*|tattoo[s]?|hair|barber|makeup|appearance|character editor|"
        r"body|ped|face|salon|hat|glasses|mask|costume|replacer|model replacement|character|character creator)\b",
        re.I)),
    ("Vehicles and driving", re.compile(
        r"\b(vehicle[s]?|car[s]?|wheel[s]?|steer\w*|driving|drift\w*|gearbox|transmission|exhaust|"
        r"turbo|speedometer|dashboard|garage[s]?|motorcycle[s]?|motorbike|bike[s]?|boat[s]?|plane[s]?|"
        r"aircraft|helicopter|taxi|convoy|traffic|rally|stance|truck[s]?|car pack|licen[cs]e plate|"
        r"headlight[s]?|siren|rim[s]?|plate|tuning|paint)\b", re.I)),
    ("Interface and HUD", re.compile(
        r"\b(hud|speedometer|minimap|map markers?|interface|ui|phone app|ifruit|overlay|inventory|"
        r"hud speedometer|dashboard)\b", re.I)),
    ("Audio and radio", re.compile(
        r"\b(radio|music|spotify|soundcloud|youtube music|yandex|netease|sound|audio|engine sound|"
        r"haptics|dualsense|volume|station[s]?|podcast|scrobbl\w*|ringtones?)\b", re.I)),
    ("Graphics and weather", re.compile(
        r"\b(weather|rain|snow|lighting|visual[s]?|graphics|filter|vignette|shader|fps|performance|"
        r"optimization|texture[s]?|4k|hdr|ultrawide|vr|openxr|cinematic|sky|fog|density|sunset|"
        r"storm[s]?|tornado|tsunami|flood|photograph\w*|camera|photo)\b", re.I)),
    ("Quality of life", re.compile(
        r"\b(save anywhere|fast travel|trunk|atm|sit anywhere|sleep|quality of life|qol|convenien\w*|"
        r"more slots|save slots|auto.?save|door unlock)\b", re.I)),
    ("Utilities and fixes", re.compile(
        r"\b(rich presence|achievement[s]?|discord|integration|fix(es|er)?\b|patch(es)?\b|"
        r"crash|stutter|presence|notifier)\b", re.I)),
]


def guess_category(text: str) -> str:
    for name, pattern in CATEGORY_RULES:
        if pattern.search(text):
            return name
    return "Gameplay and scripts"


def guess_requires(text: str) -> list[str]:
    low = text.lower()
    out = []
    for name, marker in (("VISE", "vise"), ("ViceHook", "vicehook"), ("Kerosene", "kerosene"),
                         ("ScriptHookVI", "scripthook vi")):
        if marker in low:
            out.append(name)
    return out


STRICT_TOOL = re.compile(
    r"\b(launcher|launchers|runtime|recompil\w*|static recomp\w*|compatibility layer|"
    r"mod manager|mod loader|save editor|save manager|save converter|save transfer|jailbreak|"
    r"modding app|3d viewer|command[- ]line|small helper beside|helper beside the game|"
    r"room light|ambilight|govee|mod updater|mods installer|install and update mod|forza|"
    r"multiple games|eleven more games)\b",
    re.I,
)
PS_PC = re.compile(
    r"\b(pc|windows|win64|x64|vise|vicehook|vodka|larp|tequila|kerosene|pengvin|victory|darner)\b",
    re.I,
)


def reject_reason(repo: dict) -> str | None:
    full = repo.get("full_name") or ""
    owner = full.split("/")[0].lower()
    if owner in DENY or full.lower() in {d.lower() for d in DENY}:
        return "deny-list"
    if repo.get("fork"):
        return "fork"
    if repo.get("archived"):
        return "archived"
    desc = (repo.get("description") or "").strip()
    topics = " ".join(repo.get("topics") or [])
    name = (repo.get("name") or "").replace("-", " ").replace("_", " ")
    if NAME_EXCLUDE.search(name):
        return "name says tool/launcher"
    if STRICT_TOOL.search(desc) or STRICT_TOOL.search(name):
        return "tool/launcher"
    text = f"{name} {desc} {topics}"
    if not GTA6.search(text):
        return "not GTA VI"
    if not MOD.search(text):
        return "no mod signal"
    if HARD_EXCLUDE.search(desc) or HARD_EXCLUDE.search(name):
        # a mod may mention a runner in passing; only reject when the pitch leads with one
        if not re.search(r"\b(tequila|vise|vicehook|vodka|larp|kerosene)\b", topics.lower()):
            return "tool/runner"
    if SEO.search(desc):
        return "SEO/portable package"
    if "viper framework" in desc.lower() or "viper loader" in desc.lower():
        return "VIper-only"
    if PS_ONLY.search(desc) and not PS_PC.search(desc):
        return "PS5-only"
    if re.search(r"\b(macos|apple silicon|ios|android|iphone|ipad)\b", desc, re.I) and not PS_PC.search(desc):
        return "non-Windows"
    if not PC.search(text) and not re.search(r"\b(mod|trainer|script|menu)\b", text, re.I):
        return "no PC signal"
    return None


def has_pinned_release(gh: bc.GitHub, full_name: str) -> bool:
    rel = gh._request(f"repos/{full_name}/releases?per_page=30") or []
    if not isinstance(rel, list):
        return False
    for release in rel:
        if release.get("draft"):
            continue
        if (release.get("published_at") or "")[:10] < bc.MIN_PUBLISHED:
            continue
        for asset in release.get("assets") or []:
            if bc.is_mod_asset(asset.get("name", ""), asset.get("size") or 0, asset.get("digest")):
                return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true", help="append new repos to data/mods.json")
    ap.add_argument("--max-add", type=int, default=60, help="cap automatic additions per run")
    args = ap.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    known = {str(e.get("repo", "")).lower() for e in data.get("mods", [])}
    print(f"Discovery sweep: {len(QUERIES)} searches; {len(known)} repos already listed.")

    gh = bc.GitHub(bc.github_token(), refresh=True)
    candidates: dict[str, dict] = {}
    for i, query in enumerate(QUERIES, 1):
        path = ("search/repositories?q=" + urllib.parse.quote(query)
                + "&sort=updated&order=desc&per_page=100")
        try:
            page = gh._request(path) or {}
        except Exception as err:  # noqa: BLE001
            print(f"  ! search failed for {query!r}: {err}", file=sys.stderr)
            time.sleep(5)
            continue
        added = 0
        for item in page.get("items") or []:
            full = item.get("full_name") or ""
            if not full or full.lower() in known or full.lower() in {k.lower() for k in candidates}:
                continue
            why = reject_reason(item)
            if why:
                continue
            candidates[full] = item
            added += 1
        print(f"  [{i}/{len(QUERIES)}] {query!r}: {added} new candidate(s)")
        time.sleep(2.2)  # search API: 30 requests per minute

    print(f"Candidates to verify: {len(candidates)}")
    verified: list[dict] = []
    for n, (full, item) in enumerate(sorted(candidates.items()), 1):
        try:
            ok = has_pinned_release(gh, full)
        except Exception as err:  # noqa: BLE001
            print(f"  ! {full}: releases check failed: {err}", file=sys.stderr)
            continue
        if not ok:
            continue
        desc = bc.clean_text(item.get("description"))
        blob = f"{item.get('name', '')} {desc} {' '.join(item.get('topics') or [])}"
        entry = {"repo": full, "category": guess_category(blob)}
        req = guess_requires(blob)
        if req:
            entry["requires"] = req
        verified.append(entry)
        if n % 25 == 0:
            print(f"  ... checked {n}/{len(candidates)}")

    verified = verified[: args.max_add]
    print(f"Verified new mods: {len(verified)}")
    for e in verified:
        desc = bc.clean_text(candidates.get(e["repo"], {}).get("description"))[:90]
        print(f"  + {e['repo']:<46} {e['category']:<28} {desc}"
              + (f" (needs {', '.join(e['requires'])})" if e.get("requires") else ""))

    if not verified:
        print("Nothing new.")
        return 0
    if not args.update:
        print("Dry run only; re-run with --update to add these to data/mods.json.")
        return 0

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for e in verified:
        e["added"] = today
        data.setdefault("mods", []).append(e)
    data["mods"].sort(key=lambda e: str(e.get("repo", "")).lower())
    DATA_PATH.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Added {len(verified)} repos to data/mods.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
