#!/usr/bin/env python3
"""Extract one version's section from CHANGELOG.md as the release body.

release.yml runs this with the tag's version (without the `v` prefix) and
uses the output as the Release body. The section starts at `## [<version>]`
and runs to the next `## [` heading (or the end of the file). The heading
line itself is not part of the body because the Release title already
carries the tag. A version with no section exits with 1, so a tag without
its CHANGELOG section fails instead of publishing an empty body.

The body is written to stdout as UTF-8 bytes. On a runner whose stdout
defaults to a legacy code page (for example, a captured pipe on Windows),
writing text could raise UnicodeEncodeError; writing bytes keeps the body
identical on every runner.
"""
import re
import sys
from pathlib import Path


def extract(text: str, version: str) -> str:
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.fullmatch(rf"## \[{re.escape(version)}\]( - .*)?", line):
            start = i + 1
            break
    if start is None:
        return ""
    out = []
    for line in lines[start:]:
        if line.startswith("## ["):
            break
        out.append(line)
    return "\n".join(out).strip() + "\n"


def main(argv: list) -> int:
    if len(argv) != 2:
        print("usage: extract_changelog.py <version>", file=sys.stderr)
        return 2
    changelog = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
    body = extract(changelog.read_text(encoding="utf-8"), argv[1])
    if not body:
        print(f"no '## [{argv[1]}]' section in CHANGELOG.md - cut the tag "
              "only after the section exists", file=sys.stderr)
        return 1
    # UTF-8 bytes, not str: sys.stdout's encoding follows the runner's
    # locale, and the body may not be encodable there
    sys.stdout.buffer.write(body.encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
