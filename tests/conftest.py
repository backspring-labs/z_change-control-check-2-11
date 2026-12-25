import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]

from hub import POLICY, REPO, Hub  # noqa: E402

from change_control import __main__ as check  # noqa: E402
from change_control import facts, github  # noqa: E402


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(facts, "WAITS", (0, 0, 0))
    monkeypatch.setattr(github, "WAITS", (0, 0))
    monkeypatch.setenv("GITHUB_TOKEN", "a-token-that-must-not-be-printed")
    served = Hub()
    yield served
    served.close()


@pytest.fixture
def judge(hub, tmp_path):
    """Run the check as its workflow does, and give what then stands on the head commit."""
    path = tmp_path / "policy.toml"
    path.write_text(POLICY)

    def run(*asked: str, exit_code: int = 0) -> dict:
        asked = asked or ("7",)
        argv = ["judge", *asked, "--policy", str(path), "--repository", REPO]
        assert check.main(argv, api=hub.api) == exit_code
        return hub.standing if hub.runs else {}

    run.policy = path
    return run
