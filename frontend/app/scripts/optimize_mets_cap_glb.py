#!/usr/bin/env python3
"""Create a lightweight runtime Mets cap GLB from the source asset.

Pipeline: simplify with gltf-transform, resize embedded textures to 512px JPEG,
and convert uint32 indices to uint16 when the simplified range allows it.
"""

import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "mets-cap.glb"
OUTPUT = ROOT / "assets" / "mets-cap-runtime.glb"
TEXTURE_SIZE = 512
JPEG_QUALITY = 85


def read_glb(path: Path):
    data = path.read_bytes()
    magic, version, _total = struct.unpack_from("<4sII", data, 0)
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


def simplify_source(source: Path) -> Path:
    npx = shutil.which("npx")
    if not npx:
        raise SystemExit("npx is required to run @gltf-transform/cli")
    temp_path = Path(tempfile.gettempdir()) / "mets-cap-simplified.glb"
    env = dict(os.environ)
    # Make nvm-managed node/npx discoverable when invoked from a bare shell.
    nvm_bin = Path.home() / ".nvm" / "versions" / "node"
    if nvm_bin.exists():
        candidates = sorted(nvm_bin.glob("*/bin"), reverse=True)
        if candidates:
            env["PATH"] = f"{candidates[0]}:{env.get('PATH', '')}"
    subprocess.run(
        [
            npx,
            "--yes",
            "@gltf-transform/cli@latest",
            "simplify",
            str(source),
            str(temp_path),
            "--ratio",
            "0.005",
            "--error",
            "0.005",
        ],
        check=True,
        env=env,
    )
    return temp_path


def main():
    simplified = simplify_source(SOURCE)
    gltf, binary = read_glb(simplified)
    views = gltf["bufferViews"]
    replacements = {}

    for image in gltf.get("images", []):
        view_index = image.get("bufferView")
        if view_index is None:
            continue
        view = views[view_index]
        start = view.get("byteOffset", 0)
        raw = binary[start : start + view["byteLength"]]
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img = img.resize((TEXTURE_SIZE, TEXTURE_SIZE), Image.Resampling.LANCZOS)
        out_buf = io.BytesIO()
        img.save(out_buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        replacements[view_index] = out_buf.getvalue()
        image["mimeType"] = "image/jpeg"

    accessors = gltf.get("accessors", [])
    index_accessors = {
        primitive["indices"]
        for mesh in gltf.get("meshes", [])
        for primitive in mesh.get("primitives", [])
        if "indices" in primitive
    }
    index_view_replacements = {}
    for accessor_index in index_accessors:
        accessor = accessors[accessor_index]
        if accessor.get("componentType") != 5125:
            continue
        view_index = accessor["bufferView"]
        view = views[view_index]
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
    for view_index, view in enumerate(views):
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
    write_glb(OUTPUT, gltf, bytes(new_binary))
    print(
        f"{SOURCE.name} ({SOURCE.stat().st_size} bytes) -> "
        f"{OUTPUT.name} ({OUTPUT.stat().st_size} bytes)"
    )


if __name__ == "__main__":
    main()
