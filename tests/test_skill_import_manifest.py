"""Stdlib-only unit tests for URL skill import manifest schema and validator."""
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


def load_validator():
    spec = importlib.util.spec_from_file_location(
        "validate_registry", ROOT / "scripts" / "validate_registry.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


validate = load_validator()

VALID_COMMIT_SHA = "907fe81e08bd86d396c7410597ebf41939836d40"
VALID_CONTENT_SHA256 = "a" * 64


def valid_manifest(**overrides):
    base = {
        "schema_version": 1,
        "source_url": "https://github.com/veasel-labs/agent-toolkit",
        "ref": "v1.51.1",
        "resolved_sha": VALID_COMMIT_SHA,
        "skill_name": "output-handshake",
        "content_sha256": VALID_CONTENT_SHA256,
        "permissions": {
            "shell": False,
            "network": False,
            "filesystem": "workspace-read",
            "allowed_tools": ["read_file"],
            "dangerous_permissions": [],
        },
        "script_execution": "denied",
        "provenance": {
            "imported_at": "2026-12-19T06:00:00Z",
            "imported_by": "local-operator",
            "review_status": "unreviewed",
            "unreviewed_accepted": True,
            "source_type": "url",
        },
    }
    base.update(overrides)
    return base


class SkillImportManifestSchemaTest(unittest.TestCase):
    def test_schema_file_exists_and_declares_strict_contract(self):
        schema_path = ROOT / "schemas" / "skill-import-manifest.schema.json"
        self.assertTrue(schema_path.is_file())
        schema = json.loads(schema_path.read_text())
        self.assertEqual(
            schema["$schema"], "https://json-schema.org/draft/2020-12/schema"
        )
        self.assertFalse(schema["additionalProperties"])
        for field in (
            "schema_version",
            "source_url",
            "ref",
            "resolved_sha",
            "skill_name",
            "content_sha256",
            "permissions",
            "script_execution",
            "provenance",
        ):
            self.assertIn(field, schema["required"])
            self.assertIn(field, schema["properties"])
        self.assertEqual(schema["properties"]["script_execution"]["const"], "denied")
        self.assertEqual(schema["properties"]["schema_version"]["const"], 1)
        self.assertEqual(
            schema["properties"]["resolved_sha"]["pattern"], "^[0-9a-f]{40}$"
        )
        self.assertEqual(
            schema["properties"]["content_sha256"]["pattern"], "^[0-9a-f]{64}$"
        )

    def test_catalog_references_skill_import_schema(self):
        catalog = json.loads(
            (ROOT / "generated" / "veasel-catalog.json").read_text()
        )
        self.assertEqual(
            catalog.get("skill_import_schema"),
            "schemas/skill-import-manifest.schema.json",
        )


class SkillImportManifestValidatorTest(unittest.TestCase):
    def test_valid_unreviewed_and_approved_manifests_pass(self):
        self.assertEqual(
            validate.validate_skill_import_manifest(valid_manifest()), []
        )
        approved = valid_manifest(
            provenance={
                "imported_at": "2026-12-19T06:00:00Z",
                "review_status": "approved",
                "unreviewed_accepted": False,
                "reviewed_by": "ulises-jeremias",
                "reviewed_at": "2026-12-19",
                "review_evidence": "https://github.com/veasel-labs/agent-toolkit/pull/22",
            }
        )
        self.assertEqual(validate.validate_skill_import_manifest(approved), [])

    def test_rejects_non_https_and_embedded_credentials(self):
        for bad_url in (
            "http://example.com/SKILL.md",
            "file:///etc/passwd",
            "https://user:pass@example.com/SKILL.md",
            "https://raw.githubusercontent.com/org/repo/main/SKILL.md",
        ):
            errors = validate.validate_skill_import_manifest(
                valid_manifest(source_url=bad_url)
            )
            self.assertTrue(errors, f"expected rejection for {bad_url!r}")

    def test_rejects_mutable_ref_and_invalid_resolved_sha(self):
        for bad_ref in ("main", "master", "latest", "HEAD", "${REF}", ""):
            errors = validate.validate_skill_import_manifest(
                valid_manifest(ref=bad_ref)
            )
            self.assertTrue(errors, f"expected rejection for ref={bad_ref!r}")
        for bad_sha in ("abc123", "0" * 40, "A" * 40, "z" * 40):
            errors = validate.validate_skill_import_manifest(
                valid_manifest(resolved_sha=bad_sha)
            )
            self.assertTrue(errors, f"expected rejection for sha={bad_sha!r}")

    def test_rejects_invalid_content_sha256_and_skill_name(self):
        for bad_hash in ("sha256:" + "a" * 64, "0" * 64, "a" * 63, "A" * 64):
            errors = validate.validate_skill_import_manifest(
                valid_manifest(content_sha256=bad_hash)
            )
            self.assertTrue(errors, f"expected rejection for content_sha256={bad_hash!r}")
        for bad_name in ("BadSkill", "../escape", "skill_name", ""):
            errors = validate.validate_skill_import_manifest(
                valid_manifest(skill_name=bad_name)
            )
            self.assertTrue(errors, f"expected rejection for skill_name={bad_name!r}")

    def test_rejects_script_execution_other_than_denied(self):
        for bad_mode in ("allowed", "prompt", True, None):
            errors = validate.validate_skill_import_manifest(
                valid_manifest(script_execution=bad_mode)
            )
            self.assertTrue(
                any("script_execution" in err for err in errors),
                f"expected script_execution error for {bad_mode!r}: {errors}",
            )

    def test_rejects_unaccepted_unreviewed_or_revoked_provenance(self):
        unaccepted = valid_manifest()
        unaccepted["provenance"]["unreviewed_accepted"] = False
        errors = validate.validate_skill_import_manifest(unaccepted)
        self.assertTrue(
            any("unreviewed_accepted=true" in err for err in errors), errors
        )

        revoked = valid_manifest()
        revoked["provenance"]["review_status"] = "revoked"
        errors = validate.validate_skill_import_manifest(revoked)
        self.assertTrue(any("revoked" in err for err in errors), errors)

    def test_rejects_unexpected_fields_and_invalid_permissions(self):
        extra = valid_manifest(extra_field="nope")
        self.assertTrue(
            any("unexpected top-level" in err for err in validate.validate_skill_import_manifest(extra))
        )

        bad_perms = copy.deepcopy(valid_manifest())
        bad_perms["permissions"]["shell"] = "false"
        bad_perms["permissions"]["dangerous_permissions"] = ["bypass-sandbox"]
        errors = validate.validate_skill_import_manifest(bad_perms)
        self.assertTrue(any("permissions.shell" in err for err in errors), errors)
        self.assertTrue(any("dangerous_permissions" in err for err in errors), errors)

    def test_cli_skill_import_manifest_flag(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_file = pathlib.Path(tmpdir) / "manifest.json"
            manifest_file.write_text(json.dumps(valid_manifest()))
            stdout = io.StringIO()
            with (
                patch.object(
                    validate.sys,
                    "argv",
                    ["validate_registry.py", "--skill-import-manifest", str(manifest_file)],
                ),
                contextlib.redirect_stdout(stdout),
            ):
                self.assertEqual(validate.main(), 0)
            self.assertIn("skill import manifest valid", stdout.getvalue())

            bad_file = pathlib.Path(tmpdir) / "bad.json"
            bad_file.write_text(json.dumps(valid_manifest(script_execution="allowed")))
            stderr = io.StringIO()
            with (
                patch.object(
                    validate.sys,
                    "argv",
                    ["validate_registry.py", "--skill-import-manifest", str(bad_file)],
                ),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertEqual(validate.main(), 1)
            self.assertIn("script_execution", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
