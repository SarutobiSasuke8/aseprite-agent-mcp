"""Landmark diagnostics and verified in-context playback for looping sprites."""

import io
import tempfile
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import Image as MCPImage
from PIL import Image, ImageDraw, ImageOps
from pydantic import Field

from ..app import mcp
from ..core import config
from ..core.contract import StrictModel
from ..core.motion import playback, write_loop
from ..core.publication import publish_directory
from ..core.stride import Coordinate, Stride, gait, sliding, tracks
from .generated import load_png, load_poses
from .production import read_master

Scale = Annotated[float, Field(gt=0, le=16, allow_inf_nan=False)]
Speed = Annotated[float, Field(ge=-65535, le=65535, allow_inf_nan=False)]
Milliseconds = Annotated[int, Field(ge=1, le=65535)]


class Clip(StrictModel):
    filename: str | None = None
    tag: str | None = None
    filenames: list[str] | None = Field(default=None, min_length=2, max_length=128)
    durations_ms: list[Milliseconds] | None = Field(default=None, min_length=2, max_length=128)

    def read(self):
        if self.filenames is not None:
            if self.filename is not None or self.tag is not None or len(self.durations_ms or []) != len(self.filenames):
                raise ValueError("Supply only ordered PNGs and one duration_ms per PNG")
            frames = load_poses(self.filenames)
            if any(f.size != frames[0].size for f in frames):
                raise ValueError("Use equal-size frames")
            return frames, self.durations_ms, list(range(1, len(frames) + 1))
        if not self.filename or self.durations_ms is not None:
            raise ValueError("Supply a master with native timing or timed PNGs")
        info, frames = read_master(self.filename)
        tags = [t for t in info.get("tags", []) if self.tag is None or t["name"] == self.tag]
        if len(tags) > 1 or (self.tag is not None and not tags):
            raise ValueError("Select one uniquely named animation tag")
        ids = playback(tags[0]) if tags else list(range(1, len(frames) + 1))
        if not 2 <= len(ids) <= 128:
            raise ValueError("Use 2..128 playback frames")
        return [frames[i - 1] for i in ids], [round(info["frames"][i - 1]["duration"] * 1000) for i in ids], ids


def measured(clip, stride):
    frames, durations, ids = clip.read()
    if len(frames) != len(stride.poses):
        raise ValueError("Provide one pose per playback slot")
    w, h = frames[0].size
    if stride.ankle_ground_y >= h or any(
        p and (p[0] >= w or p[1] >= h) for pose in stride.poses for _, p in pose.joints()
    ):
        raise ValueError("Landmarks and ankle ground must lie inside the canvas")
    return frames, dict(frame_ids=ids, durations_ms=durations)


