"""Time-aware interpolation and follow-through for rigid, sampled poses."""

from math import ceil, exp
from typing import Literal

from pydantic import Field

from .contract import StrictModel
from .rig import Name, Rig, solve


def _slope(left, right, before, after):
    """Weighted harmonic mean avoids overshooting a local extremum."""
    if left * right <= 0:
        return 0
    a, b = 2 * after + before, after + 2 * before
    return (a + b) / (a / left + b / right)


def _curve(values, times, i, u, loop, linear, angular=False):
    n = len(values)

    def rate(j):
        if not loop and (j < 0 or j >= n - 1):
            return 0
        delta = values[(j + 1) % n] - values[j % n]
        if angular:
            delta = (delta + 180) % 360 - 180
        return delta / times[j % n]

    h = times[i]
    speed = rate(i)
    if linear:
        return values[i] + u * h * speed
    start = _slope(rate(i - 1), speed, times[i - 1], h)
    end = _slope(speed, rate(i + 1), h, times[(i + 1) % n])
    return values[i] + h * u * (speed * u * (3 - 2 * u) + start * (1 - u) ** 2 - end * u * (1 - u))


def interpolate(rig, steps, loop, mode, linear_targets):
    keys = rig.frames
    n = len(keys)
    spans = n if loop else n - 1
    if n < 2 or spans * steps + int(not loop) > 128:
        raise ValueError("Supply at least two keys and generate at most 128 frames")
    solve(rig)
    times = [k.duration_ms for k in keys]
    bends = {name: t.bend for name, t in keys[0].targets.items()}
    if any({name: t.bend for name, t in k.targets.items()} != bends for k in keys):
        raise ValueError("Keep target names and bend directions constant across keys")
    if set(linear_targets) - bends.keys():
        raise ValueError("Unknown linear target")
    defaults = {b.name: b.angle for b in rig.bones}
    channels = sorted(set().union(*(k.angles for k in keys)))
    result = []
    slots = []
    for i, key in enumerate(keys):
        slots.append(len(result) + 1)
        if i == spans:
            result.append(key.model_copy(deep=True))
            break
        if times[i] < steps:
            raise ValueError("Each sample needs at least one millisecond")
        boundaries = [round(j * times[i] / steps) for j in range(steps + 1)]
        for j, ms in enumerate(boundaries[:-1]):
            frame = key.model_copy(deep=True)
            frame.duration_ms = boundaries[j + 1] - ms
            result.append(frame)
            if not j or mode == "hold":
                continue

            def sample(values, angular=False, linear=False):
                return _curve(values, times, i, ms / times[i], loop, linear or mode == "linear", angular)

            frame.root = [sample([k.root[axis] for k in keys]) for axis in (0, 1)]
            for name in channels:
                value = sample([k.angles.get(name, defaults[name]) for k in keys], angular=True)
                frame.angles[name] = (value + 180) % 360 - 180
            for name in bends:
                frame.targets[name].at = [
                    sample([k.targets[name].at[axis] for k in keys], linear=name in linear_targets) for axis in (0, 1)
                ]
    output = Rig(bones=rig.bones, frames=result)
    solve(output)
    return dict(rig=output.model_dump(), key_slots=slots)


class Follow(StrictModel):
    bone: Name
    driver: Name
    axis: Literal["x", "y"] = "y"
    response_ms: float = Field(default=45, ge=1, le=500, allow_inf_nan=False)
    degrees_per_pixel: float = Field(default=2, ge=-180, le=180, allow_inf_nan=False)
    max_degrees: float = Field(default=25, gt=0, le=180, allow_inf_nan=False)


def _spring(values, times, response, loop):
    """Exact critically damped response to each linear driver segment."""
    pos, velocity = values[0], 0.0
    # After 32 time constants the transient of the initial state is negligible.
    warm = ceil(32 * response / sum(times)) if loop else 0
    for _ in range(warm + 1):
        offsets = []
        for i, x in enumerate(values):
            offsets.append(pos - x)
            if not loop and i + 1 == len(values):
                break
            dt = times[i]
            end = values[(i + 1) % len(values)]
            v = (end - x) / dt
            a = pos - x + 2 * v * response
            b = velocity - v + a / response
            decay = exp(-dt / response)
            pos = end - 2 * v * response + (a + b * dt) * decay
            velocity = v + (b - (a + b * dt) / response) * decay
    return offsets


def follow_through(rig, tracks, loop):
    poses = solve(rig)
    bones = {b.name: b for b in rig.bones}
    if len(rig.frames) < 2 or len({t.bone for t in tracks}) != len(tracks):
        raise ValueError("Use at least two frames and unique follower bones")
    output = rig.model_copy(deep=True)
    offsets = {}
    for track in tracks:
        if track.bone not in bones or track.driver not in bones:
            raise ValueError("Unknown driver or follower")
        ancestor = track.driver
        while ancestor:
            if ancestor == track.bone:
                raise ValueError("Driver cannot depend on its follower")
            ancestor = bones[ancestor].parent
        values = [p[track.driver]["end"][int(track.axis == "y")] for p in poses]
        lag = _spring(values, [k.duration_ms for k in rig.frames], track.response_ms, loop)
        limit = track.max_degrees
        shifts = [max(-limit, min(limit, v * track.degrees_per_pixel)) for v in lag]
        offsets[track.bone] = shifts
        for key, shift in zip(output.frames, shifts):
            rest = key.angles.get(track.bone, bones[track.bone].angle)
            key.angles[track.bone] = (rest + shift + 180) % 360 - 180
    output = Rig.model_validate(output.model_dump())
    solve(output)
    return dict(rig=output.model_dump(), offsets_deg=offsets)
