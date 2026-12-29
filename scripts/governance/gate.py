"""Gate 1: fixed rules on a pull request. No model is involved in the result.

Everything read from the pull request is data. It is never executed or passed to a shell.
"""
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from fnmatch import fnmatch

from comment import block, set_block

MARKER = "<!-- governance-gate-1 -->"
COMMON = {"add", "added", "adds", "and", "are", "change", "changed", "changes", "code", "file", "files", "fix",
          "fixed", "fixes", "for", "from", "into", "java", "main", "new", "not", "src", "test", "tests", "that",
          "the", "this", "update", "updated", "updates", "use", "with"}
TYPES = "feat|fix|refactor|perf|test|docs|build|ci|chore|style|revert"
GUIDE = "https://github.com/NagarjunaKuchi/.github/blob/main/docs/FIXING.md"
LABELS = {"gate: passed": "0e8a16", "gate: failed": "d73a4a", "review: approved": "1d76db",
          "review: changes requested": "fbca04"}
# The policy sits beside the scripts in the shared repository, not in the repository being checked.
ROOT = pathlib.Path(__file__).resolve().parents[2]


def load_policy(repo):
    """The shared policy, overridden by governance/repos/<name>.json where a repository has its own conventions."""
    policy = json.loads((ROOT / "governance" / "policy.json").read_text())
    own = ROOT / "governance" / "repos" / (repo.split("/")[-1] + ".json")
    return {**policy, **json.loads(own.read_text())} if own.is_file() else policy


def parse_branch(policy, branch):
    """(type, ticket) from the branch name, or (None, None)."""
    m = re.match(policy["branchPattern"], branch)
    return (m.group(1), policy.get("ticketPrefix", "") + m.group(2)) if m else (None, None)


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


def links_ticket(body, ticket):
    """True if the description, outside comments and code, links the branch's ticket."""
    text = re.sub(r"<!--.*?(-->|$)|```.*?(```|$)|`[^`\n]*`", " ", body or "", flags=re.S)
    if not ticket.startswith("GH-"):
        return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(ticket) + r"(?![0-9])", text))
    keyword = r"(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?|refs|part of)"
    return bool(re.search(rf"(?i)\b{keyword}:?[ \t]+#{int(ticket[3:])}(?![0-9])", text))


def words(text):
    parts = re.split(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])", text)
    return {p.lower() for p in parts if len(p) >= 3 and p.lower() not in COMMON}


def same_word(a, b):
    return a == b or (len(a) >= 5 and len(b) >= 5 and a[:5] == b[:5])


def title_rules(title, ticket, commits, files, style="scope"):
    """(has the required format, shares a word with the commit subjects or file names)."""
    if style == "suffix":    # type(scope): summary (#12)
        number = re.escape(ticket[3:]) if ticket else r"[0-9]+"
        m = re.fullmatch(rf"(?:{TYPES})(?:\([a-z0-9-]+\))?!?: (\S.{{9,}}) \(#{number}\)", title)
    else:                    # type(TICKET): summary
        scope = re.escape(ticket) if ticket else r"[A-Z][A-Z0-9]+-[0-9]+"
        m = re.fullmatch(rf"(?:{TYPES})\({scope}\)!?: (\S.{{9,}})", title)
    if not m:
        return False, False
    change = set()
    for c in commits:
        subject = (c["message"].splitlines() or [""])[0]
        change |= words(re.sub(r"^[a-z]+(\([^)]*\))?!?: *", "", subject))
    for f in files:
        change |= words(f["path"])
    return True, any(same_word(t, c) for t in words(m.group(1)) for c in change)


