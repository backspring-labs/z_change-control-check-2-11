"""The policy: who may change the repository, and what each change needs.

An identity is an account's numeric id. Names are labels for a reader and decide nothing.

**It fails closed.** A key that is missing, a key this file doesn't know and a value that can't mean
what it says each raise :class:`PolicyError`, and a check with no policy passes nothing.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

SCHEMA = 1
LANE, IMPLEMENTER, REVIEWER = "lane", "implementer", "reviewer"
#: Protected whatever the policy says: what runs on a pull request, and what starts this check.
ALWAYS_PROTECTED = (".github/**",)


class PolicyError(ValueError):
    """The policy is missing, or doesn't say what the check needs."""


@dataclass(frozen=True)
class Identity:
    id: int
    label: str
    role: str
    #: An implementer's: the start of its branches' names, and the paths it may or may not touch.
    branch: str = ""
    allowed: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()
    #: An implementer's: whose approval its changes need, beside the owner's.
    reviewers: tuple[int, ...] = ()


@dataclass(frozen=True)
class Refresh:
    """The one case where a workflow's push is accepted: the weekly dependency refresh."""

    branch: str
    author: int
    pusher: int
    allowed: tuple[str, ...]


@dataclass(frozen=True)
class Policy:
    repository: str
    repository_id: int
    base: str
    owner: int
    protected: tuple[str, ...]
    #: The checks a release's commit has to have passed, by the names GitHub Actions posts.
    release_checks: tuple[str, ...]
    identities: Mapping[int, Identity]
    refresh: Refresh | None = None
    #: The owner's grant: the paths of an implementer's change that a program may merge once a
    #: reviewer approved it (``merge.py``). Empty while the policy has no `[grant]`.
    routine: tuple[str, ...] = ()

    def label(self, account: int | None) -> str:
        if account is None:
            return "no account GitHub knows"
        if account == self.owner:
            return "the owner"
        known = self.identities.get(account)
        return known.label if known else f"an account the policy doesn't name (id {account})"


def _regex(pattern: str) -> str:
    below = pattern.endswith("/**")
    rest, out = pattern[:-3] if below else pattern, []
    while rest:
        for mark, meaning in (("**/", "(?:.*/)?"), ("**", ".*"), ("*", "[^/]*"), ("?", "[^/]")):
            if rest.startswith(mark):
                out.append(meaning)
                rest = rest[len(mark) :]
                break
        else:
            out.append(re.escape(rest[0]))
            rest = rest[1:]
    return "".join(out) + ("(?:/.*)?" if below else "")


def matches(patterns: Iterable[str], path: str, *, any_case: bool) -> bool:
    """Whether a pattern covers the path. ``dir/**`` is ``dir`` itself and everything below it, and
    ``*`` stays within one name. What forbids is read in any case (``any_case``), and what allows is
    read exactly, so a doubt about letters never lets a path through."""
    flags = re.DOTALL | (re.IGNORECASE if any_case else 0)
    return any(re.fullmatch(_regex(p), path, flags) for p in patterns)


class _Table:
    """One table of the policy, read key by key. What is left over at the end is refused."""

    def __init__(self, raw: Any, where: str) -> None:
        if not isinstance(raw, dict):
            raise PolicyError(f"{where} isn't a table")
        self._left, self._where = dict(raw), where

    def take(self, key: str, kind: type, *, default: Any = None) -> Any:
        if key not in self._left:
            if default is not None:
                return default
            raise PolicyError(f"{self._where} has no `{key}`")
        value = self._left.pop(key)
        if not isinstance(value, kind) or isinstance(value, bool):
            raise PolicyError(f"{self._where}: `{key}` isn't a {kind.__name__}")
        if value in ("", []):
            raise PolicyError(f"{self._where}: `{key}` is empty")
        return value

    def names(self, key: str) -> tuple[str, ...]:
        found = self.take(key, list)
        if not all(isinstance(one, str) and one for one in found):
            raise PolicyError(f"{self._where}: `{key}` holds something that isn't a name")
        return tuple(found)

    def account(self, key: str) -> int:
        value = self.take(key, int)
        if value <= 0:
            raise PolicyError(f"{self._where}: `{key}` isn't an account's id")
        return value

    def patterns(self, key: str, *, default: Any = None) -> tuple[str, ...]:
        found = self.take(key, list, default=default)
        for p in found:
            parts = p.split("/") if isinstance(p, str) else [""]
            if "" in parts or "." in parts or ".." in parts:
                raise PolicyError(
                    f"{self._where}: `{key}` holds {p!r}, which matches no path. A path has no"
                    " leading or trailing slash, and a directory is written `dir/**`"
                )
        return tuple(found)

    def done(self) -> None:
        if self._left:
            raise PolicyError(f"{self._where}: this check doesn't know {sorted(self._left)}")


