"""Reading the stamped speed (stamp.py), on pictures drawn from its own letter shapes.

No real pictures here: they show where a car was. The reader was measured on
2,457 of them; see the README.
"""
from __future__ import annotations

import importlib.util
import io
import random
from pathlib import Path

import pytest
from PIL import Image

_FILE = next((Path(__file__).resolve().parents[1] / "custom_components").glob("*/stamp.py"))
_spec = importlib.util.spec_from_file_location("ddpai_stamp", _FILE)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

SIZES = list(S.GRIDS)


def picture(size, speed: str, background=70, noise=25, letters="12/14/2026 07:52:23") -> Image.Image:
    """A grey picture with a stamp on it; AM / PM stays empty, as it is not read."""
    rng = random.Random(1)
    image = Image.new("L", size)
    image.putdata([background + rng.randint(-noise, noise) for _ in range(size[0] * size[1])])
    width, left, top, _height, shapes = S.GRIDS[size]
    for at, letter in enumerate(letters.ljust(S.SPEED_AT) + speed):
        for y, row in enumerate(shapes.get(letter, "").split()):
            for x, bit in enumerate(f"{int(row, 16):0{width}b}"[-width:]):
                if bit == "1":
                    image.putpixel((left + at * width + x, top + y), 245)
    return image.convert("RGB")


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize(("text", "kmh"), [
    ("0.0mph", 0.0), ("5.3mph", 8.5), ("59.8mph", 96.2), ("34.7mph", 55.8), ("16.2mph", 26.1), ("101.9mph", 164.0),
])
def test_the_speed_is_read(size, text, kmh):
    assert S.read_speed(picture(size, text)) == kmh


@pytest.mark.parametrize("size", SIZES)
def test_a_bright_background_does_not_matter(size):
    assert S.read_speed(picture(size, "48.8mph", background=140)) == 78.5


@pytest.mark.parametrize("size", SIZES)
def test_unsure_is_none(size):
    assert S.read_speed(picture(size, "")) is None  # no GPS fix
    assert S.read_speed(picture(size, "59.8")) is None  # another unit
    assert S.read_speed(picture(size, "59.8mph", letters="")) is None  # no stamp
    assert S.read_speed(Image.new("RGB", size)) is None
    assert S.read_speed(Image.new("RGB", size, "white")) is None
    spoiled = picture(size, "59.8mph")
    width, left, top, height, _ = S.GRIDS[size]
    at = left + width * S.SPEED_AT
    spoiled.paste((255, 255, 255), (at, top, at + width, top + height // 2))
    assert S.read_speed(spoiled) is None


def test_other_sizes_and_jpeg():
    assert S.read_speed(Image.new("RGB", (640, 360))) is None
    out = io.BytesIO()
    picture((1280, 720), "59.8mph").save(out, "JPEG", quality=80)
    assert S.read_speed(out.getvalue()) == 96.2