def evaluate(pr, policy, now):
    """Returns findings: (criterion, rule, ok, share of the criterion lost, reason, how to fix)."""
    out = []

    def check(criterion, rule, ok, share, reason, fix=""):
        out.append((criterion, rule, ok, 0 if ok else share, reason, "" if ok else fix))

    kind, ticket = parse_branch(policy, pr["branch"])
    check("BRANCHING", "branch.name", bool(kind), 0.5, f"Branch {pr['branch']}",
          policy.get("branchHint", "Use type/GH-<issue>-short-description"))
    if kind and pr["commits"]:
        first = min(c["date"] for c in pr["commits"])
        limit = policy["branchMaxAgeDays"][kind]
        check("BRANCHING", "branch.age", (now - first).total_seconds() <= limit * 86400, 0.25,
              f"Limit for {kind} is {limit} days", "Start a fresh branch")
    check("BRANCHING", "branch.strategy-doc", pr["strategy_doc"], 0.25,
          f"{policy.get('strategyDoc', 'docs/BRANCHING.md')} {'is' if pr['strategy_doc'] else 'is missing'} on the target branch",
          f"Add {policy.get('strategyDoc', 'docs/BRANCHING.md')}")
    check("BRANCHING", "branch.protection", pr["protected"], 0.5,
          "Ruleset requires a pull request and checks" if pr["protected"] else "No ruleset requiring a pull request and checks",
          "Add the ruleset described in the README")

    if not ticket:
        check("TRACEABILITY", "ticket.reference", False, 1, "No ticket in the branch name", "Name the issue")
    else:
        check("TRACEABILITY", "ticket.exists", pr["ticket_state"] == "open", 1,
              f"Issue {ticket} is {pr['ticket_state']}", "Use an open issue of this repository")
        link = f"Closes #{int(ticket[3:])}" if ticket.startswith("GH-") else ticket
        linked = links_ticket(pr["body"], ticket)
        check("TRACEABILITY", "ticket.linked", linked, 0.5,
              "Description links the ticket" if linked else "Description does not link the ticket",
              f"Add '{link}' to the description")
        written = "#" + ticket[3:] if policy.get("titleStyle") == "suffix" else ticket
        mention = re.compile(r"(?<![A-Za-z0-9])" + re.escape(written) + r"(?![0-9])")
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
    check("PR_SIZE", "size.limit", small, 1 if twice else 0.5, f"{lines} lines (limit {policy['maxLines']}), {len(files)} file(s) (limit {policy['maxFiles']})",
          "Split into smaller pull requests")

    style = policy.get("titleStyle", "scope")
    title_ok, related = title_rules(pr["title"], ticket, pr["commits"], pr["files"], style)
    check("COMMIT_HYGIENE", "commit.pr-title", title_ok, 0.5, f"Title: {pr['title']}",
          "Use type(scope): summary (#<issue>), summary at least 10 characters" if style == "suffix"
          else "Use type(TICKET): summary of at least 10 characters")
    if title_ok:
        check("COMMIT_HYGIENE", "commit.title-matches-change", related, 0.25,
              "Title compared with commit subjects and file names", "Say in the title what changed")
    check("COMMIT_HYGIENE", "commit.squash", pr["squash_only"], 0.25,
          "Only squash merge is allowed" if pr["squash_only"] else "Other merge methods are allowed",
          "In the ruleset, allow squash merging only")

    for name in policy["mandatoryChecks"]:
        result = pr["checks"].get(name, "missing")
        why = pr.get("reasons", {}).get(name) if result == "failure" else None
        check("CI", "ci." + name, result == "success", 1 / len(policy["mandatoryChecks"]),
              why or f"{name}: {result}", "Fix the failure and push again")

    text = section(found, "AI assistance")
    none = bool(re.search(r"(?im)^\s*[-*] \[x\] +No AI\b", text))
    assisted = bool(re.search(r"(?im)^\s*[-*] \[x\] +AI[- ]assisted\b", text))
    check("AI_GOVERNANCE", "ai.disclosure", none != assisted, 1,
          "Exactly one AI assistance box is ticked" if none != assisted else "No single AI assistance box is ticked",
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
    for a, b in (("&", "&amp;"), ("::", "&#58;&#58;"), ("<", "&lt;"), (">", "&gt;"), ("|", "&#124;"), ("@", "&#64;"),
                 ("[", "&#91;"), ("]", "&#93;"), ("`", "&#96;"), ("*", "&#42;")):
        text = text.replace(a, b)
    return text


NAMES = {"branch.name": "Branch name", "branch.age": "Branch age", "branch.strategy-doc": "Branching document",
         "branch.protection": "Branch protection", "ticket.reference": "Ticket reference",
         "ticket.exists": "Ticket exists", "ticket.linked": "Ticket linked", "ticket.commits": "Ticket in commits",
         "description.sections": "PR description", "size.limit": "PR size", "commit.pr-title": "PR title format",
         "commit.title-matches-change": "Title matches the change", "commit.squash": "Squash merge",
         "ci.build": "Build", "ci.unit-tests": "Unit tests", "ci.lint": "Lint",
         "ci.dependency-scan": "Dependency scan", "ci.secret-scan": "Secret scan", "ci.sonar": "SonarQube", "ai.disclosure": "AI use declared"}
CRITERIA = {"BRANCHING": "Branching", "TRACEABILITY": "Traceability", "PR_DESCRIPTION": "PR description",
            "PR_SIZE": "PR size", "COMMIT_HYGIENE": "Commit hygiene", "REVIEW": "Review", "CI": "CI",
            "AI_GOVERNANCE": "AI governance"}


def bar(value, limit, cells=10):
    filled = min(cells, round(cells * value / limit)) if limit else 0
    return "\u2588" * filled + "\u2591" * (cells - filled)


def review_state(reviews, head):
    """'changes', 'approved' or 'waiting', from each reviewer's latest decision on the newest commit."""
    latest = {}
    for r in reviews:
        if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED") and r["commit_id"] == head:
            latest[r["user"]["login"]] = r["state"]
    if "CHANGES_REQUESTED" in latest.values():
        return "changes"
    return "approved" if "APPROVED" in latest.values() else "waiting"


def stages(ok, review):
    if not ok:
        row = "| \u274c Failed | \u23f8\ufe0f Not started | \U0001f512 Locked |"
    elif review == "approved":
        row = "| \u2705 Passed | \u2705 Approved | \U0001f7e2 See the merge box |"
    elif review == "changes":
        row = "| \u2705 Passed | \u270b Changes requested | \U0001f512 Locked |"
    else:
        row = "| \u2705 Passed | \U0001f464 Needs approval | \U0001f512 After approval |"
    return "\n".join(["| \u2460 Automatic checks | \u2461 Human review | \u2462 Merge |",
                      "|:---:|:---:|:---:|", row])


def anchor(rule):
    return rule.replace(".", "-")


GROUPS = (("\U0001f4bb Code", ("ci.",)), ("\U0001f3ab Ticket", ("ticket.",)), ("\U0001f4dd Pull request", ("",)))


def fix_list(failed, pr, policy, run_url):
    """A count per group, then one collapsible list per group with something to fix."""
    groups = {title: [] for title, _ in GROUPS}
    for f in failed:
        groups[next(title for title, prefixes in GROUPS if f[1].startswith(prefixes))].append(f)
    out = ["", "### \U0001f527 Fix these", "",
           "| " + " | ".join(groups) + " |", "|" + ":---:|" * len(groups),
           "| " + " | ".join(f"\u274c {len(g)} to fix" if g else "\u2705 OK" for g in groups.values()) + " |"]
    opened = " open"    # the first list starts open
    for title, group in groups.items():
        if not group:
            continue
        out += ["", f"<details{opened}><summary><b>{title}: {len(group)} to fix</b></summary>", ""]
        opened, seen = "", {}
        for f in group:
            found, fix = f[4], clean(f[5])
            links = [f"[guide]({GUIDE}#{anchor(f[1])})"]
            if f[1].startswith("ci."):
                found = re.sub(r"(?:[\w.-]+/)+(?=[\w.-]+\.java\b)", "", found)    # the file name is enough
                if run_url:
                    links.insert(0, f"[log]({run_url})")
            if (f[1] in ("commit.pr-title", "commit.title-matches-change") and policy.get("titleStyle") != "suffix"
                    and parse_branch(policy, pr["branch"])[1]):
                fix += ". A suggested title appears below in a few minutes"
            name = NAMES.get(f[1], f[1])
            text = f"same as {seen[found]}" if found in seen else clean(found)
            seen.setdefault(found, name)
            out.append(f"- \u274c **{name}:** {text}<br>\u21b3 {fix} ({' \u00b7 '.join(links)})")
        out += ["", "</details>"]
    return out


def report(number, decision, score, findings, pr, policy, run_url="", links=()):
    failed = [f for f in findings if not f[2]]
    passed = [f for f in findings if f[2]]
    ok = decision != "FAIL"
    out = [MARKER, f"## {'\u2705' if ok else '\u274c'} Gate 1: {decision} \u00b7 {round(score)}/100", ""]
    if ok:
        out += ["> [!TIP]", "> **All automatic checks passed.** This pull request is ready for human review."]
    else:
        count = f"{len(failed)} item{'s' if len(failed) != 1 else ''}"
        out += ["> [!CAUTION]", f"> **{count} to fix before review can start.** "
                "Push a fix or edit the pull request; it is checked again automatically."]

    if links:
        out += ["", "\U0001f517 " + " \u00b7 ".join(f"[{name}]({url})" for name, url in links)]
    out += ["", block("stages", stages(ok, pr.get("review", "waiting")))]

    if failed:
        out += fix_list(failed, pr, policy, run_url)

    out += ["", block("title")]

    ci = [f for f in findings if f[1].startswith("ci.")]
    if ci:
        out += ["", "### \u2699\ufe0f Pipeline", "",
                "| " + " | ".join(NAMES.get(f[1], f[1]) for f in ci) + " |", "|" + ":---:|" * len(ci),
                "| " + " | ".join("\u2705" if f[2] else "\u274c" for f in ci) + " |"]

    files = [f for f in pr["files"] if not any(fnmatch(f["path"], g) for g in policy["sizeExclusions"])]
    lines = sum(f["lines"] for f in files)
    ticket = parse_branch(policy, pr["branch"])[1] or ""
    link = f"#{int(ticket[3:])} ({pr['ticket_state']})" if ticket.startswith("GH-") else clean(ticket or "none")
    out += ["", "### \U0001f4cb At a glance", "", "| | |", "|---|---|",
            f"| **Branch** | <code>{clean(pr['branch'])}</code> \u2192 <code>{clean(pr.get('base', 'main'))}</code> |",
            f"| **Ticket** | {link} |",
            f"| **Files changed** | {bar(len(files), policy['maxFiles'])} {len(files)} of {policy['maxFiles']} |",
            f"| **Lines changed** | {bar(lines, policy['maxLines'])} {lines} of {policy['maxLines']} |"]

    out += ["", "<details><summary><b>Score by criterion</b></summary>", "",
            "| Criterion | Result | Points |", "|---|---|---|"]
    for key, weight in policy["weights"].items():
        if key == "REVIEW":
            out.append(f"| {CRITERIA[key]} | \u23f3 At Gate 2 | counted in full here |")
            continue
        lost = min(1.0, sum(f[3] for f in findings if f[0] == key))
        out.append(f"| {CRITERIA.get(key, key)} | {'\u2705' if not lost else '\u274c'} "
                   f"{bar(1 - lost, 1)} | {weight * (1 - lost):g} of {weight} |")
    out += ["", "</details>", "", f"<details><summary><b>{len(passed)} checks passed</b></summary>", ""]
    out += [f"- \u2705 **{NAMES.get(f[1], f[1])}**: {clean(f[4])}" for f in passed]
    out += ["", "</details>", "", block("ai"), "", f"<!-- failed:{','.join(f[1] for f in failed)} -->"]
    return "\n".join(out) + "\n"


# ---- GitHub ----

def api(path, method="GET", body=None, token=None):
    request = urllib.request.Request(
        os.environ.get("GITHUB_API_URL", "https://api.github.com") + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + (token or os.environ["GITHUB_TOKEN"]), "Accept": "application/vnd.github+json"})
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
    ticket = parse_branch(policy, pr["head"]["ref"])[1]
    if ticket and ticket.startswith("GH-"):
        try:
            issue = api(f"/repos/{repo}/issues/{int(ticket[3:])}")
            ticket_state = "not found" if "pull_request" in issue else issue["state"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    rules = api(f"/repos/{repo}/rules/branches/{base}")
    pull_rules = [r.get("parameters", {}) for r in rules if r["type"] == "pull_request"]
    needs = json.loads(os.environ["NEEDS_JSON"])
    checks = {name: r["result"] for name, r in needs.items()}
    reasons = {name: (r.get("outputs") or {}).get("reason") for name, r in needs.items()}
    return {"branch": pr["head"]["ref"], "title": pr["title"], "body": pr["body"], "commits": commits,
            "files": files, "base": base, "ticket_state": ticket_state, "checks": checks, "reasons": reasons,
            # The workflow checks out the target branch, so this is the target's copy.
            "strategy_doc": os.path.isfile(policy.get("strategyDoc", "docs/BRANCHING.md")),
            "protected": bool(pull_rules) and any(r["type"] == "required_status_checks" for r in rules),
            "squash_only": any(p.get("allowed_merge_methods") == ["squash"] for p in pull_rules),
            "review": review_state(paged(f"/repos/{repo}/pulls/{number}/reviews"), pr["head"]["sha"]),
            "author": pr["user"]["login"], "requested": pr["requested_reviewers"], "head": pr["head"]["sha"]}


def find_comment(repo, number):
    return next((c for c in paged(f"/repos/{repo}/issues/{number}/comments")
                 if c["body"].startswith(MARKER) and c["user"]["type"] == "Bot"), None)


def save_comment(repo, number, change, create=True):
    """Applies change(old body) to the report comment. A fork gets a read-only token, so failure is not fatal."""
    token = os.environ.get("COMMENT_TOKEN") or None
    try:
        old = find_comment(repo, number)
        if old:
            api(f"/repos/{repo}/issues/comments/{old['id']}", "PATCH", {"body": change(old["body"])}, token)
        elif create:
            api(f"/repos/{repo}/issues/{number}/comments", "POST", {"body": change(MARKER)}, token)
    except urllib.error.URLError as e:
        print(f"Could not post the comment: {e}")


def publish(repo, number, text):
    save_comment(repo, number, lambda _: text)


def update_block(repo, number, name, text, create=True):
    save_comment(repo, number, lambda body: set_block(body, name, text), create)


def set_labels(repo, number, wanted):
    """Shows the status in the pull request list. Labels are a convenience and never change a result."""
    try:
        current = {l["name"] for l in api(f"/repos/{repo}/issues/{number}/labels")}
        for name in current & set(LABELS) - set(wanted):
            api(f"/repos/{repo}/issues/{number}/labels/{urllib.parse.quote(name)}", "DELETE")
        for name in wanted:
            try:
                api(f"/repos/{repo}/labels", "POST", {"name": name, "color": LABELS[name]})
            except urllib.error.HTTPError:
                pass    # it already exists, or only the add below is allowed
        if set(wanted) - current:
            api(f"/repos/{repo}/issues/{number}/labels", "POST", {"labels": list(wanted)})
    except urllib.error.URLError as e:
        print(f"Could not update the labels: {e}")


def labels_for(ok, review):
    wanted = ["gate: passed" if ok else "gate: failed"]
    if ok and review == "approved":
        wanted.append("review: approved")
    if ok and review == "changes":
        wanted.append("review: changes requested")
    return wanted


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


def quick_links(repo, number, base, run_url, strategy_doc="docs/BRANCHING.md"):
    web = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}"
    links = [("Changed files", f"{web}/pull/{number}/files")]
    if run_url:
        links.append(("Pipeline run", run_url))
    if os.environ.get("SONAR_ENABLED") == "true" and os.environ.get("SONAR_PROJECT_KEY"):
        host = os.environ.get("SONAR_HOST_URL") or "https://sonarcloud.io"
        key = urllib.parse.quote(os.environ["SONAR_PROJECT_KEY"])
        links.append(("SonarQube", f"{host.rstrip('/')}/dashboard?id={key}&pullRequest={number}"))
    links.append(("Branching rules", f"{web}/blob/{urllib.parse.quote(base)}/{strategy_doc}"))
    links.append(("Fix guide", GUIDE))
    return links


