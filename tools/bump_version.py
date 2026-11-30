"""Set the app's version and add a changelog entry.

    python3 tools/bump_version.py 0.2.0 "What changed"

The version lives in one place, atalaya/config.yaml: Home Assistant reads it
there and the server reads it from the same file. Run by the Release workflow;
it uses only the standard library so it needs no setup there.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_VERSION_LINE = re.compile(r'^version: "(\d+\.\d+\.\d+)"$', re.MULTILINE)
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def parse(version: str) -> tuple[int, int, int]:
    if not _SEMVER.match(version):
        raise ValueError(f"{version!r} is not a version like 1.2.3")
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def current_version(root: Path = ROOT) -> str:
    match = _VERSION_LINE.search((root / "atalaya" / "config.yaml").read_text())
    if match is None:
        raise ValueError('atalaya/config.yaml has no `version: "x.y.z"` line')
    return match.group(1)


def bump(version: str, notes: str, root: Path = ROOT) -> None:
    notes = " ".join(notes.split())
    if not notes:
        raise ValueError("say what changed")
    before = current_version(root)
    if parse(version) <= parse(before):
        raise ValueError(f"{version} is not higher than the current {before}")

    config = root / "atalaya" / "config.yaml"
    config.write_text(_VERSION_LINE.sub(f'version: "{version}"', config.read_text(), count=1))

    changelog = root / "atalaya" / "CHANGELOG.md"
    title, _, rest = changelog.read_text().partition("\n")
    changelog.write_text(f"{title}\n\n## {version}\n\n- {notes}\n\n{rest.lstrip()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        bump(sys.argv[1], sys.argv[2])
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"atalaya {sys.argv[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
