import os
import pathlib
import requests
import easyocr
import numpy as np
from io import BytesIO
from PIL import Image, ImageOps
from scipy import ndimage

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

prob_url = (
    "https://hackattic.com/challenges/visual_basic_math/problem"
    "?access_token=" + access_token
)

sol_url = (
    "https://hackattic.com/challenges/visual_basic_math/solve"
    "?access_token=" + access_token
)


# Get problem
response = requests.get(prob_url, timeout=15)
response.raise_for_status()

image_url = response.json()["image_url"]

print("Image URL:", image_url)


# Download image
image_response = requests.get(image_url, timeout=15)
image_response.raise_for_status()

img = Image.open(
    BytesIO(image_response.content)
).convert("RGB")

img.save(
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "problem.png"
    )
)


# ---------------- OCR preprocessing ----------------

pixels = np.array(img).astype(int)

brightest = pixels.max(axis=2)
spread = brightest - pixels.min(axis=2)

# Dark/gray pixels -> likely symbols
symbol_mask = (brightest < 120) & (spread < 30)

# Include colored/dark ink as well
ink_mask = symbol_mask | (spread > 60)

black_white = np.where(
    ink_mask,
    0,
    255
).astype(np.uint8)


# OCR
reader = easyocr.Reader(
    ["en"],
    gpu=False,
    verbose=False
)


# Find individual rows
line_labels = ndimage.label(
    ink_mask.any(axis=1)
)[0]


result = 0

print("\nLines:")

for rows in ndimage.find_objects(line_labels):

    # ---------------- Find operator ----------------

    symbol = symbol_mask[rows]

    ys, xs = np.nonzero(symbol)

    height = ys.max() - ys.min() + 1
    width = xs.max() - xs.min() + 1

    if ndimage.label(symbol)[1] == 3:
        operator = "÷"

    elif height * 2 < width:
        operator = "-"

    else:
        # "+" has a solid vertical stroke down its centre; "x" only crosses
        # the centre at one point.
        box = symbol[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        mid = box.shape[1] // 2
        centre_fill = box[:, max(mid - 1, 0):mid + 2].any(axis=1).mean()
        operator = "+" if centre_fill > 0.8 else "x"

    # ---------------- Find number ----------------

    # OCR only the digits to t read ahe right of the operator, so the operator can
    # never bes an extra leading digit (÷ came back as "7" in testing).
    digits = np.ascontiguousarray(black_white[rows][:, xs.max() + 1:])

    line = ImageOps.expand(
        Image.fromarray(digits),
        20,
        fill=255
    )

    text = "".join(
        reader.readtext(
            np.array(line),
            detail=0,
            allowlist="0123456789"
        )
    )

    if len(text) != 7:
        raise SystemExit(f"OCR read {text!r}, expected 7 digits; not submitting")

    number = int(text)


    # ---------------- Calculate ----------------

    if operator == "+":
        result += number

    elif operator == "-":
        result -= number

    elif operator == "x":
        result *= number

    elif operator == "÷":
        result //= number


    print(
        f"{text:<10} -> {operator} {number:<10} -> {result}"
    )


print("\nFinal result:", result)


# Submit
solve_response = requests.post(
    sol_url,
    json={"result": result},
    timeout=15
)

print("\nSubmit:")
print("Status:", solve_response.status_code)
print("Response:", solve_response.text)