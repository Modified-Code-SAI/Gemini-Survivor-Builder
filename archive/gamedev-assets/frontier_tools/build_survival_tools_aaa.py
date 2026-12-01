"""AAA PBR Survival Tools Builder for Overgrown Frontier (Blender 5.2.4 LTS).

Self-contained headless Blender asset-authoring script that procedurally builds
two hero game-ready PBR tool GLBs plus a 2x2 studio verification sheet:
  1. felling_axe.glb  (American Hickory Felling Axe, 0.76 m)
  2. pickaxe.glb      (Forged Frontier Survival Pickaxe, 0.78 m)
  3. tools_preview.png (2x2 profile & 3/4 hero close-up inspection sheet)

Canonical Coordinate & Scale Contract (CRITICAL):
  Blender uses +Z up and exports glTF with export_yup=True, mapping:
      (x, y, z)_Blender -> (x, z, -y)_glTF
  - Origin (0, 0, 0) = exact right-hand lower grip palm center.
  - +Z_Blender -> +Y_glTF = straight UP along the handle shaft toward the head.
  - +Y_Blender -> -Z_glTF = direction the felling axe cutting edge and pickaxe
                            sharp front mining spike point.
  - +X_Blender -> +X_glTF = flat right side of the axe blade / horizontal flare
                            axis of the pickaxe mattock adze.

Usage (Blender 5.2.4 LTS headless):
  C:\\GameDev\\apps\\blender\\blender.exe -b --factory-startup ^
      -P C:\\GameDev\\assets\\library\\frontier_tools\\build_survival_tools_aaa.py ^
      -- --out-dir C:\\GameDev\\assets\\library\\frontier_tools

Pure-CPU geometry/texture verification (no Blender or GPU required):
  python build_survival_tools_aaa.py --self-test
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

# 5x3 pixel font for subtle verification-sheet panel badges (no PIL dependency).
FONT_5X3: dict[str, tuple[str, ...]] = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "A": ("010", "101", "111", "101", "101"),
    "C": ("111", "100", "100", "100", "111"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "K": ("101", "110", "100", "110", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "O": ("111", "101", "101", "101", "111"),
    "P": ("111", "101", "111", "100", "100"),
    "R": ("110", "101", "110", "101", "101"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "+": ("000", "010", "111", "010", "000"),
    "-": ("000", "000", "111", "000", "000"),
    "/": ("001", "001", "010", "100", "100"),
    " ": ("000", "000", "000", "000", "000"),
}


@dataclass(frozen=True)
class MeshPart:
    """Watertight indexed mesh sub-part with per-loop UVs and sharp crease edges."""

    name: str
    verts: np.ndarray  # (V, 3) float64 in Blender coordinates
    faces: list[tuple[int, ...]]  # list of quad/tri vertex-index tuples
    loop_uvs: list[list[tuple[float, float]]]  # matching UV tuple per face loop
    sharp_edges: set[tuple[int, int]]  # undirected sorted vertex-index edge pairs


@dataclass(frozen=True)
class ToolSpecMetrics:
    """Quantitative QA metrics reported for each exported tool."""

    name: str
    vert_count: int
    face_count: int
    tri_count: int
    bounds_min: tuple[float, float, float]
    bounds_max: tuple[float, float, float]
    cutting_edge_plus_y: float
    cutting_edge_gltf_neg_z: float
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


# =============================================================================
# 2. Procedural 1024x1024 PBR Texture Atlas Synthesis (Pure NumPy)
# =============================================================================


def _value_noise_2d(
    u: np.ndarray,
    v: np.ndarray,
    res_u: int,
    res_v: int,
    seed: int,
) -> np.ndarray:
    """Fast tileable bilinear value noise in [0, 1]."""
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
    return ((c00 * (1.0 - wx) + c10 * wx) * (1.0 - wy) + (c01 * (1.0 - wx) + c11 * wx) * wy).astype(
        np.float32
    )


def _fbm_2d(
    u: np.ndarray,
    v: np.ndarray,
    base_u: int,
    base_v: int,
    octaves: int,
    seed: int,
) -> np.ndarray:
    """Multi-octave fractal Brownian motion value noise normalized to [0, 1]."""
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


def _hammered_dimples(
    u: np.ndarray,
    v: np.ndarray,
    cells_u: int,
    cells_v: int,
    seed: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Tileable smooth Voronoi dimple height & cell-edge ridge mask for forged iron."""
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

    # Concave hammered scallop inside each dimple, raised ridge where cells meet.
    dimple_h = np.clip(f1 / 0.72, 0.0, 1.0) ** 1.65
    ridge = 1.0 - _smoothstep(0.02, 0.14, f2 - f1)
    return dimple_h.astype(np.float32), ridge.astype(np.float32)


def _height_to_opengl_normal_quadrant(height_td: np.ndarray, strength: float) -> np.ndarray:
    """Convert top-down quadrant height map to OpenGL (+X, +Y, +Z) tangent normal RGB."""
    # Row 0 is top (v = 1), row H-1 is bottom (v = 0).
    # +col = +U, -row = +V -> dh/du = right - left, dh/dv = up - down = row[r-1] - row[r+1].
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


