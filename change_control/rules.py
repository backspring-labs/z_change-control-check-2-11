"""The rules: a pure function of the policy and of what GitHub said."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from change_control.facts import CREATED, Facts, Review
from change_control.policy import IMPLEMENTER, LANE, Identity, Policy, Refresh, matches

#: A review in one of these states says nothing for or against the change.
NOT_A_WORD = frozenset({"COMMENTED", "PENDING"})


@dataclass(frozen=True)
class Verdict:
    passed: bool
    #: What it rests on when it passes, and everything that blocks it when it doesn't.
    lines: tuple[str, ...]
    #: Whether the owner's grant covers it, so that `merge.py` may merge it.
    routine: bool = False


def named(paths: Iterable[str], most: int = 5) -> str:
    """The paths, for a reader. Whoever wrote the change chose them, so nothing in one can end the
    quoting or start a line of its own in the posted result."""
    listed = sorted("".join(c if c.isprintable() and c != "`" else "?" for c in p) for p in paths)
    more = f" and {len(listed) - most} more" if len(listed) > most else ""
    return ", ".join(f"`{p}`" for p in listed[:most]) + more


def _last_word(facts: Facts, who: int) -> Review | None:
    said = [r for r in facts.reviews if r.reviewer == who and r.state not in NOT_A_WORD]
    return max(said, key=lambda r: (r.at, r.id), default=None)


def unapproved(policy: Policy, facts: Facts, who: int) -> str | None:
    """Why this account's approval of this exact commit isn't there, or None when it is."""
    label, word = policy.label(who), _last_word(facts, who)
    if who == facts.author:
        return f"{label} wrote it, and an author can't approve their own change"
    if word is None:
        return f"{label} hasn't approved it"
    if word.state != "APPROVED":
        return f"{label}'s last word on it is {word.state.lower().replace('_', ' ')}"
    if word.commit != facts.head:
        approved = (word.commit or "no commit")[:8]
        return f"{label} approved {approved}, and it is at {facts.head[:8]} now"
    return None


def _pushed_by(policy: Policy, facts: Facts, pusher: int | None) -> list[str]:
    """Every push to the branch is the one account's. The record is followed from the head commit
    back to the branch's creation, and a break in it is refused."""
    blocks, at = [], facts.head
    for push in facts.pushes:
        if push.after != at:
            blocks.append(f"GitHub's record doesn't say how {at[:8]} came to this branch")
            return blocks
        if push.actor != pusher:
            blocks.append(
                f"{policy.label(push.actor)} put {push.after[:8]} on this branch, and only"
                f" {policy.label(pusher)} may"
            )
        if push.kind == CREATED:
            return blocks
        at = push.before
    blocks.append("GitHub's record of who pushed doesn't reach this branch's start")
    return blocks


def _outside(
    policy: Policy, facts: Facts, identity: Identity, refresh: Refresh | None
) -> list[str]:
    """An implementer's limits: its branch, its paths and its commits' author lines."""
    blocks = []
    if refresh:
        writer = refresh.pusher
        wrong = [p for p in facts.paths if not matches(refresh.allowed, p, any_case=False)]
    else:
        writer = identity.id
        if not facts.branch.startswith(identity.branch):
            blocks.append(
                f"its branch isn't one of {identity.label}'s, which start `{identity.branch}`"
            )
        if identity.allowed:
            wrong = [p for p in facts.paths if not matches(identity.allowed, p, any_case=False)]
        else:
            wrong = [p for p in facts.paths if matches(identity.forbidden, p, any_case=True)]
    if wrong:
        blocks.append(f"{identity.label} may not touch {named(wrong)}")
    others = {c.author for c in facts.commits} - {writer}
    if others:
        names = ", ".join(sorted(policy.label(a) for a in others))
        blocks.append(f"a commit's author line names {names}")
    if len(facts.commits) != facts.commits_total:
        blocks.append(f"GitHub lists {len(facts.commits)} of its {facts.commits_total} commits")
    return blocks


def judge(policy: Policy, facts: Facts) -> Verdict:
    identity = policy.identities.get(facts.author) if facts.author is not None else None
    implementer = identity if identity and identity.role == IMPLEMENTER else None
    lane = identity is not None and identity.role == LANE
    owners = facts.author == policy.owner
    protected = [p for p in facts.paths if matches(policy.protected, p, any_case=True)]
    # The owner's grant covers a change when it covers every path, and the owner hasn't objected.
    beyond = [p for p in facts.paths if not matches(policy.routine, p, any_case=False)]
    word = _last_word(facts, policy.owner)
    objected = word is not None and word.state == "CHANGES_REQUESTED"
    ours = implementer is not None and not facts.from_fork and bool(facts.paths)
    routine = ours and not (protected or beyond or objected)
    refresh = policy.refresh
    if refresh and not (facts.author == refresh.author and facts.branch.startswith(refresh.branch)):
        refresh = None

    blocks: list[str] = []
    if facts.files_of != facts.head:
        blocks.append(f"GitHub still lists the files of {facts.files_of[:8]}, an earlier commit")
    if len(facts.files) != facts.files_changed:
        blocks.append(f"GitHub lists {len(facts.files)} of its {facts.files_changed} changed files")
    if facts.sharing:
        numbers = ", ".join(f"#{n}" for n in facts.sharing)
        blocks.append(f"the same commit is also open into {policy.base} as {numbers}")
    if (owners or lane or implementer) and not facts.from_fork:
        blocks += _pushed_by(policy, facts, refresh.pusher if refresh else facts.author)

    if implementer:
        blocks += _outside(policy, facts, implementer, refresh)
        missing = [m for r in implementer.reviewers if (m := unapproved(policy, facts, r))]
        if len(missing) == len(implementer.reviewers):
            blocks.append(f"it needs a reviewing identity's approval: {'; '.join(missing)}")

    why = []
    if facts.from_fork:
        why.append("it comes from a fork, and GitHub doesn't show who pushed there")
    elif not owners and not lane and not routine:
        why.append(f"its author is {policy.label(facts.author)}")
        if implementer and policy.routine and beyond:
            why.append(f"the owner's grant doesn't cover {named(beyond)}")
    if protected and not owners:
        why.append(f"it touches {named(protected)}")
    if why and (no := unapproved(policy, facts, policy.owner)):
        blocks.append(f"it needs the owner's approval, because {' and '.join(why)}: {no}")

    if blocks:
        return Verdict(False, tuple(blocks))
    if why:
        rests = "the owner approved this commit" + (
            ", and so did a reviewing identity" * bool(implementer)
        )
    elif owners:
        rests = "it is the owner's own"
    elif routine:
        rests = "a reviewing identity approved this commit, and the owner's grant covers its paths"
    else:
        rests = f"it is {policy.label(facts.author)}'s, on no protected path"
    return Verdict(True, (rests,), routine)