def _identity(raw: Any, at: int) -> Identity:
    table = _Table(raw, f"identity {at}")
    who, label, role = table.account("id"), table.take("label", str), table.take("role", str)
    if role not in (LANE, IMPLEMENTER, REVIEWER):
        raise PolicyError(f"{label}: there is no role {role!r}")
    more: dict[str, Any] = {}
    if role == IMPLEMENTER:
        more = {
            "branch": table.take("branch", str),
            "allowed": table.patterns("allowed", default=()),
            "forbidden": table.patterns("forbidden", default=()),
            "reviewers": tuple(table.take("reviewers", list)),
        }
        if bool(more["allowed"]) == bool(more["forbidden"]):
            raise PolicyError(f"{label}: give the paths it may touch or those it may not, one list")
    table.done()
    return Identity(id=who, label=label, role=role, **more)


def _refresh(raw: Any, identities: Mapping[int, Identity]) -> Refresh:
    table = _Table(raw, "refresh")
    refresh = Refresh(
        branch=table.take("branch", str),
        author=table.account("author"),
        pusher=table.account("pusher"),
        allowed=table.patterns("allowed"),
    )
    table.done()
    author = identities.get(refresh.author)
    if author is None or author.role != IMPLEMENTER:
        raise PolicyError("refresh: its author isn't an implementer the policy names")
    if refresh.pusher in identities:
        raise PolicyError("refresh: its pusher is the workflow's account, not an identity's")
    return refresh


def _grant(raw: Any) -> tuple[str, ...]:
    table = _Table(raw, "grant")
    routine = table.patterns("routine")
    table.done()
    return routine


def parse(text: str) -> Policy:
    try:
        table = _Table(tomllib.loads(text), "the policy")
    except tomllib.TOMLDecodeError as error:
        raise PolicyError(f"the policy isn't TOML: {error}") from None
    if table.take("schema", int) != SCHEMA:
        raise PolicyError(f"the policy's schema isn't {SCHEMA}")
    protected = table.patterns("protected")
    place = _Table(table.take("repository", dict), "repository")
    owner = _Table(table.take("owner", dict), "owner")
    release = _Table(table.take("releases", dict), "releases")
    identities: dict[int, Identity] = {}
    for at, raw in enumerate(table.take("identity", list), start=1):
        one = _identity(raw, at)
        if one.id in identities:
            raise PolicyError(f"id {one.id} is named twice")
        identities[one.id] = one
    refresh = table.take("refresh", dict, default=())
    grant = table.take("grant", dict, default=())
    policy = Policy(
        repository=place.take("name", str),
        repository_id=place.account("id"),
        base=place.take("base", str),
        owner=owner.account("id"),
        protected=(*ALWAYS_PROTECTED, *protected),
        release_checks=release.names("checks"),
        identities=identities,
        refresh=_refresh(refresh, identities) if refresh else None,
        routine=() if grant == () else _grant(grant),
    )
    for each in (table, place, owner, release):
        each.done()
    if policy.owner in identities:
        raise PolicyError("the owner's account is also named as an identity")
    for one in identities.values():
        for reviewer in one.reviewers:
            known = identities.get(reviewer) if isinstance(reviewer, int) else None
            if known is None or known.role != REVIEWER:
                raise PolicyError(f"{one.label}: reviewer {reviewer!r} isn't one the policy names")
    return policy
