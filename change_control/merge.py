"""Merge one routine change, under the owner's grant.

    python3 -m change_control.merge NUMBER --here OWNER/CHECK

The grant is the `[grant]` of `policy.toml` on this repository's main. With none, nothing merges.
A change is merged when it passes the check's own rules at this moment, the grant covers all of its
paths, and every check that main requires has passed on its head commit. GitHub gets that commit's
id with the merge, so it refuses a branch that has moved.

``GITHUB_TOKEN`` is this program's own identity's, in the guarded repository. ``HERE_TOKEN`` reads
this one. Exit: 0 merged; 1 not merged, saying why; 2 usage.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from typing import Any

from change_control import NAME, facts, github, policy, rules

#: How a required check may end. GitHub's own protection takes these too: a change to documents
#: alone skips some.
PASSED = frozenset({"success", "neutral", "skipped"})


class Refused(RuntimeError):
    """The change isn't one that this may merge."""


def newest(here: github.GitHub, name: str) -> str:
    return here.get(f"/repos/{name}/commits/main")["sha"]


def required(hub: github.GitHub, rule: policy.Policy, head: str) -> dict[str, str]:
    """How each check that main requires ended on this commit, from the App main takes it from."""
    place = f"/repos/{rule.repository}"
    protection = hub.get(f"{place}/branches/{rule.base}")["protection"]
    wanted = protection.get("required_status_checks", {}).get("checks", [])
    if NAME not in [check["context"] for check in wanted]:
        raise Refused(f"{rule.base} doesn't require `{NAME}`")
    last: dict[tuple[str, int], Any] = {}
    for run in hub.each(f"{place}/commits/{head}/check-runs", within="check_runs"):
        key = (run["name"], run["app"]["id"])
        last[key] = max(run, last.get(key, run), key=lambda one: one["id"])
    ended = {}
    for check in wanted:
        run = last.get((check["context"], check["app_id"]))
        how = "missing" if run is None else run["conclusion"] or "still running"
        ended[check["context"]] = how
    return ended


def against(verdict: rules.Verdict, ended: dict[str, str]) -> list[str]:
    """Every reason not to merge it."""
    why = [] if verdict.routine else list(verdict.lines)
    if verdict.passed and why:
        why.insert(0, "the grant doesn't cover it")
    for name, how in ended.items():
        if how not in PASSED or (name == NAME and how != "success"):
            why.append(f"`{name}` is {how}")
    return why


def record(
    rule: policy.Policy, seen: facts.Facts, ended: dict[str, str], name: str, at: str
) -> str:
    """What the merge leaves on main, in the merged commit itself."""

    def who(account: int) -> str:
        return f"{rule.label(account)} (account {account})"

    author = rule.identities[seen.author or 0]
    approved = [who(r) for r in author.reviewers if rules.unapproved(rule, seen, r) is None]
    return "\n".join(
        (
            "Merged by a program, under the owner's grant.",
            "",
            f"Change: #{seen.number} at {seen.head}",
            f"Written by: {who(author.id)}",
            f"Approved on that commit by: {', '.join(approved)}",
            f"Checks: {', '.join(f'{check} {how}' for check, how in sorted(ended.items()))}",
            f"Grant: policy.toml of {name} at {at}",
            f"Time: {datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC",
        )
    )


def merge(hub: github.GitHub, here: github.GitHub, name: str, number: int) -> str:
    """Merge it, and give the record. What the owner can take back is read last: the reviews, and
    then whether the policy is still main's."""
    at = newest(here, name)
    rule = policy.parse(here.raw(f"/repos/{name}/contents/policy.toml?ref={at}").decode())
    if not rule.routine:
        raise Refused("the owner has given no grant")
    found = facts.pull(hub, rule, number)
    if found is None:
        raise Refused(f"it isn't an open change into {rule.base}")
    ended = required(hub, rule, found["head"]["sha"])
    seen = facts.read(hub, rule, number)
    if seen is None or seen.head != found["head"]["sha"]:
        raise Refused("it changed while it was read")
    if why := against(rules.judge(rule, seen), ended):
        raise Refused("; ".join(why))
    if newest(here, name) != at:
        raise Refused("the policy changed while this ran")
    text, place = record(rule, seen, ended, name, at), f"/repos/{rule.repository}/pulls/{number}"
    body = {"sha": seen.head, "merge_method": "squash", "commit_message": text}
    try:
        hub.put(f"{place}/merge", body)
    except github.Unreadable as error:
        # GitHub can merge it and then fail to say so.
        if not hub.get(place).get("merged"):
            raise Refused(f"GitHub refused it: {github.words(error)}") from None
    return text


def main(argv: list[str] | None = None, api: str = github.API) -> int:
    parser = argparse.ArgumentParser(prog="change_control.merge", description=__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--here", required=True, help="this repository, as OWNER/NAME")
    asked = parser.parse_args(argv)
    hub, here = (github.GitHub(os.environ.get(k, ""), api) for k in ("GITHUB_TOKEN", "HERE_TOKEN"))
    try:
        text = merge(hub, here, asked.here, asked.number)
    except (Refused, policy.PolicyError, github.Unreadable) as error:
        print(f"#{asked.number} isn't merged: {error}", file=sys.stderr)
        return 1
    print(f"#{asked.number} is merged\n\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
