"""Judge a pull request, and post the result on its head commit.

    python3 -m change_control judge NUMBER --repository OWNER/NAME [--policy policy.toml]
    python3 -m change_control judge --all  --repository OWNER/NAME [--policy policy.toml]
    python3 -m change_control show NUMBER [--closed] [--policy policy.toml]

``show`` prints the verdict and posts nothing. The token is read from ``GITHUB_TOKEN``.
Exit: 0 judged, whatever the verdict; 1 a pull request couldn't be judged; 2 usage.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from change_control import NAME, facts, github, policy, rules

#: How often a pull request that keeps changing while it is judged is judged again.
ROUNDS = 4
MOVED = "it changed while it was being judged"


class _Result:
    """One result on one commit. It is posted as running before anything is read, so from that
    moment no earlier pass on the commit counts, and a check that dies leaves it blocked."""

    def __init__(self, hub: github.GitHub, repository: str, head: str) -> None:
        self._hub, self._place = hub, f"/repos/{repository}/check-runs"
        body = {"name": NAME, "head_sha": head, "status": "in_progress"}
        self._id = hub.post(self._place, body)["id"]

    def finish(self, verdict: rules.Verdict) -> None:
        title = "This change may go into main" if verdict.passed else "This change is blocked"
        under = os.environ.get("GITHUB_SHA", "")[:12]
        summary = "\n".join(f"- {line[:1].upper()}{line[1:]}." for line in verdict.lines)
        self._hub.patch(
            f"{self._place}/{self._id}",
            {
                "status": "completed",
                "conclusion": "success" if verdict.passed else "failure",
                "output": {
                    "title": title,
                    "summary": summary + (f"\n\nJudged by the policy at `{under}`." * bool(under)),
                },
            },
        )


def _blocked(reason: str) -> rules.Verdict:
    return rules.Verdict(False, (reason,))


def judge(hub: github.GitHub, rule: policy.Policy, number: int) -> rules.Verdict | None:
    """Post the verdict, then read everything again: what was posted has to be what still holds.
    So a review withdrawn while this ran is never left standing under a pass."""
    for _ in range(ROUNDS):
        found = facts.pull(hub, rule, number)
        if found is None:
            return None
        head = found["head"]["sha"]
        result = _Result(hub, rule.repository, head)
        try:
            seen = facts.read(hub, rule, number)
            still = seen is not None and seen.head == head
            verdict = rules.judge(rule, seen) if seen and still else _blocked(MOVED)
        except Exception as error:
            result.finish(_blocked(f"it couldn't be judged: {error}"))
            raise
        result.finish(verdict)
        if still and facts.read(hub, rule, number) == seen:
            return verdict
    verdict = _blocked(f"{MOVED}, {ROUNDS} times over, so it has to be judged again")
    _Result(hub, rule.repository, head).finish(verdict)
    return verdict


def _refuse(hub: github.GitHub, repository: str, numbers: list[int], reason: str) -> None:
    """With no policy there is no rule to judge by, so each pull request is blocked, saying why."""
    for number in numbers:
        head = hub.get(f"/repos/{repository}/pulls/{number}")["head"]["sha"]
        _Result(hub, repository, head).finish(_blocked(reason))


def _numbers(hub: github.GitHub, repository: str, asked: argparse.Namespace) -> list[int]:
    if not asked.all:
        return [asked.number]
    return [p["number"] for p in hub.each(f"/repos/{repository}/pulls", state="open")]


def _report(number: int, verdict: rules.Verdict | None) -> None:
    said = "nothing to judge" if verdict is None else "passes" if verdict.passed else "blocked"
    print(f"#{number}: {said}")
    for line in verdict.lines if verdict else ():
        print(f"  - {line}")


def main(argv: list[str] | None = None, api: str = github.API) -> int:
    parser = argparse.ArgumentParser(prog="change_control", description=__doc__)
    does = parser.add_subparsers(dest="does", required=True)
    for name in ("judge", "show"):
        one = does.add_parser(name)
        one.add_argument("number", type=int, nargs="?")
        one.add_argument("--policy", type=Path, default=Path("policy.toml"))
        one.add_argument("--repository", required=name == "judge")
        one.add_argument("--all" if name == "judge" else "--closed", action="store_true")
    asked = parser.parse_args(argv)
    if (asked.number is None) != getattr(asked, "all", False):
        parser.error("give one pull request's number, or --all to judge")

    hub = github.GitHub(os.environ.get("GITHUB_TOKEN", ""), api)
    try:
        rule = policy.parse(asked.policy.read_text(encoding="utf-8"))
        if asked.repository and asked.repository != rule.repository:
            raise policy.PolicyError(f"the policy is for {rule.repository}, not {asked.repository}")
        known = hub.get(f"/repos/{rule.repository}")["id"]
        if known != rule.repository_id:
            raise policy.PolicyError(
                f"{rule.repository} has the id {known}, and the policy another"
            )
    except (OSError, UnicodeDecodeError, policy.PolicyError) as error:
        print(f"the policy can't be used: {error}", file=sys.stderr)
        if asked.does == "judge":
            numbers = _numbers(hub, asked.repository, asked)
            _refuse(hub, asked.repository, numbers, f"the policy can't be used: {error}")
        return 1

    if asked.does == "show":
        seen = facts.read(hub, rule, asked.number, closed=asked.closed)
        _report(asked.number, rules.judge(rule, seen) if seen else None)
        return 0
    failed = False
    for number in _numbers(hub, rule.repository, asked):
        try:
            _report(number, judge(hub, rule, number))
        except Exception as error:  # one that can't be judged doesn't stop the others
            print(f"#{number}: couldn't be judged: {error!r}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
