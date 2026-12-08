#!/usr/bin/env python3
"""check_release_assets.py — verify that the Release assets are complete.

Two modes:

    python tools/check_release_assets.py --assets-dir release-assets

        The folder that is about to be attached holds exactly one wheel,
        exactly one sdist and SHA256SUMS.txt, and no other artifact of the
        project.

    python tools/check_release_assets.py --release-json releases.json --tag v0.0.1

        The JSON is the response of the GitHub API for the releases of the
        repository. The release of the tag exists, is a draft, and has the
        wheel, the sdist and SHA256SUMS.txt attached (each exactly once).

`<name>` in the file names is the project name from pyproject.toml with `-`
replaced by `_` (override with `--name`). Both modes also run on rehearsal
runs where the second one is skipped because no Release is created.

Exit codes: 0 = complete / 1 = missing, duplicated or extra / 2 = usage error
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUMS = "SHA256SUMS.txt"


def project_prefix(name=None):
    if name is None:
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^name = "([^"]+)"', text, re.M)
        if not m:
            raise ValueError("no project name in pyproject.toml")
        name = m.group(1)
    return re.sub(r"[-_.]+", "_", name).lower()


def problems_for(names, prefix):
    """Return a list of problems for a collection of asset names."""
    names = sorted(names)
    wheels = [n for n in names if n.startswith(prefix + "-")
              and n.endswith(".whl")]
    sdists = [n for n in names if n.startswith(prefix + "-")
              and n.endswith(".tar.gz")]
    problems = []
    if len(wheels) != 1:
        problems.append(f"wheel is missing or duplicated (found "
                        f"{len(wheels)}): {', '.join(wheels)}")
    if len(sdists) != 1:
        problems.append(f"sdist is missing or duplicated (found "
                        f"{len(sdists)}): {', '.join(sdists)}")
    if names.count(SUMS) != 1:
        problems.append(f"{SUMS} is missing or duplicated")
    extra = [n for n in names if n.startswith(prefix + "-")
             and n not in wheels and n not in sdists]
    if extra:
        problems.append(f"unexpected artifacts: {', '.join(extra)}")
    return problems, wheels, sdists


def report(problems, wheels, sdists, where):
    if problems:
        for line in problems:
            print(f"release assets problem ({where}): {line}",
                  file=sys.stderr)
        return 1
    print(f"release assets ok ({where}): {wheels[0]} + {sdists[0]} + {SUMS}")
    return 0


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets-dir")
    parser.add_argument("--release-json")
    parser.add_argument("--tag")
    parser.add_argument("--name", default=None)
    args = parser.parse_args(argv)
    if bool(args.assets_dir) == bool(args.release_json):
        print("give exactly one of --assets-dir and --release-json",
              file=sys.stderr)
        return 2
    prefix = project_prefix(args.name)

    if args.assets_dir:
        folder = Path(args.assets_dir)
        if not folder.is_dir():
            print(f"assets folder not found: {folder}", file=sys.stderr)
            return 2
        names = [p.name for p in folder.iterdir() if p.is_file()]
        problems, wheels, sdists = problems_for(names, prefix)
        return report(problems, wheels, sdists, "staged files")

    if not args.tag:
        print("--release-json needs --tag", file=sys.stderr)
        return 2
    path = Path(args.release_json)
    if not path.is_file():
        print(f"release listing not found: {path}", file=sys.stderr)
        return 2
    try:
        releases = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"release listing is not JSON: {exc}", file=sys.stderr)
        return 2
    matches = [r for r in releases if r.get("tag_name") == args.tag]
    if len(matches) != 1:
        print(f"release assets problem (draft Release): expected one release "
              f"for {args.tag}, found {len(matches)}", file=sys.stderr)
        return 1
    release = matches[0]
    problems, wheels, sdists = problems_for(
        [a.get("name", "") for a in release.get("assets", [])], prefix)
    if not release.get("draft"):
        problems.append("the release is not a draft")
    return report(problems, wheels, sdists, "draft Release")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
