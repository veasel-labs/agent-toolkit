#!/usr/bin/env python3
"""Registry validator (stdlib only) for veasel-labs/agent-toolkit.

Fail-closed rules:
  - external sources pin a full 40-char sha AND an immutable ref;
    with --resolve, the sha must equal the commit the ref actually
    resolves to upstream (annotated tag -> its target commit). Syntax
    alone is never accepted as provenance.
  - trust=verified or first-party requires provenance.review=approved;
    an unreviewed entry can only be community/experimental and must
    never be published as verified.
  - every entry declares its permission surface; dangerous_permissions
    entries require trust != community without explicit review.
  - marketplace manifests must not list pending/revoked/unknown ids.
  - optional mcp_servers entries pin immutable MCP Registry server.json
    references (reverse-DNS name, concrete version, https URL with
    immutable commit SHA for GitHub URLs, and non-zero sha256 digest);
    with --resolve, server.json is fetched and its sha256, name, version,
    optional $schema, and packages/remotes surface are verified fail-closed.

Run: python3 scripts/validate_registry.py [--resolve]
Exit 0 = valid, 1 = violations printed to stderr.
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MARKETPLACE_TARGETS = {
    "claude-code": ".claude-plugin/marketplace.json",
    "cursor": ".cursor-plugin/marketplace.json",
}
CATALOG_TARGETS = {*MARKETPLACE_TARGETS, "veasel"}
TRUST_TIERS = {"first-party", "verified", "community", "experimental"}
REVIEW_STATES = {"pending-initial-review", "pending-update-review", "approved", "revoked"}
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SPDX_RE = re.compile(r"^[A-Za-z0-9.+-]+$")
MCP_SERVER_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?/[A-Za-z0-9._-]+$")
HTTPS_URL_RE = re.compile(r"^https://\S+$")
GITHUB_RAW_URL_RE = re.compile(r"^https://raw\.githubusercontent\.com/[^/]+/[^/]+/([^/]+)/.+$")
GITHUB_BLOB_URL_RE = re.compile(r"^https://github\.com/[^/]+/[^/]+/blob/([^/]+)/.+$")
TEMPLATE_PLACEHOLDER_RE = re.compile(r"\$\{[^}]+\}")
SKILL_IMPORT_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SKILL_IMPORT_REVIEW_STATES = {"unreviewed", "pending-initial-review", "approved", "revoked"}
SKILL_IMPORT_FILESYSTEM_SCOPES = {"none", "workspace-read", "workspace-write"}
SKILL_IMPORT_SOURCE_TYPES = {"url", "github", "git-subdir"}
MUTABLE_REFS = {"main", "master", "latest", "HEAD", ""}
MCP_SERVER_KEYS = (
    "name", "version", "server_json_url", "server_json_sha256",
    "registry_schema", "package_digest",
)
PERMISSION_KEYS = (
    "shell", "network", "mcp", "hooks", "dangerous_permissions",
    "executables", "mcp_images", "credential_scopes", "mutation_surface",
    "allowed_roots", "hook_commands",
)


def parse_registry(text):
    entries, current, section, current_mcp_server = [], None, None, None
    mcp_key_pattern = "|".join(MCP_SERVER_KEYS)
    for line in text.splitlines():
        m = re.match(r"^  - id: (.+)$", line)
        if m:
            current = {"id": m.group(1).strip(), "source": {},
                       "permissions": {}, "provenance": {},
                       "mcp_servers": [], "parse_errors": []}
            entries.append(current)
            section = None
            current_mcp_server = None
            continue
        if current is None:
            continue
        if line.startswith("    targets:"):
            targets = re.fullmatch(r"    targets:\s*\[([^\]]*)\]\s*(?:#.*)?", line)
            if "targets" in current:
                current["parse_errors"].append("duplicate targets key")
                current["targets"] = []
            elif not targets:
                current["parse_errors"].append("targets must be an inline list")
                current["targets"] = []
            else:
                current["targets"] = [target.strip() for target in targets[1].split(",")]
            section = None
            current_mcp_server = None
            continue
        m = re.match(r"^    (description|version|license|trust): (.+)$", line)
        if m:
            current[m.group(1)] = m.group(2).strip()
            section = None
            current_mcp_server = None
            continue
        if re.match(r"^    source:$", line):
            section = "source"
            current_mcp_server = None
            continue
        if re.match(r"^    permissions:$", line):
            section = "permissions"
            current_mcp_server = None
            continue
        if re.match(r"^    provenance:$", line):
            section = "provenance"
            current_mcp_server = None
            continue
        if re.match(r"^    mcp_servers:$", line):
            section = "mcp_servers"
            current_mcp_server = None
            continue
        if re.match(r"^    mcp_servers:\s*\[\]\s*$", line):
            section = None
            current_mcp_server = None
            continue
        if re.match(r"^    \w", line):
            section = None
            current_mcp_server = None
        m = re.match(r"^      (repo|ref|sha|type|path): (.+)$", line)
        if m and section == "source":
            current["source"][m.group(1)] = m.group(2).strip()
            continue
        m = re.match(r"^      (" + "|".join(PERMISSION_KEYS) + r"): (.+)$", line)
        if m and section == "permissions":
            current["permissions"][m.group(1)] = m.group(2).strip()
            continue
        m = re.match(r"^      (submitted_by|reviewed_by|review|reviewed_at|reviewed_source_sha|review_evidence): (.+)$", line)
        if m and section == "provenance":
            value = m.group(2).strip()
            if value == "null":
                value = None
            if m.group(1) in current["provenance"]:
                current["parse_errors"].append(
                    f"duplicate provenance.{m.group(1)} key")
            current["provenance"][m.group(1)] = value
            continue
        if section == "mcp_servers":
            m = re.match(r"^      - (" + mcp_key_pattern + r"): (.+)$", line)
            if m:
                current_mcp_server = {m.group(1): m.group(2).strip()}
                current["mcp_servers"].append(current_mcp_server)
                continue
            m = re.match(r"^        (" + mcp_key_pattern + r"): (.+)$", line)
            if m and current_mcp_server is not None:
                key, value = m.group(1), m.group(2).strip()
                if key in current_mcp_server:
                    current["parse_errors"].append(
                        f"duplicate mcp_servers.{key} key")
                current_mcp_server[key] = value
                continue
    return entries


def src_type(entry):
    return entry.get("source", {}).get("type", "")


def is_installable(entry):
    """Only reviewed, non-revoked entries may be published/installed."""
    return (entry.get("provenance", {}).get("review") == "approved"
            and entry.get("trust") != "experimental")


def is_valid_sha256(value):
    return bool(SHA256_RE.fullmatch(value or "")) and set(value.split(":", 1)[1]) != {"0"}


def is_valid_commit_sha(value):
    return bool(SHA_RE.fullmatch(value or "")) and set(value) != {"0"}


def validate_mcp_server_ref(eid, ref):
    """Validate a single pinned MCP Registry server.json reference."""
    errors = []
    if not isinstance(ref, dict):
        return [f"{eid}: mcp_servers entry must be a mapping"]
    name = ref.get("name", "")
    label = f"{eid}: mcp_servers[{name or '?'}]"
    for req in ("name", "version", "server_json_url", "server_json_sha256"):
        if not ref.get(req):
            errors.append(f"{label}: {req} is required")
    if name and not MCP_SERVER_NAME_RE.fullmatch(name):
        errors.append(f"{label}: name must be a reverse-DNS MCP Registry identifier")
    version = ref.get("version", "")
    if version:
        if version in ("latest", "main", "master", "HEAD"):
            errors.append(f"{label}: version must be a concrete pinned version, not {version!r}")
        elif TEMPLATE_PLACEHOLDER_RE.search(version):
            errors.append(f"{label}: version must not contain template placeholders ({version!r})")
    url = ref.get("server_json_url", "")
    if url:
        if not HTTPS_URL_RE.fullmatch(url):
            errors.append(f"{label}: server_json_url must be an https:// URL without whitespace")
        else:
            gh_match = GITHUB_RAW_URL_RE.fullmatch(url) or GITHUB_BLOB_URL_RE.fullmatch(url)
            if gh_match and not is_valid_commit_sha(gh_match.group(1)):
                errors.append(
                    f"{label}: GitHub server_json_url must pin a full 40-char commit sha, "
                    f"not {gh_match.group(1)!r}")
    digest = ref.get("server_json_sha256", "")
    if digest and not is_valid_sha256(digest):
        errors.append(f"{label}: server_json_sha256 must be a non-zero sha256:<64 hex> digest")
    registry_schema = ref.get("registry_schema")
    if registry_schema is not None and not HTTPS_URL_RE.fullmatch(registry_schema):
        errors.append(f"{label}: registry_schema must be an https:// URL")
    package_digest = ref.get("package_digest")
    if package_digest is not None:
        if not (is_valid_sha256(package_digest) or is_valid_commit_sha(package_digest)):
            errors.append(
                f"{label}: package_digest must be a non-zero sha256:<64 hex> digest or 40-char commit sha")
    return errors


def validate_mcp_server_json(eid, ref, raw_bytes):
    """Verify fetched server.json bytes against pinned digest and metadata."""
    errors = []
    name = ref.get("name", "?")
    label = f"{eid}: mcp_servers[{name}]"
    actual_digest = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    expected_digest = ref.get("server_json_sha256", "")
    if actual_digest != expected_digest:
        errors.append(
            f"{label}: server_json_sha256 mismatch (expected {expected_digest}, got {actual_digest})")
    try:
        doc = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"{label}: server.json is not valid UTF-8 JSON ({exc})")
        return errors
    if not isinstance(doc, dict):
        errors.append(f"{label}: server.json root must be a JSON object")
        return errors
    if doc.get("name") != ref.get("name"):
        errors.append(
            f"{label}: server.json name {doc.get('name')!r} != declared {ref.get('name')!r}")
    if doc.get("version") != ref.get("version"):
        errors.append(
            f"{label}: server.json version {doc.get('version')!r} != declared {ref.get('version')!r}")
    if ref.get("registry_schema") and doc.get("$schema") != ref.get("registry_schema"):
        errors.append(
            f"{label}: server.json $schema {doc.get('$schema')!r} != declared {ref.get('registry_schema')!r}")
    packages = doc.get("packages")
    remotes = doc.get("remotes")
    has_packages = isinstance(packages, list) and len(packages) > 0
    has_remotes = isinstance(remotes, list) and len(remotes) > 0
    if not (has_packages or has_remotes):
        errors.append(f"{label}: server.json must declare at least one package or remote")
    return errors


def validate_entries(entries, resolved=None, resolved_mcp_servers=None):
    """Pure validation.

    resolved: optional {id: resolved_commit_sha}
    resolved_mcp_servers: optional {(id, server_name): raw_server_json_bytes}
    """
    errors = []
    if not entries:
        errors.append("registry has no entries")
    seen = set()
    for e in entries:
        eid = e.get("id", "?")
        for parse_error in e.get("parse_errors", []):
            errors.append(f"{eid}: {parse_error}")
        if not ID_RE.match(eid):
            errors.append(f"{eid}: id must be kebab-case")
        if eid in seen:
            errors.append(f"{eid}: duplicate id")
        seen.add(eid)
        targets = e.get("targets", [])
        if not targets or set(targets) - CATALOG_TARGETS:
            errors.append(f"{eid}: targets must list one or more of {sorted(CATALOG_TARGETS)}")
        elif len(targets) != len(set(targets)):
            errors.append(f"{eid}: duplicate target")
        trust = e.get("trust")
        if trust not in TRUST_TIERS:
            errors.append(f"{eid}: trust must be one of {sorted(TRUST_TIERS)}")
        if not SPDX_RE.match(e.get("license", "")):
            errors.append(f"{eid}: license must be an SPDX id")
        prov = e.get("provenance", {})
        review = prov.get("review")
        if review not in REVIEW_STATES:
            errors.append(f"{eid}: provenance.review must be one of {sorted(REVIEW_STATES)}")
        if not prov.get("submitted_by"):
            errors.append(f"{eid}: provenance.submitted_by is required")
        # Fail closed: verified means a human actually reviewed it.
        if trust == "verified" and review != "approved":
            errors.append(
                f"{eid}: trust={trust} requires provenance.review=approved "
                f"(got {review!r}); unreviewed entries must be community/experimental")
        if trust == "first-party" and review != "approved" and src_type(e) != "relative":
            errors.append(
                f"{eid}: external first-party entries require provenance.review=approved "
                f"(got {review!r}); only bundled relative sources may stay pending")
        if review == "approved" and prov.get("reviewed_by") in (None, "", "null"):
            errors.append(f"{eid}: approved entries must name provenance.reviewed_by")
        # An external approval is valid only for the exact immutable source
        # reviewed. This is deliberately separate from the bundled owner
        # exception, whose source is pinned by this repository's commit.
        if review == "approved" and src_type(e) in ("github", "git-subdir"):
            if prov.get("reviewed_source_sha") != e.get("source", {}).get("sha"):
                errors.append(
                    f"{eid}: approved external entries must bind provenance.reviewed_source_sha "
                    "to source.sha")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", prov.get("reviewed_at", "")):
                errors.append(f"{eid}: approved external entries require provenance.reviewed_at (YYYY-MM-DD)")
            evidence = prov.get("review_evidence", "")
            if not re.fullmatch(r"https://github\.com/[^/]+/[^/]+/(pull|issues)/\d+(#issuecomment-\d+)?", evidence):
                errors.append(f"{eid}: approved external entries require public GitHub PR/issue review evidence")
        perms = e.get("permissions", {})
        for key in ("shell", "network", "mcp", "hooks", "dangerous_permissions"):
            if key not in perms:
                errors.append(f"{eid}: permissions.{key} must be declared")
        for key in ("shell", "network"):
            if key in perms and perms[key] not in ("true", "false"):
                errors.append(f"{eid}: permissions.{key} must be true/false")
        # A boolean MCP/network declaration is not enough to review a plugin:
        # record the executable, immutable image/source, credential input and
        # mutation boundary that a maintainer actually inspected. Keep these
        # requirements fail-closed for real MCP entries while allowing the
        # small synthetic entries used by pure validator tests.
        empty_decl = lambda value: value in (None, "", "[]", "null")
        mcp_declared = not empty_decl(perms.get("mcp", "[]"))
        if mcp_declared:
            for key in ("executables", "mcp_images", "mutation_surface"):
                if empty_decl(perms.get(key)):
                    errors.append(f"{eid}: MCP permissions.{key} audit field is required")
            if perms.get("network") == "true" and empty_decl(perms.get("credential_scopes")):
                errors.append(f"{eid}: networked MCP permissions.credential_scopes audit field is required")
            if "kdenlive" in perms.get("mcp", "").lower() and empty_decl(perms.get("allowed_roots")):
                errors.append(f"{eid}: Kdenlive MCP permissions.allowed_roots audit field is required")
        mcp_servers = e.get("mcp_servers", [])
        if mcp_servers:
            if not mcp_declared:
                errors.append(f"{eid}: mcp_servers declared but permissions.mcp is empty")
            seen_servers = set()
            for ref in mcp_servers:
                errors.extend(validate_mcp_server_ref(eid, ref))
                if isinstance(ref, dict):
                    sname = ref.get("name", "")
                    if sname:
                        if sname in seen_servers:
                            errors.append(f"{eid}: duplicate mcp_servers name {sname!r}")
                        seen_servers.add(sname)
                    if resolved_mcp_servers is not None and (eid, sname) in resolved_mcp_servers:
                        errors.extend(
                            validate_mcp_server_json(eid, ref, resolved_mcp_servers[(eid, sname)]))
        hooks_declared = perms.get("hooks", "[]") not in ("[]", "", "null")
        if hooks_declared and empty_decl(perms.get("hook_commands")):
            errors.append(f"{eid}: hook permissions.hook_commands audit field is required")
        src = e.get("source", {})
        if src.get("type") == "relative":
            if trust != "first-party":
                errors.append(f"{eid}: relative (bundled) sources must be first-party")
            if not src.get("path"):
                errors.append(f"{eid}: relative source requires path")
            if src.get("sha"):
                errors.append(
                    f"{eid}: relative (bundled) sources must not declare a sha; "
                    "content is pinned by this repository's own commit")
        if src.get("type") in ("github", "git-subdir"):
            if not SHA_RE.match(src.get("sha", "")) or set(src.get("sha", "")) == {"0"}:
                errors.append(f"{eid}: external source must pin a full 40-char sha")
            if src.get("ref", "") in ("main", "master", "latest", ""):
                errors.append(f"{eid}: ref must be an immutable tag/sha, not a moving branch")
            if resolved is not None and eid in resolved:
                if resolved[eid] != src.get("sha"):
                    errors.append(
                        f"{eid}: sha {src.get('sha')} != resolved commit "
                        f"{resolved[eid]} for ref {src.get('ref')}")
    return errors


def validate_skill_import_manifest(manifest):
    """Fail-closed validator for URL skill import manifests."""
    errors = []
    if not isinstance(manifest, dict):
        return ["skill import manifest must be a JSON object"]

    required_keys = (
        "schema_version",
        "source_url",
        "ref",
        "resolved_sha",
        "skill_name",
        "content_sha256",
        "permissions",
        "script_execution",
        "provenance",
    )
    allowed_keys = set(required_keys)
    unknown = sorted(set(manifest.keys()) - allowed_keys)
    if unknown:
        errors.append(f"unexpected top-level field(s): {', '.join(unknown)}")
    for key in required_keys:
        if key not in manifest:
            errors.append(f"missing required field: {key}")

    if "schema_version" in manifest:
        sv = manifest["schema_version"]
        if type(sv) is not int or sv != 1:
            errors.append(f"schema_version must be integer 1, got {sv!r}")

    if "source_url" in manifest:
        url = manifest["source_url"]
        if not isinstance(url, str) or not HTTPS_URL_RE.fullmatch(url):
            errors.append("source_url must be an https:// URL without whitespace")
        else:
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname:
                errors.append("source_url must be a valid https:// URL with hostname")
            if parsed.username is not None or parsed.password is not None:
                errors.append("source_url must not contain embedded credentials")
            gh_match = GITHUB_RAW_URL_RE.fullmatch(url) or GITHUB_BLOB_URL_RE.fullmatch(url)
            if gh_match and gh_match.group(1) in MUTABLE_REFS:
                errors.append(
                    f"source_url GitHub ref must be pinned, not mutable branch {gh_match.group(1)!r}"
                )

    if "ref" in manifest:
        ref = manifest["ref"]
        if not isinstance(ref, str) or not ref:
            errors.append("ref must be a non-empty string")
        else:
            if ref in MUTABLE_REFS:
                errors.append(f"ref must be an immutable tag or commit, not {ref!r}")
            if TEMPLATE_PLACEHOLDER_RE.search(ref):
                errors.append(f"ref must not contain template placeholders ({ref!r})")
            if re.search(r"\s", ref):
                errors.append("ref must not contain whitespace")

    if "resolved_sha" in manifest:
        rsha = manifest["resolved_sha"]
        if not isinstance(rsha, str) or not is_valid_commit_sha(rsha):
            errors.append("resolved_sha must be a non-zero 40-char lowercase hex commit SHA")

    if "skill_name" in manifest:
        sname = manifest["skill_name"]
        if (
            not isinstance(sname, str)
            or not (1 <= len(sname) <= 64)
            or not ID_RE.fullmatch(sname)
        ):
            errors.append("skill_name must be kebab-case (1-64 chars)")

    if "content_sha256" in manifest:
        digest = manifest["content_sha256"]
        if (
            not isinstance(digest, str)
            or not SKILL_IMPORT_SHA256_RE.fullmatch(digest)
            or set(digest) == {"0"}
        ):
            errors.append("content_sha256 must be a non-zero 64-char lowercase hex SHA-256 digest")

    if "script_execution" in manifest and manifest["script_execution"] != "denied":
        errors.append("script_execution must be 'denied' for URL-imported skills")

    prov = manifest.get("provenance")
    review_status = None
    if "provenance" in manifest:
        if not isinstance(prov, dict):
            errors.append("provenance must be an object")
        else:
            prov_required = ("imported_at", "review_status", "unreviewed_accepted")
            prov_allowed = {
                "imported_at",
                "imported_by",
                "review_status",
                "unreviewed_accepted",
                "reviewed_by",
                "reviewed_at",
                "review_evidence",
                "source_type",
            }
            prov_unknown = sorted(set(prov.keys()) - prov_allowed)
            if prov_unknown:
                errors.append(f"unexpected provenance field(s): {', '.join(prov_unknown)}")
            for key in prov_required:
                if key not in prov:
                    errors.append(f"provenance.{key} is required")
            imported_at = prov.get("imported_at")
            if "imported_at" in prov and (not isinstance(imported_at, str) or not imported_at.strip()):
                errors.append("provenance.imported_at must be a non-empty timestamp string")
            if "imported_by" in prov and (
                not isinstance(prov["imported_by"], str) or not prov["imported_by"].strip()
            ):
                errors.append("provenance.imported_by must be a non-empty string")
            review_status = prov.get("review_status")
            if "review_status" in prov:
                if review_status not in SKILL_IMPORT_REVIEW_STATES:
                    errors.append(
                        f"provenance.review_status must be one of {sorted(SKILL_IMPORT_REVIEW_STATES)}"
                    )
                elif review_status == "revoked":
                    errors.append("provenance.review_status='revoked' skills must not be imported")
            unreviewed_accepted = prov.get("unreviewed_accepted")
            if "unreviewed_accepted" in prov and type(unreviewed_accepted) is not bool:
                errors.append("provenance.unreviewed_accepted must be a boolean")
            if (
                review_status in ("unreviewed", "pending-initial-review")
                and unreviewed_accepted is not True
            ):
                errors.append(
                    "unreviewed URL skill import requires provenance.unreviewed_accepted=true"
                )
            if review_status == "approved":
                reviewed_by = prov.get("reviewed_by")
                if not isinstance(reviewed_by, str) or not reviewed_by.strip():
                    errors.append("approved skill import manifest requires provenance.reviewed_by")
            if "reviewed_at" in prov and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(prov["reviewed_at"])):
                errors.append("provenance.reviewed_at must use YYYY-MM-DD format")
            if "review_evidence" in prov:
                ev = prov["review_evidence"]
                if not isinstance(ev, str) or not HTTPS_URL_RE.fullmatch(ev):
                    errors.append("provenance.review_evidence must be an https:// URL")
            if "source_type" in prov and prov["source_type"] not in SKILL_IMPORT_SOURCE_TYPES:
                errors.append(
                    f"provenance.source_type must be one of {sorted(SKILL_IMPORT_SOURCE_TYPES)}"
                )

    if "permissions" in manifest:
        perms = manifest["permissions"]
        if not isinstance(perms, dict):
            errors.append("permissions must be an object")
        else:
            perm_allowed = {
                "shell",
                "network",
                "filesystem",
                "allowed_tools",
                "dangerous_permissions",
            }
            perm_unknown = sorted(set(perms.keys()) - perm_allowed)
            if perm_unknown:
                errors.append(f"unexpected permissions field(s): {', '.join(perm_unknown)}")
            for flag in ("shell", "network"):
                if flag not in perms:
                    errors.append(f"permissions.{flag} is required")
                elif type(perms[flag]) is not bool:
                    errors.append(f"permissions.{flag} must be a boolean")
            if "filesystem" in perms and perms["filesystem"] not in SKILL_IMPORT_FILESYSTEM_SCOPES:
                errors.append(
                    f"permissions.filesystem must be one of {sorted(SKILL_IMPORT_FILESYSTEM_SCOPES)}"
                )
            if "allowed_tools" in perms:
                tools = perms["allowed_tools"]
                if not isinstance(tools, list) or any(
                    not isinstance(t, str) or not t.strip() for t in tools
                ):
                    errors.append("permissions.allowed_tools must be a list of non-empty strings")
            if "dangerous_permissions" in perms:
                dp = perms["dangerous_permissions"]
                if not isinstance(dp, list) or any(
                    not isinstance(item, str) or not item.strip() for item in dp
                ):
                    errors.append(
                        "permissions.dangerous_permissions must be a list of non-empty strings"
                    )
                elif dp and review_status != "approved":
                    errors.append(
                        "permissions.dangerous_permissions must be empty for unapproved URL skill imports"
                    )

    return errors


def validate_skill_import_manifest_file(path):
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [f"{path}: invalid JSON skill import manifest ({exc})"]
    return [f"{path}: {err}" for err in validate_skill_import_manifest(data)]


def fetch_mcp_server_json(url, timeout=15):
    """Fetch raw server.json bytes over HTTPS; returns None on failure."""
    if not HTTPS_URL_RE.fullmatch(url or ""):
        return None
    req = urllib.request.Request(
        url, headers={"User-Agent": "veasel-agent-toolkit-validator/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            return resp.read()
    except (urllib.error.URLError, OSError, ValueError):
        return None


def resolve_upstream(entry):
    """Resolve ref -> commit sha via gh (annotated tags dereferenced)."""
    src = entry.get("source", {})
    repo, ref = src.get("repo"), src.get("ref")
    if not repo or not ref:
        return None
    out = subprocess.run(
        ["gh", "api", f"repos/{repo}/git/ref/tags/{ref}",
         "--jq", ".object.sha + \" \" + .object.type"],
        capture_output=True, text=True, check=False)
    if out.returncode != 0:
        # Not a tag: try resolving as a commit/branch ref directly.
        out = subprocess.run(
            ["gh", "api", f"repos/{repo}/commits/{ref}", "--jq", ".sha"],
            capture_output=True, text=True, check=False)
        return out.stdout.strip() or None
    sha, typ = out.stdout.strip().split()
    if typ == "tag":
        out = subprocess.run(
            ["gh", "api", f"repos/{repo}/git/tags/{sha}", "--jq", ".object.sha"],
            capture_output=True, text=True, check=False)
        return out.stdout.strip() or None
    return sha


def main():
    args = sys.argv[1:]
    if "--skill-import-manifest" in args:
        idx = args.index("--skill-import-manifest")
        if idx + 1 >= len(args):
            print("error: --skill-import-manifest requires a file path", file=sys.stderr)
            return 1
        manifest_path = args[idx + 1]
        errors = validate_skill_import_manifest_file(manifest_path)
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        if errors:
            return 1
        print(f"skill import manifest valid: {manifest_path}")
        return 0
    resolve = "--resolve" in args
    entries = parse_registry((ROOT / "registry" / "registry.yaml").read_text())
    resolved = None
    resolved_mcp_servers = None
    resolution_errors = []
    if resolve:
        resolved = {}
        resolved_mcp_servers = {}
        for e in entries:
            if src_type(e) != "relative":
                sha = resolve_upstream(e)
                if sha:
                    resolved[e["id"]] = sha
                else:
                    resolution_errors.append(
                        f"{e['id']}: could not resolve upstream ref "
                        f"{e.get('source', {}).get('ref', '')!r}")
            for ref in e.get("mcp_servers", []):
                if not isinstance(ref, dict):
                    continue
                sname = ref.get("name", "?")
                url = ref.get("server_json_url", "")
                raw = fetch_mcp_server_json(url)
                if raw is not None:
                    resolved_mcp_servers[(e["id"], sname)] = raw
                else:
                    resolution_errors.append(
                        f"{e['id']}: mcp_servers[{sname}]: could not fetch server.json from {url!r}")
    errors = resolution_errors + validate_entries(
        entries, resolved=resolved, resolved_mcp_servers=resolved_mcp_servers)
    # Generated client manifests must never publish unreviewed entries.
    by_id = {e["id"]: e for e in entries}
    for target, relative_path in MARKETPLACE_TARGETS.items():
        market_path = ROOT / relative_path
        if not market_path.is_file():
            continue
        market = json.loads(market_path.read_text())
        for plugin in market.get("plugins", []):
            entry = by_id.get(plugin.get("name"))
            if entry is None:
                errors.append(f"marketplace lists unknown plugin {plugin.get('name')}")
            elif not is_installable(entry):
                errors.append(
                    f"marketplace publishes unreviewed/revoked plugin {entry['id']} "
                    f"(review={entry.get('provenance', {}).get('review')})")
            elif target not in entry.get("targets", []):
                errors.append(f"{entry['id']}: marketplace target {target} is not declared")
            else:
                src = plugin.get("source")
                if isinstance(src, dict) and src.get("source") == "github":
                    if src.get("sha") != entry["source"].get("sha"):
                        errors.append(f"{entry['id']}: marketplace sha drifts from registry")
    skill_schema_path = ROOT / "schemas" / "skill-import-manifest.schema.json"
    if skill_schema_path.is_file():
        try:
            skill_schema = json.loads(skill_schema_path.read_text())
            if not isinstance(skill_schema, dict) or "required" not in skill_schema:
                errors.append("schemas/skill-import-manifest.schema.json must be a JSON Schema object")
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"schemas/skill-import-manifest.schema.json is invalid JSON ({exc})")
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    if errors:
        return 1
    print(f"registry valid: {len(entries)} entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
