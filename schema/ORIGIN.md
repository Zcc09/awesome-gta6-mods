# mod-catalog.schema.json

`mod-catalog.schema.json` in this folder is a verbatim copy of
[`launcher/mod-catalog.schema.json`](https://github.com/recompdev/tequila/blob/main/launcher/mod-catalog.schema.json)
from [recompdev/tequila](https://github.com/recompdev/tequila), pinned on 2026-12-28.

Tequila is licensed GPL-3.0-or-later; the schema file is included here for validation
and is attributed to its authors. The human-readable format description is
[`launcher/MOD-CATALOG.md`](https://github.com/recompdev/tequila/blob/main/launcher/MOD-CATALOG.md)
in the same repository.

`tools/validate.py` validates `catalog.json` against this schema, plus the parser
rules in Tequila's `launcher/src-tauri/src/marketplace/adapters/catalog.rs`.
