"""AAA PBR Phase 2 Survival Weapons & Tools Builder for Overgrown Frontier (Blender 5.2.4 LTS).

Self-contained headless Blender asset-authoring script that procedurally builds
three hero game-ready PBR GLBs plus a 2x2 studio verification sheet:
  1. repair_hammer.glb          (Forged Carbon-Steel Framing/Repair Hammer, ~0.42 m)
  2. compound_bow.glb           (Tactical Survival Compound Bow, 0.96 m)
  3. arrow.glb                  (Carbon-Fiber Broadhead Hunting Arrow, 0.78 m)
  4. phase2_weapons_preview.png (2x2 profile & 3/4 hero inspection sheet, 1600x1600)

Canonical Coordinate & Scale Contract (CRITICAL):
  Blender uses +Z up and exports glTF with export_yup=True, mapping:
      (x, y, z)_Blender -> (x, z, -y)_glTF
  1. repair_hammer.glb:
     - Origin (0, 0, 0) at wrapped dark leather grip center (z = -0.10..+0.08 m).
     - +Z_Blender -> +Y_glTF along oval hickory handle (z = -0.13..+0.29 m).
     - +Y_Blender -> -Z_glTF: waffle-patterned steel striking bell (+0.085 m).
     - -Y_Blender -> +Z_glTF: curved split rip-claw (-0.095 m).
  2. compound_bow.glb:
     - Origin (0, 0, 0) at ergonomic riser grip (left-hand hold).
     - +Z_Blender -> +Y_glTF: vertical bow axis (z = -0.48..+0.48 m, 0.96 m tall).
     - +Y_Blender -> -Z_glTF: front of bow (riser arrow shelf, 3-pin sight, stabilizer).
     - -Y_Blender -> +Z_glTF: taut vertical bowstring at y = -0.170 m.
  3. arrow.glb:
     - Origin (0, 0, 0) at mid-shaft balance point.
     - +Y_Blender -> -Z_glTF: arrow flight direction (nock -0.39 m -> broadhead tip +0.39 m).

Usage (Blender 5.2.4 LTS headless):
  C:\\GameDev\\apps\\blender\\blender.exe -b --factory-startup ^
      -P C:\\GameDev\\assets\\library\\frontier_tools\\build_phase2_weapons_aaa.py ^
      -- --out-dir C:\\GameDev\\assets\\library\\frontier_tools

Pure-CPU verification (no Blender or GPU required):
  python build_phase2_weapons_aaa.py --self-test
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
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "K": ("101", "110", "100", "110", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("111", "101", "101", "101", "101"),
    "O": ("111", "101", "101", "101", "111"),
    "P": ("111", "101", "111", "100", "100"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("111", "100", "111", "001", "111"),
    "T": ("111", "010", "010", "010", "010"),
    "W": ("101", "101", "111", "111", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "+": ("000", "010", "111", "010", "000"),
    "-": ("000", "000", "111", "000", "000"),
    "/": ("001", "001", "010", "100", "100"),
    " ": ("000", "000", "000", "000", "000"),
}


@dataclass(frozen=True)
class MeshPart:
    """Watertight indexed mesh sub-part with per-loop UVs, sharp creases, and material slot."""

    name: str
    verts: np.ndarray  # (V, 3) float64 in Blender coordinates
    faces: list[tuple[int, ...]]
    loop_uvs: list[list[tuple[float, float]]]
    sharp_edges: set[tuple[int, int]]
    face_mats: list[int]  # material slot index per face (0 = primary PBR atlas)


@dataclass(frozen=True)
class AssetQaMetrics:
    """Quantitative QA metrics reported for each exported asset."""

    name: str
    vert_count: int
    face_count: int
    tri_count: int
    bounds_min: tuple[float, float, float]
    bounds_max: tuple[float, float, float]
    forward_plus_y: float
    forward_gltf_neg_z: float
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


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    denom = edge1 - edge0
    if abs(denom) < 1e-8:
        return (x >= edge0).astype(np.float32)
    t = np.clip((x - edge0) / denom, 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _smoothstep_scalar(edge0: float, edge1: float, x: float) -> float:
    denom = edge1 - edge0
    if abs(denom) < 1e-9:
        return 1.0 if x >= edge0 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / denom))
    return t * t * (3.0 - 2.0 * t)


def _pchip_eval(xs: list[float], ys: list[float], x: float) -> float:
    """Monotonic cubic Hermite (Fritsch-Carlson) interpolation with zero overshoot."""
    n = len(xs)
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]

    hs = [xs[i + 1] - xs[i] for i in range(n - 1)]
    deltas = [(ys[i + 1] - ys[i]) / hs[i] for i in range(n - 1)]
    m = [0.0] * n
    for i in range(1, n - 1):
        if deltas[i - 1] * deltas[i] > 0.0:
            w1 = 2.0 * hs[i] + hs[i - 1]
            w2 = hs[i] + 2.0 * hs[i - 1]
            m[i] = (w1 + w2) / (w1 / deltas[i - 1] + w2 / deltas[i])
    m[0] = deltas[0]
    m[-1] = deltas[-1]

    idx = 0
    for i in range(n - 1):
        if xs[i] <= x <= xs[i + 1]:
            idx = i
            break

    h = hs[idx]
    t = (x - xs[idx]) / h
    t2 = t * t
    t3 = t2 * t
    h00 = 2.0 * t3 - 3.0 * t2 + 1.0
    h10 = t3 - 2.0 * t2 + t
    h01 = -2.0 * t3 + 3.0 * t2
    h11 = t3 - t2
    return h00 * ys[idx] + h10 * h * m[idx] + h01 * ys[idx + 1] + h11 * h * m[idx + 1]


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
    # Pick fallback hint if parallel.
    if abs(float(np.dot(t_vec, up_hint))) > 0.96:
        hint = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        if abs(float(np.dot(t_vec, hint))) > 0.96:
            hint = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    else:
        hint = up_hint
    u_vec = _normalize(np.cross(hint, t_vec))
    v_vec = _normalize(np.cross(t_vec, u_vec))
    return u_vec, v_vec, t_vec


# =============================================================================
# 2. Procedural Pure-NumPy PBR Texture Synthesis (3 Dedicated Atlases)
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
        ru = min(ru * 2, 512)
        rv = min(rv * 2, 512)
    return (acc / max(norm, 1e-6)).astype(np.float32)


def _voronoi_cells(u: np.ndarray, v: np.ndarray, cells_u: int, cells_v: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    jx = rng.uniform(0.15, 0.85, size=(cells_v, cells_u)).astype(np.float32)
    jy = rng.uniform(0.15, 0.85, size=(cells_v, cells_u)).astype(np.float32)
    gx = np.mod(u, 1.0) * float(cells_u)
    gy = np.mod(v, 1.0) * float(cells_v)
    ix = np.floor(gx).astype(np.int32)
    iy = np.floor(gy).astype(np.int32)
    fx = gx - ix
    fy = gy - iy
    f1 = np.full_like(u, 10.0, dtype=np.float32)
    f2 = np.full_like(u, 10.0, dtype=np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            nx = (ix + dx) % cells_u
            ny = (iy + dy) % cells_v
            px = float(dx) + jx[ny, nx] - fx
            py = float(dy) + jy[ny, nx] - fy
            d = np.sqrt(px * px + py * py)
            closer = d < f1
            f2 = np.where(closer, f1, np.minimum(f2, d))
            f1 = np.where(closer, d, f1)
    h = np.clip(f1 / 0.72, 0.0, 1.0) ** 1.5
    ridge = 1.0 - _smoothstep(0.02, 0.14, f2 - f1)
    return h.astype(np.float32), ridge.astype(np.float32)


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


def _quadrant_grid(half: int) -> tuple[np.ndarray, np.ndarray]:
    lu_1d = (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    lv_1d = 1.0 - (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    return np.meshgrid(lu_1d, lv_1d)


def synthesize_hammer_pbr_atlas(size: int = 1024, seed: int = 521) -> dict[str, np.ndarray]:
    """Synthesize 1024x1024 Albedo/ORM/Normal atlas for Repair Hammer.

    Quadrants:
      - Bottom-Left  (u<0.5, v<0.5): Seasoned American Hickory + dark eye wedge
      - Bottom-Right (u>=0.5, v<0.5): Worn Stitched Dark Leather Grip
      - Top-Left     (u<0.5, v>=0.5): Precision Drop-Forged Carbon Steel (body/collar/neck)
      - Top-Right    (u>=0.5, v>=0.5): Brushed/Polished Steel (lv<0.56) + Diamond Waffle Face (lv>=0.56)
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # --- Q-A: Hickory Handle + Eye Wedge ---
    warp_u = _fbm_2d(lu, lv, 6, 4, 4, seed + 11)
    warp_v = _fbm_2d(lu, lv, 4, 3, 3, seed + 23)
    fiber = _fbm_2d(lu, lv, 56, 8, 3, seed + 37)
    ring_coord = (lu * 7.2 + 1.25 * warp_u) + 0.28 * np.sin((lv + 0.35 * warp_v) * math.pi * 2.2)
    latewood = ((0.5 + 0.5 * np.sin(ring_coord * math.pi * 2.0)) ** 2.3).astype(np.float32)
    c_early = np.array([0.54, 0.365, 0.210], dtype=np.float32)
    c_late = np.array([0.255, 0.152, 0.082], dtype=np.float32)
    wood_col = c_early[None, None, :] * (1.0 - latewood[:, :, None]) + c_late[None, None, :] * latewood[:, :, None]
    wood_col *= (0.88 + 0.20 * fiber[:, :, None])
    oil_wear = np.exp(-(((lv - 0.32) / 0.20) ** 2)).astype(np.float32)
    wood_col *= (1.0 - 0.14 * oil_wear[:, :, None])

    wood_h = (0.38 * (1.0 - latewood) + 0.40 * fiber).astype(np.float32)
    wood_ao = np.clip(0.88 + 0.12 * (1.0 - latewood), 0.62, 1.0)
    wood_rough = np.clip(0.52 + 0.10 * latewood - 0.10 * oil_wear, 0.36, 0.72)

    wedge_m = _smoothstep(0.835, 0.855, lv)
    end_g = _fbm_2d(lu, lv, 24, 24, 3, seed + 53)
    wedge_col = np.array([0.14, 0.086, 0.052], dtype=np.float32)[None, None, :] * (0.75 + 0.45 * end_g[:, :, None])
    wood_col = wood_col * (1.0 - wedge_m[:, :, None]) + wedge_col * wedge_m[:, :, None]
    wood_h = wood_h * (1.0 - wedge_m) + (0.52 * end_g) * wedge_m
    wood_rough = wood_rough * (1.0 - wedge_m) + (0.68 + 0.10 * (1.0 - end_g)) * wedge_m

    albedo[half:, :half] = np.clip(wood_col, 0.02, 0.96)
    orm[half:, :half] = np.dstack([wood_ao, wood_rough, np.zeros_like(wood_ao)])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(wood_h, strength=3.6)

    # --- Q-B: Worn Stitched Dark Leather Grip ---
    pebble, p_ridge = _voronoi_cells(lu, lv, 40, 40, seed + 71)
    hide_m = _fbm_2d(lu, lv, 8, 8, 3, seed + 83)
    wrap_phase = np.mod((lv - 0.06) / 0.88 * 6.5, 1.0)
    seam = np.clip(
        np.exp(-((wrap_phase / 0.058) ** 2)) + np.exp(-(((1.0 - wrap_phase) / 0.048) ** 2)), 0.0, 1.0
    ).astype(np.float32)
    edge_rub = np.exp(-(((wrap_phase - 0.16) / 0.11) ** 2)).astype(np.float32)
    stitch = np.clip(
        np.exp(-(((wrap_phase - 0.11) / 0.020) ** 2)) * _smoothstep(0.35, 0.58, np.sin(lu * math.pi * 56.0) * 0.5 + 0.5),
        0.0,
        1.0,
    ).astype(np.float32)

    c_ld = np.array([0.115, 0.070, 0.046], dtype=np.float32)
    c_lw = np.array([0.240, 0.148, 0.095], dtype=np.float32)
    c_th = np.array([0.48, 0.39, 0.27], dtype=np.float32)
    ww = np.clip(0.34 * hide_m + 0.40 * edge_rub + 0.18 * (1.0 - pebble), 0.0, 1.0)
    l_col = c_ld[None, None, :] * (1.0 - ww[:, :, None]) + c_lw[None, None, :] * ww[:, :, None]
    l_col *= (1.0 - 0.50 * seam[:, :, None] - 0.12 * p_ridge[:, :, None])
    l_col = l_col * (1.0 - stitch[:, :, None]) + c_th[None, None, :] * stitch[:, :, None]

    l_h = (0.48 * (1.0 - 0.65 * seam) + 0.18 * (1.0 - pebble) + 0.26 * stitch).astype(np.float32)
    l_ao = np.clip(0.92 - 0.45 * seam - 0.12 * p_ridge + 0.06 * stitch, 0.34, 1.0)
    l_rough = np.clip(0.64 - 0.16 * edge_rub + 0.14 * seam + 0.12 * stitch, 0.38, 0.85)

    albedo[half:, half:] = np.clip(l_col, 0.02, 0.92)
    orm[half:, half:] = np.dstack([l_ao, l_rough, np.zeros_like(l_ao)])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(l_h, strength=4.8)

    # --- Q-C: Drop-Forged Shot-Blasted Carbon Steel ---
    micro_pit = _fbm_2d(lu, lv, 36, 36, 4, seed + 101)
    macro_m = _fbm_2d(lu, lv, 8, 8, 3, seed + 113)
    brush_c = _fbm_2d(lu, lv, 64, 10, 3, seed + 127)
    oxide_c = _smoothstep(0.62, 0.86, _fbm_2d(lu, lv, 10, 10, 3, seed + 139))

    c_dark_steel = np.array([0.165, 0.175, 0.190], dtype=np.float32)
    c_mid_steel = np.array([0.335, 0.352, 0.375], dtype=np.float32)
    c_rust = np.array([0.215, 0.142, 0.098], dtype=np.float32)
    wear_s = np.clip(0.45 * macro_m + 0.35 * brush_c + 0.20 * micro_pit, 0.0, 1.0)
    st_col = c_dark_steel[None, None, :] * (1.0 - wear_s[:, :, None]) + c_mid_steel[None, None, :] * wear_s[:, :, None]
    st_col = st_col * (1.0 - 0.28 * oxide_c[:, :, None]) + c_rust[None, None, :] * (0.28 * oxide_c[:, :, None])
    st_h = (0.45 * micro_pit + 0.25 * brush_c + 0.20 * macro_m).astype(np.float32)
    st_ao = np.clip(0.80 + 0.20 * micro_pit, 0.55, 1.0)
    st_rough = np.clip(0.54 - 0.16 * wear_s + 0.14 * oxide_c, 0.30, 0.74)
    st_metal = np.clip(0.88 + 0.08 * wear_s - 0.20 * oxide_c, 0.65, 0.96)

    albedo[:half, :half] = np.clip(st_col, 0.03, 0.96)
    orm[:half, :half] = np.dstack([st_ao, st_rough, st_metal])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(st_h, strength=2.6)

    # --- Q-D: Turned Brushed Bell/Claw (lv < 0.56) + Milled Diamond Waffle Striking Face (lv >= 0.56) ---
    turn_brush = _fbm_2d(lu, lv, 12, 96, 3, seed + 163)
    polish_grad = _smoothstep(0.08, 0.44, lv)
    c_neck = np.array([0.24, 0.255, 0.275], dtype=np.float32)
    c_bright = np.array([0.74, 0.765, 0.80], dtype=np.float32)
    bell_col = c_neck[None, None, :] * (1.0 - polish_grad[:, :, None]) + c_bright[None, None, :] * polish_grad[
        :, :, None
    ]
    bell_col *= (0.90 + 0.18 * turn_brush[:, :, None])
    bell_h = (0.50 + 0.14 * (turn_brush - 0.5)).astype(np.float32)
    bell_ao = np.full_like(lu, 0.92, dtype=np.float32)
    bell_rough = np.clip(0.46 - 0.24 * polish_grad + 0.08 * (1.0 - turn_brush), 0.18, 0.56)
    bell_metal = np.clip(0.90 + 0.07 * polish_grad, 0.85, 0.98)

    # Waffle milled diamond grid on lv >= 0.56 (mapped onto striking face cap at y = +0.085 m).
    waffle_m = _smoothstep(0.555, 0.575, lv)
    # 45-deg rotated sharp diamond pyramid grid (10x10 teeth across striking face).
    wu = (lu - 0.5) * 1.4142
    wv = (lv - 0.78) * 1.4142 * 2.2
    g1 = np.abs(np.mod((wu + wv) * 10.5, 1.0) - 0.5) * 2.0  # 0 at valley, 1 at crest
    g2 = np.abs(np.mod((wu - wv) * 10.5, 1.0) - 0.5) * 2.0
    tooth = np.minimum(g1, g2)
    tooth_h = np.clip(tooth * 1.15, 0.0, 1.0) ** 0.75
    scuff = _fbm_2d(lu, lv, 18, 18, 3, seed + 193)

    c_w_valley = np.array([0.14, 0.145, 0.155], dtype=np.float32)
    c_w_crest = np.array([0.78, 0.80, 0.83], dtype=np.float32)
    waffle_col = c_w_valley[None, None, :] * (1.0 - tooth_h[:, :, None]) + c_w_crest[None, None, :] * tooth_h[
        :, :, None
    ]
    waffle_col *= (0.88 + 0.22 * scuff[:, :, None])
    waffle_ao = np.clip(0.42 + 0.58 * tooth_h, 0.36, 1.0)
    waffle_rough = np.clip(0.58 - 0.34 * tooth_h + 0.08 * scuff, 0.20, 0.68)
    waffle_metal = np.clip(0.84 + 0.13 * tooth_h, 0.80, 0.98)

    qd_col = bell_col * (1.0 - waffle_m[:, :, None]) + waffle_col * waffle_m[:, :, None]
    qd_h = bell_h * (1.0 - waffle_m) + (0.20 + 0.78 * tooth_h) * waffle_m
    qd_ao = bell_ao * (1.0 - waffle_m) + waffle_ao * waffle_m
    qd_rough = bell_rough * (1.0 - waffle_m) + waffle_rough * waffle_m
    qd_metal = bell_metal * (1.0 - waffle_m) + waffle_metal * waffle_m

    albedo[:half, half:] = np.clip(qd_col, 0.03, 0.96)
    orm[:half, half:] = np.dstack([qd_ao, qd_rough, qd_metal])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(qd_h, strength=5.2)

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_bow_pbr_atlas(size: int = 1024, seed: int = 617) -> dict[str, np.ndarray]:
    """Synthesize 1024x1024 Albedo/ORM/Normal atlas for Tactical Compound Bow.

    Quadrants:
      - Bottom-Left  (u<0.5, v<0.5): Matte Dark-Anodized CNC Machined Aluminum (riser/sight/pockets)
      - Bottom-Right (u>=0.5, v<0.5): Tactical Knurled Rubber / Leather Palm Grip
      - Top-Left     (u<0.5, v>=0.5): Woven Carbon/Composite Limbs (lv<0.78) & Braided Bowstring (lv>=0.78)
      - Top-Right    (u>=0.5, v>=0.5): Brushed CNC Machined Aluminum Eccentric Cams & Axles
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # --- Q-A: Matte Dark-Anodized CNC Aluminum ---
    bead = _fbm_2d(lu, lv, 48, 48, 3, seed + 13)
    cnc_lines = _fbm_2d(lu, lv, 10, 72, 2, seed + 29)
    wear_m = _smoothstep(0.62, 0.88, _fbm_2d(lu, lv, 8, 8, 3, seed + 41))
    c_anod = np.array([0.105, 0.115, 0.112], dtype=np.float32)  # dark tactical olive-charcoal anodizing
    c_scuff = np.array([0.28, 0.30, 0.31], dtype=np.float32)
    al_col = c_anod[None, None, :] * (0.86 + 0.24 * bead[:, :, None])
    al_col = al_col * (1.0 - 0.30 * wear_m[:, :, None]) + c_scuff[None, None, :] * (0.30 * wear_m[:, :, None])
    al_h = (0.45 * bead + 0.20 * cnc_lines).astype(np.float32)
    al_ao = np.clip(0.86 + 0.14 * bead, 0.65, 1.0)
    al_rough = np.clip(0.46 - 0.14 * wear_m + 0.08 * (1.0 - bead), 0.26, 0.60)
    al_metal = np.clip(0.82 + 0.12 * wear_m, 0.78, 0.95)

    albedo[half:, :half] = np.clip(al_col, 0.02, 0.94)
    orm[half:, :half] = np.dstack([al_ao, al_rough, al_metal])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(al_h, strength=1.8)

    # --- Q-B: Tactical Diamond-Knurled Rubber / Leather Palm Grip ---
    knurl_1 = np.abs(np.mod((lu + lv) * 22.0, 1.0) - 0.5) * 2.0
    knurl_2 = np.abs(np.mod((lu - lv) * 22.0, 1.0) - 0.5) * 2.0
    knurl = np.clip(np.minimum(knurl_1, knurl_2) * 1.2, 0.0, 1.0) ** 0.75
    grip_var = _fbm_2d(lu, lv, 12, 12, 3, seed + 61)
    strap_groove = np.exp(-(((np.mod(lv * 5.0, 1.0) - 0.06) / 0.035) ** 2)).astype(np.float32)

    c_rub_lo = np.array([0.075, 0.062, 0.055], dtype=np.float32)
    c_rub_hi = np.array([0.165, 0.135, 0.115], dtype=np.float32)
    g_col = c_rub_lo[None, None, :] * (1.0 - knurl[:, :, None]) + c_rub_hi[None, None, :] * knurl[:, :, None]
    g_col *= (0.86 + 0.26 * grip_var[:, :, None]) * (1.0 - 0.42 * strap_groove[:, :, None])
    g_h = (0.55 * knurl + 0.15 * grip_var - 0.35 * strap_groove).astype(np.float32)
    g_ao = np.clip(0.58 + 0.40 * knurl - 0.26 * strap_groove, 0.32, 1.0)
    g_rough = np.clip(0.76 - 0.20 * knurl + 0.10 * strap_groove, 0.44, 0.88)

    albedo[half:, half:] = np.clip(g_col, 0.02, 0.88)
    orm[half:, half:] = np.dstack([g_ao, g_rough, np.zeros_like(g_ao)])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(g_h, strength=4.2)

    # --- Q-C: Woven Carbon-Fiberglass Split Limbs (lv<0.78) + Braided Dyneema Bowstring (lv>=0.78) ---
    # 2x2 diagonal carbon twill weave
    cell_u = np.floor(lu * 36.0).astype(np.int32)
    cell_v = np.floor(lv * 36.0).astype(np.int32)
    twill = (((cell_u + cell_v) % 4) < 2).astype(np.float32)
    local_u = np.mod(lu * 36.0, 1.0)
    local_v = np.mod(lv * 36.0, 1.0)
    strand_h = np.where(twill > 0.5, np.sin(local_u * math.pi), np.sin(local_v * math.pi)).astype(np.float32)
    carbon_macro = _fbm_2d(lu, lv, 10, 6, 3, seed + 89)

    c_carb_a = np.array([0.075, 0.082, 0.088], dtype=np.float32)
    c_carb_b = np.array([0.165, 0.175, 0.185], dtype=np.float32)
    limb_col = c_carb_a[None, None, :] * (1.0 - twill[:, :, None]) + c_carb_b[None, None, :] * twill[:, :, None]
    limb_col *= (0.85 + 0.26 * strand_h[:, :, None]) * (0.90 + 0.18 * carbon_macro[:, :, None])
    # Subtle weathered forest-olive accent stripe across mid-limb.
    stripe = np.exp(-(((lv - 0.36) / 0.045) ** 2)).astype(np.float32)
    limb_col = limb_col * (1.0 - 0.55 * stripe[:, :, None]) + np.array([0.22, 0.26, 0.16], dtype=np.float32)[
        None, None, :
    ] * (0.55 * stripe[:, :, None])

    limb_h = (0.35 * twill + 0.45 * strand_h).astype(np.float32)
    limb_ao = np.clip(0.78 + 0.22 * strand_h, 0.55, 1.0)
    limb_rough = np.clip(0.42 - 0.12 * strand_h + 0.12 * stripe, 0.24, 0.62)
    limb_metal = np.full_like(lu, 0.22, dtype=np.float32)

    # Braided dark dyneema bowstring & center serving band on lv >= 0.78.
    str_m = _smoothstep(0.77, 0.79, lv)
    braid = 0.5 + 0.5 * np.sin((lu * 18.0 + lv * 52.0) * math.pi)
    c_str = np.array([0.10, 0.105, 0.11], dtype=np.float32)[None, None, :] * (0.72 + 0.45 * braid[:, :, None])
    # Brass nock-point band around lv ~ 0.93.
    brass_m = _smoothstep(0.91, 0.93, lv)
    c_brass = np.array([0.76, 0.58, 0.22], dtype=np.float32)
    str_col = c_str * (1.0 - brass_m[:, :, None]) + c_brass[None, None, :] * brass_m[:, :, None]

    qc_col = limb_col * (1.0 - str_m[:, :, None]) + str_col * str_m[:, :, None]
    qc_h = limb_h * (1.0 - str_m) + (0.55 * braid) * str_m
    qc_ao = limb_ao * (1.0 - str_m) + (0.72 + 0.25 * braid) * str_m
    qc_rough = limb_rough * (1.0 - str_m) + (0.68 * (1.0 - brass_m) + 0.26 * brass_m) * str_m
    qc_metal = limb_metal * (1.0 - str_m) + (0.05 * (1.0 - brass_m) + 0.94 * brass_m) * str_m

    albedo[:half, :half] = np.clip(qc_col, 0.02, 0.95)
    orm[:half, :half] = np.dstack([qc_ao, qc_rough, qc_metal])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(qc_h, strength=3.0)

    # --- Q-D: Machined Brushed CNC Aluminum Cams & Stainless Axles ---
    brush_cam = _fbm_2d(lu, lv, 12, 84, 3, seed + 131)
    mill_rings = 0.5 + 0.5 * np.sin(lv * math.pi * 42.0)
    cam_t = _smoothstep(0.18, 0.72, lv)
    c_cam_dark = np.array([0.22, 0.24, 0.26], dtype=np.float32)
    c_cam_bright = np.array([0.66, 0.69, 0.73], dtype=np.float32)
    cam_col = c_cam_dark[None, None, :] * (1.0 - cam_t[:, :, None]) + c_cam_bright[None, None, :] * cam_t[:, :, None]
    cam_col *= (0.88 + 0.16 * brush_cam[:, :, None] + 0.06 * mill_rings[:, :, None])
    cam_h = (0.45 * brush_cam + 0.20 * mill_rings).astype(np.float32)
    cam_ao = np.clip(0.84 + 0.16 * brush_cam, 0.62, 1.0)
    cam_rough = np.clip(0.36 - 0.12 * cam_t + 0.08 * (1.0 - brush_cam), 0.18, 0.48)
    cam_metal = np.clip(0.90 + 0.06 * cam_t, 0.86, 0.97)

    albedo[:half, half:] = np.clip(cam_col, 0.03, 0.96)
    orm[:half, half:] = np.dstack([cam_ao, cam_rough, cam_metal])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(cam_h, strength=2.2)

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_arrow_pbr_atlas(size: int = 512, seed: int = 809) -> dict[str, np.ndarray]:
    """Synthesize compact 512x512 Albedo/ORM/Normal atlas for Broadhead Hunting Arrow.

    Quadrants:
      - Bottom-Left  (u<0.5, v<0.5): Carbon-Fiber Shaft + Gold/Crimson Cresting Bands
      - Bottom-Right (u>=0.5, v<0.5): Black-Oxide Ferrule -> Razor Honed Stainless Broadhead
      - Top-Left     (u<0.5, v>=0.5): Crimson-Red Fletching Vanes & Molded Red Nock
      - Top-Right    (u>=0.5, v>=0.5): Weathered Ivory-White Cock Fletching Vane
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # --- Q-A: Carbon-Fiber Shaft + Cresting Accent ---
    diag_w = 0.5 + 0.5 * np.sin((lu * 24.0 + lv * 36.0) * math.pi)
    diag_c = 0.5 + 0.5 * np.sin((lu * 24.0 - lv * 36.0) * math.pi)
    weave = 0.5 * (diag_w + diag_c)
    c_shaft = np.array([0.085, 0.090, 0.098], dtype=np.float32)[None, None, :] * (0.75 + 0.45 * weave[:, :, None])
    # Crisp gold & crimson cresting bands near lv in [0.18..0.28].
    gold_b = (
        np.exp(-(((lv - 0.20) / 0.012) ** 2)) + np.exp(-(((lv - 0.265) / 0.012) ** 2))
    ).astype(np.float32)
    red_b = np.exp(-(((lv - 0.232) / 0.022) ** 2)).astype(np.float32)
    gold_m = np.clip(gold_b, 0.0, 1.0)
    red_m = np.clip(red_b * (1.0 - gold_m), 0.0, 1.0)
    c_shaft = (
        c_shaft * (1.0 - gold_m[:, :, None] - red_m[:, :, None])
        + np.array([0.78, 0.62, 0.24], dtype=np.float32)[None, None, :] * gold_m[:, :, None]
        + np.array([0.55, 0.10, 0.09], dtype=np.float32)[None, None, :] * red_m[:, :, None]
    )
    # Aluminum broadhead insert collar near lv >= 0.90.
    ins_m = _smoothstep(0.89, 0.91, lv)
    c_shaft = c_shaft * (1.0 - ins_m[:, :, None]) + np.array([0.62, 0.64, 0.68], dtype=np.float32)[
        None, None, :
    ] * ins_m[:, :, None]

    sh_rough = np.clip(0.36 - 0.08 * weave - 0.10 * gold_m - 0.10 * ins_m, 0.20, 0.48)
    sh_metal = np.clip(0.18 + 0.72 * gold_m + 0.74 * ins_m, 0.14, 0.94)
    albedo[half:, :half] = np.clip(c_shaft, 0.02, 0.95)
    orm[half:, :half] = np.dstack([np.full_like(lu, 0.90), sh_rough, sh_metal])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(0.45 * weave, strength=1.8)

    # --- Q-B: Black-Oxide Ferrule (lv < 0.45) -> Honed Stainless Broadhead Blades (lv >= 0.45) ---
    grind = _fbm_2d(lu, lv, 12, 64, 3, seed + 37)
    blade_m = _smoothstep(0.40, 0.50, lv)
    c_ferr = np.array([0.14, 0.15, 0.165], dtype=np.float32)
    c_razor = np.array([0.80, 0.83, 0.87], dtype=np.float32)
    bh_col = (c_ferr[None, None, :] * (1.0 - blade_m[:, :, None]) + c_razor[None, None, :] * blade_m[:, :, None]) * (
        0.90 + 0.18 * grind[:, :, None]
    )
    bh_rough = np.clip(0.42 * (1.0 - blade_m) + 0.20 * blade_m + 0.06 * (1.0 - grind), 0.16, 0.52)
    bh_metal = np.clip(0.88 + 0.09 * blade_m, 0.84, 0.98)
    albedo[half:, half:] = np.clip(bh_col, 0.03, 0.96)
    orm[half:, half:] = np.dstack([np.full_like(lu, 0.92), bh_rough, bh_metal])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(0.5 + 0.18 * grind, strength=2.2)

    # --- Q-C: Crimson-Red Fletching Vanes & Molded Nock ---
    rib = 0.5 + 0.5 * np.sin((lv * 34.0 + lu * 8.0) * math.pi)
    wear_v = _fbm_2d(lu, lv, 10, 10, 3, seed + 73)
    c_red_v = np.array([0.56, 0.095, 0.088], dtype=np.float32)[None, None, :] * (
        0.84 + 0.20 * rib[:, :, None] + 0.14 * wear_v[:, :, None]
    )
    albedo[:half, :half] = np.clip(c_red_v, 0.04, 0.92)
    orm[:half, :half] = np.dstack([np.clip(0.82 + 0.16 * rib, 0.65, 1.0), np.clip(0.54 - 0.10 * rib, 0.36, 0.68), np.zeros_like(lu)])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(0.45 * rib + 0.15 * wear_v, strength=2.4)

    # --- Q-D: Weathered Ivory-White Cock Fletching Vane ---
    c_ivo_v = np.array([0.85, 0.81, 0.74], dtype=np.float32)[None, None, :] * (
        0.86 + 0.14 * rib[:, :, None] + 0.10 * wear_v[:, :, None]
    )
    albedo[:half, half:] = np.clip(c_ivo_v, 0.08, 0.96)
    orm[:half, half:] = np.dstack([np.clip(0.84 + 0.14 * rib, 0.68, 1.0), np.clip(0.56 - 0.10 * rib, 0.38, 0.70), np.zeros_like(lu)])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(0.45 * rib + 0.15 * wear_v, strength=2.4)

    return {"albedo": albedo, "orm": orm, "normal": normal}


