#!/usr/bin/env python3
"""Create a lightweight runtime baseball.glb from the source asset.

Keeps the source geometry/UVs intact while resizing embedded textures and
encoding them as JPEG; converts UNOPSIGNED_INT indices to uint16 when possible.
"""

import io
import json
import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "baseball.glb"
OUTPUT = ROOT / "assets" / "baseball-runtime.glb"
TEXTURE_SIZE = 512
JPEG_QUALITY = 85


def read_glb(path: Path):
    data = path.read_bytes()
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2:
        raise SystemExit(f"Unsupported GLB: {path}")
    offset = 12
    json_len, json_type = struct.unpack_from("<II", data, offset)
    offset += 8
    if json_type != 0x4E4F534A:
        raise SystemExit("Missing GLB JSON chunk")
    gltf = json.loads(data[offset : offset + json_len])
    offset += json_len
    bin_len, bin_type = struct.unpack_from("<II", data, offset)
    offset += 8
    if bin_type != 0x004E4942:
        raise SystemExit("Missing GLB BIN chunk")
    return gltf, data[offset : offset + bin_len]


def write_glb(path: Path, gltf, binary: bytes):
    bin_chunk = binary + b"\x00" * ((4 - len(binary) % 4) % 4)
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((4 - len(json_bytes) % 4) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
    out = bytearray()
    out += struct.pack("<4sII", b"glTF", 2, total)
    out += struct.pack("<II", len(json_bytes), 0x4E4F534A)
    out += json_bytes
    out += struct.pack("<II", len(bin_chunk), 0x004E4942)
    out += bin_chunk
    path.write_bytes(out)


def main():
    gltf, binary = read_glb(SOURCE)
    buffer_views = gltf["bufferViews"]

    replacements = {}

    for image in gltf.get("images", []):
        view_index = image.get("bufferView")
        if view_index is None:
            continue
        view = buffer_views[view_index]
        start = view.get("byteOffset", 0)
        raw = binary[start : start + view["byteLength"]]
        img = Image.open(io.BytesIO(raw))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
        img = img.resize((TEXTURE_SIZE, TEXTURE_SIZE), Image.Resampling.LANCZOS)
        out_buf = io.BytesIO()
        img.save(out_buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        replacements[view_index] = out_buf.getvalue()
        image["mimeType"] = "image/jpeg"

    # Convert uint32 index accessors to uint16 where the source range allows it.
    accessors = gltf.get("accessors", [])
    index_accessors = set()
    for mesh in gltf.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            if "indices" in primitive:
                index_accessors.add(primitive["indices"])
    index_view_replacements = {}
    for accessor_index in index_accessors:
        accessor = accessors[accessor_index]
        if accessor.get("componentType") != 5125:
            continue
        view_index = accessor["bufferView"]
        view = buffer_views[view_index]
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        count = accessor["count"]
        values = struct.unpack_from("<" + "I" * count, binary, start)
        if not values or max(values) > 0xFFFF:
            continue
        accessor["componentType"] = 5123
        accessor["byteOffset"] = 0
        index_view_replacements[view_index] = struct.pack("<" + "H" * count, *values)
        view.pop("byteStride", None)

    new_binary = bytearray()
    for view_index, view in enumerate(buffer_views):
        if view_index in replacements:
            payload = replacements[view_index]
        elif view_index in index_view_replacements:
            payload = index_view_replacements[view_index]
        else:
            start = view.get("byteOffset", 0)
            payload = binary[start : start + view["byteLength"]]
        while len(new_binary) % 4 != 0:
            new_binary.append(0)
        view["byteOffset"] = len(new_binary)
        view["byteLength"] = len(payload)
        new_binary += payload

    gltf.setdefault("buffers", [{}])[0]["byteLength"] = len(new_binary)
    gltf.setdefault("buffers", [{}])[0].pop("uri", None)
    gltf.setdefault("asset", {})["generator"] = (
        (gltf.get("asset", {}).get("generator") or "") + " + baseball-runtime-optimizer"
    ).strip(" +")

    write_glb(OUTPUT, gltf, bytes(new_binary))
    print(
        f"{SOURCE.name} ({SOURCE.stat().st_size} bytes) -> "
        f"{OUTPUT.name} ({OUTPUT.stat().st_size} bytes)"
    )


if __name__ == "__main__":
    main()
