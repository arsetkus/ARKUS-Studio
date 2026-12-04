"""Rebuild the authored artwork and soundtrack locally."""
import math
import random
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "assets" / "art"
AUDIO = ROOT / "assets" / "audio"


def glow(size, focal, tint, base, seed):
    width, height = size
    yy, xx = np.mgrid[0:height, 0:width]
    spread = np.exp(-(((xx / width - focal[0]) * 2.5) ** 2 + ((yy / height - focal[1]) * 2) ** 2))
    noise = np.random.default_rng(seed).normal(0, 1.8, (height, width))
    array = np.array(base) + spread[..., None] * np.array(tint) + noise[..., None]
    return Image.fromarray(np.clip(array, 0, 255).astype("uint8"))


def orbit():
    image = glow((1600, 900), (.77, .53), (52, 29, 5), (9, 9, 13), 9)
    overlay = Image.new("RGBA", image.size)
    pen = ImageDraw.Draw(overlay)
    for x in range(60, 1600, 80):
        pen.line((x, 0, x, 900), fill=(250, 214, 151, 16))
    for y in range(10, 900, 80):
        pen.line((0, y, 1600, y), fill=(250, 214, 151, 16))
    for index in range(14):
        radius = 78 + index * 22
        center = (1170, 438)
        box = (center[0]-radius, center[1]-radius, center[0]+radius, center[1]+radius)
        pen.ellipse(box, outline=(180, 116, 37, 42), width=1)
        pen.arc(box, index*21 + 90, index*21 + 136, fill=(255, 202, 104, 210), width=2)
    rng = random.Random(12)
    for _ in range(160):
        x, y = rng.randrange(580, 1590), rng.randrange(80, 825)
        r = rng.choice([1, 1, 1, 2])
        pen.ellipse((x-r, y-r, x+r, y+r), fill=(253, 218, 152, rng.randrange(20, 160)))
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def editorial():
    image = glow((1080, 1920), (.67, .65), (28, 55, 73), (12, 16, 28), 13)
    overlay = Image.new("RGBA", image.size)
    pen = ImageDraw.Draw(overlay)
    for x in range(0, 1080, 72):
        pen.line((x, 0, x, 1920), fill=(113, 217, 227, 23))
    for y in range(25, 1920, 72):
        pen.line((0, y, 1080, y), fill=(113, 217, 227, 23))
    for index in range(12):
        start = 950 + index * 38
        pen.line((300, start+420, 845, start-125, 1080, start-125),
                 fill=(94, 255, 235, 110-index*7), width=3)
    for center in [(165, 900), (740, 1340), (563, 1250)]:
        x, y = center
        pen.ellipse((x-22, y-22, x+22, y+22), outline="#88EFE1", width=2)
        pen.ellipse((x-5, y-5, x+5, y+5), fill="#88EFE1")
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def ridge(seed, first, sky, peak, mist):
    size = (1600, 900)
    image = glow(size, (.66, .39), sky, first, seed)
    halo = Image.new("RGBA", size)
    brush = ImageDraw.Draw(halo)
    brush.ellipse((870, 225, 1080, 435), fill=(*mist, 135))
    image = Image.alpha_composite(image.convert("RGBA"), halo.filter(ImageFilter.GaussianBlur(55)))
    pen = ImageDraw.Draw(image)
    rng = random.Random(seed)
    for depth in range(6):
        points = []
        for x in range(0, 1601, 16):
            height = 515 + depth * 53 + math.sin(x / (135+depth*9) + depth*2.7) * (92 - depth*8)
            height += math.sin(x/41 + depth*2) * 14 + rng.randrange(-15, 16)
            points.append((x, int(height)))
        shade = tuple(max(5, channel - 12 * depth) for channel in peak)
        pen.polygon(points + [(1600, 900), (0, 900)], fill=shade)
        if depth in {1, 3}:
            pen.line(points, fill=tuple(min(255, c+11) for c in shade), width=1)
    for index in range(80):
        x = rng.randrange(1600)
        y = rng.randrange(70, 400)
        if rng.random() > .62:
            pen.point((x, y), fill=(178, 180, 173, 255))
    road = [(700, 900), (920, 800), (966, 744), (901, 686), (852, 655)]
    pen.line(road, fill=tuple(max(8, x//3) for x in mist), width=17)
    pen.line(road, fill=tuple(max(30, x//2) for x in mist), width=3)
    return image.convert("RGB")


def cycle():
    image = Image.new("RGBA", (900, 605))
    pen = ImageDraw.Draw(image)
    cyan, teal, blue = "#48C4DE", "#347DAE", "#144062"
    pen.rounded_rectangle((10, 10, 889, 594), radius=38, fill="#11263D", outline="#2E506C", width=3)
    for y in (120, 240, 360, 480):
        pen.line((28, y, 870, y), fill="#1E3851")
    pen.ellipse((640, 70, 738, 168), fill="#FFD878")
    for cx, cy, r in ((341, 160, 57), (412, 120, 76), (492, 153, 59), (542, 172, 37)):
        pen.ellipse((cx-r, cy-r, cx+r, cy+r), fill="#E2F3FA")
    pen.rounded_rectangle((287, 157, 575, 219), radius=27, fill="#E2F3FA")
    pen.polygon([(110, 494), (310, 300), (410, 399), (560, 277), (785, 494)], fill=blue)
    pen.polygon([(490, 334), (560, 277), (624, 340), (589, 336), (561, 354), (548, 330)], fill="#B8DCE8")
    for index in range(4):
        pen.arc((80, 482+index*13, 817, 535+index*13), 0, 180, fill=teal, width=5)
    for x in (343, 400, 460, 518):
        pen.line((x, 250, x-16, 282), fill=cyan, width=7)
    pen.line((192, 467, 161, 386, 180, 293, 223, 228), fill=cyan, width=6)
    pen.polygon(((225, 220), (194, 237), (226, 254)), fill=cyan)
    pen.line((690, 486, 754, 459, 791, 384, 787, 287), fill=cyan, width=6)
    pen.polygon(((787, 275), (770, 309), (805, 307)), fill=cyan)
    return image


def music(name, length, bpm, roots, gain, seed):
    # Original, deterministic pads and percussion at 24 kHz.
    rate = 24000
    data = np.zeros(rate * length, dtype=np.float32)
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    for idx, offset in enumerate(np.arange(0, length, beat)):
        start = round(offset * rate)
        count = min(round(beat * 3.9 * rate), len(data)-start)
        t = np.arange(count) / rate
        root = roots[(idx // 8) % len(roots)]
        if idx % 4 == 0:
            chord = sum(np.sin(2*np.pi * root * ratio * t) for ratio in (1, 1.5, 2, 2.38))
            data[start:start+count] += .12 * chord * (1-np.exp(-t*8)) * np.exp(-t*1.65)
        kick = np.sin(2*np.pi*(50*t + 1.55*(1-np.exp(-t*52)))) * np.exp(-t*16)
        data[start:start+count] += kick * (.6 if idx % 2 == 0 else .26)
        if idx % 2:
            data[start:start+count] += .09 * rng.uniform(-1, 1, count) * np.exp(-t*68)
        tone = root * (2, 2.38, 3, 4)[idx % 4]
        data[start:start+count] += .11 * np.sin(2*np.pi*tone*t) * (1-np.exp(-t*95)) * np.exp(-t*8)
    edge = np.minimum(np.arange(len(data)), np.arange(len(data))[::-1]) / rate
    pcm = (np.clip(data * np.clip(edge / .35, 0, 1) * gain, -1, 1) * 32767).astype("<i2")
    with wave.open(str(AUDIO / f"{name}.wav"), "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(pcm.tobytes())


def main():
    ART.mkdir(parents=True, exist_ok=True)
    AUDIO.mkdir(exist_ok=True)
    orbit().save(ART / "orbit.jpg", quality=90)
    editorial().save(ART / "velocity.jpg", quality=90)
    cycle().save(ART / "cycle.png")
    for name, seed, base, sky, peak, mist in (
        ("north-ridge", 25, (15, 26, 36), (63, 73, 63), (99, 117, 109), (212, 194, 142)),
        ("salt-basin", 34, (33, 19, 26), (79, 38, 18), (120, 84, 78), (242, 159, 95)),
        ("signal-pass", 43, (10, 20, 36), (32, 29, 88), (73, 81, 128), (199, 178, 249)),
    ):
        ridge(seed, base, sky, peak, mist).save(ART / f"{name}.jpg", quality=90)
    for spec in [
        ("brand", 20, 100, (82, 73, 98), .62, 4),
        ("news", 60, 92, (98, 82, 73), .39, 5),
        ("short", 30, 128, (82, 110, 73), .8, 6),
        ("crypto", 30, 113, (73, 65, 82), .54, 7),
        ("edu", 45, 108, (98, 110, 130), .38, 8),
        ("world", 30, 75, (55, 65, 49), .78, 9),
    ]:
        music(*spec)


if __name__ == "__main__":
    main()
