import json
import pathlib
import unittest
from datetime import datetime, timezone

from ai_review import verified
from dismiss_early import gate_passed
from gate import clean, decide, evaluate, report, with_optional_checks
from suggest_title import build, fallback

ROOT = pathlib.Path(__file__).resolve().parents[2]
POLICY = json.loads((ROOT / "governance" / "policy.json").read_text())
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
BODY = """## What
Adds a discount.
## Why
Issue 1.
## Implementation
One method.
## How to test
mvn verify
## Acceptance criteria
- [x] discount applies
## Evidence
Tests pass.
## AI assistance
- [ ] No AI used
- [x] AI assisted
"""


def good(**changes):
    pr = {"branch": "feature/GH-1-bulk-discount", "title": "feat(GH-1): add bulk discount", "body": BODY,
          "commits": [{"sha": "a" * 40, "message": "feat(GH-1): add bulk discount", "parents": 1, "date": NOW}],
          "files": [{"path": "src/main/java/OrderTotal.java", "lines": 20}], "ticket_state": "open",
          "strategy_doc": True, "protected": True, "squash_only": True,
          "checks": {n: "success" for n in POLICY["mandatoryChecks"]}}
    pr.update(changes)
    return pr


def failed(pr):
    findings = evaluate(pr, POLICY, NOW)
    return {f[1] for f in findings if not f[2]}, decide(findings, POLICY, pr["branch"])


class GateTest(unittest.TestCase):
    def test_compliant_change_passes(self):
        self.assertEqual((set(), ("PASS", 100.0)), failed(good()))

    def test_each_problem_fails_its_rule_whatever_the_score(self):
        cases = {
            "branch.name": good(branch="patch-1"),
            "ticket.exists": good(ticket_state="closed"),
            "description.sections": good(body=BODY.replace("Tests pass.", "<!-- later -->")),
            "size.limit": good(files=[{"path": "a.md", "lines": 401}]),
            "commit.pr-title": good(title="Feature/gh 1 add discount"),
            "commit.title-matches-change": good(title="feat(GH-1): increase database timeout"),
            "ci.secret-scan": good(checks={**good()["checks"], "secret-scan": "failure"}),
            "ai.disclosure": good(body=BODY.replace("- [ ] No AI used", "- [x] No AI used")),
            "commit.squash": good(squash_only=False),
            "branch.protection": good(protected=False),
        }
        for rule, pr in cases.items():
            names, (decision, _) = failed(pr)
            self.assertIn(rule, names)
            self.assertEqual("FAIL", decision, rule)

    def test_cancelled_or_missing_check_is_not_a_pass(self):
        names, _ = failed(good(checks={"build": "cancelled"}))
        self.assertIn("ci.build", names)
        self.assertIn("ci.lint", names)

    def test_sonar_counts_only_when_switched_on(self):
        for switch, expected in (("", "PASS"), (None, "PASS"), ("true", "FAIL")):
            policy = with_optional_checks(POLICY, switch)
            findings = evaluate(good(), policy, NOW)  # good() has no sonar result
            self.assertEqual(expected, decide(findings, policy, good()["branch"])[0], switch)

    def test_report_shows_what_to_fix_and_the_next_step(self):
        def render(pr):
            findings = evaluate(pr, POLICY, NOW)
            return report(7, *decide(findings, POLICY, pr["branch"]), findings, pr, POLICY, "https://run")

        passing = render(good())
        self.assertIn("ready for human review", passing)
        self.assertNotIn("Fix these", passing)
        failing = render(good(title="feat(GH-1): increase database timeout",
                              checks={**good()["checks"], "lint": "failure"}))
        for text in ("2 items to fix", "Title matches the change", "([view log](https://run))", "Not started"):
            self.assertIn(text, failing)
        self.assertNotIn("@someone", render(good(title="@someone")))

    def test_report_text_cannot_mention_or_add_markup(self):
        self.assertNotIn("@", clean("@someone <b>|"))
        self.assertNotIn("<", clean("<img>"))

    def test_ai_findings_must_quote_added_code(self):
        patches = {"A.java": "@@\n+if (a == b) {\n-old();"}
        kept = verified([{"file": "A.java", "quote": "a == b"}, {"file": "A.java", "quote": "old()"},
                         {"file": "B.java", "quote": "a == b"}, "junk"], patches)
        self.assertEqual(1, len(kept))

    def test_suggested_title_always_passes_the_title_rules(self):
        commits, files = [{"message": "docs(GH-1): add reviewer notes"}], [{"path": "docs/reviewer-notes.md"}]
        self.assertEqual("docs(GH-1): add reviewer notes",
                         build("docs", "docs(GH-9): add reviewer notes.", "GH-1", commits, files))
        self.assertIsNone(build("docs", "increase database timeout", "GH-1", commits, files))
        self.assertIsNone(build("docs", "notes", "GH-1", commits, files))
        hostile = build("x", "reviewer notes @someone [a](http://e) <img> `z`", "GH-1", commits, files)
        for mark in "@[]<>`:":
            self.assertNotIn(mark, hostile.split(": ", 1)[1])
        self.assertEqual("docs(GH-1): add reviewer notes", fallback("GH-1", commits, files))

    def test_approval_stands_only_after_the_newest_gate_run_passed(self):
        def run(i, conclusion, name="governance / gate-1", app="github-actions"):
            return {"id": i, "name": name, "conclusion": conclusion, "app": {"slug": app}}

        self.assertTrue(gate_passed([run(1, "failure"), run(2, "success")]))
        self.assertFalse(gate_passed([run(1, "success"), run(2, None)]))
        self.assertFalse(gate_passed([run(1, "success", app="other")]))
        self.assertFalse(gate_passed([]))


if __name__ == "__main__":
    unittest.main()
