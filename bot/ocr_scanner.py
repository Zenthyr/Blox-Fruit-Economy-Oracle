"""Read a trade screenshot: Tesseract reads item names, OpenCV matches icons from templates/<item_id>.png.

The left half of the image is treated as one offer and the right half as the other, so the trade window
should be centred (as in a full-screen capture). The result is always a draft that players confirm.
"""
import io
import re
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np
import pytesseract
from PIL import Image

WIDTH = 1280
MAX_BYTES, MAX_PIXELS = 8_000_000, 12_000_000
ICON_SIZES = range(24, 77, 4)          # pixels, on a half-size (640 wide) copy
ICON_THRESHOLD = 0.82


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def aliases(items):
    out = {}
    for i, x in items.items():
        name = x["name"]
        out[norm(name)] = i
        if x["kind"] == "perm":
            out[norm(name.replace("Permanent", "Perm"))] = i
    return out


def decode(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Image is larger than 8 MB.")
    try:
        w, h = Image.open(io.BytesIO(data)).size      # header only: rejects huge images early
    except Exception as exc:
        raise ValueError("That file is not a readable image.") from exc
    if w * h > MAX_PIXELS or min(w, h) < 200:
        raise ValueError("Image must be at least 200 px per side and at most 12 megapixels.")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("Unsupported image format. Use PNG or JPEG.")
    return cv2.resize(img, (WIDTH, round(img.shape[0] * WIDTH / img.shape[1])))


def read_names(gray, names):
    """[(item, x, y, score)] from OCR. Two passes: plain, and white-text isolation for in-game fonts."""
    found = []
    big = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    for img in (big, cv2.threshold(big, 200, 255, cv2.THRESH_BINARY_INV)[1]):
        d = pytesseract.image_to_data(img, config="--psm 11", output_type=pytesseract.Output.DICT, timeout=15)
        lines = {}
        for n, word in enumerate(d["text"]):
            if norm(word):
                key = (d["block_num"][n], d["par_num"][n], d["line_num"][n])
                lines.setdefault(key, []).append(n)
        for idx in lines.values():
            used = set()
            for size in (4, 3, 2, 1):               # longest first: "Dark Blade" before "Dark"
                for start in range(len(idx) - size + 1):
                    span = idx[start:start + size]
                    if used & set(span):
                        continue
                    text = norm("".join(d["text"][n] for n in span))
                    best = max(names, key=lambda a: SequenceMatcher(None, text, a).ratio())
                    score = SequenceMatcher(None, text, best).ratio()
                    if score < (1.0 if len(best) <= 5 else 0.86):
                        continue
                    used |= set(span)
                    x = sum(d["left"][n] + d["width"][n] / 2 for n in span) / size / 2
                    y = sum(d["top"][n] + d["height"][n] / 2 for n in span) / size / 2
                    found.append((names[best], x, y, 1 + score))     # text outranks icons
    return found


def match_icons(gray, items, template_dir):
    found, small = [], cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    for path in Path(template_dir).glob("*.png"):
        tpl = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if tpl is None or path.stem not in items:
            continue
        for size in ICON_SIZES:
            t = cv2.resize(tpl, (size, round(size * tpl.shape[0] / tpl.shape[1])), interpolation=cv2.INTER_AREA)
            if t.shape[0] > small.shape[0] or t.std() < 1:
                continue
            res = cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED)
            res[~np.isfinite(res)] = 0
            for _ in range(8):
                _, score, _, (x, y) = cv2.minMaxLoc(res)
                if score < ICON_THRESHOLD:
                    break
                found.append((path.stem, (x + size / 2) * 2, (y + t.shape[0] / 2) * 2, float(score)))
                res[max(0, y - size // 2):y + size // 2, max(0, x - size // 2):x + size // 2] = 0
    return found


def scan(data, items, template_dir=Path(__file__).parent / "templates"):
    """{'left': {id: qty}, 'right': {id: qty}, 'seconds': float}; raises ValueError if unusable."""
    start = time.monotonic()
    gray = decode(data)
    hits = read_names(gray, aliases(items)) + match_icons(gray, items, template_dir)
    kept = []
    for hit in sorted(hits, key=lambda h: -h[3]):       # one detection per slot
        if all(np.hypot(hit[1] - k[1], hit[2] - k[2]) > WIDTH * 0.07 for k in kept):
            kept.append(hit)
    left = Counter(h[0] for h in kept if h[1] < WIDTH / 2)
    right = Counter(h[0] for h in kept if h[1] >= WIDTH / 2)
    if not left or not right:
        raise ValueError("I couldn't find items on both sides. Send a clear, uncropped trade window.")
    if max(sum(left.values()), sum(right.values())) > 4:
        raise ValueError("Found more than 4 items on one side. Crop out chat and inventory, keeping the window centred.")
    return {"left": dict(left), "right": dict(right), "seconds": round(time.monotonic() - start, 1)}
