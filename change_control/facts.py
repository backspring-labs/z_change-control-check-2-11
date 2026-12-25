"""What GitHub says about one pull request, read from GitHub alone.

The pull request gives its number and nothing else. Who wrote it, who pushed each commit, what it
touches and who approved which commit all come from GitHub's own records.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from change_control.github import GitHub, Unreadable
from change_control.policy import Policy

#: Seconds before each further reading, when the pull request moved while it was being read or
#: GitHub's record of pushes hasn't caught up with it.
WAITS = (2, 4, 8)
CREATED, DELETED = "branch_creation", "branch_deletion"


@dataclass(frozen=True)
class File:
    path: str
    old_path: str | None = None


@dataclass(frozen=True)
class Commit:
    sha: str
    #: The account GitHub knows by the author line's address, or None when it knows none.
    author: int | None


@dataclass(frozen=True)
class Push:
    """One row of the branch's activity: who moved it, and from which commit to which."""

    actor: int | None
    kind: str
    before: str
    after: str


@dataclass(frozen=True)
class Review:
    id: int
    reviewer: int | None
    state: str
    commit: str | None
    at: str


@dataclass(frozen=True)
class Facts:
    number: int
    author: int | None
    head: str
    branch: str
    from_fork: bool
    files: tuple[File, ...]
    files_changed: int
    #: The commit the files are listed for. GitHub can still be listing an earlier one's.
    files_of: str
    commits: tuple[Commit, ...]
    commits_total: int
    #: Newest first. Empty for a fork, which can't be read this way.
    pushes: tuple[Push, ...]
    reviews: tuple[Review, ...]
    #: Other open pull requests into the same base, on the same commit.
    sharing: tuple[int, ...]

    @property
    def paths(self) -> tuple[str, ...]:
        """Every path it touches, a renamed file's old one included."""
        both = [p for f in self.files for p in (f.path, f.old_path) if p is not None]
        return tuple(dict.fromkeys(both))


def _id(account: Any) -> int | None:
    """An account's id. A deleted account reads as none, which is nobody's."""
    return account["id"] if account else None


def pull(github: GitHub, policy: Policy, number: int, *, closed: bool = False) -> Any | None:
    """The pull request, or None when it is closed or isn't into main: nothing to judge."""
    found = github.get(f"/repos/{policy.repository}/pulls/{number}")
    if found["base"]["ref"] != policy.base or (found["state"] != "open" and not closed):
        return None
    return found


def _pushes(rows: Iterable[Any]) -> tuple[Push, ...]:
    """The branch's record. A merged change's branch is gone, so its record opens with that."""
    found = [Push(_id(r["actor"]), r["activity_type"], r["before"], r["after"]) for r in rows]
    return tuple(found[1:] if found and found[0].kind == DELETED else found)


def _once(github: GitHub, policy: Policy, number: int, closed: bool) -> Facts | None:
    found = pull(github, policy, number, closed=closed)
    if found is None:
        return None
    place, head = f"/repos/{policy.repository}", found["head"]["sha"]
    # A fork that was deleted reads as no repository at all, which isn't this one either.
    from_fork = (found["head"]["repo"] or {}).get("id") != policy.repository_id
    branch = found["head"]["ref"]
    files = list(github.each(f"{place}/pulls/{number}/files"))
    # A removed file is listed at the commit it was removed from, since the head doesn't have it.
    kept = [f for f in files if f["status"] != "removed"]
    listed_for = {f["contents_url"].rpartition("ref=")[2] for f in kept}
    return Facts(
        number=number,
        author=_id(found["user"]),
        head=head,
        branch=branch,
        from_fork=from_fork,
        files=tuple(File(f["filename"], f.get("previous_filename")) for f in files),
        files_changed=found["changed_files"],
        files_of=next(iter(listed_for - {head}), head),
        commits=tuple(
            Commit(c["sha"], _id(c["author"]))
            for c in github.each(f"{place}/pulls/{number}/commits")
        ),
        commits_total=found["commits"],
        pushes=()
        if from_fork
        else _pushes(github.each(f"{place}/activity", ref=f"refs/heads/{branch}")),
        reviews=tuple(
            Review(r["id"], _id(r["user"]), r["state"], r["commit_id"], r.get("submitted_at") or "")
            for r in github.each(f"{place}/pulls/{number}/reviews")
        ),
        sharing=tuple(
            p["number"]
            for p in github.each(f"{place}/pulls", state="open", base=policy.base)
            if p["head"]["sha"] == head and p["number"] != number
        ),
    )


def _settled(facts: Facts) -> bool:
    """Whether GitHub's lists have caught up with the pull request's own head commit."""
    pushed = facts.from_fork or (bool(facts.pushes) and facts.pushes[0].after == facts.head)
    return pushed and facts.files_of == facts.head


def read(github: GitHub, policy: Policy, number: int, *, closed: bool = False) -> Facts | None:
    """The facts, or None when there is nothing to judge. A reading taken before GitHub's lists
    caught up is taken again. The last one is returned as it is, and the rules refuse it."""
    try:
        for wait in (*WAITS, None):
            facts = _once(github, policy, number, closed)
            if facts is None or _settled(facts) or wait is None:
                return facts
            time.sleep(wait)
    except (KeyError, TypeError, AttributeError) as error:
        raise Unreadable(
            f"GitHub's answer isn't in the shape this check reads: {error!r}"
        ) from None
    raise AssertionError("unreachable")
