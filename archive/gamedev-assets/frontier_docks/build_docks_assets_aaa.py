"""AAA PBR Flooded Industrial Docks Props Builder for Overgrown Frontier (Blender 5.2.4 LTS).

Self-contained headless Blender asset-authoring script that procedurally builds
two Phase 3 hero modular dock GLBs plus a 2x2 studio inspection sheet:
  1. shipping_container.glb    (20-ft ISO Weathered Shipping Container, 2.44x6.06x2.59 m)
  2. bilge_drum_cluster.glb    (Corroded 55-Gal Chemical Drum Trio + Cast-Iron Bollard + Pipe Flange)
  3. docks_assets_preview.png  (2x2 1600x1600 studio inspection sheet)

Canonical Coordinate & Scale Contract:
  Blender uses +Z up and exports glTF with export_yup=True, mapping:
      (x, y, z)_Blender -> (x, z, -y)_glTF
  - Both props are grounded strictly flush at z = 0.000 m in Blender (y = 0.000 m in glTF).
  - shipping_container.glb:
      * X in [-1.22, +1.22] (2.44 m width)
      * Y in [-3.03, +3.03] (6.06 m length; double cargo doors on +Y_Blender / -Z_glTF)
      * Z in [ 0.00, +2.59] (2.59 m height)
      * Neutral light-grey/salt-weathered painted steel base albedo for clean per-instance
        Three.js maritime paint tint multiplication via applyTintedMaterials.
  - bilge_drum_cluster.glb:
      * Grounded flush at z = 0.000 m (~1.55 m x 1.35 m footprint, ~0.92 m tall).

Usage (Blender 5.2.4 LTS headless):
  C:\\GameDev\\apps\\blender\\blender.exe -b --factory-startup --python-exit-code 1 ^
      -P C:\\GameDev\\assets\\library\\frontier_docks\\build_docks_assets_aaa.py ^
      -- --out-dir C:\\GameDev\\assets\\library\\frontier_docks

Pure-CPU verification (no Blender or GPU required):
  python build_docks_assets_aaa.py --self-test
"""

from __future__ import annotations

import argparse
import math
import pathlib
import struct
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass
from typing import Any

import numpy as np

TEXTURE_SIZE = 1024
PANEL_SIZE = 800

