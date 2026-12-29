#!/usr/bin/env python3
"""Pre-bake the UI baseball spin atlas from the source baseball.glb.

Atlas layout: 16 frame columns x 12 spin-axis rows (30 degree bins, 0..330).
Each frame is 48x48 RGBA with a transparent background. Rendering uses the
actual mesh positions, normals, UVs and base-color texture from baseball.glb,
orthographic projection, and soft camera-relative lighting.
"""

import io
import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "baseball.glb"
OUTPUT = ROOT / "assets" / "baseball-spin-atlas.png"

FRAME_SIZE = 48
SUPERSAMPLE = 2
RENDER_SIZE = FRAME_SIZE * SUPERSAMPLE
FRAME_COUNT = 16
AXIS_ROWS = 12
AXIS_STEP_DEG = 360.0 / AXIS_ROWS

LIGHT_DIR = np.array([0.35, 0.55, 0.756], dtype=np.float64)
LIGHT_DIR /= np.linalg.norm(LIGHT_DIR)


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


def accessor_array(gltf, binary, index: int):
    accessor = gltf["accessors"][index]
    view = gltf["bufferViews"][accessor["bufferView"]]
    offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    component = {5126: np.float32, 5125: np.uint32, 5123: np.uint16}[
        accessor["componentType"]
    ]
    components = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[accessor["type"]]
    count = accessor["count"]
    stride = view.get("byteStride")
    if stride and stride != components * np.dtype(component).itemsize:
        rows = []
        item_size = components * np.dtype(component).itemsize
        for i in range(count):
            rows.append(
                np.frombuffer(
                    binary,
                    dtype=component,
                    count=components,
                    offset=offset + i * stride,
                )
            )
        return np.stack(rows)
    array = np.frombuffer(
        binary, dtype=component, count=count * components, offset=offset
    )
    if components > 1:
        array = array.reshape(count, components)
    return array.copy()


