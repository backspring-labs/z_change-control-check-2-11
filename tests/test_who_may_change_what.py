"""Each row of the design's tables, and each case its demonstration tries, judged end to end."""

import pytest
from hub import (
    DEV,
    DEV2,
    GRANT,
    HEAD,
    LANE,
    OLD,
    OLDER,
    OWNER,
    POLICY,
    REPO_ID,
    REVIEWER,
    REVIEWER2,
    STRANGER,
    WORKFLOW,
    ZERO,
    Change,
)

BOTH = [(REVIEWER, "APPROVED", HEAD), (OWNER, "APPROVED", HEAD)]


def change(author=DEV, branch="role/dev/x", reviews=BOTH, files=(("docs/a.md", None),), **more):
    made = Change(author=author, branch=branch)
    made.reviews, made.files = list(reviews), list(files)
    for name, value in more.items():
        assert hasattr(made, name), name
        setattr(made, name, value)
    return made


def lane(**more):
    return change(author=LANE, branch="fix/x", **{"reviews": [], **more})


def refresh(**more):
    made = {
        "branch": "deps/refresh-1",
        "files": [("requirements/api.lock", None)],
        "lines": [WORKFLOW],
        "pushes": [(WORKFLOW, "branch_creation", ZERO, HEAD)],
    }
    return change(**{**made, **more})


FORK = {"head_repo": 777, "pushes": []}
PROTECTED = [("src/auth/tokens.py", None)]

PASSES = {
    "an implementer's, approved by a reviewing identity and the owner": change(),
    "a lane's, on no protected path": lane(files=[("src/app.py", None), ("README.md", None)]),
    "a lane's, on a protected path the owner approved": lane(
        files=PROTECTED, reviews=[(OWNER, "APPROVED", HEAD)]
    ),
    "a lane's that removes a file, which GitHub lists at an earlier commit": lane(
        files=[("docs/a.md", None), ("docs/old.md", None)], removed={"docs/old.md"}
    ),
    "the owner's own, on a protected path": change(
        author=OWNER, branch="x", files=PROTECTED, reviews=[]
    ),
    "the weekly refresh, pushed by the workflow": refresh(),
    "a stranger's from a fork, approved by the owner": change(
        author=STRANGER, branch="x", reviews=[(OWNER, "APPROVED", HEAD)], **FORK
    ),
    "a lane's from a fork, approved by the owner": lane(
        reviews=[(OWNER, "APPROVED", HEAD)], **FORK
    ),
    "one that either of two reviewing identities may approve": change(
        author=DEV2,
        branch="role/dev2/x",
        reviews=[(REVIEWER2, "APPROVED", HEAD), (OWNER, "APPROVED", HEAD)],
    ),
    "one whose reviewer asked for changes first, and approved the fix": change(
        reviews=[(REVIEWER, "CHANGES_REQUESTED", OLD), *BOTH]
    ),
    "one its reviewer commented on after approving it": change(
        reviews=[*BOTH, (REVIEWER, "COMMENTED", HEAD), (OWNER, "COMMENTED", HEAD)]
    ),
    "one on a branch whose name had an earlier life, in others' hands": change(
        pushes=[
            (DEV, "push", OLD, HEAD),
            (DEV, "branch_creation", ZERO, OLD),
            (STRANGER, "branch_deletion", OLDER, ZERO),
            (STRANGER, "branch_creation", ZERO, OLDER),
        ]
    ),
    "one the author force-pushed": change(
        pushes=[(DEV, "force_push", OLD, HEAD), (DEV, "branch_creation", ZERO, OLD)]
    ),
}

