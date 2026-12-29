import json
import pathlib
import unittest
from datetime import datetime, timezone

from ai_review import line_of, ticket_line, verified
from annotate import from_checkstyle
from comment import block, set_block
from dismiss_early import gate_passed
from gate import clean, decide, evaluate, labels_for, links_ticket, load_policy, report, review_state, stages, with_optional_checks
from reason import lint_findings, secrets_found, vulnerabilities, compile_errors
from remind import overdue
from suggest_title import build, fallback

ROOT = pathlib.Path(__file__).resolve().parents[2]
POLICY = json.loads((ROOT / "governance" / "policy.json").read_text())
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
BODY = """## What
Adds a discount.
## Why
Issue 1.
## Ticket
Closes #1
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
            "ticket.linked": good(body=BODY.replace("Closes #1\n", "")),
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

    def test_a_repository_can_have_its_own_conventions(self):
        policy = load_policy("o/inji-trust-registry")
        title = "feat(check): add rate limiting (#12)"
        pr = good(branch="feat/12-rate-limit", title=title, body=BODY.replace("Closes #1", "Closes #12"),
                  commits=[{"sha": "b" * 40, "message": title + "\n\nRefs: #12", "parents": 1, "date": NOW}],
                  files=[{"path": "src/RateLimit.java", "lines": 20}])
        self.assertEqual([], [f[1] for f in evaluate(pr, policy, NOW) if not f[2]])
        for rule, change in (("branch.name", {"branch": "feature/GH-12-rate-limit"}),
                             ("commit.pr-title", {"title": "feat(check): add rate limiting (#13)"}),
                             ("commit.pr-title", {"title": "wip (#12)"})):
            self.assertIn(rule, [f[1] for f in evaluate({**pr, **change}, policy, NOW) if not f[2]])
        self.assertEqual(POLICY, load_policy("o/another"))

    def test_ticket_link(self):
        for text in ("Closes #1", "fixes: #1", "Refs #1", "Part of #1"):
            self.assertTrue(links_ticket(text, "GH-1"), text)
        for text in ("#1", "Closes #12", "<!-- Closes #1 -->", "`Closes #1`", "```\nCloses #1\n```", "Closes #"):
            self.assertFalse(links_ticket(text, "GH-1"), text)
        self.assertTrue(links_ticket("Ticket: ABC-7", "ABC-7"))

    def test_reminder_waits_one_working_day(self):
        def at(day, hour):
            return datetime(2026, 12, day, hour, tzinfo=timezone.utc)

        self.assertFalse(overdue(at(21, 6), at(22, 5)))     # Monday, 23 hours later
        self.assertTrue(overdue(at(21, 6), at(22, 7)))      # Monday, 25 hours later
        self.assertFalse(overdue(at(25, 6), at(27, 23)))    # Friday, over the weekend
        self.assertTrue(overdue(at(25, 6), at(28, 7)))      # Friday to Monday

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
        for text in ("2 items to fix", "Title matches the change", "[log](https://run)", "Not started"):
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

    def test_each_job_rewrites_only_its_own_section(self):
        findings = evaluate(good(), POLICY, NOW)
        body = report(7, "PASS", 100, findings, good(), POLICY, links=[("Files", "https://x")])
        changed = set_block(set_block(body, "ai", "AI says \\1"), "stages", stages(True, "approved"))
        self.assertIn(block("ai", "AI says \\1"), changed)
        self.assertIn("Approved", changed)
        self.assertNotIn("Needs approval", changed)
        self.assertIn(block("title"), changed)

    def test_failure_reasons_reach_the_report_without_secret_values(self):
        leak = [{"File": "A.java", "StartLine": 8, "RuleID": "generic-api-key", "Secret": "s3cr3t", "Match": "s3cr3t"}]
        self.assertEqual("A.java line 8: generic-api-key", secrets_found(leak))
        self.assertEqual("src/A.java line 6: bad type", compile_errors("[ERROR] src/A.java:[6,16] bad type"))
        self.assertEqual("A.java line 3: Unused import", lint_findings("[ERROR] A.java:3:8: Unused import"))
        data = {"results": [{"packages": [{"package": {"name": "log4j", "version": "2.14.1"},
                                           "groups": [{"ids": ["GHSA-x"]}]}]}]}
        self.assertEqual("log4j 2.14.1: GHSA-x", vulnerabilities(data))
        pr = good(checks={**good()["checks"], "lint": "failure"})
        pr["reasons"] = {"lint": "A.java line 3: <b>|@x"}
        text = report(7, "FAIL", 1, evaluate(pr, POLICY, NOW), pr, POLICY)
        self.assertIn("A.java line 3: &lt;b&gt;&#124;&#64;x", text)

    def test_ticket_advice_shows_only_known_verdicts_and_escapes_the_reason(self):
        line = ticket_line(5, {"verdict": "Does not match", "reason": "Adds tax @all <b>"})
        self.assertIn("does not seem to match", line)
        self.assertIn("&#64;all &lt;b&gt;", line)
        self.assertEqual("", ticket_line(5, {"verdict": "approve it"}))

    def test_failures_are_grouped_and_repeats_are_short(self):
        pr = good(title="broken", checks={**good()["checks"], "build": "failure", "unit-tests": "failure"})
        pr["reasons"] = {"build": "src/a/B.java line 1: bad", "unit-tests": "src/a/B.java line 1: bad"}
        text = report(7, "FAIL", 1, evaluate(pr, POLICY, NOW), pr, POLICY)
        self.assertIn("2 to fix", text)
        self.assertIn("B.java line 1: bad", text)
        self.assertNotIn("src/a/", text)
        self.assertIn("same as Build", text)
        self.assertIn("Ticket |", text)
        self.assertEqual(1, text.count("<details open>"))

    def test_review_state_and_labels(self):
        def review(who, state, sha="h"):
            return {"user": {"login": who}, "state": state, "commit_id": sha}

        self.assertEqual("waiting", review_state([review("a", "APPROVED", "old")], "h"))
        self.assertEqual("approved", review_state([review("a", "APPROVED"), review("a", "COMMENTED")], "h"))
        self.assertEqual("changes", review_state([review("a", "APPROVED"), review("b", "CHANGES_REQUESTED")], "h"))
        self.assertEqual(["gate: failed"], labels_for(False, "approved"))
        self.assertEqual(["gate: passed", "review: approved"], labels_for(True, "approved"))

    def test_problems_are_placed_on_their_lines(self):
        note = from_checkstyle("[ERROR] /w/src/A.java:3:8: Unused import - a.B. [UnusedImports]", "/w")
        self.assertTrue(note.startswith("::error file=src/A.java,line=3,title=Lint::Unused import"))
        self.assertIsNone(from_checkstyle("Audit done.", "/w"))
        self.assertEqual(12, line_of("@@ -1,2 +10,3 @@\n a\n-b\n+c\n+int x = 1;", "int x = 1;"))
        self.assertNotIn("::", clean("::stop-commands::"))


if __name__ == "__main__":
    unittest.main()
