# Shared governance

One place for the pull request rules of every repository that calls these workflows.

| Path | What it is |
|---|---|
| `.github/workflows/governance.yml` | CI checks, Gate 1, AI review, title suggestion |
| `.github/workflows/early-review.yml` | Dismisses an approval given before Gate 1 passed |
| `.github/workflows/review-reminder.yml` | Reminds the reviewer after one working day (call it on a schedule) |
| `governance/policy.json`, `governance/checkstyle.xml` | Rules and limits |
| `governance/repos/<name>.json` | Overrides for a repository with its own branch and title conventions |
| `scripts/governance/` | The rules as code, with tests |

The CI jobs expect a Maven project on Java 21.

## Use it in a repository
1. Copy the two caller workflows and `.github/CODEOWNERS` from
   [git-governance-actions](https://github.com/NagarjunaKuchi/git-governance-actions/tree/main/.github).
2. Add `docs/BRANCHING.md`.
3. In the branch ruleset for `main`: require a pull request (1 approval, squash only, dismiss stale approvals,
   approval of the latest push, resolved conversations, **code owner review**) and require the checks
   `governance / gate-1`, `governance / build`, `governance / unit-tests`, `governance / lint`,
   `governance / dependency-scan`, `governance / secret-scan`.

## What people see
One comment per pull request: result, quick links, review tracker, fixes, suggested title and AI review.
Labels such as `gate: failed` show the status in the list. [docs/FIXING.md](docs/FIXING.md) explains each rule.
Comment `/recheck` to run the checks again (copy the `recheck.yml` caller workflow).

## Team dashboard
`governance/repos.json` lists the repositories. The **Team dashboard** workflow writes an issue here each day,
or on demand from the Actions tab. It reads public repositories only.

## Your own bot name (optional)
Create a GitHub App with **Pull requests: Read and write**, install it on the repository, add the variable
`BOT_APP_ID` and the secret `BOT_PRIVATE_KEY`, and pass the secret in the caller workflow.

## SonarQube (optional)
Off by default. To switch it on for a repository:
1. Create the project in SonarQube Cloud and turn **Automatic Analysis** off.
2. Add the repository secret `SONAR_TOKEN`.
3. Add repository variables `SONAR_ENABLED` = `true` and `SONAR_ORGANIZATION`. `SONAR_PROJECT_KEY` is only
   needed if the key is not `<owner>_<repository>`. For your own SonarQube server set `SONAR_HOST_URL`.
4. Pass the secret in the caller workflow:
   ```yaml
       secrets:
         SONAR_TOKEN: ${{ secrets.SONAR_TOKEN }}
   ```
5. After a successful run, add `governance / sonar` to the required checks.

Pull requests from forks get no secrets, so the analysis fails for them.

Protect `main` of this repository too: a change here changes the rules everywhere.

## Limits
- A repository's own caller files can be edited in a pull request. Code owner review is what stops that.
- A pull request can also weaken the build itself, for example by skipping tests in `pom.xml`. Reviewers must look.
