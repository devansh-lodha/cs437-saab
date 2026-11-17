# Hackattic notes

Each of us adds our own short summary: what tripped us up on each challenge, and how we got past it. The agreed solutions are in `hackattic/<challenge>/solve.py`.

## Devansh

- Collision course: my first version vendored Stevens' `fastcoll` and compiled it to build a fresh collision after the string. That was heavy machinery for nothing. The challenge only needs the string somewhere in each file, and MD5 works block by block, so two colliding blocks stay colliding when the same suffix is appended. Appending the string to a precomputed colliding pair solves it instantly, in plain Python.
- WebSocket chit chat: the server also sends `good!` after each correct answer, and timing from those gives wrong intervals. I timed only between `ping!` messages and snapped each gap to the nearest allowed interval (700, 1500, 2000, 2500, 3000 ms). The closest two are 500 ms apart, so normal network jitter never picks the wrong one.
- Visual basic math: the operators were harder than the digits. The digits read reliably once I scaled them 2x before OCR, but the operators needed shape rules: three separate pieces is ÷, a flat wide mark is -, and so on. I also cut my first line segmentation down to one split at the first horizontal gap.
- The one with Redis: the snapshot's header is tampered with, so I skip it instead of trusting it. Then a simplified version that searched for opcode bytes broke whenever a value happened to contain one. I went back to a small parser that walks records in order and skips each payload by its exact length, so payload bytes are never read as opcodes.
