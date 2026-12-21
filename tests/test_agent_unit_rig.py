import math

import pytest
from PIL import Image, ImageOps

from aseprite_mcp.core.rig import Part, Rig, edge_double, solve, transform


def chain(**key):
    return Rig(
        bones=[
            dict(name="root", length=3, angle=90),
            dict(name="a", parent="root", length=4),
            dict(name="b", parent="a", length=3),
        ],
        frames=[dict(root=[1, 1], duration_ms=80, **key)],
    )


def test_parent_rotation():
    pose = solve(chain(angles={"a": -90}))[0]
    assert pose["b"]["end"] == pytest.approx([8, 4])


@pytest.mark.parametrize("bend", ["positive", "negative"])
def test_targets(bend):
    result = solve(chain(targets={"b": dict(at=[6, 4], bend=bend)}))[0]
    assert result["b"]["end"] == pytest.approx([6, 4])
    assert (result["a"]["end"][1] < 4) == (bend == "positive")
    assert math.dist(result["a"]["start"], result["a"]["end"]) == pytest.approx(4)


def test_constraints():
    with pytest.raises(ValueError, match="Unreachable"):
        solve(chain(targets={"b": dict(at=[10, 4], bend="negative")}))
    with pytest.raises(ValueError, match="independently"):
        solve(chain(angles={"a": 25}, targets={"b": dict(at=[6, 4], bend="positive")}))
    with pytest.raises(ValueError, match="Unknown"):
        solve(chain(angles={"other": 0}))
    bad = chain()
    bad.bones.reverse()
    with pytest.raises(ValueError, match="parent-first"):
        solve(bad)


def test_pixel_edges_and_pivot():
    image = Image.new("RGBA", (4, 4))
    for p in [(1, 1), (2, 1), (1, 2)]:
        image.putpixel(p, (10, 12, 120, 160))
    image.putpixel((3, 3), (240, 40, 30, 255))
    doubled = edge_double(image)
    assert doubled.getpixel((4, 4)) == image.getpixel((1, 1))
    part = Part(layer="part", bone="a", filename="foo.png", pivot=[2, 2])

    def rotate(angle):
        return transform(image, doubled, part, dict(start=[3, 3], angle=angle), (6, 6))

    assert rotate(90).crop((1, 1, 5, 5)).tobytes() == image.transpose(Image.Transpose.ROTATE_270).tobytes()
    for angle in range(0, 360, 7):
        assert set(rotate(angle).get_flattened_data()) <= set(image.get_flattened_data())
    part.flip_x = True
    assert rotate(0).crop((1, 1, 5, 5)).tobytes() == ImageOps.mirror(image).tobytes()
    with pytest.raises(ValueError, match="clipped"):
        transform(image, doubled, part, dict(start=[0, 0], angle=0), (6, 6))
