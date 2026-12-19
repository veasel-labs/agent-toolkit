# Security & Provenance Pre-Review Audit: `ulises-jeremias/agent-toolkit@b0321b15`

- **Audit date:** 2026-12-19
- **Upstream repository:** `ulises-jeremias/agent-toolkit`
- **Pinned commit SHA (`ref` and `sha`):** `b0321b1560affc69886a3437c24b26bea67be570` (`refactor!: trim agent-toolkit to pure portable capability and multi-tool CLI (#1890)`, verified via `scripts/validate_registry.py --resolve`)
- **Review status:** **Pre-review evidence dossier only.** Under [`docs/REVIEW_POLICY.md`](../REVIEW_POLICY.md), community plugin updates and new entries submitted by `ulises-jeremias` remain `pending-update-review` or `pending-initial-review` (`installable: false`) until an independent human maintainer signs off `reviewed_by`, `reviewed_at`, `reviewed_source_sha`, and `review_evidence`.

---

## 1. `agent-toolkit-core` (`plugins/agent-toolkit-core`)

### Artifacts Inspected at `b0321b1560affc69886a3437c24b26bea67be570`
- `LICENSE` (repo root): **MIT**
- `plugins/agent-toolkit-core/plugin.json`, `.claude-plugin/plugin.json`, `.cursor-plugin/plugin.json`: valid Agent Plugins 1.0.0 shape, `version: "1.51.1"`, `license: "MIT"`, `stability: "stable"`
- `plugins/agent-toolkit-core/skills/work/SKILL.md` (added in `#1864`)
- `plugins/agent-toolkit-core/mcp.json` (`sha256:7e429a60f9db17bab59ce0e1fba1f9bd426734431482f47640a24ebc4f759844`)
- `plugins/agent-toolkit-core/.mcp.json` (`sha256:546f714c39a95f3e9cf0c4b6c2125607d24893a7f1f43ba1a32a3a019892fada`)
- `plugins/agent-toolkit-core/hooks/hooks.json` & `hooks/scripts/session-start-context.sh` (`sha256:a34b7c68b372221e5d3e160473e0f405ba4c1e12aaf471192672873f58ca8e75`)

### Verified Findings
1. **License & Manifests:** Repo root `LICENSE` and all client plugin manifests declare `MIT` and version `1.51.1`.
2. **Skill Surface Delta (`907fe81e` -> `b0321b15`):**
   - Adds `skills/work/SKILL.md` (instruction-only engineering router with zero scripts and zero `~/.ai-workspace` references).
   - `skills/assistant/SKILL.md`, `skills/dev-companion/SKILL.md`, and `skills/workspace-knowledge-sync/SKILL.md` mention `~/.ai-workspace` only as optional external documentation hints, not required runtime state.
3. **MCP Server Pinning (`github`):**
   - Unchanged since `v1.51.1`: both `mcp.json` and `.mcp.json` pin `ghcr.io/github/github-mcp-server@sha256:fbec75de11c255213fa08d80fb166abe73d851fff631c51c0079872967720699` and set `GITHUB_READ_ONLY=1`.
   - `GITHUB_PERSONAL_ACCESS_TOKEN` remains user-supplied and unconstrained in repository scope by the plugin.
4. **Hook Script (`hooks/scripts/session-start-context.sh`):**
   - Unchanged 10-line `bash` script (`set -euo pipefail`, `5000` ms timeout) printing read-only `AGENT_TOOLKIT_ROOT` / `skills_present` status to `stdout`. Zero network calls, zero writes, zero `eval`.

---

## 2. `agent-toolkit-creative-studio` (`plugins/agent-toolkit-creative-studio`)

### Artifacts Inspected at `b0321b1560affc69886a3437c24b26bea67be570`
- `LICENSE` (repo root): **MIT**
- `plugins/agent-toolkit-creative-studio/plugin.json`, `.claude-plugin/plugin.json`, `.cursor-plugin/plugin.json`: `version: "1.51.1"`, `license: "MIT"`, **`stability: "experimental"`**
- `plugins/agent-toolkit-creative-studio/mcp.json` (`sha256:2e4aa19047e236fcf8d5f7e68e90d85c910b4f424f55a5efaa778f8bbc3f27e5`)
- `plugins/agent-toolkit-creative-studio/skills/creative-studio/SKILL.md` & `skills/video-analysis/SKILL.md`
- `plugins/agent-toolkit-creative-studio/skills/pxl-pixel-art/{UPSTREAM.md,DOWNSTREAM.md,LICENSE,bin/pxl.js,src/node/cli.ts,src/node/load.ts,src/node/server.ts}`
- `plugins/agent-toolkit-creative-studio/skills/brag/{UPSTREAM.md,LICENSE,scripts/pyproject.toml,scripts/uv.lock,scripts/analyze_music_cues.py}` (`sha256:04de9c7d6aeccfce222195cb905261bc7a3b5561dc7efda7f97ed50c58039205`)
- Upstream `mcp/registry/kdenlive.yaml` & `skills/creative/creative-studio/scripts/creative_project.py`
- Upstream `mhbxyz/kdenlive-mcp` @ `9abcf9474a434f2e00a9c458f0ff70c92fbc16d8`: `server.json` (`sha256:79f17414b9ec6f75318b798be7aba0da406e324e2c4442a89b44362e1de51aa6`) and `src/mcp_kdenlive/policy.py` (`sha256:6afe70976bad75bdebe749a739703e2ecf2a2403f0f26c89a943918a96f6cb26`)

