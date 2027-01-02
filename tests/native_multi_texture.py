# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in regression for a cooked package containing two different Texture2D objects.

Run native_multi_texture.py UAssetTool.exe <game-exported T_1040500_10401_Equip_05_D.uasset> <usmap>.
Supply a stock extraction with its .uexp, .ubulk and .uptnl beside it. No game files are written.
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from PIL import Image


def check(tool, base, usmap, root):
    def run(*args):
        result = subprocess.run([tool, *args], capture_output=True, text=True, errors="replace")
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def inspect(path, name):
        folder = root / name
        folder.mkdir()
        run("to_json", path, usmap, folder)
        return json.loads((folder / path.with_suffix(".json").name).read_text(encoding="utf-8-sig"))

    origin = inspect(base, "stock")
    first, target = origin["Exports"]
    assert first["ObjectName"] != base.stem == target["ObjectName"]
    assert len(origin["DataResources"]) == 24
    # Synthetic variant of the fixture. Both objects in the game sample use
    # owner zero, which would mask a writer that always copies the first owner.
    owned = root / "owned" / base.name
    owned.parent.mkdir()
    for suffix in (".uexp", ".ubulk", ".uptnl"):
        shutil.copyfile(base.with_suffix(suffix), owned.with_suffix(suffix))
    table = bytearray(base.read_bytes())
    record = struct.Struct("<IqqqqiI")
    start = len(table) - len(origin["DataResources"]) * record.size
    assert struct.unpack_from("<i", table, start - 4)[0] == 24
    for i in range(12, 24):
        offset = start + record.size * i
        row = origin["DataResources"][i]
        assert record.unpack_from(table, offset)[1:] == (
            row["SerialOffset"], -1, row["SerialSize"], row["RawSize"], 0, row["LegacyBulkDataFlags"])
        struct.pack_into("<i", table, offset + record.size - 8, 2)
        row["OuterIndex"] = 2
    owned.write_bytes(table)
    base = owned

    art = root / "art.png"
    # A full repaint would force the normal writer even on single textures.
    # Use a small opaque edit that could otherwise qualify for block reuse.
    original = root / "original.png"
    run("extract_texture", base, original, "--usmap", usmap)
    with Image.open(original) as image:
        edit = image.convert("RGB")
    edit.paste((255, 0, 255), (0, 0, 64, 64))
    edit.save(art)
    for mode, count, flags in (("stream", 12, []), ("inline", 1, ["--no-mips"]),
                               ("automatic", 12, ["--preserve-dxt1"])):
        out = root / mode / base.name
        out.parent.mkdir()
        run("inject_texture", base, art, out, "--usmap", usmap, *flags)
        cooked = inspect(out, mode + "-result")
        resources = cooked["DataResources"]
        assert len(resources) == 12 + count, (mode, "wrong resource count", len(resources))
        assert [e["ObjectName"] for e in cooked["Exports"]] == [first["ObjectName"], base.stem]
        assert {r["OuterIndex"] for r in resources[12:]} == {2}, "lost texture owner"
        assert resources[:12] == origin["DataResources"][:12]
        for suffix in (".uptnl", ".ubulk", ".uexp"):
            stock = base.with_suffix(suffix).read_bytes()
            size = first["SerialSize"] if suffix == ".uexp" else len(stock) // 2
            assert out.with_suffix(suffix).read_bytes()[:size] == stock[:size], suffix
        for obj, start, end in ((0, 0, 12), (1, 12, 12 + count)):
            mips = cooked["Exports"][obj]["PlatformData"]["Mips"]
            indices = [m["BulkData"]["Header"]["DataResourceIndex"] for m in mips]
            assert indices == list(range(start, end)), indices
        if count == 12:
            assert resources == origin["DataResources"]
        if mode == "automatic":
            # A multi-texture package must use the sibling-aware writer even when
            # the caller requests block reuse for a character diffuse.
            for suffix in (".uexp", ".ubulk", ".uptnl"):
                streamed = (root / "stream" / base.name).with_suffix(suffix)
                assert out.with_suffix(suffix).read_bytes() == streamed.read_bytes(), suffix
        decoded = root / (mode + ".png")
        run("extract_texture", out, decoded, "--usmap", usmap)
        with Image.open(decoded) as image:
            assert image.size == (2048, 2048)
            assert image.convert("RGB").getpixel((0, 0)) == (255, 0, 255)
        print(mode, "passed", len(resources), "resources")

    # A virtual sibling is not supported for rewriting. Reading the regular
    # named object in the same file must still work.
    mixed = root / "stream" / base.name
    data = bytearray(mixed.with_suffix(".uexp").read_bytes())
    struct.pack_into("<I", data, first["SerialSize"] - 12, 1)
    mixed.with_suffix(".uexp").write_bytes(data)
    run("extract_texture", mixed, root / "mixed.png", "--usmap", usmap)
    assert (root / "mixed.png").read_bytes() == (root / "stream.png").read_bytes()
    print("readable texture with unsupported sibling passed")

    # A broken sibling cannot be silently dropped, even with a valid target image.
    truncated = root / "incomplete" / base.name
    truncated.parent.mkdir()
    for suffix in (".uasset", ".uexp", ".ubulk"):
        shutil.copyfile(base.with_suffix(suffix), truncated.with_suffix(suffix))
    failed = root / "incomplete-output" / base.name
    refusal = subprocess.run([tool, "inject_texture", truncated, art, failed, "--usmap", usmap],
                             capture_output=True)
    assert refusal.returncode and b".uptnl" in refusal.stderr + refusal.stdout
    assert not failed.exists()
    print("missing sibling data rejected before writing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("tool", "asset", "mapping"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(args.tool.resolve(), args.asset.resolve(), args.mapping.resolve(), Path(tmp))
