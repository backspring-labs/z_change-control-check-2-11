"""No result, an error, an unreadable policy and a world that moves all leave the merge blocked."""

import json

import pytest
from hub import DEV, HEAD, OLD, OWNER, POLICY, REPO, REPO_ID, REVIEWER, ZERO, Change

from change_control import __main__ as check
from change_control import github

DISMISSED = [(REVIEWER, "DISMISSED", HEAD), (OWNER, "APPROVED", HEAD)]


def test_no_earlier_pass_counts_from_the_moment_it_starts(hub, judge):
    hub.add(Change())
    assert judge()["conclusion"] == "success"
    standing = []
    hub.before = lambda asked: standing.append((asked.split("?")[0], hub.standing["status"]))
    judge()
    reads = [status for asked, status in standing if asked.startswith("GET") and "/files" in asked]
    assert reads[0] == "in_progress"


@pytest.mark.parametrize("part", ["files", "commits", "reviews"])
@pytest.mark.parametrize(
    "answer",
    [
        (500, {}, {}),
        (403, {}, {}),
        (200, {"message": "odd"}, {}),
        (200, [{}], {}),
        (200, b"<html>", {}),
    ],
    ids=["down", "forbidden", "not a list", "not the shape", "not JSON"],
)
def test_a_reading_that_fails_blocks_a_change_that_had_passed(hub, judge, capsys, part, answer):
    hub.add(Change())
    assert judge()["conclusion"] == "success"
    hub.instead[f"GET /repos/{REPO}/pulls/7/{part}"] = answer
    stands = judge(exit_code=1)
    assert (stands["status"], stands["conclusion"]) == ("completed", "failure")
    assert "couldn't be judged" in stands["summary"]
    said = capsys.readouterr()
    assert "a-token-that-must-not-be-printed" not in said.out + said.err + stands["summary"]


def test_a_record_of_pushes_that_cant_be_read_blocks(hub, judge):
    hub.add(Change())
    hub.instead[f"GET /repos/{REPO}/activity"] = (404, {}, {})
    assert judge(exit_code=1)["conclusion"] == "failure"


def test_a_list_of_open_changes_that_isnt_one_blocks(hub, judge):
    """Read as an empty list, it would say that nobody shares this commit."""
    hub.add(Change())
    hub.instead[f"GET /repos/{REPO}/pulls?"] = (200, {}, {})
    assert "isn't a list" in judge(exit_code=1)["summary"]


def test_an_answer_in_another_shape_is_named_as_that(hub, judge):
    hub.add(Change())
    hub.instead[f"GET /repos/{REPO}/pulls/7/files"] = (200, [{}], {})
    assert "isn't in the shape this check reads" in judge(exit_code=1)["summary"]


def test_a_result_that_cant_be_finished_is_left_running_and_not_passed(hub, judge):
    hub.add(Change())
    hub.instead[f"PATCH /repos/{REPO}/check-runs"] = (500, {}, {})
    stands = judge(exit_code=1)
    assert (stands["status"], stands["conclusion"]) == ("in_progress", None)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "schema = [",
        POLICY.replace(REPO, "acme/other"),
        POLICY.replace(f"id = {REPO_ID}", "id = 556"),
        POLICY.replace("[owner]", "[boss]"),
    ],
    ids=["empty", "malformed", "another repository's", "another's id", "a table it doesn't know"],
)
def test_a_policy_that_cant_be_used_blocks_every_change(hub, judge, text):
    hub.add(Change())
    assert judge()["conclusion"] == "success"
    judge.policy.write_text(text)
    stands = judge(exit_code=1)
    assert stands["conclusion"] == "failure"
    assert "The policy can't be used" in stands["summary"]


def test_a_missing_policy_blocks_all_of_them(hub, judge):
    hub.add(Change())
    hub.add(Change(number=8, branch="role/dev/y")).head = OLD
    judge.policy.unlink()
    judge("--all", exit_code=1)
    assert [(r["head_sha"], r["conclusion"]) for r in hub.runs.values()] == [
        (HEAD, "failure"),
        (OLD, "failure"),
    ]


def test_an_approval_withdrawn_while_it_runs_never_ends_under_a_pass(hub, judge):
    """The reading said approved, and the pass was posted after the approval had gone."""
    change = hub.add(Change())

    def withdraw(asked):
        if asked.startswith("PATCH"):
            change.reviews = DISMISSED

    hub.before = withdraw
    assert judge()["conclusion"] == "failure"
    assert [r["conclusion"] for r in hub.runs.values()] == ["success", "failure"]


def test_a_push_while_it_runs_is_judged_on_the_new_commit(hub, judge):
    change = hub.add(Change())

    def push(asked):
        if asked.startswith("POST") and change.head == HEAD:
            change.head = OLD
            change.pushes = [(DEV, "push", HEAD, OLD), (DEV, "branch_creation", ZERO, HEAD)]

    hub.before = push
    stands = judge()
    assert (stands["head_sha"], stands["conclusion"]) == (OLD, "failure")
    assert "approved aaaaaaaa, and it is at bbbbbbbb now" in stands["summary"]
    assert all(r["conclusion"] == "failure" for r in hub.runs.values())


