#!/usr/bin/env bash
# What the required check runs. `docs/fail` fails it, and `fail-on-main` once it is on main.
set -euo pipefail
[ ! -e docs/fail ]
[ "${GITHUB_EVENT_NAME:-}" != push ] || [ ! -e fail-on-main ]
