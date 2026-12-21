import pytest
from PIL import Image
from pydantic import ValidationError

from aseprite_mcp.core.stride import Pose, Stride, gait, sliding, tracks
from aseprite_mcp.tools.stride import Clip, ase_preview_gameplay, ase_review_gait, ase_track_landmarks


def cycle():
    first = [([9, 9], [1, 4]), ([7, 9], [7, 4]), ([1, 4], [9, 9]), ([7, 4], [7, 9])]
    return Stride(
        ankle_ground_y=9,
        contact_px=0,
        passing_px=1,
        poses=[Pose(near={"ankle": a}, far={"ankle": b}) for a, b in first],
    )


def test_contacts_wrap_and_time():
    spec = cycle()
    spec.poses = spec.poses[1:] + spec.poses[:1]
    assert gait(spec)["status"] == "pass"
    result = sliding(spec, [25, 100, 25, 100], 10, 0.5, 0.01)
    assert result["status"] == "pass"
    assert result["plants"][1]["slots"] == [4, 1]
    assert sliding(spec, [25, 100, 25, 100], 0, 0.5, 0.5)["status"] == "fail"
    for p in spec.poses:
        for limb in [p.near, p.far]:
            limb.ankle[0] = 10 - limb.ankle[0]
    spec.facing = "left"
    assert gait(spec)["status"] == "pass"
    assert sliding(spec, [25, 100, 25, 100], -10, 0.5, 0.01)["status"] == "pass"


def test_repeated_and_absent_pass():
    spec = cycle()
    spec.poses[1].far.ankle[0] = 3
    assert gait(spec)["issues"] == [dict(issue="missing_passing_pose", slot=1)]
    spec.poses[1].near.ankle[1] = 4
    spec.poses[2] = spec.poses[0]
    spec.poses[3].far.ankle[1] = 4
    assert sum(i["issue"] == "repeated_lead" for i in gait(spec)["issues"]) == 2
    assert sliding(spec, [100] * 4, 20, 1, 1)["status"] == "unknown"
    spec.poses[0] = Pose()
    assert gait(spec)["status"] == "unknown"


def test_landmarks():
    spec = cycle()
    result = tracks(spec.poses, 4)
    assert "near.wrist" in result["incomplete"]
    assert any(j["seam"] and j["joint"] == "far.ankle" for j in result["jumps"])
    with pytest.raises(ValidationError):
        Pose(hip=[float("nan"), 1])
    with pytest.raises(ValidationError):
        Pose(near={"ankel": [1, 2]})


def test_png_workflow(tmp_path):
    image = Image.new("RGBA", (10, 10))
    image.putpixel((1, 2), (255, 0, 0, 255))
    image.save(tmp_path / "p.png")
    Image.new("RGBA", (32, 16), "black").save(tmp_path / "bg.png")
    clip = Clip(filenames=[str(tmp_path / "p.png")] * 4, durations_ms=[100] * 4)
    assert ase_review_gait(clip, cycle())["status"] == "pass"
    data, overlay = ase_track_landmarks(clip, cycle())
    assert data["paths"]["near.ankle"][0] == [9, 9] and overlay.data
    bad = cycle()
    bad.poses[0].hip = [10, 1]
    with pytest.raises(ValueError, match="inside"):
        ase_review_gait(clip, bad)
    params = (clip, str(tmp_path / "bg.png"), str(tmp_path / "view"), 12, 9)
    with pytest.raises(ValueError, match="clip"):
        ase_preview_gameplay(*params, speed_px_s=200)
    assert not (tmp_path / "view").exists()
    views = ase_preview_gameplay(*params, speed_px_s=20)
    assert len(views["variants"]) == 4
    with Image.open(tmp_path / "view" / "mirror-2.png") as apng:
        assert apng.n_frames == 4 and apng.info["duration"] == 400
        assert apng.getpixel((23, 5)) == (255, 0, 0, 255)
    with pytest.raises(FileExistsError):
        ase_preview_gameplay(*params)
