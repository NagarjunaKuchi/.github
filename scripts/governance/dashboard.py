"""Writes the team dashboard issue from the report comments of the listed repositories."""
import collections
import json
import os
import re
import sys
import urllib.error
from datetime import datetime, timezone

from gate import MARKER, NAMES, ROOT, api, clean, find_comment, paged, review_state

HEADER = "<!-- governance-dashboard -->"


def parse(body):
    """(passed or None if unknown, failed rule names) from a report comment."""
    result = re.search(r"Gate 1: (PASS|CONDITIONAL|FAIL)\b", body)
    rules = re.search(r"<!-- failed:([a-z0-9.,-]*) -->\s*$", body)
    return (None if not result else result.group(1) != "FAIL",
            [r for r in rules.group(1).split(",") if r] if rules else [])


def render(rows, now):
    """rows: repo, number, title, url, open, passed, rules, review, updated."""
    out = [HEADER, f"Updated {now:%d %b %Y, %H:%M} UTC, from the latest 50 pull requests of each repository.", "",
           "| Repository | Checked | Passing | Failing | Pass rate |", "|---|---:|---:|---:|---:|"]
    for repo in sorted({r["repo"] for r in rows}):
        known = [r for r in rows if r["repo"] == repo and r["passed"] is not None]
        good = sum(r["passed"] for r in known)
        rate = f"{round(100 * good / len(known))}%" if known else "n/a"
        out.append(f"| {repo} | {len(known)} | {good} | {len(known) - good} | {rate} |")
    common = collections.Counter(rule for r in rows for rule in r["rules"]).most_common(5)
    out += ["", "### Most common failures"]
    out += [f"- {NAMES.get(rule, clean(rule))}: {count}" for rule, count in common] or ["None recorded."]
    for heading, wanted in (("\U0001f464 Waiting for review", lambda r: r["passed"] and r["review"] != "approved"),
                            ("\U0001f527 Needs fixing", lambda r: r["passed"] is False)):
        found = [r for r in rows if r["open"] and wanted(r)]
        out += ["", f"### {heading} ({len(found)})"]
        out += [f"- [{r['repo']} \u2116 {r['number']}]({r['url']}) {clean(r['title'])} "
                f"(updated {(now - r['updated']).days} days ago)" for r in found] or ["Nothing."]
    return "\n".join(out) + "\n"


def collect(repo):
    rows = []
    for pr in api(f"/repos/{repo}/pulls?state=all&sort=updated&direction=desc&per_page=50"):
        comment = find_comment(repo, pr["number"])
        if not comment:
            continue
        passed, rules = parse(comment["body"])
        review = "waiting"
        if pr["state"] == "open":
            review = review_state(paged(f"/repos/{repo}/pulls/{pr['number']}/reviews"), pr["head"]["sha"])
        rows.append({"repo": repo, "number": pr["number"], "title": pr["title"], "url": pr["html_url"],
                     "open": pr["state"] == "open", "passed": passed, "rules": rules, "review": review,
                     "updated": datetime.fromisoformat(pr["updated_at"].replace("Z", "+00:00"))})
    return rows


def main():
    here = os.environ["GITHUB_REPOSITORY"]
    rows = []
    for repo in json.loads((ROOT / "governance" / "repos.json").read_text()):
        try:
            rows += collect(repo)
        except urllib.error.URLError as e:
            print(f"Could not read {repo}: {e}")
            return 1    # keep the last complete dashboard rather than publish a partial one
    body = render(rows, datetime.now(timezone.utc))
    print(body)
    old = next((i for i in paged(f"/repos/{here}/issues?state=open")
                if (i["body"] or "").startswith(HEADER) and i["user"]["type"] == "Bot"), None)
    if old:
        api(f"/repos/{here}/issues/{old['number']}", "PATCH", {"body": body})
    else:
        api(f"/repos/{here}/issues", "POST", {"title": "Team dashboard", "body": body})
    return 0


if __name__ == "__main__":
    sys.exit(main())
