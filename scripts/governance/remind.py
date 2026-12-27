"""Comments once on a pull request that has passed Gate 1 and waited over a working day for review."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from dismiss_early import check_runs, gate_passed
from gate import ROOT, api, paged, review_state

IST = timezone(timedelta(hours=5, minutes=30))


def overdue(since, now):
    """True once 24 hours of Monday to Friday (IST) have passed. Holidays are not known."""
    at, waited = since.astimezone(IST), timedelta()
    end = now.astimezone(IST)
    while at < end:
        midnight = (at + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        step = min(end, midnight)
        if at.weekday() < 5:
            waited += step - at
        at = step
    return waited >= timedelta(hours=24)


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    policy = json.loads((ROOT / "governance" / "policy.json").read_text())
    now = datetime.now(timezone.utc)
    for pr in paged(f"/repos/{repo}/pulls?state=open"):
        number, head = pr["number"], pr["head"]["sha"]
        runs = check_runs(repo, head)
        if pr["draft"] or not gate_passed(runs):
            continue
        if review_state(paged(f"/repos/{repo}/pulls/{number}/reviews"), head) != "waiting":
            continue
        done = max(r["completed_at"] for r in runs if r["name"].split(" / ")[-1] == "gate-1" and r["completed_at"])
        if not overdue(datetime.fromisoformat(done.replace("Z", "+00:00")), now):
            continue
        marker = f"<!-- governance-reminder {head} -->"
        if any(c["body"].startswith(marker) and c["user"]["type"] == "Bot"
               for c in paged(f"/repos/{repo}/issues/{number}/comments")):
            continue
        names = [r["login"] for r in pr["requested_reviewers"]] or [
            r for r in policy["reviewers"] if r.lower() != pr["user"]["login"].lower()]
        mentions = " ".join("@" + n for n in names)
        api(f"/repos/{repo}/issues/{number}/comments", "POST", {"body":
            f"{marker}\n\u23f0 {mentions} this pull request passed the automatic checks over a working day ago "
            "and is waiting for review."})
        print(f"Reminded on #{number}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