# =============================================================================
# 3. Watertight Quad-Dominant Lofting & Manifold Verification Engine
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
    mat_idx: int = 0,
) -> MeshPart:
    """Build a watertight, outward-wound quad tube with closed end-caps and seamless loop UVs."""
    n_rings = len(rings)
    if n_rings < 2:
        raise ValueError(f"Tube '{name}' requires at least 2 rings")
    n_seg = int(rings[0].shape[0])
    if n_seg < 3:
        raise ValueError(f"Tube '{name}' requires at least 3 segments")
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
            cu_m = 0.5 * (cu0 + cu1)
            cv_m = 0.5 * (cv0 + cv1)
            cu_r = 0.46 * (cu1 - cu0)
            cv_r = 0.46 * (cv1 - cv0)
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
        face_mats=[mat_idx] * len(faces),
    )


def _loft_closed_torus(
    name: str,
    center: tuple[float, float, float],
    axis_u: np.ndarray,
    axis_v: np.ndarray,
    axis_n: np.ndarray,
    major_r: float,
    minor_r_radial: float,
    minor_r_axial: float,
    n_major: int,
    n_minor: int,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    mat_idx: int = 0,
) -> MeshPart:
    """Build a watertight elliptical-section torus ring (for arrow rest & hooded sight ring).

    Ensures (axis_u x axis_v = axis_n) so outward normals strictly face outside the tube.
    """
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
            # (rad_dir, n_ax, tang_phi): rad_dir x n_ax = -tang_phi -> swap sign on sin(th) so
            # (j -> j+1) x (i -> i+1) faces strictly outward!
            pt = ring_c + (minor_r_radial * math.cos(th)) * rad_dir - (minor_r_axial * math.sin(th)) * n_ax
            verts[i * n_minor + j] = pt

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
            a = i * n_minor + j
            b = i * n_minor + jnext
            c = inext * n_minor + jnext
            d = inext * n_minor + j
            faces.append((a, b, c, d))
            loop_uvs.append([(ua, va), (ua, vb), (ub, vb), (ub, va)])

    return MeshPart(
        name=name,
        verts=verts,
        faces=faces,
        loop_uvs=loop_uvs,
        sharp_edges=set(),
        face_mats=[mat_idx] * len(faces),
    )