def test_files_listed_for_an_earlier_commit_are_read_again(hub, judge):
    """The earlier commit touched only what it may. The head doesn't, and never passes."""
    change = hub.add(Change())
    change.files_at = OLD

    def settle(asked):
        if len([a for a in hub.asked if "/files" in a]) == 2:
            change.files, change.files_at = [("Makefile", None)], None

    hub.before = settle
    assert "may not touch `Makefile`" in judge()["summary"]
    assert [r["conclusion"] for r in hub.runs.values()] == ["failure"]


def test_files_that_stay_an_earlier_commits_block(hub, judge):
    hub.add(Change()).files_at = OLD
    stands = judge()
    assert stands["conclusion"] == "failure"
    assert "still lists the files of bbbbbbbb" in stands["summary"]


@pytest.mark.parametrize(
    "late", [[], [(DEV, "branch_creation", ZERO, OLD)]], ids=["none", "behind"]
)
def test_a_record_of_pushes_that_is_late_is_read_again(hub, judge, late):
    change = hub.add(Change())
    whole = [(DEV, "push", OLD, HEAD), (DEV, "branch_creation", ZERO, OLD)]
    change.pushes = late

    def arrive(asked):
        if len([a for a in hub.asked if "/activity" in a]) == 2:
            change.pushes = whole

    hub.before = arrive
    judge()
    assert [r["conclusion"] for r in hub.runs.values()] == ["success"]


def test_one_that_never_stops_changing_is_blocked(hub, judge):
    change = hub.add(Change())

    def flip(asked):
        if asked.startswith("PATCH"):
            change.reviews = [*change.reviews, (OWNER, "COMMENTED", HEAD)]

    hub.before = flip
    stands = judge()
    assert stands["conclusion"] == "failure"
    assert "has to be judged again" in stands["summary"]


@pytest.mark.parametrize("which", [{"state": "closed"}, {"base": "release"}])
def test_what_isnt_an_open_change_into_main_gets_no_result(hub, judge, which):
    """A pass here would cover the same commit opened into main. A block would be no one's."""
    change = hub.add(Change())
    for name, value in which.items():
        setattr(change, name, value)
    assert judge() == {}


def test_all_judges_every_one_and_goes_on_past_one_it_cant(hub, judge):
    hub.add(Change())
    hub.add(Change(number=8, branch="role/dev/y")).head = OLD
    hub.changes[8].pushes = [(DEV, "branch_creation", ZERO, OLD)]
    hub.changes[8].reviews = [(REVIEWER, "APPROVED", OLD), (OWNER, "APPROVED", OLD)]
    hub.instead[f"GET /repos/{REPO}/pulls/7/reviews"] = (500, {}, {})
    judge("--all", exit_code=1)
    last = {r["head_sha"]: r["conclusion"] for r in hub.runs.values()}
    assert last == {HEAD: "failure", OLD: "success"}


def test_a_long_change_is_read_to_its_last_page(hub, judge):
    """The one forbidden file is the last of five, two to a page."""
    change = hub.add(Change())
    change.files = [(f"docs/{n}.md", None) for n in range(4)] + [("Makefile", None)]
    hub.page_size = 2
    assert "may not touch `Makefile`" in judge()["summary"]


def test_a_list_without_end_is_refused(hub, judge, monkeypatch):
    monkeypatch.setattr(github, "MOST_PAGES", 3)
    hub.add(Change()).files = [(f"docs/{n}.md", None) for n in range(9)]
    hub.page_size = 1
    assert "more pages than this check reads" in judge(exit_code=1)["summary"]


def test_an_answer_that_leads_elsewhere_is_not_followed(hub, judge):
    """The token goes to GitHub and nowhere else."""
    hub.add(Change())
    link = {"Link": '<http://127.0.0.1:1/x>; rel="next"'}
    hub.instead[f"GET /repos/{REPO}/pulls/7/files"] = (200, [], link)
    assert "leads to another host" in judge(exit_code=1)["summary"]


def test_a_short_failure_of_githubs_is_tried_again(hub, judge):
    hub.add(Change())
    place = f"GET /repos/{REPO}/pulls/7/reviews"
    hub.instead[place] = (502, {}, {})

    def recover(asked):
        if len([a for a in hub.asked if a.startswith(place)]) == 2:
            hub.instead.clear()

    hub.before = recover
    assert judge()["conclusion"] == "success"


def test_show_prints_the_verdict_and_posts_nothing(hub, judge, capsys):
    hub.add(Change()).reviews = []
    assert check.main(["show", "7", "--policy", str(judge.policy)], api=hub.api) == 0
    assert "#7: blocked" in capsys.readouterr().out
    assert not [a for a in hub.asked if not a.startswith("GET")]


def test_a_merged_change_can_be_shown_from_its_record(hub, judge, capsys):
    """The branch is gone, so the record opens with its deletion."""
    change = hub.add(Change())
    change.state = "closed"
    change.pushes = [(DEV, "branch_deletion", HEAD, ZERO), *change.pushes]
    assert check.main(["show", "7", "--closed", "--policy", str(judge.policy)], api=hub.api) == 0
    assert "#7: passes" in capsys.readouterr().out


def test_the_result_says_which_policy_judged_it(hub, judge, monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", "f" * 40)
    hub.add(Change())
    assert "Judged by the policy at `ffffffffffff`" in judge()["summary"]


def test_the_name_is_the_one_main_requires(hub, judge):
    hub.add(Change())
    assert json.dumps(judge()["name"]) == '"change control"'
