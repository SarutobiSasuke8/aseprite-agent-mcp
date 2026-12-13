import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageDraw

from aseprite_mcp.tools.generated import assemble_animation, import_generated_image


def test_generated_real_master_sheet_and_timing(tmp_path, monkeypatch):
    monkeypatch.setenv("ASEPRITE_MCP_WORKSPACE", str(tmp_path))
    paths = []
    for i in range(4):
        image = Image.new("RGBA", (32, 32))
        ImageDraw.Draw(image).rectangle((9 + i, 5, 18 + i, 26), fill=(10, 140, 160, 255))
        name = f"pose-{i}.png"
        image.save(tmp_path / name)
        paths.append(name)
    base = import_generated_image(paths[0], "base", 16, 16)[0]
    assert base["verified"]
    result = assemble_animation(paths, "idle", 16, 16, durations_ms=[90, 110, 130, 150])[0]
    assert result["verified"] and result["frames"] == 4
    assert (tmp_path / "idle/master.aseprite").is_file()
    assert result["motion"]["identical_frames"] == [[1, 2, 3, 4]]
    with Image.open(tmp_path / "idle/loop.png") as preview:
        assert preview.n_frames == 4
        preview.seek(3)
        assert preview.info["duration"] == 150
    data = json.loads((tmp_path / "idle/sheet.json").read_text())
    assert [frame["duration"] for frame in data["frames"].values()] == [90, 110, 130, 150]
    assert data["meta"]["frameTags"][0]["to"] == 3
    for i in range(4):
        with Image.open(tmp_path / f"idle/frames/{i + 1:03}.png") as clean:
            with Image.open(tmp_path / f"idle/verify/{i + 1}.png") as reopened:
                assert clean.convert("RGBA").tobytes() == reopened.convert("RGBA").tobytes()


def test_generated_stdio_content_and_no_clobber(tmp_path):
    image = Image.new("RGBA", (16, 16))
    ImageDraw.Draw(image).rectangle((4, 3, 10, 12), fill=(20, 160, 180, 255))
    image.save(tmp_path / "pose.png")
    async def proof():
        params = StdioServerParameters(command=sys.executable, args=["-m", "aseprite_mcp.agent_server"],
            env={**os.environ, "ASEPRITE_MCP_WORKSPACE": str(tmp_path),
                 "ASEPRITE_MCP_TOOLS": "core", "ASEPRITE_MCP_ALLOW_ABSOLUTE": "0",
                 "ASEPRITE_AGENT_ALLOWED_ROOTS": "[]"})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for name, inputs in [
                    ("import_generated_image", {"filename": "pose.png", "output_directory": "base"}),
                    ("assemble_animation", {"filenames": ["pose.png", "pose.png"], "output_directory": "idle"}),
                ]:
                    result = await session.call_tool(name, inputs)
                    assert not result.isError, result
                    assert any(item.type == "image" for item in result.content)
                    assert any(item.type == "text" and '"verified": true' in item.text for item in result.content)
                    if name == "assemble_animation":
                        review = await session.call_tool("ase_review_motion", {
                            "filename": "idle/master.aseprite", "tag": "idle", "region": [0, 16, 32, 16]})
                        assert not review.isError, review
                        assert any(item.type == "image" for item in review.content)
                        assert any(item.type == "text" and "repeated_pixels" in item.text for item in review.content)
                    again = await session.call_tool(name, inputs)
                    assert again.isError
    asyncio.run(proof())


def test_generated_hires_palette_first_native_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ASEPRITE_MCP_WORKSPACE", str(tmp_path))
    paths = []
    for i in range(2):
        image = Image.new("RGBA", (256, 256))
        ImageDraw.Draw(image).rectangle((80 + i * 2, 32, 168 + i * 2, 230), fill=(20, 160, 180, 255))
        ImageDraw.Draw(image).rectangle((110 + i * 2, 45, 138 + i * 2, 85), fill=(245, 170, 80, 255))
        filename = f"hires-{i}.png"
        image.save(tmp_path / filename)
        paths.append(filename)
    base = import_generated_image(paths[0], "hires-base", width=128, height=128, colours=48,
                                  method="majority", palette_first=True)[0]
    walk = assemble_animation(paths, "hires-walk", width=128, height=128, colours=48,
                              alignment="anchor", anchors=[[124, 230], [126, 230]],
                              method="majority", palette_first=True, tag="walk")[0]
    assert base["verified"] and walk["verified"]
    assert base["height"] == walk["height"] == 128 and len(walk["palette"]) <= 48
    with Image.open(tmp_path / "hires-walk/frames/001.png") as first:
        with Image.open(tmp_path / "hires-walk/frames/002.png") as second:
            assert first.convert("RGBA").tobytes() == second.convert("RGBA").tobytes()
    assert (tmp_path / "hires-walk/master.aseprite").is_file()