def synthesize_tool_pbr_atlas(size: int = TEXTURE_SIZE, seed: int = 409) -> dict[str, np.ndarray]:
    """Synthesize top-down 1024x1024 Albedo (sRGB), ORM (linear), and Normal (OpenGL +Y).

    UV Atlas Layout (25 px solid gutter margin inside every quadrant):
      - Bottom-Left  (u in [0.00, 0.50], v in [0.00, 0.50]): American Hickory + Dark Eye Wedge
      - Bottom-Right (u in [0.50, 1.00], v in [0.00, 0.50]): Worn Stitched Dark Leather Grip
      - Top-Left     (u in [0.00, 0.50], v in [0.50, 1.00]): Dark Forged Hammered Steel & Collar
      - Top-Right    (u in [0.50, 1.00], v in [0.50, 1.00]): Forged Scale -> Honed Polished Bevel
    """
    if size % 2 != 0 or size < 256:
        raise ValueError(f"Texture size must be even and >= 256, got {size}")
    half = size // 2

    # Local top-down coordinates per quadrant: row 0 -> lv = 1.0, row half-1 -> lv = 0.0.
    lu_1d = (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    lv_1d = 1.0 - (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    lu, lv = np.meshgrid(lu_1d, lv_1d)

    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # -------------------------------------------------------------------------
    # Quadrant A (Bottom-Left: row half..size, col 0..half): American Hickory
    # -------------------------------------------------------------------------
    warp_u = _fbm_2d(lu, lv, 6, 4, 4, seed + 11)
    warp_v = _fbm_2d(lu, lv, 4, 3, 3, seed + 23)
    fine_fiber = _fbm_2d(lu, lv, 64, 8, 4, seed + 37)
    pores = _value_noise_2d(lu, lv, 256, 28, seed + 51)
    patina = _fbm_2d(lu, lv, 6, 6, 3, seed + 67)

    # Cathedral growth rings stretched longitudinally along lv (handle axis).
    ring_coord = (lu * 7.5 + 1.35 * warp_u) + 0.32 * np.sin((lv + 0.4 * warp_v) * math.pi * 2.4)
    ring_wave = 0.5 + 0.5 * np.sin(ring_coord * math.pi * 2.0)
    latewood = (ring_wave ** 2.35).astype(np.float32)

    # Honey-tan earlywood to warm seasoned walnut-hickory latewood.
    c_early = np.array([0.52, 0.345, 0.195], dtype=np.float32)
    c_late = np.array([0.245, 0.145, 0.078], dtype=np.float32)
    wood_col = c_early[None, None, :] * (1.0 - latewood[:, :, None]) + c_late[None, None, :] * latewood[:, :, None]
    wood_col *= (0.86 + 0.24 * fine_fiber[:, :, None] - 0.14 * (pores < 0.14).astype(np.float32)[:, :, None])

    # Subtle darkened hand-oil patina & upper-neck soot/scuff wear.
    grip_oil = np.exp(-(((lv - 0.28) / 0.18) ** 2)).astype(np.float32)
    neck_scuff = _smoothstep(0.68, 0.86, lv) * (0.35 + 0.65 * patina)
    wood_col *= (1.0 - 0.16 * grip_oil[:, :, None] - 0.20 * neck_scuff[:, :, None])

    wood_h = (0.35 * (1.0 - latewood) + 0.45 * fine_fiber - 0.22 * (pores < 0.14).astype(np.float32)).astype(
        np.float32
    )
    wood_ao = np.clip(0.86 + 0.14 * (1.0 - latewood) - 0.10 * (pores < 0.14).astype(np.float32), 0.58, 1.0)
    wood_rough = np.clip(
        0.52 + 0.10 * latewood - 0.11 * grip_oil + 0.08 * (pores < 0.14).astype(np.float32),
        0.34,
        0.74,
    )

    # Sub-band lv >= 0.84 (global v in [0.42, 0.50]): darker charred hardwood eye wedge end-grain.
    wedge_mask = _smoothstep(0.835, 0.855, lv)
    end_grain = _fbm_2d(lu, lv, 32, 32, 4, seed + 83)
    wedge_col = np.array([0.135, 0.082, 0.048], dtype=np.float32)[None, None, :] * (
        0.72 + 0.52 * end_grain[:, :, None]
    )
    wood_col = wood_col * (1.0 - wedge_mask[:, :, None]) + wedge_col * wedge_mask[:, :, None]
    wood_h = wood_h * (1.0 - wedge_mask) + (0.55 * end_grain) * wedge_mask
    wood_rough = wood_rough * (1.0 - wedge_mask) + (0.66 + 0.12 * (1.0 - end_grain)) * wedge_mask
    wood_ao = wood_ao * (1.0 - wedge_mask) + (0.72 + 0.20 * end_grain) * wedge_mask

    albedo[half:, :half] = np.clip(wood_col, 0.02, 0.96)
    orm[half:, :half] = np.dstack([wood_ao, wood_rough, np.zeros_like(wood_ao)])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(wood_h, strength=4.2)

    # -------------------------------------------------------------------------
    # Quadrant B (Bottom-Right: row half..size, col half..size): Stitched Leather
    # -------------------------------------------------------------------------
    hide_pebble, pebble_ridge = _hammered_dimples(lu, lv, 46, 46, seed + 109)
    hide_macro = _fbm_2d(lu, lv, 8, 8, 4, seed + 127)
    crease_n = _fbm_2d(lu, lv, 18, 28, 3, seed + 149)

    # Wrap seam bands matching 7.5 helical leather wrap turns across grip UV range [0.06..0.94].
    wrap_phase = np.mod((lv - 0.06) / 0.88 * 7.5, 1.0)
    seam_groove = (np.exp(-((wrap_phase / 0.055) ** 2)) + np.exp(-(((1.0 - wrap_phase) / 0.045) ** 2))).astype(
        np.float32
    )
    seam_groove = np.clip(seam_groove, 0.0, 1.0)
    edge_rub = np.exp(-(((wrap_phase - 0.16) / 0.11) ** 2)).astype(np.float32)

    # Waxed-linen saddle stitches tucked parallel to each strip edge.
    stitch_band = np.exp(-(((wrap_phase - 0.11) / 0.020) ** 2)).astype(np.float32)
    stitch_dash = _smoothstep(0.35, 0.58, np.sin(lu * math.pi * 64.0) * 0.5 + 0.5)
    stitch_mask = np.clip(stitch_band * stitch_dash, 0.0, 1.0)

    c_leather_dark = np.array([0.115, 0.068, 0.044], dtype=np.float32)
    c_leather_worn = np.array([0.235, 0.145, 0.092], dtype=np.float32)
    c_thread = np.array([0.46, 0.37, 0.25], dtype=np.float32)

    wear_w = np.clip(0.32 * hide_macro + 0.42 * edge_rub + 0.20 * (1.0 - hide_pebble), 0.0, 1.0)
    leather_col = c_leather_dark[None, None, :] * (1.0 - wear_w[:, :, None]) + c_leather_worn[None, None, :] * wear_w[
        :, :, None
    ]
    leather_col *= (1.0 - 0.52 * seam_groove[:, :, None] - 0.14 * pebble_ridge[:, :, None])
    leather_col = leather_col * (1.0 - stitch_mask[:, :, None]) + c_thread[None, None, :] * stitch_mask[:, :, None]

    leather_h = (
        0.48 * (1.0 - 0.65 * seam_groove)
        + 0.20 * (1.0 - hide_pebble)
        + 0.14 * crease_n
        + 0.26 * stitch_mask
    ).astype(np.float32)
    leather_ao = np.clip(0.92 - 0.46 * seam_groove - 0.14 * pebble_ridge + 0.06 * stitch_mask, 0.32, 1.0)
    leather_rough = np.clip(
        0.64 - 0.18 * edge_rub + 0.16 * seam_groove + 0.08 * (1.0 - hide_macro) + 0.14 * stitch_mask,
        0.38,
        0.86,
    )

    albedo[half:, half:] = np.clip(leather_col, 0.015, 0.92)
    orm[half:, half:] = np.dstack([leather_ao, leather_rough, np.zeros_like(leather_ao)])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(leather_h, strength=5.4)

    # -------------------------------------------------------------------------
    # Quadrant C (Top-Left: row 0..half, col 0..half): Dark Forged Hammered Steel
    # -------------------------------------------------------------------------
    dimple_c, ridge_c = _hammered_dimples(lu, lv, 14, 14, seed + 191)
    dimple_f, _ = _hammered_dimples(lu, lv, 34, 34, seed + 211)
    scale_pit = _fbm_2d(lu, lv, 24, 24, 4, seed + 229)
    oxide_n = _fbm_2d(lu, lv, 10, 10, 4, seed + 241)
    scratch_c = _fbm_2d(lu, lv, 48, 8, 3, seed + 257)

    c_scale = np.array([0.115, 0.122, 0.132], dtype=np.float32)
    c_iron = np.array([0.235, 0.248, 0.265], dtype=np.float32)
    c_oxide = np.array([0.195, 0.132, 0.095], dtype=np.float32)

    burnish = np.clip(0.55 * ridge_c + 0.35 * dimple_c + 0.22 * scratch_c - 0.25 * (1.0 - scale_pit), 0.0, 1.0)
    oxide_w = _smoothstep(0.56, 0.82, oxide_n) * (1.0 - 0.65 * ridge_c)
    forged_col = c_scale[None, None, :] * (1.0 - burnish[:, :, None]) + c_iron[None, None, :] * burnish[:, :, None]
    forged_col = forged_col * (1.0 - 0.42 * oxide_w[:, :, None]) + c_oxide[None, None, :] * (
        0.42 * oxide_w[:, :, None]
    )

    # Slightly brighter burnished iron sub-band at lv <= 0.16 for collar rivets.
    rivet_band = 1.0 - _smoothstep(0.14, 0.18, lv)
    forged_col = forged_col * (1.0 - 0.35 * rivet_band[:, :, None]) + np.array(
        [0.42, 0.43, 0.45], dtype=np.float32
    )[None, None, :] * (0.35 * rivet_band[:, :, None])

    forged_h = (0.48 * dimple_c + 0.22 * dimple_f + 0.22 * scale_pit + 0.14 * ridge_c).astype(np.float32)
    forged_ao = np.clip(0.72 + 0.28 * dimple_c - 0.12 * (1.0 - scale_pit), 0.45, 1.0)
    forged_rough = np.clip(
        0.64 - 0.22 * burnish + 0.14 * oxide_w - 0.14 * rivet_band,
        0.30,
        0.82,
    )
    forged_metal = np.clip(0.84 + 0.11 * burnish - 0.22 * oxide_w + 0.06 * rivet_band, 0.58, 0.96)

    albedo[:half, :half] = np.clip(forged_col, 0.03, 0.95)
    orm[:half, :half] = np.dstack([forged_ao, forged_rough, forged_metal])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(forged_h, strength=5.0)

    # -------------------------------------------------------------------------
    # Quadrant D (Top-Right: row 0..half, col half..size): Forged -> Honed Bevel
    # -------------------------------------------------------------------------
    dimple_d, ridge_d = _hammered_dimples(lu, lv, 14, 16, seed + 307)
    pit_d = _fbm_2d(lu, lv, 26, 26, 4, seed + 317)
    oxide_d = _fbm_2d(lu, lv, 9, 9, 4, seed + 331)

    # Hand-forged organic wavy grind line around lv ~ 0.62 -> bright honed steel toward lv = 1.0!
    grind_jitter = (_fbm_2d(lu, np.full_like(lv, 0.5), 10, 2, 3, seed + 353) - 0.5) * 0.075
    bevel_mask = _smoothstep(0.56, 0.66, lv + grind_jitter)
    polish_mask = _smoothstep(0.72, 0.90, lv + grind_jitter * 0.5)

    # Directional whetstone grinding striations running across the sharpened bevel.
    grind_fine = _fbm_2d(lu, lv, 12, 140, 3, seed + 373)
    grind_micro = _value_noise_2d(lu, lv, 18, 256, seed + 389)
    chopping_nicks = _smoothstep(0.84, 0.96, _value_noise_2d(lu, lv, 48, 8, seed + 401)) * _smoothstep(
        0.88, 0.97, lv
    )

    # Base forged dark scale matching Quadrant C seamlessly.
    burn_d = np.clip(0.52 * ridge_d + 0.34 * dimple_d + 0.20 * pit_d, 0.0, 1.0)
    ox_d = _smoothstep(0.58, 0.84, oxide_d) * (1.0 - 0.65 * ridge_d)
    dark_body = c_scale[None, None, :] * (1.0 - burn_d[:, :, None]) + c_iron[None, None, :] * burn_d[:, :, None]
    dark_body = dark_body * (1.0 - 0.38 * ox_d[:, :, None]) + c_oxide[None, None, :] * (0.38 * ox_d[:, :, None])

    # Gleaming honed high-carbon steel bevel.
    c_ground = np.array([0.62, 0.65, 0.69], dtype=np.float32)
    c_honed = np.array([0.81, 0.835, 0.87], dtype=np.float32)
    steel_col = c_ground[None, None, :] * (1.0 - polish_mask[:, :, None]) + c_honed[None, None, :] * polish_mask[
        :, :, None
    ]
    steel_col *= (0.88 + 0.18 * grind_fine[:, :, None] + 0.08 * (grind_micro[:, :, None] - 0.5))
    steel_col *= (1.0 - 0.22 * chopping_nicks[:, :, None])

    head_col = dark_body * (1.0 - bevel_mask[:, :, None]) + steel_col * bevel_mask[:, :, None]

    head_h_forged = 0.52 * dimple_d + 0.28 * pit_d + 0.16 * ridge_d
    head_h_honed = 0.58 + 0.09 * (grind_fine - 0.5) + 0.06 * (grind_micro - 0.5) - 0.18 * chopping_nicks
    head_h = (head_h_forged * (1.0 - bevel_mask) + head_h_honed * bevel_mask).astype(np.float32)

    head_ao = np.clip(
        (0.72 + 0.26 * dimple_d) * (1.0 - bevel_mask) + (0.95 - 0.18 * chopping_nicks) * bevel_mask,
        0.48,
        1.0,
    )
    head_rough = np.clip(
        (0.64 - 0.20 * burn_d + 0.12 * ox_d) * (1.0 - bevel_mask)
        + (0.30 - 0.11 * polish_mask + 0.08 * (1.0 - grind_fine) + 0.14 * chopping_nicks) * bevel_mask,
        0.16,
        0.80,
    )
    head_metal = np.clip(
        (0.84 + 0.10 * burn_d - 0.20 * ox_d) * (1.0 - bevel_mask) + (0.95 + 0.03 * polish_mask) * bevel_mask,
        0.60,
        0.98,
    )

    albedo[:half, half:] = np.clip(head_col, 0.03, 0.96)
    orm[:half, half:] = np.dstack([head_ao, head_rough, head_metal])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(head_h, strength=4.6)

    return {
        "albedo": albedo,
        "orm": orm,
        "normal": normal,
    }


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
) -> MeshPart:
    """Build a watertight, outward-wound quad tube with closed end-caps and seamless loop UVs.

    Each ring in `rings` has shape (N_seg, 3) ordered counter-clockwise around the local
    forward tangent +T (from ring i toward ring i+1) so quad (i,j)->(i,j+1)->(i+1,j+1)->(i+1,j)
    faces strictly outward.
    """
    n_rings = len(rings)
    if n_rings < 2:
        raise ValueError(f"Tube '{name}' requires at least 2 rings")
    n_seg = int(rings[0].shape[0])
    if n_seg < 3:
        raise ValueError(f"Tube '{name}' requires at least 3 segments per ring")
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

    # Main quad loft strips.
    for i in range(n_rings - 1):
        r0 = i * n_seg
        r1 = (i + 1) * n_seg
        v0 = float(v_per_ring[i])
        v1 = float(v_per_ring[i + 1])
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            a = r0 + j
            b = r0 + jn
            c = r1 + jn
            d = r1 + j
            faces.append((a, b, c, d))
            ua = u_steps[j]
            ub = u_steps[j + 1]
            loop_uvs.append([(ua, v0), (ub, v0), (ub, v1), (ua, v1)])
            if j in sharp_col_set:
                sharp_edges.add(_edge_key(a, d))

    # Ring crease loops.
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


def _build_rivet_dome(
    name: str,
    center: tuple[float, float, float],
    normal_x_sign: float,
    radius: float,
    height: float,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
) -> MeshPart:
    """Build a small watertight forged dome rivet stud mounted on a +/-X collar flank."""
    cx, cy, cz = center
    n_seg = 10
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    # Local basis (U, V, T) with T = (normal_x_sign, 0, 0), U x V = T.
    # If T = (+1, 0, 0): U = (0, 1, 0), V = (0, 0, 1) -> U x V = (+1, 0, 0).
    # If T = (-1, 0, 0): U = (0, -1, 0), V = (0, 0, 1) -> U x V = (-1, 0, 0).
    rings: list[np.ndarray] = []
    profile = [
        (-0.0008, radius * 1.00),
        (0.0002, radius * 1.00),
        (height * 0.55, radius * 0.82),
        (height * 0.92, radius * 0.42),
    ]
    v_list: list[float] = []
    v0, v1 = v_range
    for k, (h_off, rad) in enumerate(profile):
        pts = np.zeros((n_seg, 3), dtype=np.float64)
        pts[:, 0] = cx + normal_x_sign * h_off
        pts[:, 1] = cy + normal_x_sign * rad * np.cos(thetas)
        pts[:, 2] = cz + rad * np.sin(thetas)
        rings.append(pts)
        v_list.append(v0 + (v1 - v0) * (k / float(len(profile) - 1)))

    end_pt = np.array([cx + normal_x_sign * height, cy, cz], dtype=np.float64)
    start_pt = np.array([cx - normal_x_sign * 0.0008, cy, cz], dtype=np.float64)
    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=u_range,
        v_per_ring=v_list,
        sharp_rings={1},
        cap_start=True,
        cap_end=True,
        cap_start_center=start_pt,
        cap_end_center=end_pt,
    )


