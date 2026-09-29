import os
import pathlib
import requests
import easyocr
import numpy as np
from io import BytesIO
from PIL import Image, ImageOps
from scipy import ndimage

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

prob_url = (
    "https://hackattic.com/challenges/visual_basic_math/problem"
    "?access_token=" + access_token
)

sol_url = (
    "https://hackattic.com/challenges/visual_basic_math/solve"
    "?access_token=" + access_token
)


# Ask the server for a problem; it replies with a link to an image.
response = requests.get(prob_url, timeout=15)
# Stop with an error if the server did not answer with success.
response.raise_for_status()

image_url = response.json()["image_url"]

print("Image URL:", image_url)


# Download the image.
image_response = requests.get(image_url, timeout=15)
image_response.raise_for_status()

# Open the downloaded bytes as an image, with 3 colour channels (red, green, blue).
img = Image.open(
    BytesIO(image_response.content)
).convert("RGB")

# Save a copy next to this script so we can look at it later.
img.save(
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "problem.png"
    )
)


# Turn the image into a grid of numbers: height x width x 3 colour values.
pixels = np.array(img).astype(int)

# For each pixel: its strongest colour value, and how different its colours are.
# Grey or black pixels have almost equal colours (small spread).
# Coloured pixels have a large spread.
brightest = pixels.max(axis=2)
spread = brightest - pixels.min(axis=2)

# The operator symbols are drawn in dark grey: dark and almost no colour.
symbol_mask = (brightest < 120) & (spread < 30)

# "Ink" is everything that is written: the grey symbols plus the coloured digits.
ink_mask = symbol_mask | (spread > 60)

# Make a clean black-and-white image: ink becomes black (0), the rest white (255).
black_white = np.where(
    ink_mask,
    0,
    255
).astype(np.uint8)


# Create the OCR reader for English, running on the CPU.
reader = easyocr.Reader(
    ["en"],
    gpu=False,
    verbose=False
)


# Mark each image row that has any ink, then group touching rows together.
# Each group is one line of the problem, like "+ 1234567".
line_labels = ndimage.label(
    ink_mask.any(axis=1)
)[0]


result = 0

print("\nLines:")

# Go through the lines from top to bottom; `rows` is the slice of the image for one line.
for rows in ndimage.find_objects(line_labels):

    # Only the operator pixels of this line.
    symbol = symbol_mask[rows]

    # Coordinates of every operator pixel.
    ys, xs = np.nonzero(symbol)

    # Size of the box around the operator.
    height = ys.max() - ys.min() + 1
    width = xs.max() - xs.min() + 1

    # The divide sign is made of 3 separate pieces: a dot, a bar, and a dot.
    if ndimage.label(symbol)[1] == 3:
        operator = "÷"

    # The minus sign is much wider than it is tall.
    elif height * 2 < width:
        operator = "-"

    # Only "+" and "x" are left.
    else:
        # "+" has a full vertical line through its middle column;
        # "x" only touches the middle column at one point.
        box = symbol[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        mid = box.shape[1] // 2
        # Fraction of rows that have ink in the middle 3 columns.
        centre_fill = box[:, max(mid - 1, 0):mid + 2].any(axis=1).mean()
        operator = "+" if centre_fill > 0.8 else "x"

    # Cut out only the part to the right of the operator, so OCR sees only digits.
    # (When the operator was included, OCR read "÷" as a "7".)
    digits = np.ascontiguousarray(black_white[rows][:, xs.max() + 1:])

    # Add a 20-pixel white border; OCR works better with space around the text.
    line = ImageOps.expand(
        Image.fromarray(digits),
        20,
        fill=255
    )

    # Read the text, allowing only digits, and join the pieces together.
    text = "".join(
        reader.readtext(
            np.array(line),
            detail=0,
            allowlist="0123456789"
        )
    )

    # Every number in this challenge has 7 digits; anything else means OCR made a mistake.
    if len(text) != 7:
        raise SystemExit(f"OCR read {text!r}, expected 7 digits; not submitting")

    number = int(text)


    # Apply the operator to the running result, top to bottom.
    if operator == "+":
        result += number

    elif operator == "-":
        result -= number

    elif operator == "x":
        result *= number

    # Division keeps only the whole-number part.
    elif operator == "÷":
        result //= number


    print(
        f"{text:<10} -> {operator} {number:<10} -> {result}"
    )


print("\nFinal result:", result)


# Send the final answer to the server.
solve_response = requests.post(
    sol_url,
    json={"result": result},
    timeout=15
)

print("\nSubmit:")
print("Status:", solve_response.status_code)
print("Response:", solve_response.text)