def with_optional_checks(policy, sonar_enabled):
    """SonarQube is mandatory only in repositories that switched it on."""
    if sonar_enabled != "true":
        return policy
    return {**policy, "mandatoryChecks": policy["mandatoryChecks"] + ["sonar"]}


def main():
    repo, number = os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"])
    policy = with_optional_checks(load_policy(repo), os.environ.get("SONAR_ENABLED"))
    pr = load(repo, number, policy)
    findings = evaluate(pr, policy, datetime.now(timezone.utc))
    decision, score = decide(findings, policy, pr["branch"])
    run = os.environ.get("GITHUB_RUN_ID")
    run_url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{run}" if run else ""
    text = report(number, decision, score, findings, pr, policy, run_url,
                  quick_links(repo, number, pr["base"], run_url,
                              policy.get("strategyDoc", "docs/BRANCHING.md")))
    print(text)
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a") as f:
        f.write(text)
    publish(repo, number, text)
    # Title suggestions are written in the type(TICKET) form only.
    title_failed = policy.get("titleStyle") != "suffix" and any(not f[2] and f[1] in ("commit.pr-title", "commit.title-matches-change") for f in findings)
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"title_failed={str(title_failed).lower()}\n")
    set_labels(repo, number, labels_for(decision != "FAIL", pr["review"]))
    if decision == "FAIL":
        return 1
    request_reviewer(repo, number, pr, policy)
    return 0


if __name__ == "__main__":
    sys.exit(main())
