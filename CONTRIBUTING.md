# Contributing

## Branches

| Branch | For | Start from | Merge into |
|---|---|---|---|
| `main` | Released code only | | |
| `develop` | Development | | `main` |
| `hot-fix/<name>` | Urgent fixes to a release | `main` | `main`, then `develop` |

## Versions

Versions are `v<major>.<minor>.<patch>`. The number is in the `VERSION` file, without the `v`.

| Pull request into `main` from | Change | Example |
|---|---|---|
| `develop`, with new features | minor + 1, patch 0 | 2.1.3 → 2.2.0 |
| `develop`, when users must redo their setup or configs | major + 1, minor and patch 0 | 2.1.3 → 3.0.0 |
| `hot-fix/<name>` | patch + 1 | 2.1.3 → 2.1.4 |

CI refuses any other version, and pull requests into `main` from other branches.

## Release

1. Set the new number in `VERSION`, on `develop` or the hot-fix branch.
2. Open a pull request into `main`. Its description becomes the release notes.
3. When the checks pass, choose **Create a merge commit**. Squashing or rebasing makes `main` and `develop` drift apart, and later releases conflict.

Merging creates the tag and the GitHub release. Then bring `develop` up to date, above all after a hot-fix:

```bash
git switch develop
git pull
git fetch origin
git merge origin/main
git push
```

If `VERSION` conflicts, keep the higher number.

## Tests

```bash
python -m unittest discover -s tests -t .
```
