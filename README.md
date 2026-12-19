# Veasel Plugin & Preset Catalog

The official **Plugin & Preset Catalog** for [Veasel](https://github.com/veasel-labs/veasel)
(repo: `veasel-labs/agent-toolkit`).
This repository owns **distribution only**: curated official plugins,
a Git-backed registry of externally maintained community plugins and presets,
provenance, review policy, version pinning, and generated client
marketplace manifests consumed by Veasel's `/settings -> Plugins` browser
and TUI/Desktop runtime. Runtime, sessions, presets storage, and security
enforcement live exclusively in `veasel-labs/veasel` — there is no second
engine, CLI, or plugin runtime here.

> **Naming disambiguation:** Do not confuse this catalog with
> [`ulises-jeremias/agent-toolkit`](https://github.com/ulises-jeremias/agent-toolkit).
> `ulises-jeremias/agent-toolkit` is the maintainer's personal, portable CLI
> and capability collection. It stays independent and publishes selected
> plugins into this catalog **by reference** (`repo` + `ref` + pinned `sha`)
> without duplicating source — see [`registry/registry.yaml`](registry/registry.yaml).

## Plugins + Presets Model

Catalog entries — including `agent-toolkit-creative-studio` and
`agent-toolkit-social-studio` — are distributed as standard Veasel
**Plugins + Presets** (MCP tools, skills, and preset prompts). They are
self-contained and have **zero dependency** on legacy `~/.ai-workspace`
directories, `studios/*.json`, or `brands/ulises.yaml`. Configuration and
project state live in Veasel's local SQLite store and optional repo-local
`.veasel/project.json` hooks.

## Layout

| Path | What |
| --- | --- |
| `plugins/` | Curated official Veasel plugins (bundled sources) |
| `registry/registry.yaml` | Community plugin & preset registry: external entries pinned by sha |
| `schemas/` | Minimal self-contained catalog schemas (Agent Plugins 1.0, MCP Registry, URL skill import manifest, upstream lock; see [ATTRIBUTION.md](ATTRIBUTION.md)) |
| `.claude-plugin/marketplace.json` | Generated Claude Code marketplace manifest |
| `.cursor-plugin/marketplace.json` | Generated Cursor marketplace manifest |
| `generated/veasel-catalog.json` | Generated Veasel catalog manifest (`/settings -> Plugins`, referencing `schemas/skill-import-manifest.schema.json`) |
| `docs/REVIEW_POLICY.md` | Review, pinning, and revocation rules |
| `tests/` | Registry/manifest consistency tests (stdlib Python) |

## URL Skill Import Manifest

Veasel's `/v1/skills/import-url` and `/v1/skills/:id/refresh` endpoints pin imported skills to [`schemas/skill-import-manifest.schema.json`](schemas/skill-import-manifest.schema.json):

- `source_url` must use `https://` without embedded credentials.
- `ref` must be an immutable tag or commit (mutable `main`/`master`/`latest`/`HEAD` refs are rejected), and `resolved_sha` must pin a 40-char lowercase hex commit SHA.
- `content_sha256` pins the 64-char lowercase hex SHA-256 digest of the imported `SKILL.md` bytes.
- `script_execution` is strictly `"denied"` (URL-imported skills never auto-execute bundled scripts).
- Validate a manifest file locally with:
  ```bash
  python3 scripts/validate_registry.py --skill-import-manifest path/to/manifest.json
  ```

## Design lineage

Git-backed catalog + per-plugin manifests (Claude Code marketplaces,
Agent Plugins 1.0), manual review of every listing and update (Cursor
Marketplace), multi-client generated manifests (Claude/Cursor/Veasel),
sha-pinned provenance (`upstream-lock`). Veasel's `/settings -> Plugins`
browser and TUI consume this catalog for discovery, install, update,
permission review, and removal; bundled minimal offline skills ship with
Veasel itself so a fresh install works without network.

## Tests

```bash
python3 scripts/validate_registry.py
python3 scripts/generate_manifests.py --check
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE) and [ATTRIBUTION.md](ATTRIBUTION.md).
