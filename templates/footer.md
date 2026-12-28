## Dependencies and runners

Loaders and runners that mods above need — not drop-in mods, so they stay out of `catalog.json`:

| Project | What it is |
|---|---|
| [Tequila](https://github.com/recompdev/tequila) | The Windows D3D12 runtime and launcher this catalog is built for; defines the catalog format. |
| [VISE](https://github.com/letilav0/VISE) | VI Script Extender — the `.asi` / `.luau` mod loader many mods above need. Install it before those. |
| [ViceHook](https://github.com/0x000NULL/vicehook) | Script hook, `.asi` plugin loader and ViceMenu trainer. |

[Kerosene](https://github.com/ACDevkit/Kerosene) is listed in the catalog, but its release archive bundles SDL3 and `install.bat`; Tequila's installer refuses archives like that, so install Kerosene with its own installer and then use the Marketplace for the rest.

## Safety

Mods are native code with full access to your PC: they run inside the game process with your user rights and Tequila does not sandbox, scan or sign them. A SHA-256 match proves the download is the exact file the author published; it does not prove the file is harmless. Only add sources and install mods you trust.

## How this repo works

- `data/mods.json` — the curated list: repo, category, optional requirements.
- `tools/build_catalog.py` — reads each repo's GitHub Releases, picks the files Tequila can install, and writes `catalog.json` plus this README.
- `tools/validate.py` — checks `catalog.json` against `schema/mod-catalog.schema.json` and against Tequila's own parser rules.
- `.github/workflows/catalog.yml` — validates every push and pull request; refreshes the catalog every day and on demand.

Out of scope: launchers, runners, tools, save editors, PS5-only mods, and repos that publish no release asset (source only). Mods built solely for the VIper loader are not listed because they need VIper, not Tequila. See [CONTRIBUTING.md](CONTRIBUTING.md) to add a mod.

## Credits

Catalog format and JSON Schema: [recompdev/tequila](https://github.com/recompdev/tequila) (`launcher/MOD-CATALOG.md` and `launcher/mod-catalog.schema.json`, GPL-3.0-or-later). All mods belong to their authors. This list is unaffiliated with Rockstar Games.

## License

[MIT](LICENSE) for this repository; the catalog data (`catalog.json`, `data/mods.json`) is free to reuse.