def _merge_parts(parts: list[MeshPart], name: str) -> MeshPart:
    """Combine multiple watertight MeshPart sub-parts into one indexed mesh."""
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


def verify_mesh_part(part: MeshPart) -> ToolSpecMetrics:
    """Verify manifoldness, positive signed volume, UVs, triangle count, and bounds."""
    verts = part.verts
    if not np.all(np.isfinite(verts)):
        raise ValueError(f"Non-finite vertex coordinates detected in '{part.name}'")

    half_edge_counts: dict[tuple[int, int], int] = {}
    tri_count = 0
    signed_vol_6 = 0.0

    for f_idx, face in enumerate(part.faces):
        k = len(face)
        if k < 3:
            raise ValueError(f"Degenerate face {f_idx} with {k} vertices in '{part.name}'")
        if len(part.loop_uvs[f_idx]) != k:
            raise ValueError(f"UV count mismatch on face {f_idx} in '{part.name}'")
        for u, v in part.loop_uvs[f_idx]:
            if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
                raise ValueError(f"UV ({u:.4f}, {v:.4f}) out of [0, 1] in '{part.name}'")
        for i in range(k):
            he = (face[i], face[(i + 1) % k])
            half_edge_counts[he] = half_edge_counts.get(he, 0) + 1
        # Fan triangulation for volume and triangle count.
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
    return ToolSpecMetrics(
        name=part.name,
        vert_count=int(verts.shape[0]),
        face_count=len(part.faces),
        tri_count=tri_count,
        bounds_min=(round(float(bmin[0]), 4), round(float(bmin[1]), 4), round(float(bmin[2]), 4)),
        bounds_max=(round(float(bmax[0]), 4), round(float(bmax[1]), 4), round(float(bmax[2]), 4)),
        cutting_edge_plus_y=round(max_y, 4),
        cutting_edge_gltf_neg_z=round(-max_y, 4),
        signed_volume_m3=signed_vol_6 / 6.0,
        is_manifold=is_manifold,
    )


# =============================================================================
# 4. Tool 1 Geometry: American Hickory Felling Axe (0.76 m)
# =============================================================================


def _axe_haft_section(z: float) -> tuple[float, float, float, float]:
    """Return (y_center, rx, ry_front, ry_back) along the ergonomic S-curved hickory haft.

    Guarantees y_center(0.0) == 0.0 so the right-hand lower grip sits cleanly at (0, 0, 0).
    """
    z_knots = [-0.180, -0.168, -0.150, -0.115, -0.060, 0.000, 0.090, 0.220, 0.340, 0.430, 0.475, 0.576]
    y_knots = [0.009, 0.008, 0.004, -0.005, -0.004, 0.000, 0.004, 0.011, 0.008, 0.001, 0.000, 0.000]
    rx_knots = [0.0135, 0.0168, 0.0170, 0.0144, 0.0139, 0.0138, 0.0138, 0.0136, 0.0142, 0.0155, 0.0158, 0.0146]
    ryf_knots = [0.0255, 0.0320, 0.0280, 0.0212, 0.0204, 0.0205, 0.0208, 0.0212, 0.0225, 0.0265, 0.0285, 0.0278]
    ryb_knots = [0.0195, 0.0235, 0.0220, 0.0200, 0.0198, 0.0200, 0.0202, 0.0205, 0.0218, 0.0258, 0.0280, 0.0274]

    yc = _pchip_eval(z_knots, y_knots, z)
    rx = _pchip_eval(z_knots, rx_knots, z)
    ry_f = _pchip_eval(z_knots, ryf_knots, z)
    ry_b = _pchip_eval(z_knots, ryb_knots, z)
    return yc, rx, ry_f, ry_b


def _oval_haft_ring(
    z: float,
    y_center: float,
    rx: float,
    ry_front: float,
    ry_back: float,
    n_seg: int,
    radial_offset: float = 0.0,
    teardrop_taper: float = 0.08,
) -> np.ndarray:
    """Create one counter-clockwise oval/teardrop cross-section ring in the XY plane at height z."""
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    pts = np.zeros((n_seg, 3), dtype=np.float64)
    for j, th in enumerate(thetas):
        ct = math.cos(th)
        st = math.sin(th)
        # Subtly narrower front (+Y) edge like a real lathe-turned American hickory haft.
        rx_eff = (rx + radial_offset) * (1.0 - teardrop_taper * st)
        ry_eff = (ry_front if st >= 0.0 else ry_back) + radial_offset
        pts[j, 0] = rx_eff * ct
        pts[j, 1] = y_center + ry_eff * st
        pts[j, 2] = z
    return pts


def _build_felling_axe_haft() -> MeshPart:
    """Ergonomic S-curved oval American hickory haft (z = -0.180..+0.576 m)."""
    z_samples = [
        -0.1800,
        -0.1755,
        -0.1680,
        -0.1560,
        -0.1400,
        -0.1180,
        -0.0950,
        -0.0650,
        -0.0300,
        0.0000,
        0.0350,
        0.0750,
        0.1150,
        0.1600,
        0.2100,
        0.2600,
        0.3100,
        0.3600,
        0.4050,
        0.4350,
        0.4600,
        0.4820,
        0.5200,
        0.5620,
        0.5720,
        0.5760,
    ]
    n_seg = 18
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for k, z in enumerate(z_samples):
        yc, rx, ry_f, ry_b = _axe_haft_section(z)
        if k == 0:
            # Clean chamfered fawn's-foot pommel base rim.
            rx *= 0.80
            ry_f *= 0.82
            ry_b *= 0.82
        elif k == len(z_samples) - 1:
            # Clean beveled eye-crown top lip.
            rx *= 0.86
            ry_f *= 0.88
            ry_b *= 0.88
        rings.append(_oval_haft_ring(z, yc, rx, ry_f, ry_b, n_seg))
        t_v = (z - z_samples[0]) / (z_samples[-1] - z_samples[0])
        v_coords.append(0.03 + 0.37 * t_v)

    return _loft_closed_tube(
        name="Axe_Hickory_Haft",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={0, len(z_samples) - 1},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.009, -0.1800], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0, 0.5760], dtype=np.float64),
    )


def _build_eye_wedge(
    name: str,
    z_base: float,
    z_top: float,
    hx: float,
    hy: float,
) -> MeshPart:
    """Dark hardwood eye wedge capping the top of the handle inside the forged eye."""
    n_seg = 12
    z_levels = [z_base, z_base + 0.003, z_top - 0.0018, z_top]
    scales = [1.00, 1.00, 0.94, 0.72]
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for idx, (z, sc) in enumerate(zip(z_levels, scales)):
        pts = np.zeros((n_seg, 3), dtype=np.float64)
        # Rounded-rectangle wedge silhouette (superellipse exponent ~ 0.7).
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            pts[j, 0] = math.copysign(abs(ct) ** 0.75, ct) * hx * sc
            pts[j, 1] = math.copysign(abs(st) ** 0.75, st) * hy * sc
            pts[j, 2] = z
        rings.append(pts)
        v_coords.append(0.435 + 0.040 * (idx / float(len(z_levels) - 1)))

    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=(0.05, 0.44),
        v_per_ring=v_coords,
        sharp_rings={2, 3},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.0, z_base], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0, z_top], dtype=np.float64),
    )


