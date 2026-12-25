"""The record the owner reads: what each identity may do, and what every case showed.

    python3 -m demonstration record --in FOLDER

What an identity may do is GitHub's own answer, and not what was asked for.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from demonstration.cases import CASES
from demonstration.people import CHECK, CODE, FORK, ORG, PARTS, RELEASES, installed, owner


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def _short(names: list[str]) -> str:
    return ", ".join(name.partition("/")[2] for name in names)


def _held(permissions: dict[str, str]) -> str:
    kept = sorted((k, v) for k, v in permissions.items() if k != "metadata")
    return ", ".join(f"{name}: {level}" for name, level in kept) or "nothing"


def identities() -> list[str]:
    lines = ["| identity | GitHub says it may | on |", "|---|---|---|"]
    for part, about in PARTS.items():
        found = installed(part)
        held = _held(found["permissions"]) if found else "nothing"
        on = _short(found["repositories"]) if found else "it isn't installed"
        lines.append(f"| {about.stands_for} | {held} | {on} |")
    return lines


def everyone_else() -> list[str]:
    """Each App of the organization. GitHub shows its owner which repositories a chosen list names
    on the App's own page, and not here."""
    rows = owner().must("GET", f"/orgs/{ORG}/installations?per_page=100")["installations"]
    lines = ["| App | may | on |", "|---|---|---|"]
    for row in sorted(rows, key=lambda row: row["app_slug"]):
        every = row["repository_selection"] == "all"
        on = "**every repository, these included**" if every else "a chosen list"
        lines.append(f"| {row['app_slug']} | {_held(row['permissions'])} | {on} |")
    return lines


def _table(rows: list[dict[str, Any]]) -> list[str]:
    lines = ["| who | tries to | has to | what happened | |", "|---|---|---|---|---|"]
    for row in rows:
        happened = _cell(row["happened"]) + (f" ([see it]({row['link']}))" if row["link"] else "")
        ends = "holds" if row["holds"] else "**doesn't hold**"
        cells = [_cell(row[name]) for name in ("who", "tries", "has_to")]
        lines.append(f"| {' | '.join([*cells, happened, ends])} |")
    return lines


def write(place: Path) -> Path:
    found = {case: place / f"{case}.jsonl" for case in CASES}
    ran = {case: path.read_text().splitlines() for case, path in found.items() if path.exists()}
    rows = [json.loads(line) for lines in ran.values() for line in lines]
    failed = [row for row in rows if not row["holds"]]
    absent = [case.replace("_", " ") for case in CASES if case not in ran]
    earlier = len(list(place.glob("*.earlier")))
    lines = [
        "# Change control, shown on scratch repositories",
        "",
        f"{len(rows)} attempts. {len(rows) - len(failed)} ended as they had to, and"
        f" {len(failed)} didn't.",
    ]
    if absent:
        lines.append(f"Not run: {', '.join(absent)}.")
    if earlier:
        lines.append(
            f"{earlier} earlier runs of a case are beside this file. Each case's last run is below."
        )
    lines += [
        "",
        "Every line is one attempt on GitHub, with GitHub's own words or the check's. The owner's",
        "account did what the owner does.",
        "",
        *(
            f"- {what}: https://github.com/{name}"
            for what, name in (
                ("The guarded repository", CODE),
                ("The check's", CHECK),
                ("The releases'", RELEASES),
                ("The fork", FORK),
            )
        ),
    ]
    if failed:
        lines += ["", "## What didn't hold", "", *_table(failed)]
    lines += ["", "## Who takes part", "", *identities()]
    lines += ["", "## Every App installed in the organization", "", *everyone_else()]
    for about in dict.fromkeys(row["about"] for row in rows):
        lines += ["", f"## {about}", "", *_table([row for row in rows if row["about"] == about])]
    path = place / "record.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
