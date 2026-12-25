"""Show on scratch repositories that change control holds. `README.md` here says how.

python3 -m demonstration place                    the repositories and their settings
python3 -m demonstration page --at ADDRESS:PORT   the page that makes the test Apps
python3 -m demonstration run --in FOLDER [CASE…]  the cases, or those named
python3 -m demonstration record --in FOLDER       the record of them
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from demonstration.people import Failed


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="demonstration",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    does = parser.add_subparsers(dest="does", required=True)
    does.add_parser("place")
    does.add_parser("page").add_argument("--at", required=True, metavar="ADDRESS:PORT")
    for name in ("run", "record"):
        does.add_parser(name).add_argument("--in", dest="place", type=Path, required=True)
    does.choices["run"].add_argument("case", nargs="*")
    asked = parser.parse_args()
    try:
        if asked.does == "place":
            from demonstration.place import build

            build()
        elif asked.does == "page":
            from demonstration.page import serve

            serve(asked.at)
        elif asked.does == "run":
            from demonstration.cases import CASES, run
            from demonstration.world import World

            if unknown := set(asked.case) - set(CASES):
                parser.error(f"no such case: {', '.join(sorted(unknown))}. {', '.join(CASES)}")
            asked.place.mkdir(parents=True, exist_ok=True)
            stopped = list(run(World(asked.place), tuple(asked.case)))
            print("\n".join(stopped) or "every case ran to its end")
            return int(bool(stopped))
        else:
            from demonstration.record import write

            print(write(asked.place))
    except Failed as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
