"""An unofficial release page can't be prevented, so it has to be seen: a new one, an edited one and
one that is gone, each reported once to the owner."""

import json

import pytest
from hub import OWNER, POLICY

from change_control import releases


def page(number, tag="v1.0.0", **changed):
    row = {
        "id": number,
        "tag_name": tag,
        "name": f"Release {tag}",
        "body": "What changed.",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"id": 71, "name": "a.tgz", "size": 9, "digest": "sha256:11", "download_count": 3}
        ],
    }
    return row | changed


@pytest.fixture
def compare(hub, tmp_path, capsys):
    """Run it as its workflow does. The list begins as the page stands."""
    (tmp_path / "policy.toml").write_text(POLICY)
    listed = tmp_path / "releases.json"
    hub.releases = [page(1), page(2, "v1.1.0")]
    args = ["--policy", str(tmp_path / "policy.toml"), "--list", str(listed)]

    def run(*asked, exit_code=0):
        assert releases.main([*args, *asked], api=hub.api) == exit_code
        return capsys.readouterr()

    run("--write")
    run.list = listed
    run.reported = lambda: [i["title"] for i in hub.issues if i["state"] == "open"]
    return run


def test_a_page_as_the_owner_listed_it_is_not_reported(hub, compare):
    hub.releases[0]["assets"][0]["download_count"] = 900
    compare("--report", "acme/check")
    assert hub.issues == []


def asset(**changed):
    return {"assets": [page(1)["assets"][0] | changed]}


@pytest.mark.parametrize(
    "changed",
    [
        {"body": "Get it here instead."},
        {"name": "Release v1.0.0 (fixed)"},
        {"prerelease": True},
        {"tag_name": "v1.0.1"},
        {"assets": []},
        asset(name="b.tgz"),
        asset(digest="sha256:22"),
        asset(size=10),
        asset(id=72),
    ],
    ids=str,
)
def test_whatever_changed_on_a_page_is_reported(hub, compare, changed):
    hub.releases[0] |= changed
    compare("--report", "acme/check")
    (title,) = compare.reported()
    assert title.startswith("Release page 1 for ") and "has changed" in title


def test_a_new_page_goes_to_the_owner_once(hub, compare):
    hub.releases.append(page(3, "v0.9.0"))
    for _ in range(2):
        compare("--report", "acme/check")
    (issue,) = hub.issues
    assert "Release page 3 for `v0.9.0` isn't on the list" in issue["title"]
    assert issue["assignees"] == [f"account-{OWNER}"]


def test_a_page_that_is_gone_is_reported(hub, compare):
    del hub.releases[1]
    compare("--report", "acme/check")
    assert compare.reported() == ["Release page 2 for `v1.1.0` is gone"]


def test_a_page_changed_again_is_reported_again(hub, compare):
    for body in ("one", "two"):
        hub.releases[0]["body"] = body
        compare("--report", "acme/check")
    assert len(set(compare.reported())) == 2


def test_closing_the_report_doesnt_settle_the_page(hub, compare):
    hub.releases[0]["body"] = "Get it here instead."
    compare("--report", "acme/check")
    hub.issues[0]["state"] = "closed"
    compare("--report", "acme/check")
    assert len(compare.reported()) == 1
    hub.releases[0]["body"] = "What changed."
    hub.issues[1]["state"] = "closed"
    compare("--report", "acme/check")
    assert compare.reported() == []


def test_without_being_told_where_it_only_prints(hub, compare):
    hub.releases.append(page(3, "v0.9.0"))
    assert "isn't on the list" in compare().out
    assert hub.issues == []


def test_a_tag_cannot_write_into_the_report(hub, compare):
    hub.releases.append(page(3, "v1`\n# Official"))
    compare("--report", "acme/check")
    assert "\n" not in compare.reported()[0] and compare.reported()[0].count("`") == 2


@pytest.mark.parametrize("text", [None, "", "{"])
def test_a_list_that_cant_be_read_fails_the_run(hub, compare, text):
    """Read as an empty list it would report every page, and read as no difference, none."""
    compare.list.unlink() if text is None else compare.list.write_text(text)
    assert "couldn't be compared" in compare("--report", "acme/check", exit_code=1).err
    assert hub.issues == []


def test_a_page_that_cant_be_read_fails_the_run(hub, compare):
    hub.instead["GET /repos/acme/widget/releases"] = (503, {}, {})
    compare("--report", "acme/check", exit_code=1)
    assert hub.issues == []


def test_the_owners_list_is_readable_and_whole(hub, compare):
    listed = json.loads(compare.list.read_text())
    assert {k: v["tag"] for k, v in listed.items()} == {"1": "v1.0.0", "2": "v1.1.0"}


@pytest.fixture
def copies(hub):
    """The releases' own repository, with a copy of both pages."""
    rows = [
        {"tag_name": tag, "draft": False, "html_url": f"https://example.org/{tag}"}
        for tag in ("v1.1.0", "v1.0.0")
    ]
    hub.others["/repos/acme/releases/releases"] = lambda *_: (200, rows, {})
    return rows


LEAD = ("--lead", "acme/releases", "--write")


def test_each_page_begins_with_the_way_to_its_official_copy(hub, compare, copies):
    compare(*LEAD)
    for row in hub.releases:
        first, words = row["body"].split("\n\n", 1)
        assert f"https://example.org/{row['tag_name']})" in first and words == "What changed."
    compare("--report", "acme/check")
    assert compare.reported() == []


def test_the_line_is_put_there_once(hub, compare, copies):
    compare(*LEAD)
    before = [dict(row) for row in hub.releases]
    assert "0 pages lead" in compare(*LEAD).out
    assert hub.releases == before


def _changed(**row):
    return lambda hub, copies: hub.releases[0].update(row)


NOT_YET = {
    "a page has no copy": (lambda hub, copies: copies.pop(0), LEAD, "`v1.1.0`"),
    "a copy isn't published": (
        lambda hub, copies: copies[1].update(draft=True),
        LEAD,
        "`v1.0.0`",
    ),
    "a page isn't as the list has it": (_changed(body="Get it here."), LEAD, "has changed"),
    "the list wouldn't be written": (lambda hub, copies: None, LEAD[:2], "written after it"),
}


@pytest.mark.parametrize("why", NOT_YET)
def test_no_page_is_led_anywhere_when(hub, compare, copies, why):
    change, asked, said = NOT_YET[why]
    change(hub, copies)
    before, listed = [dict(row) for row in hub.releases], compare.list.read_text()
    assert said in compare(*asked, exit_code=1).err
    assert hub.releases == before and compare.list.read_text() == listed
