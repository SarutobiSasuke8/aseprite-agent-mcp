"""Planar rigid bones and palette-preserving inverse rasterisation."""

from math import acos, atan2, cos, degrees, floor, hypot, radians, sin
from typing import Annotated, Literal

from PIL import Image
from pydantic import Field

from .contract import StrictModel

Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")]
Number = Annotated[float, Field(ge=-65536, le=65536, allow_inf_nan=False)]
XY = Annotated[list[Number], Field(min_length=2, max_length=2)]


class Bone(StrictModel):
    name: Name
    parent: Name | None = None
    length: float = Field(ge=0, le=4096, allow_inf_nan=False)
    angle: Number = 0


class Target(StrictModel):
    at: XY
    bend: Literal["positive", "negative"]


class Key(StrictModel):
    root: XY
    duration_ms: int = Field(ge=1, le=60000)
    angles: dict[Name, Number] = Field(default_factory=dict, max_length=32)
    targets: dict[Name, Target] = Field(default_factory=dict, max_length=16)


class Rig(StrictModel):
    bones: list[Bone] = Field(min_length=1, max_length=32)
    frames: list[Key] = Field(min_length=1, max_length=128)


class Part(StrictModel):
    layer: Name
    filename: str
    bone: Name
    pivot: XY
    angle: Number = 0
    flip_x: bool = False
    flip_y: bool = False


def solve(rig):
    bones = {}
    for bone in rig.bones:
        if bone.name in bones or (bone.parent is not None and bone.parent not in bones):
            raise ValueError("Use unique bones in parent-first order")
        bones[bone.name] = bone
    result = []
    for index, key in enumerate(rig.frames, 1):
        if (key.angles.keys() | key.targets.keys()) - bones.keys():
            raise ValueError("Unknown pose bone")
        chains = {}
        occupied = set(key.angles)
        for end, target in key.targets.items():
            parent = bones[end].parent
            if not parent or {parent, end} & occupied or min(bones[parent].length, bones[end].length) <= 0:
                raise ValueError("IK requires two positive, independently controlled bones")
            occupied.update((parent, end))
            chains[parent] = (end, target)
        pose = {}
        absolute = {}
        for name, b in bones.items():
            start = pose[b.parent]["end"] if b.parent else key.root
            base = pose[b.parent]["angle"] if b.parent else 0
            if name in chains:
                child, t = chains[name]
                x, y = t.at[0] - start[0], t.at[1] - start[1]
                d = hypot(x, y)
                a, c = b.length, bones[child].length
                if d == 0 or d > a + c + 1e-8 or d < abs(a - c) - 1e-8:
                    raise ValueError(f"Unreachable or singular target for {child} in frame {index}")
                elbow = acos(max(-1, min(1, (d * d - a * a - c * c) / (2 * a * c))))
                if t.bend == "negative":
                    elbow = -elbow
                upper = atan2(y, x) - atan2(c * sin(elbow), a + c * cos(elbow))
                absolute[name] = degrees(upper)
                absolute[child] = degrees(upper + elbow)
            angle = absolute.get(name, base + key.angles.get(name, b.angle))
            end = [start[0] + b.length * cos(radians(angle)), start[1] + b.length * sin(radians(angle))]
            pose[name] = dict(start=start, end=end, angle=angle)
        result.append(pose)
    return result


def edge_double(image):
    """Expand corners using only equal neighbours. Never interpolate RGBA values."""
    w, h = image.size
    out = Image.new("RGBA", (w * 2, h * 2))
    src, dst = image.load(), out.load()
    for y in range(h):
        for x in range(w):
            mid = src[x, y]
            up, down = src[x, max(y - 1, 0)], src[x, min(y + 1, h - 1)]
            left, right = src[max(x - 1, 0), y], src[min(x + 1, w - 1), y]
            corner = up != down and left != right
            dst[2 * x, 2 * y] = up if corner and left == up else mid
            dst[2 * x + 1, 2 * y] = up if corner and right == up else mid
            dst[2 * x, 2 * y + 1] = down if corner and left == down else mid
            dst[2 * x + 1, 2 * y + 1] = down if corner and right == down else mid
    return out


def transform(image, doubled, part, bone, size):
    """Map pixel centres by inverse rotation on a padded patch to detect clipping."""
    angle = bone["angle"] + part.angle
    x, y = bone["start"]
    px, py = part.pivot
    c, s = round(cos(radians(angle)), 14), round(sin(radians(angle)), 14)
    fx, fy = (-1 if part.flip_x else 1), (-1 if part.flip_y else 1)
    # The transformed source rectangle is bounded independently of output size.
    radius = int(hypot(image.width, image.height)) + 2
    ox, oy = floor(x) - radius, floor(y) - radius
    source = image if doubled is None or abs(angle - 90 * round(angle / 90)) < 1e-8 else doubled
    k = 1 if source is image else 2
    a, b, d, e = k * c * fx, k * s * fx, -k * s * fy, k * c * fy
    matrix = (a, b, k * px + a * (ox - x) + b * (oy - y), d, e, k * py + d * (ox - x) + e * (oy - y))
    patch = source.transform((radius * 2, radius * 2), Image.Transform.AFFINE, matrix, Image.Resampling.NEAREST)
    box = patch.getchannel("A").getbbox()
    if not box or ox + box[0] < 0 or oy + box[1] < 0 or ox + box[2] > size[0] or oy + box[3] > size[1]:
        raise ValueError(f"Empty or clipped layer {part.layer}")
    cel = Image.new("RGBA", size)
    cel.paste(patch, (ox, oy))
    return cel
