"""Visual motion review, separate from export integrity checks."""
from __future__ import annotations

import hashlib
import io
from statistics import median

from PIL import Image, ImageChops, ImageDraw


def playback(tag):
    numbers = list(range(tag["from"], tag["to"] + 1))
    direction = tag.get("aniDir", "forward")
    if direction in {"reverse", "pingpong_reverse"}:
        numbers.reverse()
    if direction in {"pingpong", "pingpong_reverse"}:
        numbers += numbers[-2:0:-1]
    return numbers


def review(frames, numbers, region=None, loop=True):
    """Compare visible pixels and binary silhouettes in playback order."""
    width, height = frames[0].size
    if region is None:
        region = [0, 0, width, height]
    if len(region) != 4 or any(type(v) is not int for v in region):
        raise ValueError("region must be [x, y, width, height] in pixels")
    x, y, w, h = region
    if min(x, y) < 0 or min(w, h) < 1 or x + w > width or y + h > height:
        raise ValueError("region must fit inside the frame")
    if len(numbers) < 2 or len(numbers) > 256 or len(numbers) * w * h > 4_194_304:
        raise ValueError("Review needs 2..256 playback frames and at most 4M region pixels")
    crops, masks, groups = [], [], {}
    for number in numbers:
        frame = frames[number - 1]
        if frame.size != (width, height):
            raise ValueError("Review needs equal-size frames")
        crop = frame.crop((x, y, x + w, y + h))
        alpha = crop.getchannel("A")
        # Hidden RGB must not count as a change of pose.
        crop.paste((0, 0, 0, 0), mask=alpha.point(lambda a: 255 if not a else 0))
        crops.append(crop)
        masks.append(alpha.point(lambda a: 255 if a >= 128 else 0))
        key = hashlib.sha256(crop.tobytes()).digest()
        groups.setdefault(key, set()).add(number)

    steps = []
    for i in range(len(numbers) - (0 if loop else 1)):
        j = (i + 1) % len(numbers)
        union = ImageChops.lighter(masks[i], masks[j]).histogram()[255]
        changed = ImageChops.difference(masks[i], masks[j]).histogram()[255]
        steps.append({"from": numbers[i], "to": numbers[j],
                      "silhouette_change": round(changed / union, 4) if union else 0.0})
    flags = []
    if not any(mask.getbbox() for mask in masks):
        flags.append("empty_silhouette")
    elif not any(step["silhouette_change"] for step in steps):
        flags.append("static_silhouette")
    repeats = [sorted(group) for group in groups.values() if len(group) > 1]
    if repeats:
        flags.append("repeated_pixels")
    if loop and len(steps) >= 3:
        typical = median(s["silhouette_change"] for s in steps[:-1])
        if steps[-1]["silhouette_change"] > max(0.25, 2 * typical):
            flags.append("large_loop_step")
    return {"region": region, "loop": loop, "steps": steps, "identical_frames": repeats,
            "flags": flags, "visual_review_required": True}, crops, masks


def comparison_png(crops, masks, numbers, scale, loop):
    """Pair each pose with its change from the previous pose, including the seam."""
    w, h = crops[0].size
    cols = min(8, len(crops))
    cw, ch = max(40, w * scale) + 4, h * scale * 2 + 22
    width, height = max(120, cols * cw), ((len(crops) + cols - 1) // cols) * ch + 22
    if width * height > 16_777_216 or max(width, height) > 32768:
        raise ValueError("Review image too large. Reduce scale or select a smaller region")
    sheet = Image.new("RGB", (width, height), "#101522")
    draw = ImageDraw.Draw(sheet)
    draw.text((4, 3), "Mint: in   Pink: out", fill="white")
    for i, crop in enumerate(crops):
        x, y = i % cols * cw + 2, i // cols * ch + 22
        draw.text((x, y), str(numbers[i]), fill="white")
        size = (w * scale, h * scale)
        big = crop.resize(size, Image.Resampling.NEAREST)
        sheet.paste(big, (x, y + 15), big.getchannel("A"))
        delta = Image.new("RGB", crop.size, "#1c2638")
        delta.paste("#66768b", mask=masks[i])
        if i or loop:
            delta.paste("#ff638a", mask=ImageChops.subtract(masks[i - 1], masks[i]))
            delta.paste("#45edbb", mask=ImageChops.subtract(masks[i], masks[i - 1]))
        sheet.paste(delta.resize(size, Image.Resampling.NEAREST), (x, y + 17 + size[1]))
    data = io.BytesIO()
    sheet.save(data, format="PNG")
    return data.getvalue()


def write_loop(path, frames, durations):
    """Full replacement on a cleared canvas keeps identical holds and alpha intact."""
    frames[0].save(path, format="PNG", save_all=True, append_images=frames[1:],
                   duration=durations, loop=0, disposal=1, blend=0)
    with Image.open(path) as check:
        if check.n_frames != len(frames) or check.info.get("loop") != 0:
            raise RuntimeError("Loop preview frame count or repeat mismatch")
        for i, frame in enumerate(frames):
            check.seek(i)
            if check.convert("RGBA").tobytes() != frame.tobytes() or check.info["duration"] != durations[i]:
                raise RuntimeError("Loop preview pixels or timing differ")
