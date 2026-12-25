"""Try each act of a list with this workflow's own token, and print what GitHub answered."""

import base64
import json
import os
import subprocess
import urllib.error
import urllib.request

TOKEN, REPOSITORY = os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"]


def push(ref):
    """By `git` itself, from an empty clone."""
    sign_in = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    settings = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {sign_in}",
    }
    address = f"https://github.com/{REPOSITORY}.git"
    place = os.environ["RUNNER_TEMP"]
    steps = (["init", "-q"], ["fetch", "-q", address, "main"])
    for step in (*steps, ["push", address, f"FETCH_HEAD:{ref}"]):
        done = subprocess.run(
            ["git", *step],
            cwd=place,
            env={**os.environ, **settings},
            capture_output=True,
            text=True,
        )
    return (403 if done.returncode else 200), {"message": " ".join(done.stderr.split())[-300:]}


def ask(method, path, body):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(os.environ["GITHUB_API_URL"] + path, data, method=method)
    request.add_header("Authorization", f"Bearer {TOKEN}")
    request.add_header("Accept", "application/vnd.github+json")
    try:
        with urllib.request.urlopen(request) as answer:
            status, raw = answer.status, answer.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    said = json.loads(raw) if raw else {}
    keys = ("message", "errors", "id") if isinstance(said, dict) else ()
    return status, {key: said[key] for key in keys if key in said}


for method, path, body in json.loads(os.environ["ACTS"]):
    status, kept = push(path) if method == "PUSH" else ask(method, path, body)
    print("ANSWER " + json.dumps([status, kept]), flush=True)
