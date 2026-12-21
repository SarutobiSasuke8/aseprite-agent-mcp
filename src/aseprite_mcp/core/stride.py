"""Side-view looping gait measurements in playback order, using authored landmarks."""

from math import dist
from typing import Annotated, Literal

from pydantic import Field

from .contract import StrictModel

Coordinate = Annotated[float, Field(ge=0, le=65535, allow_inf_nan=False)]
Point = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]
SIDES = ("near", "far")


class Limb(StrictModel):
    knee: Point | None = None
    ankle: Point | None = None
    wrist: Point | None = None


class Pose(StrictModel):
    hip: Point | None = None
    near: Limb = Field(default_factory=Limb)
    far: Limb = Field(default_factory=Limb)

    def joints(self):
        yield "hip", self.hip
        for side in SIDES:
            for joint in ("knee", "ankle", "wrist"):
                yield f"{side}.{joint}", getattr(getattr(self, side), joint)


class Stride(StrictModel):
    poses: list[Pose] = Field(min_length=2, max_length=128)
    ankle_ground_y: Coordinate
    contact_px: Coordinate = 1
    passing_px: Coordinate = 4
    facing: Literal["right", "left"] = "right"


def tracks(poses, jump_px):
    paths = {name: [] for name, _ in poses[0].joints()}
    jumps = []
    for pose in poses:
        for name, point in pose.joints():
            paths[name].append(point)
    for name, path in paths.items():
        for i, point in enumerate(path):
            if point is None or path[i - 1] is None:
                continue
            step = dist(path[i - 1], point)
            if step > jump_px:
                jumps.append(dict(joint=name, to=i + 1, seam=i == 0, distance_px=round(step, 3)))
    return dict(paths=paths, jumps=jumps, incomplete=[k for k, v in paths.items() if None in v])


def contacts(spec):
    """Split each foot independently, keeping wrapped plants in chronological order."""
    n = len(spec.poses)
    windows = []
    for side in SIDES:
        ankles = [getattr(p, side).ankle for p in spec.poses]
        if None in ankles:
            return [], "Missing labelled ankle samples"
        down = [abs(a[1] - spec.ankle_ground_y) <= spec.contact_px for a in ankles]
        if all(down):
            return [], "Continuous contact without a measurable touchdown"
        for i in range(n):
            if down[i] and not down[i - 1]:
                indices = [i]
                while down[(indices[-1] + 1) % n]:
                    indices.append((indices[-1] + 1) % n)
                windows.append((i, side, indices))
    return sorted(windows), None if windows else "No contact within tolerance"


def gait(spec):
    windows, reason = contacts(spec)
    if reason:
        return dict(status="unknown", reason=reason)
    events, issues = [], []
    n = len(spec.poses)
    dx = [(p.near.ankle[0] - p.far.ankle[0]) * (1 if spec.facing == "right" else -1) for p in spec.poses]
    for j, (i, foot, _) in enumerate(windows):
        end, following, _ = windows[(j + 1) % len(windows)]
        if len(windows) > 1 and i == end:
            return dict(status="unknown", reason="Simultaneous touchdowns")
        lead = "near" if dx[i] > 0 else "far" if dx[i] < 0 else None
        if not lead:
            return dict(status="unknown", reason="Overlapping ankles at touchdown")
        passing = [k % n + 1 for k in range(i + 1, end if end > i else end + n) if abs(dx[k % n]) <= spec.passing_px]
        events.append(dict(slot=i + 1, foot=foot, lead=lead, passing=passing))
        if foot != lead:
            issues.append(dict(slot=i + 1, issue="trailing_touchdown"))
        if foot == following or dx[i] * dx[end] > 0:
            issues.append(dict(slot=end + 1, issue="repeated_lead"))
        if not passing:
            issues.append(dict(slot=i + 1, issue="missing_passing_pose"))
    return dict(status="fail" if issues else "pass", events=events, issues=issues)


def sliding(spec, durations, speed, scale, tolerance):
    windows, reason = contacts(spec)
    if reason:
        return dict(status="unknown", reason=reason)
    plants = []
    for _, foot, indices in windows:
        elapsed = 0
        positions = []
        for i in indices:
            x = getattr(spec.poses[i], foot).ankle[0]
            positions.append(scale * x + speed * elapsed / 1000)
            elapsed += durations[i]
        drift = max(positions) - min(positions)
        status = "unknown" if len(indices) < 2 else "fail" if drift > tolerance else "pass"
        plants.append(
            dict(
                foot=foot,
                slots=[i + 1 for i in indices],
                status=status,
                drift_px=round(drift, 4) if len(indices) > 1 else None,
            )
        )
    states = {p["status"] for p in plants}
    status = "fail" if "fail" in states else "unknown" if "unknown" in states else "pass"
    return dict(status=status, plants=plants, speed_px_s=speed, scale=scale, tolerance_px=tolerance)
