import base64
import os
import pathlib

import requests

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

access_token = token()
prob_url = "https://hackattic.com/challenges/the_redis_one/problem?access_token=" + access_token
sol_url = "https://hackattic.com/challenges/the_redis_one/solve?access_token=" + access_token

TYPES = {
    0: "string",
    1: "list",
    2: "set",
    3: "zset",
    4: "hash",
    5: "zset",
    6: "module",
    7: "module",
    9: "hash",      # zipmap
    10: "list",     # ziplist
    11: "set",      # intset
    12: "zset",     # ziplist
    13: "hash",     # ziplist
    14: "list",     # quicklist
    15: "stream",
    16: "hash",     # listpack
    17: "zset",     # listpack
    18: "list",     # quicklist 2
    19: "stream",
    20: "set",      # listpack
    21: "stream",
}

# Value types stored as ONE packed string (ziplist / intset / listpack).
# We only need the key's type, so the blob is skipped, not unpacked.
BLOB_TYPES = (0, 9, 10, 11, 12, 13, 16, 17, 20)


def read_length():
    global pos

    first = data[pos]
    pos += 1
    kind = first >> 6

    if kind == 0:
        return first & 0x3F, False

    if kind == 1:
        value = ((first & 0x3F) << 8) | data[pos]
        pos += 1
        return value, False

    if kind == 2:
        if first not in (0x80, 0x81):
            raise ValueError(f"bad length byte {first:#x} at {pos - 1}")
        size = 4 if first == 0x80 else 8
        value = int.from_bytes(data[pos:pos + size], "big")
        pos += size
        return value, False

    return first & 0x3F, True


def lzf_decompress(comp, expected):
    out = bytearray()
    i = 0
    while i < len(comp):
        ctrl = comp[i]
        i += 1
        if ctrl < 32:                   # literal run of ctrl + 1 bytes
            out += comp[i:i + ctrl + 1]
            i += ctrl + 1
        else:                           # back-reference
            length = ctrl >> 5
            if length == 7:
                length += comp[i]
                i += 1
            # The reference is a negative offset from the current output position.
            ref = len(out) - ((ctrl & 0x1F) << 8) - comp[i] - 1
            i += 1
            # Byte by byte: a reference may overlap the bytes it is producing.
            for _ in range(length + 2):
                out.append(out[ref])
                ref += 1
    if len(out) != expected:
        raise ValueError(f"LZF gave {len(out)} bytes, expected {expected}")
    return bytes(out)


def read_string():
    global pos

    length, is_special = read_length()

    if is_special:
        if length <= 2:                 # 8/16/32-bit integer
            size = 1 << length
            value = int.from_bytes(
                data[pos:pos + size], "little", signed=True
            )
            pos += size
            return str(value).encode()

        if length == 3:                 # LZF-compressed string
            comp_len = read_length()[0]
            raw_len = read_length()[0]
            comp = data[pos:pos + comp_len]
            pos += comp_len
            return lzf_decompress(comp, raw_len)

        raise ValueError(f"unknown string encoding {length}")

    value = data[pos:pos + length]
    pos += length
    return value


response = requests.get(prob_url)
problem = response.json()

check_key = problem["requirements"]["check_type_of"]
data = base64.b64decode(problem["rdb"])

pos = 9                                 # skip the tampered "mySQL" + version
current_db = 0
non_empty_dbs = set()

expiry_millis = None
emoji_value = None
key_type = None

while data[pos] != 0xFF:
    opcode = data[pos]
    pos += 1

    if opcode == 0xFA:                  # AUX
        read_string()
        read_string()

    elif opcode == 0xFE:                # SELECTDB
        current_db = read_length()[0]

    elif opcode == 0xFB:                # RESIZEDB
        read_length()
        read_length()

    elif opcode == 0xFC:                # EXPIRETIME_MS
        expiry_millis = int.from_bytes(
            data[pos:pos + 8], "little"
        )
        pos += 8

    elif opcode == 0xFD:                # EXPIRETIME
        expiry_millis = int.from_bytes(
            data[pos:pos + 4], "little"
        ) * 1000
        pos += 4

    elif opcode == 0xF9:                # IDLE
        read_length()

    elif opcode == 0xF8:                # FREQ
        pos += 1

    else:
        key = read_string()
        non_empty_dbs.add(current_db)

        if opcode in BLOB_TYPES:
            value = read_string()
            if opcode == 0 and any(b > 0x7F for b in key):
                emoji_value = value.decode()

        elif opcode in (1, 2, 14):      # list, set, quicklist
            for _ in range(read_length()[0]):
                read_string()

        elif opcode == 4:               # hash: field, value pairs
            for _ in range(read_length()[0] * 2):
                read_string()

        elif opcode == 3:               # zset, scores as ASCII
            for _ in range(read_length()[0]):
                read_string()
                n = data[pos]
                pos += 1
                if n < 253:             # 253/254/255 = nan/+inf/-inf, no bytes
                    pos += n

        elif opcode == 5:               # zset, scores as binary doubles
            for _ in range(read_length()[0]):
                read_string()
                pos += 8

        elif opcode == 18:              # quicklist 2: container tag + node
            for _ in range(read_length()[0]):
                read_length()
                read_string()

        else:
            # Streams and modules have nested layouts; guessing would desync
            # the cursor and produce wrong answers, so stop instead.
            raise ValueError(f"unsupported value type {opcode} at {pos}")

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

missing = [name for name, value in solution.items() if value is None]
if missing:
    raise SystemExit(f"not submitting, could not find: {missing}")

solve_response = requests.post(sol_url, json=solution)

print("Solve -->")
print("Response.status_code:", solve_response.status_code)
print("Result:", solve_response.text)