def _build_cylinder_segment(
    name: str,
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    r0: float,
    r1: float,
    n_seg: int,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    n_rings: int = 3,
    up_hint: tuple[float, float, float] = (0.0, 0.0, 1.0),
    sharp_caps: bool = True,
    mat_idx: int = 0,
) -> MeshPart:
    """Build a watertight tapered cylinder/rod cleanly between arbitrary 3D endpoints p0->p1."""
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
    sharp_r = {0, n_rings - 1} if sharp_caps else set()
    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=u_range,
        v_per_ring=v_coords,
        sharp_rings=sharp_r,
        cap_start=True,
        cap_end=True,
        cap_start_center=a,
        cap_end_center=b,
        mat_idx=mat_idx,
    )


def _build_uv_sphere(
    name: str,
    center: tuple[float, float, float],
    radius: float,
    n_seg: int,
    n_lat: int,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    mat_idx: int = 0,
) -> MeshPart:
    """Build a watertight UV sphere (for fiber-optic glowing sight pin dots)."""
    cx, cy, cz = center
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    phis = np.linspace(-0.44 * math.pi, 0.44 * math.pi, n_lat)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    v0, v1 = v_range
    for k, phi in enumerate(phis):
        r_xy = radius * math.cos(phi)
        z = cz + radius * math.sin(phi)
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (cx + r_xy * math.cos(th), cy + r_xy * math.sin(th), z)
        rings.append(ring)
        v_coords.append(v0 + (v1 - v0) * (k / float(n_lat - 1)))
    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=u_range,
        v_per_ring=v_coords,
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([cx, cy, cz - radius], dtype=np.float64),
        cap_end_center=np.array([cx, cy, cz + radius], dtype=np.float64),
        mat_idx=mat_idx,
    )


def _merge_parts(parts: list[MeshPart], name: str) -> MeshPart:
    all_verts: list[np.ndarray] = []
    all_faces: list[tuple[int, ...]] = []
    all_uvs: list[list[tuple[float, float]]] = []
    all_sharp: set[tuple[int, int]] = set()
    all_mats: list[int] = []
    offset = 0
    for part in parts:
        all_verts.append(part.verts)
        for face in part.faces:
            all_faces.append(tuple(vi + offset for vi in face))
        all_uvs.extend(part.loop_uvs)
        for a, b in part.sharp_edges:
            all_sharp.add(_edge_key(a + offset, b + offset))
        all_mats.extend(part.face_mats)
        offset += int(part.verts.shape[0])
    return MeshPart(
        name=name,
        verts=np.vstack(all_verts),
        faces=all_faces,
        loop_uvs=all_uvs,
        sharp_edges=all_sharp,
        face_mats=all_mats,
    )


def verify_mesh_part(part: MeshPart) -> AssetQaMetrics:
    """Verify watertight manifoldness, outward winding (volume > 0), valid UVs & bounds."""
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
    max_y = float(bmax[1])
    return AssetQaMetrics(
        name=part.name,
        vert_count=int(verts.shape[0]),
        face_count=len(part.faces),
        tri_count=tri_count,
        bounds_min=(round(float(bmin[0]), 4), round(float(bmin[1]), 4), round(float(bmin[2]), 4)),
        bounds_max=(round(float(bmax[0]), 4), round(float(bmax[1]), 4), round(float(bmax[2]), 4)),
        forward_plus_y=round(max_y, 4),
        forward_gltf_neg_z=round(-max_y, 4),
        signed_volume_m3=signed_vol_6 / 6.0,
        is_manifold=is_manifold,
    )


def _assert_all_parts_watertight(parts: list[MeshPart]) -> list[AssetQaMetrics]:
    metrics = [verify_mesh_part(p) for p in parts]
    for m in metrics:
        if not m.is_manifold or m.signed_volume_m3 <= 0.0:
            raise RuntimeError(
                f"Sub-part '{m.name}' failed watertight check: manifold={m.is_manifold}, vol={m.signed_volume_m3:.6e}"
            )
    return metrics


# =============================================================================
# 4. Asset 1 Geometry: Forged Carbon-Steel Repair Hammer (~0.42 m)
# =============================================================================