FONT_5X3: dict[str, tuple[str, ...]] = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
    "C": ("111", "100", "100", "100", "111"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "G": ("111", "100", "101", "101", "111"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("111", "101", "101", "101", "101"),
    "O": ("111", "101", "101", "101", "111"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("111", "100", "111", "001", "111"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "/": ("001", "001", "010", "100", "100"),
    " ": ("000", "000", "000", "000", "000"),
}


@dataclass(frozen=True)
class MeshPart:
    """Watertight indexed mesh sub-part with per-loop UVs and sharp crease edges."""

    name: str
    verts: np.ndarray  # (V, 3) float64 in Blender coordinates
    faces: list[tuple[int, ...]]
    loop_uvs: list[list[tuple[float, float]]]
    sharp_edges: set[tuple[int, int]]


@dataclass(frozen=True)
class DockAssetQaMetrics:
    """Quantitative QA metrics reported for each exported dock prop."""

    name: str
    vert_count: int
    face_count: int
    tri_count: int
    bounds_min: tuple[float, float, float]
    bounds_max: tuple[float, float, float]
    size_xyz: tuple[float, float, float]
    signed_volume_m3: float
    is_manifold: bool


# =============================================================================
# 1. Pure-Python Lossless PNG Writer & Math Helpers
# =============================================================================


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(data, zlib.crc32(tag)) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def save_png_lossless(path: pathlib.Path, rgb_topdown: np.ndarray) -> None:
    """Write an exact 8-bit RGB PNG (row 0 = top) without PIL or gamma drift."""
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.clip(rgb_topdown, 0.0, 1.0)
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError(f"Expected (H, W, 3) RGB array, got shape {arr.shape}")
    h, w, _ = arr.shape
    q8 = np.rint(arr * 255.0).astype(np.uint8)
    raw_rows = np.hstack([np.zeros((h, 1), dtype=np.uint8), q8.reshape(h, w * 3)])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    comp = zlib.compress(raw_rows.tobytes(), level=6)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", comp)
        + _png_chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)


def _smoothstep(edge0: float | np.ndarray, edge1: float | np.ndarray, x: np.ndarray) -> np.ndarray:
    denom = np.where(np.abs(edge1 - edge0) < 1e-8, 1e-8, edge1 - edge0)
    t = np.clip((x - edge0) / denom, 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _edge_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def _normalize(vec: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(vec))
    if n < 1e-12:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    return vec / n


def _basis_from_tangent(tangent: np.ndarray, up_hint: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return a strictly right-handed orthonormal frame (U, V, T) with U x V = T."""
    t_vec = _normalize(tangent)
    hint = up_hint
    if abs(float(np.dot(t_vec, hint))) > 0.96:
        hint = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        if abs(float(np.dot(t_vec, hint))) > 0.96:
            hint = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    u_vec = _normalize(np.cross(hint, t_vec))
    v_vec = _normalize(np.cross(t_vec, u_vec))
    return u_vec, v_vec, t_vec


def _rot_x(angle_rad: float) -> np.ndarray:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)


def _rot_y(angle_rad: float) -> np.ndarray:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)


def _rot_z(angle_rad: float) -> np.ndarray:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def _transform_part(part: MeshPart, rot_mat: np.ndarray, translation: tuple[float, float, float]) -> MeshPart:
    """Apply a rigid 3D rotation (det = +1) and translation to a MeshPart."""
    t_arr = np.array(translation, dtype=np.float64)
    new_verts = (part.verts @ rot_mat.T) + t_arr[None, :]
    return MeshPart(
        name=part.name,
        verts=new_verts,
        faces=part.faces,
        loop_uvs=part.loop_uvs,
        sharp_edges=part.sharp_edges,
    )


# =============================================================================
# 2. Procedural 1024x1024 Pure-NumPy PBR Atlases (Cleanly Compressible JPEG@82)
# =============================================================================


def _value_noise_2d(u: np.ndarray, v: np.ndarray, res_u: int, res_v: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    grid = rng.random((res_v, res_u), dtype=np.float32)
    fx = np.mod(u, 1.0) * float(res_u)
    fy = np.mod(v, 1.0) * float(res_v)
    x0 = np.floor(fx).astype(np.int32) % res_u
    y0 = np.floor(fy).astype(np.int32) % res_v
    x1 = (x0 + 1) % res_u
    y1 = (y0 + 1) % res_v
    tx = fx - np.floor(fx)
    ty = fy - np.floor(fy)
    wx = tx * tx * (3.0 - 2.0 * tx)
    wy = ty * ty * (3.0 - 2.0 * ty)
    c00 = grid[y0, x0]
    c10 = grid[y0, x1]
    c01 = grid[y1, x0]
    c11 = grid[y1, x1]
    return ((c00 * (1.0 - wx) + c10 * wx) * (1.0 - wy) + (c01 * (1.0 - wx) + c11 * wx) * wy).astype(np.float32)


def _fbm_2d(u: np.ndarray, v: np.ndarray, base_u: int, base_v: int, octaves: int, seed: int) -> np.ndarray:
    acc = np.zeros_like(u, dtype=np.float32)
    amp = 0.5
    norm = 0.0
    ru, rv = base_u, base_v
    for k in range(octaves):
        acc += amp * _value_noise_2d(u, v, ru, rv, seed + k * 97)
        norm += amp
        amp *= 0.5
        ru = min(ru * 2, 256)
        rv = min(rv * 2, 256)
    return (acc / max(norm, 1e-6)).astype(np.float32)


def _quadrant_grid(half: int) -> tuple[np.ndarray, np.ndarray]:
    lu_1d = (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    lv_1d = 1.0 - (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    return np.meshgrid(lu_1d, lv_1d)


def _height_to_opengl_normal_quadrant(height_td: np.ndarray, strength: float) -> np.ndarray:
    """Convert top-down quadrant height map to OpenGL (+X, +Y, +Z) tangent-space normal RGB."""
    pad = np.pad(height_td, 1, mode="edge")
    dh_du = (pad[1:-1, 2:] - pad[1:-1, :-2]) * 0.5 * strength
    dh_dv = (pad[:-2, 1:-1] - pad[2:, 1:-1]) * 0.5 * strength
    nx = -dh_du
    ny = -dh_dv
    nz = np.ones_like(height_td, dtype=np.float32)
    inv_len = 1.0 / np.maximum(np.sqrt(nx * nx + ny * ny + nz * nz), 1e-6)
    return np.dstack([nx * inv_len * 0.5 + 0.5, ny * inv_len * 0.5 + 0.5, nz * inv_len * 0.5 + 0.5]).astype(
        np.float32
    )


def synthesize_container_pbr_atlas(size: int = TEXTURE_SIZE, seed: int = 907) -> dict[str, np.ndarray]:
    """Synthesize 1024x1024 Albedo/ORM/Normal atlas for 20-ft ISO Weathered Shipping Container.

    Neutral bright weathered off-white/light-grey painted steel base color ensures clean
    per-instance maritime tinting (crimson, cobalt, teal, ochre) in Three.js!

    Quadrants:
      - Bottom-Left  (u<0.5, v<0.5): Corrugated neutral painted steel + vertical rust streaks & salt grime
      - Bottom-Right (u>=0.5, v<0.5): Structural ISO rails/posts + ISO corner-casting twistlock sockets (lv>=0.62)
      - Top-Left     (u<0.5, v>=0.5): Galvanized locking rods/hinges (lv<0.74) & dark door gasket rubber (lv>=0.74)
      - Top-Right    (u>=0.5, v>=0.5): Front cargo doors neutral painted steel + weathered ISO stencil markings
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # --- Q-A: Neutral Light-Grey Salt-Weathered Corrugated Steel (for tint multiplication!) ---
    macro_w = _fbm_2d(lu, lv, 6, 6, 3, seed + 11)
    fine_p = _fbm_2d(lu, lv, 28, 28, 3, seed + 23)
    # Vertical rainwater rust streaks dripping down from top seam (lv = 1.0).
    streak_n = _fbm_2d(lu, lv, 44, 5, 3, seed + 37)
    drip_len = _fbm_2d(lu, np.full_like(lv, 0.5), 24, 2, 3, seed + 53)
    top_drip = _smoothstep(0.32 + 0.40 * drip_len, 0.96, lv) * _smoothstep(0.46, 0.72, streak_n)
    # Bottom splash corrosion & chalky salt crust near rail skirt (lv = 0.0..0.24).
    bot_rust = (1.0 - _smoothstep(0.04, 0.28, lv + 0.12 * (macro_w - 0.5))) * _smoothstep(0.36, 0.68, fine_p)
    # Localized paint-chip corrosion patches.
    chip_rust = _smoothstep(0.68, 0.80, macro_w * 0.65 + fine_p * 0.35)
    rust_m = np.clip(0.82 * top_drip + 0.88 * bot_rust + 0.75 * chip_rust, 0.0, 1.0)
    salt_chalk = (1.0 - _smoothstep(0.08, 0.36, lv)) * _smoothstep(0.45, 0.75, macro_w) * (1.0 - rust_m)

    # Neutral bright off-white/light-grey painted steel base (0.81, 0.82, 0.81) -> tints cleanly!
    c_paint = np.array([0.81, 0.82, 0.81], dtype=np.float32)
    c_salt = np.array([0.89, 0.90, 0.88], dtype=np.float32)
    c_rust_dark = np.array([0.34, 0.27, 0.23], dtype=np.float32)  # dark warm-neutral rust streak
    c_scuff = np.array([0.56, 0.57, 0.56], dtype=np.float32)

    panel_col = c_paint[None, None, :] * (0.92 + 0.14 * macro_w[:, :, None] + 0.06 * (fine_p[:, :, None] - 0.5))
    panel_col = panel_col * (1.0 - 0.35 * salt_chalk[:, :, None]) + c_salt[None, None, :] * (
        0.35 * salt_chalk[:, :, None]
    )
    scuff_m = _smoothstep(0.55, 0.78, streak_n) * 0.30
    panel_col = panel_col * (1.0 - scuff_m[:, :, None]) + c_scuff[None, None, :] * scuff_m[:, :, None]
    panel_col = panel_col * (1.0 - rust_m[:, :, None]) + c_rust_dark[None, None, :] * rust_m[:, :, None]

    # Subtle weld-panel micro relief + chipped paint edges.
    panel_h = (0.56 + 0.14 * macro_w - 0.34 * rust_m + 0.08 * fine_p).astype(np.float32)
    panel_ao = np.clip(0.94 - 0.24 * rust_m - 0.08 * top_drip, 0.55, 1.0)
    panel_rough = np.clip(0.50 + 0.12 * (1.0 - macro_w) + 0.32 * rust_m + 0.18 * salt_chalk, 0.36, 0.90)
    panel_metal = np.clip(0.18 + 0.22 * (chip_rust * (1.0 - top_drip)) - 0.12 * salt_chalk - 0.10 * rust_m, 0.04, 0.45)

    albedo[half:, :half] = np.clip(panel_col, 0.05, 0.96)
    orm[half:, :half] = np.dstack([panel_ao, panel_rough, panel_metal])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(panel_h, strength=2.4)

    # --- Q-B: Heavy Structural ISO Frame + Recessed Twistlock Socket Band (lv >= 0.62) ---
    fr_m = _fbm_2d(lu, lv, 10, 10, 3, seed + 71)
    fr_f = _fbm_2d(lu, lv, 32, 32, 3, seed + 83)
    edge_wear = _smoothstep(0.60, 0.80, fr_m)
    fr_rust = _smoothstep(0.62, 0.82, fr_f * 0.6 + (1.0 - fr_m) * 0.4)

    c_frame = np.array([0.70, 0.71, 0.72], dtype=np.float32)
    c_bare = np.array([0.84, 0.85, 0.87], dtype=np.float32)
    fr_col = c_frame[None, None, :] * (0.88 + 0.20 * fr_m[:, :, None])
    fr_col = fr_col * (1.0 - 0.35 * edge_wear[:, :, None]) + c_bare[None, None, :] * (0.35 * edge_wear[:, :, None])
    fr_col = fr_col * (1.0 - 0.72 * fr_rust[:, :, None]) + c_rust_dark[None, None, :] * (0.72 * fr_rust[:, :, None])

    # Recessed ISO 1161 twistlock oval hole graphic centered inside corner-casting band (lv in [0.64, 0.96]).
    in_cast = _smoothstep(0.61, 0.63, lv)
    du_c = (lu - 0.50) / 0.18
    dv_c = (lv - 0.80) / 0.095
    # Stadium / rounded-oval ISO twistlock socket cutout.
    r_oval = np.sqrt(np.maximum(np.abs(du_c) - 0.32, 0.0) ** 2 + dv_c * dv_c)
    socket_hole = (1.0 - _smoothstep(0.68, 0.80, r_oval)) * in_cast
    socket_rim = (_smoothstep(0.64, 0.76, r_oval) * (1.0 - _smoothstep(0.84, 1.02, r_oval))) * in_cast

    fr_col = fr_col * (1.0 - 0.88 * socket_hole[:, :, None]) + np.array([0.07, 0.075, 0.08], dtype=np.float32)[
        None, None, :
    ] * (0.88 * socket_hole[:, :, None])
    fr_col = np.clip(fr_col + 0.10 * socket_rim[:, :, None], 0.04, 0.96)

    fr_h = (0.55 + 0.14 * fr_m - 0.25 * fr_rust - 0.50 * socket_hole + 0.16 * socket_rim).astype(np.float32)
    fr_ao = np.clip(0.90 - 0.62 * socket_hole - 0.20 * fr_rust, 0.22, 1.0)
    fr_rough = np.clip(0.52 - 0.18 * edge_wear + 0.28 * fr_rust + 0.28 * socket_hole, 0.28, 0.90)
    fr_metal = np.clip(0.26 + 0.48 * edge_wear - 0.20 * fr_rust - 0.22 * socket_hole, 0.04, 0.82)

    albedo[half:, half:] = np.clip(fr_col, 0.04, 0.96)
    orm[half:, half:] = np.dstack([fr_ao, fr_rough, fr_metal])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(fr_h, strength=3.0)

    # --- Q-C: Galvanized Locking Steel Rods/Hinges (lv < 0.74) & Door Rubber Gasket (lv >= 0.74) ---
    galv_n = _fbm_2d(lu, lv, 18, 18, 3, seed + 109)
    galv_s = _fbm_2d(lu, lv, 10, 48, 2, seed + 127)
    ox_g = _smoothstep(0.66, 0.84, _fbm_2d(lu, lv, 12, 12, 3, seed + 139))
    c_galv = np.array([0.74, 0.76, 0.78], dtype=np.float32)[None, None, :] * (
        0.84 + 0.22 * galv_n[:, :, None] + 0.08 * galv_s[:, :, None]
    )
    c_galv = c_galv * (1.0 - 0.45 * ox_g[:, :, None]) + np.array([0.36, 0.26, 0.20], dtype=np.float32)[
        None, None, :
    ] * (0.45 * ox_g[:, :, None])

    rub_m = _smoothstep(0.73, 0.75, lv)
    c_rub = np.array([0.13, 0.135, 0.14], dtype=np.float32)[None, None, :] * (0.88 + 0.20 * galv_n[:, :, None])
    qc_col = c_galv * (1.0 - rub_m[:, :, None]) + c_rub * rub_m[:, :, None]
    qc_h = ((0.52 + 0.14 * galv_n) * (1.0 - rub_m) + (0.48 + 0.10 * galv_n) * rub_m).astype(np.float32)
    qc_ao = np.clip(0.90 - 0.18 * ox_g - 0.12 * rub_m, 0.55, 1.0)
    qc_rough = np.clip((0.34 + 0.16 * (1.0 - galv_n) + 0.30 * ox_g) * (1.0 - rub_m) + 0.86 * rub_m, 0.22, 0.92)
    qc_metal = np.clip((0.88 - 0.45 * ox_g) * (1.0 - rub_m), 0.0, 0.94)

    albedo[:half, :half] = np.clip(qc_col, 0.04, 0.96)
    orm[:half, :half] = np.dstack([qc_ao, qc_rough, qc_metal])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(qc_h, strength=1.8)

    # --- Q-D: Front Cargo Doors Neutral Painted Steel + Weathered ISO Stencil Markings ---
    dr_m = _fbm_2d(lu, lv, 8, 8, 3, seed + 163)
    dr_st = _fbm_2d(lu, lv, 36, 6, 3, seed + 179)
    dr_rust = np.clip(
        _smoothstep(0.45, 0.95, lv) * _smoothstep(0.52, 0.76, dr_st) * 0.65
        + (1.0 - _smoothstep(0.05, 0.26, lv)) * _smoothstep(0.42, 0.72, dr_m) * 0.75,
        0.0,
        1.0,
    )
    door_col = c_paint[None, None, :] * (0.91 + 0.14 * dr_m[:, :, None])
    door_col = door_col * (1.0 - dr_rust[:, :, None]) + c_rust_dark[None, None, :] * dr_rust[:, :, None]

    # Subtle authentic ISO cargo serial stencil bars in upper-right door panel (lu in [0.58, 0.90], lv in [0.68, 0.88]).
    in_st_box = ((lu >= 0.58) & (lu <= 0.90) & (lv >= 0.68) & (lv <= 0.88)).astype(np.float32)
    row_bars = (
        ((lv >= 0.82) & (lv <= 0.86)).astype(np.float32)
        + ((lv >= 0.755) & (lv <= 0.785)).astype(np.float32)
        + ((lv >= 0.70) & (lv <= 0.725)).astype(np.float32)
    )
    col_dashes = _smoothstep(0.32, 0.44, np.sin(lu * math.pi * 38.0) * 0.5 + 0.5)
    stencil_m = np.clip(in_st_box * row_bars * col_dashes * (1.0 - 0.5 * dr_rust), 0.0, 1.0)
    # Dark weathered stencil ink (stays legible under any Three.js paint tint!).
    door_col = door_col * (1.0 - 0.62 * stencil_m[:, :, None]) + np.array([0.16, 0.17, 0.18], dtype=np.float32)[
        None, None, :
    ] * (0.62 * stencil_m[:, :, None])

    dr_h = (0.55 + 0.12 * dr_m - 0.30 * dr_rust).astype(np.float32)
    dr_ao = np.clip(0.93 - 0.22 * dr_rust, 0.58, 1.0)
    dr_rough = np.clip(0.50 + 0.12 * (1.0 - dr_m) + 0.32 * dr_rust + 0.10 * stencil_m, 0.36, 0.90)
    dr_metal = np.clip(0.18 - 0.10 * dr_rust - 0.08 * stencil_m, 0.04, 0.26)

    albedo[:half, half:] = np.clip(door_col, 0.05, 0.96)
    orm[:half, half:] = np.dstack([dr_ao, dr_rough, dr_metal])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(dr_h, strength=2.2)

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_drum_cluster_pbr_atlas(size: int = TEXTURE_SIZE, seed: int = 1031) -> dict[str, np.ndarray]:
    """Synthesize 1024x1024 Albedo/ORM/Normal atlas for Bilge Drum Cluster + Bollard + Pipe Flange.

    Quadrants:
      - Bottom-Left  (u<0.5, v<0.5): Weathered dark-green chemical barrel + yellow-amber hazard chevron band
      - Bottom-Right (u>=0.5, v<0.5): Corroded ochre-amber chemical barrel + dark stencil band & heavy rust scale
      - Top-Left     (u<0.5, v>=0.5): Corroded drum lids/rims, galvanized bung caps (lv>=0.72) & open bung hole
      - Top-Right    (u>=0.5, v>=0.5): Heavy pitted cast-iron mooring bollard, rusted flange & red-oxide valve wheel
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    c_rust_hi = np.array([0.44, 0.19, 0.08], dtype=np.float32)
    c_rust_lo = np.array([0.21, 0.095, 0.055], dtype=np.float32)

    # --- Q-A: Dark Maritime-Green Ribbed 55-Gal Drum + Yellow-Amber Hazard Chevron Band ---
    n_mac = _fbm_2d(lu, lv, 8, 8, 3, seed + 13)
    n_det = _fbm_2d(lu, lv, 30, 30, 3, seed + 29)
    n_drip = _fbm_2d(lu, lv, 32, 6, 3, seed + 41)

    c_green = np.array([0.145, 0.275, 0.190], dtype=np.float32)
    c_amber = np.array([0.80, 0.59, 0.13], dtype=np.float32)
    c_ink = np.array([0.09, 0.095, 0.09], dtype=np.float32)

    # Central hazard stripe band lv in [0.40, 0.58] + crisp 45-deg black hazard chevrons along edges.
    band_m = _smoothstep(0.39, 0.41, lv) * (1.0 - _smoothstep(0.57, 0.59, lv))
    chev_edge = (
        (_smoothstep(0.395, 0.405, lv) * (1.0 - _smoothstep(0.435, 0.445, lv)))
        + (_smoothstep(0.535, 0.545, lv) * (1.0 - _smoothstep(0.575, 0.585, lv)))
    )
    chev_pat = _smoothstep(0.46, 0.54, np.mod((lu * 12.0 + lv * 12.0), 1.0))
    chev_m = np.clip(chev_edge * chev_pat, 0.0, 1.0)

    # Crisp flaking corrosion around rolling hoops (lv ~ 0.34, 0.66) and bottom chime (lv < 0.16).
    hoop_wear = np.exp(-(((lv - 0.34) / 0.042) ** 2)) + np.exp(-(((lv - 0.66) / 0.042) ** 2))
    bot_corr = 1.0 - _smoothstep(0.03, 0.24, lv + 0.10 * (n_mac - 0.5))
    rust_a = np.clip(
        _smoothstep(0.50, 0.68, n_mac * 0.45 + n_det * 0.55 + 0.34 * hoop_wear + 0.46 * bot_corr),
        0.0,
        1.0,
    )
    oil_drip = _smoothstep(0.56, 0.78, n_drip) * _smoothstep(0.55, 0.94, lv) * 0.52

    col_a = c_green[None, None, :] * (1.0 - band_m[:, :, None]) + c_amber[None, None, :] * band_m[:, :, None]
    col_a = col_a * (1.0 - 0.85 * chev_m[:, :, None]) + c_ink[None, None, :] * (0.85 * chev_m[:, :, None])
    col_a *= (0.86 + 0.24 * n_mac[:, :, None])
    rust_col_a = c_rust_lo[None, None, :] * (1.0 - n_det[:, :, None]) + c_rust_hi[None, None, :] * n_det[:, :, None]
    col_a = col_a * (1.0 - rust_a[:, :, None]) + rust_col_a * rust_a[:, :, None]
    col_a *= (1.0 - 0.52 * oil_drip[:, :, None])

    h_a = (0.58 + 0.08 * n_mac - 0.38 * rust_a + 0.12 * n_det).astype(np.float32)
    ao_a = np.clip(0.92 - 0.24 * rust_a - 0.15 * oil_drip, 0.48, 1.0)
    rough_a = np.clip(0.46 + 0.38 * rust_a - 0.16 * oil_drip + 0.10 * (1.0 - n_mac), 0.24, 0.90)
    metal_a = np.clip(0.24 + 0.34 * hoop_wear * (1.0 - rust_a) - 0.16 * rust_a, 0.05, 0.64)

    albedo[half:, :half] = np.clip(col_a, 0.03, 0.95)
    orm[half:, :half] = np.dstack([ao_a, rough_a, metal_a])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(h_a, strength=2.8)

    # --- Q-B: Corroded Ochre-Amber Chemical Drum + Dark Stencil Band ---
    nb_mac = _fbm_2d(lu, lv, 8, 8, 3, seed + 67)
    nb_det = _fbm_2d(lu, lv, 30, 30, 3, seed + 79)
    nb_drip = _fbm_2d(lu, lv, 30, 6, 3, seed + 89)

    c_ochre = np.array([0.68, 0.48, 0.15], dtype=np.float32)
    c_slate = np.array([0.13, 0.145, 0.15], dtype=np.float32)
    c_stencil = np.array([0.82, 0.78, 0.66], dtype=np.float32)

    band_b = _smoothstep(0.40, 0.42, lv) * (1.0 - _smoothstep(0.57, 0.59, lv))
    # Crisp weathered stencil hazard diamond + warning bar inside slate center band.
    st_dia = (np.abs(np.mod(lu * 4.0, 1.0) - 0.5) + np.abs((lv - 0.495) * 9.5) < 0.30).astype(np.float32) * band_b
    bot_b = 1.0 - _smoothstep(0.04, 0.26, lv + 0.12 * (nb_mac - 0.5))
    rust_b = np.clip(
        _smoothstep(0.48, 0.68, nb_mac * 0.44 + nb_det * 0.56 + 0.36 * hoop_wear + 0.48 * bot_b),
        0.0,
        1.0,
    )
    drip_b = _smoothstep(0.54, 0.76, nb_drip) * _smoothstep(0.48, 0.94, lv) * 0.55

    col_b = c_ochre[None, None, :] * (1.0 - band_b[:, :, None]) + c_slate[None, None, :] * band_b[:, :, None]
    col_b = col_b * (1.0 - 0.78 * st_dia[:, :, None]) + c_stencil[None, None, :] * (0.78 * st_dia[:, :, None])
    col_b *= (0.86 + 0.24 * nb_mac[:, :, None])
    rust_col_b = c_rust_lo[None, None, :] * (1.0 - nb_det[:, :, None]) + c_rust_hi[None, None, :] * nb_det[:, :, None]
    col_b = col_b * (1.0 - rust_b[:, :, None]) + rust_col_b * rust_b[:, :, None]
    col_b *= (1.0 - 0.55 * drip_b[:, :, None])

    h_b = (0.58 + 0.08 * nb_mac - 0.38 * rust_b + 0.12 * nb_det).astype(np.float32)
    ao_b = np.clip(0.92 - 0.26 * rust_b - 0.16 * drip_b, 0.46, 1.0)
    rough_b = np.clip(0.48 + 0.38 * rust_b - 0.18 * drip_b + 0.10 * (1.0 - nb_mac), 0.24, 0.92)
    metal_b = np.clip(0.22 + 0.34 * hoop_wear * (1.0 - rust_b) - 0.15 * rust_b, 0.05, 0.62)

    albedo[half:, half:] = np.clip(col_b, 0.03, 0.95)
    orm[half:, half:] = np.dstack([ao_b, rough_b, metal_b])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(h_b, strength=2.8)

    # --- Q-C: Corroded Drum Lids (lv<0.70), Galvanized Bung Caps (0.70..0.85), Open Bung Interior (>=0.85) ---
    nl_m = _fbm_2d(lu, lv, 12, 12, 3, seed + 127)
    nl_d = _fbm_2d(lu, lv, 28, 28, 3, seed + 139)
    lid_rust = _smoothstep(0.42, 0.72, nl_m * 0.6 + nl_d * 0.4)
    lid_col = (
        np.array([0.16, 0.21, 0.17], dtype=np.float32)[None, None, :] * (1.0 - lid_rust[:, :, None])
        + (c_rust_lo[None, None, :] * (1.0 - nl_d[:, :, None]) + c_rust_hi[None, None, :] * nl_d[:, :, None])
        * lid_rust[:, :, None]
    )

    bung_m = _smoothstep(0.69, 0.71, lv) * (1.0 - _smoothstep(0.84, 0.86, lv))
    hole_m = _smoothstep(0.84, 0.86, lv)
    c_bung = np.array([0.66, 0.68, 0.70], dtype=np.float32)[None, None, :] * (0.86 + 0.20 * nl_m[:, :, None])
    c_hole = np.array([0.04, 0.042, 0.045], dtype=np.float32)

    qc_col = lid_col * (1.0 - bung_m[:, :, None] - hole_m[:, :, None]) + c_bung * bung_m[:, :, None] + c_hole[
        None, None, :
    ] * hole_m[:, :, None]
    qc_h = (0.55 - 0.30 * lid_rust * (1.0 - bung_m - hole_m) + 0.14 * nl_d).astype(np.float32)
    qc_ao = np.clip(0.88 - 0.24 * lid_rust * (1.0 - bung_m) - 0.55 * hole_m, 0.20, 1.0)
    qc_rough = np.clip((0.52 + 0.32 * lid_rust) * (1.0 - bung_m - hole_m) + 0.32 * bung_m + 0.90 * hole_m, 0.24, 0.94)
    qc_metal = np.clip(0.28 * (1.0 - lid_rust) * (1.0 - bung_m - hole_m) + 0.90 * bung_m, 0.02, 0.94)

    albedo[:half, :half] = np.clip(qc_col, 0.03, 0.95)
    orm[:half, :half] = np.dstack([qc_ao, qc_rough, qc_metal])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(qc_h, strength=2.2)

    # --- Q-D: Heavy Pitted Cast-Iron Mooring Bollard & Rusted Pipe Flange / Valve Wheel (lv >= 0.78) ---
    ni_m = _fbm_2d(lu, lv, 12, 12, 3, seed + 173)
    ni_f = _fbm_2d(lu, lv, 34, 34, 3, seed + 191)
    iron_rust = _smoothstep(0.50, 0.78, ni_m * 0.55 + ni_f * 0.45)
    # Hawser rope-rubbed metallic sheen around bollard waist (lv in [0.36, 0.58]).
    rope_rub = np.exp(-(((lv - 0.47) / 0.10) ** 2)) * (1.0 - 0.65 * iron_rust)
    salt_base = (1.0 - _smoothstep(0.04, 0.20, lv)) * _smoothstep(0.45, 0.75, ni_m)

    c_cast = np.array([0.16, 0.17, 0.18], dtype=np.float32)
    c_shine = np.array([0.46, 0.48, 0.51], dtype=np.float32)
    c_salt = np.array([0.62, 0.64, 0.61], dtype=np.float32)
    ci_col = c_cast[None, None, :] * (0.85 + 0.25 * ni_m[:, :, None])
    ci_col = ci_col * (1.0 - 0.62 * rope_rub[:, :, None]) + c_shine[None, None, :] * (0.62 * rope_rub[:, :, None])
    ci_col = ci_col * (1.0 - 0.72 * iron_rust[:, :, None]) + (
        c_rust_lo[None, None, :] * (1.0 - ni_f[:, :, None]) + c_rust_hi[None, None, :] * ni_f[:, :, None]
    ) * (0.72 * iron_rust[:, :, None])
    ci_col = ci_col * (1.0 - 0.42 * salt_base[:, :, None]) + c_salt[None, None, :] * (0.42 * salt_base[:, :, None])

    # Weathered red-oxide marine shutoff valve handwheel band on lv >= 0.78.
    valv_m = _smoothstep(0.77, 0.79, lv)
    c_valv = np.array([0.48, 0.13, 0.10], dtype=np.float32)[None, None, :] * (0.80 + 0.30 * ni_m[:, :, None])
    c_valv = c_valv * (1.0 - 0.55 * iron_rust[:, :, None]) + c_rust_hi[None, None, :] * (
        0.55 * iron_rust[:, :, None]
    )
    qd_col = ci_col * (1.0 - valv_m[:, :, None]) + c_valv * valv_m[:, :, None]

    qd_h = (0.55 + 0.16 * ni_f - 0.28 * iron_rust).astype(np.float32)
    qd_ao = np.clip(0.88 - 0.22 * iron_rust, 0.50, 1.0)
    qd_rough = np.clip(
        (0.56 - 0.24 * rope_rub + 0.28 * iron_rust + 0.20 * salt_base) * (1.0 - valv_m)
        + (0.46 + 0.32 * iron_rust) * valv_m,
        0.24,
        0.92,
    )
    qd_metal = np.clip(
        (0.76 + 0.16 * rope_rub - 0.45 * iron_rust - 0.35 * salt_base) * (1.0 - valv_m)
        + (0.28 - 0.16 * iron_rust) * valv_m,
        0.06,
        0.94,
    )

    albedo[:half, half:] = np.clip(qd_col, 0.03, 0.95)
    orm[:half, half:] = np.dstack([qd_ao, qd_rough, qd_metal])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(qd_h, strength=2.6)

    return {"albedo": albedo, "orm": orm, "normal": normal}


# =============================================================================
# 3. Watertight Quad-Dominant Geometry Primitives & Manifold Verification
# =============================================================================


def _loft_closed_tube(
    name: str,
    rings: list[np.ndarray],
    u_range: tuple[float, float],
    v_per_ring: list[float],
    sharp_rings: set[int] | None = None,
    sharp_cols: set[int] | None = None,
    cap_start: bool = True,
    cap_end: bool = True,
    cap_start_center: np.ndarray | None = None,
    cap_end_center: np.ndarray | None = None,
    cap_end_uv_box: tuple[float, float, float, float] | None = None,
) -> MeshPart:
    """Build a watertight outward-wound quad tube with closed end-caps and seamless loop UVs."""
    n_rings = len(rings)
    if n_rings < 2:
        raise ValueError(f"Tube '{name}' requires at least 2 rings")
    n_seg = int(rings[0].shape[0])
    if len(v_per_ring) != n_rings:
        raise ValueError(f"v_per_ring length {len(v_per_ring)} != n_rings {n_rings}")

    verts_list: list[np.ndarray] = [r.astype(np.float64) for r in rings]
    faces: list[tuple[int, ...]] = []
    loop_uvs: list[list[tuple[float, float]]] = []
    sharp_edges: set[tuple[int, int]] = set()

    u0, u1 = u_range
    u_steps = [u0 + (u1 - u0) * (j / float(n_seg)) for j in range(n_seg + 1)]
    sharp_ring_set = sharp_rings or set()
    sharp_col_set = sharp_cols or set()

    for i in range(n_rings - 1):
        r0 = i * n_seg
        r1 = (i + 1) * n_seg
        va = float(v_per_ring[i])
        vb = float(v_per_ring[i + 1])
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            a, b, c, d = r0 + j, r0 + jn, r1 + jn, r1 + j
            faces.append((a, b, c, d))
            loop_uvs.append([(u_steps[j], va), (u_steps[j + 1], va), (u_steps[j + 1], vb), (u_steps[j], vb)])
            if j in sharp_col_set:
                sharp_edges.add(_edge_key(a, d))

    for ri in sharp_ring_set:
        if 0 <= ri < n_rings:
            base = ri * n_seg
            for j in range(n_seg):
                sharp_edges.add(_edge_key(base + j, base + (j + 1) % n_seg))

    next_vidx = n_rings * n_seg
    u_mid = 0.5 * (u0 + u1)

    if cap_start:
        c0 = np.mean(rings[0], axis=0) if cap_start_center is None else cap_start_center.astype(np.float64)
        verts_list.append(c0.reshape(1, 3))
        c_idx = next_vidx
        next_vidx += 1
        v_cap = float(v_per_ring[0])
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            faces.append((c_idx, jn, j))
            loop_uvs.append([(u_mid, v_cap), (u_steps[j + 1], v_cap), (u_steps[j], v_cap)])

    if cap_end:
        c1 = np.mean(rings[-1], axis=0) if cap_end_center is None else cap_end_center.astype(np.float64)
        verts_list.append(c1.reshape(1, 3))
        c_idx = next_vidx
        base = (n_rings - 1) * n_seg
        if cap_end_uv_box is not None:
            cu0, cu1, cv0, cv1 = cap_end_uv_box
            cu_m, cv_m = 0.5 * (cu0 + cu1), 0.5 * (cv0 + cv1)
            cu_r, cv_r = 0.45 * (cu1 - cu0), 0.45 * (cv1 - cv0)
            thetas = [2.0 * math.pi * (j / float(n_seg)) for j in range(n_seg)]
            for j in range(n_seg):
                jn = (j + 1) % n_seg
                faces.append((c_idx, base + j, base + jn))
                loop_uvs.append(
                    [
                        (cu_m, cv_m),
                        (cu_m + cu_r * math.cos(thetas[j]), cv_m + cv_r * math.sin(thetas[j])),
                        (cu_m + cu_r * math.cos(thetas[jn]), cv_m + cv_r * math.sin(thetas[jn])),
                    ]
                )
        else:
            v_cap = float(v_per_ring[-1])
            for j in range(n_seg):
                jn = (j + 1) % n_seg
                faces.append((c_idx, base + j, base + jn))
                loop_uvs.append([(u_mid, v_cap), (u_steps[j], v_cap), (u_steps[j + 1], v_cap)])

    return MeshPart(
        name=name,
        verts=np.vstack(verts_list),
        faces=faces,
        loop_uvs=loop_uvs,
        sharp_edges=sharp_edges,
    )


def _build_box(
    name: str,
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    z_min: float,
    z_max: float,
    uv_box: tuple[float, float, float, float],
    all_sharp: bool = True,
) -> MeshPart:
    """Build a watertight axis-aligned crisp rectangular box (12 tris, outward normals)."""
    u0, u1, v0, v1 = uv_box
    verts = np.array(
        [
            [x_min, y_min, z_min],  # 0
            [x_max, y_min, z_min],  # 1
            [x_max, y_max, z_min],  # 2
            [x_min, y_max, z_min],  # 3
            [x_min, y_min, z_max],  # 4
            [x_max, y_min, z_max],  # 5
            [x_max, y_max, z_max],  # 6
            [x_min, y_max, z_max],  # 7
        ],
        dtype=np.float64,
    )
    faces: list[tuple[int, ...]] = [
        (0, 3, 2, 1),  # -Z bottom
        (4, 5, 6, 7),  # +Z top
        (0, 1, 5, 4),  # -Y rear
        (2, 3, 7, 6),  # +Y front
        (0, 4, 7, 3),  # -X left
        (1, 2, 6, 5),  # +X right
    ]
    quad_uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    loop_uvs = [list(quad_uv) for _ in faces]
    sharp: set[tuple[int, int]] = set()
    if all_sharp:
        for f in faces:
            for i in range(4):
                sharp.add(_edge_key(f[i], f[(i + 1) % 4]))
    return MeshPart(name=name, verts=verts, faces=faces, loop_uvs=loop_uvs, sharp_edges=sharp)


def _build_cylinder_segment(
    name: str,
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    r0: float,
    r1: float,
    n_seg: int,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    n_rings: int = 2,
    up_hint: tuple[float, float, float] = (0.0, 0.0, 1.0),
) -> MeshPart:
    a = np.array(p0, dtype=np.float64)
    b = np.array(p1, dtype=np.float64)
    u_vec, v_vec, _ = _basis_from_tangent(b - a, np.array(up_hint, dtype=np.float64))
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    v_lo, v_hi = v_range
    for k in range(n_rings):
        t = k / float(n_rings - 1)
        c = a * (1.0 - t) + b * t
        rad = r0 * (1.0 - t) + r1 * t
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = c + rad * (math.cos(th) * u_vec + math.sin(th) * v_vec)
        rings.append(ring)
        v_coords.append(v_lo + (v_hi - v_lo) * t)
    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=u_range,
        v_per_ring=v_coords,
        sharp_rings={0, n_rings - 1},
        cap_start=True,
        cap_end=True,
        cap_start_center=a,
        cap_end_center=b,
    )


def _loft_closed_torus(
    name: str,
    center: tuple[float, float, float],
    axis_u: np.ndarray,
    axis_v: np.ndarray,
    axis_n: np.ndarray,
    major_r: float,
    minor_r: float,
    n_major: int,
    n_minor: int,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
) -> MeshPart:
    c_pt = np.array(center, dtype=np.float64)
    u_ax = _normalize(axis_u)
    v_ax = _normalize(axis_v)
    n_ax = _normalize(np.cross(u_ax, v_ax))
    if float(np.dot(n_ax, axis_n)) < 0.0:
        v_ax = -v_ax
        n_ax = -n_ax

    verts = np.zeros((n_major * n_minor, 3), dtype=np.float64)
    for i in range(n_major):
        phi = 2.0 * math.pi * (i / float(n_major))
        rad_dir = math.cos(phi) * u_ax + math.sin(phi) * v_ax
        ring_c = c_pt + major_r * rad_dir
        for j in range(n_minor):
            th = 2.0 * math.pi * (j / float(n_minor))
            verts[i * n_minor + j] = ring_c + (minor_r * math.cos(th)) * rad_dir - (minor_r * math.sin(th)) * n_ax

    u0, u1 = u_range
    v0, v1 = v_range
    faces: list[tuple[int, ...]] = []
    loop_uvs: list[list[tuple[float, float]]] = []
    for i in range(n_major):
        inext = (i + 1) % n_major
        ua = u0 + (u1 - u0) * (i / float(n_major))
        ub = u0 + (u1 - u0) * ((i + 1) / float(n_major))
        for j in range(n_minor):
            jnext = (j + 1) % n_minor
            va = v0 + (v1 - v0) * (j / float(n_minor))
            vb = v0 + (v1 - v0) * ((j + 1) / float(n_minor))
            faces.append((i * n_minor + j, i * n_minor + jnext, inext * n_minor + jnext, inext * n_minor + j))
            loop_uvs.append([(ua, va), (ua, vb), (ub, vb), (ub, va)])
    return MeshPart(name=name, verts=verts, faces=faces, loop_uvs=loop_uvs, sharp_edges=set())


def _build_corrugated_slab(
    name: str,
    origin: np.ndarray,
    axis_rib: np.ndarray,
    axis_span: np.ndarray,
    axis_out: np.ndarray,
    rib_length: float,
    span_length: float,
    n_ribs: int,
    base_thick: float,
    rib_depth: float,
    uv_box: tuple[float, float, float, float],
) -> MeshPart:
    """Build a 100% watertight 3D trapezoidal corrugated steel panel with crisp paired quad caps!

    Local right-handed frame (axis_rib x axis_span = axis_out):
      - s in [0, rib_length] runs across the n_ribs trapezoidal corrugations
      - w in [0, span_length] runs along the continuous rib flutes
      - d in [0, base_thick + rib_depth] is panel thickness toward axis_out (outward face!)
    Every vertex on the corrugated front face pairs 1-to-1 with a matching vertex on the
    flat back face so ALL end/side caps are clean convex quads with zero pole pinching!
    """
    ax_r = _normalize(axis_rib)
    ax_s = _normalize(axis_span)
    ax_o = _normalize(np.cross(ax_r, ax_s))
    if float(np.dot(ax_o, axis_out)) < 0.0:
        raise ValueError(f"Corrugated slab '{name}' frame (rib x span) must align with axis_out!")

    # Build trapezoidal profile along s in [0, rib_length]:
    # Each rib shares a single valley quad with the next rib (zero redundant coplanar seams).
    s_pts: list[float] = [0.0]
    d_pts: list[float] = [base_thick]
    period = rib_length / float(n_ribs)
    for r in range(n_ribs):
        s0 = r * period
        s_pts.extend([s0 + 0.16 * period, s0 + 0.30 * period, s0 + 0.66 * period, s0 + 0.80 * period])
        d_pts.extend([base_thick, base_thick + rib_depth, base_thick + rib_depth, base_thick])
    s_pts.append(rib_length)
    d_pts.append(base_thick)

    m = len(s_pts)  # number of profile stations across rib axis
    # Vertices: 4 grids of m vertices:
    #   [0..m-1]:       front face at w = 0
    #   [m..2m-1]:      front face at w = span_length
    #   [2m..3m-1]:     back  face at w = 0         (d = 0)
    #   [3m..4m-1]:     back  face at w = span_length (d = 0)
    verts = np.zeros((4 * m, 3), dtype=np.float64)
    for i, (sv, dv) in enumerate(zip(s_pts, d_pts)):
        p_base = origin + sv * ax_r
        verts[i] = p_base + dv * ax_o
        verts[m + i] = p_base + span_length * ax_s + dv * ax_o
        verts[2 * m + i] = p_base
        verts[3 * m + i] = p_base + span_length * ax_s

    u0, u1, v0, v1 = uv_box
    u_frac = [u0 + (u1 - u0) * (sv / max(rib_length, 1e-6)) for sv in s_pts]

    faces: list[tuple[int, ...]] = []
    loop_uvs: list[list[tuple[float, float]]] = []
    sharp: set[tuple[int, int]] = set()

    for i in range(m - 1):
        ua, ub = u_frac[i], u_frac[i + 1]
        # 1. Front corrugated face (+axis_out): (f0[i], f0[i+1], f1[i+1], f1[i])
        #    Check: (+ax_r) x (+ax_s) = +ax_o (OUTWARD!!).
        f0a, f0b, f1b, f1a = i, i + 1, m + i + 1, m + i
        faces.append((f0a, f0b, f1b, f1a))
        loop_uvs.append([(ua, v0), (ub, v0), (ub, v1), (ua, v1)])
        sharp.add(_edge_key(f0a, f1a))
        sharp.add(_edge_key(f0b, f1b))
        sharp.add(_edge_key(f0a, f0b))
        sharp.add(_edge_key(f1a, f1b))

        # 2. Back flat face (-axis_out): (b0[i+1], b0[i], b1[i], b1[i+1]) -> (-ax_r) x (+ax_s) = -ax_o (OUTWARD!).
        b0a, b0b, b1b, b1a = 2 * m + i, 2 * m + i + 1, 3 * m + i + 1, 3 * m + i
        faces.append((b0b, b0a, b1a, b1b))
        loop_uvs.append([(ub, v0), (ua, v0), (ua, v1), (ub, v1)])

        # 3. w = 0 end cap (-axis_span): (b0[i], b0[i+1], f0[i+1], f0[i]) -> (+ax_r) x (+ax_o) = -ax_s (OUTWARD!).
        faces.append((b0a, b0b, f0b, f0a))
        loop_uvs.append([(ua, v0), (ub, v0), (ub, v0), (ua, v0)])

        # 4. w = span_length end cap (+axis_span): (f1[i], f1[i+1], b1[i+1], b1[i]) -> (+ax_r) x (-ax_o) = +ax_s (OUTWARD!).
        faces.append((f1a, f1b, b1b, b1a))
        loop_uvs.append([(ua, v1), (ub, v1), (ub, v1), (ua, v1)])

    # 5. s = 0 left side cap (-axis_rib): (b0[0], f0[0], f1[0], b1[0]) -> (+ax_o) x (+ax_s) = -ax_r (OUTWARD!).
    faces.append((2 * m, 0, m, 3 * m))
    loop_uvs.append([(u0, v0), (u0, v0), (u0, v1), (u0, v1)])

    # 6. s = rib_length right side cap (+axis_rib): (f0[m-1], b0[m-1], b1[m-1], f1[m-1]) -> (-ax_o) x (+ax_s) = +ax_r (OUTWARD!).
    lm = m - 1
    faces.append((lm, 2 * m + lm, 3 * m + lm, m + lm))
    loop_uvs.append([(u1, v0), (u1, v0), (u1, v1), (u1, v1)])

    return MeshPart(name=name, verts=verts, faces=faces, loop_uvs=loop_uvs, sharp_edges=sharp)


def _merge_parts(parts: list[MeshPart], name: str) -> MeshPart:
    all_verts: list[np.ndarray] = []
    all_faces: list[tuple[int, ...]] = []
    all_uvs: list[list[tuple[float, float]]] = []
    all_sharp: set[tuple[int, int]] = set()
    offset = 0
    for part in parts:
        all_verts.append(part.verts)
        for face in part.faces:
            all_faces.append(tuple(vi + offset for vi in face))
        all_uvs.extend(part.loop_uvs)
        for a, b in part.sharp_edges:
            all_sharp.add(_edge_key(a + offset, b + offset))
        offset += int(part.verts.shape[0])
    return MeshPart(
        name=name,
        verts=np.vstack(all_verts),
        faces=all_faces,
        loop_uvs=all_uvs,
        sharp_edges=all_sharp,
    )


def verify_mesh_part(part: MeshPart) -> DockAssetQaMetrics:
    """Verify watertight manifoldness, outward winding (signed volume > 0), UVs & bounds."""
    verts = part.verts
    if not np.all(np.isfinite(verts)):
        raise ValueError(f"Non-finite vertices detected in '{part.name}'")

    half_edge_counts: dict[tuple[int, int], int] = {}
    tri_count = 0
    signed_vol_6 = 0.0

    for f_idx, face in enumerate(part.faces):
        k = len(face)
        if k < 3:
            raise ValueError(f"Degenerate face {f_idx} in '{part.name}'")
        if len(part.loop_uvs[f_idx]) != k:
            raise ValueError(f"UV count mismatch on face {f_idx} in '{part.name}'")
        for u, v in part.loop_uvs[f_idx]:
            if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
                raise ValueError(f"UV ({u:.4f}, {v:.4f}) out of [0, 1] in '{part.name}'")
        for i in range(k):
            he = (face[i], face[(i + 1) % k])
            half_edge_counts[he] = half_edge_counts.get(he, 0) + 1
        v0 = verts[face[0]]
        for t in range(1, k - 1):
            v1 = verts[face[t]]
            v2 = verts[face[t + 1]]
            signed_vol_6 += float(np.dot(v0, np.cross(v1, v2)))
            tri_count += 1

    is_manifold = True
    for (a, b), count in half_edge_counts.items():
        if count != 1 or half_edge_counts.get((b, a), 0) != 1:
            is_manifold = False
            break

    bmin = verts.min(axis=0)
    bmax = verts.max(axis=0)
    sz = bmax - bmin
    return DockAssetQaMetrics(
        name=part.name,
        vert_count=int(verts.shape[0]),
        face_count=len(part.faces),
        tri_count=tri_count,
        bounds_min=(round(float(bmin[0]), 4), round(float(bmin[1]), 4), round(float(bmin[2]), 4)),
        bounds_max=(round(float(bmax[0]), 4), round(float(bmax[1]), 4), round(float(bmax[2]), 4)),
        size_xyz=(round(float(sz[0]), 4), round(float(sz[1]), 4), round(float(sz[2]), 4)),
        signed_volume_m3=signed_vol_6 / 6.0,
        is_manifold=is_manifold,
    )


def _assert_all_parts_watertight(parts: list[MeshPart]) -> list[DockAssetQaMetrics]:
    metrics = [verify_mesh_part(p) for p in parts]
    for m in metrics:
        if not m.is_manifold or m.signed_volume_m3 <= 0.0:
            raise RuntimeError(
                f"Sub-part '{m.name}' failed watertight check: manifold={m.is_manifold}, vol={m.signed_volume_m3:.6e}"
            )
    return metrics


# =============================================================================
# 4. Asset 1 Geometry: 20-ft ISO Weathered Shipping Container (2.44x6.06x2.59 m)
# =============================================================================


def build_shipping_container_mesh() -> tuple[MeshPart, list[DockAssetQaMetrics]]:
    """Build 100% watertight 20-ft ISO shipping container grounded flush at z = 0.000 m.

    Exact ISO 20-ft dimensions:
      - X: -1.220 .. +1.220 m (2.44 m)
      - Y: -3.030 .. +3.030 m (6.06 m; double cargo doors on +Y_Blender / -Z_glTF)
      - Z:  0.000 .. +2.590 m (2.59 m)
    """
    parts: list[MeshPart] = []

    uv_wall = (0.03, 0.47, 0.03, 0.47)         # Q-A: neutral salt-weathered painted steel
    uv_frame = (0.53, 0.97, 0.03, 0.28)        # Q-B lower: structural steel rail/post
    uv_casting = (0.54, 0.96, 0.32, 0.48)      # Q-B upper: ISO corner casting with twistlock hole!
    uv_galv = (0.04, 0.46, 0.53, 0.85)         # Q-C lower: galvanized rods/latches/hinges
    uv_rubber = (0.05, 0.45, 0.89, 0.97)       # Q-C upper: black rubber door gasket frame
    uv_door = (0.53, 0.97, 0.53, 0.97)         # Q-D: front cargo doors + weathered ISO stencil

    # -------------------------------------------------------------------------
    # 1. Eight Heavy ISO 1161 Corner-Casting Blocks at exact outer limits (+/-1.22, +/-3.03, 0..2.59)
    # -------------------------------------------------------------------------
    cc_x, cc_y, cc_z = 0.165, 0.180, 0.125
    for sx_lbl, sx in (("L", -1.0), ("R", 1.0)):
        for sy_lbl, sy in (("Rear", -1.0), ("Front", 1.0)):
            for sz_lbl, z0, z1 in (("Bot", 0.000, cc_z), ("Top", 2.590 - cc_z, 2.590)):
                x0 = -1.220 if sx < 0 else (1.220 - cc_x)
                x1 = (-1.220 + cc_x) if sx < 0 else 1.220
                y0 = -3.030 if sy < 0 else (3.030 - cc_y)
                y1 = (-3.030 + cc_y) if sy < 0 else 3.030
                parts.append(
                    _build_box(f"ISO_Corner_{sx_lbl}_{sy_lbl}_{sz_lbl}", x0, x1, y0, y1, z0, z1, uv_casting)
                )

    # -------------------------------------------------------------------------
    # 2. Structural ISO Frame: 4 Corner Posts + 4 Side Rails + 4 End Headers + Floor Deck
    # -------------------------------------------------------------------------
    # 4 heavy recessed vertical corner posts (slightly inset from corner castings for authentic relief).
    for sx_lbl, x0, x1 in (("L", -1.212, -1.070), ("R", 1.070, 1.212)):
        for sy_lbl, y0, y1 in (("Rear", -3.022, -2.860), ("Front", 2.860, 3.022)):
            parts.append(_build_box(f"ISO_Post_{sx_lbl}_{sy_lbl}", x0, x1, y0, y1, cc_z - 0.005, 2.590 - cc_z + 0.005, uv_frame))

    # Top & Bottom longitudinal side rails (between front & rear corner castings).
    for sx_lbl, x0, x1 in (("L", -1.216, -1.080), ("R", 1.080, 1.216)):
        parts.append(_build_box(f"ISO_BotSideRail_{sx_lbl}", x0, x1, -2.860, 2.860, 0.005, 0.155, uv_frame))
        parts.append(_build_box(f"ISO_TopSideRail_{sx_lbl}", x0, x1, -2.860, 2.860, 2.455, 2.585, uv_frame))

    # Front & Rear top/bottom horizontal cross headers.
    for sy_lbl, y0, y1 in (("Rear", -3.024, -2.860), ("Front", 2.860, 3.024)):
        parts.append(_build_box(f"ISO_BotHeader_{sy_lbl}", -1.075, 1.075, y0, y1, 0.005, 0.145, uv_frame))
        parts.append(_build_box(f"ISO_TopHeader_{sy_lbl}", -1.075, 1.075, y0, y1, 2.465, 2.585, uv_frame))

    # Recessed dark steel forklift-pocket frames on lower side skirts (2 per side).
    for sx_lbl, x0, x1 in (("L", -1.219, -1.202), ("R", 1.202, 1.219)):
        for f_idx, y_c in enumerate((-1.02, 1.02)):
            parts.append(
                _build_box(f"ISO_ForkPocket_{sx_lbl}_{f_idx}", x0, x1, y_c - 0.18, y_c + 0.18, 0.022, 0.125, uv_rubber)
            )

    # Solid steel floor deck / underbody belly closing the container cleanly underneath.
    parts.append(_build_box("ISO_Underbody_Deck", -1.100, 1.100, -2.900, 2.900, 0.015, 0.155, uv_frame))

    # -------------------------------------------------------------------------
    # 3. Deep 3D Trapezoidal Corrugated Steel Sidewalls, Rear Wall & Roof!
    # -------------------------------------------------------------------------
    # Right Sidewall (+X outward): rib along +Y (-2.87 -> +2.87), span along +Z (0.145 -> 2.465).
    # Check: ax_r (+Y) x ax_s (+Z) = +X (OUTWARD!).
    parts.append(
        _build_corrugated_slab(
            name="ISO_Corrugated_Wall_Right",
            origin=np.array([1.125, -2.870, 0.145], dtype=np.float64),
            axis_rib=np.array([0.0, 1.0, 0.0], dtype=np.float64),
            axis_span=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            axis_out=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            rib_length=5.740,
            span_length=2.320,
            n_ribs=20,
            base_thick=0.036,
            rib_depth=0.042,  # reaches x = 1.125 + 0.078 = 1.203 m (crisp recessed inside +/-1.22 frame!)
            uv_box=uv_wall,
        )
    )

    # Left Sidewall (-X outward): rib along -Y (+2.87 -> -2.87), span along +Z (0.145 -> 2.465).
    # Check: ax_r (-Y) x ax_s (+Z) = -X (OUTWARD!).
    parts.append(
        _build_corrugated_slab(
            name="ISO_Corrugated_Wall_Left",
            origin=np.array([-1.125, 2.870, 0.145], dtype=np.float64),
            axis_rib=np.array([0.0, -1.0, 0.0], dtype=np.float64),
            axis_span=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            axis_out=np.array([-1.0, 0.0, 0.0], dtype=np.float64),
            rib_length=5.740,
            span_length=2.320,
            n_ribs=20,
            base_thick=0.036,
            rib_depth=0.042,
            uv_box=uv_wall,
        )
    )

    # Rear End Wall (-Y outward): rib along +X (-1.08 -> +1.08), span along +Z (0.135 -> 2.475).
    # Check: ax_r (+X) x ax_s (+Z) = -Y (OUTWARD!).
    parts.append(
        _build_corrugated_slab(
            name="ISO_Corrugated_Wall_Rear",
            origin=np.array([-1.080, -2.920, 0.135], dtype=np.float64),
            axis_rib=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            axis_span=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            axis_out=np.array([0.0, -1.0, 0.0], dtype=np.float64),
            rib_length=2.160,
            span_length=2.340,
            n_ribs=10,
            base_thick=0.035,
            rib_depth=0.042,  # reaches y = -2.997 m
            uv_box=uv_wall,
        )
    )

    # Corrugated Steel Roof (+Z outward): rib along -Y (+2.87 -> -2.87), span along +X (-1.10 -> +1.10).
    # Check: ax_r (-Y) x ax_s (+X) = +Z (OUTWARD!).
    parts.append(
        _build_corrugated_slab(
            name="ISO_Corrugated_Roof",
            origin=np.array([-1.100, 2.870, 2.505], dtype=np.float64),
            axis_rib=np.array([0.0, -1.0, 0.0], dtype=np.float64),
            axis_span=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            axis_out=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            rib_length=5.740,
            span_length=2.200,
            n_ribs=18,
            base_thick=0.032,
            rib_depth=0.038,  # reaches z = 2.575 m (sits cleanly inside 2.590 m roof rails!)
            uv_box=uv_wall,
        )
    )

    # -------------------------------------------------------------------------
    # 4. Front Double Cargo Doors (+Y_Blender / -Z_glTF) + 4 Locking Rods, Latches & Hinges
    # -------------------------------------------------------------------------
    # Recessed dark rubber perimeter door gasket seal behind the door leaves.
    parts.append(_build_box("ISO_Door_GasketBack", -1.090, 1.090, 2.890, 2.948, 0.138, 2.472, uv_rubber))

    # Left & Right Embossed Corrugated Steel Cargo Door Leaves (separated by crisp center gasket gap!).
    # Rib runs vertically along -Z (2.44 -> 0.17), span runs horizontally along +X -> (-Z) x (+X) = -Y? Wait:
    # Check: (+Z) x (-X) = (-Y)? Wait: (+X) x (+Z) = -Y, so (-X) x (+Z) = +Y!
    # Or rib along +Z (0.17 -> 2.44) and span along -X (x_right -> x_left): (+Z) x (-X) = -Y?
    # Let's check right-hand rule explicitly:
    #   (+Z) x (+X) = +Y (OUTWARD!!).
    #   So axis_rib = +Z (horizontal stiffener ribs stacked vertically!), axis_span = +X (door leaf width!) -> (+Z) x (+X) = +Y!!
    for d_lbl, x_start, uv_d in (
        ("Left", -1.072, (0.54, 0.75, 0.54, 0.96)),
        ("Right", 0.014, (0.76, 0.96, 0.54, 0.96)),
    ):
        parts.append(
            _build_corrugated_slab(
                name=f"ISO_CargoDoor_{d_lbl}",
                origin=np.array([x_start, 2.925, 0.162], dtype=np.float64),
                axis_rib=np.array([0.0, 0.0, 1.0], dtype=np.float64),
                axis_span=np.array([1.0, 0.0, 0.0], dtype=np.float64),
                axis_out=np.array([0.0, 1.0, 0.0], dtype=np.float64),
                rib_length=2.286,
                span_length=1.058,
                n_ribs=5,
                base_thick=0.030,
                rib_depth=0.024,  # door outer ribs reach y = 2.979 m (cleanly recessed inside 3.030 m posts!)
                uv_box=uv_d,
            )
        )

    # 4 Vertical Galvanized Steel Locking Rods + Top/Bottom Keepers + Pivoting Cam Latches!
    rod_xs = (-0.82, -0.26, 0.26, 0.82)
    for r_idx, rx in enumerate(rod_xs):
        parts.append(
            _build_cylinder_segment(
                name=f"ISO_LockRod_{r_idx}",
                p0=(rx, 2.996, 0.145),
                p1=(rx, 2.996, 2.465),
                r0=0.017,
                r1=0.017,
                n_seg=8,
                u_range=(0.05, 0.45),
                v_range=(0.54, 0.84),
                n_rings=2,
            )
        )
        # Top, mid, and bottom galvanized rod guide brackets.
        for g_idx, gz in enumerate((0.205, 1.48, 2.405)):
            parts.append(
                _build_box(
                    f"ISO_RodGuide_{r_idx}_{g_idx}",
                    rx - 0.036,
                    rx + 0.036,
                    2.968,
                    3.016,
                    gz - 0.034,
                    gz + 0.034,
                    uv_galv,
                )
            )
        # Pivoting cam-latch handle lever at waist height (z = 1.02 m) + keeper retainer.
        handle_dir = -1.0 if r_idx in (0, 2) else 1.0
        parts.append(
            _build_box(
                f"ISO_LatchHandle_{r_idx}",
                min(rx, rx + handle_dir * 0.24),
                max(rx, rx + handle_dir * 0.24),
                2.994,
                3.024,
                0.985,
                1.032,
                uv_galv,
            )
        )

    # 8 Heavy Galvanized Forged Side Door Hinges (4 on left jamb, 4 on right jamb).
    for h_side, hx0, hx1 in (("L", -1.165, -1.035), ("R", 1.035, 1.165)):
        for h_idx, hz in enumerate((0.38, 1.00, 1.62, 2.24)):
            parts.append(
                _build_box(f"ISO_DoorHinge_{h_side}_{h_idx}", hx0, hx1, 2.955, 3.020, hz - 0.038, hz + 0.038, uv_galv)
            )

    sub_qa = _assert_all_parts_watertight(parts)
    return _merge_parts(parts, "ShippingContainer_AAA"), sub_qa


# =============================================================================
# 5. Asset 2 Geometry: Corroded 55-Gallon Bilge Drum Cluster + Mooring Bollard
# =============================================================================


def _build_55gal_drum_local(
    name: str,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    dent_center_ang: float | None = None,
    dent_depth: float = 0.0,
    open_large_bung: bool = False,
) -> list[MeshPart]:
    """Build one watertight 55-gallon ribbed steel drum in local space (z = 0.000..0.895 m).

    Real ISO 55-gallon dimensions: diameter 0.585 m (r = 0.2925 m), rolling hoops r = 0.308 m.
    """
    parts: list[MeshPart] = []
    # Vertical profile (z, radius, uv_v_frac): rolled bottom chime, 2 stiffening rolling hoops,
    # rolled top chime, and sunken recessed top lid dish!
    profile = [
        (0.000, 0.284, 0.00),
        (0.016, 0.296, 0.03),
        (0.032, 0.289, 0.05),
        (0.278, 0.289, 0.31),
        (0.298, 0.308, 0.33),  # lower stiffening rolling hoop
        (0.318, 0.308, 0.35),
        (0.336, 0.289, 0.37),
        (0.562, 0.289, 0.63),
        (0.582, 0.308, 0.65),  # upper stiffening rolling hoop
        (0.602, 0.308, 0.67),
        (0.620, 0.289, 0.69),
        (0.865, 0.289, 0.95),
        (0.895, 0.296, 0.99),  # rolled upper chime rim
        (0.895, 0.282, 1.00),  # inner chime lip
        (0.874, 0.274, 1.00),  # sunken recessed lid dish floor
    ]
    n_seg = 16
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    v0, v1 = v_range
    rings: list[np.ndarray] = []
    v_coords: list[float] = []

    for z, rad, vf in profile:
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            r_eff = rad
            if dent_center_ang is not None and dent_depth > 0.0 and 0.10 < z < 0.78:
                # Smooth localized side impact dent for gritty post-apocalyptic storytelling!
                d_ang = math.atan2(math.sin(th - dent_center_ang), math.cos(th - dent_center_ang))
                d_z = (z - 0.44) / 0.17
                g = math.exp(-((d_ang / 0.58) ** 2 + d_z * d_z))
                r_eff -= dent_depth * g
            ring[j] = (r_eff * math.cos(th), r_eff * math.sin(th), z)
        rings.append(ring)
        v_coords.append(v0 + (v1 - v0) * vf)

    parts.append(
        _loft_closed_tube(
            name=f"{name}_Shell",
            rings=rings,
            u_range=u_range,
            v_per_ring=v_coords,
            sharp_rings={0, 1, 12, 13, 14},
            cap_start=True,
            cap_end=True,
            cap_start_center=np.array([0.0, 0.0, 0.008], dtype=np.float64),
            cap_end_center=np.array([0.0, 0.0, 0.874], dtype=np.float64),
            cap_end_uv_box=(0.04, 0.46, 0.54, 0.82),  # Q-C: corroded recessed steel drum lid!
        )
    )

    # Large 2-inch bung (either capped galvanized plug OR open corroded threaded collar rim!).
    if open_large_bung:
        # Open bung steel collar ring with dark spill opening on top face!
        parts.append(
            _loft_closed_tube(
                name=f"{name}_OpenBungRim",
                rings=[
                    np.array([[0.155 + 0.036 * math.cos(th), 0.036 * math.sin(th), 0.872] for th in np.linspace(0, 2 * math.pi, 10, endpoint=False)]),
                    np.array([[0.155 + 0.036 * math.cos(th), 0.036 * math.sin(th), 0.890] for th in np.linspace(0, 2 * math.pi, 10, endpoint=False)]),
                    np.array([[0.155 + 0.029 * math.cos(th), 0.029 * math.sin(th), 0.892] for th in np.linspace(0, 2 * math.pi, 10, endpoint=False)]),
                ],
                u_range=(0.05, 0.45),
                v_per_ring=[0.85, 0.89, 0.91],
                sharp_rings={1, 2},
                cap_start=True,
                cap_end=True,
                cap_end_uv_box=(0.06, 0.44, 0.93, 0.98),  # Q-C dark open bung interior!
            )
        )
    else:
        parts.append(
            _build_cylinder_segment(
                name=f"{name}_LargeBungCap",
                p0=(0.155, 0.020, 0.872),
                p1=(0.155, 0.020, 0.890),
                r0=0.036,
                r1=0.034,
                n_seg=10,
                u_range=(0.05, 0.45),
                v_range=(0.86, 0.91),
            )
        )

    # Small 3/4-inch vent bung cap on opposite side of lid dish.
    parts.append(
        _build_cylinder_segment(
            name=f"{name}_VentBungCap",
            p0=(-0.165, -0.020, 0.872),
            p1=(-0.165, -0.020, 0.888),
            r0=0.020,
            r1=0.019,
            n_seg=8,
            u_range=(0.05, 0.45),
            v_range=(0.86, 0.91),
        )
    )
    return parts


def _build_mooring_bollard_local() -> list[MeshPart]:
    """Heavy pitted cast-iron dockside T-horn mooring bollard grounded flush at z = 0.000 m."""
    parts: list[MeshPart] = []

    # 1. Heavy octagonal cast-iron bolted base flange + waisted shaft + flared domed mooring cap.
    bollard_prof = [
        (0.000, 0.185, 0.54),
        (0.038, 0.185, 0.57),
        (0.048, 0.165, 0.59),
        (0.054, 0.122, 0.61),
        (0.110, 0.106, 0.65),
        (0.240, 0.100, 0.72),  # rope-rubbed waist
        (0.355, 0.108, 0.78),
        (0.390, 0.146, 0.82),  # mushroom mooring cap flare
        (0.435, 0.148, 0.85),
        (0.468, 0.122, 0.87),
        (0.482, 0.068, 0.88),
    ]
    n_seg = 14
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for z, rad, uv_v in bollard_prof:
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (rad * math.cos(th), rad * math.sin(th), z)
        rings.append(ring)
        v_coords.append(uv_v)

    parts.append(
        _loft_closed_tube(
            name="Bollard_CastIron_Body",
            rings=rings,
            u_range=(0.54, 0.96),
            v_per_ring=v_coords,
            sharp_rings={0, 1, 2, 7, 8},
            cap_start=True,
            cap_end=True,
            cap_start_center=np.array([0.0, 0.0, 0.0], dtype=np.float64),
            cap_end_center=np.array([0.0, 0.0, 0.486], dtype=np.float64),
        )
    )

    # 2. Horizontal cast-iron hawser retaining horns protruding across the upper head!
    parts.append(
        _build_cylinder_segment(
            name="Bollard_Mooring_Horns",
            p0=(-0.215, 0.0, 0.412),
            p1=(0.215, 0.0, 0.412),
            r0=0.036,
            r1=0.036,
            n_seg=10,
            u_range=(0.56, 0.94),
            v_range=(0.66, 0.82),
            n_rings=2,
        )
    )

    # 3. Four heavy corroded hex anchor bolts securing the bollard base flange.
    for b_idx in range(4):
        ang = math.radians(45.0 + b_idx * 90.0)
        bx, by = 0.148 * math.cos(ang), 0.148 * math.sin(ang)
        parts.append(
            _build_cylinder_segment(
                name=f"Bollard_AnchorBolt_{b_idx}",
                p0=(bx, by, 0.034),
                p1=(bx, by, 0.062),
                r0=0.018,
                r1=0.016,
                n_seg=6,
                u_range=(0.56, 0.94),
                v_range=(0.55, 0.65),
                n_rings=2,
            )
        )
    return parts


def _build_rusted_pipe_flange_valve_local() -> list[MeshPart]:
    """Rusted bolted bilge pipe flange elbow + red-oxide marine shutoff valve handwheel."""
    parts: list[MeshPart] = []

    # 1. Bolted circular steel pipe flange resting flush at z = 0.000 m + riser pipe stub.
    flange_prof = [
        (0.000, 0.135, 0.55),
        (0.028, 0.135, 0.59),
        (0.032, 0.078, 0.62),
        (0.145, 0.072, 0.72),
        (0.165, 0.095, 0.76),  # upper valve bonnet collar
        (0.190, 0.095, 0.79),
        (0.198, 0.042, 0.82),
        (0.255, 0.024, 0.84),  # valve stem
    ]
    n_seg = 12
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for z, rad, uv_v in flange_prof:
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (rad * math.cos(th), rad * math.sin(th), z)
        rings.append(ring)
        v_coords.append(uv_v)

    parts.append(
        _loft_closed_tube(
            name="PipeFlange_Body",
            rings=rings,
            u_range=(0.54, 0.96),
            v_per_ring=v_coords,
            sharp_rings={0, 1, 2, 4, 5, 6},
            cap_start=True,
            cap_end=True,
        )
    )

    # 2. Short lateral bilge pipe outlet collar projecting toward the tipped drum.
    parts.append(
        _build_cylinder_segment(
            name="PipeFlange_SideOutlet",
            p0=(0.045, 0.0, 0.098),
            p1=(0.175, 0.0, 0.098),
            r0=0.052,
            r1=0.056,
            n_seg=10,
            u_range=(0.56, 0.94),
            v_range=(0.60, 0.76),
            n_rings=2,
        )
    )

    # 3. Four flange bolts around base collar.
    for k in range(4):
        ang = math.radians(k * 90.0 + 45.0)
        bx, by = 0.108 * math.cos(ang), 0.108 * math.sin(ang)
        parts.append(
            _build_cylinder_segment(
                name=f"PipeFlange_Bolt_{k}",
                p0=(bx, by, 0.024),
                p1=(bx, by, 0.046),
                r0=0.012,
                r1=0.011,
                n_seg=6,
                u_range=(0.56, 0.94),
                v_range=(0.55, 0.65),
                n_rings=2,
            )
        )

    # 4. Weathered Red-Oxide Cast-Iron Shutoff Valve Handwheel + 3 Spokes (z = 0.248 m).
    parts.append(
        _loft_closed_torus(
            name="PipeValve_WheelRim",
            center=(0.0, 0.0, 0.248),
            axis_u=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            axis_v=np.array([0.0, 1.0, 0.0], dtype=np.float64),
            axis_n=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            major_r=0.102,
            minor_r=0.014,
            n_major=14,
            n_minor=6,
            u_range=(0.56, 0.94),
            v_range=(0.90, 0.97),  # Q-D top band: faded red-oxide marine valve paint!
        )
    )
    for sp in range(3):
        ang = math.radians(sp * 120.0)
        parts.append(
            _build_cylinder_segment(
                name=f"PipeValve_Spoke_{sp}",
                p0=(0.0, 0.0, 0.248),
                p1=(0.098 * math.cos(ang), 0.098 * math.sin(ang), 0.248),
                r0=0.010,
                r1=0.009,
                n_seg=6,
                u_range=(0.56, 0.94),
                v_range=(0.90, 0.97),
                n_rings=2,
            )
        )
    return parts


def _ground_parts_flush_z0(parts: list[MeshPart]) -> list[MeshPart]:
    """Shift a rigid group of parts vertically so its exact lowest vertex touches z = 0.000 m."""
    min_z = min(float(p.verts[:, 2].min()) for p in parts)
    return [_transform_part(p, np.eye(3, dtype=np.float64), (0.0, 0.0, -min_z)) for p in parts]


def build_bilge_drum_cluster_mesh() -> tuple[MeshPart, list[DockAssetQaMetrics]]:
    """Build complete watertight Corroded 55-Gal Drum Cluster + Mooring Bollard + Pipe Flange.

    Grounded strictly flush at z = 0.000 m (~1.55 m x 1.35 m footprint, ~0.92 m tall).
    """
    all_parts: list[MeshPart] = []

    # 1. Drum A: Upright dark-green hazard-chevron 55-gallon chemical barrel (rear-left).
    drum_a_local = _build_55gal_drum_local(
        "Drum_A_GreenUpright",
        u_range=(0.03, 0.47),
        v_range=(0.03, 0.47),
        dent_center_ang=None,
        dent_depth=0.0,
        open_large_bung=False,
    )
    rot_a = _rot_z(math.radians(-35.0))
    all_parts.extend([_transform_part(p, rot_a, (-0.34, 0.28, 0.0)) for p in drum_a_local])

    # 2. Drum B: Slightly dented & leaning ochre-amber chemical drum (rear-right, top ~0.92 m).
    drum_b_local = _build_55gal_drum_local(
        "Drum_B_OchreDented",
        u_range=(0.53, 0.97),
        v_range=(0.03, 0.47),
        dent_center_ang=math.radians(-65.0),
        dent_depth=0.036,
        open_large_bung=False,
    )
    rot_b = _rot_z(math.radians(22.0)) @ _rot_y(math.radians(3.4))
    drum_b_placed = _ground_parts_flush_z0([_transform_part(p, rot_b, (0.32, 0.26, 0.0)) for p in drum_b_local])
    all_parts.extend(drum_b_placed)

    # 3. Drum C: Tipped-over green/hazard drum centered before rotation so zero overlap with valve/bollard!
    drum_c_local = _build_55gal_drum_local(
        "Drum_C_TippedOpen",
        u_range=(0.03, 0.47),
        v_range=(0.03, 0.47),
        dent_center_ang=math.radians(15.0),
        dent_depth=0.022,
        open_large_bung=True,
    )
    drum_c_mid = [_transform_part(p, np.eye(3, dtype=np.float64), (0.0, 0.0, -0.4475)) for p in drum_c_local]
    rot_c = _rot_z(math.radians(-22.0)) @ _rot_y(math.radians(90.0)) @ _rot_z(math.radians(22.0))
    drum_c_placed = _ground_parts_flush_z0([_transform_part(p, rot_c, (-0.32, -0.28, 0.0)) for p in drum_c_mid])
    all_parts.extend(drum_c_placed)

    # 4. Heavy Cast-Iron Marine T-Horn Mooring Bollard (front-right, unobstructed).
    bollard_local = _build_mooring_bollard_local()
    rot_bol = _rot_z(math.radians(28.0))
    all_parts.extend([_transform_part(p, rot_bol, (0.56, -0.34, 0.0)) for p in bollard_local])

    # 5. Rusted Bolted Bilge Pipe Flange & Red-Oxide Shutoff Valve Collar (front-center, unobstructed!).
    valve_local = _build_rusted_pipe_flange_valve_local()
    rot_val = _rot_z(math.radians(-145.0))
    all_parts.extend([_transform_part(p, rot_val, (0.18, -0.66, 0.0)) for p in valve_local])

    # Center cluster cleanly around X=0, Y=0 while keeping exact z_min == 0.000 m.
    xs = np.concatenate([p.verts[:, 0] for p in all_parts])
    ys = np.concatenate([p.verts[:, 1] for p in all_parts])
    cx = 0.5 * (float(xs.min()) + float(xs.max()))
    cy = 0.5 * (float(ys.min()) + float(ys.max()))
    centered = [_transform_part(p, np.eye(3, dtype=np.float64), (-cx, -cy, 0.0)) for p in all_parts]
    grounded = _ground_parts_flush_z0(centered)

    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "BilgeDrumCluster_AAA"), sub_qa


# =============================================================================
# 6. Blender 5.2.4 LTS Scene Assembly, PBR Packing, GLB Export & 2x2 Sheet
# =============================================================================


def _create_blender_mesh_object(bpy_mod: Any, bmesh_mod: Any, part: MeshPart, material: Any) -> Any:
    """Instantiate a smooth-shaded, sharp-creased, face-weighted-normal Blender object."""
    mesh = bpy_mod.data.meshes.new(f"{part.name}_Mesh")
    bm = bmesh_mod.new()
    bm_verts = [bm.verts.new((float(v[0]), float(v[1]), float(v[2]))) for v in part.verts]
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    for f_idx, f_verts in enumerate(part.faces):
        bm_face = bm.faces.new([bm_verts[vi] for vi in f_verts])
        bm_face.smooth = True
        for loop, uv in zip(bm_face.loops, part.loop_uvs[f_idx]):
            loop[uv_layer].uv = (float(uv[0]), float(uv[1]))

    bm.edges.ensure_lookup_table()
    for edge in bm.edges:
        ekey = _edge_key(edge.verts[0].index, edge.verts[1].index)
        if ekey in part.sharp_edges:
            edge.smooth = False

    bmesh_mod.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy_mod.data.objects.new(part.name, mesh)
    obj.location = (0.0, 0.0, 0.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.scale = (1.0, 1.0, 1.0)
    bpy_mod.context.scene.collection.objects.link(obj)
    obj.data.materials.append(material)

    wn = obj.modifiers.new(name="WeightedNormal", type="WEIGHTED_NORMAL")
    if hasattr(wn, "keep_sharp"):
        wn.keep_sharp = True
    if hasattr(wn, "weight"):
        wn.weight = 50
    return obj


def _pack_pbr_material(
    bpy_mod: Any,
    mat_name: str,
    atlas: dict[str, np.ndarray],
    tmp_dir: pathlib.Path,
) -> Any:
    """Create a glTF 2.0 Principled BSDF material with packed 1024x1024 Albedo/ORM/Normal."""
    mat = bpy_mod.data.materials.new(mat_name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    def _load_and_pack(map_key: str, colorspace: str) -> Any:
        png_path = tmp_dir / f"{mat_name}_{map_key}.png"
        save_png_lossless(png_path, atlas[map_key])
        img = bpy_mod.data.images.load(str(png_path), check_existing=False)
        img.name = f"{mat_name}_{map_key}"
        img.colorspace_settings.name = colorspace
        img.pack()
        tex_node = nt.nodes.new("ShaderNodeTexImage")
        tex_node.image = img
        return tex_node

    t_alb = _load_and_pack("albedo", "sRGB")
    t_orm = _load_and_pack("orm", "Non-Color")
    t_nrm = _load_and_pack("normal", "Non-Color")

    nt.links.new(t_alb.outputs["Color"], bsdf.inputs["Base Color"])

    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(t_orm.outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
    nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])

    grp = bpy_mod.data.node_groups.get("glTF Material Output")
    if grp is None:
        grp = bpy_mod.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        grp.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    gltf_grp = nt.nodes.new("ShaderNodeGroup")
    gltf_grp.node_tree = grp
    nt.links.new(sep.outputs["Red"], gltf_grp.inputs["Occlusion"])

    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.space = "TANGENT"
    nmap.inputs["Strength"].default_value = 1.0
    nt.links.new(t_nrm.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def _export_single_glb(bpy_mod: Any, obj: Any, out_glb: pathlib.Path, jpeg_quality: int = 82) -> int:
    """Export one selected mesh object as a self-contained +Y-up GLB with JPEG@82 textures."""
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    if bpy_mod.context.mode != "OBJECT":
        bpy_mod.ops.object.mode_set(mode="OBJECT")
    bpy_mod.ops.object.select_all(action="DESELECT")
    obj.hide_viewport = False
    obj.hide_render = False
    obj.select_set(True)
    bpy_mod.context.view_layer.objects.active = obj

    export_kwargs: dict[str, Any] = {
        "filepath": str(out_glb),
        "export_format": "GLB",
        "use_selection": True,
        "export_apply": True,
        "export_yup": True,
        "export_texcoords": True,
        "export_normals": True,
        "export_tangents": True,
        "export_materials": "EXPORT",
        "export_image_format": "JPEG",
    }
    try:
        bpy_mod.ops.export_scene.gltf(export_image_quality=jpeg_quality, **export_kwargs)
    except TypeError:
        bpy_mod.ops.export_scene.gltf(**export_kwargs)
    return int(out_glb.stat().st_size)


def _load_rendered_png_topdown(bpy_mod: Any, path: pathlib.Path) -> np.ndarray:
    img = bpy_mod.data.images.load(str(path), check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy_mod.data.images.remove(img)
    return buf.reshape(h, w, 4)[::-1, :, :3].copy()


def _stamp_panel_label(tile: np.ndarray, label: str) -> np.ndarray:
    out = tile.copy()
    border = np.array([0.08, 0.09, 0.10], dtype=np.float32)
    out[:2, :, :] = border
    out[-2:, :, :] = border
    out[:, :2, :] = border
    out[:, -2:, :] = border

    scale = 3
    char_w = 4 * scale
    pad_x = 12
    pad_y = 12
    box_w = pad_x * 2 + len(label) * char_w
    box_h = pad_y + 5 * scale + 8
    out[8 : 8 + box_h, 8 : 8 + box_w] = out[8 : 8 + box_h, 8 : 8 + box_w] * 0.25 + np.array(
        [0.05, 0.055, 0.065], dtype=np.float32
    )
    fg = np.array([0.92, 0.90, 0.84], dtype=np.float32)
    for idx, ch in enumerate(label.upper()):
        glyph = FONT_5X3.get(ch, FONT_5X3[" "])
        ox = 8 + pad_x + idx * char_w
        oy = 8 + 9
        for r_i, bits in enumerate(glyph):
            for c_i, bit in enumerate(bits):
                if bit == "1":
                    out[
                        oy + r_i * scale : oy + (r_i + 1) * scale,
                        ox + c_i * scale : ox + (c_i + 1) * scale,
                    ] = fg
    return out


def _render_docks_preview_sheet(
    bpy_mod: Any,
    container_obj: Any,
    drums_obj: Any,
    out_png: pathlib.Path,
    tmp_dir: pathlib.Path,
) -> None:
    """Render 2x2 1600x1600 studio inspection sheet (strictly AFTER exporting GLBs!)."""
    from mathutils import Vector

    scene = bpy_mod.context.scene
    available_engines = {item.identifier for item in scene.render.bl_rna.properties["engine"].enum_items}
    for candidate in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"):
        if candidate in available_engines:
            scene.render.engine = candidate
            break

    if scene.render.engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT") and hasattr(scene, "eevee"):
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = 32
    elif scene.render.engine == "BLENDER_WORKBENCH":
        scene.display.shading.light = "STUDIO"
        scene.display.shading.color_type = "TEXTURE"

    scene.render.resolution_x = PANEL_SIZE
    scene.render.resolution_y = PANEL_SIZE
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        scene.view_settings.view_transform = "Standard"

    world = bpy_mod.data.worlds.new("_DocksStudioWorld")
    if world.node_tree is None:
        world.use_nodes = True
    bg_node = world.node_tree.nodes.get("Background")
    if bg_node is not None:
        bg_node.inputs["Color"].default_value = (0.19, 0.21, 0.23, 1.0)
        bg_node.inputs["Strength"].default_value = 0.72
    scene.world = world

    # Subtle neutral dark-slate matte ground plane at z = -0.002 m so grounding & shadows read cleanly.
    bpy_mod.ops.mesh.primitive_plane_add(size=24.0, location=(0.0, 0.0, -0.002))
    ground = bpy_mod.context.active_object
    ground.name = "_DocksStudioGround"
    gmat = bpy_mod.data.materials.new("_DocksStudioGroundMat")
    if gmat.node_tree is None:
        gmat.use_nodes = True
    gbsdf = gmat.node_tree.nodes.get("Principled BSDF")
    if gbsdf is not None:
        gbsdf.inputs["Base Color"].default_value = (0.14, 0.15, 0.165, 1.0)
        gbsdf.inputs["Roughness"].default_value = 0.85
    ground.data.materials.append(gmat)

    # Strong raking coastal studio directional + fill lights to highlight corrugations, ribs & rust relief.
    sun_data = bpy_mod.data.lights.new("_DocksSunKey", type="SUN")
    sun_data.energy = 3.0
    sun_data.color = (1.0, 0.96, 0.90)
    sun_obj = bpy_mod.data.objects.new("_DocksSunKey", sun_data)
    sun_obj.rotation_euler = (math.radians(52.0), math.radians(12.0), math.radians(-38.0))
    scene.collection.objects.link(sun_obj)

    fill_data = bpy_mod.data.lights.new("_DocksCoolFill", type="SUN")
    fill_data.energy = 2.0
    fill_data.color = (0.94, 0.96, 1.0)
    fill_obj = bpy_mod.data.objects.new("_DocksCoolFill", fill_data)
    fill_obj.rotation_euler = (math.radians(54.0), math.radians(-10.0), math.radians(148.0))
    scene.collection.objects.link(fill_obj)

    cam_data = bpy_mod.data.cameras.new("_DocksPreviewCam")
    cam_data.clip_start = 0.02
    cam_data.clip_end = 60.0
    cam_obj = bpy_mod.data.objects.new("_DocksPreviewCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    # 4 requested studio inspection views:
    #   1: Shipping Container side/front 3/4 (corrugation & front cargo doors on +Y)
    #   2: Shipping Container rear/roof 3/4 (corner castings & corrugated roof ribs)
    #   3: Bilge Drum Cluster front 3/4 (all 3 drums + bollard + pipe flange & red-oxide valve!)
    #   4: Bilge Drum Cluster close-up detail (ribs, rust scale, bung caps, open bung, valve & hazard stencil)
    panels_spec = (
        (container_obj, (6.2, 6.8, 3.0), (0.0, 0.1, 1.22), 45.0, "1 CONTAINER FRONT 3/4"),
        (container_obj, (-5.8, -6.4, 5.2), (0.0, -0.1, 1.32), 45.0, "2 CONTAINER REAR/ROOF"),
        (drums_obj, (1.42, -2.08, 1.16), (0.00, -0.02, 0.40), 48.0, "3 BILGE DRUMS 3/4"),
        (drums_obj, (0.58, -1.36, 0.96), (0.04, -0.12, 0.38), 52.0, "4 BILGE DRUMS DETAIL"),
    )

    tiles: list[np.ndarray] = []
    for idx, (active_obj, cpos, ctgt, lens, label) in enumerate(panels_spec):
        container_obj.hide_render = active_obj is not container_obj
        drums_obj.hide_render = active_obj is not drums_obj

        cam_data.lens = lens
        cam_obj.location = Vector(cpos)
        cam_obj.rotation_euler = (Vector(ctgt) - Vector(cpos)).to_track_quat("-Z", "Y").to_euler()
        tmp_panel = tmp_dir / f"docks_panel_{idx}.png"
        scene.render.filepath = str(tmp_panel)
        bpy_mod.ops.render.render(write_still=True)
        raw_tile = _load_rendered_png_topdown(bpy_mod, tmp_panel)
        tiles.append(_stamp_panel_label(raw_tile, label))

    sheet = np.vstack([np.hstack([tiles[0], tiles[1]]), np.hstack([tiles[2], tiles[3]])])
    save_png_lossless(out_png, sheet)


def _print_qa_report(metrics: DockAssetQaMetrics, glb_path: pathlib.Path | None, glb_bytes: int | None) -> None:
    size_str = f"{glb_bytes / 1024.0:.1f} KB" if glb_bytes is not None else "N/A (self-test)"
    path_str = str(glb_path) if glb_path is not None else "in-memory"
    print(
        f"[QA] {metrics.name}: tris={metrics.tri_count} verts={metrics.vert_count} "
        f"manifold={metrics.is_manifold} vol_m3={metrics.signed_volume_m3:.4f} "
        f"bounds_min={metrics.bounds_min} bounds_max={metrics.bounds_max} "
        f"size_xyz={metrics.size_xyz} glb_size={size_str} path={path_str}",
        flush=True,
    )


def run_in_blender(out_dir: pathlib.Path) -> int:
    """Build both Phase 3 dock props, export packed GLBs, and render 2x2 studio sheet."""
    import bmesh
    import bpy

    t0 = time.time()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)

    container_part, _ = build_shipping_container_mesh()
    drums_part, _ = build_bilge_drum_cluster_mesh()

    container_qa = verify_mesh_part(container_part)
    drums_qa = verify_mesh_part(drums_part)

    container_atlas = synthesize_container_pbr_atlas(size=TEXTURE_SIZE, seed=907)
    drums_atlas = synthesize_drum_cluster_pbr_atlas(size=TEXTURE_SIZE, seed=1031)

    with tempfile.TemporaryDirectory(prefix="frontier_docks_") as tmp_str:
        tmp_dir = pathlib.Path(tmp_str)
        container_mat = _pack_pbr_material(bpy, "Mat_ShippingContainer_AAA", container_atlas, tmp_dir)
        drums_mat = _pack_pbr_material(bpy, "Mat_BilgeDrumCluster_AAA", drums_atlas, tmp_dir)

        container_obj = _create_blender_mesh_object(bpy, bmesh, container_part, container_mat)
        drums_obj = _create_blender_mesh_object(bpy, bmesh, drums_part, drums_mat)

        # Export GLBs cleanly BEFORE creating preview ground, lights, or camera!
        container_glb = out_dir / "shipping_container.glb"
        drums_glb = out_dir / "bilge_drum_cluster.glb"
        container_bytes = _export_single_glb(bpy, container_obj, container_glb, jpeg_quality=82)
        drums_bytes = _export_single_glb(bpy, drums_obj, drums_glb, jpeg_quality=82)

        preview_png = out_dir / "docks_assets_preview.png"
        _render_docks_preview_sheet(bpy, container_obj, drums_obj, preview_png, tmp_dir)

    _print_qa_report(container_qa, container_glb, container_bytes)
    _print_qa_report(drums_qa, drums_glb, drums_bytes)
    print(
        f"[QA] docks_assets_preview.png: {PANEL_SIZE * 2}x{PANEL_SIZE * 2} "
        f"size={preview_png.stat().st_size / 1024.0:.1f} KB path={preview_png} "
        f"elapsed={time.time() - t0:.2f}s",
        flush=True,
    )
    return 0


def run_self_test() -> int:
    """Pure-CPU geometry, bounds, manifoldness, triangle-budget, and PBR atlas verification."""
    t0 = time.time()
    container_part, c_subs = build_shipping_container_mesh()
    drums_part, d_subs = build_bilge_drum_cluster_mesh()

    c_qa = verify_mesh_part(container_part)
    d_qa = verify_mesh_part(drums_part)

    # 1. Shipping Container exact ISO assertions.
    if not (2400 <= c_qa.tri_count <= 3600):
        raise AssertionError(f"ShippingContainer tri_count {c_qa.tri_count} outside [2400, 3600]")
    if not c_qa.is_manifold:
        raise AssertionError("ShippingContainer is not manifold")
    if abs(c_qa.bounds_min[0] - (-1.220)) > 0.002 or abs(c_qa.bounds_max[0] - 1.220) > 0.002:
        raise AssertionError(f"ShippingContainer X bounds {c_qa.bounds_min[0]}..{c_qa.bounds_max[0]} != +/-1.22")
    if abs(c_qa.bounds_min[1] - (-3.030)) > 0.002 or abs(c_qa.bounds_max[1] - 3.030) > 0.002:
        raise AssertionError(f"ShippingContainer Y bounds {c_qa.bounds_min[1]}..{c_qa.bounds_max[1]} != +/-3.03")
    if abs(c_qa.bounds_min[2] - 0.000) > 0.001 or abs(c_qa.bounds_max[2] - 2.590) > 0.002:
        raise AssertionError(f"ShippingContainer Z bounds {c_qa.bounds_min[2]}..{c_qa.bounds_max[2]} != 0.00..2.59")

    # 2. Bilge Drum Cluster grounding & footprint assertions.
    if not (1800 <= d_qa.tri_count <= 2800):
        raise AssertionError(f"BilgeDrumCluster tri_count {d_qa.tri_count} outside [1800, 2800]")
    if not d_qa.is_manifold:
        raise AssertionError("BilgeDrumCluster is not manifold")
    if abs(d_qa.bounds_min[2] - 0.000) > 0.001:
        raise AssertionError(f"BilgeDrumCluster not grounded at z=0: min_z={d_qa.bounds_min[2]}")
    if not (0.86 <= d_qa.bounds_max[2] <= 0.96):
        raise AssertionError(f"BilgeDrumCluster height {d_qa.bounds_max[2]} outside [0.86, 0.96]")
    if not (1.25 <= d_qa.size_xyz[0] <= 1.75) or not (1.10 <= d_qa.size_xyz[1] <= 1.55):
        raise AssertionError(f"BilgeDrumCluster footprint {d_qa.size_xyz} outside expected range")

    # 3. Validate both 1024x1024 PBR texture atlases (plus neutral albedo check for container tinting).
    c_atlas = synthesize_container_pbr_atlas(TEXTURE_SIZE, 907)
    d_atlas = synthesize_drum_cluster_pbr_atlas(TEXTURE_SIZE, 1031)
    for label, atlas in (("container", c_atlas), ("drums", d_atlas)):
        for k in ("albedo", "orm", "normal"):
            arr = atlas[k]
            if arr.shape != (TEXTURE_SIZE, TEXTURE_SIZE, 3) or not np.all(np.isfinite(arr)):
                raise AssertionError(f"Invalid {label} map '{k}': shape={arr.shape}")
            if float(arr.min()) < 0.0 or float(arr.max()) > 1.0:
                raise AssertionError(f"Out-of-range values in {label} map '{k}'")
        nrm_len = np.linalg.norm(atlas["normal"] * 2.0 - 1.0, axis=2)
        if float(nrm_len.min()) < 0.95 or float(nrm_len.max()) > 1.05:
            raise AssertionError(f"Non-unit normal map in {label}: {nrm_len.min()}..{nrm_len.max()}")

    # Check container sidewall quadrant (bottom-left) is bright neutral light-grey for Three.js tinting!
    qa_wall = c_atlas["albedo"][TEXTURE_SIZE // 2 :, : TEXTURE_SIZE // 2]
    wall_rgb_mean = qa_wall.mean(axis=(0, 1))
    if float(wall_rgb_mean.mean()) < 0.65:
        raise AssertionError(f"Container sidewall albedo too dark for tinting: mean RGB={wall_rgb_mean}")

    _print_qa_report(c_qa, None, None)
    print(f"  - container sub-parts={len(c_subs)} (all manifold), sidewall_albedo_rgb={np.round(wall_rgb_mean, 3).tolist()}")
    _print_qa_report(d_qa, None, None)
    print(f"  - drums cluster sub-parts={len(d_subs)} (all manifold)")
    print(f"[SELF-TEST] PASS: both Phase 3 dock assets & 1024x1024 PBR atlases verified in {time.time() - t0:.2f}s", flush=True)
    return 0


def _extract_cli_argv(raw_argv: list[str] | None = None) -> list[str]:
    argv = sys.argv[1:] if raw_argv is None else list(raw_argv)
    if "--" in argv:
        return argv[argv.index("--") + 1 :]
    return argv


def parse_args(raw_argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build Overgrown Frontier Phase 3 Flooded Industrial Docks GLBs and preview sheet."
    )
    parser.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent,
        help="Output directory for shipping_container.glb, bilge_drum_cluster.glb, and docks_assets_preview.png.",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run pure-CPU geometry, manifold, bounds, and texture verification without Blender.",
    )
    return parser.parse_args(_extract_cli_argv(raw_argv))


def main(raw_argv: list[str] | None = None) -> int:
    args = parse_args(raw_argv)
    if args.self_test:
        return run_self_test()
    try:
        import bpy as _bpy  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Run inside Blender 5.2.4 LTS (`blender -b --factory-startup --python-exit-code 1 -P ... -- --out-dir <dir>`), "
            "or pass `--self-test` for pure-CPU verification."
        ) from exc
    return run_in_blender(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
