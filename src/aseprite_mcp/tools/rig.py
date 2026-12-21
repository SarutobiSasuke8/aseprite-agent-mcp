"""Bake a reusable pose sequence into editable Aseprite layers."""

import json
import tempfile
from math import hypot
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image
from pydantic import Field

from ..app import mcp
from ..core import config
from ..core.motion import write_loop
from ..core.publication import publish_directory
from ..core.rig import Name, Part, Rig, edge_double, solve, transform
from ..core.runner import run_lua
from .generated import load_png

Size = Annotated[int, Field(ge=1, le=1024, strict=True)]

_BAKE = """
local s=Sprite(ARG.w,ARG.h,ColorMode.RGB)
local function path(i,j) return ARG.tmp .. "/" .. i .. "_" .. j .. ".png" end
for j,name in ipairs(ARG.names) do
  local layer = j==1 and s.layers[1] or s:newLayer()
  layer.name=name
end
for i,ms in ipairs(ARG.times) do
  if i>1 then s:newEmptyFrame() end
  s.frames[i].duration=ms/1000
  for j,layer in ipairs(s.layers) do
    s:newCel(layer,i,Image{fromFile=path(i,j)},Point(0,0))
  end
end
s:newTag(1,#s.frames).name=ARG.tag
s:saveAs(ARG.master)
s:close()
local r=app.open(ARG.master)
assert(#r.layers==#ARG.names and #r.frames==#ARG.times and r.tags[1].name==ARG.tag)
for i,f in ipairs(r.frames) do
  assert(math.floor(f.duration*1000+0.5)==ARG.times[i],"Timing mismatch")
  for j,layer in ipairs(r.layers) do
    local cel=layer:cel(i)
    assert(cel and layer.name==ARG.names[j],"Missing layer or cel")
    local expected=Image{fromFile=path(i,j)}
    local actual=Image(ARG.w,ARG.h,ColorMode.RGB)
    actual:clear()
    actual:drawImage(cel.image,cel.position)
    assert(actual.bytes==expected.bytes,"Cel mismatch "..i.." "..j)
  end
  local frame=Image(ARG.w,ARG.h,ColorMode.RGB)
  frame:clear()
  frame:drawSprite(r,i)
  frame:saveAs(ARG.tmp .. "/" .. i .. ".png")
end
RESULT={verified=true}
"""


@mcp.tool()
def ase_solve_rig(rig: Rig) -> dict:
    """Solve parent-first rigid bones per frame. Angles are clockwise degrees from +X,
    relative to the parent. Target a child by name to solve it and its parent using
    the requested bend sign. Returns absolute start, end and angle for every bone.
    """
    return {"poses": solve(rig), "durations_ms": [f.duration_ms for f in rig.frames]}


@mcp.tool()
def ase_transform_pixels(
    rig: Rig,
    parts: Annotated[list[Part], Field(min_length=1, max_length=32)],
    width: Size,
    height: Size,
    output_directory: str,
    tag: Name = "action",
    method: Literal["edge", "nearest"] = "edge",
) -> dict:
    """Bind PNGs bottom to top to bone starts and bake verified editable layers in a new directory.
    Pivot uses source pixel edges (first centre 0.5,0.5). Mirror locally before rotation.
    Edge mode uses equal neighbours to soften diagonal stair steps without mixing colours.
    A single zero-length bone supports free translation and rotation without a skeleton.
    """
    poses = solve(rig)
    names = [p.layer for p in parts]
    if len(set(names)) != len(names) or any(p.bone not in poses[0] for p in parts):
        raise ValueError("Use unique layer names and known bones")
    if len(poses) * len(parts) * width * height > 16777216:
        raise ValueError("Exceeded 16 million cel pixels")
    target = config.resolve(output_directory)
    if target.exists():
        raise FileExistsError("Use a new output directory")
    times = [f.duration_ms for f in rig.frames]
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="rig_") as folder:
        tmp = Path(folder)
        bundle = tmp / "bundle"
        bundle.mkdir()
        work = 0
        for j, part in enumerate(parts, 1):
            image = load_png(part.filename)
            work += len(poses) * (2 * (int(hypot(*image.size)) + 2)) ** 2
            if work > 100_000_000 or max(image.size) > 1024:
                raise ValueError("Transform area too large")
            if any(not 0 <= p <= v for p, v in zip(part.pivot, image.size)):
                raise ValueError("Keep pivot within the source rectangle")
            doubled = edge_double(image) if method == "edge" else None
            for i, pose in enumerate(poses, 1):
                cel = transform(image, doubled, part, pose[part.bone], (width, height))
                cel.save(tmp / f"{i}_{j}.png")
        run_lua(
            _BAKE,
            dict(
                tmp=tmp.as_posix(),
                master=(bundle / "master.aseprite").as_posix(),
                w=width,
                h=height,
                names=names,
                times=times,
                tag=tag,
            ),
        )
        frames = []
        for i in range(1, len(times) + 1):
            with Image.open(tmp / f"{i}.png") as im:
                frames.append(im.convert("RGBA"))
        if len(times) > 1:
            write_loop(bundle / "loop.png", frames, times)
        else:
            frames[0].save(bundle / "loop.png")
        recipe = dict(
            rig=rig.model_dump(),
            parts=[p.model_dump() for p in parts],
            width=width,
            height=height,
            method=method,
            tag=tag,
        )
        (bundle / "rig.json").write_text(json.dumps(recipe, indent=2), encoding="utf-8")
        publish_directory(bundle, target)
    return dict(directory=output_directory, layers=names, durations_ms=times, verified_cels=len(parts) * len(times))
