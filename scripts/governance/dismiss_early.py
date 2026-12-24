"""Dismisses an approval given before Gate 1 passed on that commit."""
import os
import sys
import urllib.error

from gate import api, paged


def gate_passed(runs):
    """True only if the newest gate-1 run from GitHub Actions succeeded."""
    gates = [r for r in runs if r["name"].split(" / ")[-1] == "gate-1" and r["app"]["slug"] == "github-actions"]
    return bool(gates) and max(gates, key=lambda r: r["id"])["conclusion"] == "success"


def main():
    repo, number = os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"])
    review, sha = int(os.environ["REVIEW_ID"]), os.environ["REVIEW_SHA"]
    runs, page = [], 1
    while True:
        batch = api(f"/repos/{repo}/commits/{sha}/check-runs?per_page=100&page={page}")["check_runs"]
        runs += batch
        if len(batch) < 100:
            break
        page += 1
    if gate_passed(runs):
        print("Gate 1 had passed; the approval stands")
        return 0
    try:
        api(f"/repos/{repo}/pulls/{number}/reviews/{review}/dismissals", "PUT", {
            "message": "Gate 1 has not passed for this commit yet. Please review after it passes; "
                       "you will be asked automatically.", "event": "DISMISS"})
        print("Early approval dismissed")
    except urllib.error.URLError as e:
        print(f"Could not dismiss the approval: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
