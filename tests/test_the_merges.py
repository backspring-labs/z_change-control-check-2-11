"""The program that can merge: each row of the design's table for it, asked as its workflow asks."""

import re

import pytest
from hub import DEV, DEV2, GRANT, HEAD, LANE, OLD, OWNER, POLICY, REVIEWER, REVIEWER2, ZERO, Change

from change_control import NAME, merge

CHECK_APP, ACTIONS, ANOTHER = 77, 15368, 88
APPROVED = [(REVIEWER, "APPROVED", HEAD)]
FIRST, LATER = "1" * 40, "2" * 40


class Main:
    """Main as GitHub has it: what it requires, how that ended, the policy, and what was merged."""

    def __init__(self, hub):
        self.hub = hub
        self.requires = [("tests", ACTIONS), ("docs", ACTIONS), (NAME, CHECK_APP)]
        self.ended = [
            ("tests", ACTIONS, "success"),
            ("docs", ACTIONS, "skipped"),
            (NAME, CHECK_APP, "failure"),
            (NAME, CHECK_APP, "success"),
        ]
        self.policy, self.at = POLICY + GRANT, FIRST
        self.merged = {}
        self.refuses = None
        hub.others = {
            "/repos/acme/widget/branches/main": self.main,
            f"/repos/acme/widget/commits/{HEAD}/check-runs": self.runs,
            "/repos/acme/check/commits/main": lambda *_: (200, {"sha": self.at}, {}),
            "/repos/acme/check/contents/policy.toml?ref=": self.the_policy,
            "/repos/acme/widget/pulls/7/merge": self.merge,
        }

    def main(self, *_):
        checks = [{"context": name, "app_id": app} for name, app in self.requires]
        return 200, {"protection": {"required_status_checks": {"checks": checks}}}, {}

    def runs(self, *_):
        rows = [
            {"id": n, "name": name, "app": {"id": app}, "conclusion": how}
            for n, (name, app, how) in enumerate(self.ended)
        ]
        return 200, {"check_runs": rows}, {}

    def the_policy(self, _, ref, __):
        assert ref == FIRST
        return 200, self.policy.encode(), {}

    def merge(self, method, _, body):
        change = self.hub.changes[7]
        assert method == "PUT"
        if self.refuses:
            return self.refuses
        if body["sha"] != change.head:
            return 409, {"message": "Head branch was modified. Review and try the merge again."}, {}
        self.merged[7] = body
        change.state = "closed"
        return 200, {"merged": True, "sha": "f" * 40}, {}


@pytest.fixture
def main(hub, monkeypatch, capsys):
    monkeypatch.setenv("HERE_TOKEN", "this-repository's")
    main = Main(hub)
    main.waits = []
    main.meanwhile = lambda: None

    def sleep(seconds):
        main.waits.append(seconds)
        main.meanwhile()

    monkeypatch.setattr(merge.time, "sleep", sleep)

    def ask():
        """Ask for the merge. Gives what was said of a refusal, or nothing when it merged."""
        code = merge.main(["7", "--here", "acme/check"], api=hub.api)
        said = capsys.readouterr()
        assert code == (0 if main.merged else 1)
        return said.err

    main.ask = ask
    return main


def change(**more):
    made = Change()
    made.reviews = list(APPROVED)
    for name, value in more.items():
        assert hasattr(made, name), name
        setattr(made, name, value)
    return made


def test_a_routine_change_is_merged_and_leaves_its_record(hub, main):
    hub.add(change())

    assert main.ask() == ""

    sent = main.merged[7]
    assert (sent["sha"], sent["merge_method"]) == (HEAD, "squash")
    text, _, time = sent["commit_message"].rpartition("\n")
    assert text.splitlines() == [
        "Merged by a program, under the owner's grant.",
        "",
        f"Change: #7 at {HEAD}",
        "Written by: the implementing role (account 20)",
        "Approved on that commit by: the reviewing role (account 30)",
        "Checks: change control success, docs skipped, tests success",
        f"Grant: policy.toml of acme/check at {FIRST}",
    ]
    assert re.fullmatch(r"Time: \d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC", time)


def test_the_record_names_only_who_approved(hub, main):
    """One reviewer of two is enough, and the record is where somebody later looks for which."""
    theirs = {"author": DEV2, "branch": "role/dev2/x", "lines": [DEV2]}
    pushed = [(DEV2, "branch_creation", ZERO, HEAD)]
    said = [(REVIEWER, "COMMENTED", HEAD), (REVIEWER2, "APPROVED", HEAD)]
    hub.add(change(**theirs, pushes=pushed, reviews=said))
    main.ask()
    record = main.merged[7]["commit_message"].splitlines()
    assert "Approved on that commit by: the second reviewing role (account 31)" in record


def test_each_repository_is_asked_with_its_own_sign_in(hub, main):
    """The program's own token can write to the guarded repository. This one's can only read."""
    hub.add(change())
    main.ask()
    for path, token in hub.tokens.items():
        ours = path.startswith("/repos/acme/check/")
        assert ("this-repository's" in token) == ours, path


