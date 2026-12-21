import pytest

from aseprite_mcp.core.animation import Follow
from aseprite_mcp.core.rig import Rig, solve
from aseprite_mcp.tools.animation import ase_inbetween_rig, ase_secondary_motion


def example():
    return Rig(
        bones=[dict(name="body", length=0), dict(name="tail", parent="body", length=5)],
        frames=[
            dict(root=[0, y], duration_ms=t, angles=dict(tail=a))
            for y, t, a in [(0, 40, 170), (10, 37, -170), (0, 39, 170)]
        ],
    )


def test_tween_timing_and_short_arc():
    rig = example()
    data = ase_inbetween_rig(rig)
    assert data["key_slots"] == [1, 5, 9]
    keys = Rig.model_validate(data["rig"]).frames
    assert len(keys) == 12 and sum(k.duration_ms for k in keys) == 116
    assert abs(keys[2].angles["tail"]) == 180
    assert all(0 <= k.root[1] <= 10 for k in keys)
    assert rig.frames[0].duration_ms == 40
    assert ase_inbetween_rig(rig, loop=False)["rig"]["frames"][-1] == rig.frames[-1].model_dump()
    assert ase_inbetween_rig(rig, mode="hold")["rig"]["frames"][3]["root"] == [0, 0]


def test_ik_target_speed_and_singularity():
    rig = Rig(
        bones=[dict(name="a", length=5), dict(name="b", parent="a", length=5)],
        frames=[dict(root=[0, 0], duration_ms=80, targets=dict(b=dict(at=[x, 0], bend="positive"))) for x in [2, 6]],
    )
    out = ase_inbetween_rig(rig, linear_targets=["b"])
    assert solve(Rig.model_validate(out["rig"]))[1]["b"]["end"] == pytest.approx([3, 0])
    rig.frames[1].targets["b"].at = [-2, 0]
    with pytest.raises(ValueError, match="singular"):
        ase_inbetween_rig(rig)


def test_bad_intervals():
    with pytest.raises(ValueError, match="128"):
        ase_inbetween_rig(example(), steps=64)
    with pytest.raises(ValueError, match="millisecond"):
        ase_inbetween_rig(example(), steps=38)


def test_follow_is_periodic_and_bounded():
    rig = example()
    track = Follow(bone="tail", driver="body", max_degrees=3)
    output = ase_secondary_motion(rig, [track])
    shifts = output["offsets_deg"]["tail"]
    assert max(map(abs, shifts)) == 3
    assert output["rig"]["frames"][1]["root"] == [0, 10]
    rig.frames = rig.frames[1:] + rig.frames[:1]
    assert ase_secondary_motion(rig, [track])["offsets_deg"]["tail"] == pytest.approx(shifts[1:] + shifts[:1])
    assert ase_secondary_motion(rig, [track], loop=False)["offsets_deg"]["tail"][0] == 0
    assert ase_secondary_motion(rig, [Follow(bone="tail", driver="body", axis="x")])["offsets_deg"]["tail"] == [0] * 3
    with pytest.raises(ValueError, match="depend"):
        ase_secondary_motion(rig, [Follow(bone="body", driver="tail")])
