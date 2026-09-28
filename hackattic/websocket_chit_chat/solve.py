import os
import re
import json
import time
import requests
import websocket
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))

access_token = os.getenv("HACKATTIC_ACCESS_TOKEN")
prob_url = "https://hackattic.com/challenges/websocket_chit_chat/problem?access_token=" + access_token
sol_url = "https://hackattic.com/challenges/websocket_chit_chat/solve?access_token=" + access_token

INTERVALS = (700, 1500, 2000, 2500, 3000)


def closest_interval(elapsed_ms):
    min_interval = 700
    min_diff = float("inf")
    for itr in INTERVALS:
        diff = abs(itr - elapsed_ms)
        if diff < min_diff:
            min_diff = diff
            min_interval = itr
    return min_interval

def extract_secret(message):
    secret = ""
    is_secret = False
    for s in message:
        if s == '"':
            is_secret = not is_secret
            continue
        if is_secret:
            secret += s
    return secret


def chat_with_server(overall_timeout=240):
    ws = websocket.WebSocket()
    ws.connect("wss://hackattic.com/_/ws/" + token)
    ws.settimeout(15)

    message = ws.recv()
    last_ping = time.perf_counter()
    deadline = last_ping + overall_timeout
    pings = 0
    good = 0

    print("Chatting -->")
    try:
        while time.perf_counter() < deadline:
            message = ws.recv()
            now = time.perf_counter()

            if message == "ping!":
                elapsed_ms = (now - last_ping) * 1000
                last_ping = now
                pings += 1
                guess = closest_interval(elapsed_ms)
                ws.send(str(guess))
                print(f"  ping #{pings} measured {elapsed_ms:8.1f} ms -> answered {guess}")
            elif message == "good!":
                good += 1
            elif message.startswith("congratulations!"):
                print("  server: ", message)
                secret_message = extract_secret(message)
                return secret_message
                
    except websocket.WebSocketTimeoutException:
        print("  timed out waiting for a ping")
    except websocket.WebSocketConnectionClosedException:
        print("  server closed the connection!!")
    finally:
        print(f"  {pings} pings, {good} confirmed")
        ws.close()

    return None


response = requests.get(prob_url)
token = response.json()["token"]
print("Response -->")
print("  Response.status_code: ", response.status_code)
print("  token: ", token)



secret = chat_with_server()
print("Secret: ", secret)


solve_response = requests.post(sol_url, json={"secret": secret})
print("Solve -->")
print("  Response.status_code: ", solve_response.status_code)
print("  Result: ", solve_response.text)
