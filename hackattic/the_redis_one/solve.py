import base64
import os
import pathlib

import requests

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

access_token = token()
prob_url = "https://hackattic.com/challenges/the_redis_one/problem?access_token=" + access_token
sol_url = "https://hackattic.com/challenges/the_redis_one/solve?access_token=" + access_token

# Every key in the file starts with a type byte.
# This maps that byte to the type name Redis shows to users.
# Many bytes map to the same name because Redis stores small values in compact formats.
TYPES = {
    0: "string",
    1: "list",
    2: "set",
    3: "zset",
    4: "hash",
    5: "zset",
    6: "module",
    7: "module",
    9: "hash",
    10: "list",
    11: "set",
    12: "zset",
    13: "hash",
    14: "list",
    15: "stream",
    16: "hash",
    17: "zset",
    18: "list",
    19: "stream",
    20: "set",
    21: "stream",
}

# These types store their whole value as one single string.
# We only need the type, so we read that string and skip it without unpacking it.
BLOB_TYPES = (0, 9, 10, 11, 12, 13, 16, 17, 20)


def read_length():
    global pos

    first = data[pos]
    pos += 1
    # The top 2 bits of the first byte tell how the length is stored.
    kind = first >> 6

    # 00: the length is the remaining 6 bits (0 to 63).
    if kind == 0:
        return first & 0x3F, False

    # 01: the length is 14 bits, the remaining 6 bits plus the next byte.
    if kind == 1:
        value = ((first & 0x3F) << 8) | data[pos]
        pos += 1
        return value, False

    # 10: the length is in the next 4 bytes (0x80) or 8 bytes (0x81), big-endian.
    if kind == 2:
        if first not in (0x80, 0x81):
            raise ValueError(f"bad length byte {first:#x} at {pos - 1}")
        size = 4 if first == 0x80 else 8
        value = int.from_bytes(data[pos:pos + size], "big")
        pos += size
        return value, False

    # 11: not a length but a special string format (integer or compressed).
    # The remaining 6 bits say which format; True marks it as special.
    return first & 0x3F, True


def lzf_decompress(comp, expected):
    out = bytearray()
    i = 0
    while i < len(comp):
        # Each step starts with a control byte.
        ctrl = comp[i]
        i += 1
        # Control byte below 32: copy the next (ctrl + 1) bytes as they are.
        if ctrl < 32:
            out += comp[i:i + ctrl + 1]
            i += ctrl + 1
        # Otherwise: repeat bytes we already wrote earlier in the output.
        else:
            # Top 3 bits give the copy length; 7 means the next byte adds more length.
            length = ctrl >> 5
            if length == 7:
                length += comp[i]
                i += 1
            # out is our final string that we will return
            # last 5 bits of ctrl + comp[i] tells how far back to go.
            # How far back in the output to start copying from.
            ref = len(out) - ((ctrl & 0x1F) << 8) - comp[i] - 1
            i += 1
            # Copy one byte at a time, because the copy can overlap bytes it is still writing.
            for _ in range(length + 2):
                out.append(out[ref])
                ref += 1
    # Check that the result has the size the file said it should have.
    if len(out) != expected:
        raise ValueError(f"LZF gave {len(out)} bytes, expected {expected}")
    return bytes(out)


def read_string():
    global pos

    length, is_special = read_length()

    if is_special:
        # Formats 0, 1, 2: the string is a number stored in 1, 2 or 4 bytes.
        if length <= 2:
            size = 1 << length
            value = int.from_bytes(
                data[pos:pos + size], "little", signed=True
            )
            pos += size
            # Turn the number back into text, as Redis would show it.
            return str(value).encode()

        # Format 3: the string is LZF-compressed.
        if length == 3:
            # First the compressed size, then the original size.
            comp_len = read_length()[0]
            raw_len = read_length()[0]
            comp = data[pos:pos + comp_len]
            pos += comp_len
            return lzf_decompress(comp, raw_len)

        raise ValueError(f"unknown string encoding {length}")

    # Normal string: just take the next `length` bytes.
    value = data[pos:pos + length]
    pos += length
    return value


