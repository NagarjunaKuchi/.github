# Shared governance

One place for the pull request rules of every repository that calls these workflows.

| Path | What it is |
|---|---|
| `.github/workflows/governance.yml` | CI checks, Gate 1, AI review, title suggestion |
| `.github/workflows/early-review.yml` | Dismisses an approval given before Gate 1 passed |
| `governance/policy.json`, `governance/checkstyle.xml` | Rules and limits |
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

Protect `main` of this repository too: a change here changes the rules everywhere.

## Limits
- A repository's own caller files can be edited in a pull request. Code owner review is what stops that.
- A pull request can also weaken the build itself, for example by skipping tests in `pom.xml`. Reviewers must look.
