"""Regression tests for catalog correctness failures found in review:

1. sha/ref mismatch (pin must equal the resolved upstream commit)
2. unreviewed entries must never validate or publish as verified
3. revoked entries excluded from every generated manifest
4. permission surface flows from registry to the Veasel catalog verbatim
5. invalid registry structures fail validation

Run: python3 -m unittest discover -s tests -v
"""
import contextlib
import copy
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


validate = load("validate_registry")
generate = load("generate_manifests")

SHA_A = "a" * 40
SHA_B = "b" * 40


def entry(**overrides):
    base = {
        "id": "demo-plugin",
        "version": "1.0.0",
        "license": "MIT",
        "targets": ["claude-code", "cursor", "veasel"],
        "trust": "verified",
        "source": {"type": "github", "repo": "example/demo",
                   "ref": "v1.0.0", "sha": SHA_A},
        "permissions": {"shell": "false", "network": "false",
                        "mcp": "[]", "hooks": "[]",
                        "dangerous_permissions": "[]",
                        "executables": "[]", "mcp_images": "[]",
                        "credential_scopes": "[]", "mutation_surface": "[]",
                        "allowed_roots": "[]", "hook_commands": "[]"},
        "provenance": {"submitted_by": "alice", "reviewed_by": "bob",
                       "review": "approved", "reviewed_at": "2026-11-25",
                       "reviewed_source_sha": SHA_A,
                       "review_evidence": "https://github.com/example/registry/pull/42"},
    }
    base.update(overrides)
    return base