def _build_leather_grip_wrap(
    name: str,
    section_fn: Any,
    z_start: float = -0.110,
    z_end: float = 0.090,
    turns: float = 7.5,
) -> MeshPart:
    """Sculpted helical dark leather grip wrap hugging the oval haft (z = -0.11..+0.09 m)."""
    n_rings = 30
    n_seg = 18
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    z_vals = np.linspace(z_start, z_end, n_rings)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []

    for i, z in enumerate(z_vals):
        t = (z - z_start) / (z_end - z_start)
        yc, rx, ry_f, ry_b = section_fn(float(z))
        # Taper cleanly into wood at top/bottom cinch collars so zero gap is visible.
        if i == 0 or i == n_rings - 1:
            base_thick = -0.0005
            rib_amp = 0.0
        elif i == 1 or i == n_rings - 2:
            base_thick = 0.0020
            rib_amp = 0.0002
        else:
            env = _smoothstep_scalar(0.04, 0.10, t) * (1.0 - _smoothstep_scalar(0.90, 0.96, t))
            base_thick = 0.0014 + 0.0004 * env
            rib_amp = 0.0012 * env

        pts = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            # Helical overlapping leather strip ridge profile.
            phi = turns * t + th / (2.0 * math.pi)
            saw = phi - math.floor(phi)
            bulge = (math.sin(math.pi * saw) ** 0.72) * (0.72 + 0.28 * saw)
            r_off = base_thick + rib_amp * bulge
            rx_eff = (rx + r_off) * (1.0 - 0.06 * st)
            ry_eff = (ry_f if st >= 0.0 else ry_b) + r_off
            pts[j, 0] = rx_eff * ct
            pts[j, 1] = yc + ry_eff * st
            pts[j, 2] = float(z)
        rings.append(pts)
        v_coords.append(0.03 + 0.44 * t)

    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=(0.53, 0.97),
        v_per_ring=v_coords,
        sharp_rings={1, n_rings - 2},
        cap_start=True,
        cap_end=True,
    )


def _build_overstrike_collar_and_rivets() -> list[MeshPart]:
    """Darkened riveted forged-iron overstrike guard protecting the neck (z = +0.43..+0.478 m)."""
    z_profile = [
        (0.4300, -0.0006),
        (0.4318, 0.0024),
        (0.4360, 0.0027),
        (0.4460, 0.0028),
        (0.4560, 0.0029),
        (0.4660, 0.0031),
        (0.4730, 0.0034),
        (0.4775, 0.0030),
        (0.4785, -0.0005),
    ]
    n_seg = 20
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for k, (z, thick) in enumerate(z_profile):
        yc, rx, ry_f, ry_b = _axe_haft_section(z)
        rings.append(_oval_haft_ring(z, yc, rx, ry_f, ry_b, n_seg, radial_offset=thick, teardrop_taper=0.06))
        t = (z - 0.4300) / (0.4785 - 0.4300)
        v_coords.append(0.62 + 0.34 * t)

    collar = _loft_closed_tube(
        name="Axe_Overstrike_Collar",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={1, 2, 6, 7},
        cap_start=True,
        cap_end=True,
    )

    parts: list[MeshPart] = [collar]
    # 4 hand-peened forged dome rivets (2 stacked on +X flank, 2 on -X flank).
    for side_label, x_sign in (("R", 1.0), ("L", -1.0)):
        for r_idx, z_r in enumerate((0.444, 0.463)):
            yc, rx, _, _ = _axe_haft_section(z_r)
            surf_x = x_sign * (rx + 0.0026)
            rivet = _build_rivet_dome(
                name=f"Axe_Collar_Rivet_{side_label}_{r_idx}",
                center=(surf_x, yc + 0.004, z_r),
                normal_x_sign=x_sign,
                radius=0.0036,
                height=0.0022,
                u_range=(0.06, 0.44),
                v_range=(0.52, 0.58),
            )
            parts.append(rivet)
    return parts


def _build_felling_axe_head() -> MeshPart:
    """Forged single-bit American felling axe head with tapered convex cheeks & honed bit.

    Specifications:
      - Poll on -Y_Blender at y = -0.055 m (flat hammered rear face)
      - Thick forged eye around shaft at x = +/-0.024 m, z = +0.475..+0.565 m
      - Smoothly thinning convex cheeks sweeping down into classic curved felling beard
      - Convex honed steel cutting edge reaching y = +0.155 m (z_glTF = -0.155 m)
        with razor-clean thin bevel (x = +/-0.002 m at edge).
    """
    # Cross-section loop around (X, Z) slice at each longitudinal station moving +Y:
    # Local frame (U, V, T) = (+X, +Z, +Y) is NOT right-handed (+X x +Z = -Y)!
    # Use (U, V, T) = (+Z, +X, +Y) so U x V = +Z x +X = +Y (strictly outward winding!).
    # Parameterize angle around loop starting at top spine (+Z, x=0) -> right cheek (+X) ->
    # bottom beard (-Z, x=0) -> left cheek (-X).
    # Each loop has 20 points:
    #   0: top-center (x=0, z_top)
    #   1: top-right bevel (x=+top_w, z_top - top_ch)
    #   2..8: right cheek flank descending from top to bottom (+X)
    #   9: bottom-right bevel (x=+bot_w, z_bot + bot_ch)
    #   10: bottom-center (x=0, z_bot)
    #   11: bottom-left bevel (x=-bot_w, z_bot + bot_ch)
    #   12..18: left cheek flank ascending from bottom to top (-X)
    #   19: top-left bevel (x=-top_w, z_top - top_ch)
    #
    # Verify winding at top-right (0 -> 1 goes (+X, -Z), next ring goes +Y):
    #   (p_{i,1} - p_{i,0}) x (p_{i+1,0} - p_{i,0}) = (+X) x (+Y) = +Z (OUTWARD!!).
    # Verify winding on right cheek (going -Z, next ring +Y):
    #   (-Z) x (+Y) = +X (OUTWARD!!).
    # Guaranteed 100% outward-pointing normals!

    # (y_center_ref, z_bot, z_top, hx_max, curve_amt, cheek_crown, uv_v)
    stations: list[tuple[float, float, float, float, float, float, float]] = [
        (-0.0550, 0.4875, 0.5525, 0.0172, 0.0000, 0.04, 0.540),  # 0: flat poll face rim
        (-0.0522, 0.4830, 0.5570, 0.0205, 0.0000, 0.06, 0.552),  # 1: poll bevel shoulder
        (-0.0420, 0.4795, 0.5610, 0.0218, 0.0000, 0.08, 0.575),  # 2: poll-to-eye neck
        (-0.0240, 0.4765, 0.5635, 0.0234, 0.0000, 0.12, 0.605),  # 3: rear eye wall
        (0.0000, 0.4750, 0.5650, 0.0240, 0.0000, 0.14, 0.640),  # 4: eye center (exact x=+/-0.024)
        (0.0220, 0.4755, 0.5650, 0.0232, 0.0000, 0.14, 0.672),  # 5: front eye wall
        (0.0400, 0.4765, 0.5648, 0.0206, 0.0010, 0.18, 0.700),  # 6: forged throat waist
        (0.0600, 0.4730, 0.5658, 0.0168, 0.0025, 0.24, 0.730),  # 7: upper cheek taper
        (0.0800, 0.4650, 0.5675, 0.0135, 0.0045, 0.28, 0.758),  # 8: beard sweep start
        (0.1000, 0.4535, 0.5698, 0.0106, 0.0072, 0.28, 0.785),  # 9: mid high-centerline cheek
        (0.1180, 0.4435, 0.5724, 0.0082, 0.0100, 0.24, 0.812),  # 10: lower cheek
        (0.1320, 0.4375, 0.5746, 0.0064, 0.0124, 0.18, 0.842),  # 11: forged->ground bevel line!
        (0.1430, 0.4342, 0.5762, 0.0044, 0.0140, 0.12, 0.885),  # 12: primary honed bevel
        (0.1505, 0.4326, 0.5772, 0.0028, 0.0150, 0.06, 0.925),  # 13: secondary honed bevel
        (0.1536, 0.4320, 0.5776, 0.0020, 0.0155, 0.02, 0.952),  # 14: edge shoulder (x=+/-0.002)
        (0.1550, 0.4320, 0.5776, 0.00045, 0.0155, 0.00, 0.972),  # 15: razor cutting edge apex (y=+0.155)
    ]

    flank_s = np.linspace(0.84, -0.84, 7)  # +1 = top spine, -1 = bottom beard
    rings: list[np.ndarray] = []
    v_coords: list[float] = []

    for y_ref, z_bot, z_top, hx_max, curve_amt, crown, uv_v in stations:
        z_mid = 0.5 * (z_bot + z_top)
        hz = 0.5 * (z_top - z_bot)
        # Bevel corner insets scale cleanly with cheek thickness so zero self-intersection at edge.
        edge_bevel_w = hx_max * (0.76 if hx_max > 0.006 else 0.72)
        edge_bevel_z = min(0.0032, hz * 0.08, hx_max * 0.45)

        pts = np.zeros((20, 3), dtype=np.float64)

        def _y_at_u(u_z: float) -> float:
            # Convex curved cutting edge arc: peaks at belly u_z = 0, sweeps back at heel & toe.
            return y_ref - curve_amt * (u_z * u_z)

        def _x_at_u(u_z: float) -> float:
            # Convex "high-centerline" splitting cheeks fuller along mid-chord.
            return hx_max * ((1.0 - crown) + crown * math.cos(0.5 * math.pi * u_z))

        # 0: top spine center
        pts[0] = (0.0, _y_at_u(1.0), z_top)
        # 1: top-right chamfer corner
        pts[1] = (edge_bevel_w, _y_at_u(0.95), z_top - edge_bevel_z)
        # 2..8: right cheek flank (+X)
        for k, uz in enumerate(flank_s):
            pts[2 + k] = (_x_at_u(float(uz)), _y_at_u(float(uz)), z_mid + hz * float(uz))
        # 9: bottom-right chamfer corner
        pts[9] = (edge_bevel_w, _y_at_u(-0.95), z_bot + edge_bevel_z)
        # 10: bottom beard center
        pts[10] = (0.0, _y_at_u(-1.0), z_bot)
        # 11: bottom-left chamfer corner
        pts[11] = (-edge_bevel_w, _y_at_u(-0.95), z_bot + edge_bevel_z)
        # 12..18: left cheek flank (-X, bottom to top)
        for k, uz in enumerate(flank_s[::-1]):
            pts[12 + k] = (-_x_at_u(float(uz)), _y_at_u(float(uz)), z_mid + hz * float(uz))
        # 19: top-left chamfer corner
        pts[19] = (-edge_bevel_w, _y_at_u(0.95), z_top - edge_bevel_z)

        rings.append(pts)
        v_coords.append(uv_v)

    # Cap front razor edge along the curved center spine cleanly (no pinched fan spike across Y!).
    # For the start cap (flat vertical poll at y = -0.055), standard cap center is coplanar and exact!
    # For the end cap (razor edge at x = +/-0.00045), stitch front right edge directly to front left
    # edge as 9 slim closed quads (zero pole artifact across the curved bit!).
    n_rings = len(rings)
    n_seg = 20
    verts_list: list[np.ndarray] = [r.astype(np.float64) for r in rings]
    faces: list[tuple[int, ...]] = []
    loop_uvs: list[list[tuple[float, float]]] = []
    sharp_edges: set[tuple[int, int]] = set()

    u0, u1 = 0.535, 0.965
    u_steps = [u0 + (u1 - u0) * (j / float(n_seg)) for j in range(n_seg + 1)]
    sharp_ring_set = {0, 1, 14, 15}
    sharp_col_set = {0, 1, 9, 10, 11, 19}

    for i in range(n_rings - 1):
        r0 = i * n_seg
        r1 = (i + 1) * n_seg
        va = v_coords[i]
        vb = v_coords[i + 1]
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            a, b, c, d = r0 + j, r0 + jn, r1 + jn, r1 + j
            faces.append((a, b, c, d))
            ua, ub = u_steps[j], u_steps[j + 1]
            loop_uvs.append([(ua, va), (ub, va), (ub, vb), (ua, vb)])
            if j in sharp_col_set and (i <= 6 or i >= 12):
                sharp_edges.add(_edge_key(a, d))

    for ri in sharp_ring_set:
        base = ri * n_seg
        for j in range(n_seg):
            sharp_edges.add(_edge_key(base + j, base + (j + 1) % n_seg))

    # Flat poll rear cap (ring 0, facing -Y).
    poll_center = np.array([0.0, -0.0550, 0.5200], dtype=np.float64)
    verts_list.append(poll_center.reshape(1, 3))
    c_idx = n_rings * n_seg
    u_mid = 0.5 * (u0 + u1)
    v_poll = v_coords[0]
    for j in range(n_seg):
        jn = (j + 1) % n_seg
        faces.append((c_idx, jn, j))
        loop_uvs.append([(u_mid, v_poll), (u_steps[j + 1], v_poll), (u_steps[j], v_poll)])

    # Curved razor cutting-edge cap (ring 15, facing +Y): stitch right side (j = 1..9) to left (20 - j)!
    # Top tip triangle: (0, 1, 19) -> (p1 - p0) x (p19 - p0) = (+X, -Z) x (-X, -Z) = (0, +2*X*Z, 0) = +Y (OUTWARD!).
    # Mid quads: (j, j+1, 20-(j+1), 20-j) for j = 1..8 -> (-Z) x (-X) = +Y (OUTWARD!).
    # Bottom tip triangle: (9, 10, 11) -> (-X, -Z) x (-2X, 0) = +Y (OUTWARD!).
    base = (n_rings - 1) * n_seg
    v_tip = v_coords[-1]
    faces.append((base + 0, base + 1, base + 19))
    loop_uvs.append([(u_steps[0], v_tip), (u_steps[1], v_tip), (u_steps[19], v_tip)])
    for j in range(1, 9):
        l0 = 20 - j
        l1 = 20 - (j + 1)
        faces.append((base + j, base + j + 1, base + l1, base + l0))
        loop_uvs.append([(u_steps[j], v_tip), (u_steps[j + 1], v_tip), (u_steps[l1], v_tip), (u_steps[l0], v_tip)])
    faces.append((base + 9, base + 10, base + 11))
    loop_uvs.append([(u_steps[9], v_tip), (u_steps[10], v_tip), (u_steps[11], v_tip)])

    return MeshPart(
        name="Axe_Forged_Head",
        verts=np.vstack(verts_list),
        faces=faces,
        loop_uvs=loop_uvs,
        sharp_edges=sharp_edges,
    )