response = requests.get(prob_url)
problem = response.json()

# The key whose type we must report.
check_key = problem["requirements"]["check_type_of"]
# The Redis dump file, sent as base64 text.
data = base64.b64decode(problem["rdb"])

# Skip the 9-byte header ("REDIS" + version; Hackattic changes it to "mySQL").
pos = 9
current_db = 0
# Databases that contain at least one key.
non_empty_dbs = set()

expiry_millis = None
emoji_value = None
key_type = None

# Read the file one record at a time until the end marker 0xFF.
while data[pos] != 0xFF:
    # Every record starts with one byte saying what kind of record it is.
    opcode = data[pos]
    pos += 1

    # 0xFA: extra info like the Redis version; a name and a value, both skipped.
    if opcode == 0xFA:
        read_string()
        read_string()

    # 0xFE: switch to another database; the keys that follow belong to it.
    elif opcode == 0xFE:
        current_db = read_length()[0]

    # 0xFB: size hints for the database (key count, expiring-key count); skipped.
    elif opcode == 0xFB:
        read_length()
        read_length()

    # 0xFC: the next key has an expiry time, stored as 8 bytes in milliseconds.
    elif opcode == 0xFC:
        expiry_millis = int.from_bytes(
            data[pos:pos + 8], "little"
        )
        pos += 8

    # 0xFD: older expiry format, 4 bytes in seconds, so multiply by 1000.
    elif opcode == 0xFD:
        expiry_millis = int.from_bytes(
            data[pos:pos + 4], "little"
        ) * 1000
        pos += 4

    # 0xF9: how long the key has been idle (for eviction); skipped.
    elif opcode == 0xF9:
        read_length()

    # 0xF8: how often the key is used (1 byte, for eviction); skipped.
    elif opcode == 0xF8:
        pos += 1

    # Any other byte is a key: the opcode is its type, then comes the key name, then the value.
    else:
        key = read_string()
        # This database has a key, so it is not empty.
        non_empty_dbs.add(current_db)

        # Value stored as one string: read it in one go.
        if opcode in BLOB_TYPES:
            value = read_string()
            # The emoji key is the only string key with non-ASCII bytes.
            if opcode == 0 and any(b > 0x7F for b in key):
                emoji_value = value.decode()

        # Plain list, set, or old quicklist: a count, then that many strings.
        elif opcode in (1, 2, 14):
            for _ in range(read_length()[0]):
                read_string()

        # Plain hash: a count of pairs, then field and value for each pair.
        elif opcode == 4:
            for _ in range(read_length()[0] * 2):
                read_string()

        # Old sorted set: each member is followed by its score written as text.
        elif opcode == 3:
            for _ in range(read_length()[0]):
                read_string()
                n = data[pos]
                pos += 1
                # 253, 254, 255 mean NaN, +inf, -inf and have no extra bytes.
                if n < 253:
                    pos += n

        # Newer sorted set: each member is followed by an 8-byte score.
        elif opcode == 5:
            for _ in range(read_length()[0]):
                read_string()
                pos += 8

        # Newer list: a count of nodes; each node is a format tag plus one string.
        elif opcode == 18:
            for _ in range(read_length()[0]):
                read_length()
                read_string()

        # Streams and modules have complex layouts. Guessing would put us at the
        # wrong position and give wrong answers, so stop with an error instead.
        else:
            raise ValueError(f"unsupported value type {opcode} at {pos}")

        # If this is the key we were asked about, save its type name.
        if key.decode(errors="replace") == check_key:
            key_type = TYPES.get(opcode, f"unknown({opcode})")


solution = {
    "db_count": len(non_empty_dbs),
    "emoji_key_value": emoji_value,
    "expiry_millis": expiry_millis,
    check_key: key_type,
}

print("Solution -->")
print(solution)

# Some dumps do not contain the expiring key; do not send an incomplete answer.
missing = [name for name, value in solution.items() if value is None]
if missing:
    raise SystemExit(f"not submitting, could not find: {missing}")

solve_response = requests.post(sol_url, json=solution)

print("Solve -->")
print("Response.status_code:", solve_response.status_code)
print("Result:", solve_response.text)