def _hammer_haft_section(z: float) -> tuple[float, float, float]:
    """Return (y_center, rx, ry) for ergonomic oval hickory hammer handle (z = -0.13..+0.29 m).

    Origin (0, 0, 0) sits strictly at the lower palm grip center (y_center(0.0) == 0.0).
    """
    z_knots = [-0.130, -0.118, -0.100, -0.055, 0.000, 0.075, 0.145, 0.215, 0.255, 0.290]
    y_knots = [0.004, 0.003, -0.002, -0.002, 0.000, 0.003, 0.005, 0.002, 0.000, 0.000]
    rx_knots = [0.0135, 0.0162, 0.0145, 0.0136, 0.0135, 0.0134, 0.0124, 0.0126, 0.0134, 0.0130]
    ry_knots = [0.0185, 0.0218, 0.0195, 0.0186, 0.0185, 0.0185, 0.0176, 0.0184, 0.0215, 0.0210]
    return (
        _pchip_eval(z_knots, y_knots, z),
        _pchip_eval(z_knots, rx_knots, z),
        _pchip_eval(z_knots, ry_knots, z),
    )


def _build_repair_hammer_handle() -> MeshPart:
    z_vals = [
        -0.1300, -0.1255, -0.1180, -0.1060, -0.0900, -0.0650, -0.0320, 0.0000,
        0.0350, 0.0720, 0.1080, 0.1450, 0.1820, 0.2150, 0.2420, 0.2620, 0.2820, 0.2875, 0.2900,
    ]
    n_seg = 16
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for k, z in enumerate(z_vals):
        yc, rx, ry = _hammer_haft_section(z)
        if k == 0:
            rx *= 0.80
            ry *= 0.82
        elif k == len(z_vals) - 1:
            rx *= 0.86
            ry *= 0.88
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (rx * math.cos(th), yc + ry * math.sin(th), z)
        rings.append(ring)
        t = (z - z_vals[0]) / (z_vals[-1] - z_vals[0])
        v_coords.append(0.03 + 0.37 * t)
    return _loft_closed_tube(
        name="Hammer_Hickory_Handle",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={0, len(z_vals) - 1},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.004, -0.1300], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0, 0.2900], dtype=np.float64),
    )


def _build_repair_hammer_wedge() -> MeshPart:
    n_seg = 12
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    z_lvls = [(0.287, 1.00), (0.290, 1.00), (0.294, 0.92), (0.296, 0.72)]
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for idx, (z, sc) in enumerate(z_lvls):
        pts = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            pts[j] = (
                math.copysign(abs(ct) ** 0.75, ct) * 0.0058 * sc,
                math.copysign(abs(st) ** 0.75, st) * 0.0175 * sc,
                z,
            )
        rings.append(pts)
        v_coords.append(0.435 + 0.04 * (idx / float(len(z_lvls) - 1)))
    return _loft_closed_tube(
        name="Hammer_Eye_Wedge",
        rings=rings,
        u_range=(0.05, 0.44),
        v_per_ring=v_coords,
        sharp_rings={2, 3},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.0, 0.287], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0, 0.296], dtype=np.float64),
    )


def _build_repair_hammer_grip() -> MeshPart:
    z0, z1 = -0.100, 0.080
    n_rings = 24
    n_seg = 16
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    z_vals = np.linspace(z0, z1, n_rings)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    turns = 6.5
    for i, z in enumerate(z_vals):
        t = (z - z0) / (z1 - z0)
        yc, rx, ry = _hammer_haft_section(float(z))
        if i == 0 or i == n_rings - 1:
            base_off, rib_amp = -0.0005, 0.0
        elif i == 1 or i == n_rings - 2:
            base_off, rib_amp = 0.0019, 0.0002
        else:
            env = _smoothstep_scalar(0.04, 0.10, t) * (1.0 - _smoothstep_scalar(0.90, 0.96, t))
            base_off, rib_amp = 0.0014 + 0.0003 * env, 0.0011 * env
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            phi = turns * t + th / (2.0 * math.pi)
            saw = phi - math.floor(phi)
            bulge = (math.sin(math.pi * saw) ** 0.72) * (0.72 + 0.28 * saw)
            off = base_off + rib_amp * bulge
            ring[j] = ((rx + off) * math.cos(th), yc + (ry + off) * math.sin(th), float(z))
        rings.append(ring)
        v_coords.append(0.03 + 0.44 * t)
    return _loft_closed_tube(
        name="Hammer_Leather_Grip",
        rings=rings,
        u_range=(0.53, 0.97),
        v_per_ring=v_coords,
        sharp_rings={1, n_rings - 2},
        cap_start=True,
        cap_end=True,
    )


def _build_repair_hammer_collar() -> MeshPart:
    z_prof = [
        (0.2280, -0.0005),
        (0.2300, 0.0024),
        (0.2350, 0.0026),
        (0.2460, 0.0028),
        (0.2560, 0.0032),
        (0.2610, 0.0030),
        (0.2625, -0.0004),
    ]
    n_seg = 16
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for z, off in z_prof:
        yc, rx, ry = _hammer_haft_section(z)
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = ((rx + off) * math.cos(th), yc + (ry + off) * math.sin(th), z)
        rings.append(ring)
        t = (z - 0.2280) / (0.2625 - 0.2280)
        v_coords.append(0.55 + 0.38 * t)
    return _loft_closed_tube(
        name="Hammer_Steel_Collar",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={1, 2, 4, 5},
        cap_start=True,
        cap_end=True,
    )


def _build_repair_hammer_head_eye() -> MeshPart:
    """Drop-forged carbon-steel framing hammer center eye block (z = +0.258..+0.298 m)."""
    # Loft vertically along +Z so top/bottom adze-eye cheeks are ultra crisp!
    z_prof = [
        (0.2580, 0.0165, 0.0255),
        (0.2605, 0.0192, 0.0278),
        (0.2700, 0.0198, 0.0285),
        (0.2820, 0.0198, 0.0285),
        (0.2945, 0.0192, 0.0278),
        (0.2975, 0.0165, 0.0255),
    ]
    n_seg = 16
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for k, (z, hx, hy) in enumerate(z_prof):
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            # Crisp chamfered rectangular drop-forged framing cheek profile.
            ring[j] = (
                math.copysign(abs(ct) ** 0.55, ct) * hx,
                math.copysign(abs(st) ** 0.62, st) * hy,
                z,
            )
        rings.append(ring)
        v_coords.append(0.54 + 0.40 * (k / float(len(z_prof) - 1)))
    return _loft_closed_tube(
        name="Hammer_Eye_Block",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={0, 1, 4, 5},
        cap_start=True,
        cap_end=True,
    )


def _build_repair_hammer_bell() -> MeshPart:
    """Turned forged steel striking neck & waffle-milled framing bell (+Y_Blender to +0.085 m)."""
    # Loft along +Y_Blender using basis U=(0,0,1), V=(1,0,0), T=(0,1,0) so U x V = +Y!
    z_c = 0.2780
    # (y, radius, sq_exp, uv_v)  sq_exp=0.72 -> octagonal neck base, 1.0 -> cylindrical bell!
    profile = [
        (0.0200, 0.0172, 0.72, 0.54),
        (0.0270, 0.0160, 0.78, 0.56),
        (0.0360, 0.0138, 0.88, 0.59),
        (0.0450, 0.0128, 0.96, 0.62),  # turned waist neck
        (0.0540, 0.0144, 1.00, 0.65),  # bell flare start
        (0.0615, 0.0176, 1.00, 0.69),  # bell shoulder
        (0.0640, 0.0184, 1.00, 0.71),  # full framing bell cylinder (36.8 mm dia)
        (0.0795, 0.0184, 1.00, 0.74),  # bell front shoulder
        (0.0825, 0.0174, 1.00, 0.76),  # machined chamfer
        (0.0850, 0.0162, 1.00, 0.77),  # flat waffle-milled striking face at exact y = +0.085 m!
    ]
    n_seg = 20
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for y, rad, exp_p, uv_v in profile:
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            # U = +Z, V = +X -> U x V = +Y (strictly outward!)
            z_off = math.copysign(abs(ct) ** exp_p, ct) * rad
            x_off = math.copysign(abs(st) ** exp_p, st) * rad
            ring[j] = (x_off, y, z_c + z_off)
        rings.append(ring)
        v_coords.append(uv_v)

    return _loft_closed_tube(
        name="Hammer_Striking_Bell",
        rings=rings,
        u_range=(0.54, 0.96),
        v_per_ring=v_coords,
        sharp_rings={5, 7, 8, 9},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.0200, z_c], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0850, z_c], dtype=np.float64),
        # Map flat striking face cap directly onto crisp diamond waffle milled grid in Q-D (v >= 0.79)!
        cap_end_uv_box=(0.56, 0.94, 0.80, 0.97),
    )


def _build_repair_hammer_split_claw() -> list[MeshPart]:
    """Curved split rip-claw pointing -Y_Blender to exact y = -0.095 m (bridge + 2 curved prongs)."""
    parts: list[MeshPart] = []

    def _claw_curve(y: float) -> tuple[float, float]:
        # Smooth downward framing rip-claw arch from y = -0.020 -> -0.095 m.
        t = max(0.0, min(1.0, (-0.020 - y) / (0.095 - 0.020)))
        z_c = 0.2820 - 0.0420 * (t ** 1.85)
        dz_dy = (0.0420 * 1.85 * (t ** 0.85)) / 0.075 if t > 1e-5 else 0.0
        return z_c, dz_dy

    # 1. Claw root bridge (y = -0.020 .. -0.044 m, solid single forged heel behind the eye).
    n_seg_b = 14
    thetas_b = np.linspace(0.0, 2.0 * math.pi, n_seg_b, endpoint=False)
    bridge_y = [-0.020, -0.026, -0.032, -0.038, -0.044]
    bridge_rings: list[np.ndarray] = []
    bridge_v: list[float] = []
    for k, y in enumerate(bridge_y):
        t_b = k / float(len(bridge_y) - 1)
        z_c, dz_dy = _claw_curve(y)
        # Moving along -Y: T = (0, -1, -dz_dy) normalized -> U = (0, -tz, ty) = (0, dz, -1), V = (1, 0, 0)
        t_len = math.hypot(-1.0, -dz_dy)
        ty, tz = -1.0 / t_len, -dz_dy / t_len
        u_vec = np.array([0.0, -tz, ty], dtype=np.float64)
        v_vec = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        hx = 0.0178 + 0.0008 * t_b
        hz = 0.0155 - 0.0052 * t_b
        c_pt = np.array([0.0, y, z_c], dtype=np.float64)
        ring = np.zeros((n_seg_b, 3), dtype=np.float64)
        for j, th in enumerate(thetas_b):
            ct, st = math.cos(th), math.sin(th)
            su = math.copysign(abs(ct) ** 0.65, ct) * hz
            sv = math.copysign(abs(st) ** 0.65, st) * hx
            ring[j] = c_pt + su * u_vec + sv * v_vec
        bridge_rings.append(ring)
        bridge_v.append(0.56 + 0.24 * t_b)

    parts.append(
        _loft_closed_tube(
            name="Hammer_Claw_Root_Bridge",
            rings=bridge_rings,
            u_range=(0.04, 0.46),
            v_per_ring=bridge_v,
            sharp_rings={0},
            cap_start=True,
            cap_end=True,
        )
    )

    # 2. Left (-X) & Right (+X) Curved Split Claw Prongs with real crisp V-notch nail-pulling slot!
    # Stations from y = -0.038 (embedded inside root bridge) -> exact y = -0.0950 m!
    # (y, x_inner_gap, x_outer_edge, hz_half_thick, uv_v)
    prong_stations = [
        (-0.0380, 0.0004, 0.0182, 0.0098, 0.54),
        (-0.0450, 0.0008, 0.0185, 0.0090, 0.56),
        (-0.0530, 0.0018, 0.0184, 0.0080, 0.59),
        (-0.0620, 0.0029, 0.0180, 0.0068, 0.62),
        (-0.0710, 0.0039, 0.0172, 0.0055, 0.65),
        (-0.0800, 0.0047, 0.0160, 0.0040, 0.68),
        (-0.0875, 0.0053, 0.0145, 0.0025, 0.72),
        (-0.0928, 0.0057, 0.0132, 0.0014, 0.75),
        (-0.0950, 0.0060, 0.0124, 0.00055, 0.77),  # crisp honed bevel rip-claw tip at y = -0.095 m!
    ]
    n_seg_p = 12
    thetas_p = np.linspace(0.0, 2.0 * math.pi, n_seg_p, endpoint=False)
    for side_label, x_sign in (("R", 1.0), ("L", -1.0)):
        p_rings: list[np.ndarray] = []
        p_v: list[float] = []
        for y, x_in, x_out, hz, uv_v in prong_stations:
            z_c, dz_dy = _claw_curve(y)
            t_len = math.hypot(-1.0, -dz_dy)
            ty, tz = -1.0 / t_len, -dz_dy / t_len
            u_vec = np.array([0.0, -tz, ty], dtype=np.float64)
            v_vec = np.array([1.0, 0.0, 0.0], dtype=np.float64)
            xc = x_sign * 0.5 * (x_in + x_out)
            hx = 0.5 * (x_out - x_in)
            c_pt = np.array([xc, y, z_c], dtype=np.float64)
            ring = np.zeros((n_seg_p, 3), dtype=np.float64)
            for j, th in enumerate(thetas_p):
                ct, st = math.cos(th), math.sin(th)
                su = math.copysign(abs(ct) ** 0.60, ct) * hz
                sv = math.copysign(abs(st) ** 0.55, st) * hx
                ring[j] = c_pt + su * u_vec + sv * v_vec
            p_rings.append(ring)
            p_v.append(uv_v)

        parts.append(
            _loft_closed_tube(
                name=f"Hammer_Claw_Prong_{side_label}",
                rings=p_rings,
                u_range=(0.54, 0.96),
                v_per_ring=p_v,
                sharp_rings={len(prong_stations) - 2, len(prong_stations) - 1},
                sharp_cols={3, 9},
                cap_start=True,
                cap_end=True,
            )
        )
    return parts


