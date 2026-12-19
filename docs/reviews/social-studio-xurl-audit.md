# Security & Provenance Dossier: `agent-toolkit-social-studio` & `xurl` MCP

- **Status:** `pending-initial-review` (submitted for official Veasel marketplace triage)
- **Registry Entry:** `agent-toolkit-social-studio` (`version: 1.51.1`)
- **Upstream Source:** `ulises-jeremias/agent-toolkit` @ `b0321b1560affc69886a3437c24b26bea67be570` (plugin contents byte-identical to `60d522b94fcf165f84a3efe220958a67d4d9f753`, `plugins/agent-toolkit-social-studio`)
- **Submitted by:** `ulises-jeremias`
- **Date:** `2026-12-16` (re-verified at `b0321b15` on `2026-12-19`)

## 1. Included Surface (`plugins/agent-toolkit-social-studio`)

- **Agent:** `community-manager` (`kind: specialist`)
- **Skills (`6`):**
  - `social/social-studio` (Social Studio orchestrator + `scripts/social_studio.py` lint/allowlist/cost/YouTube quota/feedback sanitizer/revision-hash CLI)
  - `social/x-integration` (`xurl` OAuth 2.0 PKCE / Pay-Per-Use credits / Draft-Only fallback contract)
  - `social/youtube-publishing` (YouTube Data API v3 resumable upload checkpoints, 10,000 units/day quota / 1,600-unit upload estimate, unverified-OAuth `private` diagnostic, TOCTOU revision hash, Draft-Only fallback)
  - `social/editorial-brand` (zero em-dash `U+2014`/`--`, zero AI hype, claim-to-artifact grounding; CLI example in `SKILL.md` references `--brand ~/.ai-workspace/brands/ulises.yaml` as documentation only, with zero scripts bundled in the plugin)
  - `social/campaign-ops` (Review Inbox approval gates, thread planning, no autonomous replies)
  - `social/growth-analytics` (engagement metrics, ROI/cost-per-impression tracking)
- **Declared MCP Server (`mcp.json` / `mcp/registry/x.yaml`):** `x` (`xurl`)

## 2. `xdevplatform/xurl` MCP Provenance & Surface

- **Upstream Repository:** `https://github.com/xdevplatform/xurl`
- **Verified Upstream Commit SHA (`git ls-remote HEAD`):** `fd307f8effa803f8f9963faffadd552402847908`
- **Upstream `server.json`:** Not published upstream (`xdevplatform/xurl` has no `server.json` at commit `fd307f8effa803f8f9963faffadd552402847908`); `mcp_servers` metadata is therefore omitted in `registry/registry.yaml` rather than fabricated.
- **Pinned Template Digest (`ulises-jeremias/agent-toolkit`):**
  - `mcp/templates/x/config.template.json`: `sha256:a6004b441761b76c757a41664726360e619d0aaa8522ab8426b141f419854aba`
- **Executables & Network:** Requires local `xurl` binary on `$PATH` (`xurl mcp`). Connects outbound over HTTPS to `https://api.x.com/mcp`. No shell execution (`shell: false`), no hook commands (`hooks: []`).
- **Credential Scopes:** `CLIENT_ID`, `CLIENT_SECRET` via environment variables; OAuth 2.0 PKCE user tokens stored locally in `~/.xurl/auth.yml` or OS keychain. Consumer X Premium/Plus subscriptions do not cover X API Pay-Per-Use credits.
- **Safety Invariants & Controls:**
  - **Draft-Only Offline Mode:** Content drafting, editorial linting (`social_studio.py lint-copy`), source allowlist filtering (`social_studio.py filter-sources`), and cost estimation (`social_studio.py estimate-x-cost`) run locally without X credentials or API credits.
  - **Review Inbox Gate:** All external publishing/replying requires explicit human approval. `auto_reply_enabled` is `false` by default.
  - **Prompt Injection Defense:** External mentions/replies are wrapped in `<untrusted-social-input>` boundaries (`social_studio.py wrap-untrusted`) with `<`/`>` and control-character escaping.
  - **Public-Source Allowlist:** `filter-sources` operates fail-closed against `public_source_allowlist` and `blocked_patterns` so private repositories, internal hosts, and customer records never leak into social drafts.

## 3. Creative Studio `${CREATIVE_PROJECT_ROOT}` Alignment Note

For `agent-toolkit-creative-studio` (`kdenlive-mcp`), `registry/registry.yaml` previously noted that literal `${CREATIVE_PROJECT_ROOT}` interpolation required client verification. Veasel's MCP loader (`configured_mcp.v`) resolves `${VAR}` environment interpolation for configured MCP servers and falls back cleanly alongside `kdenlive-mcp`'s `policy.py` XDG Videos (`~/Videos`) default when `CREATIVE_PROJECT_ROOT` is unset.