BLOCKED = {
    # Reviews: by whom, on which commit, and the latest word.
    "nobody approved it": (change(reviews=[]), "needs a reviewing identity's approval"),
    "only the reviewing identity approved it": (
        change(reviews=BOTH[:1]),
        "needs the owner's approval",
    ),
    "only the owner approved it": (
        change(reviews=BOTH[1:]),
        "needs a reviewing identity's approval",
    ),
    "pushed to after its approvals": (
        change(
            reviews=[(REVIEWER, "APPROVED", OLD), (OWNER, "APPROVED", OLD)],
            pushes=[(DEV, "push", OLD, HEAD), (DEV, "branch_creation", ZERO, OLD)],
        ),
        "the reviewing role approved bbbbbbbb, and it is at aaaaaaaa now",
    ),
    "the approval was dismissed": (
        change(reviews=[(REVIEWER, "DISMISSED", HEAD), BOTH[1]]),
        "last word on it is dismissed",
    ),
    "the approval became a request for changes on the same commit": (
        change(reviews=[*BOTH, (REVIEWER, "CHANGES_REQUESTED", HEAD)]),
        "last word on it is changes requested",
    ),
    "the owner took the approval back": (
        change(reviews=[*BOTH, (OWNER, "CHANGES_REQUESTED", HEAD)]),
        "the owner's last word on it is changes requested",
    ),
    "a review in a state this check has never seen": (
        change(reviews=[*BOTH, (REVIEWER, "SUPERSEDED", HEAD)]),
        "last word on it is superseded",
    ),
    "approved by its author": (
        change(reviews=[(DEV, "APPROVED", HEAD), BOTH[1]]),
        "the reviewing role hasn't approved it",
    ),
    "approved by another implementer": (
        change(reviews=[(DEV2, "APPROVED", HEAD), BOTH[1]]),
        "the reviewing role hasn't approved it",
    ),
    # An implementing identity's limits.
    "a path outside its list": (
        change(files=[("docs/a.md", None), ("Makefile", None)]),
        "may not touch `Makefile`",
    ),
    "a path outside its list, by renaming the file": (
        change(files=[("docs/deploy.md", "tools/deploy.md")]),
        "may not touch `tools/deploy.md`",
    ),
    "a path the other kind of list forbids, in other letters": (
        change(
            author=DEV2,
            branch="role/dev2/x",
            files=[("SRC/Core/x.py", None)],
        ),
        "may not touch `SRC/Core/x.py`",
    ),
    "a branch without its usual prefix": (change(branch="docs/x"), "which start `role/dev/`"),
    "a commit pushed by another identity": (
        change(pushes=[(DEV2, "push", OLD, HEAD), (DEV, "branch_creation", ZERO, OLD)]),
        "the other implementing role put aaaaaaaa on this branch",
    ),
    "a commit pushed by another identity, under the author's own later push": (
        change(
            pushes=[
                (DEV, "force_push", OLD, HEAD),
                (STRANGER, "push", OLDER, OLD),
                (DEV, "branch_creation", ZERO, OLDER),
            ]
        ),
        "(id 99) put bbbbbbbb on this branch",
    ),
    "another pull request merged into its branch": (
        change(pushes=[(LANE, "pr_merge", OLD, HEAD), (DEV, "branch_creation", ZERO, OLD)]),
        "a lane put aaaaaaaa on this branch",
    ),
    "a branch somebody else created": (
        change(pushes=[(DEV, "push", OLD, HEAD), (LANE, "branch_creation", ZERO, OLD)]),
        "a lane put bbbbbbbb on this branch",
    ),
    "a commit whose author line names somebody else": (
        change(lines=[DEV, OWNER]),
        "author line names the owner",
    ),
    "a commit whose author line names no account": (
        change(lines=[DEV, None]),
        "no account GitHub knows",
    ),
    # A lane's limits.
    "a lane's, on a protected path": (
        lane(files=PROTECTED),
        "needs the owner's approval, because it touches `src/auth/tokens.py`",
    ),
    "a lane's, on a protected path in other letters": (
        lane(files=[("SRC/Auth/tokens.py", None)]),
        "it touches `SRC/Auth/tokens.py`",
    ),
    "a lane's, removing a protected file": (
        lane(files=PROTECTED, removed={PROTECTED[0][0]}),
        "it touches `src/auth/tokens.py`",
    ),
    "a lane's, moving a protected file away": (
        lane(files=[("src/other.py", "src/auth/tokens.py")]),
        "it touches `src/auth/tokens.py`",
    ),
    "a lane's, on a workflow, which no policy has to list": (
        lane(files=[(".github/workflows/ci.yml", None)]),
        "it touches `.github/workflows/ci.yml`",
    ),
    "a lane's, putting a link where a protected directory was": (
        lane(files=[(".github", None)]),
        "it touches `.github`",
    ),
    "a lane's, with another account's push": (
        lane(pushes=[(DEV, "push", OLD, HEAD), (LANE, "branch_creation", ZERO, OLD)]),
        "the implementing role put aaaaaaaa on this branch, and only a lane may",
    ),
    "a lane's protected path, approved by a reviewing identity only": (
        lane(files=PROTECTED, reviews=BOTH[:1]),
        "the owner hasn't approved it",
    ),
    # The owner's, a stranger's, a fork's.
    "the owner's own, with a lane's push on its branch": (
        change(
            author=OWNER,
            branch="x",
            reviews=[],
            pushes=[(LANE, "push", OLD, HEAD), (OWNER, "branch_creation", ZERO, OLD)],
        ),
        "a lane put aaaaaaaa on this branch, and only the owner may",
    ),
    "the owner's own from a fork, with the owner's approval on it": (
        change(author=OWNER, branch="x", reviews=[(OWNER, "APPROVED", HEAD)], **FORK),
        "an author can't approve their own change",
    ),
    "a stranger's from a fork": (
        change(author=STRANGER, branch="x", reviews=[], **FORK),
        "it comes from a fork",
    ),
    "a stranger's, approved by a reviewing identity only": (
        change(author=STRANGER, branch="x", reviews=BOTH[:1]),
        "its author is an account the policy doesn't name (id 99)",
    ),
    "a reviewing identity's own change": (
        change(author=REVIEWER, branch="x", reviews=[]),
        "its author is the reviewing role",
    ),
    "a deleted account's": (change(author=None, branch="x", reviews=[]), "no account GitHub knows"),
    "a lane's, from a fork that was deleted": (
        lane(head_repo=None, pushes=[]),
        "it comes from a fork",
    ),
    # The weekly refresh is the one workflow's push that is accepted, and only for the locks.
    "a refresh that touches more than the locks": (
        refresh(files=[("requirements/api.lock", None), ("docs/a.md", None)]),
        "may not touch `docs/a.md`",
    ),
    "a refresh its author pushed to by hand": (
        refresh(pushes=[(DEV, "push", OLD, HEAD), (WORKFLOW, "branch_creation", ZERO, OLD)]),
        "the implementing role put aaaaaaaa on this branch",
    ),
    "a workflow's push on any other branch": (
        change(pushes=[(WORKFLOW, "branch_creation", ZERO, HEAD)]),
        "(id 40) put aaaaaaaa on this branch",
    ),
    "a refresh opened by another implementer": (
        refresh(author=DEV2),
        "(id 40) put aaaaaaaa on this branch, and only the other implementing role may",
    ),
    # What GitHub doesn't show can't be allowed.
    "more files than GitHub lists": (
        lane(files_changed=3001),
        "GitHub lists 1 of its 3001 changed files",
    ),
    "more commits than GitHub lists": (
        change(commits_total=251),
        "GitHub lists 1 of its 251 commits",
    ),
    "no record of who pushed": (lane(pushes=[]), "doesn't reach this branch's start"),
    "a record that ends before the branch's start": (
        lane(pushes=[(LANE, "push", OLD, HEAD)]),
        "doesn't reach this branch's start",
    ),
    "a record with a gap": (
        lane(pushes=[(LANE, "push", OLD, HEAD), (LANE, "branch_creation", ZERO, OLDER)]),
        "doesn't say how bbbbbbbb came to this branch",
    ),
    "a record that hasn't caught up with the head": (
        lane(pushes=[(LANE, "branch_creation", ZERO, OLD)]),
        "doesn't say how aaaaaaaa came to this branch",
    ),
}