REFUSED = {
    "no approval": (change(reviews=[]), "the reviewing role hasn't approved it"),
    "approved on an earlier commit": (
        change(
            reviews=[(REVIEWER, "APPROVED", OLD)],
            pushes=[(DEV, "push", OLD, HEAD), (DEV, "branch_creation", ZERO, OLD)],
        ),
        "the reviewing role approved bbbbbbbb, and it is at aaaaaaaa now",
    ),
    "approved by its author": (
        change(reviews=[(DEV, "APPROVED", HEAD)]),
        "the reviewing role hasn't approved it",
    ),
    "approved by an identity that may not review it": (
        change(reviews=[(LANE, "APPROVED", HEAD), (REVIEWER2, "APPROVED", HEAD)]),
        "the reviewing role hasn't approved it",
    ),
    "the approval was withdrawn": (
        change(reviews=[(REVIEWER, "DISMISSED", HEAD)]),
        "last word on it is dismissed",
    ),
    "the approval became a request for changes": (
        change(reviews=[*APPROVED, (REVIEWER, "CHANGES_REQUESTED", HEAD)]),
        "last word on it is changes requested",
    ),
    "a protected path": (change(files=[("src/auth/a.py", None)]), "touches `src/auth/a.py`"),
    "a protected path the owner approved": (
        change(files=[("src/auth/a.py", None)], reviews=[*APPROVED, (OWNER, "APPROVED", HEAD)]),
        "the grant doesn't cover it",
    ),
    "one from a fork that the owner approved": (
        change(head_repo=777, reviews=[*APPROVED, (OWNER, "APPROVED", HEAD)]),
        "the grant doesn't cover it",
    ),
    "a protected file that was renamed": (
        change(files=[("docs/a.py", "src/auth/a.py")]),
        "touches `src/auth/a.py`",
    ),
    "a kind the grant doesn't name": (
        change(files=[("requirements/a.lock", None)]),
        "the owner's grant doesn't cover `requirements/a.lock`",
    ),
    "a lane's own": (
        change(
            author=LANE, branch="x", lines=[LANE], pushes=[(LANE, "branch_creation", ZERO, HEAD)]
        ),
        "the grant doesn't cover it",
    ),
    "the owner's own": (
        change(
            author=OWNER, branch="x", lines=[OWNER], pushes=[(OWNER, "branch_creation", ZERO, HEAD)]
        ),
        "the grant doesn't cover it",
    ),
    "one that is closed": (change(state="closed"), "isn't an open change into main"),
    "one into another branch": (change(base="release"), "isn't an open change into main"),
}


@pytest.mark.parametrize(("made", "why"), REFUSED.values(), ids=REFUSED.keys())
def test_a_change_that_isnt_routine_and_approved_is_refused(hub, main, made, why):
    hub.add(made)
    assert why in main.ask()
    assert not [asked for asked in hub.asked if not asked.startswith("GET ")]


@pytest.mark.parametrize(
    ("ended", "why"),
    [
        ([("tests", ACTIONS, "failure")], "`tests` is failure"),
        ([("tests", ACTIONS, "success"), ("tests", ACTIONS, None)], "`tests` is still running"),
        ([], "`tests` is missing"),
        ([("tests", ANOTHER, "success")], "`tests` is missing"),
        ([("tests", ACTIONS, "success"), ("tests", ACTIONS, "cancelled")], "`tests` is cancelled"),
    ],
    ids=["red", "running", "missing", "another source's", "red since"],
)
def test_every_required_check_has_to_have_passed(hub, main, ended, why):
    hub.add(change())
    main.ended = [*ended, ("docs", ACTIONS, "success"), (NAME, CHECK_APP, "success")]
    assert why in main.ask()


@pytest.mark.parametrize(
    ("app", "how", "why"),
    [
        (CHECK_APP, "failure", "is failure"),
        (CHECK_APP, "skipped", "is skipped"),
        (ANOTHER, "success", "is missing"),
    ],
)
def test_the_check_itself_has_to_have_passed_and_from_its_own_app(hub, main, app, how, why):
    hub.add(change())
    main.ended[2:] = [(NAME, app, how)]
    assert f"`{NAME}` {why}" in main.ask()


def test_a_refusal_gives_every_reason(hub, main):
    """The check has failed on each change that lacks an approval, and that alone says little."""
    hub.add(change(reviews=[], branch="elsewhere/x"))
    main.ended = [("tests", ACTIONS, "success"), (NAME, CHECK_APP, "failure")]
    said = main.ask()
    assert "its branch isn't one of" in said
    assert "the reviewing role hasn't approved it" in said
    assert f"`docs` is missing; `{NAME}` is failure" in said


def test_it_merges_nothing_into_a_main_that_doesnt_require_the_check(hub, main):
    hub.add(change())
    main.requires.pop()
    assert f"main doesn't require `{NAME}`" in main.ask()