### Verified Findings
1. **`mcp.json` Invocation Change (`#1889`):**
   - At `v1.51.1`, `mcp.json` invoked `uvx --from git+https://github.com/mhbxyz/kdenlive-mcp@9abcf9474a434f2e00a9c458f0ff70c92fbc16d8 kdenlive-mcp`.
   - At `b0321b15`, `mcp.json` invokes bare `"command": "kdenlive-mcp"` on `$PATH` with `env: {"KDENLIVE_MCP_ALLOWED_ROOTS": "${CREATIVE_PROJECT_ROOT}"}` and `cwd: "${PLUGIN_ROOT}"`.
   - Upstream `mcp/registry/kdenlive.yaml` and `mcp/templates/kdenlive/README.md` still document `mhbxyz/kdenlive-mcp@9abcf9474a434f2e00a9c458f0ff70c92fbc16d8` (PyPI package **`mcp-kdenlive`**, warning that PyPI `kdenlive-mcp` is an unrelated project), and `registry/registry.yaml` preserves the pinned `io.github.mhbxyz/kdenlive-mcp` `server.json` reference. Maintainers should evaluate the risk of bare `$PATH` `kdenlive-mcp` resolution relative to explicit `mcp-kdenlive` installation.
2. **`CREATIVE_PROJECT_ROOT` & Path Safety:**
   - `KDENLIVE_MCP_ALLOWED_ROOTS` is set to `${CREATIVE_PROJECT_ROOT}`. Veasel's `configured_mcp.v` interpolates `${CREATIVE_PROJECT_ROOT}` and `kdenlive-mcp`'s `policy.py` falls back strictly to XDG Videos (`~/Videos`) rather than `$HOME`, while `CHILD_ENV_ALLOW` strips unrelated credentials from spawned `kdenlive`, `melt`, and `ffprobe` processes.
   - Upstream `skills/creative/creative-studio/scripts/creative_project.py` enforces `O_NOFOLLOW` and `_reject_symlink_path` containment (note: `creative_project.py` lives under `skills/creative/creative-studio/scripts/` in `ulises-jeremias/agent-toolkit`, not inside `plugins/agent-toolkit-creative-studio/`).
3. **New Bundled Executable Engine (`skills/pxl-pixel-art`):**
   - Vendored from `crsolver/claude-pxl@21fee41f7ecce00bc868d7567f24ffd0f3acc8fa` (**MIT**, `LICENSE` preserved verbatim).
   - Ships a Node >= 22.18 TypeScript engine (`bin/pxl.js`, `sha256:10b73fee6bf2a80718e6a5229c55c6562e22de95d891553db84d3e5210bfcd98`).
   - **Critical execution disclosure (`UPSTREAM.md` & `DOWNSTREAM.md`):** `.px.js` art files are trusted executable code evaluated in Node `vm` with host-realm access (`pal.constructor('return process')()`). Downstream patches added an explicit `--trust-art` CLI gate, disabled string/WASM code generation, added VM timeout/heap caps, and bound `pxl serve` to `127.0.0.1`, but `DOWNSTREAM.md` explicitly states Node `vm` is not an OS sandbox and `UPSTREAM.md` marks `pxl-pixel-art` as `Trust tier: experimental`.
4. **Bundled Audio Script (`skills/brag`):**
   - Still bundles `scripts/analyze_music_cues.py`, `pyproject.toml`, and `uv.lock` (vendored from `latent-spaces/brag@7c98a0830fd2810c93b1f9da7d9edef98ed6ef8a`, MIT) and documents `npx hyperframes beats` fallback.
5. **Workspace Independence & `script_execution`:**
   - Zero `~/.ai-workspace`, `studios/*.json`, or `brands/ulises.yaml` references inside `plugins/agent-toolkit-creative-studio/`.
   - Note that URL skill imports via `schemas/skill-import-manifest.schema.json` still enforce `script_execution: "denied"`; plugin-level installation must surface `pxl-pixel-art` and `brag` script execution explicitly in `permissions.executables` and `permissions.mutation_surface`.

