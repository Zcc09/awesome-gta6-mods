# Contributing

Thanks for helping keep this catalog complete and trustworthy.

## What belongs here

A repo is included in `catalog.json` when **all** of this is true:

- It is a **GTA VI (GTA 6) story-mode mod for PC** — a mod menu, trainer, script, plugin, vehicle, appearance, audio, graphics, UI, QoL, co-op or utility mod that runs under Tequila or the larp-family runners it is built on (VODKA, LarpCity, Larp More Better, PengVIn, …) via VISE, ViceHook, Kerosene, a plain `.asi`/proxy DLL, or native hooks.
- It has a **public GitHub repository** with a license.
- Its releases include at least one **installable file**: `.zip`, `.7z`, `.rar`, `.asi`, `.dll`, `.luau` or `.lua`, **≤ 2 GiB**, carrying a **SHA-256 digest** (GitHub records one automatically for every release asset uploaded since 2025).
- The file lands in Tequila's `mods\`, `scripts\`, `plugins\` or `packages\` folders (or the mod has its own installer, which the Marketplace will tell the player to run).

Out of scope: launchers, runners and compatibility layers, RPF/asset/save tools, mod loaders, PS5-only mods, source-only repos without a release file, mods for the VIper loader only, GTA V/IV/Vice City mods, and anything that ships or links game files.

## Adding a mod

1. Add one object to `data/mods.json`:

   ```json
   {"repo": "Owner/Repository", "category": "Mod menus and trainers"}
   ```

   Optional fields: `"requires": ["VISE"]`, `"tags": ["trainer"]`, `"title": "Custom Title"`, `"author": "Name"`.

2. Rebuild and validate:

   ```bash
   python tools/build_catalog.py     # writes catalog.json and README.md
   python tools/validate.py
   ```

3. Commit `data/mods.json`, `catalog.json` and `README.md` and open a pull request.

Only have a URL? Open an issue with the repo link and what the mod does; a maintainer will add it.

Requirements for a PR to pass: the repo must resolve on GitHub, carry a release asset with a SHA-256 digest that passes the filters in `tools/build_catalog.py`, and `tools/validate.py` must exit 0.

## Categories

Pick exactly one, from this list:

| Category | Use it for |
|---|---|
| Mod menus and trainers | Mod menus, trainers, cheat menus, spawn menus |
| Gameplay and scripts | Missions, jobs, heists, systems, minigames, world/character abilities |
| Quality of life | Small conveniences: save anywhere, trunk size, ATMs, sitting, outfits slots |
| Appearance and characters | Outfits, wardrobe, tattoos, hair, body, character swaps, face presets |
| Vehicles and driving | Cars, bikes, handling, wheels, manuals, dashboards, garages, vehicle shops |
| Audio and radio | Custom radio stations, streaming radio, engine/exhaust sound, haptics, DualSense audio |
| Graphics and weather | Visual fixes, filters, weather/seasons, VR, ultrawide, performance, texture and signage packs |
| Interface and HUD | HUD widgets, speedometers, map markers, phone apps, camera and photo tools |
| Localization and subtitles | Translations, language packs, radio/NPC subtitles |
| Co-op and multiplayer | Local co-op, split-screen, online co-op |
| Utilities and fixes | Rich Presence, achievement overlays, integrations, bug-fix plugins |

## How the builder picks files

For each repo, `tools/build_catalog.py`:

- reads up to 30 GitHub releases (skips drafts);
- keeps assets whose extension Tequila installs and whose GitHub `digest` is a `sha256:`; drops source/SDK/debug/Linux/macOS/ARM/test assets;
- keeps the newest **10 releases** that still have an installable file — the newest becomes the headline `version`, and every kept file is listed under `versions`;
- requires a digest on the headline file, and refuses files over 2 GiB (Tequila's installer limit).

If a good asset is skipped by the name filter, add an explicit `title`/issue and we will adjust the filter or the asset choice.

## Automatic discovery

`tools/discover.py` runs daily from `.github/workflows/discover.yml`. It searches GitHub for GTA VI PC mod repos, drops launchers, tools, PS5-only, VIper-only and source-only projects, keeps repos whose releases carry a SHA-256-pinned installable file, guesses a category from the description, and appends them to `data/mods.json` (with `"added": "YYYY-MM-DD"`). The regular build then publishes them. If an auto-added mod got the wrong category or should not be listed at all, fix `data/mods.json` in a PR — that is the curated source of truth.

`tools/build_catalog.py` also writes `stats.json` (stars, forks, push dates, download counts) which `index.html` reads for its sortable view (stars, downloads, recently updated, recently pushed, name). The same numbers drive the README's "Most starred" table. Run `python tools/discover.py` without `--update` to see what the sweep would add before changing anything.

## Local development

```bash
python -m pip install jsonschema
gh auth login          # or: export GITHUB_TOKEN=...
python tools/build_catalog.py --refresh
python tools/validate.py
```

Without `--refresh` the builder reuses API responses cached under `.cache/gh/` (git-ignored).

The catalog format is documented in [recompdev/tequila `launcher/MOD-CATALOG.md`](https://github.com/recompdev/tequila/blob/main/launcher/MOD-CATALOG.md) and mirrored in `schema/mod-catalog.schema.json`.

## Safety and honesty

- Never add a mod that ships game files, bypasses licensing, or downloads the game.
- Do not host mod binaries in this repo; the catalog always points at the author's own release asset.
- If a release's digest changes, treat it as a new release; do not edit a published digest by hand.
