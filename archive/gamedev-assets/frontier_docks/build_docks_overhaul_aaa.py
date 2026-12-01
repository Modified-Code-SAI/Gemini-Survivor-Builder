"""AAA PBR Flooded Industrial Docks Overhaul Asset Suite for Overgrown Frontier (Blender 5.2.4 LTS).

Self-contained headless Blender asset-authoring script that procedurally builds
six watertight manifold hero & kitbash GLBs plus a 2x2 studio inspection sheet:
  1. gantry_crane_sts.glb      (Ship-to-Shore Lattice Port Gantry Crane, 10m gauge x 21m boom x 15.8m)
  2. harbor_barge.glb          (Weathered Rusted Steel Harbor Cargo Barge, 4.6 x 13.6 x 1.95 m)
  3. port_forklift.glb         (Abandoned Rusted Counterbalance Port Forklift, 1.38 x 3.15 x 2.25 m)
  4. industrial_fuel_tank.glb  (Corroded Vertical Steel Fuel/Bilge Tank, ~1.48 dia x 3.35 m)
  5. cable_reel.glb            (Heavy Weathered Wooden/Steel Cable Spool, 1.36 dia x 0.92 m)
  6. jersey_barrier.glb        (Chipped Weathered Concrete Jersey Barrier w/ Rebar, 0.64 x 2.80 x 0.88 m)
  7. docks_overhaul_preview.png (2x2 1600x1600 studio inspection contact sheet)

Canonical Coordinate & Scale Contract:
  Blender uses +Z up and exports glTF with export_yup=True, mapping:
      (x, y, z)_Blender -> (x, z, -y)_glTF
  - All 6 props are grounded strictly flush at z = 0.000 m in Blender (y = 0.000 m in glTF).
  - All 6 GLBs are exported cleanly at origin (0, 0, 0) STRICTLY BEFORE any studio
    preview lights, ground plane, camera, or temporary display transforms are created.
  - Packed 1024x1024 PBR Albedo (sRGB), ORM (linear AO/Roughness/Metallic), and OpenGL +Y
    tangent-space Normal maps exported as JPEG@82 inside each standalone GLB.

Usage (Blender 5.2.4 LTS headless):
  C:\\GameDev\\apps\\blender\\blender.exe -b --factory-startup --python-exit-code 1 ^
      -P C:\\GameDev\\assets\\library\\frontier_docks\\build_docks_overhaul_aaa.py ^
      -- --out-dir C:\\GameDev\\assets\\library\\frontier_docks

Pure-CPU verification (no Blender or GPU required):
  python build_docks_overhaul_aaa.py --self-test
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
    "K": ("101", "110", "100", "110", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("111", "101", "101", "101", "101"),
    "O": ("111", "101", "101", "101", "111"),
    "P": ("111", "101", "111", "100", "100"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("111", "100", "111", "001", "111"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "V": ("101", "101", "101", "101", "010"),
    "Y": ("101", "101", "010", "010", "010"),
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
class AssetQaMetrics:
    """Quantitative QA metrics reported for each exported dock overhaul asset."""

    name: str
    vert_count: int
    face_count: int
    tri_count: int
    non_manifold_edges: int
    bounds_min: tuple[float, float, float]
    bounds_max: tuple[float, float, float]
    size_xyz: tuple[float, float, float]
    signed_volume_m3: float
    is_manifold: bool


# =============================================================================
# 1. Pure-Python Lossless PNG Writer & Core Math Utilities
# =============================================================================


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(data, zlib.crc32(tag)) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def save_png_lossless(path: pathlib.Path, rgb_topdown: np.ndarray) -> None:
    """Write an exact 8-bit RGB PNG (row 0 = top) without PIL or color-management drift."""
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
    t_arr = np.array(translation, dtype=np.float64)
    return MeshPart(
        name=part.name,
        verts=(part.verts @ rot_mat.T) + t_arr[None, :],
        faces=part.faces,
        loop_uvs=part.loop_uvs,
        sharp_edges=part.sharp_edges,
    )


def _ground_parts_flush_z0(parts: list[MeshPart]) -> list[MeshPart]:
    min_z = min(float(p.verts[:, 2].min()) for p in parts)
    return [_transform_part(p, np.eye(3, dtype=np.float64), (0.0, 0.0, -min_z)) for p in parts]


# =============================================================================
# 2. Procedural 1024x1024 Pure-NumPy PBR Texture Atlases (6 Tailored Atlases)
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


def _fbm_2d(
    u: np.ndarray,
    v: np.ndarray,
    base_u: int,
    base_v: int,
    octaves: int,
    seed: int,
    max_res: int = 128,
) -> np.ndarray:
    acc = np.zeros_like(u, dtype=np.float32)
    amp = 0.5
    norm = 0.0
    ru, rv = base_u, base_v
    for k in range(octaves):
        acc += amp * _value_noise_2d(u, v, ru, rv, seed + k * 97)
        norm += amp
        amp *= 0.5
        ru = min(ru * 2, max_res)
        rv = min(rv * 2, max_res)
    return (acc / max(norm, 1e-6)).astype(np.float32)


def _box_blur_2d(img: np.ndarray, radius: int = 1) -> np.ndarray:
    """Fast edge-clamped separable blur keeping procedural normals crisp & JPEG-clean."""
    out = img.astype(np.float32, copy=True)
    if radius <= 0:
        return out
    for axis in (0, 1):
        pad_cfg = ((radius, radius), (0, 0)) if axis == 0 else ((0, 0), (radius, radius))
        padded = np.pad(out, pad_cfg, mode="edge")
        acc = np.zeros_like(out, dtype=np.float32)
        for k in range(2 * radius + 1):
            slc = padded[k : k + out.shape[0], :] if axis == 0 else padded[:, k : k + out.shape[1]]
            acc += slc
        out = acc / float(2 * radius + 1)
    return out


def _quadrant_grid(half: int) -> tuple[np.ndarray, np.ndarray]:
    lu_1d = (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    lv_1d = 1.0 - (np.arange(half, dtype=np.float32) + 0.5) / float(half)
    return np.meshgrid(lu_1d, lv_1d)


def _height_to_opengl_normal_quadrant(height_td: np.ndarray, strength: float, blur_r: int = 1) -> np.ndarray:
    h_use = _box_blur_2d(height_td, blur_r) if blur_r > 0 else height_td
    pad = np.pad(h_use, 1, mode="edge")
    dh_du = (pad[1:-1, 2:] - pad[1:-1, :-2]) * 0.5 * strength
    dh_dv = (pad[:-2, 1:-1] - pad[2:, 1:-1]) * 0.5 * strength
    nx = -dh_du
    ny = -dh_dv
    nz = np.ones_like(h_use, dtype=np.float32)
    inv_len = 1.0 / np.maximum(np.sqrt(nx * nx + ny * ny + nz * nz), 1e-6)
    return np.dstack([nx * inv_len * 0.5 + 0.5, ny * inv_len * 0.5 + 0.5, nz * inv_len * 0.5 + 0.5]).astype(
        np.float32
    )


def synthesize_gantry_crane_atlas(size: int = TEXTURE_SIZE, seed: int = 2101) -> dict[str, np.ndarray]:
    """1024x1024 PBR atlas for Ship-to-Shore Lattice Port Gantry Crane.

    Quadrants:
      - Q-A (u<0.5, v<0.5): Weathered Red-Oxide (#743225) structural steel + rivets & rust drips
      - Q-B (u>=0.5, v<0.5): Faded Industrial Grey (#6c7276) gusset plates, machinery house corrugation
      - Q-C (u<0.5, v>=0.5): Dark Oil-Grimed Bogie Iron, Festoon Rubber Cables (lv>=0.72) & Steel Grating
      - Q-D (u>=0.5, v>=0.5): Reflective Dark-Teal Operator Cabin Glass (lv>=0.48) & Cab Steel Frame
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    c_rust = np.array([0.27, 0.13, 0.08], dtype=np.float32)

    # --- Q-A: Weathered Red-Oxide (#743225 -> sRGB ~ 0.455, 0.196, 0.145) Riveted Steel ---
    m_a = _fbm_2d(lu, lv, 8, 8, 3, seed + 11, max_res=96)
    st_a = _fbm_2d(lu, lv, 24, 5, 3, seed + 23, max_res=96)
    rust_a = np.clip(_smoothstep(0.54, 0.78, m_a * 0.55 + st_a * 0.45), 0.0, 1.0)
    # Rivet rows along plate borders.
    riv_band = np.exp(-(((lv - 0.08) / 0.015) ** 2)) + np.exp(-(((lv - 0.92) / 0.015) ** 2))
    riv_dot = _smoothstep(0.65, 0.85, np.sin(lu * math.pi * 24.0) * 0.5 + 0.5) * np.clip(riv_band, 0.0, 1.0)
    c_red = np.array([0.455, 0.196, 0.145], dtype=np.float32)
    col_a = c_red[None, None, :] * (0.84 + 0.28 * m_a[:, :, None])
    col_a = col_a * (1.0 - 0.72 * rust_a[:, :, None]) + c_rust[None, None, :] * (0.72 * rust_a[:, :, None])
    col_a = np.clip(col_a + 0.08 * riv_dot[:, :, None], 0.04, 0.94)
    h_a = (0.52 + 0.12 * m_a - 0.24 * rust_a + 0.34 * riv_dot).astype(np.float32)
    albedo[half:, :half] = col_a
    orm[half:, :half] = np.dstack([
        np.clip(0.90 - 0.20 * rust_a, 0.52, 1.0),
        np.clip(0.56 + 0.28 * rust_a, 0.36, 0.90),
        np.clip(0.32 - 0.18 * rust_a + 0.25 * riv_dot, 0.08, 0.70),
    ])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(h_a, strength=2.6, blur_r=1)

    # --- Q-B: Faded Industrial Grey (#6c7276 -> 0.424, 0.447, 0.463) Gussets & Corrugated House ---
    m_b = _fbm_2d(lu, lv, 8, 8, 3, seed + 41, max_res=96)
    st_b = _fbm_2d(lu, lv, 28, 6, 3, seed + 53, max_res=96)
    rust_b = np.clip(_smoothstep(0.52, 0.78, st_b * 0.55 + m_b * 0.45) * (0.45 + 0.55 * (1.0 - lv)), 0.0, 1.0)
    # Corrugated cladding vertical flutes in upper band lv >= 0.52 (for machinery house walls & roof!).
    corr_m = _smoothstep(0.50, 0.53, lv)
    flute = (0.5 + 0.5 * np.sin(lu * math.pi * 42.0)) * corr_m
    c_grey = np.array([0.44, 0.465, 0.48], dtype=np.float32)
    col_b = c_grey[None, None, :] * (0.86 + 0.22 * m_b[:, :, None] + 0.08 * flute[:, :, None])
    col_b = col_b * (1.0 - 0.75 * rust_b[:, :, None]) + c_rust[None, None, :] * (0.75 * rust_b[:, :, None])
    h_b = (0.50 + 0.10 * m_b - 0.22 * rust_b + 0.36 * flute).astype(np.float32)
    albedo[half:, half:] = np.clip(col_b, 0.04, 0.94)
    orm[half:, half:] = np.dstack([
        np.clip(0.90 - 0.18 * rust_b - 0.12 * (1.0 - flute) * corr_m, 0.48, 1.0),
        np.clip(0.52 + 0.30 * rust_b, 0.34, 0.90),
        np.clip(0.38 - 0.22 * rust_b, 0.08, 0.65),
    ])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(h_b, strength=3.0, blur_r=1)

    # --- Q-C: Dark Oil-Grimed Bogie Iron (lv < 0.70) & Matte Black Festoon Power Cables (lv >= 0.70) ---
    m_c = _fbm_2d(lu, lv, 10, 10, 3, seed + 71, max_res=96)
    rust_c = _smoothstep(0.56, 0.80, m_c)
    cable_m = _smoothstep(0.69, 0.72, lv)
    c_bogie = np.array([0.16, 0.165, 0.175], dtype=np.float32)[None, None, :] * (0.82 + 0.32 * m_c[:, :, None])
    c_bogie = c_bogie * (1.0 - 0.55 * rust_c[:, :, None]) + c_rust[None, None, :] * (0.55 * rust_c[:, :, None])
    c_cable = np.array([0.055, 0.058, 0.062], dtype=np.float32)[None, None, :] * (0.88 + 0.20 * m_c[:, :, None])
    col_c = c_bogie * (1.0 - cable_m[:, :, None]) + c_cable * cable_m[:, :, None]
    albedo[:half, :half] = np.clip(col_c, 0.03, 0.92)
    orm[:half, :half] = np.dstack([
        np.clip(0.86 - 0.18 * rust_c * (1.0 - cable_m), 0.50, 1.0),
        np.clip((0.46 + 0.30 * rust_c) * (1.0 - cable_m) + 0.74 * cable_m, 0.30, 0.88),
        np.clip((0.76 - 0.40 * rust_c) * (1.0 - cable_m) + 0.04 * cable_m, 0.02, 0.90),
    ])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(0.50 + 0.14 * m_c * (1.0 - cable_m), strength=2.0, blur_r=1)

    # --- Q-D: Operator Cabin Steel Frame (lv < 0.48) & Reflective Dark Coastal Glass (lv >= 0.48) ---
    m_d = _fbm_2d(lu, lv, 10, 10, 3, seed + 97, max_res=64)
    glass_m = _smoothstep(0.46, 0.50, lv)
    c_cab = np.array([0.36, 0.39, 0.41], dtype=np.float32)[None, None, :] * (0.86 + 0.24 * m_d[:, :, None])
    # Dusty coastal ocean-tinted reflective dark glass with subtle wiper/grime streaks.
    c_glass = np.array([0.11, 0.17, 0.19], dtype=np.float32)[None, None, :] * (0.82 + 0.34 * m_d[:, :, None])
    col_d = c_cab * (1.0 - glass_m[:, :, None]) + c_glass * glass_m[:, :, None]
    albedo[:half, half:] = np.clip(col_d, 0.04, 0.94)
    orm[:half, half:] = np.dstack([
        np.full_like(lu, 0.90),
        np.clip(0.54 * (1.0 - glass_m) + (0.14 + 0.12 * m_d) * glass_m, 0.10, 0.75),
        np.clip(0.35 * (1.0 - glass_m) + 0.72 * glass_m, 0.10, 0.85),
    ])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(0.50 + 0.08 * m_d * (1.0 - glass_m), strength=1.5, blur_r=1)

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_harbor_barge_atlas(size: int = TEXTURE_SIZE, seed: int = 2203) -> dict[str, np.ndarray]:
    """1024x1024 PBR atlas for Weathered Rusted Steel Flat-Deck Harbor Cargo Barge.

    Quadrants:
      - Q-A (u<0.5, v<0.5): Riveted Marine Steel Hull with green-black tidal algae waterline & rust streaks
      - Q-B (u>=0.5, v<0.5): Weathered Coastal Timber Deck Planking with moss & wet dark plank seams
      - Q-C (u<0.5, v>=0.5): Corroded Gunwale Steel Coaming & Cargo Dunnage Skid Rails
      - Q-D (u>=0.5, v>=0.5): Pitted Cast-Iron Twin-Bitt Deck Cleats / Bollards
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    c_rust_hi = np.array([0.42, 0.19, 0.09], dtype=np.float32)
    c_rust_lo = np.array([0.22, 0.11, 0.06], dtype=np.float32)

    # --- Q-A: Marine Steel Hull (lower half dark green-black tidal algae waterline, upper rusted plate) ---
    m_h = _fbm_2d(lu, lv, 8, 8, 3, seed + 13, max_res=96)
    st_h = _fbm_2d(lu, lv, 26, 5, 3, seed + 29, max_res=96)
    # Horizontal hull strake plate seams.
    strake = np.exp(-(((np.mod(lv * 4.0, 1.0) - 0.04) / 0.014) ** 2)).astype(np.float32)
    # Tidal green-black algae & barnacle band across lower half (lv < 0.48)!
    algae_m = (1.0 - _smoothstep(0.32, 0.56, lv + 0.14 * (m_h - 0.5))) * (0.65 + 0.35 * m_h)
    rust_m = np.clip(_smoothstep(0.46, 0.72, st_h * 0.58 + m_h * 0.42), 0.0, 1.0) * (1.0 - 0.70 * algae_m)

    c_hull = np.array([0.28, 0.30, 0.31], dtype=np.float32)
    c_algae = np.array([0.075, 0.125, 0.072], dtype=np.float32)
    col_a = c_hull[None, None, :] * (0.85 + 0.26 * m_h[:, :, None])
    col_a = col_a * (1.0 - rust_m[:, :, None]) + (
        c_rust_lo[None, None, :] * (1.0 - m_h[:, :, None]) + c_rust_hi[None, None, :] * m_h[:, :, None]
    ) * rust_m[:, :, None]
    col_a = col_a * (1.0 - algae_m[:, :, None]) + c_algae[None, None, :] * algae_m[:, :, None]
    col_a *= (1.0 - 0.30 * strake[:, :, None])

    h_a = (0.54 + 0.12 * m_h - 0.24 * rust_m - 0.28 * strake + 0.14 * algae_m).astype(np.float32)
    albedo[half:, :half] = np.clip(col_a, 0.03, 0.92)
    orm[half:, :half] = np.dstack([
        np.clip(0.90 - 0.22 * strake - 0.18 * rust_m, 0.45, 1.0),
        np.clip(0.56 + 0.28 * rust_m - 0.24 * algae_m, 0.26, 0.90),  # wet glossy tidal algae!
        np.clip(0.44 - 0.26 * rust_m - 0.38 * algae_m, 0.04, 0.65),
    ])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(h_a, strength=2.6, blur_r=1)

    # --- Q-B: Weathered Timber Deck Planking + Damp Mossy Seams ---
    m_w = _fbm_2d(lu, lv, 12, 6, 3, seed + 47, max_res=96)
    grain = _fbm_2d(lu, lv, 48, 8, 2, seed + 61, max_res=96)
    plank_id = np.floor(lu * 12.0).astype(np.int32)
    plank_var = ((plank_id * 37 % 11) / 11.0 - 0.5) * 0.16
    plank_seam = np.exp(-(((np.mod(lu * 12.0, 1.0) - 0.03) / 0.022) ** 2)).astype(np.float32)
    moss_m = _smoothstep(0.60, 0.80, m_w) * (0.45 + 0.55 * plank_seam)
    c_wood = np.array([0.32, 0.27, 0.21], dtype=np.float32)[None, None, :] * (
        0.84 + 0.22 * grain[:, :, None] + plank_var[:, :, None]
    )
    c_moss = np.array([0.13, 0.19, 0.09], dtype=np.float32)
    col_b = c_wood * (1.0 - 0.55 * plank_seam[:, :, None])
    col_b = col_b * (1.0 - 0.70 * moss_m[:, :, None]) + c_moss[None, None, :] * (0.70 * moss_m[:, :, None])
    h_b = (0.55 + 0.14 * grain - 0.42 * plank_seam).astype(np.float32)
    albedo[half:, half:] = np.clip(col_b, 0.03, 0.90)
    orm[half:, half:] = np.dstack([
        np.clip(0.90 - 0.40 * plank_seam, 0.38, 1.0),
        np.clip(0.76 - 0.12 * grain + 0.12 * moss_m, 0.48, 0.92),
        np.zeros_like(lu),
    ])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(h_b, strength=3.0, blur_r=1)

    # --- Q-C: Corroded Gunwale Steel Coaming & Cargo Dunnage Rails ---
    m_c = _fbm_2d(lu, lv, 10, 10, 3, seed + 83, max_res=96)
    rust_c = _smoothstep(0.45, 0.72, m_c)
    c_coam = np.array([0.24, 0.25, 0.26], dtype=np.float32)[None, None, :] * (0.85 + 0.25 * m_c[:, :, None])
    col_c = c_coam * (1.0 - 0.80 * rust_c[:, :, None]) + c_rust_hi[None, None, :] * (0.80 * rust_c[:, :, None])
    albedo[:half, :half] = np.clip(col_c, 0.03, 0.92)
    orm[:half, :half] = np.dstack([
        np.clip(0.88 - 0.18 * rust_c, 0.52, 1.0),
        np.clip(0.52 + 0.34 * rust_c, 0.34, 0.90),
        np.clip(0.52 - 0.34 * rust_c, 0.10, 0.72),
    ])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(0.54 - 0.26 * rust_c + 0.10 * m_c, strength=2.2, blur_r=1)

    # --- Q-D: Cast-Iron Twin-Bitt Cleats ---
    m_d = _fbm_2d(lu, lv, 10, 10, 3, seed + 109, max_res=64)
    rust_d = _smoothstep(0.55, 0.80, m_d)
    c_iron = np.array([0.16, 0.17, 0.18], dtype=np.float32)[None, None, :] * (0.84 + 0.28 * m_d[:, :, None])
    col_d = c_iron * (1.0 - 0.65 * rust_d[:, :, None]) + c_rust_lo[None, None, :] * (0.65 * rust_d[:, :, None])
    albedo[:half, half:] = np.clip(col_d, 0.03, 0.92)
    orm[:half, half:] = np.dstack([
        np.clip(0.86 - 0.16 * rust_d, 0.54, 1.0),
        np.clip(0.48 + 0.32 * rust_d, 0.30, 0.88),
        np.clip(0.76 - 0.42 * rust_d, 0.18, 0.90),
    ])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(0.52 + 0.14 * m_d, strength=1.8, blur_r=1)

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_forklift_atlas(size: int = TEXTURE_SIZE, seed: int = 2309) -> dict[str, np.ndarray]:
    """1024x1024 PBR atlas for Abandoned Rusted Counterbalance Port Forklift.

    Quadrants:
      - Q-A (u<0.5, v<0.5): Rusted Faded Industrial Orange-Ochre Chassis & Counterweight
      - Q-B (u>=0.5, v<0.5): Dark Oil-Stained Steel Mast, ROPS Cage, Forged Forks & Chrome Cylinder (lv>=0.82)
      - Q-C (u<0.5, v>=0.5): Chunky Treaded Pneumatic Tire Rubber (with lug grooves!)
      - Q-D (u>=0.5, v>=0.5): Cracked Dark Vinyl Driver Seat & Steering Column Plastic
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    c_rust = np.array([0.28, 0.125, 0.065], dtype=np.float32)

    # --- Q-A: Faded Industrial Orange-Ochre Paint with Heavy Rust & Oil Grime ---
    m_a = _fbm_2d(lu, lv, 8, 8, 3, seed + 17, max_res=96)
    st_a = _fbm_2d(lu, lv, 22, 6, 3, seed + 31, max_res=96)
    rust_a = np.clip(_smoothstep(0.48, 0.74, m_a * 0.55 + st_a * 0.45 + 0.28 * (1.0 - lv)), 0.0, 1.0)
    c_org = np.array([0.62, 0.31, 0.105], dtype=np.float32)
    col_a = c_org[None, None, :] * (0.82 + 0.28 * m_a[:, :, None])
    col_a = col_a * (1.0 - 0.82 * rust_a[:, :, None]) + c_rust[None, None, :] * (0.82 * rust_a[:, :, None])
    albedo[half:, :half] = np.clip(col_a, 0.03, 0.94)
    orm[half:, :half] = np.dstack([
        np.clip(0.90 - 0.20 * rust_a, 0.50, 1.0),
        np.clip(0.50 + 0.36 * rust_a, 0.32, 0.90),
        np.clip(0.24 - 0.14 * rust_a, 0.05, 0.38),
    ])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(0.54 + 0.10 * m_a - 0.28 * rust_a, strength=2.2, blur_r=1)

    # --- Q-B: Dark Steel Mast/Cage/Forks (lv < 0.80) & Chrome Hydraulic Ram (lv >= 0.80) ---
    m_b = _fbm_2d(lu, lv, 10, 10, 3, seed + 53, max_res=96)
    rust_b = _smoothstep(0.56, 0.80, m_b)
    chrome_m = _smoothstep(0.79, 0.82, lv)
    c_steel = np.array([0.165, 0.175, 0.185], dtype=np.float32)[None, None, :] * (0.84 + 0.26 * m_b[:, :, None])
    c_steel = c_steel * (1.0 - 0.58 * rust_b[:, :, None]) + c_rust[None, None, :] * (0.58 * rust_b[:, :, None])
    c_chrome = np.array([0.80, 0.82, 0.85], dtype=np.float32)
    col_b = c_steel * (1.0 - chrome_m[:, :, None]) + c_chrome[None, None, :] * chrome_m[:, :, None]
    albedo[half:, half:] = np.clip(col_b, 0.03, 0.95)
    orm[half:, half:] = np.dstack([
        np.clip(0.88 - 0.18 * rust_b * (1.0 - chrome_m), 0.52, 1.0),
        np.clip((0.46 + 0.32 * rust_b) * (1.0 - chrome_m) + 0.16 * chrome_m, 0.14, 0.88),
        np.clip((0.76 - 0.42 * rust_b) * (1.0 - chrome_m) + 0.96 * chrome_m, 0.18, 0.98),
    ])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(0.52 + 0.12 * m_b * (1.0 - chrome_m), strength=1.8, blur_r=1)

    # --- Q-C: Chunky Pneumatic Tire Tread Rubber ---
    m_t = _fbm_2d(lu, lv, 10, 10, 2, seed + 79, max_res=64)
    # Bold chevron tread lugs running across center band lv in [0.15, 0.85]!
    in_tread = _smoothstep(0.14, 0.20, lv) * (1.0 - _smoothstep(0.80, 0.86, lv))
    lug = _smoothstep(0.36, 0.58, np.sin(lu * math.pi * 32.0 + np.abs(lv - 0.5) * 14.0) * 0.5 + 0.5) * in_tread
    c_rub = np.array([0.075, 0.075, 0.078], dtype=np.float32)[None, None, :] * (0.85 + 0.30 * lug[:, :, None])
    # Subtle muddy dust settled inside tire tread valleys.
    dust = (1.0 - lug) * in_tread * 0.35
    c_rub = c_rub * (1.0 - dust[:, :, None]) + np.array([0.22, 0.19, 0.15], dtype=np.float32)[None, None, :] * dust[
        :, :, None
    ]
    albedo[:half, :half] = np.clip(c_rub, 0.02, 0.80)
    orm[:half, :half] = np.dstack([
        np.clip(0.58 + 0.40 * lug + 0.32 * (1.0 - in_tread), 0.40, 1.0),
        np.clip(0.82 - 0.14 * lug + 0.08 * m_t, 0.55, 0.94),
        np.zeros_like(lu),
    ])
    normal[:half, :half] = _height_to_opengl_normal_quadrant(0.35 + 0.52 * lug, strength=3.4, blur_r=1)

    # --- Q-D: Cracked Dark Vinyl Seat & Matte Steering Wheel ---
    m_v = _fbm_2d(lu, lv, 12, 12, 3, seed + 107, max_res=64)
    c_vin = np.array([0.11, 0.105, 0.10], dtype=np.float32)[None, None, :] * (0.82 + 0.32 * m_v[:, :, None])
    albedo[:half, half:] = np.clip(c_vin, 0.03, 0.80)
    orm[:half, half:] = np.dstack([
        np.full_like(lu, 0.88),
        np.clip(0.56 + 0.22 * m_v, 0.38, 0.86),
        np.zeros_like(lu),
    ])
    normal[:half, half:] = _height_to_opengl_normal_quadrant(0.50 + 0.14 * m_v, strength=1.8, blur_r=1)

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_fuel_tank_atlas(size: int = TEXTURE_SIZE, seed: int = 2411) -> dict[str, np.ndarray]:
    """1024x1024 PBR atlas for Corroded Vertical Steel Fuel Tank (< 240 KB target!).

    Clean smooth multi-scale noise ensures sharp weathering AND ultra-compact JPEG@82 size!
    """
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    c_rust = np.array([0.40, 0.18, 0.085], dtype=np.float32)
    c_rust_dk = np.array([0.22, 0.10, 0.055], dtype=np.float32)

    # --- Q-A & Q-B: Weathered Pale Industrial Grey-Blue Tank Shell + Rust Streaks & Weld Bands ---
    m_a = _fbm_2d(lu, lv, 6, 6, 3, seed + 11, max_res=48)
    st_a = _fbm_2d(lu, lv, 16, 4, 3, seed + 23, max_res=48)
    weld = (
        np.exp(-(((lv - 0.14) / 0.012) ** 2))
        + np.exp(-(((lv - 0.86) / 0.012) ** 2))
        + np.exp(-(((lu - 0.50) / 0.010) ** 2))
    ).astype(np.float32)
    weld = np.clip(weld, 0.0, 1.0)
    rust_a = np.clip(_smoothstep(0.48, 0.74, m_a * 0.52 + st_a * 0.48 + 0.34 * weld), 0.0, 1.0)

    c_tank = np.array([0.44, 0.47, 0.49], dtype=np.float32)
    col_a = c_tank[None, None, :] * (0.86 + 0.24 * m_a[:, :, None])
    col_a = col_a * (1.0 - rust_a[:, :, None]) + (
        c_rust_dk[None, None, :] * (1.0 - st_a[:, :, None]) + c_rust[None, None, :] * st_a[:, :, None]
    ) * rust_a[:, :, None]
    h_a = (0.52 + 0.08 * m_a - 0.20 * rust_a + 0.26 * weld).astype(np.float32)
    orm_a = np.dstack([
        np.clip(0.92 - 0.20 * rust_a, 0.55, 1.0),
        np.clip(0.48 + 0.36 * rust_a, 0.32, 0.90),
        np.clip(0.46 - 0.30 * rust_a, 0.08, 0.72),
    ])
    nrm_a = _height_to_opengl_normal_quadrant(h_a, strength=1.8, blur_r=2)
    albedo[half:, :half] = np.clip(col_a, 0.04, 0.94)
    orm[half:, :half] = orm_a
    normal[half:, :half] = nrm_a

    # Q-B: Darker corroded steel pipes, flanges & support legs.
    m_b = _fbm_2d(lu, lv, 6, 6, 2, seed + 41, max_res=32)
    rust_b = _smoothstep(0.44, 0.72, m_b)
    c_pipe = np.array([0.24, 0.25, 0.26], dtype=np.float32)[None, None, :] * (0.85 + 0.24 * m_b[:, :, None])
    col_b = c_pipe * (1.0 - 0.75 * rust_b[:, :, None]) + c_rust[None, None, :] * (0.75 * rust_b[:, :, None])
    albedo[half:, half:] = np.clip(col_b, 0.04, 0.92)
    orm[half:, half:] = np.dstack([
        np.clip(0.88 - 0.16 * rust_b, 0.55, 1.0),
        np.clip(0.50 + 0.34 * rust_b, 0.32, 0.90),
        np.clip(0.62 - 0.38 * rust_b, 0.12, 0.84),
    ])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(0.50 + 0.10 * m_b, strength=1.4, blur_r=2)

    # Q-C: Weathered Red-Oxide Valve Handwheels.
    c_valv = np.array([0.52, 0.14, 0.11], dtype=np.float32)[None, None, :] * (0.84 + 0.26 * m_b[:, :, None])
    albedo[:half, :half] = np.clip(c_valv, 0.04, 0.90)
    orm[:half, :half] = np.dstack([np.full_like(lu, 0.88), np.full_like(lu, 0.48), np.full_like(lu, 0.28)])
    normal[:half, :half] = np.dstack([np.full_like(lu, 0.5), np.full_like(lu, 0.5), np.ones_like(lu)])

    # Q-D: White Pressure Gauge Dial Face with crisp black tick arc & red needle!
    du = lu - 0.5
    dv = lv - 0.5
    rad = np.sqrt(du * du + dv * dv)
    ang = np.arctan2(dv, du)
    dial_face = np.full((half, half, 3), 0.88, dtype=np.float32)
    # Dark outer bezel ring + tick ring + dark pointer needle at ~40 deg.
    bezel = _smoothstep(0.40, 0.43, rad)
    ticks = (_smoothstep(0.30, 0.32, rad) * (1.0 - _smoothstep(0.37, 0.39, rad))) * _smoothstep(
        0.55, 0.72, np.sin(ang * 14.0) * 0.5 + 0.5
    )
    needle = (rad < 0.34) & (np.abs(ang - 0.65) < 0.06)
    dial_face = dial_face * (1.0 - 0.85 * bezel[:, :, None]) + np.array([0.12, 0.13, 0.14], dtype=np.float32)[
        None, None, :
    ] * (0.85 * bezel[:, :, None])
    dial_face = dial_face * (1.0 - 0.80 * ticks[:, :, None])
    dial_face[needle] = np.array([0.75, 0.12, 0.10], dtype=np.float32)
    albedo[:half, half:] = np.clip(dial_face, 0.04, 0.96)
    orm[:half, half:] = np.dstack([np.full_like(lu, 0.92), np.full_like(lu, 0.22), np.full_like(lu, 0.15)])
    normal[:half, half:] = np.dstack([np.full_like(lu, 0.5), np.full_like(lu, 0.5), np.ones_like(lu)])

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_cable_reel_atlas(size: int = TEXTURE_SIZE, seed: int = 2503) -> dict[str, np.ndarray]:
    """1024x1024 PBR atlas for Heavy Weathered Wooden/Steel Cable Spool (< 180 KB target!)."""
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # --- Q-A: Weathered Wooden Spool Flanges (radial/parallel weathered planks + bolt grime) ---
    m_w = _fbm_2d(lu, lv, 6, 4, 3, seed + 11, max_res=40)
    grain = _fbm_2d(lu, lv, 4, 24, 2, seed + 23, max_res=40)
    board_seam = np.exp(-(((np.mod(lu * 6.0, 1.0) - 0.03) / 0.020) ** 2)).astype(np.float32)
    c_plank = np.array([0.38, 0.31, 0.23], dtype=np.float32)[None, None, :] * (
        0.84 + 0.24 * m_w[:, :, None] + 0.10 * grain[:, :, None]
    )
    c_plank *= (1.0 - 0.52 * board_seam[:, :, None])
    albedo[half:, :half] = np.clip(c_plank, 0.04, 0.92)
    orm[half:, :half] = np.dstack([
        np.clip(0.92 - 0.36 * board_seam, 0.42, 1.0),
        np.clip(0.78 - 0.10 * grain, 0.56, 0.92),
        np.zeros_like(lu),
    ])
    normal[half:, :half] = _height_to_opengl_normal_quadrant(0.55 + 0.10 * grain - 0.36 * board_seam, strength=2.0, blur_r=2)

    # --- Q-B: Rusted Steel Hub Plates & Perimeter Rim Bands ---
    m_s = _fbm_2d(lu, lv, 6, 6, 2, seed + 41, max_res=32)
    rust_s = _smoothstep(0.50, 0.78, m_s)
    c_st = np.array([0.22, 0.23, 0.24], dtype=np.float32)[None, None, :] * (0.85 + 0.26 * m_s[:, :, None])
    c_st = c_st * (1.0 - 0.72 * rust_s[:, :, None]) + np.array([0.38, 0.17, 0.08], dtype=np.float32)[
        None, None, :
    ] * (0.72 * rust_s[:, :, None])
    albedo[half:, half:] = np.clip(c_st, 0.04, 0.90)
    orm[half:, half:] = np.dstack([
        np.clip(0.88 - 0.16 * rust_s, 0.55, 1.0),
        np.clip(0.48 + 0.34 * rust_s, 0.32, 0.88),
        np.clip(0.72 - 0.44 * rust_s, 0.14, 0.86),
    ])
    normal[half:, half:] = _height_to_opengl_normal_quadrant(0.50 + 0.10 * m_s, strength=1.4, blur_r=2)

    # --- Q-C & Q-D: Thick Ribbed Dark Armored Marine Power Cable Drum Core ---
    m_c = _fbm_2d(lu, lv, 5, 5, 2, seed + 67, max_res=24)
    coil_wave = 0.5 + 0.5 * np.sin(lv * math.pi * 14.0)
    c_cab = np.array([0.115, 0.122, 0.130], dtype=np.float32)[None, None, :] * (
        0.78 + 0.34 * coil_wave[:, :, None] + 0.10 * m_c[:, :, None]
    )
    orm_c = np.dstack([
        np.clip(0.68 + 0.30 * coil_wave, 0.52, 1.0),
        np.clip(0.66 - 0.12 * coil_wave, 0.44, 0.84),
        np.full_like(lu, 0.14),
    ])
    nrm_c = _height_to_opengl_normal_quadrant(0.32 + 0.45 * coil_wave, strength=1.8, blur_r=2)
    albedo[:half, :half] = np.clip(c_cab, 0.02, 0.84)
    orm[:half, :half] = orm_c
    normal[:half, :half] = nrm_c
    albedo[:half, half:] = np.clip(c_cab, 0.02, 0.84)
    orm[:half, half:] = orm_c
    normal[:half, half:] = nrm_c

    return {"albedo": albedo, "orm": orm, "normal": normal}


def synthesize_jersey_barrier_atlas(size: int = TEXTURE_SIZE, seed: int = 2609) -> dict[str, np.ndarray]:
    """1024x1024 PBR atlas for Chipped Weathered Concrete Jersey Barrier (< 160 KB target!)."""
    half = size // 2
    lu, lv = _quadrant_grid(half)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    orm = np.zeros((size, size, 3), dtype=np.float32)
    normal = np.zeros((size, size, 3), dtype=np.float32)

    # --- Q-A & Q-B: Cast Weathered Marine Concrete + Mossy Base + Hairline Cracks & Rust Bleed ---
    m_c = _fbm_2d(lu, lv, 6, 6, 3, seed + 13, max_res=36)
    st_c = _fbm_2d(lu, lv, 14, 4, 2, seed + 29, max_res=32)
    moss = (1.0 - _smoothstep(0.06, 0.34, lv + 0.14 * (m_c - 0.5))) * (0.55 + 0.45 * m_c)
    rust_bleed = _smoothstep(0.72, 0.96, lu) * _smoothstep(0.45, 0.92, lv) * _smoothstep(0.40, 0.72, st_c)

    c_conc = np.array([0.58, 0.585, 0.57], dtype=np.float32)
    c_moss = np.array([0.19, 0.24, 0.13], dtype=np.float32)
    c_rbleed = np.array([0.42, 0.21, 0.11], dtype=np.float32)

    col_a = c_conc[None, None, :] * (0.86 + 0.24 * m_c[:, :, None])
    col_a = col_a * (1.0 - 0.72 * moss[:, :, None]) + c_moss[None, None, :] * (0.72 * moss[:, :, None])
    col_a = col_a * (1.0 - 0.75 * rust_bleed[:, :, None]) + c_rbleed[None, None, :] * (0.75 * rust_bleed[:, :, None])

    orm_a = np.dstack([
        np.clip(0.92 - 0.16 * moss, 0.62, 1.0),
        np.clip(0.84 - 0.08 * m_c + 0.06 * moss, 0.68, 0.95),
        np.zeros_like(lu),
    ])
    nrm_a = _height_to_opengl_normal_quadrant(0.50 + 0.16 * m_c, strength=1.6, blur_r=2)

    albedo[half:, :half] = np.clip(col_a, 0.05, 0.92)
    orm[half:, :half] = orm_a
    normal[half:, :half] = nrm_a
    albedo[half:, half:] = np.clip(col_a * 0.92, 0.05, 0.90)
    orm[half:, half:] = orm_a
    normal[half:, half:] = nrm_a

    # --- Q-C & Q-D: Exposed Corroded Ribbed Rebar Steel & Spalled Interior Concrete ---
    rib = 0.5 + 0.5 * np.sin(lv * math.pi * 24.0)
    c_reb = np.array([0.36, 0.16, 0.08], dtype=np.float32)[None, None, :] * (0.80 + 0.35 * rib[:, :, None])
    orm_r = np.dstack([np.full_like(lu, 0.84), np.full_like(lu, 0.72), np.full_like(lu, 0.42)])
    nrm_r = _height_to_opengl_normal_quadrant(0.4 + 0.4 * rib, strength=1.8, blur_r=2)
    albedo[:half, :half] = np.clip(c_reb, 0.04, 0.88)
    orm[:half, :half] = orm_r
    normal[:half, :half] = nrm_r
    albedo[:half, half:] = np.clip(c_reb, 0.04, 0.88)
    orm[:half, half:] = orm_r
    normal[:half, half:] = nrm_r

    return {"albedo": albedo, "orm": orm, "normal": normal}


# =============================================================================
# 3. Watertight Manifold Primitives & Quantitative Verification Engine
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
    cap_start_uv_box: tuple[float, float, float, float] | None = None,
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
        if cap_start_uv_box is not None:
            cu0, cu1, cv0, cv1 = cap_start_uv_box
            cu_m, cv_m = 0.5 * (cu0 + cu1), 0.5 * (cv0 + cv1)
            cu_r, cv_r = 0.45 * (cu1 - cu0), 0.45 * (cv1 - cv0)
            thetas = [2.0 * math.pi * (j / float(n_seg)) for j in range(n_seg)]
            for j in range(n_seg):
                jn = (j + 1) % n_seg
                faces.append((c_idx, jn, j))
                loop_uvs.append(
                    [
                        (cu_m, cv_m),
                        (cu_m + cu_r * math.cos(thetas[jn]), cv_m + cv_r * math.sin(thetas[jn])),
                        (cu_m + cu_r * math.cos(thetas[j]), cv_m + cv_r * math.sin(thetas[j])),
                    ]
                )
        else:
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
    u0, u1, v0, v1 = uv_box
    verts = np.array(
        [
            [x_min, y_min, z_min],
            [x_max, y_min, z_min],
            [x_max, y_max, z_min],
            [x_min, y_max, z_min],
            [x_min, y_min, z_max],
            [x_max, y_min, z_max],
            [x_max, y_max, z_max],
            [x_min, y_max, z_max],
        ],
        dtype=np.float64,
    )
    faces: list[tuple[int, ...]] = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (2, 3, 7, 6),
        (0, 4, 7, 3),
        (1, 2, 6, 5),
    ]
    quad_uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    loop_uvs = [list(quad_uv) for _ in faces]
    sharp: set[tuple[int, int]] = set()
    if all_sharp:
        for f in faces:
            for i in range(4):
                sharp.add(_edge_key(f[i], f[(i + 1) % 4]))
    return MeshPart(name=name, verts=verts, faces=faces, loop_uvs=loop_uvs, sharp_edges=sharp)


def _build_beam(
    name: str,
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    hu: float,
    hv: float,
    uv_box: tuple[float, float, float, float],
    up_hint: tuple[float, float, float] = (0.0, 0.0, 1.0),
) -> MeshPart:
    """Build a crisp rectangular structural steel beam between arbitrary 3D points p0 -> p1."""
    a = np.array(p0, dtype=np.float64)
    b = np.array(p1, dtype=np.float64)
    u_vec, v_vec, _ = _basis_from_tangent(b - a, np.array(up_hint, dtype=np.float64))
    u0, u1, v0, v1 = uv_box
    corners = [(hu, -hv), (hu, hv), (-hu, hv), (-hu, -hv)]
    r0 = np.array([a + su * u_vec + sv * v_vec for su, sv in corners], dtype=np.float64)
    r1 = np.array([b + su * u_vec + sv * v_vec for su, sv in corners], dtype=np.float64)
    return _loft_closed_tube(
        name=name,
        rings=[r0, r1],
        u_range=(u0, u1),
        v_per_ring=[v0, v1],
        sharp_rings={0, 1},
        sharp_cols={0, 1, 2, 3},
        cap_start=True,
        cap_end=True,
        cap_start_center=a,
        cap_end_center=b,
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
    n_rings: int = 2,
    up_hint: tuple[float, float, float] = (0.0, 0.0, 1.0),
    cap_start_uv_box: tuple[float, float, float, float] | None = None,
    cap_end_uv_box: tuple[float, float, float, float] | None = None,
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
        cap_start_uv_box=cap_start_uv_box,
        cap_end_uv_box=cap_end_uv_box,
    )


def _build_polyline_tube(
    name: str,
    points: list[tuple[float, float, float]],
    radius: float,
    n_seg: int,
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    up_hint: tuple[float, float, float] = (1.0, 0.0, 0.0),
) -> MeshPart:
    """Sweep a watertight cylindrical tube cleanly along an arbitrary 3D polyline (cables, pipes, rebar)."""
    pts = [np.array(p, dtype=np.float64) for p in points]
    n_pts = len(pts)
    if n_pts < 2:
        raise ValueError(f"Polyline '{name}' needs >= 2 points")
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    hint_arr = np.array(up_hint, dtype=np.float64)

    rings: list[np.ndarray] = []
    v_coords: list[float] = []
    v0, v1 = v_range

    prev_u: np.ndarray | None = None
    for i in range(n_pts):
        if i == 0:
            t_vec = _normalize(pts[1] - pts[0])
        elif i == n_pts - 1:
            t_vec = _normalize(pts[-1] - pts[-2])
        else:
            t_vec = _normalize(_normalize(pts[i] - pts[i - 1]) + _normalize(pts[i + 1] - pts[i]))

        if prev_u is None:
            u_vec, v_vec, _ = _basis_from_tangent(t_vec, hint_arr)
        else:
            # Parallel-transport frame smoothly so zero twist pinch along curved sweeps!
            u_proj = prev_u - float(np.dot(prev_u, t_vec)) * t_vec
            if float(np.linalg.norm(u_proj)) < 1e-6:
                u_vec, v_vec, _ = _basis_from_tangent(t_vec, hint_arr)
            else:
                u_vec = _normalize(u_proj)
                v_vec = _normalize(np.cross(t_vec, u_vec))
        prev_u = u_vec

        ring = np.zeros((n_seg, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            ring[j] = pts[i] + radius * (math.cos(th) * u_vec + math.sin(th) * v_vec)
        rings.append(ring)
        v_coords.append(v0 + (v1 - v0) * (i / float(n_pts - 1)))

    return _loft_closed_tube(
        name=name,
        rings=rings,
        u_range=u_range,
        v_per_ring=v_coords,
        sharp_rings={0, n_pts - 1},
        cap_start=True,
        cap_end=True,
        cap_start_center=pts[0],
        cap_end_center=pts[-1],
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


def verify_mesh_part(part: MeshPart) -> AssetQaMetrics:
    """Verify watertight manifoldness (non_manifold == 0), outward normals (vol > 0), UVs & bounds."""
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

    non_manifold = 0
    for (a, b), count in half_edge_counts.items():
        if count != 1 or half_edge_counts.get((b, a), 0) != 1:
            non_manifold += 1

    bmin = verts.min(axis=0)
    bmax = verts.max(axis=0)
    sz = bmax - bmin
    return AssetQaMetrics(
        name=part.name,
        vert_count=int(verts.shape[0]),
        face_count=len(part.faces),
        tri_count=tri_count,
        non_manifold_edges=non_manifold,
        bounds_min=(round(float(bmin[0]), 4), round(float(bmin[1]), 4), round(float(bmin[2]), 4)),
        bounds_max=(round(float(bmax[0]), 4), round(float(bmax[1]), 4), round(float(bmax[2]), 4)),
        size_xyz=(round(float(sz[0]), 4), round(float(sz[1]), 4), round(float(sz[2]), 4)),
        signed_volume_m3=signed_vol_6 / 6.0,
        is_manifold=(non_manifold == 0),
    )


def _assert_all_parts_watertight(parts: list[MeshPart]) -> list[AssetQaMetrics]:
    metrics = [verify_mesh_part(p) for p in parts]
    for m in metrics:
        if not m.is_manifold or m.signed_volume_m3 <= 0.0:
            raise RuntimeError(
                f"Sub-part '{m.name}' failed watertight check: non_manifold={m.non_manifold_edges}, vol={m.signed_volume_m3:.6e}"
            )
    return metrics


# =============================================================================
# 4. Asset 1: Ship-to-Shore (STS) Lattice Port Gantry Crane (10m x 21m x 15.8m)
# =============================================================================


def build_gantry_crane_sts_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build 100% watertight Ship-to-Shore Lattice Port Gantry Crane.

    Exact Metric Footprint:
      - Rail gauge along X = 10.0 m (bogie wheel tracks centered strictly at x = -5.0 and +5.0 m)
      - Leg longitudinal span along Y = 7.2 m (bogies at y = -3.6 and +3.6 m)
      - Clear portal archway underneath >= 8.4 m wide (X) x 6.2 m tall (Z)
      - Overall boom length along Y = 21.0 m (backreach y = -8.5 .. waterside boom y = +12.5 m)
      - Apex mast height = 15.80 m, bogie wheel drums flush at z = 0.000 m
    """
    parts: list[MeshPart] = []

    uv_red = (0.04, 0.46, 0.04, 0.46)        # Q-A: weathered red-oxide riveted steel
    uv_grey = (0.54, 0.96, 0.04, 0.22)       # Q-B lower: faded industrial grey gussets & frame
    uv_corr = (0.54, 0.96, 0.28, 0.48)       # Q-B upper: corrugated weathered machinery house
    uv_bogie = (0.04, 0.46, 0.54, 0.82)      # Q-C lower: oil-grimed dark iron bogies/ladder
    uv_cable = (0.06, 0.44, 0.88, 0.97)      # Q-C upper: matte black festoon & stay cables
    uv_cab = (0.54, 0.96, 0.54, 0.72)        # Q-D lower: operator cabin steel housing
    uv_glass = (0.56, 0.94, 0.78, 0.96)      # Q-D upper: dark reflective coastal cabin glass

    # -------------------------------------------------------------------------
    # 1. Four Heavy Multi-Wheel Rail Bogie Trucks at (x = +/-5.0 m, y = +/-3.6 m)
    # -------------------------------------------------------------------------
    for sx_lbl, bx in (("L", -5.0), ("R", 5.0)):
        for sy_lbl, by in (("Back", -3.6), ("Front", 3.6)):
            # Bogie equalizer sill box (z = 0.42..1.05 m, spanning along Y rail direction).
            parts.append(
                _build_box(f"STS_BogieSill_{sx_lbl}_{sy_lbl}", bx - 0.36, bx + 0.36, by - 1.25, by + 1.25, 0.42, 1.05, uv_bogie)
            )
            # Red-oxide top bogie pivot pedestal seat (z = 1.05..1.35 m).
            parts.append(
                _build_box(f"STS_BogieSeat_{sx_lbl}_{sy_lbl}", bx - 0.42, bx + 0.42, by - 0.58, by + 0.58, 1.05, 1.38, uv_red)
            )
            # Twin steel rail bumpers on bogie ends.
            for b_end, dy_b in (("N", -1.38), ("P", 1.38)):
                parts.append(
                    _build_box(
                        f"STS_BogieBump_{sx_lbl}_{sy_lbl}_{b_end}",
                        bx - 0.24,
                        bx + 0.24,
                        by + dy_b - 0.14,
                        by + dy_b + 0.14,
                        0.48,
                        0.82,
                        uv_bogie,
                    )
                )
            # 4 heavy flanged steel rail wheels per bogie (radius 0.34 m, flush at z = 0.000 m!)
            # arranged in twin tandem wheel pairs matching authentic heavy STS port bogies.
            for w_idx, dy_w in enumerate((-0.96, -0.34, 0.34, 0.96)):
                parts.append(
                    _build_cylinder_segment(
                        name=f"STS_Wheel_{sx_lbl}_{sy_lbl}_{w_idx}",
                        p0=(bx - 0.25, by + dy_w, 0.34),
                        p1=(bx + 0.25, by + dy_w, 0.34),
                        r0=0.34,
                        r1=0.34,
                        n_seg=12,
                        u_range=(0.05, 0.45),
                        v_range=(0.56, 0.80),
                    )
                )

    # Longitudinal bogie tie-bars connecting front & rear bogies along each rail track (z = 0.78..1.08 m).
    for sx_lbl, bx in (("L", -5.0), ("R", 5.0)):
        parts.append(_build_box(f"STS_SillTie_{sx_lbl}", bx - 0.24, bx + 0.24, -2.45, 2.45, 0.74, 1.04, uv_red))

    # -------------------------------------------------------------------------
    # 2. Riveted Gusseted A-Frame Portal Legs (x = +/-5.0 m) + Tall Apex Mast (z = 15.80 m)
    # -------------------------------------------------------------------------
    for sx_lbl, bx in (("L", -5.0), ("R", 5.0)):
        # Front & Rear A-frame main battered box legs converging from (y=+/-3.6, z=1.2) -> (y=+/-2.5, z=8.8).
        parts.append(_build_beam(f"STS_LegBack_{sx_lbl}", (bx, -3.60, 1.25), (bx, -2.55, 8.85), 0.34, 0.38, uv_red))
        parts.append(_build_beam(f"STS_LegFront_{sx_lbl}", (bx, 3.60, 1.25), (bx, 2.55, 8.85), 0.34, 0.38, uv_red))

        # Faded industrial grey riveted steel gusset shoulder plates wrapping upper & lower leg knees!
        parts.append(_build_box(f"STS_GussetTopB_{sx_lbl}", bx - 0.40, bx + 0.40, -3.15, -1.95, 7.65, 9.55, uv_grey))
        parts.append(_build_box(f"STS_GussetTopF_{sx_lbl}", bx - 0.40, bx + 0.40, 1.95, 3.15, 7.65, 9.55, uv_grey))
        parts.append(_build_box(f"STS_GussetLowB_{sx_lbl}", bx - 0.38, bx + 0.38, -3.92, -3.12, 1.25, 2.45, uv_grey))
        parts.append(_build_box(f"STS_GussetLowF_{sx_lbl}", bx - 0.38, bx + 0.38, 3.12, 3.92, 1.25, 2.45, uv_grey))

        # Horizontal side tie-beam & diagonal K-brace strictly in the x = +/-5.0 plane (portal X remains wide open!).
        parts.append(_build_beam(f"STS_SideTie_{sx_lbl}", (bx, -3.25, 4.10), (bx, 3.25, 4.10), 0.20, 0.24, uv_red))
        parts.append(_build_beam(f"STS_DiagA_{sx_lbl}", (bx, -3.15, 4.15), (bx, 0.00, 8.55), 0.16, 0.18, uv_grey))
        parts.append(_build_beam(f"STS_DiagB_{sx_lbl}", (bx, 3.15, 4.15), (bx, 0.00, 8.55), 0.16, 0.18, uv_grey))

        # Tall upper A-frame lattice tower rising from girder level (z = 9.0 m) to exact apex z = 15.80 m!
        parts.append(_build_beam(f"STS_ApexBack_{sx_lbl}", (bx, -2.55, 8.95), (bx, 0.60, 15.72), 0.26, 0.28, uv_grey))
        parts.append(_build_beam(f"STS_ApexFront_{sx_lbl}", (bx, 2.55, 8.95), (bx, 0.60, 15.72), 0.26, 0.28, uv_red))
        parts.append(_build_beam(f"STS_ApexMidTie_{sx_lbl}", (bx, -1.25, 12.10), (bx, 1.75, 12.10), 0.16, 0.18, uv_grey))
        parts.append(_build_box(f"STS_ApexCap_{sx_lbl}", bx - 0.34, bx + 0.34, 0.15, 1.05, 15.25, 15.80, uv_red))

    # Clear Portal Archway Transverse Cross-Beams (drive-through clearance: 8.6 m wide X x 6.2 m tall Z!).
    parts.append(_build_box("STS_PortalHeader_Back", -5.20, 5.20, -3.05, -2.50, 6.25, 6.95, uv_red))
    parts.append(_build_box("STS_PortalHeader_Front", -5.20, 5.20, 2.50, 3.05, 6.25, 6.95, uv_red))
    # Heavy upper transverse bridge box-girders carrying the twin 21 m cantilevered boom!
    parts.append(_build_box("STS_MainTransverse_Back", -5.30, 5.30, -3.05, -2.10, 8.45, 9.60, uv_red))
    parts.append(_build_box("STS_MainTransverse_Front", -5.30, 5.30, 2.10, 3.05, 8.45, 9.60, uv_red))
    # High apex cross-beam linking left & right 15.8 m apex heads.
    parts.append(_build_box("STS_ApexCrossBeam", -5.20, 5.20, 0.22, 0.98, 15.20, 15.78, uv_grey))

    # -------------------------------------------------------------------------
    # 3. Twin 21.0 m Cantilevered Box-Girder Overhead Boom (y = -8.50 .. +12.50 m)
    # -------------------------------------------------------------------------
    for sx_lbl, gx in (("L", -2.35), ("R", 2.35)):
        # Main longitudinal cantilevered box girder spanning exact 21.0 m along Y!
        parts.append(_build_box(f"STS_BoomGirder_{sx_lbl}", gx - 0.32, gx + 0.32, -8.50, 12.50, 8.55, 9.60, uv_red))
        # Faded grey upper steel flange wear strip along boom top.
        parts.append(_build_box(f"STS_BoomFlange_{sx_lbl}", gx - 0.38, gx + 0.38, -8.50, 12.50, 9.54, 9.68, uv_grey))
        # Vertical stiffener gusset ribs along outer boom girder flanks.
        for r_idx, ry in enumerate((-7.5, -5.2, -1.0, 1.0, 4.8, 7.6, 10.4)):
            parts.append(
                _build_box(f"STS_BoomRib_{sx_lbl}_{r_idx}", gx - 0.39, gx + 0.39, ry - 0.12, ry + 0.12, 8.58, 9.56, uv_grey)
            )

    # Transverse cross-ties & counterweight ballast across the twin 21 m girders.
    for t_idx, ty in enumerate((-8.30, -6.40, -4.40, -0.20, 4.60, 7.20, 9.80, 12.25)):
        parts.append(_build_box(f"STS_BoomTie_{t_idx}", -2.45, 2.45, ty - 0.16, ty + 0.16, 8.85, 9.48, uv_grey))
    # Heavy backreach counterweight block at y = -8.35..-6.85 m.
    parts.append(_build_box("STS_BackreachCounterweight", -2.55, 2.55, -8.35, -6.90, 8.20, 9.55, uv_grey))

    # -------------------------------------------------------------------------
    # 4. Tension Forestay & Backstay Cables fanning from 15.6 m Apex to Boom & Backreach
    # -------------------------------------------------------------------------
    stay_defs = [
        ("ForeOuter_L", (-4.80, 0.60, 15.55), (-2.35, 11.95, 9.62)),
        ("ForeOuter_R", (4.80, 0.60, 15.55), (2.35, 11.95, 9.62)),
        ("ForeInner_L", (-4.80, 0.60, 15.55), (-2.35, 6.80, 9.62)),
        ("ForeInner_R", (4.80, 0.60, 15.55), (2.35, 6.80, 9.62)),
        ("BackStay_L", (-4.80, 0.60, 15.55), (-2.35, -7.85, 9.62)),
        ("BackStay_R", (4.80, 0.60, 15.55), (2.35, -7.85, 9.62)),
    ]
    for sname, sp0, sp1 in stay_defs:
        parts.append(
            _build_cylinder_segment(
                name=f"STS_StayCable_{sname}",
                p0=sp0,
                p1=sp1,
                r0=0.065,
                r1=0.065,
                n_seg=6,
                u_range=(0.06, 0.44),
                v_range=(0.88, 0.96),
            )
        )

    # Diagonal boom lattice web trusses along the 21 m cantilevered girder flanks (iconic STS crane silhouette!).
    boom_ys = [-8.2, -6.2, -4.2, -2.2, -0.2, 1.8, 3.8, 5.8, 7.8, 9.8, 11.8]
    for sx_lbl, gx in (("L", -2.35), ("R", 2.35)):
        # Upper boom chord rail spanning Waterside & Backreach truss frame (z = 10.65 m).
        parts.append(_build_box(f"STS_UpperBoomChord_{sx_lbl}", gx - 0.14, gx + 0.14, -8.35, 12.20, 10.50, 10.74, uv_red))
        for b_i in range(len(boom_ys) - 1):
            ya, yb = boom_ys[b_i], boom_ys[b_i + 1]
            za, zb = (9.55, 10.60) if (b_i % 2 == 0) else (10.60, 9.55)
            parts.append(_build_beam(f"STS_BoomWeb_{sx_lbl}_{b_i}", (gx, ya, za), (gx, yb, zb), 0.09, 0.09, uv_grey))

    # -------------------------------------------------------------------------
    # 5. Corrugated Weathered Steel Machinery House + Pitched Roof + Exhaust Chimney
    # -------------------------------------------------------------------------
    # Perched cleanly on the backreach deck (y = -6.0..-1.4 m, x = -2.15..+2.15 m, z = 9.65..11.95 m).
    parts.append(_build_box("STS_MachHouse_Body", -2.15, 2.15, -6.00, -1.40, 9.65, 11.85, uv_corr))
    # Pitched gabled corrugated roof (2 sloped roof slabs meeting cleanly at ridge z = 12.52 m!).
    # Note: with up_hint=(0,1,0) and T in X-Z plane, u_vec lies normal to roof (thickness hu=0.08)
    # and v_vec runs along Y (half-length hv=2.50 -> 5.0 m total roof eaves overhang!).
    parts.append(
        _build_beam("STS_MachHouse_RoofL", (-2.42, -3.70, 11.78), (0.04, -3.70, 12.52), 0.08, 2.50, uv_corr, (0.0, 1.0, 0.0))
    )
    parts.append(
        _build_beam("STS_MachHouse_RoofR", (2.42, -3.70, 11.78), (-0.04, -3.70, 12.52), 0.08, 2.50, uv_corr, (0.0, 1.0, 0.0))
    )
    # Recessed side cooling louver boxes on both flanks of machinery house.
    parts.append(_build_box("STS_MachHouse_LouverL", -2.26, -2.12, -4.60, -3.20, 10.65, 11.30, uv_bogie))
    parts.append(_build_box("STS_MachHouse_LouverR", 2.12, 2.26, -4.60, -3.20, 10.65, 11.30, uv_bogie))
    # Exhaust stack chimney + rain cowl rising above the corrugated roof!
    parts.append(
        _build_cylinder_segment(
            name="STS_MachHouse_Chimney",
            p0=(-0.55, -5.15, 12.10),
            p1=(-0.55, -5.15, 13.65),
            r0=0.18,
            r1=0.16,
            n_seg=10,
            u_range=(0.06, 0.44),
            v_range=(0.56, 0.80),
        )
    )
    parts.append(
        _build_cylinder_segment(
            name="STS_MachHouse_ChimneyCap",
            p0=(-0.55, -5.15, 13.62),
            p1=(-0.55, -5.15, 13.78),
            r0=0.28,
            r1=0.10,
            n_seg=10,
            u_range=(0.06, 0.44),
            v_range=(0.56, 0.80),
        )
    )
    # Twin coastal floodlight pods mounted at the waterside boom tip (y = +12.35 m).
    for fl_lbl, flx in (("L", -1.95), ("R", 1.95)):
        parts.append(_build_box(f"STS_BoomLamp_{fl_lbl}", flx - 0.22, flx + 0.22, 12.22, 12.48, 8.20, 8.55, uv_cab))

    # -------------------------------------------------------------------------
    # 6. Top Maintenance Catwalk Deck & Steel Handrail Balustrades
    # -------------------------------------------------------------------------
    # Walkways flanking the outer edges of the main boom & backreach deck.
    parts.append(_build_box("STS_CatwalkDeck_Back", -2.95, 2.95, -8.45, -5.95, 9.56, 9.68, uv_bogie))
    parts.append(_build_box("STS_CatwalkDeck_L", -3.10, -2.55, -8.45, 12.35, 9.56, 9.68, uv_bogie))
    parts.append(_build_box("STS_CatwalkDeck_R", 2.55, 3.10, -8.45, 12.35, 9.56, 9.68, uv_bogie))

    # Top & mid horizontal handrails along both full-length boom catwalks + backreach end.
    for sx_lbl, rx in (("L", -3.04), ("R", 3.04)):
        for h_idx, hz in enumerate((10.22, 10.72)):
            parts.append(
                _build_box(f"STS_Handrail_{sx_lbl}_{h_idx}", rx - 0.03, rx + 0.03, -8.42, 12.32, hz - 0.03, hz + 0.03, uv_grey)
            )
        for p_idx, py in enumerate((-8.38, -5.60, -2.40, 0.80, 4.00, 7.20, 10.00, 12.28)):
            parts.append(
                _build_box(f"STS_Stanchion_{sx_lbl}_{p_idx}", rx - 0.03, rx + 0.03, py - 0.03, py + 0.03, 9.64, 10.74, uv_grey)
            )
    parts.append(_build_box("STS_Handrail_BackTop", -3.05, 3.05, -8.44, -8.38, 10.69, 10.75, uv_grey))
    parts.append(_build_box("STS_Handrail_BackMid", -3.05, 3.05, -8.44, -8.38, 10.19, 10.25, uv_grey))

    # -------------------------------------------------------------------------
    # 7. Suspended Glass-Windowed Operator Cabin under Waterside Girder
    # -------------------------------------------------------------------------
    # Hangs cleanly at y = +3.60..+5.75 m, z = 6.65..8.35 m (clear of the main portal!).
    parts.append(_build_box("STS_Cabin_Floor", -1.25, 1.25, 3.65, 5.75, 6.65, 6.95, uv_cab))
    parts.append(_build_box("STS_Cabin_Roof", -1.28, 1.28, 3.62, 5.88, 8.15, 8.38, uv_cab))
    parts.append(_build_box("STS_Cabin_RearWall", -1.24, 1.24, 3.66, 3.92, 6.92, 8.18, uv_cab))
    # Recessed dark reflective coastal glass box inside cabin perimeter.
    parts.append(_build_box("STS_Cabin_GlassCore", -1.16, 1.16, 3.90, 5.66, 6.94, 8.16, uv_glass))
    # 4 corner steel window mullions + lower kick sill around glass.
    parts.append(_build_box("STS_Cabin_Sill", -1.25, 1.25, 3.66, 5.74, 6.92, 7.22, uv_cab))
    for cx_lbl, cx in (("L", -1.20), ("R", 1.20)):
        parts.append(_build_box(f"STS_Cabin_MullF_{cx_lbl}", cx - 0.06, cx + 0.06, 5.64, 5.78, 6.94, 8.20, uv_cab))
        parts.append(_build_box(f"STS_Cabin_MullM_{cx_lbl}", cx - 0.05, cx + 0.05, 4.72, 4.82, 6.94, 8.20, uv_cab))
        parts.append(_build_beam(f"STS_Cabin_HangerF_{cx_lbl}", (cx, 5.45, 8.32), (cx * 1.85, 5.45, 8.95), 0.08, 0.08, uv_bogie))
        parts.append(_build_beam(f"STS_Cabin_HangerB_{cx_lbl}", (cx, 3.95, 8.32), (cx * 1.85, 3.95, 8.95), 0.08, 0.08, uv_bogie))

    # -------------------------------------------------------------------------
    # 8. Vertical Caged Steel Access Ladder running up Front-Left Leg (-5.0, -3.6)
    # -------------------------------------------------------------------------
    lx = -5.48
    ly = -3.30
    parts.append(_build_box("STS_LadderRail_A", lx - 0.04, lx + 0.04, ly - 0.28, ly - 0.22, 1.05, 10.65, uv_bogie))
    parts.append(_build_box("STS_LadderRail_B", lx - 0.04, lx + 0.04, ly + 0.22, ly + 0.28, 1.05, 10.65, uv_bogie))
    for r_i in range(18):
        rz = 1.40 + r_i * 0.48
        parts.append(_build_box(f"STS_LadderRung_{r_i}", lx - 0.025, lx + 0.025, ly - 0.24, ly + 0.24, rz - 0.02, rz + 0.02, uv_bogie))
    # 6 semicircular steel safety cage hoops along upper ladder (z = 3.2 .. 9.6 m).
    for h_i in range(6):
        hz = 3.20 + h_i * 1.25
        hoop_pts = [
            (lx - 0.46 * math.sin(a), ly - 0.44 * math.cos(a), hz)
            for a in np.linspace(0.0, math.pi, 7)
        ]
        parts.append(_build_polyline_tube(f"STS_CageHoop_{h_i}", hoop_pts, 0.026, 6, (0.05, 0.45), (0.56, 0.80), (0.0, 0.0, 1.0)))
    # Vertical safety cage spine bar connecting all hoops.
    parts.append(_build_box("STS_CageSpine", lx - 0.48, lx - 0.44, ly - 0.03, ly + 0.03, 3.15, 9.65, uv_bogie))

    # -------------------------------------------------------------------------
    # 9. Four Looped Hanging Black Festoon Power Cables draped under Backreach Girder
    # -------------------------------------------------------------------------
    for c_idx in range(4):
        ya = -7.85 + c_idx * 1.18
        yb = ya + 1.18
        fest_pts: list[tuple[float, float, float]] = []
        for s_i in range(7):
            t = s_i / 6.0
            py = ya + (yb - ya) * t
            # Realistic deep catenary sag loop hanging 1.35 m beneath the girder!
            sag = 1.35 * math.sin(math.pi * t)
            fest_pts.append((-2.35, py, 8.58 - sag))
        parts.append(
            _build_polyline_tube(f"STS_FestoonLoop_{c_idx}", fest_pts, 0.048, 6, (0.06, 0.44), (0.88, 0.97), (1.0, 0.0, 0.0))
        )

    # -------------------------------------------------------------------------
    # 10. Suspended Trolley Hoist & Red-Oxide Spreader Hook Block under Waterside Boom
    # -------------------------------------------------------------------------
    ty_hoist = 9.20
    parts.append(_build_box("STS_HoistTrolley", -2.20, 2.20, ty_hoist - 0.65, ty_hoist + 0.65, 8.32, 8.70, uv_bogie))
    for w_lbl, wx in (("L", -0.85), ("R", 0.85)):
        parts.append(
            _build_cylinder_segment(
                name=f"STS_HoistWire_{w_lbl}",
                p0=(wx, ty_hoist, 5.95),
                p1=(wx, ty_hoist, 8.35),
                r0=0.028,
                r1=0.028,
                n_seg=6,
                u_range=(0.06, 0.44),
                v_range=(0.88, 0.96),
            )
        )
    parts.append(_build_box("STS_SpreaderBeam", -1.45, 1.45, ty_hoist - 0.36, ty_hoist + 0.36, 5.55, 6.00, uv_red))

    grounded = _ground_parts_flush_z0(parts)
    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "GantryCraneSTS_AAA"), sub_qa


# =============================================================================
# 5. Asset 2: Weathered Rusted Steel Harbor Cargo Barge Hull (4.6 x 13.6 x 1.95 m)
# =============================================================================


def build_harbor_barge_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build 100% watertight Weathered Rusted Steel Flat-Deck Harbor Cargo Barge.

    Exact Metric Bounds:
      - Width X = 4.60 m (-2.30 .. +2.30 m)
      - Length Y = 13.60 m (-6.80 .. +6.80 m)
      - Height Z = 1.95 m (0.000 .. +1.950 m, deck level z = 1.45 m)
    """
    parts: list[MeshPart] = []

    uv_hull = (0.03, 0.47, 0.03, 0.47)       # Q-A: riveted marine steel + green-black tidal algae waterline
    uv_deck = (0.53, 0.97, 0.03, 0.47)       # Q-B: weathered timber deck planking + moss
    uv_coam = (0.04, 0.46, 0.54, 0.96)       # Q-C: corroded gunwale coaming & dunnage rails
    uv_iron = (0.54, 0.96, 0.54, 0.96)       # Q-D: cast-iron twin-bitt cleats & rubber tire fenders

    # -------------------------------------------------------------------------
    # 1. Sloped Marine Rake Bow & Stern Flared Steel Hull (z = 0.000 .. 1.450 m)
    # -------------------------------------------------------------------------
    stations = [
        (-6.80, 1.02, 1.12, 1.45, 1.96, 2.26),  # stern rake transom top
        (-6.15, 0.72, 0.85, 1.45, 2.02, 2.29),
        (-5.25, 0.28, 0.44, 1.45, 2.06, 2.30),
        (-4.45, 0.00, 0.16, 1.45, 2.08, 2.30),  # stern rake knuckle flush at z = 0.000 m!
        (-2.20, 0.00, 0.16, 1.45, 2.08, 2.30),
        (0.00, 0.00, 0.16, 1.45, 2.08, 2.30),
        (2.20, 0.00, 0.16, 1.45, 2.08, 2.30),
        (4.45, 0.00, 0.16, 1.45, 2.08, 2.30),   # bow rake knuckle flush at z = 0.000 m!
        (5.25, 0.28, 0.44, 1.45, 2.06, 2.30),
        (6.15, 0.72, 0.85, 1.45, 2.02, 2.29),
        (6.80, 1.02, 1.12, 1.45, 1.96, 2.26),   # bow rake transom top
    ]
    hull_rings: list[np.ndarray] = []
    for y, z_b, z_ch, z_d, hxb, hxd in stations:
        z_mid = 0.5 * (z_ch + z_d)
        hxm = 0.5 * (hxb + hxd) + 0.02
        ring = np.array(
            [
                [0.0, y, z_d],
                [hxd * 0.55, y, z_d],
                [hxd, y, z_d],
                [hxm, y, z_mid],
                [hxb + 0.04, y, z_ch],
                [hxb * 0.72, y, z_b],
                [0.0, y, z_b],
                [-hxb * 0.72, y, z_b],
                [-(hxb + 0.04), y, z_ch],
                [-hxm, y, z_mid],
                [-hxd, y, z_d],
                [-hxd * 0.55, y, z_d],
            ],
            dtype=np.float64,
        )
        hull_rings.append(ring)

    n_st = len(hull_rings)
    n_seg = 12
    h_faces: list[tuple[int, ...]] = []
    h_uvs: list[list[tuple[float, float]]] = []
    h_sharp: set[tuple[int, int]] = set()
    h_verts_list = [r for r in hull_rings]

    def _hull_uv(pt: np.ndarray) -> tuple[float, float]:
        u_pos = 0.04 + 0.42 * ((float(pt[1]) + 6.80) / 13.60)
        v_pos = 0.04 + 0.42 * max(0.0, min(1.0, float(pt[2]) / 1.45))
        return (u_pos, v_pos)

    for i in range(n_st - 1):
        r0, r1 = i * n_seg, (i + 1) * n_seg
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            a, b, c, d = r0 + j, r0 + jn, r1 + jn, r1 + j
            h_faces.append((a, b, c, d))
            h_uvs.append(
                [
                    _hull_uv(hull_rings[i][j]),
                    _hull_uv(hull_rings[i][jn]),
                    _hull_uv(hull_rings[i + 1][jn]),
                    _hull_uv(hull_rings[i + 1][j]),
                ]
            )
            if j in (2, 4, 5, 7, 8, 10):
                h_sharp.add(_edge_key(a, d))
    for ri in (0, 3, 7, n_st - 1):
        base = ri * n_seg
        for j in range(n_seg):
            h_sharp.add(_edge_key(base + j, base + (j + 1) % n_seg))

    c_stern = np.array([0.0, -6.80, 1.24], dtype=np.float64)
    c_bow = np.array([0.0, 6.80, 1.24], dtype=np.float64)
    h_verts_list.extend([c_stern.reshape(1, 3), c_bow.reshape(1, 3)])
    idx_s = n_st * n_seg
    idx_b = idx_s + 1
    for j in range(n_seg):
        jn = (j + 1) % n_seg
        h_faces.append((idx_s, jn, j))
        h_uvs.append([_hull_uv(c_stern), _hull_uv(hull_rings[0][jn]), _hull_uv(hull_rings[0][j])])
        base = (n_st - 1) * n_seg
        h_faces.append((idx_b, base + j, base + jn))
        h_uvs.append([_hull_uv(c_bow), _hull_uv(hull_rings[-1][j]), _hull_uv(hull_rings[-1][jn])])

    parts.append(MeshPart("Barge_RakedHull", np.vstack(h_verts_list), h_faces, h_uvs, h_sharp))

    # -------------------------------------------------------------------------
    # 2. Weathered Timber Deck Planking + Steel Cargo Dunnage Rails + Hatch Plates
    # -------------------------------------------------------------------------
    parts.append(_build_box("Barge_TimberDeck", -2.14, 2.14, -6.62, 6.62, 1.42, 1.49, uv_deck))
    for d_idx, dx in enumerate((-1.42, -0.48, 0.48, 1.42)):
        parts.append(_build_box(f"Barge_DunnageRail_{d_idx}", dx - 0.06, dx + 0.06, -5.65, 5.65, 1.48, 1.56, uv_coam))
    for h_lbl, hy in (("Aft", -5.95), ("Fore", 5.95)):
        parts.append(_build_box(f"Barge_DeckHatch_{h_lbl}", -0.42, 0.42, hy - 0.34, hy + 0.34, 1.48, 1.57, uv_coam))
        # Raised bilge ventilator standpipe beside each inspection hatch.
        parts.append(
            _build_cylinder_segment(
                name=f"Barge_VentPipe_{h_lbl}",
                p0=(0.78, hy, 1.48),
                p1=(0.78, hy, 1.88),
                r0=0.055,
                r1=0.068,
                n_seg=10,
                u_range=(0.06, 0.44),
                v_range=(0.56, 0.94),
            )
        )

    # -------------------------------------------------------------------------
    # 3. Raised Perimeter Steel Gunwale Coaming Wall + Stiffener Knees + Hung Tire Fenders
    # -------------------------------------------------------------------------
    for s_lbl, x0, x1 in (("Port", -2.29, -2.14), ("Stbd", 2.14, 2.29)):
        sgn = -1.0 if x0 < 0 else 1.0
        parts.append(_build_box(f"Barge_Coaming_{s_lbl}", x0, x1, -6.78, 6.78, 1.44, 1.84, uv_coam))
        parts.append(_build_box(f"Barge_CoamCap_{s_lbl}", x0 - 0.01, x1 + 0.01, -6.79, 6.79, 1.82, 1.88, uv_coam))
        rx0 = -2.30 if x0 < 0 else 2.22
        rx1 = -2.22 if x0 < 0 else 2.30
        parts.append(_build_box(f"Barge_RubStrake_{s_lbl}", rx0, rx1, -6.50, 6.50, 1.24, 1.38, uv_coam))
        kx0 = -2.16 if x0 < 0 else 1.98
        kx1 = -1.98 if x0 < 0 else 2.16
        for k_i in range(8):
            ky = -5.60 + k_i * 1.60
            parts.append(_build_box(f"Barge_Knee_{s_lbl}_{k_i}", kx0, kx1, ky - 0.05, ky + 0.05, 1.48, 1.82, uv_coam))
            # Exterior vertical steel hull strake fender rib restricted strictly to flat mid-body
            # (|ky| <= 4.00 m < 4.45 m rake knuckle) and tucked deep into flared hull (|x| = 2.10..2.29 m).
            if 1 <= k_i <= 6:
                ex0 = -2.29 if x0 < 0 else 2.10
                ex1 = -2.10 if x0 < 0 else 2.29
                parts.append(
                    _build_box(f"Barge_SideRib_{s_lbl}_{k_i}", ex0, ex1, ky - 0.04, ky + 0.04, 0.36, 1.40, uv_coam)
                )

        # Four hung weathered rubber marine tire fenders along each barge flank (matching ref_docks_bilge_catwalk!).
        # Seated cleanly inside +/-2.295 m so barge width stays exact 4.60 m!
        for t_i, ty in enumerate((-3.80, -1.30, 1.30, 3.80)):
            parts.append(
                _loft_closed_torus(
                    name=f"Barge_TireFender_{s_lbl}_{t_i}",
                    center=(sgn * 2.222, ty, 1.04),
                    axis_u=np.array([0.0, 1.0, 0.0], dtype=np.float64),
                    axis_v=np.array([0.0, 0.0, 1.0], dtype=np.float64),
                    axis_n=np.array([sgn, 0.0, 0.0], dtype=np.float64),
                    major_r=0.24,
                    minor_r=0.072,
                    n_major=12,
                    n_minor=6,
                    u_range=(0.55, 0.95),
                    v_range=(0.55, 0.95),
                )
            )
            # Hanging fender chain rod anchored up into gunwale coaming.
            parts.append(
                _build_cylinder_segment(
                    name=f"Barge_FenderChain_{s_lbl}_{t_i}",
                    p0=(sgn * 2.24, ty, 1.26),
                    p1=(sgn * 2.22, ty, 1.84),
                    r0=0.018,
                    r1=0.018,
                    n_seg=6,
                    u_range=(0.55, 0.95),
                    v_range=(0.55, 0.95),
                )
            )

    for e_lbl, y0, y1 in (("Stern", -6.79, -6.62), ("Bow", 6.62, 6.79)):
        parts.append(_build_box(f"Barge_EndCoam_{e_lbl}", -2.28, 2.28, y0, y1, 1.44, 1.86, uv_coam))

    # -------------------------------------------------------------------------
    # 4. Six Cast-Iron Twin-Bitt Deck Cleats / Mooring Bollards (apex z = 1.950 m!)
    # -------------------------------------------------------------------------
    for s_lbl, cx in (("Port", -1.96), ("Stbd", 1.96)):
        for c_idx, cy in enumerate((-4.85, 0.00, 4.85)):
            parts.append(_build_box(f"Barge_CleatBase_{s_lbl}_{c_idx}", cx - 0.14, cx + 0.14, cy - 0.34, cy + 0.34, 1.48, 1.56, uv_iron))
            for b_i, dy_b in enumerate((-0.16, 0.16)):
                parts.append(
                    _build_cylinder_segment(
                        name=f"Barge_CleatBitt_{s_lbl}_{c_idx}_{b_i}",
                        p0=(cx, cy + dy_b, 1.55),
                        p1=(cx, cy + dy_b, 1.95),
                        r0=0.068,
                        r1=0.076,
                        n_seg=10,
                        u_range=(0.55, 0.95),
                        v_range=(0.55, 0.95),
                    )
                )
            parts.append(
                _build_cylinder_segment(
                    name=f"Barge_CleatHorn_{s_lbl}_{c_idx}",
                    p0=(cx, cy - 0.30, 1.84),
                    p1=(cx, cy + 0.30, 1.84),
                    r0=0.036,
                    r1=0.036,
                    n_seg=8,
                    u_range=(0.55, 0.95),
                    v_range=(0.55, 0.95),
                )
            )

    grounded = _ground_parts_flush_z0(parts)
    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "HarborBarge_AAA"), sub_qa


# =============================================================================
# 6. Asset 3: Abandoned Rusted Counterbalance Port Forklift (1.38 x 3.15 x 2.25 m)
# =============================================================================


def build_port_forklift_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build 100% watertight Abandoned Rusted Counterbalance Port Forklift.

    Exact Metric Bounds:
      - Width X = 1.38 m (-0.69 .. +0.69 m)
      - Length Y = 3.15 m (-1.25 rear counterweight .. +1.90 twin steel forks along +Y_Blender / -Z_glTF)
      - Height Z = 2.25 m (0.000 tires flush .. +2.250 top of dual steel hydraulic mast)
    """
    parts: list[MeshPart] = []

    uv_org = (0.04, 0.46, 0.04, 0.46)        # Q-A: rusted faded industrial orange-ochre chassis
    uv_stl = (0.54, 0.96, 0.04, 0.36)        # Q-B lower: dark oil-stained steel mast/cage/forks
    uv_chr = (0.56, 0.94, 0.42, 0.48)        # Q-B upper: bright chrome hydraulic lift cylinder
    uv_vin = (0.54, 0.96, 0.54, 0.96)        # Q-D: cracked dark vinyl driver seat & steering wheel

    # -------------------------------------------------------------------------
    # 1. Four Chunky Treaded Pneumatic Tires + Bolted Rusted Steel Rims (flush z = 0.000 m!)
    # -------------------------------------------------------------------------
    wheel_specs = [
        ("FL", -0.57, 0.34, 0.34, 0.12),
        ("FR", 0.57, 0.34, 0.34, 0.12),
        ("RL", -0.54, -0.80, 0.25, 0.10),
        ("RR", 0.54, -0.80, 0.25, 0.10),
    ]
    n_tw = 20
    thetas = np.linspace(0.0, 2.0 * math.pi, n_tw, endpoint=False)
    for w_lbl, wx, wy, wr, wh in wheel_specs:
        out_sgn = -1.0 if wx < 0 else 1.0
        prof = [
            (-wh * 0.70, wr * 0.50, 0.55),
            (-wh, wr * 0.88, 0.62),
            (-wh * 0.78, wr * 1.00, 0.72),
            (wh * 0.78, wr * 1.00, 0.82),
            (wh, wr * 0.88, 0.90),
            (wh * 0.70, wr * 0.50, 0.95),
        ]
        rings: list[np.ndarray] = []
        vs: list[float] = []
        for dx, rad, uv_v in prof:
            ring = np.array([[wx + dx, wy + rad * math.cos(th), wr + rad * math.sin(th)] for th in thetas], dtype=np.float64)
            rings.append(ring)
            vs.append(uv_v)
        parts.append(
            _loft_closed_tube(
                name=f"Forklift_Tire_{w_lbl}",
                rings=rings,
                u_range=(0.04, 0.46),
                v_per_ring=vs,
                sharp_rings={0, 1, 4, 5},
                cap_start=True,
                cap_end=True,
            )
        )
        parts.append(
            _build_cylinder_segment(
                name=f"Forklift_Hub_{w_lbl}",
                p0=(wx - wh * 0.84, wy, wr),
                p1=(wx + wh * 0.84, wy, wr),
                r0=wr * 0.54,
                r1=wr * 0.54,
                n_seg=12,
                u_range=(0.55, 0.95),
                v_range=(0.05, 0.34),
            )
        )
        # 5 wheel hub lug bolts protruding crisply from recessed steel wheel rim (strictly within +/-wh).
        for lg_i in range(5):
            ang = math.radians(lg_i * 72.0)
            ly = wy + wr * 0.32 * math.cos(ang)
            lz = wr + wr * 0.32 * math.sin(ang)
            lx_in = wx + out_sgn * (wh * 0.78)
            lx_out = wx + out_sgn * (wh * 0.96)
            la, lb = (lx_in, lx_out) if lx_in < lx_out else (lx_out, lx_in)
            parts.append(
                _build_cylinder_segment(
                    name=f"Forklift_Lug_{w_lbl}_{lg_i}",
                    p0=(la, ly, lz),
                    p1=(lb, ly, lz),
                    r0=0.014,
                    r1=0.013,
                    n_seg=6,
                    u_range=(0.55, 0.95),
                    v_range=(0.05, 0.34),
                )
            )

    parts.append(_build_cylinder_segment("Forklift_Axle_F", (-0.54, 0.34, 0.34), (0.54, 0.34, 0.34), 0.07, 0.07, 8, (0.55, 0.95), (0.05, 0.34)))
    parts.append(_build_cylinder_segment("Forklift_Axle_R", (-0.52, -0.80, 0.25), (0.52, -0.80, 0.25), 0.06, 0.06, 8, (0.55, 0.95), (0.05, 0.34)))

    # -------------------------------------------------------------------------
    # 2. Rounded Cast-Iron Rear Counterweight + Stepped Orange-Ochre Chassis Body
    # -------------------------------------------------------------------------
    cw_levels = [
        (0.28, 0.94, 0.06),
        (0.36, 1.00, 0.14),
        (0.96, 1.00, 0.38),
        (1.06, 0.92, 0.44),
    ]
    cw_thetas = np.linspace(0.0, 2.0 * math.pi, 18, endpoint=False)
    cw_rings: list[np.ndarray] = []
    cw_vs: list[float] = []
    for z, sc, uv_v in cw_levels:
        ring = np.zeros((18, 3), dtype=np.float64)
        for j, th in enumerate(cw_thetas):
            ct, st = math.cos(th), math.sin(th)
            x = math.copysign(abs(ct) ** 0.72, ct) * 0.61 * sc
            if st < 0.0:
                y = -0.82 + st * 0.43 * sc
            else:
                y = -0.82 + (st ** 0.55) * 0.34 * sc
            ring[j] = (x, y, z)
        cw_rings.append(ring)
        cw_vs.append(uv_v)
    parts.append(
        _loft_closed_tube(
            name="Forklift_Counterweight",
            rings=cw_rings,
            u_range=(0.04, 0.46),
            v_per_ring=cw_vs,
            sharp_rings={0, 1, 2, 3},
            cap_start=True,
            cap_end=True,
        )
    )
    # Recessed rear radiator louver slats + vertical steel exhaust pipe stub on counterweight.
    for gr_i in range(4):
        gz = 0.56 + gr_i * 0.08
        parts.append(_build_box(f"Forklift_RearGrille_{gr_i}", -0.26, 0.26, -1.245, -1.16, gz - 0.015, gz + 0.015, uv_stl))
    parts.append(_build_cylinder_segment("Forklift_ExhaustPipe", (-0.42, -1.08, 0.98), (-0.42, -1.12, 1.48), 0.028, 0.025, 8, (0.55, 0.95), (0.05, 0.34)))

    parts.append(_build_box("Forklift_LowerChassis", -0.52, 0.52, -0.78, 0.58, 0.24, 0.54, uv_org))
    parts.append(_build_box("Forklift_EngineHood", -0.44, 0.44, -0.74, -0.05, 0.52, 1.02, uv_org))
    parts.append(_build_box("Forklift_FrontCowl", -0.46, 0.46, 0.26, 0.60, 0.52, 1.18, uv_org))
    parts.append(_build_box("Forklift_Skirt_L", -0.64, -0.44, -0.55, 0.02, 0.26, 0.68, uv_org))
    parts.append(_build_box("Forklift_Skirt_R", 0.44, 0.64, -0.55, 0.02, 0.26, 0.68, uv_org))
    parts.append(_build_box("Forklift_Fender_L", -0.67, -0.44, 0.06, 0.62, 0.68, 0.78, uv_org))
    parts.append(_build_box("Forklift_Fender_R", 0.44, 0.67, 0.06, 0.62, 0.68, 0.78, uv_org))

    # -------------------------------------------------------------------------
    # 3. Contoured Vinyl Driver Seat + Tilted Steering Column, Wheel & Control Levers
    # -------------------------------------------------------------------------
    parts.append(_build_box("Forklift_SeatBase", -0.22, 0.22, -0.52, -0.10, 1.02, 1.14, uv_vin))
    parts.append(_build_beam("Forklift_SeatBack", (0.0, -0.50, 1.10), (0.0, -0.60, 1.56), 0.21, 0.055, uv_vin, (1.0, 0.0, 0.0)))
    parts.append(_build_cylinder_segment("Forklift_SteerCol", (0.0, 0.42, 0.76), (0.0, 0.14, 1.32), 0.036, 0.028, 8, (0.55, 0.95), (0.05, 0.34)))
    parts.append(
        _loft_closed_torus(
            name="Forklift_SteerWheel",
            center=(0.0, 0.12, 1.34),
            axis_u=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            axis_v=np.array([0.0, 0.85, 0.52], dtype=np.float64),
            axis_n=np.array([0.0, -0.52, 0.85], dtype=np.float64),
            major_r=0.16,
            minor_r=0.018,
            n_major=14,
            n_minor=6,
            u_range=(0.55, 0.95),
            v_range=(0.55, 0.95),
        )
    )
    for lv_i, lx in enumerate((0.22, 0.29)):
        parts.append(_build_cylinder_segment(f"Forklift_Lever_{lv_i}", (lx, 0.34, 1.14), (lx, 0.24, 1.38), 0.012, 0.016, 6, (0.55, 0.95), (0.55, 0.95)))

    # -------------------------------------------------------------------------
    # 4. Open 4-Post Tubular Steel ROPS Safety Overhead Guard Cage + Work Headlights
    # -------------------------------------------------------------------------
    for s_lbl, sx in (("L", -0.50), ("R", 0.50)):
        parts.append(_build_beam(f"Forklift_ROPS_Front_{s_lbl}", (sx, 0.50, 0.74), (sx, 0.24, 2.12), 0.036, 0.036, uv_stl))
        parts.append(_build_beam(f"Forklift_ROPS_Rear_{s_lbl}", (sx, -1.04, 1.00), (sx, -0.84, 2.12), 0.038, 0.038, uv_stl))
        parts.append(_build_beam(f"Forklift_ROPS_SideRail_{s_lbl}", (sx, -0.86, 2.12), (sx, 0.26, 2.12), 0.036, 0.036, uv_stl))
        # Twin round work headlight housings mounted on the front ROPS pillars.
        parts.append(
            _build_cylinder_segment(
                name=f"Forklift_Headlight_{s_lbl}",
                p0=(sx, 0.34, 1.66),
                p1=(sx, 0.44, 1.66),
                r0=0.056,
                r1=0.058,
                n_seg=10,
                u_range=(0.55, 0.95),
                v_range=(0.05, 0.34),
                cap_end_uv_box=(0.56, 0.94, 0.42, 0.48),
            )
        )
        # Twin hydraulic mast tilt cylinders connecting chassis cowling -> mast base!
        parts.append(
            _build_cylinder_segment(
                name=f"Forklift_TiltCyl_{s_lbl}",
                p0=(sx * 0.68, 0.16, 0.56),
                p1=(sx * 0.68, 0.64, 0.56),
                r0=0.034,
                r1=0.026,
                n_seg=8,
                u_range=(0.55, 0.95),
                v_range=(0.05, 0.34),
            )
        )
    parts.append(_build_box("Forklift_ROPS_FrontBar", -0.52, 0.52, 0.20, 0.28, 2.08, 2.16, uv_stl))
    parts.append(_build_box("Forklift_ROPS_RearBar", -0.52, 0.52, -0.88, -0.80, 2.08, 2.16, uv_stl))
    for sl_i, sl_x in enumerate((-0.30, -0.10, 0.10, 0.30)):
        parts.append(_build_box(f"Forklift_ROPS_Slat_{sl_i}", sl_x - 0.018, sl_x + 0.018, -0.82, 0.22, 2.10, 2.15, uv_stl))

    # -------------------------------------------------------------------------
    # 5. Dual Vertical Steel Hydraulic Mast + Chrome Lift Ram + Backrest Grille + Twin 1.15m Forks!
    # -------------------------------------------------------------------------
    for s_lbl, mx in (("L", -0.34), ("R", 0.34)):
        parts.append(_build_box(f"Forklift_MastOuter_{s_lbl}", mx - 0.065, mx + 0.065, 0.60, 0.77, 0.16, 2.25, uv_stl))
        parts.append(_build_box(f"Forklift_MastInner_{s_lbl}", mx - 0.045, mx + 0.045, 0.64, 0.74, 0.22, 2.20, uv_stl))
        # Twin vertical mast lift chains + upper chain pulley sheaves.
        parts.append(_build_box(f"Forklift_LiftChain_{s_lbl}", mx * 0.52 - 0.016, mx * 0.52 + 0.016, 0.68, 0.72, 0.45, 2.02, uv_stl))
        parts.append(
            _build_cylinder_segment(
                name=f"Forklift_ChainSheave_{s_lbl}",
                p0=(mx * 0.52 - 0.03, 0.68, 2.04),
                p1=(mx * 0.52 + 0.03, 0.68, 2.04),
                r0=0.055,
                r1=0.055,
                n_seg=10,
                u_range=(0.55, 0.95),
                v_range=(0.05, 0.34),
            )
        )
    for ct_i, ctz in enumerate((0.26, 0.85, 1.52, 2.18)):
        parts.append(_build_box(f"Forklift_MastTie_{ct_i}", -0.35, 0.35, 0.61, 0.72, ctz - 0.04, ctz + 0.04, uv_stl))
    parts.append(_build_cylinder_segment("Forklift_HydBarrel", (0.0, 0.66, 0.22), (0.0, 0.66, 1.48), 0.052, 0.052, 10, (0.55, 0.95), (0.05, 0.34)))
    parts.append(_build_cylinder_segment("Forklift_HydChrome", (0.0, 0.66, 1.46), (0.0, 0.66, 2.16), 0.032, 0.032, 10, (0.56, 0.94), (0.43, 0.47)))

    parts.append(_build_box("Forklift_CarriageBot", -0.48, 0.48, 0.75, 0.81, 0.14, 0.25, uv_stl))
    parts.append(_build_box("Forklift_CarriageTop", -0.48, 0.48, 0.75, 0.81, 0.50, 0.59, uv_stl))
    parts.append(_build_box("Forklift_BackrestTop", -0.48, 0.48, 0.75, 0.79, 1.06, 1.11, uv_stl))
    for br_i, brx in enumerate((-0.46, -0.23, 0.00, 0.23, 0.46)):
        parts.append(_build_box(f"Forklift_BackrestBar_{br_i}", brx - 0.02, brx + 0.02, 0.75, 0.79, 0.56, 1.08, uv_stl))

    for s_lbl, fx in (("L", -0.26), ("R", 0.26)):
        parts.append(_build_box(f"Forklift_ForkShank_{s_lbl}", fx - 0.055, fx + 0.055, 0.76, 0.83, 0.08, 0.58, uv_stl))
        tine_rings = [
            np.array([[fx - 0.055, 0.76, 0.132], [fx + 0.055, 0.76, 0.132], [fx + 0.055, 0.76, 0.080], [fx - 0.055, 0.76, 0.080]], dtype=np.float64),
            np.array([[fx - 0.055, 1.48, 0.122], [fx + 0.055, 1.48, 0.122], [fx + 0.055, 1.48, 0.080], [fx - 0.055, 1.48, 0.080]], dtype=np.float64),
            np.array([[fx - 0.048, 1.90, 0.095], [fx + 0.048, 1.90, 0.095], [fx + 0.048, 1.90, 0.080], [fx - 0.048, 1.90, 0.080]], dtype=np.float64),
        ]
        parts.append(
            _loft_closed_tube(
                name=f"Forklift_ForkTine_{s_lbl}",
                rings=tine_rings,
                u_range=(0.54, 0.96),
                v_per_ring=[0.05, 0.22, 0.34],
                sharp_rings={0, 1, 2},
                sharp_cols={0, 1, 2, 3},
                cap_start=True,
                cap_end=True,
            )
        )

    grounded = _ground_parts_flush_z0(parts)
    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "PortForklift_AAA"), sub_qa


# =============================================================================
# 7. Asset 4: Corroded Vertical Cylindrical Steel Fuel Tank (1.48m dia x 3.35m)
# =============================================================================


def build_industrial_fuel_tank_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build 100% watertight Corroded Vertical Cylindrical Steel Fuel/Bilge Tank.

    Exact Metric Bounds:
      - Diameter ~ 1.48 m (cylinder dia 1.32 m + bolted side pipe manifold & flanges)
      - Height Z = 3.350 m (bolted leg foot plates flush at z = 0.000 m .. top dial gauge z = 3.350 m)
    """
    parts: list[MeshPart] = []

    uv_pipe = (0.54, 0.96, 0.04, 0.46)       # Q-B: dark corroded steel pipes, flanges & legs
    uv_valv = (0.04, 0.46, 0.54, 0.96)       # Q-C: weathered red-oxide valve wheels

    tank_prof = [
        (0.400, 0.140, 0.04),
        (0.425, 0.350, 0.06),
        (0.490, 0.535, 0.09),
        (0.585, 0.635, 0.13),
        (0.680, 0.650, 0.17),
        (0.710, 0.658, 0.18),
        (0.740, 0.650, 0.19),
        (1.580, 0.650, 0.48),
        (2.400, 0.650, 0.77),
        (2.430, 0.658, 0.78),
        (2.460, 0.650, 0.79),
        (2.565, 0.632, 0.84),
        (2.670, 0.530, 0.89),
        (2.755, 0.340, 0.94),
        (2.800, 0.140, 0.97),
    ]
    n_seg = 22
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    t_rings: list[np.ndarray] = []
    t_vs: list[float] = []
    for z, rad, vf in tank_prof:
        ring = np.array([[rad * math.cos(th), rad * math.sin(th), z] for th in thetas], dtype=np.float64)
        t_rings.append(ring)
        t_vs.append(0.03 + 0.44 * vf)

    parts.append(
        _loft_closed_tube(
            name="FuelTank_VesselShell",
            rings=t_rings,
            u_range=(0.03, 0.47),
            v_per_ring=t_vs,
            sharp_rings={5, 9},
            cap_start=True,
            cap_end=True,
            cap_start_center=np.array([0.0, 0.0, 0.392], dtype=np.float64),
            cap_end_center=np.array([0.0, 0.0, 2.810], dtype=np.float64),
        )
    )

    parts.append(
        _build_cylinder_segment(
            name="FuelTank_InspectionBoss",
            p0=(0.0, 0.60, 1.04),
            p1=(0.0, 0.71, 1.04),
            r0=0.11,
            r1=0.105,
            n_seg=12,
            u_range=(0.55, 0.95),
            v_range=(0.05, 0.45),
        )
    )

    for l_i in range(4):
        ang = math.radians(45.0 + l_i * 90.0)
        lx, ly = 0.46 * math.cos(ang), 0.46 * math.sin(ang)
        parts.append(
            _build_cylinder_segment(
                name=f"FuelTank_Leg_{l_i}",
                p0=(lx, ly, 0.025),
                p1=(lx, ly, 0.660),
                r0=0.056,
                r1=0.056,
                n_seg=10,
                u_range=(0.55, 0.95),
                v_range=(0.05, 0.45),
            )
        )
        parts.append(_build_box(f"FuelTank_FootPlate_{l_i}", lx - 0.095, lx + 0.095, ly - 0.095, ly + 0.095, 0.000, 0.028, uv_pipe))

    # Main overhead discharge manifold hugging right side cleanly at x = +0.72 m -> total span ~1.48 m!
    manifold_pts = [
        (0.00, 0.00, 2.78),
        (0.00, 0.00, 3.04),
        (0.06, 0.00, 3.13),
        (0.16, 0.00, 3.16),
        (0.58, 0.00, 3.16),
        (0.68, 0.00, 3.12),
        (0.71, 0.00, 3.02),
        (0.71, 0.00, 0.62),
        (0.66, 0.00, 0.54),
        (0.50, 0.00, 0.54),
    ]
    parts.append(
        _build_polyline_tube(
            name="FuelTank_OverheadManifold",
            points=manifold_pts,
            radius=0.042,
            n_seg=10,
            u_range=(0.55, 0.95),
            v_range=(0.05, 0.45),
            up_hint=(0.0, 1.0, 0.0),
        )
    )
    for fl_idx, (fp0, fp1) in enumerate(
        [
            ((0.00, 0.00, 2.80), (0.00, 0.00, 2.86)),
            ((0.38, 0.00, 3.16), (0.44, 0.00, 3.16)),
            ((0.71, 0.00, 1.15), (0.71, 0.00, 1.21)),
            ((0.50, 0.00, 0.54), (0.56, 0.00, 0.54)),
        ]
    ):
        parts.append(_build_cylinder_segment(f"FuelTank_Flange_{fl_idx}", fp0, fp1, 0.078, 0.078, 10, (0.55, 0.95), (0.05, 0.45)))

    drain_pts = [
        (-0.54, 0.00, 0.56),
        (-0.65, 0.00, 0.56),
        (-0.68, 0.00, 0.51),
        (-0.68, 0.00, 0.24),
    ]
    parts.append(
        _build_polyline_tube(
            name="FuelTank_DrainPipe",
            points=drain_pts,
            radius=0.036,
            n_seg=8,
            u_range=(0.55, 0.95),
            v_range=(0.05, 0.45),
            up_hint=(0.0, 1.0, 0.0),
        )
    )
    parts.append(_build_cylinder_segment("FuelTank_DrainFlange", (-0.59, 0.00, 0.56), (-0.54, 0.00, 0.56), 0.068, 0.068, 10, (0.55, 0.95), (0.05, 0.45)))

    # Orient SideValve wheel in Y-Z plane (normal along +X) so it stays neatly inside X <= +0.80 m!
    for v_lbl, vc, v_ax_u, v_ax_v, v_ax_n, st_p0 in (
        ("SideValve", (0.71, 0.13, 1.38), np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), np.array([0.0, 1.0, 0.0]), (0.71, 0.02, 1.38)),
        ("DrainValve", (-0.61, 0.11, 0.56), np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), np.array([0.0, 1.0, 0.0]), (-0.61, 0.02, 0.56)),
    ):
        parts.append(_build_cylinder_segment(f"FuelTank_{v_lbl}_Stem", st_p0, vc, 0.018, 0.018, 6, (0.55, 0.95), (0.05, 0.45)))
        parts.append(
            _loft_closed_torus(
                name=f"FuelTank_{v_lbl}_Wheel",
                center=vc,
                axis_u=v_ax_u,
                axis_v=v_ax_v,
                axis_n=v_ax_n,
                major_r=0.082,
                minor_r=0.013,
                n_major=12,
                n_minor=6,
                u_range=(0.05, 0.45),
                v_range=(0.55, 0.95),
            )
        )
        parts.append(_build_box(f"FuelTank_{v_lbl}_SpokeH", vc[0] - 0.078, vc[0] + 0.078, vc[1] - 0.01, vc[1] + 0.01, vc[2] - 0.01, vc[2] + 0.01, uv_valv))
        parts.append(_build_box(f"FuelTank_{v_lbl}_SpokeV", vc[0] - 0.01, vc[0] + 0.01, vc[1] - 0.01, vc[1] + 0.01, vc[2] - 0.078, vc[2] + 0.078, uv_valv))

    parts.append(_build_cylinder_segment("FuelTank_GaugeStem", (0.34, 0.00, 3.18), (0.34, 0.00, 3.24), 0.018, 0.018, 8, (0.55, 0.95), (0.05, 0.45)))
    parts.append(
        _build_cylinder_segment(
            name="FuelTank_GaugeDial",
            p0=(0.34, -0.028, 3.275),
            p1=(0.34, 0.028, 3.275),
            r0=0.075,
            r1=0.075,
            n_seg=12,
            u_range=(0.55, 0.95),
            v_range=(0.05, 0.45),
            cap_end_uv_box=(0.54, 0.96, 0.54, 0.96),
        )
    )

    grounded = _ground_parts_flush_z0(parts)
    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "IndustrialFuelTank_AAA"), sub_qa