def build_felling_axe_mesh() -> tuple[MeshPart, list[ToolSpecMetrics]]:
    """Build complete watertight American Hickory Felling Axe & verify every sub-part."""
    parts: list[MeshPart] = [
        _build_felling_axe_haft(),
        _build_eye_wedge("Axe_Eye_Wedge", z_base=0.570, z_top=0.580, hx=0.0068, hy=0.0245),
        _build_leather_grip_wrap("Axe_Leather_Grip", _axe_haft_section, z_start=-0.110, z_end=0.090, turns=7.5),
        *_build_overstrike_collar_and_rivets(),
        _build_felling_axe_head(),
    ]
    part_metrics = [verify_mesh_part(p) for p in parts]
    for pm in part_metrics:
        if not pm.is_manifold or pm.signed_volume_m3 <= 0.0:
            raise RuntimeError(
                f"Sub-part '{pm.name}' failed watertight check: manifold={pm.is_manifold}, vol={pm.signed_volume_m3:.6e}"
            )
    merged = _merge_parts(parts, "FellingAxe_AAA")
    return merged, part_metrics


# =============================================================================
# 5. Tool 2 Geometry: Forged Frontier Survival Pickaxe (0.78 m)
# =============================================================================


def _pickaxe_haft_section(z: float) -> tuple[float, float, float, float]:
    """Return (y_center, rx, ry_front, ry_back) for sturdy straight oval mining handle.

    Origin (0, 0, 0) is strictly centered in the lower grip pocket.
    """
    z_knots = [-0.180, -0.165, -0.145, -0.110, 0.000, 0.095, 0.240, 0.390, 0.465, 0.515, 0.575, 0.596]
    rx_knots = [0.0155, 0.0182, 0.0172, 0.0150, 0.0148, 0.0150, 0.0158, 0.0170, 0.0186, 0.0196, 0.0196, 0.0180]
    ry_knots = [0.0225, 0.0258, 0.0240, 0.0212, 0.0210, 0.0214, 0.0230, 0.0260, 0.0308, 0.0342, 0.0340, 0.0315]
    rx = _pchip_eval(z_knots, rx_knots, z)
    ry = _pchip_eval(z_knots, ry_knots, z)
    return 0.0, rx, ry, ry


def _build_pickaxe_handle() -> MeshPart:
    """Sturdy oval mining hickory handle (z = -0.180..+0.596 m) with flared base & eye."""
    z_samples = [
        -0.1800,
        -0.1755,
        -0.1660,
        -0.1520,
        -0.1320,
        -0.1080,
        -0.0700,
        -0.0300,
        0.0000,
        0.0400,
        0.0850,
        0.1400,
        0.2050,
        0.2750,
        0.3450,
        0.4100,
        0.4550,
        0.4820,
        0.5200,
        0.5620,
        0.5840,
        0.5925,
        0.5960,
    ]
    n_seg = 18
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for k, z in enumerate(z_samples):
        yc, rx, ry_f, ry_b = _pickaxe_haft_section(z)
        if k == 0:
            rx *= 0.80
            ry_f *= 0.82
            ry_b *= 0.82
        elif k == len(z_samples) - 1:
            rx *= 0.84
            ry_f *= 0.86
            ry_b *= 0.86
        rings.append(_oval_haft_ring(z, yc, rx, ry_f, ry_b, n_seg, teardrop_taper=0.0))
        t_v = (z - z_samples[0]) / (z_samples[-1] - z_samples[0])
        v_coords.append(0.03 + 0.37 * t_v)

    return _loft_closed_tube(
        name="Pickaxe_Hickory_Handle",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={0, len(z_samples) - 1},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.0, -0.1800], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0, 0.5960], dtype=np.float64),
    )


def _build_pickaxe_eye_collar() -> MeshPart:
    """Heavy forged iron center eye boss wrapping handle eye (z = +0.475..+0.565 m)."""
    # (z, rx, ry, ear_swell)
    profile = [
        (0.4750, 0.0242, 0.0390, 0.000),
        (0.4780, 0.0272, 0.0422, 0.002),
        (0.4860, 0.0282, 0.0434, 0.004),
        (0.5020, 0.0290, 0.0445, 0.005),
        (0.5180, 0.0295, 0.0452, 0.006),
        (0.5250, 0.0296, 0.0454, 0.006),
        (0.5350, 0.0292, 0.0448, 0.005),
        (0.5490, 0.0282, 0.0434, 0.003),
        (0.5610, 0.0270, 0.0420, 0.001),
        (0.5650, 0.0240, 0.0388, 0.000),
    ]
    n_seg = 22
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    for z, rx, ry, swell in profile:
        pts = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            # Squared-oval blacksmith boss profile with gentle fore/aft forging reinforcement ears.
            sx = math.copysign(abs(ct) ** 0.88, ct)
            sy = math.copysign(abs(st) ** 0.86, st)
            ear = swell * (st * st)
            pts[j, 0] = rx * sx
            pts[j, 1] = (ry + ear) * sy
            pts[j, 2] = z
        rings.append(pts)
        t = (z - 0.4750) / (0.5650 - 0.4750)
        v_coords.append(0.58 + 0.38 * t)

    return _loft_closed_tube(
        name="Pickaxe_Forged_Eye_Collar",
        rings=rings,
        u_range=(0.03, 0.47),
        v_per_ring=v_coords,
        sharp_rings={0, 1, len(profile) - 2, len(profile) - 1},
        cap_start=True,
        cap_end=True,
        cap_start_center=np.array([0.0, 0.0, 0.4750], dtype=np.float64),
        cap_end_center=np.array([0.0, 0.0, 0.5650], dtype=np.float64),
    )


