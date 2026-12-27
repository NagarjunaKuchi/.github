"""On each review: dismisses an early approval, then updates the tracker and labels."""
import os
import sys
import urllib.error

from gate import api, labels_for, paged, review_state, set_labels, stages, update_block


def gate_passed(runs):
    """True only if the newest gate-1 run from GitHub Actions succeeded."""
    gates = [r for r in runs if r["name"].split(" / ")[-1] == "gate-1" and r["app"]["slug"] == "github-actions"]
    return bool(gates) and max(gates, key=lambda r: r["id"])["conclusion"] == "success"


def check_runs(repo, sha):
    runs, page = [], 1
    while True:
        batch = api(f"/repos/{repo}/commits/{sha}/check-runs?per_page=100&page={page}")["check_runs"]
        runs += batch
        if len(batch) < 100:
            return runs
        page += 1


def main():
    repo, number = os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"])
    review, head = int(os.environ["REVIEW_ID"]), os.environ["HEAD_SHA"]
    early = (os.environ["REVIEW_ACTION"] == "submitted" and os.environ["REVIEW_STATE"] == "approved"
             and not gate_passed(check_runs(repo, os.environ["REVIEW_SHA"])))
    failed = False
    if early:
        try:
            api(f"/repos/{repo}/pulls/{number}/reviews/{review}/dismissals", "PUT", {
                "message": "Gate 1 has not passed for this commit yet. Please review after it passes; "
                           "you will be asked automatically.", "event": "DISMISS"})
            print("Early approval dismissed")
        except urllib.error.URLError as e:
            print(f"Could not dismiss the approval: {e}")
            failed = True
    ok = gate_passed(check_runs(repo, head))
    state = review_state(paged(f"/repos/{repo}/pulls/{number}/reviews"), head)
    update_block(repo, number, "stages", stages(ok, state), create=False)
    set_labels(repo, number, labels_for(ok, state))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