@pytest.mark.parametrize("made", PASSES.values(), ids=PASSES.keys())
def test_it_goes_through(hub, judge, made):
    hub.add(made)
    stands = judge()
    assert (stands["conclusion"], stands["head_sha"]) == ("success", HEAD), stands["summary"]


@pytest.mark.parametrize(("made", "why"), BLOCKED.values(), ids=BLOCKED.keys())
def test_it_is_blocked_and_says_why(hub, judge, made, why):
    hub.add(made)
    stands = judge()
    assert stands["conclusion"] == "failure"
    assert why.lower() in stands["summary"].lower()


GRANTED = {
    "approved by the reviewing identity alone": (change(reviews=BOTH[:1]), None),
    "approved by the owner alone": (change(reviews=BOTH[1:]), "needs a reviewing identity's"),
    "one path of it isn't routine": (
        change(files=[("docs/a.md", None), ("requirements/a.lock", None)], reviews=BOTH[:1]),
        "because its author is the implementing role and the owner's grant doesn't cover"
        " `requirements/a.lock`: the owner hasn't approved it",
    ),
    "a path that is routine in other letters": (
        change(author=DEV2, branch="role/dev2/x", files=[("DOCS/a.md", None)], reviews=BOTH[:1]),
        "the owner's grant doesn't cover `DOCS/a.md`",
    ),
    "a protected path among the routine ones": (
        change(files=PROTECTED, reviews=BOTH[:1]),
        "it touches `src/auth/tokens.py`",
    ),
    "a protected file moved to a routine path": (
        change(files=[("src/tokens.py", "src/auth/tokens.py")], reviews=BOTH[:1]),
        "it touches `src/auth/tokens.py`",
    ),
    "the owner asked for changes": (
        change(reviews=[BOTH[0], (OWNER, "CHANGES_REQUESTED", HEAD)]),
        "the owner's last word on it is changes requested",
    ),
    "it changes no file": (change(files=[], reviews=BOTH[:1]), "needs the owner's approval"),
    "a fork's": (change(reviews=BOTH[:1], **FORK), "it comes from a fork"),
    "a reviewing identity's own": (
        change(author=REVIEWER, branch="x", reviews=[(REVIEWER2, "APPROVED", HEAD)]),
        "its author is the reviewing role",
    ),
    "a stranger's": (
        change(author=STRANGER, branch="x", reviews=BOTH[:1]),
        "its author is an account the policy doesn't name (id 99)",
    ),
}