def _arch_tangent_normal_y(dy: float, dz: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute a strictly right-handed frame (U, V, T) with U x V = T along a Y-Z arch.

    T points along the arch progression (0, dy, dz) normalized.
    We choose U = (1, 0, 0) * sign? Wait:
      Let T = (0, ty, tz) with unit length.
      Set U = (0, -tz, ty) (lies in Y-Z plane, pointing upward +Z when ty > 0!).
      Wait: check U x V = T!
        If V = (1, 0, 0) (+X right):
        U x V = (0, -tz, ty) x (1, 0, 0) = (0, ty, tz) = +T!!
      Let's double check when moving along -Y (ty = -1, tz = 0):
        U = (0, 0, -1), V = (1, 0, 0) -> U x V = (0, -1, 0) = +T!!
      Works identically and smoothly for BOTH +Y front spike AND -Y back adze!
    """
    t_len = math.hypot(dy, dz)
    ty = dy / max(t_len, 1e-9)
    tz = dz / max(t_len, 1e-9)
    t_vec = np.array([0.0, ty, tz], dtype=np.float64)
    u_vec = np.array([0.0, -tz, ty], dtype=np.float64)
    v_vec = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    return u_vec, v_vec, t_vec


def _chamfered_diamond_2d(hu: float, hv: float, bevel: float) -> list[tuple[float, float]]:
    """Return 16 counter-clockwise (u, v) points of a crisp 4-faceted chamfered diamond."""
    # Vertices around 4 diamond points (+u, +v, -u, -v) with crisp bevel flats on all 4 ridges.
    # For each ridge we place 2 bevel corners + 2 flank points = 16 points total.
    b = max(0.06, min(0.28, bevel))
    pts: list[tuple[float, float]] = [
        # +U (dorsal) ridge bevel
        (hu * (1.0 - b * 0.5), -hv * b * 0.5),
        (hu, 0.0),
        (hu * (1.0 - b * 0.5), hv * b * 0.5),
        # +U -> +V flat forged facet
        (hu * 0.50, hv * 0.50),
        # +V (+X) ridge bevel
        (hu * b * 0.5, hv * (1.0 - b * 0.5)),
        (0.0, hv),
        (-hu * b * 0.5, hv * (1.0 - b * 0.5)),
        # +V -> -U flat forged facet
        (-hu * 0.50, hv * 0.50),
        # -U (ventral) ridge bevel
        (-hu * (1.0 - b * 0.5), hv * b * 0.5),
        (-hu, 0.0),
        (-hu * (1.0 - b * 0.5), -hv * b * 0.5),
        # -U -> -V flat forged facet
        (-hu * 0.50, -hv * 0.50),
        # -V (-X) ridge bevel
        (-hu * b * 0.5, -hv * (1.0 - b * 0.5)),
        (0.0, -hv),
        (hu * b * 0.5, -hv * (1.0 - b * 0.5)),
        # -V -> +U flat forged facet
        (hu * 0.50, -hv * 0.50),
    ]
    return pts


def _build_pickaxe_front_spike() -> MeshPart:
    """Gracefully arched downward-curving square-diamond forged mining spike (+Y_Blender).

    Extends from center eye (y = +0.028, z = +0.525) out to exact sharpened bright tip
    at y = +0.235 m, z = +0.465 m (z_glTF = -0.235 m!).
    """
    y0, y1 = 0.028, 0.235
    z0, z1 = 0.525, 0.465

    def _center(t: float) -> tuple[float, float]:
        y = y0 + (y1 - y0) * t
        z = z0 + (z1 - z0) * (t ** 1.72)
        return y, z

    t_vals = [
        0.00, 0.05, 0.12, 0.20, 0.29, 0.38, 0.47, 0.56, 0.65,
        0.73, 0.80, 0.86, 0.91, 0.95, 0.985,
    ]
    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    eps = 1e-4
    for t in t_vals:
        yc, zc = _center(t)
        y_p, z_p = _center(min(1.0, t + eps))
        y_m, z_m = _center(max(0.0, t - eps))
        u_vec, v_vec, _ = _arch_tangent_normal_y(y_p - y_m, z_p - z_m)

        # Heavy forged diamond base tapering gracefully to needle-sharp honed steel point.
        taper = (1.0 - t) ** 0.78
        hu = 0.0014 + 0.0205 * taper  # dorsal-ventral half-height
        hv = 0.0013 + 0.0180 * taper  # lateral half-width
        bevel = 0.24 - 0.12 * t
        shape_2d = _chamfered_diamond_2d(hu, hv, bevel)
        c_pt = np.array([0.0, yc, zc], dtype=np.float64)
        ring = np.zeros((16, 3), dtype=np.float64)
        for j, (su, sv) in enumerate(shape_2d):
            ring[j] = c_pt + su * u_vec + sv * v_vec
        rings.append(ring)
        # Map eye root -> honed tip monotonically across Region D (v in [0.54, 0.96]).
        v_coords.append(0.54 + 0.42 * t)

    tip_pt = np.array([0.0, y1, z1], dtype=np.float64)
    root_pt = np.array([0.0, y0, z0], dtype=np.float64)
    return _loft_closed_tube(
        name="Pickaxe_Front_Spike",
        rings=rings,
        u_range=(0.535, 0.965),
        v_per_ring=v_coords,
        sharp_rings={0, len(t_vals) - 1},
        sharp_cols={1, 5, 9, 13},
        cap_start=True,
        cap_end=True,
        cap_start_center=root_pt,
        cap_end_center=tip_pt,
    )


def _mattock_adze_section_2d(hu: float, hv: float, dorsal_rib: float) -> list[tuple[float, float]]:
    """Return 16 counter-clockwise (u, v) points for a flat-flared mattock chisel blade.

    Note: for the -Y back adze, u_vec points along -Z (because ty < 0 -> U=(0,-tz,ty)=(0,0,-1)),
    so -u is dorsal (+Z) and +u is ventral (-Z), while v_vec = (+1, 0, 0) is +X width!
    """
    # Place 16 points cleanly around a beveled wide horizontal rectangular/lens chisel section:
    #   0: ventral center (+hu)
    #   1..2: ventral-right flank
    #   3..5: right edge bevel (+hv)
    #   6..7: dorsal-right flank
    #   8: dorsal center (-hu - dorsal_rib)
    #   9..10: dorsal-left flank
    #   11..13: left edge bevel (-hv)
    #   14..15: ventral-left flank
    c_u = hu * 0.72
    c_v = hv * 0.93
    pts: list[tuple[float, float]] = [
        (hu, 0.0),
        (hu * 0.96, hv * 0.45),
        (hu * 0.88, hv * 0.82),
        (c_u, c_v),
        (0.0, hv),
        (-c_u, c_v),
        (-hu * 0.90 - dorsal_rib * 0.25, hv * 0.82),
        (-hu * 0.98 - dorsal_rib * 0.65, hv * 0.42),
        (-hu - dorsal_rib, 0.0),
        (-hu * 0.98 - dorsal_rib * 0.65, -hv * 0.42),
        (-hu * 0.90 - dorsal_rib * 0.25, -hv * 0.82),
        (-c_u, -c_v),
        (0.0, -hv),
        (c_u, -c_v),
        (hu * 0.88, -hv * 0.82),
        (hu * 0.96, -hv * 0.45),
    ]
    return pts


def _build_pickaxe_back_adze() -> MeshPart:
    """Gently arched forged iron back chisel / mattock adze (-Y_Blender -> +Z_glTF).

    Extends from center eye (y = -0.028, z = +0.525) out to y = -0.185 m, z = +0.485 m,
    flaring horizontally to exact x = +/-0.036 m sharpened rock-prying chisel edge!
    """
    y0, y1 = -0.028, -0.185
    z0, z1 = 0.525, 0.485

    def _center(t: float) -> tuple[float, float]:
        y = y0 + (y1 - y0) * t
        z = z0 + (z1 - z0) * (t ** 1.60)
        return y, z

    # (t, hx_half_width, hz_half_thickness, dorsal_rib, uv_v)
    stations: list[tuple[float, float, float, float, float]] = [
        (0.00, 0.0185, 0.0195, 0.0020, 0.540),
        (0.08, 0.0190, 0.0175, 0.0022, 0.568),
        (0.18, 0.0200, 0.0152, 0.0024, 0.602),
        (0.30, 0.0218, 0.0130, 0.0024, 0.640),
        (0.42, 0.0242, 0.0112, 0.0022, 0.680),
        (0.55, 0.0274, 0.0096, 0.0018, 0.725),
        (0.68, 0.0310, 0.0082, 0.0012, 0.770),
        (0.79, 0.0340, 0.0068, 0.0006, 0.815),
        (0.87, 0.0355, 0.0052, 0.0002, 0.865),  # forged -> honed chisel bevel shoulder!
        (0.94, 0.0360, 0.0030, 0.0000, 0.915),  # primary honed chisel bevel
        (0.985, 0.0360, 0.0016, 0.0000, 0.950),  # crisp cutting lip shoulder
        (1.000, 0.0358, 0.0005, 0.0000, 0.972),  # razor chisel cutting edge at y=-0.185, z=0.485
    ]

    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    eps = 1e-4
    for t, hv, hu, rib, uv_v in stations:
        yc, zc = _center(t)
        y_p, z_p = _center(min(1.0, t + eps))
        y_m, z_m = _center(max(0.0, t - eps))
        u_vec, v_vec, _ = _arch_tangent_normal_y(y_p - y_m, z_p - z_m)
        shape_2d = _mattock_adze_section_2d(hu, hv, rib)
        c_pt = np.array([0.0, yc, zc], dtype=np.float64)
        ring = np.zeros((16, 3), dtype=np.float64)
        for j, (su, sv) in enumerate(shape_2d):
            ring[j] = c_pt + su * u_vec + sv * v_vec
        rings.append(ring)
        v_coords.append(uv_v)

    # Stitch end chisel cutting edge cleanly horizontally across X (zero pinched pole across wide blade!).
    n_rings = len(rings)
    n_seg = 16
    verts_list: list[np.ndarray] = [r.astype(np.float64) for r in rings]
    faces: list[tuple[int, ...]] = []
    loop_uvs: list[list[tuple[float, float]]] = []
    sharp_edges: set[tuple[int, int]] = set()

    u0, u1 = 0.535, 0.965
    u_steps = [u0 + (u1 - u0) * (j / float(n_seg)) for j in range(n_seg + 1)]
    sharp_ring_set = {0, n_rings - 2, n_rings - 1}
    sharp_col_set = {3, 4, 5, 11, 12, 13}

    for i in range(n_rings - 1):
        r0 = i * n_seg
        r1 = (i + 1) * n_seg
        va = v_coords[i]
        vb = v_coords[i + 1]
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            a, b, c, d = r0 + j, r0 + jn, r1 + jn, r1 + j
            faces.append((a, b, c, d))
            ua, ub = u_steps[j], u_steps[j + 1]
            loop_uvs.append([(ua, va), (ub, va), (ub, vb), (ua, vb)])
            if j in sharp_col_set:
                sharp_edges.add(_edge_key(a, d))

    for ri in sharp_ring_set:
        base = ri * n_seg
        for j in range(n_seg):
            sharp_edges.add(_edge_key(base + j, base + (j + 1) % n_seg))

    # Start cap at eye root (facing +Y / -T).
    root_pt = np.array([0.0, y0, z0], dtype=np.float64)
    verts_list.append(root_pt.reshape(1, 3))
    c_idx = n_rings * n_seg
    u_mid = 0.5 * (u0 + u1)
    for j in range(n_seg):
        jn = (j + 1) % n_seg
        faces.append((c_idx, jn, j))
        loop_uvs.append([(u_mid, v_coords[0]), (u_steps[j + 1], v_coords[0]), (u_steps[j], v_coords[0])])

    # End cap at flat horizontal chisel edge (facing +T, outward!):
    # Ring order around (U, V) has:
    #   ventral (+U): 13, 14, 15, 0, 1, 2, 3 (from -V left to +V right)
    #   right tip (+V): 4
    #   dorsal (-U):  5, 6, 7, 8, 9, 10, 11 (from +V right to -V left)
    #   left tip (-V): 12
    # Check outward winding (+T = U x V):
    #   Right tip tri: (3, 4, 5) -> (p4 - p3) x (p5 - p3) = (-U, +V) x (-2U, 0) = +2*U*V * (+T)?
    #   Check explicitly: (-u + v) x (-2u) = -2 (v x u) = +2 (u x v) = +2 T (OUTWARD!!).
    #   Strip quads along horizontal blade pairing ventral `b_v` with dorsal `b_d`:
    #     Left-to-right: (13, 14, 10, 11), (14, 15, 9, 10), (15, 0, 8, 9),
    #                    (0, 1, 7, 8), (1, 2, 6, 7), (2, 3, 5, 6).
    #   Check quad (0, 1, 7, 8): (p1 - p0) x (p8 - p0) = (+V) x (-U) = +(U x V) = +T (OUTWARD!!).
    #   Left tip tri: (11, 12, 13) -> (+U, -V) x (+2U, 0) = -2 (v x u) = +2 T (OUTWARD!!).
    base = (n_rings - 1) * n_seg
    v_tip = v_coords[-1]
    faces.append((base + 11, base + 12, base + 13))
    loop_uvs.append([(u_steps[11], v_tip), (u_steps[12], v_tip), (u_steps[13], v_tip)])
    strip_pairs = [(13, 14, 10, 11), (14, 15, 9, 10), (15, 0, 8, 9), (0, 1, 7, 8), (1, 2, 6, 7), (2, 3, 5, 6)]
    for i0, i1, i2, i3 in strip_pairs:
        faces.append((base + i0, base + i1, base + i2, base + i3))
        loop_uvs.append([(u_steps[i0], v_tip), (u_steps[i1], v_tip), (u_steps[i2], v_tip), (u_steps[i3], v_tip)])
    faces.append((base + 3, base + 4, base + 5))
    loop_uvs.append([(u_steps[3], v_tip), (u_steps[4], v_tip), (u_steps[5], v_tip)])

    return MeshPart(
        name="Pickaxe_Back_Adze",
        verts=np.vstack(verts_list),
        faces=faces,
        loop_uvs=loop_uvs,
        sharp_edges=sharp_edges,
    )


def build_pickaxe_mesh() -> tuple[MeshPart, list[ToolSpecMetrics]]:
    """Build complete watertight Forged Frontier Survival Pickaxe & verify every sub-part."""
    parts: list[MeshPart] = [
        _build_pickaxe_handle(),
        _build_eye_wedge("Pickaxe_Eye_Wedge", z_base=0.590, z_top=0.600, hx=0.0082, hy=0.0275),
        _build_leather_grip_wrap(
            "Pickaxe_Leather_Grip", _pickaxe_haft_section, z_start=-0.110, z_end=0.090, turns=7.5
        ),
        _build_pickaxe_eye_collar(),
        _build_pickaxe_front_spike(),
        _build_pickaxe_back_adze(),
    ]
    part_metrics = [verify_mesh_part(p) for p in parts]
    for pm in part_metrics:
        if not pm.is_manifold or pm.signed_volume_m3 <= 0.0:
            raise RuntimeError(
                f"Sub-part '{pm.name}' failed watertight check: manifold={pm.is_manifold}, vol={pm.signed_volume_m3:.6e}"
            )
    merged = _merge_parts(parts, "Pickaxe_AAA")
    return merged, part_metrics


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

    # Standard glTF 2.0 Occlusion output node group so AO shares the packed ORM map.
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


def _export_single_tool_glb(bpy_mod: Any, obj: Any, out_glb: pathlib.Path) -> int:
    """Export one selected tool object as a self-contained +Y-up GLB with JPEG@90 textures."""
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
        bpy_mod.ops.export_scene.gltf(export_image_quality=90, **export_kwargs)
    except TypeError:
        bpy_mod.ops.export_scene.gltf(**export_kwargs)
    return int(out_glb.stat().st_size)


def _load_rendered_png_topdown(bpy_mod: Any, path: pathlib.Path) -> np.ndarray:
    """Read a rendered PNG back into top-down float32 [0, 1] RGB without gamma double-shift."""
    img = bpy_mod.data.images.load(str(path), check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy_mod.data.images.remove(img)
    return buf.reshape(h, w, 4)[::-1, :, :3].copy()


def _stamp_panel_label(tile: np.ndarray, label: str) -> np.ndarray:
    """Draw a subtle border and crisp top-left pixel-font badge onto a rendered tile."""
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


def _build_reference_axis_tick_objects(bpy_mod: Any) -> list[Any]:
    """Create a subtle +Y_Blender (-Z_glTF) direction arrow & origin palm ring for preview renders."""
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
                bsdf.inputs["Emission Strength"].default_value = 0.45
        return m

    mat_green = _flat_mat("_AxisPlusYMat", (0.22, 0.85, 0.42))
    mat_origin = _flat_mat("_OriginTickMat", (0.92, 0.34, 0.22))

    # Slender +Y_Blender (-Z_glTF) shaft from y = +0.032 to +0.105 at z = 0.0 (origin palm height).
    bpy_mod.ops.mesh.primitive_cylinder_add(
        vertices=16, radius=0.0022, depth=0.072, location=(0.0, 0.068, 0.0), rotation=(math.pi * 0.5, 0.0, 0.0)
    )
    shaft = bpy_mod.context.active_object
    shaft.name = "_RefAxis_PlusY_Shaft"
    shaft.data.materials.append(mat_green)
    created.append(shaft)

    # Crisp cone arrowhead pointing strictly along +Y_Blender (-Z_glTF).
    bpy_mod.ops.mesh.primitive_cone_add(
        vertices=16,
        radius1=0.0068,
        radius2=0.0,
        depth=0.022,
        location=(0.0, 0.115, 0.0),
        rotation=(-math.pi * 0.5, 0.0, 0.0),
    )
    cone = bpy_mod.context.active_object
    cone.name = "_RefAxis_PlusY_Cone"
    cone.data.materials.append(mat_green)
    created.append(cone)

    # Subtle origin palm-grip reference tick ring at z = 0.0.
    bpy_mod.ops.mesh.primitive_torus_add(
        major_segments=28,
        minor_segments=10,
        major_radius=0.026,
        minor_radius=0.0014,
        location=(0.0, 0.0, 0.0),
    )
    ring = bpy_mod.context.active_object
    ring.name = "_RefOrigin_GripRing"
    ring.data.materials.append(mat_origin)
    created.append(ring)

    return created


def _render_verification_sheet(
    bpy_mod: Any,
    axe_obj: Any,
    pick_obj: Any,
    out_png: pathlib.Path,
    tmp_dir: pathlib.Path,
) -> None:
    """Render a 2x2 studio verification sheet (profile + 3/4 hero close-up for each tool)."""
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

    # Neutral mid-grey studio backdrop so both dark forged iron and bright honed steel read cleanly.
    world = bpy_mod.data.worlds.new("_ToolsStudioWorld")
    if world.node_tree is None:
        world.use_nodes = True
    bg_node = world.node_tree.nodes.get("Background")
    if bg_node is not None:
        bg_node.inputs["Color"].default_value = (0.21, 0.22, 0.24, 1.0)
        bg_node.inputs["Strength"].default_value = 0.78
    scene.world = world

    # Crisp 3-point studio lighting rig to reveal hammered iron, honed bevels, leather & hickory.
    light_specs = (
        ("KeyLight", (0.95, 0.72, 0.98), 46.0, 0.65, (1.00, 0.97, 0.93), (0.0, 0.04, 0.32)),
        ("FillLight", (0.85, -0.82, 0.45), 24.0, 0.90, (0.88, 0.93, 1.00), (0.0, 0.02, 0.25)),
        ("RimLight", (-0.85, 0.40, 0.92), 38.0, 0.55, (0.95, 0.98, 1.00), (0.0, 0.04, 0.42)),
        ("LowCatchLight", (0.75, 0.35, -0.35), 14.0, 0.75, (0.96, 0.95, 0.92), (0.0, 0.02, 0.10)),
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

    cam_data = bpy_mod.data.cameras.new("_ToolsPreviewCam")
    cam_data.clip_start = 0.01
    cam_data.clip_end = 25.0
    cam_obj = bpy_mod.data.objects.new("_ToolsPreviewCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    axis_objs = _build_reference_axis_tick_objects(bpy_mod)

    # Panel definitions: (visible_tool, show_axis, cam_pos, cam_target, lens_mm, label)
    # Note: camera at +X looking toward -X maps +Y_Blender (-Z_glTF) strictly to frame RIGHT!
    panels_spec = (
        (axe_obj, True, (1.18, 0.035, 0.205), (0.0, 0.035, 0.205), 50.0, "1 AXE PROFILE +Y/-Z"),
        (axe_obj, False, (0.37, 0.29, 0.545), (0.0, 0.045, 0.490), 56.0, "2 AXE 3/4 HERO"),
        (pick_obj, True, (1.24, 0.020, 0.215), (0.0, 0.020, 0.215), 50.0, "3 PICK PROFILE +Y/-Z"),
        (pick_obj, False, (0.46, 0.34, 0.585), (0.0, 0.020, 0.495), 52.0, "4 PICK 3/4 HERO"),
    )

    tiles: list[np.ndarray] = []
    for idx, (tool_obj, show_axis, cpos, ctgt, lens, label) in enumerate(panels_spec):
        axe_obj.hide_render = tool_obj is not axe_obj
        pick_obj.hide_render = tool_obj is not pick_obj
        for ao in axis_objs:
            ao.hide_render = not show_axis

        cam_data.lens = lens
        cam_obj.location = Vector(cpos)
        cam_obj.rotation_euler = (Vector(ctgt) - Vector(cpos)).to_track_quat("-Z", "Y").to_euler()
        tmp_panel = tmp_dir / f"panel_{idx}.png"
        scene.render.filepath = str(tmp_panel)
        bpy_mod.ops.render.render(write_still=True)
        raw_tile = _load_rendered_png_topdown(bpy_mod, tmp_panel)
        tiles.append(_stamp_panel_label(raw_tile, label))

    sheet = np.vstack([np.hstack([tiles[0], tiles[1]]), np.hstack([tiles[2], tiles[3]])])
    save_png_lossless(out_png, sheet)


def _clear_blender_scene(bpy_mod: Any) -> None:
    """Start from a completely clean factory scene with zero residual default cubes/lights."""
    bpy_mod.ops.wm.read_factory_settings(use_empty=True)


def _print_qa_report(metrics: ToolSpecMetrics, glb_path: pathlib.Path | None, glb_bytes: int | None) -> None:
    """Print structured single-line QA summaries for CI / pipeline verification."""
    size_str = f"{glb_bytes / 1024.0:.1f} KB" if glb_bytes is not None else "N/A (self-test)"
    path_str = str(glb_path) if glb_path is not None else "in-memory"
    print(
        f"[QA] {metrics.name}: tris={metrics.tri_count} verts={metrics.vert_count} "
        f"manifold={metrics.is_manifold} vol_m3={metrics.signed_volume_m3:.6f} "
        f"bounds_min={metrics.bounds_min} bounds_max={metrics.bounds_max} "
        f"cutting_edge_plus_y={metrics.cutting_edge_plus_y:+.4f}m "
        f"(gltf_neg_z={metrics.cutting_edge_gltf_neg_z:+.4f}m) "
        f"size={size_str} path={path_str}",
        flush=True,
    )


def run_in_blender(out_dir: pathlib.Path) -> int:
    """Build both AAA survival tools, export packed GLBs, and render 2x2 verification sheet."""
    import bmesh
    import bpy

    t0 = time.time()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    _clear_blender_scene(bpy)

    # 1. Synthesize deterministic geometry & validate watertight manifoldness before touching bpy.
    axe_part, _ = build_felling_axe_mesh()
    pick_part, _ = build_pickaxe_mesh()
    axe_qa = verify_mesh_part(axe_part)
    pick_qa = verify_mesh_part(pick_part)

    # 2. Synthesize 1024x1024 PBR texture atlases (distinct seeds for natural wood/forge variation).
    axe_atlas = synthesize_tool_pbr_atlas(size=TEXTURE_SIZE, seed=409)
    pick_atlas = synthesize_tool_pbr_atlas(size=TEXTURE_SIZE, seed=733)

    with tempfile.TemporaryDirectory(prefix="frontier_tools_") as tmp_str:
        tmp_dir = pathlib.Path(tmp_str)
        axe_mat = _pack_pbr_material(bpy, "Mat_FellingAxe_AAA", axe_atlas, tmp_dir)
        pick_mat = _pack_pbr_material(bpy, "Mat_Pickaxe_AAA", pick_atlas, tmp_dir)

        axe_obj = _create_blender_mesh_object(bpy, bmesh, axe_part, axe_mat)
        pick_obj = _create_blender_mesh_object(bpy, bmesh, pick_part, pick_mat)

        # Export GLBs cleanly BEFORE creating studio lights, cameras, or reference axis ticks.
        axe_glb = out_dir / "felling_axe.glb"
        pick_glb = out_dir / "pickaxe.glb"
        axe_bytes = _export_single_tool_glb(bpy, axe_obj, axe_glb)
        pick_bytes = _export_single_tool_glb(bpy, pick_obj, pick_glb)

        preview_png = out_dir / "tools_preview.png"
        _render_verification_sheet(bpy, axe_obj, pick_obj, preview_png, tmp_dir)

    _print_qa_report(axe_qa, axe_glb, axe_bytes)
    _print_qa_report(pick_qa, pick_glb, pick_bytes)
    print(
        f"[QA] tools_preview.png: {PANEL_SIZE * 2}x{PANEL_SIZE * 2} "
        f"size={preview_png.stat().st_size / 1024.0:.1f} KB path={preview_png} "
        f"elapsed={time.time() - t0:.2f}s",
        flush=True,
    )
    return 0


def run_self_test() -> int:
    """Pure-CPU geometry, bounds, manifoldness, and PBR texture audit (no Blender/GPU)."""
    t0 = time.time()
    axe_part, axe_subs = build_felling_axe_mesh()
    pick_part, pick_subs = build_pickaxe_mesh()
    axe_qa = verify_mesh_part(axe_part)
    pick_qa = verify_mesh_part(pick_part)

    for qa, min_z, max_z, expected_y in (
        (axe_qa, -0.180, 0.580, 0.155),
        (pick_qa, -0.180, 0.600, 0.235),
    ):
        if not (2500 <= qa.tri_count <= 4500):
            raise AssertionError(f"{qa.name} tri_count {qa.tri_count} outside [2500, 4500]")
        if not qa.is_manifold:
            raise AssertionError(f"{qa.name} is not a closed watertight manifold")
        if abs(qa.bounds_min[2] - min_z) > 0.002 or abs(qa.bounds_max[2] - max_z) > 0.002:
            raise AssertionError(f"{qa.name} Z bounds {qa.bounds_min[2]}..{qa.bounds_max[2]} != {min_z}..{max_z}")
        if abs(qa.cutting_edge_plus_y - expected_y) > 0.002:
            raise AssertionError(f"{qa.name} +Y extent {qa.cutting_edge_plus_y} != {expected_y}")

    # Verify pickaxe back adze extent (-Y_Blender = -0.185 m, horizontal flare x = +/-0.036 m).
    if abs(pick_qa.bounds_min[1] - (-0.185)) > 0.002:
        raise AssertionError(f"Pickaxe back adze min_y {pick_qa.bounds_min[1]} != -0.185")
    if abs(pick_qa.bounds_max[0] - 0.036) > 0.002 or abs(pick_qa.bounds_min[0] - (-0.036)) > 0.002:
        raise AssertionError(f"Pickaxe adze X flare {pick_qa.bounds_min[0]}..{pick_qa.bounds_max[0]} != +/-0.036")

    # Verify PBR texture synthesis & normal map validity.
    atlas = synthesize_tool_pbr_atlas(size=TEXTURE_SIZE, seed=409)
    for k in ("albedo", "orm", "normal"):
        arr = atlas[k]
        if arr.shape != (TEXTURE_SIZE, TEXTURE_SIZE, 3) or not np.all(np.isfinite(arr)):
            raise AssertionError(f"Invalid PBR map '{k}': shape={arr.shape}")
        if float(arr.min()) < 0.0 or float(arr.max()) > 1.0:
            raise AssertionError(f"Out-of-range values in PBR map '{k}'")
    nrm_vecs = atlas["normal"] * 2.0 - 1.0
    nrm_len = np.linalg.norm(nrm_vecs, axis=2)
    if float(nrm_len.min()) < 0.95 or float(nrm_len.max()) > 1.05:
        raise AssertionError(f"Normal map vectors not unit-length: {nrm_len.min()}..{nrm_len.max()}")

    _print_qa_report(axe_qa, None, None)
    for sub in axe_subs:
        print(f"  - sub-part {sub.name}: tris={sub.tri_count} manifold={sub.is_manifold}")
    _print_qa_report(pick_qa, None, None)
    for sub in pick_subs:
        print(f"  - sub-part {sub.name}: tris={sub.tri_count} manifold={sub.is_manifold}")
    print(
        f"[SELF-TEST] PASS: textures={TEXTURE_SIZE}x{TEXTURE_SIZE} "
        f"albedo_mean={atlas['albedo'].mean():.3f} rough_mean={atlas['orm'][:, :, 1].mean():.3f} "
        f"metal_max={atlas['orm'][:, :, 2].max():.3f} elapsed={time.time() - t0:.2f}s",
        flush=True,
    )
    return 0


def _extract_cli_argv(raw_argv: list[str] | None = None) -> list[str]:
    argv = sys.argv[1:] if raw_argv is None else list(raw_argv)
    if "--" in argv:
        return argv[argv.index("--") + 1 :]
    return argv


def parse_args(raw_argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments passed directly or after Blender's '--' separator."""
    parser = argparse.ArgumentParser(
        description="Build Overgrown Frontier AAA PBR felling_axe.glb, pickaxe.glb, and tools_preview.png."
    )
    parser.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent,
        help="Output directory for felling_axe.glb, pickaxe.glb, and tools_preview.png.",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run pure-CPU geometry, manifold, bounds, and texture verification without Blender.",
    )
    return parser.parse_args(_extract_cli_argv(raw_argv))


def main(raw_argv: list[str] | None = None) -> int:
    """Entry point supporting both Blender headless execution and standalone self-test."""
    args = parse_args(raw_argv)
    if args.self_test:
        return run_self_test()
    try:
        import bpy as _bpy  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "This script must be executed inside Blender 5.2.4 LTS (`blender -b --factory-startup -P ... -- --out-dir <dir>`), "
            "or with `--self-test` for pure-CPU geometry/texture verification."
        ) from exc
    return run_in_blender(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
