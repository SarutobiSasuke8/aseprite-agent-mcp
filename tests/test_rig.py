import pytest
from PIL import Image

from aseprite_mcp.core.rig import Part, Rig
from aseprite_mcp.tools.rig import ase_transform_pixels


def test_native_rig(tmp_path):
    im = Image.new("RGBA", (4, 4))
    im.putpixel((1, 1), (255, 55, 123, 128))
    im.putpixel((2, 1), (255, 40, 0, 255))
    im.save(tmp_path / "part.png")
    part = Part(layer="Hand", filename=str(tmp_path / "part.png"), bone="arm", pivot=[2, 2])
    rig = Rig(
        bones=[dict(name="arm", length=0)],
        frames=[dict(root=[5, 5], angles=dict(arm=a), duration_ms=80) for a in [0, 45, 90]],
    )
    args = (rig, [part], 10, 10, str(tmp_path / "out"))
    data = ase_transform_pixels(*args)
    assert data["verified_cels"] == 3
    with Image.open(tmp_path / "out" / "loop.png") as loop:
        assert loop.n_frames == 3
        loop.seek(2)
        assert loop.getpixel((5, 5)) == (255, 40, 0, 255)
    with pytest.raises(FileExistsError):
        ase_transform_pixels(*args)
