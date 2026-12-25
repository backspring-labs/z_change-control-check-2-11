"""Compare the guarded repository's Releases page with the owner's list of what is there.

    python3 -m change_control.releases                      compare, and print what differs
    python3 -m change_control.releases --report OWNER/NAME  and open an issue there for each
    python3 -m change_control.releases --write              make the list from what is there now
    python3 -m change_control.releases --lead OWNER/NAME    and first, lead each page to its copy there

Anyone who can push a branch to the guarded repository can also write a release page there, and no
setting separates the two. So a page is not prevented, and it is reported: one that isn't on the
list, one that changed and one that is gone. Official releases are published elsewhere.

Exit: 0 compared, whatever was found; 1 the page or the list couldn't be read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from change_control import github, policy
from change_control.rules import named

LIST = Path("releases.json")


def read(listed: Path) -> dict[str, dict[str, str]]:
    return json.loads(listed.read_text(encoding="utf-8"))


def pages(hub: github.GitHub, repository: str) -> dict[str, dict[str, str]]:
    """Each page by its id: its tag, and a digest of what a reader sees or downloads. The count of
    downloads isn't in it. A file's own id is, so one replaced under the same name shows."""
    found = {}
    for row in hub.each(f"/repos/{repository}/releases"):
        files = [[a["id"], a["name"], a["size"], a.get("digest")] for a in row["assets"]]
        seen = [row[k] for k in ("tag_name", "name", "body", "draft", "prerelease")]
        text = json.dumps([*seen, sorted(files, key=str)], sort_keys=True)
        digest = hashlib.sha256(text.encode()).hexdigest()
        found[str(row["id"])] = {"tag": row["tag_name"], "digest": digest}
    return found


def differences(known: dict[str, Any], found: dict[str, Any]) -> list[str]:
    """One line for each page that isn't as the list has it. The line is an issue's title, and names
    the page as it is now, so a page changed again is reported again."""
    lines = []
    for one in sorted({*known, *found}, key=int):
        was, now = known.get(one), found.get(one)
        if was == now:
            continue
        what = "isn't on the list" if was is None else "is gone" if now is None else "has changed"
        at = f" [{now['digest'][:12]}]" if now else ""
        tag = (found[one] if one in found else known[one])["tag"]
        lines.append(f"Release page {one} for {named([tag])} {what}{at}")
    return lines


def report(hub: github.GitHub, where: str, about: str, lines: Iterable[str], owner: int) -> int:
    """Open an issue for each line that has no open one. Closing an issue doesn't settle it: the
    page does, or the owner's list."""
    said = {i["title"] for i in hub.each(f"/repos/{where}/issues", state="open")}
    new = [line for line in lines if line not in said]
    for line in new:
        body = (
            f"The Releases page of {about} isn't as `{LIST}` has it. A page there isn't an official"
            " release. Take the page down, or, if it is yours, run"
            " `python3 -m change_control.releases --write` and commit the list."
        )
        login = hub.get(f"/user/{owner}")["login"]
        hub.post(f"/repos/{where}/issues", {"title": line, "body": body, "assignees": [login]})
    return len(new)


def lead(hub: github.GitHub, repository: str, to: str) -> int:
    """Begin each page with a line that leads to its official copy, once every page has one. A page
    without such a line isn't an official release, and that is how a reader can tell."""
    copies = {
        r["tag_name"]: r["html_url"] for r in hub.each(f"/repos/{to}/releases") if not r["draft"]
    }
    rows = list(hub.each(f"/repos/{repository}/releases"))
    without = [row["tag_name"] for row in rows if row["tag_name"] not in copies]
    if without:
        raise ValueError(f"{to} has no copy of {named(without)}")
    changed = 0
    for row in rows:
        tag, body = row["tag_name"], row["body"] or ""
        line = f"**The official release {tag} is [here]({copies[tag]}).** This page isn't kept up."
        if not body.startswith(line):
            where = f"/repos/{repository}/releases/{row['id']}"
            hub.patch(where, {"body": f"{line}\n\n{body}"})
            changed += 1
    return changed


def main(argv: list[str] | None = None, api: str = github.API) -> int:
    parser = argparse.ArgumentParser(prog="change_control.releases", description=__doc__)
    parser.add_argument("--policy", type=Path, default=Path("policy.toml"))
    parser.add_argument("--list", type=Path, default=LIST)
    parser.add_argument("--report", metavar="OWNER/NAME")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--lead", metavar="OWNER/NAME", help="with --write: the official releases")
    asked = parser.parse_args(argv)
    hub = github.GitHub(os.environ.get("GITHUB_TOKEN", ""), api)
    try:
        rule = policy.parse(asked.policy.read_text(encoding="utf-8"))
        if asked.lead:
            if not asked.write:
                raise ValueError("--lead changes the pages, so the list has to be written after it")
            if lines := differences(read(asked.list), pages(hub, rule.repository)):
                raise ValueError("; ".join(lines))
            print(f"{lead(hub, rule.repository, asked.lead)} pages lead to their official copy now")
        found = pages(hub, rule.repository)
        if asked.write:
            asked.list.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n")
            print(f"{asked.list}: {len(found)} pages")
            return 0
        lines = differences(read(asked.list), found)
        for line in lines:
            print(line)
        if asked.report:
            print(f"{report(hub, asked.report, rule.repository, lines, rule.owner)} new")
    except Exception as error:
        print(f"the Releases page couldn't be compared: {error!r}", file=sys.stderr)
        return 1
    print(f"{len(found)} pages, {len(lines)} not as the list has them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