def build_repair_hammer_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build complete watertight Forged Carbon-Steel Repair Hammer."""
    parts: list[MeshPart] = [
        _build_repair_hammer_handle(),
        _build_repair_hammer_wedge(),
        _build_repair_hammer_grip(),
        _build_repair_hammer_collar(),
        _build_repair_hammer_head_eye(),
        _build_repair_hammer_bell(),
        *_build_repair_hammer_split_claw(),
    ]
    sub_qa = _assert_all_parts_watertight(parts)
    return _merge_parts(parts, "RepairHammer_AAA"), sub_qa


# =============================================================================
# 5. Asset 2 Geometry: Tactical Survival Compound Bow (0.96 m tall)
# =============================================================================


def _bow_riser_spine_center(z: float) -> tuple[float, float]:
    """Return (x_c, y_c) for the CNC aluminum riser main spine.

    - Passes cleanly through (0, 0, 0) at palm grip center.
    - Offsets +X slightly across z = +0.065..+0.155 m to create a real recessed
      left-side (-X) arrow sight window above the grip!
    """
    z_knots = [-0.250, -0.180, -0.095, -0.045, 0.000, 0.050, 0.090, 0.145, 0.195, 0.250]
    x_knots = [0.000, 0.000, 0.000, 0.000, 0.000, 0.004, 0.013, 0.013, 0.003, 0.000]
    y_knots = [0.008, 0.018, 0.012, 0.004, 0.000, 0.006, 0.014, 0.018, 0.016, 0.008]
    return _pchip_eval(z_knots, x_knots, z), _pchip_eval(z_knots, y_knots, z)


def _chamfered_rect_ring(
    center: np.ndarray,
    u_vec: np.ndarray,
    v_vec: np.ndarray,
    hu: float,
    hv: float,
    chamfer: float = 0.22,
) -> np.ndarray:
    """12-vertex counter-clockwise chamfered CNC rectangle in local (U, V) plane."""
    cu = hu * (1.0 - chamfer)
    cv = hv * (1.0 - chamfer)
    local_pts = [
        (hu, -cv), (hu, 0.0), (hu, cv),
        (cu, hv), (0.0, hv), (-cu, hv),
        (-hu, cv), (-hu, 0.0), (-hu, -cv),
        (-cu, -hv), (0.0, -hv), (cu, -hv),
    ]
    ring = np.zeros((12, 3), dtype=np.float64)
    for j, (su, sv) in enumerate(local_pts):
        ring[j] = center + su * u_vec + sv * v_vec
    return ring


def _build_bow_riser_truss() -> list[MeshPart]:
    """CNC-machined matte dark-anodized aluminum truss riser with real weight-reduction cutouts."""
    parts: list[MeshPart] = []
    u_x = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    v_y = np.array([0.0, 1.0, 0.0], dtype=np.float64)

    # 1. Main Rear Spine Beam (z = -0.250 .. +0.250 m).
    z_vals = np.linspace(-0.250, 0.250, 22)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for k, z in enumerate(z_vals):
        xc, yc = _bow_riser_spine_center(float(z))
        # Slim waist at grip throat (z ~ 0), stout CNC beam above & below.
        grip_w = math.exp(-((float(z) / 0.055) ** 2))
        hx = 0.0115 - 0.0018 * grip_w
        hy = 0.0135 - 0.0020 * grip_w
        rings.append(_chamfered_rect_ring(np.array([xc, yc, float(z)]), u_x, v_y, hx, hy, chamfer=0.26))
        v_coords.append(0.04 + 0.42 * (k / float(len(z_vals) - 1)))

    parts.append(
        _loft_closed_tube(
            name="Bow_Riser_Main_Spine",
            rings=rings,
            u_range=(0.03, 0.47),
            v_per_ring=v_coords,
            sharp_rings={0, len(z_vals) - 1},
            sharp_cols={0, 2, 3, 5, 6, 8, 9, 11},
            cap_start=True,
            cap_end=True,
        )
    )

    # 2. Forward CNC Truss Bridge Rails (upper & lower) creating real open daylight cutouts!
    for label, z_knots, y_knots, x_knots in (
        (
            "Upper",
            [0.042, 0.072, 0.125, 0.185, 0.235],
            [0.012, 0.042, 0.052, 0.045, 0.016],
            [0.004, 0.012, 0.013, 0.007, 0.000],
        ),
        (
            "Lower",
            [-0.235, -0.180, -0.120, -0.070, -0.045],
            [0.016, 0.046, 0.052, 0.040, 0.010],
            [0.000, 0.000, 0.000, 0.000, 0.000],
        ),
    ):
        zs = np.linspace(z_knots[0], z_knots[-1], 10)
        b_rings: list[np.ndarray] = []
        b_v: list[float] = []
        for k, z in enumerate(zs):
            xc = _pchip_eval(z_knots, x_knots, float(z))
            yc = _pchip_eval(z_knots, y_knots, float(z))
            b_rings.append(_chamfered_rect_ring(np.array([xc, yc, float(z)]), u_x, v_y, 0.0085, 0.0075, 0.26))
            b_v.append(0.05 + 0.40 * (k / float(len(zs) - 1)))
        parts.append(
            _loft_closed_tube(
                name=f"Bow_Riser_FrontRail_{label}",
                rings=b_rings,
                u_range=(0.04, 0.46),
                v_per_ring=b_v,
                sharp_rings={0, len(zs) - 1},
                sharp_cols={0, 2, 3, 5, 6, 8, 9, 11},
                cap_start=True,
                cap_end=True,
            )
        )

    # 3. Four Diagonal Machined Truss Struts bridging spine <-> front rail (authentic CNC cutouts!).
    strut_defs = [
        ("Strut_U1", (0.012, 0.014, 0.098), (0.013, 0.050, 0.132)),
        ("Strut_U2", (0.008, 0.017, 0.165), (0.008, 0.045, 0.195)),
        ("Strut_L1", (0.000, 0.012, -0.095), (0.000, 0.050, -0.125)),
        ("Strut_L2", (0.000, 0.018, -0.162), (0.000, 0.046, -0.188)),
    ]
    for sname, p0, p1 in strut_defs:
        parts.append(
            _build_cylinder_segment(
                name=f"Bow_Riser_{sname}",
                p0=p0,
                p1=p1,
                r0=0.0062,
                r1=0.0062,
                n_seg=8,
                u_range=(0.05, 0.45),
                v_range=(0.05, 0.45),
                n_rings=2,
            )
        )

    # 4. Upper & Lower Machined CNC Limb Pockets (z = +/-0.228..+/-0.278 m) + Limb Bolts.
    for label, sgn in (("Top", 1.0), ("Bot", -1.0)):
        # Pocket slopes gently rearward (-Y) to launch split composite limbs cleanly.
        p0 = np.array([0.0, 0.014, sgn * 0.226], dtype=np.float64)
        p1 = np.array([0.0, -0.008, sgn * 0.282], dtype=np.float64)
        # Ensure ring order runs bottom->top along +T (so for Bot pocket run p1->p0 or build via tangent).
        start_pt, end_pt = (p0, p1) if sgn > 0 else (p1, p0)
        u_vec, v_vec, _ = _basis_from_tangent(end_pt - start_pt, np.array([0.0, 1.0, 0.0], dtype=np.float64))
        pk_rings: list[np.ndarray] = []
        pk_v: list[float] = []
        for k, (t, sx, sy) in enumerate([(0.0, 0.86, 0.88), (0.12, 1.0, 1.0), (0.88, 1.04, 1.02), (1.0, 0.88, 0.90)]):
            c = start_pt * (1.0 - t) + end_pt * t
            pk_rings.append(_chamfered_rect_ring(c, u_vec, v_vec, 0.0245 * sx, 0.0195 * sy, 0.22))
            pk_v.append(0.05 + 0.40 * (k / 3.0))
        parts.append(
            _loft_closed_tube(
                name=f"Bow_LimbPocket_{label}",
                rings=pk_rings,
                u_range=(0.04, 0.46),
                v_per_ring=pk_v,
                sharp_rings={0, 1, 2, 3},
                cap_start=True,
                cap_end=True,
            )
        )
        # Brushed aluminum limb tension bolt head sitting proud on front face (+Y) of pocket!
        parts.append(
            _build_cylinder_segment(
                name=f"Bow_LimbBolt_{label}",
                p0=(0.0, 0.016, sgn * 0.246),
                p1=(0.0, 0.032, sgn * 0.252),
                r0=0.0082,
                r1=0.0074,
                n_seg=10,
                u_range=(0.55, 0.95),
                v_range=(0.56, 0.94),
                n_rings=2,
            )
        )

    # 5. Short Tactical Rubber-Damped Front Stabilizer (z = -0.105, extending forward +Y to +0.125 m).
    stab_y = [0.038, 0.046, 0.095, 0.106, 0.122, 0.128]
    stab_r = [0.0095, 0.0082, 0.0085, 0.0145, 0.0145, 0.0105]
    n_seg_s = 12
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg_s, endpoint=False)
    s_rings: list[np.ndarray] = []
    s_v: list[float] = []
    for k, (y, r) in enumerate(zip(stab_y, stab_r)):
        ring = np.zeros((n_seg_s, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            # U=+Z, V=+X -> U x V = +Y
            ring[j] = (r * math.sin(th), y, -0.105 + r * math.cos(th))
        s_rings.append(ring)
        s_v.append(0.05 + 0.40 * (k / float(len(stab_y) - 1)))
    parts.append(
        _loft_closed_tube(
            name="Bow_Front_Stabilizer",
            rings=s_rings,
            u_range=(0.54, 0.96),
            v_per_ring=s_v,
            sharp_rings={3, 4, 5},
            cap_start=True,
            cap_end=True,
        )
    )

    return parts


def _build_bow_palm_grip() -> MeshPart:
    """Ergonomic contoured rubber/leather palm grip centered strictly at origin (0, 0, 0)."""
    z0, z1 = -0.058, 0.048
    n_rings = 14
    n_seg = 14
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    zs = np.linspace(z0, z1, n_rings)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for i, z in enumerate(zs):
        t = (z - z0) / (z1 - z0)
        xc, yc = _bow_riser_spine_center(float(z))
        # Tactile ergonomic palm swell with subtle throat pinch near top of grip.
        if i == 0 or i == n_rings - 1:
            scale = 0.84
        else:
            swell = math.sin(math.pi * t)
            scale = 1.0 + 0.16 * swell
        rx = 0.0132 * scale
        ry_f = 0.0155 * scale
        ry_b = 0.0180 * scale  # fuller rear palm heel resting in webbing of left thumb!
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            ry = ry_f if st >= 0.0 else ry_b
            ring[j] = (xc + rx * ct, yc + ry * st, float(z))
        rings.append(ring)
        v_coords.append(0.04 + 0.42 * t)
    return _loft_closed_tube(
        name="Bow_Palm_Grip",
        rings=rings,
        u_range=(0.54, 0.96),
        v_per_ring=v_coords,
        sharp_rings={0, n_rings - 1},
        cap_start=True,
        cap_end=True,
    )


def _build_bow_rest_and_sight() -> list[MeshPart]:
    """Arrow containment rest & 3-pin glowing fiber-optic sight housing on left (-X) side."""
    parts: list[MeshPart] = []

    # 1. Arrow rest mounting stem & circular whisker-biscuit containment ring aligned with arrow flight (+Y)!
    parts.append(
        _build_cylinder_segment(
            name="Bow_ArrowRest_Stem",
            p0=(0.012, 0.020, 0.080),
            p1=(-0.008, 0.032, 0.082),
            r0=0.0040,
            r1=0.0036,
            n_seg=8,
            u_range=(0.05, 0.45),
            v_range=(0.05, 0.45),
            n_rings=2,
        )
    )
    parts.append(
        _loft_closed_torus(
            name="Bow_ArrowRest_Ring",
            center=(-0.004, 0.036, 0.084),
            axis_u=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            axis_v=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            axis_n=np.array([0.0, 1.0, 0.0], dtype=np.float64),
            major_r=0.0150,
            minor_r_radial=0.0030,
            minor_r_axial=0.0042,
            n_major=16,
            n_minor=6,
            u_range=(0.05, 0.45),
            v_range=(0.05, 0.45),
        )
    )

    # 2. 3-Pin Fiber-Optic Sight Dovetail Bar + Protective Circular Hood Ring + 3 Glowing Pins!
    parts.append(
        _build_cylinder_segment(
            name="Bow_Sight_MountBar",
            p0=(0.011, 0.044, 0.118),
            p1=(-0.018, 0.104, 0.118),
            r0=0.0048,
            r1=0.0042,
            n_seg=8,
            u_range=(0.05, 0.45),
            v_range=(0.05, 0.45),
            n_rings=2,
        )
    )
    sight_c = (-0.012, 0.108, 0.118)
    parts.append(
        _loft_closed_torus(
            name="Bow_Sight_HoodRing",
            center=sight_c,
            axis_u=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            axis_v=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            axis_n=np.array([0.0, 1.0, 0.0], dtype=np.float64),
            major_r=0.0225,
            minor_r_radial=0.0032,
            minor_r_axial=0.0095,
            n_major=18,
            n_minor=6,
            u_range=(0.05, 0.45),
            v_range=(0.05, 0.45),
        )
    )

    # 3 horizontal thin black sight stalks + 3 glowing fiber-optic dots (top=Green, mid=Green, bot=Amber)!
    pin_specs = [
        ("TopGreen", 0.1255, 1),   # material slot 1: bright green fiber-optic
        ("MidGreen", 0.1180, 1),   # material slot 1: bright green fiber-optic
        ("BotAmber", 0.1105, 2),   # material slot 2: bright amber fiber-optic
    ]
    for pname, pz, mat_slot in pin_specs:
        parts.append(
            _build_cylinder_segment(
                name=f"Bow_SightPin_Stalk_{pname}",
                p0=(-0.032, 0.108, pz),
                p1=(-0.013, 0.108, pz),
                r0=0.0012,
                r1=0.0010,
                n_seg=6,
                u_range=(0.06, 0.44),
                v_range=(0.06, 0.44),
                n_rings=2,
            )
        )
        parts.append(
            _build_uv_sphere(
                name=f"Bow_SightPin_Glow_{pname}",
                center=(-0.012, 0.108, pz),
                radius=0.0024,
                n_seg=8,
                n_lat=5,
                u_range=(0.06, 0.44),
                v_range=(0.06, 0.44),
                mat_idx=mat_slot,
            )
        )

    return parts


def _build_bow_split_limbs() -> list[MeshPart]:
    """Four sweeping twin-split composite fiberglass limbs (Upper/Lower x Left/Right)."""
    parts: list[MeshPart] = []
    # Limb centerline from limb pocket root -> cam axle (y = -0.134, z = +/-0.432 m).
    t_vals = np.linspace(0.0, 1.0, 11)

    for vert_label, z_sgn in (("Top", 1.0), ("Bot", -1.0)):
        for side_label, x_sgn in (("R", 1.0), ("L", -1.0)):
            def _limb_pt(t: float) -> np.ndarray:
                x = x_sgn * (0.0138 + 0.0042 * (t ** 0.85))
                y = 0.008 - 0.142 * (t ** 1.32)
                z = z_sgn * (0.242 + 0.190 * (t ** 0.80))
                return np.array([x, y, z], dtype=np.float64)

            rings: list[np.ndarray] = []
            v_coords: list[float] = []
            eps = 1e-4
            for t in t_vals:
                c = _limb_pt(float(t))
                p_next = _limb_pt(min(1.0, float(t) + eps))
                p_prev = _limb_pt(max(0.0, float(t) - eps))
                u_vec, v_vec, _ = _basis_from_tangent(p_next - p_prev, np.array([1.0, 0.0, 0.0], dtype=np.float64))
                # u_vec is roughly in Y-Z thickness plane, v_vec is roughly along X limb width.
                # Wait: check exact cross product: hint=(1,0,0), u = hint x T (in Y-Z plane = thickness!),
                # v = T x u (along +/-X = width!).
                h_thick = 0.0072 * (1.0 - 0.34 * float(t))
                h_width = 0.0070 * (1.0 - 0.14 * float(t))
                # Clean 8-point chamfered composite limb slat cross-section.
                local_8 = [
                    (h_thick, -h_width * 0.72),
                    (h_thick, h_width * 0.72),
                    (h_thick * 0.65, h_width),
                    (-h_thick * 0.65, h_width),
                    (-h_thick, h_width * 0.72),
                    (-h_thick, -h_width * 0.72),
                    (-h_thick * 0.65, -h_width),
                    (h_thick * 0.65, -h_width),
                ]
                ring = np.zeros((8, 3), dtype=np.float64)
                for j, (su, sv) in enumerate(local_8):
                    ring[j] = c + su * u_vec + sv * v_vec
                rings.append(ring)
                v_coords.append(0.53 + 0.34 * float(t))

            parts.append(
                _loft_closed_tube(
                    name=f"Bow_SplitLimb_{vert_label}_{side_label}",
                    rings=rings,
                    u_range=(0.03, 0.47),
                    v_per_ring=v_coords,
                    sharp_rings={0, len(t_vals) - 1},
                    cap_start=True,
                    cap_end=True,
                )
            )
    return parts


def _build_bow_eccentric_cams() -> list[MeshPart]:
    """Upper & lower machined eccentric aluminum cams reaching exact z = +/-0.480 m."""
    parts: list[MeshPart] = []
    # Axle sits cleanly between the split limb tips at y = -0.134, z = +/-0.432 m.
    # Cam perimeter is an eccentric ovoid extending out to z = +/-0.480 m and y = -0.172 m
    # so the taut vertical bowstring departs tangentially at y = -0.170 m!
    n_seg = 22
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)

    for label, z_sgn in (("Top", 1.0), ("Bot", -1.0)):
        axle_y = -0.1340
        axle_z = z_sgn * 0.4320
        # Eccentric cam center offset slightly outward & rearward from axle!
        cam_cy = axle_y - 0.0080
        cam_cz = axle_z + z_sgn * 0.0080
        # Exact semi-axes so max |z| = 0.432 + 0.008 + 0.040 = 0.4800 m (0.960 m total bow height!),
        # and rear string groove radius reaches y = -0.142 - 0.030 = -0.172 m!
        ry_cam = 0.0305
        rz_cam = 0.0400

        # Profile along +X (moving from -X side to +X side: U=(0,1,0), V=(0,0,1), T=(1,0,0) -> U x V = +X!).
        # Sculpted CNC groove recessed in the center x = 0 so the bowstring visibly rides in the cam track!
        x_prof = [
            (-0.0080, 0.72, 0.60),  # left boss
            (-0.0072, 1.00, 0.74),  # left flange outer rim
            (-0.0038, 1.00, 0.82),  # left flange inner lip
            (-0.0018, 0.86, 0.66),  # recessed string track groove
            (0.0018, 0.86, 0.66),   # recessed string track groove
            (0.0038, 1.00, 0.82),   # right flange inner lip
            (0.0072, 1.00, 0.74),   # right flange outer rim
            (0.0080, 0.72, 0.60),   # right boss
        ]
        rings: list[np.ndarray] = []
        v_coords: list[float] = []
        for x_off, r_sc, uv_v in x_prof:
            ring = np.zeros((n_seg, 3), dtype=np.float64)
            for j, th in enumerate(thetas):
                ct, st = math.cos(th), math.sin(th)
                # Subtle teardrop asymmetry characteristic of modern compound binary cams.
                ecc_mod = 1.0 + 0.08 * math.cos(th - z_sgn * 0.55)
                # Keep exact z extent locked at +/-0.480 m.
                y_local = ry_cam * ct * (0.95 + 0.05 * ecc_mod) * r_sc
                z_local = rz_cam * st * r_sc
                ring[j] = (x_off, cam_cy + y_local, cam_cz + z_local)
            rings.append(ring)
            v_coords.append(uv_v)

        parts.append(
            _loft_closed_tube(
                name=f"Bow_EccentricCam_{label}",
                rings=rings,
                u_range=(0.54, 0.96),
                v_per_ring=v_coords,
                sharp_rings={0, 1, 2, 5, 6, 7},
                cap_start=True,
                cap_end=True,
                cap_start_center=np.array([-0.0082, cam_cy, cam_cz], dtype=np.float64),
                cap_end_center=np.array([0.0082, cam_cy, cam_cz], dtype=np.float64),
            )
        )

        # Stainless axle pin spanning across both split limb tips & cam hub.
        parts.append(
            _build_cylinder_segment(
                name=f"Bow_CamAxle_{label}",
                p0=(-0.0255, axle_y, axle_z),
                p1=(0.0255, axle_y, axle_z),
                r0=0.0044,
                r1=0.0044,
                n_seg=10,
                u_range=(0.56, 0.94),
                v_range=(0.76, 0.95),
                n_rings=2,
            )
        )
    return parts


def _build_bow_strings_and_cable_guard() -> list[MeshPart]:
    """Taut vertical bowstring at y = -0.170 m, twin diagonal bus cables, and cable guard rod."""
    parts: list[MeshPart] = []

    # 1. Taut Main Bowstring strictly at y = -0.170 m (with slightly thicker center serving & brass nock ring).
    z_str = [-0.440, -0.050, -0.042, 0.078, 0.082, 0.086, 0.130, 0.138, 0.440]
    r_str = [0.0017, 0.0017, 0.0023, 0.0023, 0.0033, 0.0023, 0.0023, 0.0017, 0.0017]
    v_str = [0.895, 0.895, 0.915, 0.915, 0.965, 0.915, 0.915, 0.895, 0.895]
    n_seg = 8
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    s_rings: list[np.ndarray] = []
    for z, rad in zip(z_str, r_str):
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (rad * math.cos(th), -0.1700 + rad * math.sin(th), z)
        s_rings.append(ring)
    parts.append(
        _loft_closed_tube(
            name="Bow_Main_String",
            rings=s_rings,
            u_range=(0.04, 0.46),
            v_per_ring=v_str,
            sharp_rings={4},
            cap_start=True,
            cap_end=True,
        )
    )

    # 2. Twin Bus Cables routing cleanly from upper/lower cam hubs through right-side cable guard slide!
    slide_pt = (0.022, -0.095, 0.018)
    for cname, p_top, p_bot in (
        ("BusCable_A", (0.007, -0.132, 0.426), (0.009, -0.134, -0.432)),
        ("BusCable_B", (0.009, -0.134, 0.432), (0.007, -0.132, -0.426)),
    ):
        parts.append(
            _build_cylinder_segment(
                name=f"Bow_{cname}_Upper",
                p0=slide_pt,
                p1=p_top,
                r0=0.0014,
                r1=0.0014,
                n_seg=6,
                u_range=(0.06, 0.44),
                v_range=(0.895, 0.920),
                n_rings=2,
            )
        )
        parts.append(
            _build_cylinder_segment(
                name=f"Bow_{cname}_Lower",
                p0=p_bot,
                p1=slide_pt,
                r0=0.0014,
                r1=0.0014,
                n_seg=6,
                u_range=(0.06, 0.44),
                v_range=(0.895, 0.920),
                n_rings=2,
            )
        )

    # 3. Right-side Carbon Cable Guard Rod + Machined Polymer Cable Slide Block.
    parts.append(
        _build_cylinder_segment(
            name="Bow_CableGuard_Rod",
            p0=(0.016, 0.004, 0.018),
            p1=(0.022, -0.112, 0.018),
            r0=0.0040,
            r1=0.0036,
            n_seg=8,
            u_range=(0.05, 0.45),
            v_range=(0.54, 0.72),
            n_rings=2,
        )
    )
    parts.append(
        _build_cylinder_segment(
            name="Bow_CableGuard_Slide",
            p0=(0.022, -0.086, 0.018),
            p1=(0.022, -0.104, 0.018),
            r0=0.0075,
            r1=0.0075,
            n_seg=8,
            u_range=(0.05, 0.45),
            v_range=(0.06, 0.44),
            n_rings=2,
        )
    )
    return parts


def build_compound_bow_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build complete watertight Tactical Survival Compound Bow (0.96 m tall)."""
    parts: list[MeshPart] = [
        *_build_bow_riser_truss(),
        _build_bow_palm_grip(),
        *_build_bow_rest_and_sight(),
        *_build_bow_split_limbs(),
        *_build_bow_eccentric_cams(),
        *_build_bow_strings_and_cable_guard(),
    ]
    sub_qa = _assert_all_parts_watertight(parts)
    return _merge_parts(parts, "CompoundBow_AAA"), sub_qa


