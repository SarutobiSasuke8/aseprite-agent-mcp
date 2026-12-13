"""Motion, timing and coverage regressions using small synthetic poses."""
import io

import pytest
from PIL import Image

from aseprite_mcp.core.motion import comparison_png, playback, review, write_loop
from aseprite_mcp.tools import generated, production


def pose(x=0):
    frame = Image.new("RGBA", (8, 8))
    frame.putpixel((x, 6), (0, 170, 170, 255))
    return frame


def test_coverage_votes_on_shape_before_shade():
    image = Image.new("RGBA", (6, 2))
    for x in (0, 2, 4):
        image.putpixel((x, 0), (100, 100, 100, 255))
    image.putpixel((0, 1), (102, 102, 102, 255))
    image.putpixel((2, 1), (103, 103, 103, 255))
    image.putpixel((3, 1), (104, 104, 104, 255))
    assert generated.downsample(image, (3, 1), "majority").getpixel((0, 0))[3] == 0
    out, _, _ = generated.clean_frames([image], 3, 1, method="coverage")
    assert list(out[0].getchannel("A").get_flattened_data()) == [255, 255, 0]
    with pytest.raises(ValueError, match="upscale"):
        generated.downsample(image, (7, 2), "coverage")


def test_review_visible_holds_and_region():
    a, b = pose(), pose()
    b.putpixel((0, 0), (20, 40, 60, 255))
    b.putpixel((1, 6), (60, 20, 30, 0))
    result, crops, masks = review([a, b], [1, 2], [0, 5, 8, 3])
    assert result["identical_frames"] == [[1, 2]]
    assert result["flags"] == ["static_silhouette", "repeated_pixels"]
    assert result["steps"][-1] == {"from": 2, "to": 1, "silhouette_change": 0}
    assert b.getpixel((1, 6)) == (60, 20, 30, 0)
    with Image.open(io.BytesIO(comparison_png(crops, masks, [1, 2], 2, True))) as sheet:
        sheet.load()
        assert sheet.width >= 120  # The legend fits even with 2 small frames.
    assert "empty_silhouette" in review([a, b], [1, 2], [2, 2, 2, 2])[0]["flags"]


@pytest.mark.parametrize("region", [[0, 0], [1, 0, 8, 8], [-1, 0, 1, 1], [1, 1, 0, 2], [True, 1, 1, 1]])
def test_review_rejects_bad_region(region):
    with pytest.raises(ValueError, match="region"):
        review([pose(), pose()], [1, 2], region)


def test_seam_skipped_for_one_shot():
    frames = [pose(), pose(), pose(), pose(7)]
    assert "large_loop_step" in review(frames, [1, 2, 3, 4])[0]["flags"]
    result = review(frames, [1, 2, 3, 4], loop=False)[0]
    assert len(result["steps"]) == 3 and "large_loop_step" not in result["flags"]


def test_tag_selection_and_timing(monkeypatch):
    tag = {"name": "back", "from": 2, "to": 4, "aniDir": "pingpong_reverse"}
    assert playback(tag) == [4, 3, 2, 3]
    assert playback(dict(tag, aniDir="pingpong")) == [2, 3, 4, 3]
    info = {"tags": [tag, dict(tag, name="other")], "frames": [{"duration": i / 100} for i in range(1, 5)]}
    monkeypatch.setattr(production, "read_master", lambda _: (info, [pose(i) for i in range(4)]))
    for name in (None, "missing"):
        with pytest.raises(ValueError, match="tag"):
            production.ase_review_motion("a.ase", name)
    result, _ = production.ase_review_motion("a.ase", "back")
    assert result["durations_ms"] == [40, 30, 20, 30]
    assert not result["identical_frames"]


def test_png_inputs_and_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("ASEPRITE_MCP_WORKSPACE", str(tmp_path))
    pose().save(tmp_path / "p.png")
    result, _ = production.ase_review_motion(filenames=["p.png", "p.png"])
    assert "repeated_pixels" in result["flags"]
    with pytest.raises(ValueError, match="either"):
        production.ase_review_motion(filename="a.ase", filenames=["a.png"])
    with pytest.raises(ValueError, match="equal-size"):
        review([pose(), pose().crop((0, 0, 4, 4))], [1, 2])
    with pytest.raises(ValueError, match="too large"):
        comparison_png([Image.new("RGBA", (512, 512))] * 2, [], [], 8, True)


def test_loop_retains_holds_timing_and_transparent_pixels(tmp_path):
    frames = [pose(), pose(), pose(6), pose(4)]
    path = tmp_path / "loop.png"
    write_loop(path, frames, [60000, 60000, 83, 91])
    with Image.open(path) as loop:
        assert loop.n_frames == 4
        loop.seek(2)
        assert loop.info["duration"] == 83
        assert loop.convert("RGBA").tobytes() == frames[2].tobytes()
