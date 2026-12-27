"""Runs the pull request checks again when someone comments /recheck."""
import os
import sys

from gate import api


def main():
    repo, number = os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"])
    head = api(f"/repos/{repo}/pulls/{number}")["head"]["sha"]
    runs = api(f"/repos/{repo}/actions/workflows/governance.yml/runs?head_sha={head}&event=pull_request")
    runs = runs["workflow_runs"]
    if not runs:
        reply = "There is no earlier run for the newest commit. Push a commit or edit the pull request."
    else:
        latest = max(runs, key=lambda r: r["run_number"])
        if latest["status"] != "completed":
            reply = f"The checks are [already running]({latest['html_url']})."
        else:
            api(f"/repos/{repo}/actions/runs/{latest['id']}/rerun", "POST", {})
            reply = f"\U0001f501 Running the [checks]({latest['html_url']}) again."
    api(f"/repos/{repo}/issues/{number}/comments", "POST", {"body": reply})
    return 0


if __name__ == "__main__":
    sys.exit(main())