# =============================================================================
# 8. Asset 5: Heavy Weathered Wooden/Steel Cable Spool (1.36m dia x 0.92m wide)
# =============================================================================


def build_cable_reel_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build 100% watertight Heavy Weathered Wooden/Steel Industrial Cable Spool.

    Exact Metric Bounds:
      - Diameter = 1.360 m (y in [-0.68, +0.68], z in [0.000, +1.360] resting upright on rims!)
      - Width X = 0.920 m (-0.460 .. +0.460 m)
    """
    parts: list[MeshPart] = []

    r_flange = 0.680
    z_hub = r_flange
    n_seg = 20
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)

    for s_lbl, x_out, x_in in (("L", -0.448, -0.376), ("R", 0.448, 0.376)):
        xa, xb = (x_out, x_in) if x_out < x_in else (x_in, x_out)
        f_prof = [
            (xa, r_flange - 0.012, 0.04),
            (xa + 0.010, r_flange, 0.16),
            (xb - 0.010, r_flange, 0.34),
            (xb, r_flange - 0.012, 0.46),
        ]
        rings = [
            np.array([[x, rad * math.cos(th), z_hub + rad * math.sin(th)] for th in thetas], dtype=np.float64)
            for x, rad, _ in f_prof
        ]
        parts.append(
            _loft_closed_tube(
                name=f"CableReel_WoodFlange_{s_lbl}",
                rings=rings,
                u_range=(0.04, 0.46),
                v_per_ring=[v for _, _, v in f_prof],
                sharp_rings={0, 1, 2, 3},
                cap_start=True,
                cap_end=True,
                cap_start_uv_box=(0.04, 0.46, 0.04, 0.46),
                cap_end_uv_box=(0.04, 0.46, 0.04, 0.46),
            )
        )

        # Bolted rusted steel center hub plate sitting 12 mm proudly outside wood flange (zero z-fighting!).
        hx_lo = -0.460 if x_out < 0 else 0.444
        hx_hi = -0.444 if x_out < 0 else 0.460
        parts.append(
            _build_cylinder_segment(
                name=f"CableReel_SteelHub_{s_lbl}",
                p0=(hx_lo, 0.0, z_hub),
                p1=(hx_hi, 0.0, z_hub),
                r0=0.200,
                r1=0.200,
                n_seg=12,
                u_range=(0.54, 0.96),
                v_range=(0.04, 0.46),
                cap_start_uv_box=(0.55, 0.95, 0.05, 0.45),
                cap_end_uv_box=(0.55, 0.95, 0.05, 0.45),
            )
        )
        bx_lo = -0.460 if x_out < 0 else 0.445
        bx_hi = -0.445 if x_out < 0 else 0.460
        for b_i in range(6):
            ang = math.radians(b_i * 60.0 + 15.0)
            by = 0.36 * math.cos(ang)
            bz = z_hub + 0.36 * math.sin(ang)
            parts.append(
                _build_cylinder_segment(
                    name=f"CableReel_Bolt_{s_lbl}_{b_i}",
                    p0=(bx_lo, by, bz),
                    p1=(bx_hi, by, bz),
                    r0=0.024,
                    r1=0.022,
                    n_seg=6,
                    u_range=(0.55, 0.95),
                    v_range=(0.05, 0.45),
                )
            )

    n_coils = 9
    c_rings: list[np.ndarray] = []
    c_vs: list[float] = []
    c_thetas = np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False)
    x_drum_0, x_drum_1 = -0.386, 0.386
    n_c_rings = n_coils * 2 + 1
    for k in range(n_c_rings):
        t = k / float(n_c_rings - 1)
        xc = x_drum_0 + (x_drum_1 - x_drum_0) * t
        rad = 0.455 if (k % 2 == 0) else 0.492
        ring = np.array([[xc, rad * math.cos(th), z_hub + rad * math.sin(th)] for th in c_thetas], dtype=np.float64)
        c_rings.append(ring)
        c_vs.append(0.54 + 0.42 * t)

    parts.append(
        _loft_closed_tube(
            name="CableReel_WoundCableCore",
            rings=c_rings,
            u_range=(0.04, 0.46),
            v_per_ring=c_vs,
            cap_start=True,
            cap_end=True,
        )
    )

    parts.append(
        _build_cylinder_segment(
            name="CableReel_ArborSleeve",
            p0=(-0.456, 0.0, z_hub),
            p1=(0.456, 0.0, z_hub),
            r0=0.078,
            r1=0.078,
            n_seg=10,
            u_range=(0.55, 0.95),
            v_range=(0.05, 0.45),
        )
    )

    grounded = _ground_parts_flush_z0(parts)
    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "CableReel_AAA"), sub_qa


# =============================================================================
# 9. Asset 6: Chipped Concrete Jersey Barrier w/ Exposed Rebar (0.64x2.80x0.88m)
# =============================================================================


def build_jersey_barrier_mesh() -> tuple[MeshPart, list[AssetQaMetrics]]:
    """Build 100% watertight Chipped Weathered Concrete Highway/Port Jersey Barrier.

    Exact Metric Bounds:
      - Base Width X = 0.640 m (-0.320 .. +0.320 m)
      - Length Y = 2.800 m (-1.400 .. +1.400 m)
      - Height Z = 0.880 m (0.000 .. +0.880 m, flush at z = 0.000 m)
    """
    parts: list[MeshPart] = []

    uv_conc = (0.04, 0.46, 0.04, 0.14)
    # Three beveled bottom foot pedestals creating twin real daylight forklift/drainage slots!
    pedestals = [
        ("Pedestal_Back", -1.400, -0.940),
        ("Pedestal_Center", -0.560, 0.560),
        ("Pedestal_Front", 0.940, 1.400),
    ]
    for p_name, y0, y1 in pedestals:
        parts.append(_build_box(f"Jersey_{p_name}", -0.320, 0.320, y0, y1, 0.000, 0.135, uv_conc))

    # Rich 16-station weathered concrete profile with realistic crown micro-chips & shattered +Y corner scar!
    y_stations = [
        -1.400, -1.375, -1.200, -0.940, -0.560, -0.220, 0.000, 0.280,
        0.560, 0.880, 1.060, 1.160, 1.240, 1.310, 1.365, 1.400,
    ]
    jb_rings: list[np.ndarray] = []
    for k, y in enumerate(y_stations):
        end_bevel = 0.015 if k == 0 else 0.0
        # Subtle weathered concrete crown wear notches + deep chipped spall scar at +Y corner!
        micro_chip = 0.012 * math.exp(-(((y + 0.22) / 0.14) ** 2))
        chip_t = max(0.0, (y - 1.12) / (1.40 - 1.12))
        z_top_r = 0.880 - end_bevel - micro_chip - 0.155 * (chip_t ** 1.30)
        z_top_l = 0.880 - end_bevel - 0.5 * micro_chip - 0.055 * (chip_t ** 1.45)
        z_sh_r = 0.848 - 0.6 * micro_chip - 0.165 * (chip_t ** 1.25)
        z_sh_l = 0.848 - 0.048 * (chip_t ** 1.40)
        x_top_r = 0.088 - 0.035 * chip_t
        x_sh_r = 0.105 - 0.026 * chip_t

        # 16-vertex micro-beveled New Jersey concrete cross-section (U=+Z, V=+X -> U x V = +Y!).
        ring = np.array(
            [
                [0.000, y, 0.5 * (z_top_l + z_top_r)],
                [x_top_r, y, z_top_r],
                [x_sh_r, y, z_sh_r],
                [0.135, y, 0.580 - 0.04 * chip_t],
                [0.168, y, 0.355],
                [0.184, y, 0.320],
                [0.312 - end_bevel, y, 0.145],
                [0.320 - end_bevel, y, 0.115],
                [0.000, y, 0.115],
                [-(0.320 - end_bevel), y, 0.115],
                [-(0.312 - end_bevel), y, 0.145],
                [-0.184, y, 0.320],
                [-0.168, y, 0.355],
                [-0.135, y, 0.580],
                [-0.105, y, z_sh_l],
                [-0.088, y, z_top_l],
            ],
            dtype=np.float64,
        )
        jb_rings.append(ring)

    n_st = len(jb_rings)
    n_seg = 16
    b_faces: list[tuple[int, ...]] = []
    b_uvs: list[list[tuple[float, float]]] = []
    b_sharp: set[tuple[int, int]] = set()
    b_verts = [r for r in jb_rings]

    def _jb_uv(pt: np.ndarray) -> tuple[float, float]:
        u_pos = 0.04 + 0.42 * ((float(pt[1]) + 1.40) / 2.80)
        v_pos = 0.04 + 0.42 * max(0.0, min(1.0, float(pt[2]) / 0.88))
        return (u_pos, v_pos)

    for i in range(n_st - 1):
        r0, r1 = i * n_seg, (i + 1) * n_seg
        for j in range(n_seg):
            jn = (j + 1) % n_seg
            a, b, c, d = r0 + j, r0 + jn, r1 + jn, r1 + j
            b_faces.append((a, b, c, d))
            b_uvs.append(
                [
                    _jb_uv(jb_rings[i][j]),
                    _jb_uv(jb_rings[i][jn]),
                    _jb_uv(jb_rings[i + 1][jn]),
                    _jb_uv(jb_rings[i + 1][j]),
                ]
            )
            if j in (1, 2, 4, 5, 6, 7, 9, 10, 11, 12, 14, 15):
                b_sharp.add(_edge_key(a, d))
    for ri in (0, 1, 11, 14, n_st - 1):
        base = ri * n_seg
        for j in range(n_seg):
            b_sharp.add(_edge_key(base + j, base + (j + 1) % n_seg))

    c_start = np.array([0.0, -1.400, 0.42], dtype=np.float64)
    c_end = np.array([0.0, 1.400, 0.38], dtype=np.float64)
    b_verts.extend([c_start.reshape(1, 3), c_end.reshape(1, 3)])
    idx_s = n_st * n_seg
    idx_e = idx_s + 1
    for j in range(n_seg):
        jn = (j + 1) % n_seg
        b_faces.append((idx_s, jn, j))
        b_uvs.append([_jb_uv(c_start), _jb_uv(jb_rings[0][jn]), _jb_uv(jb_rings[0][j])])
        base = (n_st - 1) * n_seg
        b_faces.append((idx_e, base + j, base + jn))
        b_uvs.append([_jb_uv(c_end), _jb_uv(jb_rings[-1][j]), _jb_uv(jb_rings[-1][jn])])

    parts.append(MeshPart("Jersey_ConcreteBody", np.vstack(b_verts), b_faces, b_uvs, b_sharp))

    # Two bent exposed rusty steel rebar rods poking out of the chipped +Y concrete corner
    # (kept strictly inside Y <= +1.398 m and Z <= +0.875 m so exact 0.64x2.80x0.88 m bounds lock!).
    rebar_1 = [
        (0.025, 1.15, 0.780),
        (0.048, 1.23, 0.798),
        (0.072, 1.30, 0.835),
        (0.098, 1.36, 0.848),
        (0.118, 1.392, 0.822),
    ]
    rebar_2 = [
        (-0.015, 1.17, 0.735),
        (0.025, 1.24, 0.748),
        (0.062, 1.31, 0.742),
        (0.090, 1.36, 0.715),
        (0.110, 1.392, 0.678),
    ]
    parts.append(_build_polyline_tube("Jersey_ExposedRebar_1", rebar_1, 0.011, 10, (0.05, 0.45), (0.55, 0.95), (0.0, 0.0, 1.0)))
    parts.append(_build_polyline_tube("Jersey_ExposedRebar_2", rebar_2, 0.010, 10, (0.05, 0.45), (0.55, 0.95), (0.0, 0.0, 1.0)))

    # Subtle steel tie-rod eyes + recessed lifting anchor bosses on both ends.
    for e_lbl, ey in (("Back", -1.24), ("Mid", 0.00), ("Front", 1.02)):
        parts.append(
            _build_cylinder_segment(
                name=f"Jersey_TieBolt_{e_lbl}",
                p0=(-0.155, ey, 0.46),
                p1=(0.155, ey, 0.46),
                r0=0.015,
                r1=0.015,
                n_seg=10,
                u_range=(0.05, 0.45),
                v_range=(0.55, 0.95),
            )
        )
    # Exposed corroded vertical rebar stirrup loop inside the chipped corner pocket.
    parts.append(
        _loft_closed_torus(
            name="Jersey_RebarStirrup",
            center=(0.055, 1.29, 0.77),
            axis_u=np.array([0.0, 1.0, 0.0], dtype=np.float64),
            axis_v=np.array([0.0, 0.0, 1.0], dtype=np.float64),
            axis_n=np.array([1.0, 0.0, 0.0], dtype=np.float64),
            major_r=0.042,
            minor_r=0.008,
            n_major=10,
            n_minor=6,
            u_range=(0.05, 0.45),
            v_range=(0.55, 0.95),
        )
    )

    grounded = _ground_parts_flush_z0(parts)
    sub_qa = _assert_all_parts_watertight(grounded)
    return _merge_parts(grounded, "JerseyBarrier_AAA"), sub_qa


# =============================================================================
# 10. Blender 5.2.4 LTS Packing, GLB Export & 2x2 Studio Verification Sheet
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


def _render_overhaul_preview_sheet(
    bpy_mod: Any,
    objs: dict[str, Any],
    out_png: pathlib.Path,
    tmp_dir: pathlib.Path,
) -> None:
    """Render 2x2 1600x1600 studio verification sheet (STRICTLY AFTER exporting all 6 GLBs!)."""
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

    world = bpy_mod.data.worlds.new("_DocksOverhaulWorld")
    if world.node_tree is None:
        world.use_nodes = True
    bg_node = world.node_tree.nodes.get("Background")
    if bg_node is not None:
        bg_node.inputs["Color"].default_value = (0.18, 0.20, 0.22, 1.0)
        bg_node.inputs["Strength"].default_value = 0.78
    scene.world = world

    # Large matte coastal slate studio ground plane flush below z = 0.000 m.
    bpy_mod.ops.mesh.primitive_plane_add(size=80.0, location=(0.0, 0.0, -0.003))
    ground = bpy_mod.context.active_object
    ground.name = "_OverhaulStudioGround"
    gmat = bpy_mod.data.materials.new("_OverhaulStudioGroundMat")
    if gmat.node_tree is None:
        gmat.use_nodes = True
    gbsdf = gmat.node_tree.nodes.get("Principled BSDF")
    if gbsdf is not None:
        gbsdf.inputs["Base Color"].default_value = (0.13, 0.145, 0.16, 1.0)
        gbsdf.inputs["Roughness"].default_value = 0.86
    ground.data.materials.append(gmat)

    sun_data = bpy_mod.data.lights.new("_OverhaulSunKey", type="SUN")
    sun_data.energy = 3.2
    sun_data.color = (1.0, 0.95, 0.88)
    sun_obj = bpy_mod.data.objects.new("_OverhaulSunKey", sun_data)
    sun_obj.rotation_euler = (math.radians(48.0), math.radians(10.0), math.radians(-35.0))
    scene.collection.objects.link(sun_obj)

    fill_data = bpy_mod.data.lights.new("_OverhaulCoolFill", type="SUN")
    fill_data.energy = 2.35
    fill_data.color = (0.90, 0.94, 1.0)
    fill_obj = bpy_mod.data.objects.new("_OverhaulCoolFill", fill_data)
    fill_obj.rotation_euler = (math.radians(52.0), math.radians(-14.0), math.radians(135.0))
    scene.collection.objects.link(fill_obj)

    cam_data = bpy_mod.data.cameras.new("_OverhaulPreviewCam")
    cam_data.clip_start = 0.02
    cam_data.clip_end = 150.0
    cam_obj = bpy_mod.data.objects.new("_OverhaulPreviewCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    # Arrange the 3 kitbash props neatly for Panel 4 ONLY (GLBs were already exported at origin!).
    objs["tank"].location = (-1.05, 0.90, 0.0)
    objs["reel"].location = (1.10, 0.45, 0.0)
    objs["reel"].rotation_euler = (0.0, 0.0, math.radians(-30.0))
    objs["barrier"].location = (0.20, -1.10, 0.0)
    objs["barrier"].rotation_euler = (0.0, 0.0, math.radians(-58.0))

    panels_spec = (
        (["crane"], (-25.5, -10.5, 10.6), (0.0, 1.5, 7.6), 44.0, "1 STS GANTRY CRANE"),
        (["barge"], (11.5, 11.2, 5.8), (0.0, 0.0, 0.85), 46.0, "2 HARBOR CARGO BARGE"),
        (["forklift"], (3.45, 3.25, 1.85), (0.0, 0.28, 0.96), 48.0, "3 PORT FORKLIFT"),
        (["tank", "reel", "barrier"], (4.10, -4.55, 2.45), (0.05, -0.05, 1.12), 45.0, "4 TANK / REEL / BARRIER"),
    )

    tiles: list[np.ndarray] = []
    for idx, (vis_keys, cpos, ctgt, lens, label) in enumerate(panels_spec):
        vis_set = set(vis_keys)
        for k, ob in objs.items():
            ob.hide_render = k not in vis_set
        cam_data.lens = lens
        cam_obj.location = Vector(cpos)
        cam_obj.rotation_euler = (Vector(ctgt) - Vector(cpos)).to_track_quat("-Z", "Y").to_euler()
        tmp_panel = tmp_dir / f"overhaul_panel_{idx}.png"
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
        f"non_manifold={metrics.non_manifold_edges} manifold={metrics.is_manifold} "
        f"vol_m3={metrics.signed_volume_m3:.4f} bounds_min={metrics.bounds_min} "
        f"bounds_max={metrics.bounds_max} size_xyz={metrics.size_xyz} "
        f"glb_size={size_str} path={path_str}",
        flush=True,
    )


def _build_all_specs() -> list[tuple[str, str, str, MeshPart, AssetQaMetrics, tuple[int, int], float]]:
    """Build and verify all 6 overhaul assets, returning (key, filename, mat_name, part, qa, tri_rng, max_kb)."""
    builders = [
        ("crane", "gantry_crane_sts.glb", "Mat_GantryCraneSTS_AAA", build_gantry_crane_sts_mesh, (3600, 6200), 450.0),
        ("barge", "harbor_barge.glb", "Mat_HarborBarge_AAA", build_harbor_barge_mesh, (2000, 3200), 340.0),
        ("forklift", "port_forklift.glb", "Mat_PortForklift_AAA", build_port_forklift_mesh, (2200, 3400), 320.0),
        ("tank", "industrial_fuel_tank.glb", "Mat_IndustrialFuelTank_AAA", build_industrial_fuel_tank_mesh, (1500, 2400), 240.0),
        ("reel", "cable_reel.glb", "Mat_CableReel_AAA", build_cable_reel_mesh, (1000, 1600), 180.0),
        ("barrier", "jersey_barrier.glb", "Mat_JerseyBarrier_AAA", build_jersey_barrier_mesh, (800, 1400), 160.0),
    ]
    out: list[tuple[str, str, str, MeshPart, AssetQaMetrics, tuple[int, int], float]] = []
    for key, fname, mname, fn, tri_rng, max_kb in builders:
        part, _ = fn()
        qa = verify_mesh_part(part)
        out.append((key, fname, mname, part, qa, tri_rng, max_kb))
    return out


def _validate_asset_contracts(specs: list[tuple[str, str, str, MeshPart, AssetQaMetrics, tuple[int, int], float]]) -> None:
    """Enforce exact grounding, manifoldness, triangle count, and metric bounds on all 6 assets."""
    qa_map = {key: (qa, tri_rng) for key, _, _, _, qa, tri_rng, _ in specs}
    for key, (qa, (t_lo, t_hi)) in qa_map.items():
        if qa.non_manifold_edges != 0 or not qa.is_manifold:
            raise AssertionError(f"{qa.name}: non_manifold_edges={qa.non_manifold_edges}")
        if qa.signed_volume_m3 <= 0.0:
            raise AssertionError(f"{qa.name}: non-positive signed volume {qa.signed_volume_m3}")
        if abs(qa.bounds_min[2] - 0.000) > 0.001:
            raise AssertionError(f"{qa.name}: not grounded at z=0.000 (min_z={qa.bounds_min[2]})")
        if not (t_lo <= qa.tri_count <= t_hi):
            raise AssertionError(f"{qa.name}: tri_count {qa.tri_count} outside [{t_lo}, {t_hi}]")

    # Exact individual metric footprint assertions.
    crane = qa_map["crane"][0]
    if abs(crane.size_xyz[1] - 21.0) > 0.10 or abs(crane.bounds_max[2] - 15.80) > 0.10:
        raise AssertionError(f"GantryCraneSTS bounds mismatch: {crane.size_xyz}, z_max={crane.bounds_max[2]}")

    barge = qa_map["barge"][0]
    if abs(barge.size_xyz[0] - 4.60) > 0.05 or abs(barge.size_xyz[1] - 13.60) > 0.05 or abs(barge.bounds_max[2] - 1.95) > 0.03:
        raise AssertionError(f"HarborBarge bounds mismatch: {barge.size_xyz}")

    fork = qa_map["forklift"][0]
    if abs(fork.size_xyz[0] - 1.38) > 0.04 or abs(fork.size_xyz[1] - 3.15) > 0.04 or abs(fork.bounds_max[2] - 2.25) > 0.03:
        raise AssertionError(f"PortForklift bounds mismatch: {fork.size_xyz}")

    tank = qa_map["tank"][0]
    if not (1.42 <= tank.size_xyz[0] <= 1.60) or abs(tank.bounds_max[2] - 3.35) > 0.03:
        raise AssertionError(f"IndustrialFuelTank bounds mismatch: {tank.size_xyz}")

    reel = qa_map["reel"][0]
    if abs(reel.size_xyz[0] - 0.92) > 0.02 or abs(reel.size_xyz[1] - 1.36) > 0.02 or abs(reel.bounds_max[2] - 1.36) > 0.02:
        raise AssertionError(f"CableReel bounds mismatch: {reel.size_xyz}")

    bar = qa_map["barrier"][0]
    if abs(bar.size_xyz[0] - 0.64) > 0.02 or abs(bar.size_xyz[1] - 2.80) > 0.02 or abs(bar.bounds_max[2] - 0.88) > 0.02:
        raise AssertionError(f"JerseyBarrier bounds mismatch: {bar.size_xyz}")


def _build_all_atlases() -> dict[str, dict[str, np.ndarray]]:
    return {
        "crane": synthesize_gantry_crane_atlas(TEXTURE_SIZE, 2101),
        "barge": synthesize_harbor_barge_atlas(TEXTURE_SIZE, 2203),
        "forklift": synthesize_forklift_atlas(TEXTURE_SIZE, 2309),
        "tank": synthesize_fuel_tank_atlas(TEXTURE_SIZE, 2411),
        "reel": synthesize_cable_reel_atlas(TEXTURE_SIZE, 2503),
        "barrier": synthesize_jersey_barrier_atlas(TEXTURE_SIZE, 2609),
    }


def run_in_blender(out_dir: pathlib.Path) -> int:
    """Build all 6 overhaul assets, export standalone GLBs, check size budgets, and render 2x2 sheet."""
    import bmesh
    import bpy

    t0 = time.time()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)

    specs = _build_all_specs()
    _validate_asset_contracts(specs)
    atlases = _build_all_atlases()

    objs: dict[str, Any] = {}
    exported_info: list[tuple[AssetQaMetrics, pathlib.Path, int, float]] = []

    with tempfile.TemporaryDirectory(prefix="frontier_docks_overhaul_") as tmp_str:
        tmp_dir = pathlib.Path(tmp_str)
        for key, fname, mat_name, part, qa, _, max_kb in specs:
            mat = _pack_pbr_material(bpy, mat_name, atlases[key], tmp_dir)
            obj = _create_blender_mesh_object(bpy, bmesh, part, mat)
            objs[key] = obj

        # Export ALL 6 GLBs cleanly at origin (0, 0, 0) STRICTLY BEFORE adding studio preview objects!
        for key, fname, _, _, qa, _, max_kb in specs:
            out_glb = out_dir / fname
            n_bytes = _export_single_glb(bpy, objs[key], out_glb, jpeg_quality=82)
            exported_info.append((qa, out_glb, n_bytes, max_kb))

        preview_png = out_dir / "docks_overhaul_preview.png"
        _render_overhaul_preview_sheet(bpy, objs, preview_png, tmp_dir)

    size_failures: list[str] = []
    for qa, glb_path, n_bytes, max_kb in exported_info:
        _print_qa_report(qa, glb_path, n_bytes)
        kb = n_bytes / 1024.0
        if kb >= max_kb:
            size_failures.append(f"{glb_path.name}: {kb:.1f} KB >= {max_kb:.0f} KB target")

    print(
        f"[QA] docks_overhaul_preview.png: {PANEL_SIZE * 2}x{PANEL_SIZE * 2} "
        f"size={preview_png.stat().st_size / 1024.0:.1f} KB path={preview_png} "
        f"elapsed={time.time() - t0:.2f}s",
        flush=True,
    )
    if size_failures:
        raise RuntimeError("GLB size budget exceeded: " + "; ".join(size_failures))
    return 0


def run_self_test(out_dir: pathlib.Path | None = None) -> int:
    """Pure-CPU geometry, manifoldness, grounding, bounds, PBR atlas, and existing GLB size audit."""
    t0 = time.time()
    specs = _build_all_specs()
    _validate_asset_contracts(specs)
    atlases = _build_all_atlases()

    for key, atlas in atlases.items():
        for mkey in ("albedo", "orm", "normal"):
            arr = atlas[mkey]
            if arr.shape != (TEXTURE_SIZE, TEXTURE_SIZE, 3) or not np.all(np.isfinite(arr)):
                raise AssertionError(f"Invalid {key} map '{mkey}': shape={arr.shape}")
            if float(arr.min()) < 0.0 or float(arr.max()) > 1.0:
                raise AssertionError(f"Out-of-range values in {key} map '{mkey}'")
        nrm_len = np.linalg.norm(atlas["normal"] * 2.0 - 1.0, axis=2)
        if float(nrm_len.min()) < 0.95 or float(nrm_len.max()) > 1.05:
            raise AssertionError(f"Non-unit normal map in {key}: {nrm_len.min()}..{nrm_len.max()}")

    check_dir = (out_dir or pathlib.Path(__file__).resolve().parent).resolve()
    for _, fname, _, _, qa, _, max_kb in specs:
        glb_p = check_dir / fname
        if glb_p.is_file():
            sz = int(glb_p.stat().st_size)
            _print_qa_report(qa, glb_p, sz)
            if sz / 1024.0 >= max_kb:
                raise AssertionError(f"{fname} size {sz / 1024.0:.1f} KB >= {max_kb:.0f} KB target")
        else:
            _print_qa_report(qa, None, None)

    print(
        f"[SELF-TEST] PASS: all 6 overhaul assets (100% manifold, z_min=0.000) & 1024x1024 PBR atlases "
        f"verified in {time.time() - t0:.2f}s",
        flush=True,
    )
    return 0


def _extract_cli_argv(raw_argv: list[str] | None = None) -> list[str]:
    argv = sys.argv[1:] if raw_argv is None else list(raw_argv)
    if "--" in argv:
        return argv[argv.index("--") + 1 :]
    return argv


def parse_args(raw_argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build Overgrown Frontier Flooded Industrial Docks Overhaul 6-GLB suite & 2x2 preview."
    )
    parser.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent,
        help="Output directory for the 6 GLBs and docks_overhaul_preview.png.",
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
        return run_self_test(args.out_dir)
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
