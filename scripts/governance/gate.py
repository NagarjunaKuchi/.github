"""Gate 1: fixed rules on a pull request. No model is involved in the result.

Everything read from the pull request is data. It is never executed or passed to a shell.
"""
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from fnmatch import fnmatch

MARKER = "<!-- governance-gate-1 -->"
COMMON = {"add", "added", "adds", "and", "are", "change", "changed", "changes", "code", "file", "files", "fix",
          "fixed", "fixes", "for", "from", "into", "java", "main", "new", "not", "src", "test", "tests", "that",
          "the", "this", "update", "updated", "updates", "use", "with"}
TYPES = "feat|fix|refactor|perf|test|docs|build|ci|chore|style|revert"
SUGGESTION = "<!-- governance-title-suggestion -->"
# The policy sits beside the scripts in the shared repository, not in the repository being checked.
ROOT = pathlib.Path(__file__).resolve().parents[2]


def sections(body):
    """Heading (lower case) to the text below it, with template comments removed."""
    text = re.sub(r"<!--.*?(-->|$)", "", body or "", flags=re.S).replace("\r", "")
    found, current, start = {}, None, 0
    for m in re.finditer(r"(?m)^#{1,6}[ \t]+(.+?)[ \t#?:]*$", text):
        if current is not None:
            found[current] = found.get(current, "") + text[start:m.start()].strip()
        current, start = m.group(1).strip().lower(), m.end()
    if current is not None:
        found[current] = found.get(current, "") + text[start:].strip()
    return found


def section(found, name):
    name = name.lower()
    return next((v for k, v in found.items() if (k == name or k.startswith(name + " ")) and v.strip()), "")


def words(text):
    parts = re.split(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])", text)
    return {p.lower() for p in parts if len(p) >= 3 and p.lower() not in COMMON}


def same_word(a, b):
    return a == b or (len(a) >= 5 and len(b) >= 5 and a[:5] == b[:5])


def title_rules(title, ticket, commits, files):
    """(has the required format, shares a word with the commit subjects or file names)."""
    scope = re.escape(ticket) if ticket else r"[A-Z][A-Z0-9]+-[0-9]+"
    if not re.fullmatch(rf"({TYPES})\({scope}\)!?: \S.{{9,}}", title):
        return False, False
    change = set()
    for c in commits:
        subject = (c["message"].splitlines() or [""])[0]
        change |= words(re.sub(r"^[a-z]+(\([^)]*\))?!?: *", "", subject))
    for f in files:
        change |= words(f["path"])
    return True, any(same_word(t, c) for t in words(title.split(": ", 1)[1]) for c in change)


