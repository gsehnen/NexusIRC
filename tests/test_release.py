"""Release metadata, upgrade ordering and the CodeQL publication gate."""
import json
from pathlib import Path
import tempfile
import unittest

from nexusirc import __version__
from nexusirc.version import version_key
from scripts.check_sarif import check
from scripts.release import ROOT, notes_for, prepare


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "nexusirc").mkdir()
        self.source = self.root / "nexusirc/__init__.py"
        self.source.write_text('__version__ = "0.9.0"\n')
        self.log = self.root / "CHANGELOG.md"
        self.log.write_text("# Novidades\n\n## 0.9.0\n\n- Antes\n")

    def test_published_version_matches_first_changelog_entry(self):
        self.assertTrue(notes_for(__version__, (ROOT / "CHANGELOG.md").read_text()))

    def test_release_requires_a_successful_gate_even_when_pr_review_is_skipped(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        job = workflow.split("\n  release:\n", 1)[1]
        self.assertIn("needs: gate", job)
        condition = job.split("if: >-", 1)[1].split("\n    concurrency:", 1)[0]
        # An implicit success() would skip publication on a push to main.
        for guard in ("!cancelled() &&", "needs.gate.result == 'success' &&",
                      "github.ref == 'refs/heads/main' &&", "github.event_name == 'push'",
                      "github.event_name == 'workflow_dispatch'"):
            self.assertIn(guard, condition)
        self.assertNotIn("pull_request", condition)

    def test_prepare_preserves_old_entries(self):
        prepare(self.root, "0.9.0", "0.10.0", ["Cores", "Correção nos canais"])
        self.assertIn('"0.10.0"', self.source.read_text())
        self.assertEqual(notes_for("0.10.0", self.log.read_text()), "- Cores\n- Correção nos canais")
        self.assertIn("## 0.9.0\n\n- Antes", self.log.read_text())

    def test_invalid_change_does_not_modify_files(self):
        for new, lines in (("0.8.1", ["A"]), ("0.9.0", ["A"]), ("0.10.0", [" "]),
                           ("0.10.0", ["A\n## 0.2.0"]), ("1.0.0", ["B" * 16001])):
            with self.assertRaises(ValueError):
                prepare(self.root, "0.9.0", new, lines)
        self.assertEqual(self.source.read_text(), '__version__ = "0.9.0"\n')
        self.assertEqual(notes_for("0.9.0", self.log.read_text()), "- Antes")

    def test_notes_must_be_unique_nonempty_and_ordered(self):
        for text in ("", "## 1.0.0\n", "## 0.8.0\nA", "## 1.0.0\nA\n## 1.0.0\nB",
                     "## 1.0.0\nA\n## 2.0.0\nB"):
            with self.assertRaises(ValueError):
                notes_for("1.0.0", text)

    def test_reject_ambiguous_versions(self):
        for value in (None, "v1.2.3", "1.0", "01.1.1", "2.0.0rc1", "1.0.0\n", "../1.0.0", "١.٢.٣"):
            with self.assertRaises(ValueError):
                version_key(value)

    def test_sarif_gate(self):
        with self.assertRaises(ValueError):
            check(self.root)
        report = self.root / "python.sarif"
        for runs in ([], [{"results": []}, {"results": [{"ruleId": "example"}]}]):
            report.write_text(json.dumps({"runs": runs}))
            with self.assertRaises(ValueError):
                check(self.root)
        report.write_text(json.dumps({"runs": [{"results": []}]}))
        check(self.root)