class PinResolutionTest(unittest.TestCase):
    def test_sha_ref_mismatch_fails(self):
        errors = validate.validate_entries(
            [entry()], resolved={"demo-plugin": SHA_B})
        self.assertTrue(any("resolved commit" in e for e in errors), errors)

    def test_sha_ref_match_passes(self):
        errors = validate.validate_entries(
            [entry()], resolved={"demo-plugin": SHA_A})
        self.assertEqual(errors, [])

    def test_mutable_ref_and_short_sha_fail(self):
        bad = entry(source={"type": "github", "repo": "example/demo",
                            "ref": "main", "sha": "abc123"})
        errors = validate.validate_entries([bad])
        self.assertTrue(any("40-char" in e for e in errors))
        self.assertTrue(any("immutable" in e for e in errors))

    def test_resolve_mode_fails_when_external_ref_cannot_be_resolved(self):
        with tempfile.TemporaryDirectory() as directory:
            stderr = io.StringIO()
            root = pathlib.Path(directory)
            (root / "registry").mkdir()
            (root / "registry" / "registry.yaml").write_text("plugins: []\n")
            with (
                patch.object(validate, "ROOT", root),
                patch.object(validate, "parse_registry", return_value=[entry()]),
                patch.object(validate, "resolve_upstream", return_value=None),
                patch.object(validate.sys, "argv", ["validate_registry.py", "--resolve"]),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertEqual(validate.main(), 1)
            self.assertIn("could not resolve upstream ref 'v1.0.0'", stderr.getvalue())


class ReviewGateTest(unittest.TestCase):
    def test_unreviewed_verified_fails_closed(self):
        pending = entry(provenance={"submitted_by": "alice",
                                    "reviewed_by": "null",
                                    "review": "pending-initial-review"})
        errors = validate.validate_entries([pending])
        self.assertTrue(any("requires provenance.review=approved" in e
                            for e in errors), errors)

    def test_unreviewed_entry_is_not_installable_or_listed(self):
        pending = entry(trust="community",
                        provenance={"submitted_by": "alice",
                                    "reviewed_by": "null",
                                    "review": "pending-initial-review"})
        self.assertEqual(validate.validate_entries([pending]), [])
        self.assertFalse(validate.is_installable(pending))
        self.assertEqual(generate.listed([pending]), [])
        catalog = generate.veasel_catalog([pending])
        self.assertEqual(len(catalog["plugins"]), 1)
        self.assertFalse(catalog["plugins"][0]["installable"])
        self.assertEqual(catalog["plugins"][0]["review"],
                         "pending-initial-review")
        self.assertEqual(catalog["plugins"][0]["provenance"],
                         pending["provenance"])

    def test_revoked_excluded_everywhere(self):
        revoked = entry(provenance={"submitted_by": "alice",
                                    "reviewed_by": "bob",
                                    "review": "revoked"})
        self.assertEqual(generate.listed([revoked]), [])
        self.assertEqual(generate.veasel_catalog([revoked])["plugins"], [])
        self.assertEqual(
            generate.marketplace([revoked], "claude-code")["plugins"], [])

    def test_approved_without_reviewer_fails(self):
        bad = entry(provenance={"submitted_by": "alice",
                                "reviewed_by": "null",
                                "review": "approved"})
        errors = validate.validate_entries([bad])
        self.assertTrue(any("reviewed_by" in e for e in errors))

    def test_approved_external_source_requires_exact_review_binding(self):
        approved = entry(provenance={
            "submitted_by": "alice", "reviewed_by": "bob",
            "review": "approved", "reviewed_at": "2026-11-25",
            "reviewed_source_sha": SHA_A,
            "review_evidence": "https://github.com/example/registry/pull/42",
        })
        self.assertEqual(validate.validate_entries([approved]), [])
        approved["source"]["sha"] = SHA_B
        errors = validate.validate_entries([approved])
        self.assertTrue(any("reviewed_source_sha" in e for e in errors), errors)

    def test_external_approval_without_public_evidence_fails(self):
        approved = entry()
        approved["provenance"].pop("review_evidence")
        errors = validate.validate_entries([approved])
        self.assertTrue(any("public GitHub PR/issue review evidence" in e
                            for e in errors), errors)

    def test_duplicate_provenance_key_fails_closed(self):
        text = """plugins:
  - id: demo-plugin
    provenance:
      reviewed_source_sha: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
      reviewed_source_sha: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
"""
        parsed = validate.parse_registry(text)
        errors = validate.validate_entries(parsed)
        self.assertTrue(any("duplicate provenance.reviewed_source_sha" in e
                            for e in errors), errors)

    def test_review_evidence_rejects_url_suffix(self):
        approved = entry()
        approved["provenance"]["review_evidence"] += "/unexpected"
        errors = validate.validate_entries([approved])
        self.assertTrue(any("public GitHub PR/issue review evidence" in e
                            for e in errors), errors)

    def test_owner_approved_first_party_entry_is_listed_transparently(self):
        approved = entry(
            id="veasel-essentials",
            trust="first-party",
            source={"type": "relative", "path": "plugins/veasel-essentials",
                    "ref": "main"},
            provenance={
                "submitted_by": "ulises-jeremias",
                "reviewed_by": "ulises-jeremias (owner-approved first-party exception; issue 10)",
                "review": "approved",
            },
        )

        self.assertEqual(validate.validate_entries([approved]), [])
        self.assertTrue(validate.is_installable(approved))
        self.assertEqual(
            generate.marketplace([approved], "claude-code")["plugins"][0]["source"],
            "./plugins/veasel-essentials",
        )


class PermissionFlowTest(unittest.TestCase):
    def test_permissions_flow_verbatim_to_veasel_catalog(self):
        e = entry()
        e["permissions"]["shell"] = "true"
        catalog = generate.veasel_catalog([e])
        self.assertEqual(catalog["plugins"][0]["permissions"]["shell"], "true")
        changed = copy.deepcopy(e)
        changed["permissions"]["network"] = "true"
        catalog2 = generate.veasel_catalog([changed])
        self.assertNotEqual(catalog["plugins"][0]["permissions"],
                            catalog2["plugins"][0]["permissions"])

    def test_review_provenance_flows_verbatim_to_veasel_catalog(self):
        e = entry()
        catalog = generate.veasel_catalog([e])
        self.assertEqual(catalog["plugins"][0]["provenance"],
                         e["provenance"])

    def test_missing_permission_declaration_fails(self):
        bad = entry()
        del bad["permissions"]["network"]
        errors = validate.validate_entries([bad])
        self.assertTrue(any("permissions.network" in e for e in errors))

    def test_mcp_requires_auditable_execution_and_mutation_surface(self):
        bad = entry()
        bad["permissions"].update({
            "network": "true",
            "mcp": "[github]",
            "executables": "[]",
            "mcp_images": "[]",
            "credential_scopes": "[]",
            "mutation_surface": "[]",
        })
        errors = validate.validate_entries([bad])
        self.assertTrue(any("executables audit field" in e for e in errors), errors)
        self.assertTrue(any("mcp_images audit field" in e for e in errors), errors)
        self.assertTrue(any("mutation_surface audit field" in e for e in errors), errors)
        self.assertTrue(any("credential_scopes audit field" in e for e in errors), errors)

    def test_kdenlive_requires_allowed_roots(self):
        bad = entry()
        bad["permissions"].update({
            "network": "true",
            "mcp": "[kdenlive]",
            "executables": "[uvx, kdenlive-mcp]",
            "mcp_images": "[git+https://example.invalid/kdenlive@sha]",
            "credential_scopes": "[none]",
            "mutation_surface": "[project files]",
        })
        errors = validate.validate_entries([bad])
        self.assertTrue(any("allowed_roots audit field" in e for e in errors), errors)

    def test_live_external_mcp_entries_record_audit_fields(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        for plugin_id in ("agent-toolkit-core", "agent-toolkit-creative-studio",
                          "agent-toolkit-social-studio"):
            plugin = next(e for e in entries if e["id"] == plugin_id)
            permissions = plugin["permissions"]
            for key in ("executables", "mcp_images", "credential_scopes", "mutation_surface"):
                self.assertTrue(permissions.get(key), f"{plugin_id}: missing {key}")
            if plugin_id.endswith("creative-studio"):
                self.assertIn("CREATIVE_PROJECT_ROOT", permissions["allowed_roots"])
                self.assertIn("pxl-pixel-art", permissions["executables"])
        core = next(e for e in entries if e["id"] == "agent-toolkit-core")
        digest = "ghcr.io/github/github-mcp-server@sha256:fbec75de11c255213fa08d80fb166abe73d851fff631c51c0079872967720699"
        self.assertEqual(core["permissions"]["mcp_images"].count(digest), 2)
        self.assertFalse(validate.is_installable(core))

    def test_personal_toolkit_plugin_pins_match_upstream_head_and_fail_closed(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        expected_ref = "v1.53.0"
        expected_sha = "77099d744edf9cbf74a068cbae72286c957d130b"
        expected_reviews = {
            "agent-toolkit-core": ("pending-update-review", "docs/reviews/v1.53.0-oss-growth-audit.md"),
            "agent-toolkit-creative-studio": ("pending-update-review", "docs/reviews/v1.53.0-oss-growth-audit.md"),
            "agent-toolkit-social-studio": ("pending-initial-review", "docs/reviews/v1.53.0-oss-growth-audit.md"),
            "agent-toolkit-craft": ("pending-initial-review", "docs/reviews/v1.53.0-oss-growth-audit.md"),
        }
        for plugin_id, (expected_review, expected_evidence) in expected_reviews.items():
            plugin = next(e for e in entries if e["id"] == plugin_id)
            self.assertEqual(plugin["source"]["repo"], "ulises-jeremias/agent-toolkit")
            self.assertEqual(plugin["source"]["ref"], expected_ref)
            self.assertEqual(plugin["source"]["sha"], expected_sha)
            self.assertEqual(plugin["version"], "1.53.0")
            self.assertEqual(plugin["provenance"]["review"], expected_review)
            self.assertIsNone(plugin["provenance"]["reviewed_by"])
            self.assertEqual(plugin["provenance"]["review_evidence"], expected_evidence)
            self.assertFalse(validate.is_installable(plugin))
        social = next(e for e in entries if e["id"] == "agent-toolkit-social-studio")
        self.assertEqual(social["permissions"]["shell"], "true")
        self.assertEqual(social["permissions"]["network"], "true")
        self.assertIn("buffer", social["permissions"]["mcp"])
        self.assertIn("https://mcp.buffer.com/mcp", social["permissions"]["mcp_images"])
        self.assertIn("social_studio.py", social["permissions"]["executables"])


class InvalidStructureTest(unittest.TestCase):
    def test_duplicate_ids_fail(self):
        errors = validate.validate_entries([entry(), entry()])
        self.assertTrue(any("duplicate" in e for e in errors))

    def test_bad_id_and_license_fail(self):
        bad = entry(id="Bad ID", license="not a license!!")
        errors = validate.validate_entries([bad])
        self.assertTrue(any("kebab-case" in e for e in errors))
        self.assertTrue(any("SPDX" in e for e in errors))

    def test_unknown_trust_and_review_fail(self):
        bad = entry(trust="trusted",
                    provenance={"submitted_by": "a", "reviewed_by": "b",
                                "review": "looks-fine"})
        errors = validate.validate_entries([bad])
        self.assertTrue(any("trust must be" in e for e in errors))
        self.assertTrue(any("provenance.review must be" in e for e in errors))


class LiveRegistryTest(unittest.TestCase):
    def test_live_registry_parses_with_review_state(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        self.assertTrue(entries)
        for e in entries:
            self.assertIn(e["provenance"].get("review"),
                          validate.REVIEW_STATES)
        self.assertEqual(validate.validate_entries(entries), [])


if __name__ == "__main__":
    unittest.main()


class BundledPluginTest(unittest.TestCase):
    def test_essentials_manifest_shape(self):
        manifest = json.loads(
            (ROOT / "plugins" / "veasel-essentials" / ".claude-plugin" / "plugin.json").read_text())
        for key in ("name", "version", "description", "license"):
            self.assertIn(key, manifest)
        self.assertEqual(manifest["name"], "veasel-essentials")
        skill = ROOT / "plugins" / "veasel-essentials" / "skills" / "output-handshake" / "SKILL.md"
        self.assertTrue(skill.is_file())

    def test_relative_source_must_not_declare_sha(self):
        relative = entry(
            id="bundled-demo", trust="first-party",
            source={"type": "relative", "path": "plugins/demo", "ref": "main",
                    "sha": "0" * 40},
            provenance={"submitted_by": "alice", "reviewed_by": "null",
                        "review": "pending-initial-review"})
        errors = validate.validate_entries([relative])
        self.assertTrue(any("must not declare a sha" in e for e in errors), errors)

    def test_all_zero_external_sha_fails(self):
        zero = entry(source={"type": "github", "repo": "example/demo",
                             "ref": "v1.0.0", "sha": "0" * 40})
        errors = validate.validate_entries([zero])
        self.assertTrue(any("40-char sha" in e for e in errors), errors)

    def test_owner_approved_bundled_plugin_is_installable(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        essentials = [e for e in entries if e["id"] == "veasel-essentials"]
        self.assertEqual(len(essentials), 1)
        self.assertTrue(validate.is_installable(essentials[0]))
        self.assertIn(essentials[0], generate.listed(entries))
        self.assertEqual(essentials[0]["trust"], "first-party")
        self.assertEqual(essentials[0]["provenance"]["review"], "approved")
        core = next(e for e in entries if e["id"] == "agent-toolkit-core")
        self.assertFalse(validate.is_installable(core))
        self.assertEqual(core["permissions"]["shell"], "true")
        self.assertEqual(core["permissions"]["network"], "true")

    def test_creative_studio_network_capability_is_disclosed_pending_review(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        creative = next(e for e in entries
                        if e["id"] == "agent-toolkit-creative-studio")
        self.assertEqual(creative["permissions"]["network"], "true")
        self.assertEqual(creative["provenance"]["review"], "pending-update-review")
        self.assertFalse(validate.is_installable(creative))

        catalog = generate.veasel_catalog(entries)
        generated = next(p for p in catalog["plugins"]
                         if p["id"] == "agent-toolkit-creative-studio")
        self.assertEqual(generated["permissions"]["network"], "true")
        self.assertFalse(generated["installable"])

    def test_craft_plugin_is_read_only_and_pending_review(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        craft = next(e for e in entries if e["id"] == "agent-toolkit-craft")
        self.assertEqual(craft["permissions"]["shell"], "false")
        self.assertEqual(craft["permissions"]["network"], "false")
        self.assertEqual(craft["permissions"]["mcp"], "[]")
        self.assertEqual(craft["permissions"]["hooks"], "[]")
        self.assertEqual(craft["provenance"]["review"], "pending-initial-review")
        self.assertFalse(validate.is_installable(craft))


class McpServerRegistryTest(unittest.TestCase):
    SAMPLE_SERVER_JSON = json.dumps({
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": "io.github.example/demo-mcp",
        "version": "1.2.3",
        "packages": [{"registryType": "pypi", "identifier": "demo-mcp", "version": "1.2.3"}],
    }).encode("utf-8")

    def _mcp_entry(self, **ref_overrides):
        import hashlib
        digest = "sha256:" + hashlib.sha256(self.SAMPLE_SERVER_JSON).hexdigest()
        ref = {
            "name": "io.github.example/demo-mcp",
            "version": "1.2.3",
            "server_json_url": f"https://raw.githubusercontent.com/example/demo-mcp/{SHA_A}/server.json",
            "server_json_sha256": digest,
            "registry_schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
            "package_digest": SHA_A,
        }
        ref.update(ref_overrides)
        e = entry(mcp_servers=[ref])
        e["permissions"].update({
            "network": "true",
            "mcp": "[demo]",
            "executables": "[uvx, demo-mcp]",
            "mcp_images": f"[git+https://github.com/example/demo-mcp@{SHA_A}]",
            "credential_scopes": "[none]",
            "mutation_surface": "[read-only]",
        })
        return e

    def test_valid_mcp_server_reference_and_digest_pass(self):
        e = self._mcp_entry()
        self.assertEqual(validate.validate_entries([e]), [])
        errors = validate.validate_entries(
            [e],
            resolved_mcp_servers={("demo-plugin", "io.github.example/demo-mcp"): self.SAMPLE_SERVER_JSON},
        )
        self.assertEqual(errors, [])

    def test_mcp_server_digest_mismatch_fails_closed(self):
        e = self._mcp_entry()
        tampered = self.SAMPLE_SERVER_JSON + b" "
        errors = validate.validate_entries(
            [e],
            resolved_mcp_servers={("demo-plugin", "io.github.example/demo-mcp"): tampered},
        )
        self.assertTrue(any("server_json_sha256 mismatch" in err for err in errors), errors)

    def test_mcp_server_content_mismatches_fail_closed(self):
        import hashlib
        bad_doc = json.dumps({
            "$schema": "https://static.modelcontextprotocol.io/schemas/2025-01-01/server.schema.json",
            "name": "io.github.other/wrong",
            "version": "9.9.9",
        }).encode("utf-8")
        digest = "sha256:" + hashlib.sha256(bad_doc).hexdigest()
        e = self._mcp_entry(server_json_sha256=digest)
        errors = validate.validate_entries(
            [e],
            resolved_mcp_servers={("demo-plugin", "io.github.example/demo-mcp"): bad_doc},
        )
        self.assertTrue(any("server.json name" in err for err in errors), errors)
        self.assertTrue(any("server.json version" in err for err in errors), errors)
        self.assertTrue(any("server.json $schema" in err for err in errors), errors)
        self.assertTrue(any("at least one package or remote" in err for err in errors), errors)

    def test_mcp_server_rejects_mutable_branch_url_and_template_version(self):
        e = self._mcp_entry(
            version="${VERSION}",
            server_json_url="https://raw.githubusercontent.com/example/demo-mcp/main/server.json",
            server_json_sha256="sha256:" + ("0" * 64),
            package_digest="0" * 40,
        )
        errors = validate.validate_entries([e])
        self.assertTrue(any("template placeholders" in err for err in errors), errors)
        self.assertTrue(any("40-char commit sha" in err for err in errors), errors)
        self.assertTrue(any("non-zero sha256" in err for err in errors), errors)
        self.assertTrue(any("package_digest" in err for err in errors), errors)

    def test_mcp_server_rejects_bad_name_http_url_and_empty_permissions_mcp(self):
        e = self._mcp_entry(
            name="not-reverse-dns",
            server_json_url="http://example.invalid/server.json",
        )
        e["permissions"]["mcp"] = "[]"
        errors = validate.validate_entries([e])
        self.assertTrue(any("reverse-DNS" in err for err in errors), errors)
        self.assertTrue(any("https://" in err for err in errors), errors)
        self.assertTrue(any("permissions.mcp is empty" in err for err in errors), errors)

    def test_duplicate_mcp_server_names_and_keys_fail_closed(self):
        text = f"""plugins:
  - id: demo-plugin
    mcp_servers:
      - name: io.github.example/demo-mcp
        version: 1.0.0
        version: 2.0.0
        server_json_url: https://raw.githubusercontent.com/example/demo-mcp/{SHA_A}/server.json
        server_json_sha256: sha256:{"a" * 64}
      - name: io.github.example/demo-mcp
        version: 1.0.0
        server_json_url: https://raw.githubusercontent.com/example/demo-mcp/{SHA_A}/server.json
        server_json_sha256: sha256:{"a" * 64}
"""
        parsed = validate.parse_registry(text)
        errors = validate.validate_entries(parsed)
        self.assertTrue(any("duplicate mcp_servers.version" in err for err in errors), errors)
        self.assertTrue(any("duplicate mcp_servers name" in err for err in errors), errors)

    def test_resolve_mode_fails_when_mcp_server_json_fetch_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            stderr = io.StringIO()
            root = pathlib.Path(directory)
            (root / "registry").mkdir()
            (root / "registry" / "registry.yaml").write_text("plugins: []\n")
            with (
                patch.object(validate, "ROOT", root),
                patch.object(validate, "parse_registry", return_value=[self._mcp_entry()]),
                patch.object(validate, "resolve_upstream", return_value=SHA_A),
                patch.object(validate, "fetch_mcp_server_json", return_value=None),
                patch.object(validate.sys, "argv", ["validate_registry.py", "--resolve"]),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertEqual(validate.main(), 1)
            self.assertIn("could not fetch server.json", stderr.getvalue())

    def test_live_creative_studio_exports_pinned_kdenlive_server_json(self):
        entries = validate.parse_registry(
            (ROOT / "registry" / "registry.yaml").read_text())
        catalog = generate.veasel_catalog(entries)
        creative = next(p for p in catalog["plugins"]
                        if p["id"] == "agent-toolkit-creative-studio")
        self.assertEqual(len(creative["mcp_servers"]), 1)
        ref = creative["mcp_servers"][0]
        self.assertEqual(ref["name"], "io.github.mhbxyz/kdenlive-mcp")
        self.assertEqual(
            ref["server_json_sha256"],
            "sha256:79f17414b9ec6f75318b798be7aba0da406e324e2c4442a89b44362e1de51aa6",
        )