def evaluate(pr, policy, now):
    """Returns findings: (criterion, rule, ok, share of the criterion lost, reason, how to fix)."""
    out = []

    def check(criterion, rule, ok, share, reason, fix=""):
        out.append((criterion, rule, ok, 0 if ok else share, reason, "" if ok else fix))

    branch = re.match(policy["branchPattern"], pr["branch"])
    kind, ticket = (branch.group(1), branch.group(2)) if branch else (None, None)
    check("BRANCHING", "branch.name", bool(branch), 0.5, f"Branch {pr['branch']}",
          "Use type/GH-<issue>-short-description")
    if branch and pr["commits"]:
        first = min(c["date"] for c in pr["commits"])
        limit = policy["branchMaxAgeDays"][kind]
        check("BRANCHING", "branch.age", (now - first).total_seconds() <= limit * 86400, 0.25,
              f"Limit for {kind} is {limit} days", "Start a fresh branch")
    check("BRANCHING", "branch.strategy-doc", pr["strategy_doc"], 0.25, "docs/BRANCHING.md on the target branch",
          "Add docs/BRANCHING.md")
    check("BRANCHING", "branch.protection", pr["protected"], 0.5, "Ruleset requires a pull request and checks",
          "Add the ruleset described in the README")

    if not ticket:
        check("TRACEABILITY", "ticket.reference", False, 1, "No ticket in the branch name", "Name the issue")
    else:
        check("TRACEABILITY", "ticket.exists", pr["ticket_state"] == "open", 1,
              f"Issue {ticket} is {pr['ticket_state']}", "Use an open issue of this repository")
        mention = re.compile(r"(?<![A-Za-z0-9])" + re.escape(ticket) + r"(?![0-9])")
        missing = [c["sha"][:7] for c in pr["commits"] if c["parents"] < 2 and not mention.search(c["message"])]
        check("TRACEABILITY", "ticket.commits", not missing, 0.5,
              "Commits reference the ticket" if not missing else "Without the ticket: " + ", ".join(missing),
              f"Put {ticket} in each commit message")

    found = sections(pr["body"])
    missing = [n for n in policy["requiredSections"]
               if not section(found, n) or (n.lower() == "acceptance criteria"
                                            and not re.search(r"(?m)^\s*[-*] \[[ xX]\] +\S", section(found, n)))]
    check("PR_DESCRIPTION", "description.sections", not missing, len(missing) / len(policy["requiredSections"]),
          "All sections filled" if not missing else "Missing or empty: " + ", ".join(missing),
          "Fill in the template; acceptance criteria need a checklist")

    files = [f for f in pr["files"] if not any(fnmatch(f["path"], g) for g in policy["sizeExclusions"])]
    lines = sum(f["lines"] for f in files)
    small = len(files) <= policy["maxFiles"] and lines <= policy["maxLines"]
    twice = len(files) > 2 * policy["maxFiles"] or lines > 2 * policy["maxLines"]
    check("PR_SIZE", "size.limit", small, 1 if twice else 0.5, f"{len(files)} files, {lines} lines", "Split it")

    title_ok, related = title_rules(pr["title"], ticket, pr["commits"], pr["files"])
    check("COMMIT_HYGIENE", "commit.pr-title", title_ok, 0.5, f"Title: {pr['title']}",
          "Use type(TICKET): summary of at least 10 characters")
    if title_ok:
        check("COMMIT_HYGIENE", "commit.title-matches-change", related, 0.25,
              "Title compared with commit subjects and file names", "Say in the title what changed")
    check("COMMIT_HYGIENE", "commit.squash", pr["squash_only"], 0.25, "Only squash merge is allowed",
          "In the ruleset, allow squash merging only")

    for name in policy["mandatoryChecks"]:
        result = pr["checks"].get(name, "missing")
        check("CI", "ci." + name, result == "success", 1 / len(policy["mandatoryChecks"]),
              f"{name}: {result}", "Fix the failure and push again")

    text = section(found, "AI assistance")
    none = bool(re.search(r"(?im)^\s*[-*] \[x\] +No AI\b", text))
    assisted = bool(re.search(r"(?im)^\s*[-*] \[x\] +AI[- ]assisted\b", text))
    check("AI_GOVERNANCE", "ai.disclosure", none != assisted, 1, "Exactly one AI assistance box is ticked",
          "Tick 'No AI used' or 'AI assisted'")
    return out


def decide(findings, policy, branch):
    """Any failed rule fails the gate, whatever the score. Review counts in full here; GitHub enforces it."""
    score = 0.0
    for criterion, weight in policy["weights"].items():
        lost = sum(f[3] for f in findings if f[0] == criterion)
        score += weight * (1 - min(1.0, lost))
    failed = [f for f in findings if not f[2]]
    if failed or score < policy["conditionalScore"]:
        return "FAIL", score
    if score >= policy["passScore"]:
        return "PASS", score
    return ("CONDITIONAL" if branch.startswith("hotfix/") else "FAIL"), score


def clean(text):
    """Stops pull request text from adding mentions, links or markup to the report."""
    text = " ".join(str(text).split())[:300]
    for a, b in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ("|", "&#124;"), ("@", "&#64;"),
                 ("[", "&#91;"), ("]", "&#93;"), ("`", "&#96;"), ("*", "&#42;")):
        text = text.replace(a, b)
    return text


def report(number, decision, score, findings):
    out = [MARKER, f"## Gate 1: {decision} {round(score)}/100", "",
           f"Pull request #{number}. Fixed rules decide this result."]
    failed = [f for f in findings if not f[2]]
    if failed:
        out += ["", "| Rule | Reason | How to fix |", "|---|---|---|"]
        out += [f"| `{f[1]}` | {clean(f[4])} | {clean(f[5])} |" for f in failed]
    out += ["", "**Passed:** " + ", ".join(f"`{f[1]}`" for f in findings if f[2]),
            "", "Gate 2 is the human approval, enforced by the branch ruleset after this check."]
    return "\n".join(out) + "\n"


# ---- GitHub ----

def api(path, method="GET", body=None):
    request = urllib.request.Request(
        os.environ.get("GITHUB_API_URL", "https://api.github.com") + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or "null")


