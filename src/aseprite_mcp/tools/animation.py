"""Motion authoring tools that keep the rig editable."""

from typing import Annotated, Literal

from pydantic import Field

from ..app import mcp
from ..core.animation import Follow, follow_through, interpolate
from ..core.rig import Name, Rig


@mcp.tool()
def ase_inbetween_rig(
    rig: Rig,
    steps: Annotated[int, Field(strict=True, ge=2, le=64)] = 4,
    loop: bool = True,
    mode: Literal["smooth", "linear", "hold"] = "smooth",
    linear_targets: Annotated[list[Name], Field(max_length=16)] | None = None,
) -> dict:
    """Subdivide each key duration into steps samples, retaining the original total time.
    Smooth uses monotone cubic positions and shortest-arc local rotations. Use linear_targets
    for constant-speed IK travel. Non-loops keep the final hold. Returns rig and 1-based key_slots.
    Pass rig to ase_secondary_motion, ase_solve_rig or ase_transform_pixels.
    """
    return interpolate(rig, steps, loop, mode, linear_targets or [])


@mcp.tool()
def ase_secondary_motion(
    rig: Rig,
    tracks: Annotated[list[Follow], Field(min_length=1, max_length=8)],
    loop: bool = True,
) -> dict:
    """Add bounded angular follow-through to sampled bones such as hair, cloth or weapons.
    Each track samples the original driver endpoint along x or y in canvas pixels.
    A critically damped spring lags that path. Signed degrees_per_pixel sets direction,
    response_ms sets the time constant. Loops warm up before frame one. Returns a new rig
    for ase_transform_pixels and per-frame offsets_deg. Use distinct unconstrained followers.
    """
    return follow_through(rig, tracks, loop)