def extract_base_color_texture(gltf, binary):
    material = gltf["materials"][0]
    texture_index = material["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    source_index = gltf["textures"][texture_index]["source"]
    image = gltf["images"][source_index]
    view = gltf["bufferViews"][image["bufferView"]]
    start = view.get("byteOffset", 0)
    raw = binary[start : start + view["byteLength"]]
    tex = Image.open(io.BytesIO(raw)).convert("RGB")
    # The tiny UI icons do not need the full 2K source texture.
    tex = tex.resize((1024, 1024), Image.Resampling.LANCZOS)
    return np.asarray(tex, dtype=np.float64) / 255.0


def rotation_matrix(axis, angle):
    axis = axis / np.linalg.norm(axis)
    x, y, z = axis
    c = math.cos(angle)
    s = math.sin(angle)
    t = 1.0 - c
    return np.array(
        [
            [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
        ],
        dtype=np.float64,
    )


def sample_texture(tex, uv):
    height, width, _ = tex.shape
    u = np.mod(uv[:, 0], 1.0)
    v = np.mod(uv[:, 1], 1.0)
    x = np.clip((u * (width - 1)).astype(np.int64), 0, width - 1)
    y = np.clip((v * (height - 1)).astype(np.int64), 0, height - 1)
    return tex[y, x, :]


def render_frame(mesh, triangles, axis, angle):
    positions, normals, colors = mesh
    rot = rotation_matrix(axis, angle)
    p = positions @ rot.T
    n = normals @ rot.T

    scale = (RENDER_SIZE * 0.5 - 2.0) / float(np.max(np.linalg.norm(positions, axis=1)))
    center = RENDER_SIZE * 0.5
    px = center + p[:, 0] * scale
    py = center - p[:, 1] * scale

    image = Image.new("RGBA", (RENDER_SIZE, RENDER_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Use per-vertex normals for visibility; convex sphere makes backfaces hidden.
    tri_nz = n[triangles, 2].mean(axis=1)
    visible = tri_nz > 0.0
    visible_tris = triangles[visible]
    if len(visible_tris) == 0:
        return image.resize((FRAME_SIZE, FRAME_SIZE), Image.Resampling.LANCZOS)

    tri_centroid_n = n[visible_tris].mean(axis=1)
    tri_centroid_n /= np.maximum(
        np.linalg.norm(tri_centroid_n, axis=1, keepdims=True), 1e-6
    )
    diffuse = np.clip(tri_centroid_n @ LIGHT_DIR, 0.0, 1.0)
    shade = 0.62 + 0.38 * diffuse
    rgb = np.clip(colors[visible] * shade[:, None], 0.0, 1.0)
    rgb_u8 = (rgb * 255.0).round().astype(int)

    # Draw back-to-front not required for convex shapes, but sorting by depth
    # keeps shared triangle edges stable under the software rasterizer.
    order = np.argsort(p[visible_tris, 2].mean(axis=1))
    for index in order:
        tri = visible_tris[index]
        r, g, b = rgb_u8[index]
        points = [
            (float(px[tri[0]]), float(py[tri[0]])),
            (float(px[tri[1]]), float(py[tri[1]])),
            (float(px[tri[2]]), float(py[tri[2]])),
        ]
        draw.polygon(points, fill=(int(r), int(g), int(b), 255))

    return image.resize((FRAME_SIZE, FRAME_SIZE), Image.Resampling.LANCZOS)


def build_mesh(gltf, binary, tex):
    primitive = gltf["meshes"][0]["primitives"][0]
    attributes = primitive["attributes"]

    positions = accessor_array(gltf, binary, attributes["POSITION"]).astype(np.float64)
    normals = accessor_array(gltf, binary, attributes["NORMAL"]).astype(np.float64)
    uvs = accessor_array(gltf, binary, attributes["TEXCOORD_0"]).astype(np.float64)
    indices = accessor_array(gltf, binary, primitive["indices"]).astype(np.int64)

    center = (positions.min(axis=0) + positions.max(axis=0)) / 2.0
    positions = positions - center
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)

    triangles = indices.reshape(-1, 3)
    # Unwrap UVs across the seam per triangle before averaging centroid colors.
    tri_uvs = uvs[triangles].copy()
    u_span = tri_uvs[:, :, 0].max(axis=1) - tri_uvs[:, :, 0].min(axis=1)
    wrap = u_span > 0.5
    tri_uvs[wrap, :, 0] = np.mod(
        tri_uvs[wrap, :, 0] + (tri_uvs[wrap, :, 0] < 0.5).astype(np.float64), 1.0
    )
    centroid_uv = tri_uvs.mean(axis=1)
    colors = sample_texture(tex, centroid_uv)

    return positions, normals, triangles, colors


def main():
    gltf, binary = read_glb(SOURCE)
    tex = extract_base_color_texture(gltf, binary)
    positions, normals, mesh_triangles, colors = build_mesh(gltf, binary, tex)
    mesh = (positions, normals, colors)

    atlas = Image.new(
        "RGBA", (FRAME_SIZE * FRAME_COUNT, FRAME_SIZE * AXIS_ROWS), (0, 0, 0, 0)
    )

    for row in range(AXIS_ROWS):
        axis_deg = row * AXIS_STEP_DEG
        axis = np.array(
            [math.cos(math.radians(axis_deg)), math.sin(math.radians(axis_deg)), 0.0]
        )
        for col in range(FRAME_COUNT):
            angle = 2.0 * math.pi * col / FRAME_COUNT
            frame = render_frame(mesh, mesh_triangles, axis, angle)
            atlas.paste(frame, (col * FRAME_SIZE, row * FRAME_SIZE))

    atlas.save(OUTPUT, optimize=True)
    print(
        f"Wrote {OUTPUT.name}: {atlas.size[0]}x{atlas.size[1]} "
        f"({FRAME_COUNT} frames x {AXIS_ROWS} axis rows @ {FRAME_SIZE}px)"
    )


if __name__ == "__main__":
    main()
