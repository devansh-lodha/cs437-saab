import os
import re
import json
import time
import requests
import websocket
from dotenv import load_dotenv

# Load the token from the .env file in the hackattic folder.
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))

access_token = os.getenv("HACKATTIC_ACCESS_TOKEN")
prob_url = "https://hackattic.com/challenges/websocket_chit_chat/problem?access_token=" + access_token
sol_url = "https://hackattic.com/challenges/websocket_chit_chat/solve?access_token=" + access_token

# The only gaps (in milliseconds) the server uses between two pings.
INTERVALS = (700, 1500, 2000, 2500, 3000)


def closest_interval(elapsed_ms):
    min_interval = 700
    min_diff = float("inf")
    # Our measured time is never exact because of network delay,
    # so pick the allowed interval closest to it.
    for itr in INTERVALS:
        diff = abs(itr - elapsed_ms)
        if diff < min_diff:
            min_diff = diff
            min_interval = itr
    return min_interval

def extract_secret(message):
    secret = ""
    is_secret = False
    # The secret is the text between the two double quotes in the message.
    for s in message:
        # A quote switches between "inside the quotes" and "outside the quotes".
        if s == '"':
            is_secret = not is_secret
            continue
        # Keep only the characters that are inside the quotes.
        if is_secret:
            secret += s
    return secret


def chat_with_server(overall_timeout=240):
    ws = websocket.WebSocket()
    # Connect to the server using the token from the problem.
    ws.connect("wss://hackattic.com/_/ws/" + token)
    # Give up if nothing arrives for 15 seconds.
    ws.settimeout(15)

    # The first message means the chat has started, so start the timer now.
    message = ws.recv()
    last_ping = time.perf_counter()
    # Stop trying after overall_timeout seconds in total.
    deadline = last_ping + overall_timeout
    pings = 0
    good = 0

    print("Chatting -->")
    try:
        while time.perf_counter() < deadline:
            # Wait for the next message and note the exact time it arrived.
            message = ws.recv()
            now = time.perf_counter()

            # On each ping, reply with how long it has been since the previous one.
            if message == "ping!":
                elapsed_ms = (now - last_ping) * 1000
                # This ping is the starting point for timing the next one.
                last_ping = now
                pings += 1
                guess = closest_interval(elapsed_ms)
                ws.send(str(guess))
                print(f"  ping #{pings} measured {elapsed_ms:8.1f} ms -> answered {guess}")
            # The server says our last answer was right.
            elif message == "good!":
                good += 1
            # All answers were right; this message contains the secret.
            elif message.startswith("congratulations!"):
                print("  server: ", message)
                secret_message = extract_secret(message)
                return secret_message

    except websocket.WebSocketTimeoutException:
        print("  timed out waiting for a ping")
    # The server closes the connection if an answer is wrong.
    except websocket.WebSocketConnectionClosedException:
        print("  server closed the connection!!")
    # Always print a summary and close the connection, whatever happened.
    finally:
        print(f"  {pings} pings, {good} confirmed")
        ws.close()

    return None


# Get the problem; it contains the token needed to open the WebSocket.
response = requests.get(prob_url)
token = response.json()["token"]
print("Response -->")
print("  Response.status_code: ", response.status_code)
print("  token: ", token)



secret = chat_with_server()
print("Secret: ", secret)


# Send the secret to the server.
solve_response = requests.post(sol_url, json={"secret": secret})
print("Solve -->")
print("  Response.status_code: ", solve_response.status_code)
print("  Result: ", solve_response.text)
