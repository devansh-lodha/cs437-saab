"""hackattic: collision_course -- two different files, one MD5 hash.

    python hackattic/collision_course/solve.py            # dry run on PROBLEM below
    python hackattic/collision_course/solve.py --submit    # POST using PROBLEM below
    python hackattic/collision_course/solve.py --live      # GET + POST in one shot

The challenge only gives you ~15 seconds between the GET and the POST, so
--live is the mode that actually scores. The pasted-PROBLEM modes are there
so you can look at the output without burning a token round-trip.

Contract read off https://hackattic.com/challenges/collision_course :
  problem  -> {"include": "<random string>"}
  solution -> {"files": ["<base64 file 1>", "<base64 file 2>"]}
"""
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

# Token: HACKATTIC_TOKEN env var, else hackattic/.token (one folder up).
TOKEN_FILE = pathlib.Path(__file__).resolve().parent.parent / ".token"


def token():
    tok = os.environ.get("HACKATTIC_TOKEN", "")
    if not tok and TOKEN_FILE.exists():
        # utf-8-sig drops the BOM that PowerShell's Set-Content can add.
        tok = TOKEN_FILE.read_text(encoding="utf-8-sig")
    tok = tok.replace("\ufeff", "").strip()
    if not tok:
        raise SystemExit("No token found: set HACKATTIC_TOKEN or put it in hackattic/.token")
    return tok


def get_problem(challenge):
    url = f"{BASE}/{challenge}/problem?access_token={token()}"
    print(f"GET  {url.replace(token(), '***')}")
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def submit(challenge, solution):
    url = f"{BASE}/{challenge}/solve?access_token={token()}"
    print(f"POST {url.replace(token(), '***')}")
    req = urllib.request.Request(
        url, data=json.dumps(solution).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")

# <-- PASTE THE WHOLE JSON FROM THE PROBLEM ENDPOINT BETWEEN THE TRIPLE QUOTES
PROBLEM = r"""
{"include": "ca9f4ab555efdf29ca80481c0030ea5b"}
"""

# Wang et al.'s classic MD5 collision pair (1 minute of 2004 supercomputer
# time; here it is as a constant). Two different 128-byte blobs that both
# hash to 79054025255fb1a26e4bc422aef54eb4. They differ in exactly six bytes,
# at offsets 19, 45, 59, 83, 109 and 123.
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

KNOWN_DIGEST = "79054025255fb1a26e4bc422aef54eb4"


def make_pair(include: str) -> tuple[bytes, bytes]:
    """Two different files, both containing `include`, with the same MD5.

    The trick is that MD5 is a Merkle-Damgard construction: it eats the
    message 64 bytes at a time, and the only thing carried from one block to
    the next is the 128-bit internal state. BLOCK_A and BLOCK_B are the same
    length (128 bytes = exactly two blocks, so no padding kicks in mid-way)
    and they drive the state to the *same* value. From that point on the
    hash function cannot tell them apart, so feeding both the identical
    suffix keeps them equal:

        MD5(A) == MD5(B)  and  len(A) == len(B)
            ==> MD5(A + S) == MD5(B + S)   for any suffix S

    So we don't have to find a collision containing the server's string --
    we borrow a collision someone else found in 2004 and glue the string on
    the end. Runs in microseconds, which is what the 15-second window wants.
    """
    suffix = b"\n" + include.encode() + b"\n"
    return BLOCK_A + suffix, BLOCK_B + suffix


def check(file_a: bytes, file_b: bytes, include: str) -> str:
    """Assert the three things the grader cares about, return the shared MD5."""
    digest_a = hashlib.md5(file_a).hexdigest()
    digest_b = hashlib.md5(file_b).hexdigest()

    needle = include.encode()
    assert file_a != file_b, "files are identical -- that is not a collision"
    assert digest_a == digest_b, f"hashes differ: {digest_a} vs {digest_b}"
    assert needle in file_a and needle in file_b, "include string missing"
    return digest_a


def solve(problem: dict) -> dict:
    include = problem["include"]
    print(f"include    : {include!r}")

    # Sanity-check the constants before trusting them: a single mistyped hex
    # digit would silently produce two files with two different hashes.
    base = hashlib.md5(BLOCK_A).hexdigest()
    print(f"base blocks: {base} "
          f"({'OK - matches the published pair' if base == KNOWN_DIGEST else 'MISMATCH'})")
    print(f"             differ at byte offsets "
          f"{[i for i in range(len(BLOCK_A)) if BLOCK_A[i] != BLOCK_B[i]]}")

    file_a, file_b = make_pair(include)
    digest = check(file_a, file_b, include)

    print(f"\nfile 1     : {len(file_a)} bytes, md5 {digest}")
    print(f"file 2     : {len(file_b)} bytes, md5 {digest}")
    print(f"identical? : {file_a == file_b}  (must be False)")

    return {
        "files": [
            base64.b64encode(file_a).decode(),
            base64.b64encode(file_b).decode(),
        ]
    }


def main():
    do_submit = "--submit" in sys.argv
    live = "--live" in sys.argv

    if live:
        # Fetch and post back-to-back -- the server only holds the problem
        # open for about 15 seconds.
        problem = get_problem(CHALLENGE)
        print(f"     problem: {json.dumps(problem)}\n")
        solution = solve(problem)
        print()
        status, body = submit(CHALLENGE, solution)
        print(f"\n--> HTTP {status}: {body}")
        return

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
    else:
        print("\n(dry run - add --submit to send it, or --live to fetch a "
              "fresh problem and submit in one go)")


if __name__ == "__main__":
    main()
