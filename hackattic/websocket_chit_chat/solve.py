import os
import pathlib
import re
import statistics
import time
import requests
import websocket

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


# -------------------- CONFIG --------------------

INTERVALS = [700, 1500, 2000, 2500, 3000]
MAX_ATTEMPTS = 30
TIMEOUT = 15

# Hybrid threshold (ms). The closest intervals are 500 ms apart, so a reading
# can be off by up to 250 ms and still round correctly; live runs were never
# off by more than ~13 ms. In simulation, accuracy was identical for any
# threshold from 50 to 150 (inside that range the robust estimates agree with
# plain rounding anyway), so this only sets how many pings skip the
# cross-check. 100 lets ~98% of normal pings take the fast path while keeping
# 150 ms of clearance from the rounding boundary for anything accepted
# without a cross-check.
FAST_PATH_MS = 100

# How many recent pings the robust path's trend line is fitted to.
TREND_WINDOW = 10

TOKEN = token()

PROBLEM_URL = (
    "https://hackattic.com/challenges/websocket_chit_chat/problem"
    "?access_token=" + TOKEN
)

SOLVE_URL = (
    "https://hackattic.com/challenges/websocket_chit_chat/solve"
    "?access_token=" + TOKEN
)

WS_URL = "wss://hackattic.com/_/ws/"


# -------------------- HELPERS --------------------

def get_problem():
    r = requests.get(PROBLEM_URL, timeout=10)
    r.raise_for_status()
    return r.json()


def extract_secret(message):
    # Most reliable case: secret appears inside quotes
    match = re.search(r'"([^"]+)"', message)
    if match:
        return match.group(1)

    # Fallback
    match = re.search(r"'([^']+)'", message)
    if match:
        return match.group(1)

    return None


def closest_interval(ms):
    return min(INTERVALS, key=lambda x: abs(x - ms))


def trend_at(ys, x):
    """Theil-Sen line through (0, ys[0]) .. (n-1, ys[-1]), evaluated at x.

    Uses the median of all pairwise slopes, so one spiked ping among the
    points cannot tilt the line the way a least-squares fit would.
    """
    n = len(ys)
    slope = statistics.median(
        (ys[j] - ys[i]) / (j - i) for i in range(n) for j in range(i + 1, n)
    )
    intercept = statistics.median(y - slope * i for i, y in enumerate(ys))
    return intercept + slope * x


class IntervalTracker:
    """Turns ping arrival times into answers using the hybrid strategy.

    Fast path: round the time since the previous ping.
    Robust path: round the median of three estimates. Each one fails in a
    different situation, so a single bad estimate is always outvoted:
      1. diff   time since the previous ping
                -> wrong right after a late ping (the gap is short by the delay)
      2. skip   time since the ping before that, minus our answer in between
                -> immune to a late previous ping
      3. trend  time since the greeting minus all answers, corrected by a
                robust trend line through the last TREND_WINDOW offsets
                -> removes the server's slow drift and averages out jitter
    """

    def __init__(self, t0):
        self.t0 = self.previous = t0
        self.cum_guessed = 0.0      # sum of all answers so far (ms)
        self.offsets = []           # measured minus answered timeline (ms)
        self.prev_error = 0.0       # previous reading minus its answer (ms)

    def _trend_estimate(self, now):
        cum_est = (now - self.t0) * 1000 - self.cum_guessed
        recent = self.offsets[-TREND_WINDOW:]
        # Theil-Sen shrugs off roughly 1 outlier in 4. With only 3-4 points a
        # single late ping can tilt the line, so until there are 5 fall back
        # to the plain median, which already ignores 1 outlier in 3.
        if len(recent) >= 5:
            return cum_est - trend_at(recent, len(recent))
        if recent:
            return cum_est - statistics.median(recent)
        return cum_est

    def answer(self, now):
        """Returns (guess, elapsed_ms, path) for a ping that arrived at now."""
        elapsed_ms = (now - self.previous) * 1000
        self.previous = now

        guess = closest_interval(elapsed_ms)

        # Round directly only if this reading AND the previous one were both
        # close to an interval. A late previous ping shortens this gap by the
        # same amount, so a big previous error means this reading is suspect
        # even if it happens to land near an interval.
        if (abs(elapsed_ms - guess) <= FAST_PATH_MS
                and abs(self.prev_error) <= FAST_PATH_MS):
            path = "fast"
        else:
            estimates = [
                elapsed_ms,
                elapsed_ms + self.prev_error,
                self._trend_estimate(now),
            ]
            guess = closest_interval(statistics.median(estimates))
            path = "robust"

        # Both paths keep the timeline state current, so the robust estimate
        # is ready the moment it is needed.
        self.prev_error = elapsed_ms - guess
        self.cum_guessed += guess
        self.offsets.append((now - self.t0) * 1000 - self.cum_guessed)
        return guess, elapsed_ms, path


def solve_once(token):
    ws = None

    try:
        ws = websocket.create_connection(
            WS_URL + token,
            timeout=TIMEOUT
        )

        # Server greeting
        message = ws.recv()

        if not message:
            return None

        print("Server:", message)

        # Anchor timing from the greeting
        tracker = IntervalTracker(time.monotonic())

        while True:
            message = ws.recv()

            if message is None:
                return None

            print("Server:", message)

            # Challenge sends ping!
            if message == "ping!":
                guess, elapsed_ms, path = tracker.answer(time.monotonic())

                print(
                    f"Measured: {elapsed_ms:.2f} ms "
                    f"-> Guess: {guess} ms ({path})"
                )

                ws.send(str(guess))

            elif message == "good!":
                continue

            elif message.startswith("congratulations!"):
                secret = extract_secret(message)

                if secret:
                    print("Secret:", secret)
                    return secret

                return None

            elif any(
                word in message.lower()
                for word in ["sorry", "expired", "wrong", "closing", "ouch"]
            ):
                print("Server rejected/closed:", message)
                return None

    except (
        websocket.WebSocketException,
        ConnectionError,
        TimeoutError,
        OSError
    ) as e:
        print("Connection error:", e)
        return None

    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass


# -------------------- MAIN --------------------

def main():
    # Get a fresh problem instance/token if required
    problem = get_problem()

    token = problem.get("token")

    if not token:
        raise RuntimeError("No WebSocket token returned by problem endpoint")

    for attempt in range(1, MAX_ATTEMPTS + 1):
        print(f"\nAttempt {attempt}/{MAX_ATTEMPTS}")

        secret = solve_once(token)

        if secret:
            response = requests.post(
                SOLVE_URL,
                json={"secret": secret},
                timeout=10
            )

            print("Submit:", response.status_code)
            print(response.text)
            return

        print("Attempt failed. Retrying...")

        # Refresh challenge/token before next attempt
        try:
            problem = get_problem()
            token = problem.get("token", token)
        except Exception as e:
            print("Could not refresh token:", e)

    print("Failed after all attempts.")


if __name__ == "__main__":
    main()