---

## 3. `agent-toolkit-social-studio` (`plugins/agent-toolkit-social-studio`)

### Artifacts Inspected at `b0321b1560affc69886a3437c24b26bea67be570`
- `LICENSE` (repo root): **MIT**
- `plugins/agent-toolkit-social-studio/plugin.json`: `version: "1.51.1"`, `license: "MIT"`, **`stability: "experimental"`**
- `plugins/agent-toolkit-social-studio/mcp.json` (`sha256:a4c50af2f51cb18f231c3c2ea15fa3c92cc70615db598e3d0eaae3d96eba9365`)
- `plugins/agent-toolkit-social-studio/skills/*/SKILL.md` (6 skills)

### Verified Findings
- Plugin tree is **byte-identical** between `60d522b94fcf165f84a3efe220958a67d4d9f753` and `b0321b1560affc69886a3437c24b26bea67be570`.
- Zero scripts bundled inside `plugins/agent-toolkit-social-studio/` (`shell: false`).
- `skills/editorial-brand/SKILL.md` includes a documentation CLI example (`--brand ~/.ai-workspace/brands/ulises.yaml`) for the external `skills/social/social-studio/scripts/social_studio.py` tool; this is an example flag only and does not introduce runtime `~/.ai-workspace` coupling.
- All `xurl` network and credential findings remain as documented in [`docs/reviews/social-studio-xurl-audit.md`](social-studio-xurl-audit.md).

---

## 4. `agent-toolkit-craft` (`plugins/agent-toolkit-craft`)

### Artifacts Inspected at `b0321b1560affc69886a3437c24b26bea67be570`
- `LICENSE` (repo root): **MIT**
- `plugins/agent-toolkit-craft/plugin.json`, `.claude-plugin/plugin.json`, `.cursor-plugin/plugin.json`: `version: "1.51.1"`, `license: "MIT"`, `stability: "stable"`
- `skills/arena/SKILL.md` (first-party MIT)
- `skills/evals/SKILL.md` (first-party MIT, added in `#1879`)
- `skills/blast-radius/{SKILL.md,LICENSE,UPSTREAM.md}` (MIT, `cursor/plugins@60c641e4fad674784b30abcf9f8915dea39df38d`)
- `skills/deslop/{SKILL.md,LICENSE,UPSTREAM.md}` (MIT, `cursor/plugins@60c641e4fad674784b30abcf9f8915dea39df38d`)
- `skills/unslop/{SKILL.md,LICENSE,UPSTREAM.md}` (MIT, `cursor/plugins@2f87c854fe3e2fcda44ca86b46ede35aad3c46b7`)

### Verified Findings
1. **License Compliance:** All 5 skills declare and preserve **MIT** licenses verbatim.
2. **Zero Executable / Network Surface:** Zero `.py`/`.sh`/`.js`/`.ts` scripts, zero hooks, and zero MCP servers (`shell: false`, `network: false`).
3. **Zero Workspace Coupling:** Zero references to `~/.ai-workspace`, `studios/*.json`, or personal brand files.
4. **Recommendation:** Low-risk Markdown-only skill plugin ready for independent maintainer review (`review: pending-initial-review`).

---

## 5. Excluded Upstream Plugins & Issue `#21` Scope Verification

1. **`agent-toolkit-complete` (`plugins/agent-toolkit-complete`):** Excluded from `registry/registry.yaml`. At `b0321b15`, its `mcp.json` uses unpinned `npx -y @modelcontextprotocol/server-slack` and `npx -y @notionhq/notion-mcp-server`, omits `GITHUB_READ_ONLY=1` on `github`, bundles `~/.ai-workspace`-coupled skills (`workspace`, `workflow-client-bootstrap`), carries `stability: "experimental"`, and `#1890` retired `model_routing.v` from `ulises-jeremias/agent-toolkit`.
2. **`agent-toolkit-forge` (`plugins/agent-toolkit-forge`) & `agent-toolkit-agents` (`plugins/agent-toolkit-agents`):** Excluded because both bundle `workflow-client-bootstrap` / `client-workflow-bootstrap`, which explicitly target `~/.ai-workspace` packs and knowledge scaffolding.
3. **`hornero-greeter-greetd`:** Confirmed absent from both `ulises-jeremias/agent-toolkit` and `veasel-labs/agent-toolkit`. `hornero-greeter-greetd` is a native Linux `greetd` login greeter in `HorneroOS/greeter` (`GPL-3.0`, tag `pkg/hornero-greeter-greetd-v0.6.0`), not an agent plugin for this catalog.
