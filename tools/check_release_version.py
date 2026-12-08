#!/usr/bin/env python3
"""check_release_version.py — verify that the tag version matches the artifacts.

    python tools/check_release_version.py --tag v0.2.0 --dist dist

- The tag has the form `v<version>` (for example, v0.2.0).
- `<name>-<version>-py3-none-any.whl` and `<name>-<version>.tar.gz` exist in
  dist/, where <name> is the project name from pyproject.toml with `-`
  replaced by `_` (override with `--name`).
- No other version number is mixed into dist/.

The same check also runs on rehearsal runs.

Exit codes: 0 = match / 1 = mismatch / 2 = usage error
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def project_prefix(name=None):
    """Return the file-name prefix of the artifacts (`sieve_probe`)."""
    if name is None:
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^name = "([^"]+)"', text, re.M)
        if not m:
            raise ValueError("no project name in pyproject.toml")
        name = m.group(1)
    return re.sub(r"[-_.]+", "_", name).lower()


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--dist", required=True)
    parser.add_argument("--name", default=None)
    args = parser.parse_args(argv)

    m = re.fullmatch(r"v(\d+\.\d+\.\d+)", args.tag)
    if not m:
        print(f"tag '{args.tag}' is not in the v<version> form",
              file=sys.stderr)
        return 2
    version = m.group(1)

    dist = Path(args.dist)
    if not dist.is_dir():
        print(f"dist folder not found: {dist}", file=sys.stderr)
        return 2

    prefix = project_prefix(args.name)
    wheel = dist / f"{prefix}-{version}-py3-none-any.whl"
    sdist = dist / f"{prefix}-{version}.tar.gz"
    missing = [p.name for p in (wheel, sdist) if not p.exists()]
    if missing:
        print("missing artifacts for tag version "
              f"{version}: {', '.join(missing)}", file=sys.stderr)
        return 1

    others = []
    for p in sorted(dist.iterdir()):
        for v in re.findall(rf"{re.escape(prefix)}-(\d+\.\d+\.\d+)", p.name):
            if v != version:
                others.append(p.name)
    if others:
        print(f"unexpected versioned artifacts in dist: {others}",
              file=sys.stderr)
        return 1

    print(f"version match ok: tag v{version} == dist artifacts")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
