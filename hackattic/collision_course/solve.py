import base64
import hashlib
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

CHALLENGE = "collision_course"
BASE = "https://hackattic.com/challenges"

TOKEN_FILE = pathlib.Path(__file__).resolve().parent.parent / ".token"


def token():
    # First try the environment variable.
    tok = os.environ.get("HACKATTIC_TOKEN", "")
    # If it is not set, read the token from the hackattic/.token file.
    if not tok and TOKEN_FILE.exists():
        tok = TOKEN_FILE.read_text(encoding="utf-8-sig")
    # Remove any hidden BOM character and extra spaces/newlines.
    tok = tok.replace("﻿", "").strip()
    if not tok:
        raise SystemExit("No token found: set HACKATTIC_TOKEN or put it in hackattic/.token")
    return tok


def get_problem(challenge):
    url = f"{BASE}/{challenge}/problem?access_token={token()}"
    # Print the URL with the token hidden.
    print(f"GET  {url.replace(token(), '***')}")
    # Download the problem and turn the JSON text into a Python dict.
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def submit(challenge, solution):
    url = f"{BASE}/{challenge}/solve?access_token={token()}"
    print(f"POST {url.replace(token(), '***')}")
    # Build a POST request with the solution as a JSON body.
    req = urllib.request.Request(
        url, data=json.dumps(solution).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8")
    # If the server answers with an error code, still return its message.
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")

# A saved problem for testing without calling the server.
# Paste the JSON from the problem endpoint between the triple quotes.
PROBLEM = r"""
{"include": "ca9f4ab555efdf29ca80481c0030ea5b"}
"""

# A famous MD5 collision found by Wang et al. in 2004.
# These are two different 128-byte blocks that have the same MD5 hash.
# They differ in only six bytes: offsets 19, 45, 59, 83, 109 and 123.
BLOCK_A = bytes.fromhex(
    "d131dd02c5e6eec4693d9a0698aff95c2fcab58712467eab4004583eb8fb7f89"
    "55ad340609f4b30283e488832571415a085125e8f7cdc99fd91dbdf280373c5b"
    "d8823e3156348f5bae6dacd436c919c6dd53e2b487da03fd02396306d248cda0"
    "e99f33420f577ee8ce54b67080a80d1ec69821bcb6a8839396f9652b6ff72a70"
)
BLOCK_B = bytes.fromhex(
    "d131dd02c5e6eec4693d9a0698aff95c2fcab50712467eab4004583eb8fb7f89"
    "55ad340609f4b30283e4888325f1415a085125e8f7cdc99fd91dbd7280373c5b"
    "d8823e3156348f5bae6dacd436c919c6dd53e23487da03fd02396306d248cda0"
    "e99f33420f577ee8ce54b67080280d1ec69821bcb6a8839396f965ab6ff72a70"
)

# The MD5 hash both blocks should give; used to catch typos in the hex above.
KNOWN_DIGEST = "79054025255fb1a26e4bc422aef54eb4"


def make_pair(include: str) -> tuple[bytes, bytes]:
    # MD5 reads data 64 bytes at a time and only carries a small internal state
    # from one chunk to the next. After BLOCK_A and BLOCK_B that state is the same,
    # so adding the same ending to both keeps the hashes equal.
    # So we just add the server's string at the end of both blocks.
    suffix = b"\n" + include.encode() + b"\n"
    return BLOCK_A + suffix, BLOCK_B + suffix


def check(file_a: bytes, file_b: bytes, include: str) -> str:
    digest_a = hashlib.md5(file_a).hexdigest()
    digest_b = hashlib.md5(file_b).hexdigest()

    needle = include.encode()
    # Rule 1: the two files must be different.
    assert file_a != file_b, "files are identical -- that is not a collision"
    # Rule 2: both files must have the same MD5 hash.
    assert digest_a == digest_b, f"hashes differ: {digest_a} vs {digest_b}"
    # Rule 3: both files must contain the string the server gave us.
    assert needle in file_a and needle in file_b, "include string missing"
    return digest_a


def solve(problem: dict) -> dict:
    # The string that must appear in both files.
    include = problem["include"]
    print(f"include    : {include!r}")

    # Check the hash of BLOCK_A matches the known value,
    # so a mistyped hex digit is caught right away.
    base = hashlib.md5(BLOCK_A).hexdigest()
    print(f"base blocks: {base} "
          f"({'OK - matches the published pair' if base == KNOWN_DIGEST else 'MISMATCH'})")
    # Show the positions where the two blocks differ.
    print(f"             differ at byte offsets "
          f"{[i for i in range(len(BLOCK_A)) if BLOCK_A[i] != BLOCK_B[i]]}")

    file_a, file_b = make_pair(include)
    digest = check(file_a, file_b, include)

    print(f"\nfile 1     : {len(file_a)} bytes, md5 {digest}")
    print(f"file 2     : {len(file_b)} bytes, md5 {digest}")
    print(f"identical? : {file_a == file_b}  (must be False)")

    # The server wants both files as base64 text.
    return {
        "files": [
            base64.b64encode(file_a).decode(),
            base64.b64encode(file_b).decode(),
        ]
    }


def main():
    # --submit: send the answer for the saved PROBLEM.
    do_submit = "--submit" in sys.argv
    # --live: fetch a new problem and submit it straight away.
    live = "--live" in sys.argv

    if live:
        # Fetch and submit back to back, because the server
        # only gives about 15 seconds to answer.
        problem = get_problem(CHALLENGE)
        print(f"     problem: {json.dumps(problem)}\n")
        solution = solve(problem)
        print()
        status, body = submit(CHALLENGE, solution)
        print(f"\n--> HTTP {status}: {body}")
        return

    # Otherwise use the saved PROBLEM from the top of this file.
    raw = PROBLEM.strip()
    if not raw:
        raise SystemExit(
            "No problem JSON. Paste it into PROBLEM at the top of this file, "
            "or run with --live to fetch it."
        )

    solution = solve(json.loads(raw))
    print(f"\nJSON to POST: {json.dumps(solution)}")

    if do_submit:
        print()
        status, body = submit(CHALLENGE, solution)
        print(f"\n--> HTTP {status}: {body}")
    # Without --submit, only show the answer (dry run).
    else:
        print("\n(dry run - add --submit to send it, or --live to fetch a "
              "fresh problem and submit in one go)")


if __name__ == "__main__":
    main()
