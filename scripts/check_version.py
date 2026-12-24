"""Check that a pull request into main carries the right version number.

    python scripts/check_version.py <branch> <version on main> <new version>

A hot-fix raises patch by 1. A release from develop raises minor or major by 1
and sets what follows to 0. The version on main is empty before the first release.
"""

import re
import sys


def allowed_versions(branch: str, old: str) -> list[str]:
    """The versions that branch may release after old."""
    major, minor, patch = map(int, old.split("."))
    if branch == "develop":
        return [f"{major}.{minor + 1}.0", f"{major + 1}.0.0"]
    if re.fullmatch(r"hot-fix(/.+)?", branch):
        return [f"{major}.{minor}.{patch + 1}"]
    raise ValueError(f"Only develop and hot-fix/<name> are merged into main, not {branch}")


def check(branch: str, old: str, new: str) -> None:
    """Raise ValueError if branch must not release new after old."""
    if not old:
        if branch != "develop" or not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.0", new):
            raise ValueError("The first release must come from develop, as <major>.<minor>.0")
        return
    allowed = allowed_versions(branch, old)
    if new not in allowed:
        raise ValueError(
            f"VERSION is {new or 'empty'}, but {branch} must change {old} to {' or '.join(allowed)}"
        )


if __name__ == "__main__":
    try:
        check(*(arg.strip() for arg in sys.argv[1:]))
    except ValueError as e:
        sys.exit(str(e))