# =============================================================================
# 6. Asset 3 Geometry: Carbon-Fiber Broadhead Hunting Arrow (0.78 m long)
# =============================================================================


def _build_arrow_shaft_and_nock() -> list[MeshPart]:
    """Sleek carbon-fiber shaft (r = 0.0045 m) + notched molded crimson rear nock (y = -0.39..+0.34 m)."""
    parts: list[MeshPart] = []

    # 1. Main Carbon-Fiber Shaft + Aluminum Insert Collar (y = -0.368 .. +0.340 m).
    # Loft along +Y using U = +Z, V = +X (U x V = +Y -> strictly outward!).
    y_vals = [
        -0.3680, -0.3550, -0.2800, -0.2100, -0.1200, 0.0000,
        0.1200, 0.2400, 0.3180, 0.3230, 0.3380, 0.3400,
    ]
    r_vals = [
        0.0044, 0.0045, 0.0045, 0.0045, 0.0045, 0.0045,
        0.0045, 0.0045, 0.0045, 0.0049, 0.0049, 0.0045,
    ]
    n_seg = 14
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for y, r in zip(y_vals, r_vals):
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (r * math.sin(th), y, r * math.cos(th))
        rings.append(ring)
        t = (y - (-0.3680)) / (0.3400 - (-0.3680))
        v_coords.append(0.03 + 0.44 * t)

    parts.append(
        _loft_closed_tube(
            name="Arrow_Carbon_Shaft",
            rings=rings,
            u_range=(0.03, 0.47),
            v_per_ring=v_coords,
            sharp_rings={0, 9, 10, 11},
            cap_start=True,
            cap_end=True,
        )
    )

    # 2. Molded Crimson Rear Nock Body (y = -0.382 .. -0.364 m) + 2 Nock Prongs reaching exact y = -0.3900 m!
    nock_y = [-0.3820, -0.3760, -0.3680, -0.3640]
    nock_r = [0.0042, 0.0047, 0.0047, 0.0042]
    n_rings: list[np.ndarray] = []
    n_v: list[float] = []
    for k, (y, r) in enumerate(zip(nock_y, nock_r)):
        ring = np.zeros((10, 3), dtype=np.float64)
        for j, th in enumerate(np.linspace(0.0, 2.0 * math.pi, 10, endpoint=False)):
            ring[j] = (r * math.sin(th), y, r * math.cos(th))
        n_rings.append(ring)
        n_v.append(0.55 + 0.38 * (k / float(len(nock_y) - 1)))
    parts.append(
        _loft_closed_tube(
            name="Arrow_Nock_Collar",
            rings=n_rings,
            u_range=(0.05, 0.45),
            v_per_ring=n_v,
            sharp_rings={0, 3},
            cap_start=True,
            cap_end=True,
        )
    )
    for plabel, z_sgn in (("Top", 1.0), ("Bot", -1.0)):
        parts.append(
            _build_cylinder_segment(
                name=f"Arrow_Nock_Prong_{plabel}",
                p0=(0.0, -0.3900, z_sgn * 0.0031),
                p1=(0.0, -0.3780, z_sgn * 0.0026),
                r0=0.0014,
                r1=0.0019,
                n_seg=8,
                u_range=(0.05, 0.45),
                v_range=(0.56, 0.92),
                n_rings=2,
            )
        )
    return parts