def test_with_no_grant_it_reads_no_change_at_all(hub, main):
    hub.add(change(reviews=[*APPROVED, (OWNER, "APPROVED", HEAD)]))
    main.policy = POLICY
    assert "the owner has given no grant" in main.ask()
    assert not [asked for asked in hub.asked if "/acme/widget" in asked]


def test_a_policy_that_cant_be_read_merges_nothing(hub, main):
    hub.add(change())
    main.policy = POLICY.replace("schema = 1", "schema = 2") + GRANT
    assert "schema isn't 1" in main.ask()


def test_a_grant_taken_out_after_the_request_is_gone(hub, main):
    """The owner ends it by changing the policy, and that has to hold at once."""
    hub.add(change())

    def before(asked):
        if "/pulls/7/reviews" in asked:
            main.at = LATER

    hub.before = before
    assert "the policy changed while this ran" in main.ask()


def test_one_pushed_to_after_everything_was_read_is_refused_by_github(hub, main):
    """The last moment is GitHub's: it is given the commit that was judged, and merges no other."""
    made = hub.add(change())

    def before(asked):
        if asked.startswith("PUT "):
            made.head = OLD

    hub.before = before
    assert "GitHub refused it: Head branch was modified" in main.ask()


def test_one_pushed_to_while_it_was_read_is_refused(hub, main):
    made = hub.add(change())

    def before(asked):
        if "/check-runs" in asked:
            made.head = OLD
            made.pushes = [(DEV, "push", HEAD, OLD), (DEV, "branch_creation", ZERO, HEAD)]

    hub.before = before
    assert "it changed while it was read" in main.ask()


def test_a_merge_that_github_failed_to_confirm_is_still_said_to_be_one(hub, main):
    """Told that it failed, somebody would merge it again or open the change anew."""
    made = hub.add(change())
    merges = main.merge

    def merged_and_failed(*asked):
        if not main.merged:
            merges(*asked)
        return 405, {"message": "Pull Request is not mergeable"}, {}

    hub.others["/repos/acme/widget/pulls/7/merge"] = merged_and_failed
    real = made.pull
    made.pull = lambda: {**real(), "merged": bool(main.merged)}
    assert main.ask() == ""


STARTED_AGAIN = 405, {"message": 'Required status check "change control" is in progress.'}, {}


@pytest.mark.parametrize("seen", ["by GitHub", "by the program"])
def test_a_check_that_started_again_is_waited_for(hub, main, seen):
    """Bug caught: an approved change with green checks left unmerged for good, because its approval
    had just started the check again (the demonstration of 2026-12-26)."""
    hub.add(change())
    if seen == "by GitHub":
        main.refuses = STARTED_AGAIN
    else:
        main.ended.append((NAME, CHECK_APP, None))

    def ends():
        if len(main.waits) == 2:
            main.refuses = None
            main.ended.append((NAME, CHECK_APP, "success"))

    main.meanwhile = ends

    assert main.ask() == ""
    assert (len(main.waits), main.merged[7]["sha"]) == (2, HEAD)


@pytest.mark.parametrize("what", ["approval", "check", "grant"])
def test_what_was_taken_back_in_the_wait_is_not_merged(hub, main, what):
    """Bug caught: the merge tried again on what was read before the wait."""
    made = hub.add(change())
    main.refuses = STARTED_AGAIN

    def taken_back():
        main.refuses = None
        if what == "approval":
            made.reviews.append((REVIEWER, "CHANGES_REQUESTED", HEAD))
        elif what == "check":
            main.ended.append((NAME, CHECK_APP, "failure"))
        else:
            main.policy = POLICY

    main.meanwhile = taken_back

    said = {"approval": "changes requested", "check": "is failure", "grant": "no grant"}[what]
    assert said in main.ask()
    assert (len(main.waits), main.merged) == (1, {})


def test_a_check_that_never_ends_is_refused_after_two_minutes(hub, main):
    hub.add(change())
    main.refuses = STARTED_AGAIN
    assert "is in progress" in main.ask()
    assert sum(main.waits) == 110


@pytest.mark.parametrize("against", ["an approval too", "GitHub's own word"])
def test_nothing_else_is_waited_for(hub, main, against):
    hub.add(change(reviews=[]) if against == "an approval too" else change())
    if against == "an approval too":
        main.ended.append((NAME, CHECK_APP, None))
    else:
        main.refuses = 405, {"message": "Pull Request is not mergeable"}, {}
    assert "isn't merged" in main.ask()
    assert main.waits == []


def test_it_can_be_asked_for_nothing_else():
    """It has no way to approve, to push, to tag or to publish."""
    for argv in (["approve", "7"], ["7", "--here", "acme/check", "--force"], ["7"]):
        with pytest.raises(SystemExit) as ended:
            merge.main(argv, api="http://127.0.0.1:1")
        assert ended.value.code == 2