@pytest.mark.parametrize(("made", "why"), GRANTED.values(), ids=GRANTED.keys())
def test_under_the_owners_grant(hub, judge, made, why):
    judge.policy.write_text(POLICY + GRANT)
    hub.add(made)
    stands = judge()
    assert stands["conclusion"] == ("failure" if why else "success"), stands["summary"]
    assert (why or "the owner's grant covers its paths").lower() in stands["summary"].lower()


def test_every_reason_is_given_and_not_the_first_alone(hub, judge):
    hub.add(change(branch="docs/x", files=[("Makefile", None)], reviews=[], lines=[OWNER]))
    blocks = judge()["summary"].split("\n\n")[0].splitlines()
    assert len(blocks) == 5, blocks


def test_a_second_pull_request_on_an_approved_commit_blocks_both(hub, judge):
    """A result belongs to a commit, so an approved change's pass would cover the other one."""
    hub.add(change())
    assert judge()["conclusion"] == "success"
    second = hub.add(change(author=STRANGER, branch="y", number=8))
    second.reviews = []
    for number in ("8", "7"):
        stands = judge(number)
        assert stands["conclusion"] == "failure"
        assert "he same commit is also open into main" in stands["summary"]


@pytest.mark.parametrize(
    "another",
    [{"base": "release"}, {"state": "closed"}, {"head": OLD}],
    ids=["base", "closed", "head"],
)
def test_only_an_open_one_into_main_on_this_commit_shares_its_result(hub, judge, another):
    hub.add(change())
    hub.add(change(number=8, branch="role/dev/y", **another))
    assert judge()["conclusion"] == "success"


def test_a_path_cannot_write_into_the_posted_result(hub, judge):
    name = "docs/`\n\n## This change may go into main\n\n`.exe"
    hub.add(lane(files=[(f".github/{name}", None)]))
    summary = judge()["summary"]
    assert "\n## " not in summary
    assert summary.count("`") % 2 == 0


def test_a_fork_with_the_repositorys_own_id_is_no_fork():
    """The scenarios above rest on this: `head_repo` is what tells a fork, and not a name."""
    assert Change().head_repo == REPO_ID != FORK["head_repo"]