def _build_arrow_broadhead() -> list[MeshPart]:
    """Forged 3-blade triangular steel broadhead tip (y = +0.330 .. +0.3900 m)."""
    parts: list[MeshPart] = []

    # 1. Machined Black-Oxide Steel Trocar Ferrule (y = +0.330 .. +0.3900 m).
    f_prof = [
        (0.3300, 0.0046, 0.05),
        (0.3340, 0.0052, 0.09),
        (0.3460, 0.0048, 0.16),
        (0.3620, 0.0038, 0.24),
        (0.3760, 0.0025, 0.34),
        (0.3865, 0.0010, 0.42),
    ]
    n_seg = 12
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    f_rings: list[np.ndarray] = []
    f_v: list[float] = []
    for y, r, uv_v in f_prof:
        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = (r * math.sin(th), y, r * math.cos(th))
        f_rings.append(ring)
        f_v.append(uv_v)
    parts.append(
        _loft_closed_tube(
            name="Arrow_Broadhead_Ferrule",
            rings=f_rings,
            u_range=(0.54, 0.96),
            v_per_ring=f_v,
            sharp_rings={0, 1, len(f_prof) - 1},
            cap_start=True,
            cap_end=True,
            cap_start_center=np.array([0.0, 0.3300, 0.0], dtype=np.float64),
            cap_end_center=np.array([0.0, 0.3900, 0.0], dtype=np.float64),
        )
    )

    # 2. Three Razor-Sharp Triangular Forged Steel Broadhead Blades (120 deg spacing).
    # Each blade is lofted along +Y from rear swept barb (y = +0.332 m) to tip (y = +0.387 m)
    # with a clean 6-point hexagonal beveled diamond section (inner root -> outer razor edge).
    blade_stations = [
        # (y, r_inner, r_outer, half_thick, uv_v)
        (0.3320, 0.0022, 0.0156, 0.00055, 0.26),  # swept rear barb heel
        (0.3380, 0.0020, 0.0150, 0.00075, 0.32),
        (0.3520, 0.0018, 0.0118, 0.00070, 0.38),
        (0.3670, 0.0015, 0.0078, 0.00058, 0.43),
        (0.3790, 0.0010, 0.0042, 0.00042, 0.46),
        (0.3868, 0.0004, 0.0014, 0.00022, 0.48),  # razor tip blend
    ]
    for b_idx in range(3):
        ang = math.radians(30.0 + b_idx * 120.0)
        # Local right-handed basis (U=rad_dir, V=tang_dir, T=+Y):
        # Set U = (sin(ang), 0, cos(ang)), V = (cos(ang), 0, -sin(ang))
        # Check U x V:
        #   x: 0 - 0 = 0
        #   y: cos(ang)*cos(ang) - (-sin(ang)*sin(ang)) = +1 (+Y!!)
        #   z: 0 - 0 = 0
        # Strictly right-handed U x V = +Y!
        rad_u = np.array([math.sin(ang), 0.0, math.cos(ang)], dtype=np.float64)
        tan_v = np.array([math.cos(ang), 0.0, -math.sin(ang)], dtype=np.float64)

        b_rings: list[np.ndarray] = []
        b_v: list[float] = []
        for y, r_in, r_out, ht, uv_v in blade_stations:
            r_mid = r_in + 0.58 * (r_out - r_in)
            c_y = np.array([0.0, y, 0.0], dtype=np.float64)
            # 6-point counter-clockwise double-bevel blade profile in (rad_u, tan_v):
            local_6 = [
                (r_out, 0.0),          # 0: outer razor cutting edge!
                (r_mid, ht),           # 1: +side bevel shoulder
                (r_in, ht * 0.85),     # 2: +side root inside ferrule
                (r_in, -ht * 0.85),    # 3: -side root inside ferrule
                (r_mid, -ht),          # 4: -side bevel shoulder
            ]
            ring = np.zeros((5, 3), dtype=np.float64)
            for j, (su, sv) in enumerate(local_6):
                ring[j] = c_y + su * rad_u + sv * tan_v
            b_rings.append(ring)
            b_v.append(uv_v)

        parts.append(
            _loft_closed_tube(
                name=f"Arrow_Broadhead_Blade_{b_idx}",
                rings=b_rings,
                u_range=(0.54, 0.96),
                v_per_ring=b_v,
                sharp_rings={0, len(blade_stations) - 1},
                sharp_cols={0, 1, 4},
                cap_start=True,
                cap_end=True,
            )
        )
    return parts


def _build_arrow_fletching_vanes() -> list[MeshPart]:
    """Three crisp parabolic hunting fletching vanes (1 ivory cock + 2 crimson hen, y = -0.36..-0.24 m)."""
    parts: list[MeshPart] = []
    # 2.5-degree helical spin twist along the 12 cm vane length!
    # (y, r_outer_height, half_thick)
    vane_stations = [
        (-0.3600, 0.0068, 0.00040),  # crisp sloped rear tail
        (-0.3510, 0.0145, 0.00050),  # rear crest
        (-0.3350, 0.0176, 0.00052),  # shield peak height
        (-0.3120, 0.0172, 0.00050),
        (-0.2850, 0.0148, 0.00048),
        (-0.2580, 0.0102, 0.00042),
        (-0.2400, 0.0056, 0.00032),  # sleek tapered leading ramp
    ]
    r_root = 0.0038  # seated cleanly inside 0.0045 m carbon shaft
    # Index 0 = ivory cock vane (Q-D: u in [0.54, 0.96], v in [0.54, 0.96])
    # Index 1, 2 = crimson hen vanes (Q-C: u in [0.04, 0.46], v in [0.54, 0.96])
    for v_idx in range(3):
        base_ang = math.radians(90.0 + v_idx * 120.0)
        is_cock = v_idx == 0
        u_rng = (0.54, 0.96) if is_cock else (0.04, 0.46)
        v_rings: list[np.ndarray] = []
        v_coords: list[float] = []
        for k, (y, r_out, ht) in enumerate(vane_stations):
            t = k / float(len(vane_stations) - 1)
            ang = base_ang + math.radians(3.5 * (t - 0.5))  # realistic helical offset
            rad_u = np.array([math.sin(ang), 0.0, math.cos(ang)], dtype=np.float64)
            tan_v = np.array([math.cos(ang), 0.0, -math.sin(ang)], dtype=np.float64)
            c_y = np.array([0.0, y, 0.0], dtype=np.float64)
            r_mid = r_root + 0.65 * (r_out - r_root)
            local_5 = [
                (r_out, 0.0),
                (r_mid, ht),
                (r_root, ht * 1.1),
                (r_root, -ht * 1.1),
                (r_mid, -ht),
            ]
            ring = np.zeros((5, 3), dtype=np.float64)
            for j, (su, sv) in enumerate(local_5):
                ring[j] = c_y + su * rad_u + sv * tan_v
            v_rings.append(ring)
            v_coords.append(0.54 + 0.42 * t)

        parts.append(
            _loft_closed_tube(
                name=f"Arrow_Fletching_{'CockIvory' if is_cock else f'HenRed_{v_idx}'}",
                rings=v_rings,
                u_range=u_rng,
                v_per_ring=v_coords,
                sharp_rings={0, len(vane_stations) - 1},
                sharp_cols={0},
                cap_start=True,
                cap_end=True,
            )
        )
    return parts


