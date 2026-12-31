"""Static TFT status artwork. Never applied to live video."""
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
import random

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .cards import _gradient, backdrop

PRESETS = ("sunset", "alpine", "aurora", "midnight")
PHOTO = Path("/var/lib/tftpush-web/background.jpg")
MAX_BYTES = 512 * 1024


def selected(name):
    if name == "custom":
        try:
            with PHOTO.open("rb") as source:
                data = source.read(MAX_BYTES + 1)
            if 0 < len(data) <= MAX_BYTES:
                return data
        except OSError:
            pass
    return name if name in PRESETS else "sunset"


def decode(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Photo too large.")
    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            if image.width > 1920 or image.height > 1080 or min(image.size) < 32:
                raise ValueError("Choose a larger landscape photo or crop it first.")
            image.load()
            clean = image.convert("RGB")
            clean.info.clear()
            return clean
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid JPEG photo.") from exc


def normalize(data):
    image = decode(data)
    for quality in (85, 70, 50):
        out = BytesIO()
        image.save(out, "JPEG", quality=quality)
        if out.tell() <= MAX_BYTES:
            return out.getvalue()
    raise ValueError("Photo too detailed. Try a smaller image.")


def landscape(w, h, night):
    rng = random.Random(42)
    sky = [(0, (3, 8, 37)), (.48, (14, 84, 108)), (1, (85, 221, 181))] if night else [
        (0, (35, 19, 80)), (.35, (203, 66, 106)), (.62, (255, 172, 94)), (1, (255, 224, 145))]
    img = _gradient(w, h, sky)
    draw = ImageDraw.Draw(img)
    if night:
        lights = Image.new("RGB", img.size)
        aurora = ImageDraw.Draw(lights)
        for x in range(w):
            t = x / w
            y = h * (.32 + .11 * math.sin(t * 10) + .06 * math.cos(t * 20))
            length = h * rng.uniform(.12, .4)
            aurora.line((x, y - length, x, y), fill=(11, 100, 76))
            aurora.line((x, y - .035*h, x, y), fill=(54, 190, 136))
        from PIL import ImageChops
        img = ImageChops.screen(img, lights.filter(ImageFilter.GaussianBlur(max(1, h // 55))))
        draw = ImageDraw.Draw(img)
        for _ in range(w*h // 1900):
            draw.point((rng.randrange(w), rng.randrange(max(1, h//2))), (196, 232, 255))
    else:
        x, y, r = w * .41, h * .37, min(w, h) * .13
        draw.ellipse((x-r, y-r, x+r, y+r), fill=(255, 226, 147))
    layers = [(42, 81, 119), (20, 44, 77), (6, 16, 40)] if night else [
        (126, 55, 106), (65, 34, 82), (25, 16, 53)]
    for i, colour in enumerate(layers):
        base = h * (.64 + i * .145)
        step = max(1, int(min(w, h) * .42))
        for x in range(-step, w, step):
            top = base - rng.uniform(.14, .39) * h
            peak = x + step * rng.uniform(.28, .68)
            draw.polygon([(x-step, h), (x-step, base+.13*h), (peak, top),
                          (x+2*step, base+.08*h), (x+2*step, h)], fill=colour)
            if i == 0:
                snow = (110, 176, 194) if night else (255, 174, 158)
                draw.polygon([(peak, top), (peak + .28*step, top+.11*h),
                              (peak+.04*step, top+.055*h), (peak-.06*step, top+.09*h)], fill=snow)
    # Road bends into the valley.
    for y in range(int(h*.76), h):
        t = max(0.0, (y / h - .76) / .24)
        cx = w*(.49-.08*t+.026*math.sin(t*6))
        r = w*(.003+.115*t*t)
        draw.line((cx-r,y,cx+r,y), (41, 43, 69))
        if int(t**.55*14) % 2:
            draw.line((cx-r*.018,y,cx+r*.018,y), (255, 222, 137))
    return img


@lru_cache(maxsize=2)
def background(choice, w, h):
    if isinstance(choice, bytes):
        try:
            photo = ImageOps.fit(decode(choice), (w, h), method=Image.Resampling.LANCZOS)
            return Image.blend(photo, Image.new("RGB", (w, h), (5, 6, 21)), .30)
        except (ValueError, OSError):
            pass
    elif choice == "midnight":
        return _gradient(w, h, [(0, (5, 10, 26)), (.72, (23, 33, 65)), (1, (3, 5, 17))])
    elif choice in ("alpine", "aurora"):
        return landscape(w, h, choice == "aurora")
    return backdrop(w, h)
