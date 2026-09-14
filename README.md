# cs437-saab

## hackattic

Solutions for hackattic challenges, one self-contained folder each under `hackattic/`:

- collision_course (standard library only)
- websocket_chit_chat (needs `hackattic/websocket_chit_chat/requirements.txt`)

Put your hackattic access token in `hackattic/.token` (gitignored) or the `HACKATTIC_TOKEN` environment variable. If a folder has a `requirements.txt`, install it first. Then run from the repository root:

```text
python hackattic/collision_course/solve.py --live
python hackattic/websocket_chit_chat/solve.py
```

Each command fetches a fresh problem and submits the answer.