def build_arrow_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build complete watertight Carbon-Fiber Broadhead Hunting Arrow (0.78 m long)."""
    parts: list[MeshPart] = [
        *_build_arrow_shaft_and_nock(),
        *_build_arrow_broadhead(),
        *_build_arrow_fletching_vanes(),
    ]
    sub_qa = _assert_all_parts_watertight(parts)
    return _merge_parts(parts, "BroadheadArrow_AAA"), sub_qa


# =============================================================================
# 7. Blender 5.2.4 LTS Scene Assembly, PBR Packing, GLB Export & 2x2 Sheet
# =============================================================================


def _create_blender_mesh_object(
    bpy_mod: Any,
    bmesh_mod: Any,
    part: MeshPart,
    materials: list[Any],
) -> Any:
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
        bm_face.material_index = int(part.face_mats[f_idx])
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
    for mat in materials:
        obj.data.materials.append(mat)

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
    """Create a glTF 2.0 Principled BSDF material with packed Albedo, ORM, and Normal."""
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


def _create_emissive_pin_material(
    bpy_mod: Any,
    mat_name: str,
    rgb: tuple[float, float, float],
    strength: float = 2.8,
) -> Any:
    """Create a zero-texture glowing fiber-optic sight pin material (0 bytes image overhead)."""
    mat = bpy_mod.data.materials.new(mat_name)
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
        bsdf.inputs["Roughness"].default_value = 0.15
        bsdf.inputs["Metallic"].default_value = 0.0
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
            bsdf.inputs["Emission Strength"].default_value = strength
    return mat


def _export_single_glb(
    bpy_mod: Any,
    obj: Any,
    out_glb: pathlib.Path,
    jpeg_quality: int = 82,
) -> int:
    """Export one selected mesh object as a self-contained +Y-up GLB."""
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


def _build_reference_axis_ticks(bpy_mod: Any) -> list[Any]:
    """Create a subtle +Y_Blender (-Z_glTF) direction arrow & origin palm ring for profile views."""
    created: list[Any] = []

    def _flat_mat(name: str, rgb: tuple[float, float, float]) -> Any:
        m = bpy_mod.data.materials.new(name)
        if m.node_tree is None:
            m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
            bsdf.inputs["Roughness"].default_value = 0.35
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
                bsdf.inputs["Emission Strength"].default_value = 0.55
        return m

    mat_green = _flat_mat("_Phase2AxisPlusYMat", (0.20, 0.88, 0.44))
    mat_origin = _flat_mat("_Phase2OriginRingMat", (0.94, 0.34, 0.22))

    bpy_mod.ops.mesh.primitive_cylinder_add(
        vertices=16, radius=0.0020, depth=0.068, location=(0.0, 0.064, 0.0), rotation=(math.pi * 0.5, 0.0, 0.0)
    )
    shaft = bpy_mod.context.active_object
    shaft.name = "_RefAxis_PlusY_Shaft"
    shaft.data.materials.append(mat_green)
    created.append(shaft)

    bpy_mod.ops.mesh.primitive_cone_add(
        vertices=16,
        radius1=0.0062,
        radius2=0.0,
        depth=0.020,
        location=(0.0, 0.108, 0.0),
        rotation=(-math.pi * 0.5, 0.0, 0.0),
    )
    cone = bpy_mod.context.active_object
    cone.name = "_RefAxis_PlusY_Cone"
    cone.data.materials.append(mat_green)
    created.append(cone)

    bpy_mod.ops.mesh.primitive_torus_add(
        major_segments=28,
        minor_segments=10,
        major_radius=0.024,
        minor_radius=0.0014,
        location=(0.0, 0.0, 0.0),
    )
    ring = bpy_mod.context.active_object
    ring.name = "_RefOrigin_GripRing"
    ring.data.materials.append(mat_origin)
    created.append(ring)

    return created


def _render_phase2_preview_sheet(
    bpy_mod: Any,
    hammer_obj: Any,
    bow_obj: Any,
    arrow_obj: Any,
    out_png: pathlib.Path,
    tmp_dir: pathlib.Path,
) -> None:
    """Render 2x2 1600x1600 studio verification sheet for all 3 Phase 2 assets."""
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

    world = bpy_mod.data.worlds.new("_Phase2StudioWorld")
    if world.node_tree is None:
        world.use_nodes = True
    bg_node = world.node_tree.nodes.get("Background")
    if bg_node is not None:
        bg_node.inputs["Color"].default_value = (0.21, 0.22, 0.24, 1.0)
        bg_node.inputs["Strength"].default_value = 0.80
    scene.world = world

    # Balanced 4-light studio rig illuminating both +X and -X hero sides cleanly!
    light_specs = (
        ("KeyLight_R", (0.95, 0.72, 0.92), 44.0, 0.65, (1.00, 0.97, 0.93), (0.0, 0.0, 0.14)),
        ("KeyLight_L", (-0.92, 0.68, 0.84), 38.0, 0.65, (0.95, 0.98, 1.00), (0.0, 0.0, 0.16)),
        ("FillLight", (0.80, -0.90, 0.35), 24.0, 0.95, (0.90, 0.94, 1.00), (0.0, 0.0, 0.12)),
        ("RimLight", (-0.45, -0.95, 0.95), 32.0, 0.60, (1.00, 0.98, 0.95), (0.0, 0.0, 0.22)),
    )
    for lname, loc, energy, lsize, col, tgt in light_specs:
        ldata = bpy_mod.data.lights.new(lname, type="AREA")
        ldata.energy = energy
        ldata.size = lsize
        ldata.color = col
        lobj = bpy_mod.data.objects.new(lname, ldata)
        lobj.location = Vector(loc)
        lobj.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lobj)

    cam_data = bpy_mod.data.cameras.new("_Phase2PreviewCam")
    cam_data.clip_start = 0.01
    cam_data.clip_end = 25.0
    cam_obj = bpy_mod.data.objects.new("_Phase2PreviewCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    axis_objs = _build_reference_axis_ticks(bpy_mod)
    all_assets = (hammer_obj, bow_obj, arrow_obj)

    # Panel definitions:
    #   1: Repair Hammer side profile (+X looking -X -> +Y striking bell RIGHT) + axis + origin ring
    #   2: Compound Bow side profile (+X looking -X -> +Y sight/riser RIGHT, string LEFT) + axis + origin ring
    #   3: Compound Bow 3/4 hero close-up (front-left -X/+Y showing cutouts, sight pins, arrow rest, upper cam)
    #   4: Broadhead Hunting Arrow 3/4 hero view (broadhead blades foreground-right -> red/ivory vanes back-left)
    panels_spec = (
        (hammer_obj, True, (0.68, -0.005, 0.088), (0.0, -0.005, 0.088), 50.0, "1 HAMMER PROFILE +Y/-Z"),
        (bow_obj, True, (1.50, -0.025, 0.000), (0.0, -0.025, 0.000), 50.0, "2 BOW PROFILE +Y/-Z"),
        (bow_obj, False, (-0.66, 0.52, 0.31), (-0.01, -0.03, 0.215), 46.0, "3 BOW 3/4 HERO"),
        (arrow_obj, False, (0.86, 0.62, 0.28), (0.0, 0.02, 0.00), 42.0, "4 ARROW 3/4 HERO"),
    )

    tiles: list[np.ndarray] = []
    for idx, (active_obj, show_axis, cpos, ctgt, lens, label) in enumerate(panels_spec):
        for ob in all_assets:
            ob.hide_render = ob is not active_obj
        for ao in axis_objs:
            ao.hide_render = not show_axis

        cam_data.lens = lens
        cam_obj.location = Vector(cpos)
        cam_obj.rotation_euler = (Vector(ctgt) - Vector(cpos)).to_track_quat("-Z", "Y").to_euler()
        tmp_panel = tmp_dir / f"phase2_panel_{idx}.png"
        scene.render.filepath = str(tmp_panel)
        bpy_mod.ops.render.render(write_still=True)
        raw_tile = _load_rendered_png_topdown(bpy_mod, tmp_panel)
        tiles.append(_stamp_panel_label(raw_tile, label))

    sheet = np.vstack([np.hstack([tiles[0], tiles[1]]), np.hstack([tiles[2], tiles[3]])])
    save_png_lossless(out_png, sheet)


def _print_qa_report(metrics: AssetQaMetrics, glb_path: pathlib.Path | None, glb_bytes: int | None) -> None:
    size_str = f"{glb_bytes / 1024.0:.1f} KB" if glb_bytes is not None else "N/A (self-test)"
    path_str = str(glb_path) if glb_path is not None else "in-memory"
    print(
        f"[QA] {metrics.name}: tris={metrics.tri_count} verts={metrics.vert_count} "
        f"manifold={metrics.is_manifold} vol_m3={metrics.signed_volume_m3:.6f} "
        f"bounds_min={metrics.bounds_min} bounds_max={metrics.bounds_max} "
        f"forward_plus_y={metrics.forward_plus_y:+.4f}m "
        f"(gltf_neg_z={metrics.forward_gltf_neg_z:+.4f}m) "
        f"size={size_str} path={path_str}",
        flush=True,
    )


def run_in_blender(out_dir: pathlib.Path) -> int:
    """Build all 3 Phase 2 hero assets, export packed GLBs, and render 2x2 studio sheet."""
    import bmesh
    import bpy

    t0 = time.time()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)

    hammer_part, _ = build_repair_hammer_mesh()
    bow_part, _ = build_compound_bow_mesh()
    arrow_part, _ = build_arrow_mesh()

    hammer_qa = verify_mesh_part(hammer_part)
    bow_qa = verify_mesh_part(bow_part)
    arrow_qa = verify_mesh_part(arrow_part)

    hammer_atlas = synthesize_hammer_pbr_atlas(size=1024, seed=521)
    bow_atlas = synthesize_bow_pbr_atlas(size=1024, seed=617)
    arrow_atlas = synthesize_arrow_pbr_atlas(size=512, seed=809)

    with tempfile.TemporaryDirectory(prefix="frontier_phase2_") as tmp_str:
        tmp_dir = pathlib.Path(tmp_str)
        hammer_mat = _pack_pbr_material(bpy, "Mat_RepairHammer_AAA", hammer_atlas, tmp_dir)
        bow_mat = _pack_pbr_material(bpy, "Mat_CompoundBow_AAA", bow_atlas, tmp_dir)
        pin_green = _create_emissive_pin_material(bpy, "Mat_SightPin_Green", (0.16, 0.98, 0.28), strength=3.0)
        pin_amber = _create_emissive_pin_material(bpy, "Mat_SightPin_Amber", (1.00, 0.64, 0.12), strength=3.0)
        arrow_mat = _pack_pbr_material(bpy, "Mat_BroadheadArrow_AAA", arrow_atlas, tmp_dir)

        hammer_obj = _create_blender_mesh_object(bpy, bmesh, hammer_part, [hammer_mat])
        bow_obj = _create_blender_mesh_object(bpy, bmesh, bow_part, [bow_mat, pin_green, pin_amber])
        arrow_obj = _create_blender_mesh_object(bpy, bmesh, arrow_part, [arrow_mat])

        # Export GLBs cleanly BEFORE creating lights, camera, or reference axis ticks.
        hammer_glb = out_dir / "repair_hammer.glb"
        bow_glb = out_dir / "compound_bow.glb"
        arrow_glb = out_dir / "arrow.glb"

        hammer_bytes = _export_single_glb(bpy, hammer_obj, hammer_glb, jpeg_quality=80)
        bow_bytes = _export_single_glb(bpy, bow_obj, bow_glb, jpeg_quality=80)
        arrow_bytes = _export_single_glb(bpy, arrow_obj, arrow_glb, jpeg_quality=85)

        preview_png = out_dir / "phase2_weapons_preview.png"
        _render_phase2_preview_sheet(bpy, hammer_obj, bow_obj, arrow_obj, preview_png, tmp_dir)

    _print_qa_report(hammer_qa, hammer_glb, hammer_bytes)
    _print_qa_report(bow_qa, bow_glb, bow_bytes)
    _print_qa_report(arrow_qa, arrow_glb, arrow_bytes)
    print(
        f"[QA] phase2_weapons_preview.png: {PANEL_SIZE * 2}x{PANEL_SIZE * 2} "
        f"size={preview_png.stat().st_size / 1024.0:.1f} KB path={preview_png} "
        f"elapsed={time.time() - t0:.2f}s",
        flush=True,
    )
    return 0


def run_self_test() -> int:
    """Pure-CPU geometry, bounds, manifoldness, triangle-budget, and PBR texture audit."""
    t0 = time.time()
    hammer_part, h_subs = build_repair_hammer_mesh()
    bow_part, b_subs = build_compound_bow_mesh()
    arrow_part, a_subs = build_arrow_mesh()

    h_qa = verify_mesh_part(hammer_part)
    b_qa = verify_mesh_part(bow_part)
    a_qa = verify_mesh_part(arrow_part)

    # 1. Repair Hammer assertions.
    if not (2500 <= h_qa.tri_count <= 3500):
        raise AssertionError(f"RepairHammer tri_count {h_qa.tri_count} outside [2500, 3500]")
    if abs(h_qa.bounds_min[2] - (-0.130)) > 0.002 or not (0.290 <= h_qa.bounds_max[2] <= 0.302):
        raise AssertionError(f"RepairHammer Z bounds {h_qa.bounds_min[2]}..{h_qa.bounds_max[2]} unexpected")
    if abs(h_qa.bounds_max[1] - 0.085) > 0.002 or abs(h_qa.bounds_min[1] - (-0.095)) > 0.002:
        raise AssertionError(f"RepairHammer Y bounds {h_qa.bounds_min[1]}..{h_qa.bounds_max[1]} != -0.095..+0.085")

    # 2. Compound Bow assertions.
    if not (3500 <= b_qa.tri_count <= 4800):
        raise AssertionError(f"CompoundBow tri_count {b_qa.tri_count} outside [3500, 4800]")
    if abs(b_qa.bounds_min[2] - (-0.480)) > 0.004 or abs(b_qa.bounds_max[2] - 0.480) > 0.004:
        raise AssertionError(f"CompoundBow Z bounds {b_qa.bounds_min[2]}..{b_qa.bounds_max[2]} != -0.48..+0.48")
    if not (-0.180 <= b_qa.bounds_min[1] <= -0.168):
        raise AssertionError(f"CompoundBow rear string/cam min_y {b_qa.bounds_min[1]} outside [-0.180, -0.168]")

    # 3. Broadhead Arrow assertions.
    if not (800 <= a_qa.tri_count <= 1400):
        raise AssertionError(f"BroadheadArrow tri_count {a_qa.tri_count} outside [800, 1400]")
    if abs(a_qa.bounds_min[1] - (-0.390)) > 0.002 or abs(a_qa.bounds_max[1] - 0.390) > 0.002:
        raise AssertionError(f"BroadheadArrow Y bounds {a_qa.bounds_min[1]}..{a_qa.bounds_max[1]} != -0.39..+0.39")

    # 4. PBR atlas validation for all 3 assets.
    for label, atlas, sz in (
        ("hammer", synthesize_hammer_pbr_atlas(1024, 521), 1024),
        ("bow", synthesize_bow_pbr_atlas(1024, 617), 1024),
        ("arrow", synthesize_arrow_pbr_atlas(512, 809), 512),
    ):
        for k in ("albedo", "orm", "normal"):
            arr = atlas[k]
            if arr.shape != (sz, sz, 3) or not np.all(np.isfinite(arr)):
                raise AssertionError(f"Invalid {label} map '{k}': shape={arr.shape}")
            if float(arr.min()) < 0.0 or float(arr.max()) > 1.0:
                raise AssertionError(f"Out-of-range values in {label} map '{k}'")
        nrm_len = np.linalg.norm(atlas["normal"] * 2.0 - 1.0, axis=2)
        if float(nrm_len.min()) < 0.95 or float(nrm_len.max()) > 1.05:
            raise AssertionError(f"Non-unit normal map in {label}: {nrm_len.min()}..{nrm_len.max()}")

    for qa, subs in ((h_qa, h_subs), (b_qa, b_subs), (a_qa, a_subs)):
        _print_qa_report(qa, None, None)
        for s in subs:
            print(f"  - sub-part {s.name}: tris={s.tri_count} manifold={s.is_manifold}")
    print(f"[SELF-TEST] PASS: all 3 Phase 2 assets & PBR atlases verified in {time.time() - t0:.2f}s", flush=True)
    return 0


def _extract_cli_argv(raw_argv: list[str] | None = None) -> list[str]:
    argv = sys.argv[1:] if raw_argv is None else list(raw_argv)
    if "--" in argv:
        return argv[argv.index("--") + 1 :]
    return argv


def parse_args(raw_argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build Overgrown Frontier Phase 2 AAA PBR weapons/tools GLBs and preview sheet."
    )
    parser.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent,
        help="Output directory for repair_hammer.glb, compound_bow.glb, arrow.glb, and phase2_weapons_preview.png.",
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
            "Run inside Blender 5.2.4 LTS (`blender -b --factory-startup -P ... -- --out-dir <dir>`), "
            "or pass `--self-test` for pure-CPU verification."
        ) from exc
    return run_in_blender(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