@mcp.tool()
def ase_track_landmarks(clip: Clip, stride: Stride, jump_px: Coordinate = 12) -> list:
    """Track authored hip and near/far knee, ankle and wrist [x,y] in playback order.
    Use filename/tag or filenames with durations_ms. Returns paths, missing joints,
    large steps including the seam and a contact sheet (cyan near, amber far, white hip).
    """
    frames, timing = measured(clip, stride)
    cols = min(8, len(frames))
    w, h = frames[0].size
    rows = (len(frames) + cols - 1) // cols
    if cols * w * rows * h > 16777216:
        raise ValueError("Landmark sheet exceeds 16 million pixels")
    sheet = Image.new("RGBA", (cols * w, rows * h), "#242332")
    for i, (frame, pose) in enumerate(zip(frames, stride.poses)):
        cell = frame.copy()
        draw = ImageDraw.Draw(cell)
        for key, p in pose.joints():
            if p:
                x, y = p
                colour = "white" if key == "hip" else "#00ffff" if key.startswith("near") else "#ffac30"
                draw.ellipse((x - 2, y - 2, x + 2, y + 2), colour, "black")
        sheet.alpha_composite(cell, (i % cols * w, i // cols * h))
    out = io.BytesIO()
    sheet.save(out, format="PNG")
    return [{**timing, **tracks(stride.poses, jump_px)}, MCPImage(data=out.getvalue(), format="png")]


@mcp.tool()
def ase_review_gait(clip: Clip, stride: Stride) -> dict:
    """Check alternating leads and sampled passing poses between touchdowns on a side-view loop.
    Supply authored near/far ankles per playback slot. Use empty poses for unknown labels.
    Contact and passing thresholds are source pixels. Slot numbers start at 1.
    """
    _, timing = measured(clip, stride)
    return {**timing, **gait(stride)}


@mcp.tool()
def ase_check_foot_sliding(
    clip: Clip, stride: Stride, speed_px_s: Speed, scale: Scale = 1, tolerance_px: Coordinate = 1
) -> dict:
    """Measure horizontal ankle drift over each plant, including wrapped contacts.
    Use signed world pixels/second (positive right), world pixels per source pixel,
    and a world-pixel tolerance. Single-sample plants are inconclusive.
    """
    _, timing = measured(clip, stride)
    return {**timing, **sliding(stride, timing["durations_ms"], speed_px_s, scale, tolerance_px)}


@mcp.tool()
def ase_preview_gameplay(
    clip: Clip,
    background: str,
    output_directory: str,
    ground_y: int,
    sole_y: int,
    scale: Scale = 1,
    speed_px_s: Speed = 0,
    rates: Annotated[list[Scale], Field(min_length=1, max_length=4)] | None = None,
) -> dict:
    """Render verified original and mirrored APNGs over a workspace stage PNG.
    Supply filename/tag or timed PNGs. Align sprite sole_y to stage ground_y.
    Signed travel is centred on stage and reversed for mirrored playback.
    Rates default to 1 and 0.25. Output must be a new directory.
    """
    frames, durations, ids = clip.read()
    stage = load_png(background)
    rates = [1, 0.25] if rates is None else rates
    if len(set(rates)) != len(rates) or stage.width * stage.height * len(frames) > 16777216:
        raise ValueError("Use unique rates and at most 16 million stage pixels per loop")
    w, h = [round(v * scale) for v in frames[0].size]
    y = ground_y - round(sole_y * scale)
    if not (0 <= sole_y <= frames[0].height and 0 < w <= stage.width and h > 0 and 0 <= y <= stage.height - h):
        raise ValueError("Scaled sprite must fit on stage")
    elapsed = 0
    xs = []
    for ms in durations:
        x = round((stage.width - w) / 2 + speed_px_s * (elapsed - sum(durations) / 2) / 1000)
        if x < 0 or x + w > stage.width:
            raise ValueError("Travel would clip sprite")
        xs.append(x)
        elapsed += ms
    target = config.resolve(output_directory)
    if target.exists():
        raise FileExistsError("Use a new preview directory")
    variants = []
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="stride_") as tmp:
        bundle = Path(tmp) / "bundle"
        bundle.mkdir()
        for mirror in (False, True):
            rendered = []
            for frame, x in zip(frames, xs):
                cel = frame.resize((w, h), Image.Resampling.NEAREST)
                canvas = stage.copy()
                canvas.alpha_composite(
                    ImageOps.mirror(cel) if mirror else cel, (stage.width - w - x if mirror else x, y)
                )
                rendered.append(canvas)
            for index, rate in enumerate(rates):
                if any(ms / rate < 1 or ms / rate > 65535 for ms in durations):
                    raise ValueError("Rate exceeds APNG timing range")
                times = [round(ms / rate) for ms in durations]
                name = ("mirror" if mirror else "original") + f"-{index + 1}.png"
                write_loop(bundle / name, rendered, times)
                variants.append(dict(file=name, mirrored=mirror, rate=rate, durations_ms=times))
        publish_directory(bundle, target)
    return dict(directory=output_directory, frame_ids=ids, variants=variants)
