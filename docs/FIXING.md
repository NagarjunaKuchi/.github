# How to fix a failed check

Comment `/recheck` on the pull request to run the checks again.

## branch-name
Name the branch `type/GH-<issue>-short-description`.

```
feature/GH-12-add-discount
```

## branch-age
The branch is too old. Start a new branch from `main` and move your change over. Limits: feature 5 days, bugfix 3, hotfix 1.

## branch-strategy-doc
Add `docs/BRANCHING.md` to the target branch.

## branch-protection
A repository setting: the ruleset for `main` must require a pull request and status checks.

## ticket-reference
The branch name must carry the issue number.

```
feature/GH-12-add-discount
```

## ticket-exists
Use the number of an **open** issue in this repository.

## ticket-commits
Put the ticket in every commit message.

```
feat(GH-12): add discount
```

## description-sections
Fill in every heading of the template: What, Why, Implementation, How to test, Acceptance criteria (a checklist), Evidence.

```
- [x] discount applies above 10 items
```

## size-limit
Keep a pull request within 400 changed lines and 10 files. Split larger work.

## commit-pr-title
Write `type(TICKET): summary`, with at least 10 characters of summary.

```
feat(GH-12): add bulk discount
```

## ticket-linked
The description must link the issue named in the branch. Use `Closes`, or `Refs` if work continues after the merge.

```
Closes #12
```

## commit-title-matches-change
The summary must share a meaningful word with a commit subject or a changed file name.

```
feat(GH-12): add bulk discount
```

## commit-squash
A repository setting: allow squash merging only in the ruleset.

## ci-build
Open the log from the report, then reproduce it locally.

```
mvn -DskipTests package
```

## ci-unit-tests
Fix the failing test or the code.

```
mvn verify
```

## ci-lint
Each problem is marked on its line under **Files changed**.

## ci-dependency-scan
Upgrade the dependency named in the log to a fixed version.

## ci-secret-scan
Remove the secret **and replace it**: it stays in the branch history. Then push a clean branch.

## ci-sonar
Open the SonarQube link in the report and fix what failed the quality gate. New code usually needs tests.

## ai-disclosure
Tick exactly one box in the description.

```
- [x] AI assisted
```