def paged(path):
    out, page = [], 1
    while True:
        batch = api(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def load(repo, number, policy):
    pr = api(f"/repos/{repo}/pulls/{number}")
    base = pr["base"]["ref"]
    commits = [{"sha": c["sha"], "message": c["commit"]["message"], "parents": len(c["parents"]),
                "date": datetime.fromisoformat(c["commit"]["committer"]["date"].replace("Z", "+00:00"))}
               for c in paged(f"/repos/{repo}/pulls/{number}/commits")]
    files = [{"path": f["filename"], "lines": f["additions"] + f["deletions"]}
             for f in paged(f"/repos/{repo}/pulls/{number}/files")]
    ticket_state = "not found"
    m = re.match(policy["branchPattern"], pr["head"]["ref"])
    if m and m.group(2).startswith("GH-"):
        try:
            issue = api(f"/repos/{repo}/issues/{int(m.group(2)[3:])}")
            ticket_state = "not found" if "pull_request" in issue else issue["state"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    rules = api(f"/repos/{repo}/rules/branches/{base}")
    pull_rules = [r.get("parameters", {}) for r in rules if r["type"] == "pull_request"]
    checks = {name: r["result"] for name, r in json.loads(os.environ["NEEDS_JSON"]).items()}
    return {"branch": pr["head"]["ref"], "title": pr["title"], "body": pr["body"], "commits": commits,
            "files": files, "ticket_state": ticket_state, "checks": checks,
            # The workflow checks out the target branch, so this is the target's copy.
            "strategy_doc": os.path.isfile("docs/BRANCHING.md"),
            "protected": bool(pull_rules) and any(r["type"] == "required_status_checks" for r in rules),
            "squash_only": any(p.get("allowed_merge_methods") == ["squash"] for p in pull_rules),
            "author": pr["user"]["login"], "requested": pr["requested_reviewers"], "head": pr["head"]["sha"]}


def publish(repo, number, text):
    """A comment for readers. A fork gets a read-only token, so failure here never changes the result."""
    try:
        old = next((c for c in paged(f"/repos/{repo}/issues/{number}/comments")
                    if c["body"].startswith(MARKER) and c["user"]["type"] == "Bot"), None)
        if old:
            api(f"/repos/{repo}/issues/comments/{old['id']}", "PATCH", {"body": text})
        else:
            api(f"/repos/{repo}/issues/{number}/comments", "POST", {"body": text})
    except urllib.error.URLError as e:
        print(f"Could not post the comment: {e}")


def request_reviewer(repo, number, pr, policy):
    candidates = [r for r in policy["reviewers"] if r.lower() != pr["author"].lower()]
    if not candidates or pr["requested"]:
        return
    # A dismissed or comment-only review does not count, so that the reviewer is asked (again) after a pass.
    if any(r["state"] in ("APPROVED", "CHANGES_REQUESTED") and r["commit_id"] == pr["head"]
           for r in paged(f"/repos/{repo}/pulls/{number}/reviews")):
        return
    try:
        api(f"/repos/{repo}/pulls/{number}/requested_reviewers", "POST",
            {"reviewers": [candidates[number % len(candidates)]]})
    except urllib.error.URLError as e:
        print(f"Could not request a reviewer: {e}")


def close_suggestion(repo, number):
    """Marks an earlier title suggestion as settled once the title passes."""
    try:
        old = next((c for c in paged(f"/repos/{repo}/issues/{number}/comments")
                    if c["body"].startswith(SUGGESTION) and c["user"]["type"] == "Bot"), None)
        if old:
            api(f"/repos/{repo}/issues/comments/{old['id']}", "PATCH",
                {"body": SUGGESTION + "\nThe title now passes the title checks."})
    except urllib.error.URLError as e:
        print(f"Could not update the title suggestion: {e}")


def main():
    with open(ROOT / "governance" / "policy.json") as f:
        policy = json.load(f)
    repo, number = os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"])
    pr = load(repo, number, policy)
    findings = evaluate(pr, policy, datetime.now(timezone.utc))
    decision, score = decide(findings, policy, pr["branch"])
    text = report(number, decision, score, findings)
    print(text)
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a") as f:
        f.write(text)
    publish(repo, number, text)
    title_failed = any(not f[2] and f[1] in ("commit.pr-title", "commit.title-matches-change") for f in findings)
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"title_failed={str(title_failed).lower()}\n")
    if not title_failed:
        close_suggestion(repo, number)
    if decision == "FAIL":
        return 1
    request_reviewer(repo, number, pr, policy)
    return 0


if __name__ == "__main__":
    sys.exit(main())
