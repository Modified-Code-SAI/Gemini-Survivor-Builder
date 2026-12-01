"""AAA Quadruped Rigging, Antler Separation & 4-Clip NLA Animation Pipeline for Whitetail Deer.

Headless Blender 5.2.4 LTS pipeline for Overgrown Frontier wildlife:
  - Input:  C:\\GameDev\\assets\\library\\whitetail_deer\\whitetail_deer_clean.glb
  - Output: C:\\GameDev\\assets\\library\\whitetail_deer\\whitetail_deer_animated.glb (< 2.0 MB, 1024x1024 JPEG)
  - Output: C:\\GameDev\\assets\\library\\whitetail_deer\\whitetail_deer_anim_contact.png (8-panel Workbench sheet)
"""

from __future__ import annotations

import json
import math
import pathlib
import sys
import time
from typing import Any

import numpy as np

ASSET_DIR = pathlib.Path(r"C:\GameDev\assets\library\whitetail_deer")
IN_GLB = ASSET_DIR / "whitetail_deer_clean.glb"
OUT_GLB = ASSET_DIR / "whitetail_deer_animated.glb"
OUT_CONTACT = ASSET_DIR / "whitetail_deer_anim_contact.png"

FPS = 24
TARGET_HEIGHT_M = 1.88
MAX_INFLUENCES = 4
TEX_SIZE = 1024

# Compact 5x7 uppercase bitmap font for clean dependency-free contact sheet labels
FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
}


def stamp_label(tile: np.ndarray, text: str, scale: int = 2) -> np.ndarray:
    """Stamp an uppercase readable badge onto the top-left of an RGB float [0..1] tile."""
    out = tile.copy()
    txt = text.upper()
    pad_x, pad_y = 10, 8
    char_w, char_h = 6 * scale, 7 * scale
    box_w = min(out.shape[1] - 12, pad_x * 2 + len(txt) * char_w)
    box_h = pad_y * 2 + char_h
    out[8 : 8 + box_h, 8 : 8 + box_w] = (0.07, 0.08, 0.10)
    cx = 8 + pad_x
    cy = 8 + pad_y
    for ch in txt:
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        if cx + 5 * scale >= out.shape[1] - 8:
            break
        for r_i, row in enumerate(glyph):
            for c_i, bit in enumerate(row):
                if bit == "1":
                    out[
                        cy + r_i * scale : cy + (r_i + 1) * scale,
                        cx + c_i * scale : cx + (c_i + 1) * scale,
                    ] = (0.96, 0.86, 0.42)
        cx += char_w
    out[:2, :] = out[-2:, :] = out[:, :2] = out[:, -2:] = (0.18, 0.20, 0.24)
    return out


def smoothstep(edge0: float, edge1: float, x: float) -> float:
    """Standard Hermite smoothstep clamped to [0, 1]."""
    if abs(edge1 - edge0) < 1e-9:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def limit_and_normalize(w_mat: np.ndarray, max_inf: int = 4) -> np.ndarray:
    """Prune dense weight matrix to <= max_inf influences per vertex and normalize rows to 1."""
    out = np.maximum(np.asarray(w_mat, dtype=np.float64), 0.0).copy()
    n_verts, n_bones = out.shape
    if n_bones > max_inf:
        keep = np.zeros_like(out, dtype=bool)
        top_idx = np.argpartition(out, -max_inf, axis=1)[:, -max_inf:]
        keep[np.arange(n_verts)[:, None], top_idx] = True
        out[~keep] = 0.0
    out[out < 1e-4] = 0.0
    row_sums = out.sum(axis=1, keepdims=True)
    zero_rows = row_sums[:, 0] <= 1e-9
    if np.any(zero_rows):
        best = np.argmax(w_mat[zero_rows], axis=1)
        out[zero_rows, best] = 1.0
        row_sums = out.sum(axis=1, keepdims=True)
    return out / row_sums


def point_to_segment_distances(
    pts: np.ndarray,
    seg_a: np.ndarray,
    seg_b: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute Euclidean distance and clamped projection parameter t in [0,1] from pts to segment AB."""
    ab = seg_b - seg_a
    ab_len_sq = float(np.dot(ab, ab))
    if ab_len_sq < 1e-10:
        d = np.linalg.norm(pts - seg_a[None, :], axis=1)
        return d, np.zeros(len(pts), dtype=np.float64)
    t = np.clip(((pts - seg_a[None, :]) @ ab) / ab_len_sq, 0.0, 1.0)
    proj = seg_a[None, :] + t[:, None] * ab[None, :]
    return np.linalg.norm(pts - proj, axis=1), t


def import_and_align_deer(bpy_mod: Any, bmesh_mod: Any) -> tuple[Any, dict[str, Any]]:
    """Import deer GLB, weld, optimize 1024px material, align -Y forward, scale 1.88 m, ground z=0."""
    bpy_mod.ops.wm.read_factory_settings(use_empty=True)
    bpy_mod.ops.import_scene.gltf(filepath=str(IN_GLB))

    meshes = [o for o in bpy_mod.data.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"No mesh objects found in {IN_GLB}")

    # Bake world transforms into each mesh and join into one clean object
    bpy_mod.ops.object.select_all(action="DESELECT")
    for ob in meshes:
        ob.select_set(True)
    bpy_mod.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy_mod.ops.object.join()
    body_obj = bpy_mod.context.view_layer.objects.active
    body_obj.name = "DeerBody"
    body_obj.data.name = "DeerBodyMesh"

    # Remove non-mesh helper empties from glTF import
    for ob in list(bpy_mod.data.objects):
        if ob != body_obj:
            bpy_mod.data.objects.remove(ob, do_unlink=True)

    # Bake current matrix_world into vertex coordinates and reset object transform
    mw = body_obj.matrix_world.copy()
    body_obj.data.transform(mw)
    body_obj.matrix_world.identity()
    body_obj.rotation_mode = "XYZ"

    # Weld split-triangle duplicates while preserving loop UVs
    bm = bmesh_mod.new()
    bm.from_mesh(body_obj.data)
    bmesh_mod.ops.remove_doubles(bm, verts=bm.verts, dist=0.0001)
    bmesh_mod.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(body_obj.data)
    bm.free()

    # Rotate +90 deg around Z so snout faces -Y, scale to 1.88m height, ground z=0
    pts = np.empty(len(body_obj.data.vertices) * 3, dtype=np.float64)
    body_obj.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    rot90 = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    pts = pts @ rot90.T

    z_min = float(pts[:, 2].min())
    z_max = float(pts[:, 2].max())
    scale_f = TARGET_HEIGHT_M / max(z_max - z_min, 1e-6)
    pts = (pts - np.array([0.0, 0.0, z_min], dtype=np.float64)) * scale_f

    # Fine yaw alignment from measured front-legs-midpoint vs back-legs-midpoint
    hoof_band = pts[(pts[:, 2] >= 0.02) & (pts[:, 2] <= 0.12)]
    y_mid = 0.5 * (float(hoof_band[:, 1].min()) + float(hoof_band[:, 1].max()))
    front_mid = hoof_band[hoof_band[:, 1] < y_mid].mean(axis=0)
    back_mid = hoof_band[hoof_band[:, 1] >= y_mid].mean(axis=0)
    v_fb = back_mid[:2] - front_mid[:2]
    yaw_corr = math.atan2(float(v_fb[0]), float(v_fb[1]))
    center_xy = 0.5 * (front_mid[:2] + back_mid[:2])

    pts[:, 0] -= float(center_xy[0])
    pts[:, 1] -= float(center_xy[1])
    c_y, s_y = math.cos(yaw_corr), math.sin(yaw_corr)
    rot_fine = np.array([[c_y, -s_y, 0.0], [s_y, c_y, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    pts = pts @ rot_fine.T

    # Re-zero min Z strictly after transforms
    pts[:, 2] -= float(pts[:, 2].min())

    body_obj.data.vertices.foreach_set("co", pts.astype(np.float32).ravel())
    body_obj.data.update()

    # Smooth shading
    body_obj.data.polygons.foreach_set("use_smooth", [True] * len(body_obj.data.polygons))

    # Resize embedded textures to 1024x1024 and fix Hunyuan3D metallic=1.0 material bug
    tex_info: list[str] = []
    for mat in body_obj.data.materials:
        if mat is None or mat.node_tree is None:
            continue
        mat.name = "WhitetailDeer_Mat"
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                node.inputs["Metallic"].default_value = 0.0
                node.inputs["Roughness"].default_value = 0.80
                if "Specular IOR Level" in node.inputs:
                    node.inputs["Specular IOR Level"].default_value = 0.35
            elif node.type == "TEX_IMAGE" and node.image is not None:
                img = node.image
                w, h = int(img.size[0]), int(img.size[1])
                if max(w, h) > TEX_SIZE:
                    img.scale(TEX_SIZE, TEX_SIZE)
                img.pack()
                tex_info.append(f"{img.name}:{img.size[0]}x{img.size[1]}")

    align_stats = {
        "yaw_corr_deg": round(math.degrees(yaw_corr), 3),
        "scale_factor": round(scale_f, 4),
        "bounds_min": [round(float(v), 4) for v in pts.min(axis=0)],
        "bounds_max": [round(float(v), 4) for v in pts.max(axis=0)],
        "textures": tex_info,
    }
    return body_obj, align_stats


def _cap_open_loops_in_bmesh(
    bmesh_mod: Any,
    bm: Any,
    uv_layer: Any,
    z_min_filter: float,
) -> int:
    """Cap open boundary loops above z_min_filter with UV-matched triangle fans."""
    boundary_edges = [e for e in bm.edges if e.is_boundary]
    if not boundary_edges:
        return 0

    # Group boundary edges into connected loops
    edge_adj: dict[int, list[Any]] = {}
    for e in boundary_edges:
        for v in e.verts:
            edge_adj.setdefault(v.index, []).append(e)

    visited_edges: set[int] = set()
    caps_created = 0
    for start_e in boundary_edges:
        if start_e.index in visited_edges:
            continue
        loop_verts: list[Any] = [start_e.verts[0], start_e.verts[1]]
        visited_edges.add(start_e.index)
        cur_v = start_e.verts[1]
        while True:
            nxt_edge = None
            for cand in edge_adj.get(cur_v.index, []):
                if cand.index not in visited_edges:
                    nxt_edge = cand
                    break
            if nxt_edge is None:
                break
            visited_edges.add(nxt_edge.index)
            other_v = nxt_edge.other_vert(cur_v)
            if other_v == loop_verts[0]:
                break
            loop_verts.append(other_v)
            cur_v = other_v

        if len(loop_verts) < 3:
            continue
        mean_z = sum(float(v.co.z) for v in loop_verts) / len(loop_verts)
        if mean_z < z_min_filter:
            continue

        # Average loop position and UV coordinate from adjacent face loops
        avg_co = sum((v.co for v in loop_verts[1:]), loop_verts[0].co.copy()) / len(loop_verts)
        uv_samples: list[tuple[float, float]] = []
        vert_uv: dict[int, tuple[float, float]] = {}
        if uv_layer is not None:
            for v in loop_verts:
                v_uvs = [lp[uv_layer].uv.copy() for lp in v.link_loops]
                if v_uvs:
                    ux = sum(float(u.x) for u in v_uvs) / len(v_uvs)
                    uy = sum(float(u.y) for u in v_uvs) / len(v_uvs)
                    vert_uv[v.index] = (ux, uy)
                    uv_samples.append((ux, uy))
        center_uv = (
            sum(u[0] for u in uv_samples) / len(uv_samples) if uv_samples else 0.5,
            sum(u[1] for u in uv_samples) / len(uv_samples) if uv_samples else 0.5,
        )

        center_v = bm.verts.new(avg_co)
        n_lp = len(loop_verts)
        for i in range(n_lp):
            v0 = loop_verts[i]
            v1 = loop_verts[(i + 1) % n_lp]
            try:
                f = bm.faces.new((v0, v1, center_v))
                f.smooth = True
                if uv_layer is not None:
                    for lp in f.loops:
                        if lp.vert == center_v:
                            lp[uv_layer].uv = center_uv
                        else:
                            lp[uv_layer].uv = vert_uv.get(lp.vert.index, center_uv)
            except ValueError:
                continue
        caps_created += 1

    bmesh_mod.ops.recalc_face_normals(bm, faces=bm.faces)
    return caps_created


def separate_antlers_cleanly(
    bpy_mod: Any,
    bmesh_mod: Any,
    body_obj: Any,
) -> tuple[Any, dict[str, Any]]:
    """Separate upper branched antlers into `Antlers` object above ears, capping pedicles cleanly."""
    me = body_obj.data
    n_verts = len(me.vertices)
    pts = np.empty(n_verts * 3, dtype=np.float64)
    me.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    # Build vertex adjacency graph
    adj: list[list[int]] = [[] for _ in range(n_verts)]
    for e in me.edges:
        a, b = int(e.vertices[0]), int(e.vertices[1])
        adj[a].append(b)
        adj[b].append(a)

    # 1. Detect upper antler stalks cleanly above ears (ears end <= 1.295m; stalks reach >= 1.48m)
    z_seed = 1.305
    above_mask = pts[:, 2] >= z_seed
    visited = np.zeros(n_verts, dtype=bool)
    antler_verts: set[int] = set()
    stalk_bases: list[np.ndarray] = []
    kept_components = 0

    for idx in np.flatnonzero(above_mask):
        if visited[idx]:
            continue
        stack = [int(idx)]
        visited[idx] = True
        comp: list[int] = []
        while stack:
            u = stack.pop()
            comp.append(u)
            for w in adj[u]:
                if above_mask[w] and not visited[w]:
                    visited[w] = True
                    stack.append(w)
        if float(pts[comp, 2].max()) >= 1.45:
            antler_verts.update(comp)
            low_ring = [u for u in comp if pts[u, 2] < z_seed + 0.025]
            stalk_bases.append(pts[low_ring if low_ring else comp].mean(axis=0))
            kept_components += 1

    if not antler_verts or not stalk_bases:
        raise RuntimeError("Failed to detect antler components above skull brow crown.")

    # 2. Identify the 2 ear tip clusters (peaks at z >= 1.255 far from stalk bases) so ears stay 100% untouched
    ear_cand = np.flatnonzero((pts[:, 2] >= 1.255) & (pts[:, 2] < z_seed))
    ear_protected: list[np.ndarray] = []
    if len(ear_cand) > 0:
        d_to_stalks = np.min(
            [np.linalg.norm(pts[ear_cand, :2] - sb[:2], axis=1) for sb in stalk_bases],
            axis=0,
        )
        far_ears = ear_cand[d_to_stalks > 0.080]
        if len(far_ears) > 0:
            # Split into left/right ear clusters around crown center
            crown_xy = np.mean([sb[:2] for sb in stalk_bases], axis=0)
            for mask_e in (pts[far_ears, 0] >= crown_xy[0], pts[far_ears, 0] < crown_xy[0]):
                if np.any(mask_e):
                    ear_protected.append(pts[far_ears[mask_e]].mean(axis=0))

    # 3. Expand antler_verts downward along the 4 pedicle stalks to flush brow crown (z >= 1.242)
    z_crown_flush = 1.242
    queue = list(antler_verts)
    while queue:
        u = queue.pop()
        for w in adj[u]:
            if w in antler_verts:
                continue
            if float(pts[w, 2]) < z_crown_flush:
                continue
            d_stalk = min(float(np.linalg.norm(pts[w, :2] - sb[:2])) for sb in stalk_bases)
            if d_stalk > 0.072:
                continue
            if any(float(np.linalg.norm(pts[w] - ep)) < 0.044 for ep in ear_protected):
                continue
            antler_verts.add(w)
            queue.append(w)

    z_cut = z_crown_flush

    # Duplicate object to build Antlers, then prune complementary faces cleanly via bmesh
    antler_mesh = body_obj.data.copy()
    antler_mesh.name = "AntlersMesh"
    antler_obj = bpy_mod.data.objects.new("Antlers", antler_mesh)
    bpy_mod.context.scene.collection.objects.link(antler_obj)

    # Select faces whose majority vertices (>= 2) belong to the antler rack
    antler_face_indices: set[int] = set()
    for poly in me.polygons:
        in_ant = sum(1 for vi in poly.vertices if int(vi) in antler_verts)
        if in_ant >= 2:
            antler_face_indices.add(int(poly.index))

    # Clean DeerBody: delete antler faces, remove loose verts, cap pedicle loops
    bm_body = bmesh_mod.new()
    bm_body.from_mesh(body_obj.data)
    bm_body.faces.ensure_lookup_table()
    uv_body = bm_body.loops.layers.uv.active
    del_body_faces = [bm_body.faces[fi] for fi in antler_face_indices]
    bmesh_mod.ops.delete(bm_body, geom=del_body_faces, context="FACES")
    loose_b = [v for v in bm_body.verts if not v.link_faces]
    if loose_b:
        bmesh_mod.ops.delete(bm_body, geom=loose_b, context="VERTS")
    body_caps = _cap_open_loops_in_bmesh(bmesh_mod, bm_body, uv_body, z_min_filter=1.24)
    bm_body.to_mesh(body_obj.data)
    bm_body.free()
    body_obj.data.polygons.foreach_set("use_smooth", [True] * len(body_obj.data.polygons))
    body_obj.data.update()

    # Clean Antlers: delete non-antler faces, remove loose verts, cap pedicle bases
    bm_ant = bmesh_mod.new()
    bm_ant.from_mesh(antler_obj.data)
    bm_ant.faces.ensure_lookup_table()
    uv_ant = bm_ant.loops.layers.uv.active
    del_ant_faces = [f for f in bm_ant.faces if f.index not in antler_face_indices]
    bmesh_mod.ops.delete(bm_ant, geom=del_ant_faces, context="FACES")
    loose_a = [v for v in bm_ant.verts if not v.link_faces]
    if loose_a:
        bmesh_mod.ops.delete(bm_ant, geom=loose_a, context="VERTS")
    antler_caps = _cap_open_loops_in_bmesh(bmesh_mod, bm_ant, uv_ant, z_min_filter=1.24)
    bm_ant.to_mesh(antler_obj.data)
    bm_ant.free()
    antler_obj.data.polygons.foreach_set("use_smooth", [True] * len(antler_obj.data.polygons))
    antler_obj.data.update()

    stats = {
        "z_cut_m": z_cut,
        "antler_stalk_components": kept_components,
        "body_verts": len(body_obj.data.vertices),
        "body_faces": len(body_obj.data.polygons),
        "body_pedicle_caps": body_caps,
        "antler_verts": len(antler_obj.data.vertices),
        "antler_faces": len(antler_obj.data.polygons),
        "antler_base_caps": antler_caps,
    }
    return antler_obj, stats


def measure_deer_skeleton_spec(body_obj: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Measure exact anatomical joint coordinates directly from aligned DeerBody vertices."""
    pts = np.empty(len(body_obj.data.vertices) * 3, dtype=np.float64)
    body_obj.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    def _band_centroid(mask: np.ndarray, fallback: tuple[float, float, float]) -> np.ndarray:
        if np.any(mask):
            return pts[mask].mean(axis=0)
        return np.array(fallback, dtype=np.float64)

    # Measure all 4 legs at hoof (z=0.05), knee/hock (z=0.30), upper shoulder/hip (z=0.65)
    leg_joints: dict[str, dict[str, np.ndarray]] = {}
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        # Front leg (y < -0.14)
        fl_hoof = _band_centroid(
            (pts[:, 2] >= 0.02) & (pts[:, 2] <= 0.08) & (pts[:, 1] < -0.12) & (pts[:, 0] * sgn > 0.02),
            (sgn * 0.11, -0.30, 0.05),
        )
        fl_knee = _band_centroid(
            (pts[:, 2] >= 0.27) & (pts[:, 2] <= 0.33) & (pts[:, 1] < -0.12) & (pts[:, 0] * sgn > 0.02),
            (sgn * 0.11, -0.30, 0.30),
        )
        fl_upper = _band_centroid(
            (pts[:, 2] >= 0.60) & (pts[:, 2] <= 0.70) & (pts[:, 1] < -0.18) & (pts[:, 0] * sgn > 0.06),
            (sgn * 0.13, -0.34, 0.65),
        )
        fl_upper[0] = float(np.clip(fl_upper[0], sgn * 0.105, sgn * 0.145) if sgn > 0 else np.clip(fl_upper[0], -0.145, -0.105))
        fl_upper[1] = float(0.55 * fl_upper[1] + 0.45 * fl_knee[1])
        fl_upper[2] = 0.66
        fl_fetlock = np.array([fl_hoof[0], fl_hoof[1], 0.075], dtype=np.float64)
        fl_toe = np.array([fl_hoof[0], fl_hoof[1] - 0.045, 0.004], dtype=np.float64)
        leg_joints[f"front_{side}"] = {
            "root": np.array([sgn * 0.05, fl_upper[1] + 0.05, 0.80], dtype=np.float64),
            "upper": fl_upper,
            "knee": np.array([fl_knee[0], fl_knee[1], 0.30], dtype=np.float64),
            "fetlock": fl_fetlock,
            "toe": fl_toe,
        }

        # Back leg (y > 0.06, excluding white tail at y > 0.33 & |x| < 0.10)
        bl_hoof = _band_centroid(
            (pts[:, 2] >= 0.02) & (pts[:, 2] <= 0.08) & (pts[:, 1] > 0.08) & (pts[:, 0] * sgn > 0.04),
            (sgn * 0.21, 0.29, 0.05),
        )
        bl_hock = _band_centroid(
            (pts[:, 2] >= 0.27) & (pts[:, 2] <= 0.33) & (pts[:, 1] > 0.08) & (pts[:, 0] * sgn > 0.04),
            (sgn * 0.18, 0.31, 0.30),
        )
        bl_hip = _band_centroid(
            (pts[:, 2] >= 0.60) & (pts[:, 2] <= 0.70) & (pts[:, 1] > 0.08) & (pts[:, 1] < 0.31) & (pts[:, 0] * sgn > 0.07),
            (sgn * 0.14, 0.22, 0.65),
        )
        bl_hip[0] = float(np.clip(bl_hip[0], 0.115, 0.155) if sgn > 0 else np.clip(bl_hip[0], -0.155, -0.115))
        bl_hip[1] = float(np.clip(bl_hip[1], 0.18, 0.25))
        bl_hip[2] = 0.66
        bl_fetlock = np.array([bl_hoof[0], bl_hoof[1], 0.075], dtype=np.float64)
        bl_toe = np.array([bl_hoof[0], bl_hoof[1] - 0.045, 0.004], dtype=np.float64)
        leg_joints[f"back_{side}"] = {
            "root": np.array([sgn * 0.05, bl_hip[1] - 0.02, 0.76], dtype=np.float64),
            "upper": bl_hip,
            "hock": np.array([bl_hock[0], bl_hock[1], 0.30], dtype=np.float64),
            "fetlock": bl_fetlock,
            "toe": bl_toe,
        }

    # Spine, neck, head, tail centroids
    neck_base = _band_centroid(
        (pts[:, 2] >= 0.85) & (pts[:, 2] <= 0.93) & (pts[:, 1] < -0.25),
        (0.08, -0.40, 0.88),
    )
    neck_mid = _band_centroid(
        (pts[:, 2] >= 1.00) & (pts[:, 2] <= 1.08) & (pts[:, 1] < -0.25),
        (0.17, -0.49, 1.04),
    )
    head_base = _band_centroid(
        (pts[:, 2] >= 1.15) & (pts[:, 2] <= 1.22),
        (0.16, -0.47, 1.18),
    )
    # Measure muzzle tip (most forward/lowest-anterior skull point around z in [1.06, 1.22])
    head_verts = pts[(pts[:, 2] >= 1.06) & (pts[:, 2] <= 1.28)]
    # Muzzle points in the direction of highest distance from neck_mid in XY
    d_muzzle = np.linalg.norm(head_verts[:, :2] - head_base[:2], axis=1)
    # Find frontmost skull/snout vertices (min y and low-to-mid head z)
    snout_mask = (pts[:, 2] >= 1.06) & (pts[:, 2] <= 1.21) & (pts[:, 1] < float(head_base[1]) - 0.04)
    snout_pt = _band_centroid(snout_mask, (head_base[0] + 0.03, head_base[1] - 0.14, 1.16))
    if np.linalg.norm(snout_pt - head_base) < 0.08:
        far_i = int(np.argmax(d_muzzle))
        snout_pt = head_verts[far_i].copy()
        snout_pt[2] = min(float(snout_pt[2]), 1.22)
    # Keep head bone cleanly along the skull axis (toward brow/snout)
    head_tail = np.array([
        float(0.65 * snout_pt[0] + 0.35 * head_base[0]),
        float(min(snout_pt[1], head_base[1] - 0.10)),
        float(max(1.16, min(1.25, snout_pt[2]))),
    ], dtype=np.float64)

    # Tail centroids (white-flag rump tail at y > 0.32)
    tail_root = _band_centroid(
        (pts[:, 1] >= 0.31) & (pts[:, 1] <= 0.36) & (pts[:, 2] >= 0.78) & (pts[:, 2] <= 0.87) & (np.abs(pts[:, 0]) < 0.09),
        (-0.01, 0.33, 0.82),
    )
    tail_mid = _band_centroid(
        (pts[:, 1] >= 0.35) & (pts[:, 1] <= 0.41) & (pts[:, 2] >= 0.68) & (pts[:, 2] <= 0.77) & (np.abs(pts[:, 0]) < 0.09),
        (-0.01, 0.38, 0.72),
    )
    tail_tip = _band_centroid(
        (pts[:, 1] >= 0.34) & (pts[:, 2] >= 0.57) & (pts[:, 2] <= 0.64) & (np.abs(pts[:, 0]) < 0.09),
        (-0.01, 0.39, 0.60),
    )

    pelvis_h = np.array([0.0, 0.22, 0.75], dtype=np.float64)
    spine1_h = np.array([0.0, 0.08, 0.75], dtype=np.float64)
    spine2_h = np.array([0.0, -0.08, 0.75], dtype=np.float64)
    chest_h = np.array([0.0, -0.23, 0.76], dtype=np.float64)
    neck1_h = np.array([float(neck_base[0] * 0.65), float(neck_base[1]), 0.86], dtype=np.float64)
    neck2_h = np.array([float(neck_mid[0]), float(neck_mid[1]), 1.03], dtype=np.float64)
    head_h = np.array([float(head_base[0]), float(head_base[1]), 1.18], dtype=np.float64)

    bones: list[dict[str, Any]] = [
        {"name": "root", "parent": None, "head": [0.0, 0.0, 0.0], "tail": [0.0, 0.0, 0.16], "connect": False, "deform": False},
        {"name": "pelvis", "parent": "root", "head": pelvis_h.tolist(), "tail": spine1_h.tolist(), "connect": False, "deform": True},
        {"name": "spine_01", "parent": "pelvis", "head": spine1_h.tolist(), "tail": spine2_h.tolist(), "connect": True, "deform": True},
        {"name": "spine_02", "parent": "spine_01", "head": spine2_h.tolist(), "tail": chest_h.tolist(), "connect": True, "deform": True},
        {"name": "chest", "parent": "spine_02", "head": chest_h.tolist(), "tail": neck1_h.tolist(), "connect": True, "deform": True},
        {"name": "neck_01", "parent": "chest", "head": neck1_h.tolist(), "tail": neck2_h.tolist(), "connect": True, "deform": True},
        {"name": "neck_02", "parent": "neck_01", "head": neck2_h.tolist(), "tail": head_h.tolist(), "connect": True, "deform": True},
        {"name": "head", "parent": "neck_02", "head": head_h.tolist(), "tail": head_tail.tolist(), "connect": True, "deform": True},
        {"name": "tail_01", "parent": "pelvis", "head": tail_root.tolist(), "tail": tail_mid.tolist(), "connect": False, "deform": True},
        {"name": "tail_02", "parent": "tail_01", "head": tail_mid.tolist(), "tail": tail_tip.tolist(), "connect": True, "deform": True},
    ]

    for side in ("L", "R"):
        fj = leg_joints[f"front_{side}"]
        bj = leg_joints[f"back_{side}"]
        bones.extend([
            {"name": f"shoulder_{side}", "parent": "chest", "head": fj["root"].tolist(), "tail": fj["upper"].tolist(), "connect": False, "deform": True},
            {"name": f"front_upper_{side}", "parent": f"shoulder_{side}", "head": fj["upper"].tolist(), "tail": fj["knee"].tolist(), "connect": True, "deform": True},
            {"name": f"front_lower_{side}", "parent": f"front_upper_{side}", "head": fj["knee"].tolist(), "tail": fj["fetlock"].tolist(), "connect": True, "deform": True},
            {"name": f"front_hoof_{side}", "parent": f"front_lower_{side}", "head": fj["fetlock"].tolist(), "tail": fj["toe"].tolist(), "connect": True, "deform": True},
            {"name": f"hip_{side}", "parent": "pelvis", "head": bj["root"].tolist(), "tail": bj["upper"].tolist(), "connect": False, "deform": True},
            {"name": f"back_upper_{side}", "parent": f"hip_{side}", "head": bj["upper"].tolist(), "tail": bj["hock"].tolist(), "connect": True, "deform": True},
            {"name": f"back_lower_{side}", "parent": f"back_upper_{side}", "head": bj["hock"].tolist(), "tail": bj["fetlock"].tolist(), "connect": True, "deform": True},
            {"name": f"back_hoof_{side}", "parent": f"back_lower_{side}", "head": bj["fetlock"].tolist(), "tail": bj["toe"].tolist(), "connect": True, "deform": True},
        ])

    meta = {
        "neck_rest_yaw_deg": round(math.degrees(math.atan2(float(head_h[0] - chest_h[0]), max(0.05, float(chest_h[1] - head_h[1])))), 2),
        "tail_root": [round(float(v), 4) for v in tail_root],
        "head_base": [round(float(v), 4) for v in head_h],
    }
    return bones, meta


def build_armature(bpy_mod: Any, bone_specs: list[dict[str, Any]], name: str) -> Any:
    """Create Blender Armature object cleanly in EDIT mode with deterministic bone rolls."""
    arm_data = bpy_mod.data.armatures.new(f"{name}_Data")
    arm_obj = bpy_mod.data.objects.new(name, arm_data)
    bpy_mod.context.scene.collection.objects.link(arm_obj)
    bpy_mod.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    bpy_mod.context.view_layer.objects.active = arm_obj

    bpy_mod.ops.object.mode_set(mode="EDIT")
    ebones = arm_data.edit_bones
    created: dict[str, Any] = {}
    for spec in bone_specs:
        eb = ebones.new(str(spec["name"]))
        eb.head = tuple(float(v) for v in spec["head"])
        eb.tail = tuple(float(v) for v in spec["tail"])
        eb.use_deform = bool(spec["deform"])
        if spec["parent"] is not None:
            eb.parent = created[str(spec["parent"])]
            eb.use_connect = bool(spec["connect"])
        eb.roll = 0.0
        created[str(spec["name"])] = eb
    bpy_mod.ops.object.mode_set(mode="OBJECT")
    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm_obj


def skin_deer_meshes(
    bpy_mod: Any,
    arm_obj: Any,
    body_obj: Any,
    antler_obj: Any,
    bone_specs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Voxel-proxy heat skinning + strict anatomical isolation + 4 smoothing passes + <=4 limit."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.geometry import barycentric_transform

    bone_names = [str(b["name"]) for b in bone_specs]
    b_idx = {bn: i for i, bn in enumerate(bone_names)}
    b_map = {str(b["name"]): b for b in bone_specs}
    n_bones = len(bone_names)

    n_verts = len(body_obj.data.vertices)
    pts = np.empty(n_verts * 3, dtype=np.float64)
    body_obj.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    # 1. Build clean manifold voxel proxy and run Blender Bone Heat (ARMATURE_AUTO)
    proxy_mesh = body_obj.data.copy()
    proxy_obj = bpy_mod.data.objects.new("_DeerVoxelProxy", proxy_mesh)
    bpy_mod.context.scene.collection.objects.link(proxy_obj)
    rmod = proxy_obj.modifiers.new(name="VoxelRemesh", type="REMESH")
    rmod.mode = "VOXEL"
    rmod.voxel_size = 0.016
    rmod.use_smooth_shade = False

    bpy_mod.ops.object.select_all(action="DESELECT")
    proxy_obj.select_set(True)
    bpy_mod.context.view_layer.objects.active = proxy_obj
    bpy_mod.ops.object.modifier_apply(modifier=rmod.name)

    # Run ARMATURE_AUTO heat solve on manifold voxel proxy
    bpy_mod.ops.object.select_all(action="DESELECT")
    proxy_obj.select_set(True)
    arm_obj.select_set(True)
    bpy_mod.context.view_layer.objects.active = arm_obj
    heat_ok = False
    try:
        bpy_mod.ops.object.parent_set(type="ARMATURE_AUTO")
        heat_ok = len(proxy_obj.vertex_groups) > 0
    except RuntimeError:
        heat_ok = False

    # Extract voxel-proxy weights and transfer via BVH barycentric interpolation
    w_body = np.zeros((n_verts, n_bones), dtype=np.float64)
    if heat_ok:
        p_n = len(proxy_obj.data.vertices)
        p_co = np.empty(p_n * 3, dtype=np.float64)
        proxy_obj.data.vertices.foreach_get("co", p_co)
        p_co = p_co.reshape(-1, 3)
        w_proxy = np.zeros((p_n, n_bones), dtype=np.float64)
        vg_lookup = {vg.index: b_idx[vg.name] for vg in proxy_obj.vertex_groups if vg.name in b_idx}
        for vi, v in enumerate(proxy_obj.data.vertices):
            for g in v.groups:
                if g.group in vg_lookup:
                    w_proxy[vi, vg_lookup[g.group]] = float(g.weight)

        if float(w_proxy.sum()) > 10.0:
            proxy_obj.data.calc_loop_triangles()
            tri_v = [[int(v) for v in lt.vertices] for lt in proxy_obj.data.loop_triangles]
            bvh = BVHTree.FromPolygons(p_co.tolist(), tri_v)
            for vi in range(n_verts):
                pt = pts[vi]
                loc, _, ti, _ = bvh.find_nearest(Vector((float(pt[0]), float(pt[1]), float(pt[2]))))
                if ti is not None and loc is not None:
                    ia, ib, ic = tri_v[ti]
                    bary = barycentric_transform(
                        loc,
                        Vector(p_co[ia]),
                        Vector(p_co[ib]),
                        Vector(p_co[ic]),
                        Vector((1.0, 0.0, 0.0)),
                        Vector((0.0, 1.0, 0.0)),
                        Vector((0.0, 0.0, 1.0)),
                    )
                    u = max(0.0, float(bary.x))
                    vb = max(0.0, float(bary.y))
                    wb = max(0.0, float(bary.z))
                    s_uv = u + vb + wb
                    if s_uv > 1e-8:
                        w_body[vi] = (u * w_proxy[ia] + vb * w_proxy[ib] + wb * w_proxy[ic]) / s_uv

    # Remove temporary voxel proxy
    bpy_mod.data.objects.remove(proxy_obj, do_unlink=True)
    bpy_mod.data.meshes.remove(proxy_mesh)

    # 2. Analytic bone-segment distance fallback & anatomical refinement
    deform_bones = [bn for bn in bone_names if bool(b_map[bn]["deform"])]
    dist_mat = np.full((n_verts, n_bones), 1e6, dtype=np.float64)
    for bn in deform_bones:
        ha = np.asarray(b_map[bn]["head"], dtype=np.float64)
        hb = np.asarray(b_map[bn]["tail"], dtype=np.float64)
        d, _ = point_to_segment_distances(pts, ha, hb)
        dist_mat[:, b_idx[bn]] = d

    w_analytic = np.zeros((n_verts, n_bones), dtype=np.float64)
    for bn in deform_bones:
        bi = b_idx[bn]
        sigma = 0.055 if ("hoof" in bn or "lower" in bn or "tail" in bn) else 0.095
        w_analytic[:, bi] = np.exp(-((dist_mat[:, bi] / sigma) ** 2))

    # Blend heat weights where valid, else analytic fallback
    row_sum_heat = w_body.sum(axis=1)
    no_heat = row_sum_heat <= 1e-4
    if np.any(no_heat):
        w_body[no_heat] = w_analytic[no_heat]
    w_body[:, b_idx["root"]] = 0.0

    # 3. Strict spatial isolation per leg, neck, head, and tail
    fl_idx = [b_idx[n] for n in ("shoulder_L", "front_upper_L", "front_lower_L", "front_hoof_L")]
    fr_idx = [b_idx[n] for n in ("shoulder_R", "front_upper_R", "front_lower_R", "front_hoof_R")]
    bl_idx = [b_idx[n] for n in ("hip_L", "back_upper_L", "back_lower_L", "back_hoof_L")]
    br_idx = [b_idx[n] for n in ("hip_R", "back_upper_R", "back_lower_R", "back_hoof_R")]
    all_leg_idx = fl_idx + fr_idx + bl_idx + br_idx
    spine_idx = [b_idx[n] for n in ("pelvis", "spine_01", "spine_02", "chest")]
    neck_head_idx = [b_idx[n] for n in ("neck_01", "neck_02", "head")]
    tail_idx = [b_idx[n] for n in ("tail_01", "tail_02")]

    # Helper to assign clean segment-distance weights inside an isolated bone subset
    def _assign_subset(mask: np.ndarray, allowed: list[int], sigma: float = 0.045) -> None:
        if not np.any(mask):
            return
        w_body[mask, :] = 0.0
        sub_d = dist_mat[np.ix_(mask, allowed)]
        # Sharp inverse-distance kernel so each bone dominates cleanly along its own segment
        sub_w = np.exp(-((sub_d / sigma) ** 2)) + 1e-6 / (sub_d ** 2 + 1e-4)
        w_body[np.ix_(mask, allowed)] = sub_w

    # Zero opposite-side leg bleed globally
    for bi in fl_idx + bl_idx:
        w_body[pts[:, 0] < -0.015, bi] = 0.0
    for bi in fr_idx + br_idx:
        w_body[pts[:, 0] > 0.015, bi] = 0.0

    # Zero front-leg weights in rear half and back-leg weights in front half
    for bi in fl_idx + fr_idx:
        w_body[pts[:, 1] > -0.14, bi] = 0.0
    for bi in bl_idx + br_idx:
        w_body[pts[:, 1] < 0.08, bi] = 0.0

    # Strict torso belly, brisket, and groin isolation so legs NEVER pull the white belly!
    mid_belly = (pts[:, 1] >= -0.21) & (pts[:, 1] <= 0.12) & (pts[:, 2] >= 0.44)
    brisket = (pts[:, 1] < -0.16) & (np.abs(pts[:, 0]) < 0.080) & (pts[:, 2] >= 0.44)
    groin = (pts[:, 1] > 0.06) & (np.abs(pts[:, 0]) < 0.095) & (pts[:, 2] >= 0.46)
    for bi in all_leg_idx:
        w_body[mid_belly, bi] = 0.0
    for bi in fl_idx[1:] + fr_idx[1:]:
        w_body[brisket, bi] = 0.0
    for bi in bl_idx[1:] + br_idx[1:]:
        w_body[groin, bi] = 0.0

    # Zero lower-limb bones above elbow/stifle
    for bi in (b_idx["front_lower_L"], b_idx["front_hoof_L"], b_idx["front_lower_R"], b_idx["front_hoof_R"]):
        w_body[pts[:, 2] > 0.44, bi] = 0.0
    for bi in (b_idx["back_lower_L"], b_idx["back_hoof_L"], b_idx["back_lower_R"], b_idx["back_hoof_R"]):
        w_body[pts[:, 2] > 0.44, bi] = 0.0

    # Free leg shafts below torso belly: isolate strictly to each leg chain!
    fl_free = (pts[:, 2] < 0.46) & (pts[:, 1] < -0.10) & (pts[:, 0] >= 0.0)
    fr_free = (pts[:, 2] < 0.46) & (pts[:, 1] < -0.10) & (pts[:, 0] < 0.0)
    bl_free = (pts[:, 2] < 0.48) & (pts[:, 1] >= 0.04) & (pts[:, 0] >= 0.0)
    br_free = (pts[:, 2] < 0.48) & (pts[:, 1] >= 0.04) & (pts[:, 0] < 0.0)

    _assign_subset(fl_free, fl_idx[1:], sigma=0.050)
    _assign_subset(fr_free, fr_idx[1:], sigma=0.050)
    _assign_subset(bl_free, bl_idx[1:], sigma=0.055)
    _assign_subset(br_free, br_idx[1:], sigma=0.055)

    # Zero neck/head bleed onto torso/legs, and zero leg/tail bleed onto neck/head
    for bi in neck_head_idx:
        w_body[(pts[:, 2] < 0.72) | (pts[:, 1] > -0.22), bi] = 0.0
    for bi in all_leg_idx + tail_idx + [b_idx["pelvis"], b_idx["spine_01"], b_idx["spine_02"]]:
        w_body[pts[:, 2] > 0.93, bi] = 0.0

    # Upper skull, ears, and antler pedicle crown: lock rigidly to `head` so Antlers never detach
    skull_lock = pts[:, 2] >= 1.18
    w_body[skull_lock, :] = 0.0
    w_body[skull_lock, b_idx["head"]] = 1.0

    # White-flag tail isolation: never bleed tail onto hind legs, never bleed hind legs onto tail
    for bi in tail_idx:
        w_body[(pts[:, 1] < 0.305) | (np.abs(pts[:, 0]) > 0.11) | (pts[:, 2] < 0.56), bi] = 0.0

    tail_core = (pts[:, 1] >= 0.335) & (np.abs(pts[:, 0]) <= 0.095) & (pts[:, 2] >= 0.56) & (pts[:, 2] <= 0.89)
    for vi in np.flatnonzero(tail_core):
        z_v = float(pts[vi, 2])
        y_v = float(pts[vi, 1])
        t_out = smoothstep(0.335, 0.370, y_v)
        t_tip = smoothstep(0.75, 0.64, z_v)
        w_body[vi, :] = 0.0
        w_body[vi, b_idx["pelvis"]] = 1.0 - t_out
        w_body[vi, b_idx["tail_01"]] = t_out * (1.0 - t_tip)
        w_body[vi, b_idx["tail_02"]] = t_out * t_tip

    # Ensure no vertex has zero weight before smoothing
    empty_rows = w_body.sum(axis=1) <= 1e-8
    if np.any(empty_rows):
        for vi in np.flatnonzero(empty_rows):
            best_b = int(np.argmin(dist_mat[vi]))
            w_body[vi, best_b] = 1.0
    w_body /= w_body.sum(axis=1, keepdims=True)

    # 4. Build vertex adjacency and run 4 Laplacian smoothing passes while preserving strict masks
    adj: list[list[int]] = [[] for _ in range(n_verts)]
    for e in body_obj.data.edges:
        a, b = int(e.vertices[0]), int(e.vertices[1])
        adj[a].append(b)
        adj[b].append(a)

    for _ in range(4):
        w_prev = w_body.copy()
        for vi in range(n_verts):
            if skull_lock[vi] or not adj[vi]:
                continue
            nbr = w_prev[adj[vi]].mean(axis=0)
            w_body[vi] = 0.62 * w_prev[vi] + 0.38 * nbr

        # Re-enforce strict L/R leg, belly/brisket/groin, skull lock, and tail isolation
        for bi in fl_idx + bl_idx:
            w_body[pts[:, 0] < -0.015, bi] = 0.0
        for bi in fr_idx + br_idx:
            w_body[pts[:, 0] > 0.015, bi] = 0.0
        for bi in fl_idx + fr_idx:
            w_body[pts[:, 1] > -0.14, bi] = 0.0
        for bi in bl_idx + br_idx:
            w_body[pts[:, 1] < 0.08, bi] = 0.0
        for bi in all_leg_idx:
            w_body[mid_belly, bi] = 0.0
        for bi in fl_idx[1:] + fr_idx[1:]:
            w_body[brisket, bi] = 0.0
        for bi in bl_idx[1:] + br_idx[1:]:
            w_body[groin, bi] = 0.0
        for bi in spine_idx + neck_head_idx + tail_idx:
            w_body[fl_free | fr_free | bl_free | br_free, bi] = 0.0
        for bi in tail_idx:
            w_body[(pts[:, 1] < 0.305) | (np.abs(pts[:, 0]) > 0.11) | (pts[:, 2] < 0.56), bi] = 0.0
        for bi in bl_idx + br_idx:
            w_body[tail_core, bi] = 0.0
        w_body[skull_lock, :] = 0.0
        w_body[skull_lock, b_idx["head"]] = 1.0
        w_body[:, b_idx["root"]] = 0.0
        w_body = limit_and_normalize(w_body, max_inf=MAX_INFLUENCES)

    w_body = limit_and_normalize(w_body, max_inf=MAX_INFLUENCES)

    # Write vertex groups & parent DeerBody to armature
    body_stats = _apply_weights_to_mesh(body_obj, arm_obj, bone_names, w_body)

    # Weight Antlers 100% rigidly to `head`
    w_ant = np.zeros((len(antler_obj.data.vertices), n_bones), dtype=np.float64)
    w_ant[:, b_idx["head"]] = 1.0
    ant_stats = _apply_weights_to_mesh(antler_obj, arm_obj, bone_names, w_ant)

    return {
        "voxel_heat_used": heat_ok,
        "DeerBody": body_stats,
        "Antlers": ant_stats,
    }


def _apply_weights_to_mesh(
    obj: Any,
    arm_obj: Any,
    bone_names: list[str],
    w_mat: np.ndarray,
) -> dict[str, int]:
    """Write normalized weights into Blender vertex groups and attach Armature modifier."""
    obj.vertex_groups.clear()
    vgs = [obj.vertex_groups.new(name=bn) for bn in bone_names]
    nz_v, nz_b = np.nonzero(w_mat > 0.0)
    for vi, bi in zip(nz_v.tolist(), nz_b.tolist()):
        vgs[bi].add([vi], float(w_mat[vi, bi]), "REPLACE")

    for mod in [m for m in obj.modifiers if m.type == "ARMATURE"]:
        obj.modifiers.remove(mod)
    obj.parent = arm_obj
    obj.matrix_parent_inverse = arm_obj.matrix_world.inverted()
    amod = obj.modifiers.new(name="Armature", type="ARMATURE")
    amod.object = arm_obj
    amod.use_vertex_groups = True

    counts = (w_mat > 0.0).sum(axis=1)
    return {
        "verts": int(w_mat.shape[0]),
        "unweighted": int((counts == 0).sum()),
        "max_inf": int(counts.max()) if len(counts) else 0,
    }


def _reset_pose(arm_obj: Any) -> None:
    """Reset every pose bone basis matrix to identity."""
    from mathutils import Matrix

    for pb in arm_obj.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)


def _rot_arm(arm_obj: Any, bname: str, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> None:
    """Apply an armature-space Euler XYZ rotation (degrees) independent of bone roll."""
    from mathutils import Euler

    pb = arm_obj.pose.bones[bname]
    bm = pb.bone.matrix_local.to_3x3()
    rot_m = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ").to_matrix()
    pb.matrix_basis = (bm.transposed() @ rot_m @ bm).to_4x4()


def _move_arm(arm_obj: Any, bname: str, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> None:
    """Apply an armature-space translation (meters) to a pose bone."""
    from mathutils import Vector

    pb = arm_obj.pose.bones[bname]
    pb.location = pb.bone.matrix_local.to_3x3().transposed() @ Vector((dx, dy, dz))


def _eval_min_z(bpy_mod: Any, obj: Any) -> float:
    """Evaluate deformed world-space minimum Z across all mesh vertices."""
    ev = obj.evaluated_get(bpy_mod.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    mw = np.array(ev.matrix_world, dtype=np.float64)
    z_min = float((co.reshape(-1, 3) @ mw[2, :3] + mw[2, 3]).min())
    ev.to_mesh_clear()
    return z_min


def apply_deer_clip_pose(
    bpy_mod: Any,
    arm_obj: Any,
    body_obj: Any,
    clip_name: str,
    frame: int,
    n_frames: int,
) -> None:
    """Author procedural quadruped pose at (clip_name, frame) in clean armature space."""
    _reset_pose(arm_obj)
    u = float(frame % n_frames) / float(n_frames)
    phi = 2.0 * math.pi * u

    if clip_name == "idle_graze":
        # Graceful grazing head dip toward grass & lift, subtle nibble, breathing & tail flick
        graze = 0.5 - 0.5 * math.cos(phi)  # peaks at frame 30
        graze_hold = math.sin(math.pi * u) ** 1.3
        nibble = math.sin(6.0 * phi) * (graze_hold ** 1.5)
        breath = math.sin(2.0 * phi)
        tail_flick = math.sin(3.0 * phi) * 10.0 + math.sin(phi) * 5.0

        _rot_arm(arm_obj, "pelvis", rx=3.5 * graze_hold)
        _rot_arm(arm_obj, "spine_01", rx=4.5 * graze_hold + 0.8 * breath)
        _rot_arm(arm_obj, "spine_02", rx=7.0 * graze_hold + 1.2 * breath)
        _rot_arm(arm_obj, "chest", rx=12.0 * graze_hold + 1.5 * breath)
        # Dip neck smoothly down toward grass & angle head naturally forward-down (antlers stay above horizontal!)
        _rot_arm(arm_obj, "neck_01", rx=34.0 * graze_hold + 2.5 * nibble, rz=-10.0 * graze_hold)
        _rot_arm(arm_obj, "neck_02", rx=20.0 * graze_hold + 3.0 * nibble, rz=-7.0 * graze_hold)
        _rot_arm(arm_obj, "head", rx=-10.0 * graze_hold + 5.0 * nibble, rz=-9.0 * graze_hold + 3.5 * math.sin(2.0 * phi))
        # Natural bracing stance on forelegs while grazing
        _rot_arm(arm_obj, "shoulder_L", rx=-6.0 * graze_hold)
        _rot_arm(arm_obj, "shoulder_R", rx=-4.0 * graze_hold)
        _rot_arm(arm_obj, "front_upper_L", rx=-10.0 * graze_hold)
        _rot_arm(arm_obj, "front_lower_L", rx=4.0 * graze_hold)
        _rot_arm(arm_obj, "front_upper_R", rx=5.0 * graze_hold)
        _rot_arm(arm_obj, "front_lower_R", rx=-3.0 * graze_hold)
        # Gentle relaxed tail flick
        _rot_arm(arm_obj, "tail_01", rx=10.0 + 4.0 * graze, ry=tail_flick)
        _rot_arm(arm_obj, "tail_02", rx=6.0, ry=tail_flick * 1.4)

        bpy_mod.context.view_layer.update()
        z_min = _eval_min_z(bpy_mod, body_obj)
        _move_arm(arm_obj, "root", 0.0, 0.0, -z_min)

    elif clip_name == "alert":
        # Head & neck raised tall scanning forward, white-flag tail lifted high in warning, taut stance
        scan = math.sin(phi)
        breath = math.sin(2.0 * phi)
        twitch = math.sin(4.0 * phi)

        _rot_arm(arm_obj, "pelvis", rx=-2.0, rz=1.5 * scan)
        _rot_arm(arm_obj, "spine_01", rx=-3.0 + 0.8 * breath)
        _rot_arm(arm_obj, "spine_02", rx=-4.0 + 1.0 * breath)
        _rot_arm(arm_obj, "chest", rx=-6.0 + 1.2 * breath, rz=-2.0 * scan)
        # Tall vigilant neck + level proud head scanning forward (zero awkward roll)
        _rot_arm(arm_obj, "neck_01", rx=-14.0, rz=-10.0 + 6.0 * scan)
        _rot_arm(arm_obj, "neck_02", rx=-9.0, rz=-8.0 + 7.0 * scan)
        _rot_arm(arm_obj, "head", rx=11.0 + 2.0 * math.cos(2.0 * phi), rz=-10.0 + 10.0 * scan)
        # White-flag alarm tail lifted high! (+rx swings hanging tail up & back)
        _rot_arm(arm_obj, "tail_01", rx=84.0 + 7.0 * twitch, ry=5.0 * scan)
        _rot_arm(arm_obj, "tail_02", rx=38.0 + 8.0 * math.sin(4.0 * phi - 0.5), ry=6.0 * scan)
        # Taut alert stance
        _rot_arm(arm_obj, "front_upper_L", rx=-3.0)
        _rot_arm(arm_obj, "front_upper_R", rx=2.5)
        _rot_arm(arm_obj, "back_upper_L", rx=3.0)
        _rot_arm(arm_obj, "back_upper_R", rx=2.0)

        bpy_mod.context.view_layer.update()
        z_min = _eval_min_z(bpy_mod, body_obj)
        _move_arm(arm_obj, "root", 0.0, 0.0, -z_min)

    elif clip_name == "trot":
        # Clean diagonal 2-beat quadruped trot: (FL + BR) opposite (FR + BL)
        bounce = 0.5 * (1.0 - math.cos(2.0 * phi))
        sway = math.sin(phi)

        _move_arm(arm_obj, "pelvis", 0.0, 0.0, 0.020 * bounce - 0.010)
        _rot_arm(arm_obj, "pelvis", rx=3.0 * math.cos(2.0 * phi), ry=2.2 * sway, rz=3.0 * sway)
        _rot_arm(arm_obj, "spine_01", rx=-2.0 * math.cos(2.0 * phi), ry=-1.8 * sway, rz=-3.5 * sway)
        _rot_arm(arm_obj, "spine_02", rx=-1.5 * math.cos(2.0 * phi), ry=-1.2 * sway, rz=-3.0 * sway)
        _rot_arm(arm_obj, "chest", rx=1.8 * math.cos(2.0 * phi), rz=2.2 * sway)
        # Stabilized forward-looking head with gentle stride nod
        _rot_arm(arm_obj, "neck_01", rx=-4.0 + 4.0 * math.sin(2.0 * phi - 0.5), rz=-9.0)
        _rot_arm(arm_obj, "neck_02", rx=-2.0 - 3.0 * math.sin(2.0 * phi - 0.4), rz=-7.0)
        _rot_arm(arm_obj, "head", rx=4.0 + 2.5 * math.sin(2.0 * phi - 0.3), rz=-8.0)
        # Tail half-raised bobbing in trot
        _rot_arm(arm_obj, "tail_01", rx=36.0 + 9.0 * math.sin(2.0 * phi - 0.6), ry=7.0 * sway)
        _rot_arm(arm_obj, "tail_02", rx=18.0 + 10.0 * math.sin(2.0 * phi - 1.1), ry=9.0 * sway)

        # Diagonal pairs: FL & BR at phase phi; FR & BL at phase phi + pi
        for side, ph_f, ph_b in (("L", phi, phi + math.pi), ("R", phi + math.pi, phi)):
            sf = math.sin(ph_f)
            cf = math.cos(ph_f)
            lift_f = max(0.0, cf)
            _rot_arm(arm_obj, f"shoulder_{side}", rx=-7.0 * sf)
            _rot_arm(arm_obj, f"front_upper_{side}", rx=-24.0 * sf - 5.0 * lift_f)
            _rot_arm(arm_obj, f"front_lower_{side}", rx=36.0 * lift_f + 4.0 * max(0.0, -sf))
            _rot_arm(arm_obj, f"front_hoof_{side}", rx=-16.0 * lift_f + 12.0 * max(0.0, -sf))

            sb = math.sin(ph_b)
            cb = math.cos(ph_b)
            lift_b = max(0.0, cb)
            _rot_arm(arm_obj, f"hip_{side}", rx=-6.0 * sb)
            _rot_arm(arm_obj, f"back_upper_{side}", rx=-24.0 * sb - 5.0 * lift_b)
            _rot_arm(arm_obj, f"back_lower_{side}", rx=22.0 * lift_b - 9.0 * max(0.0, sb) + 12.0 * max(0.0, -sb))
            _rot_arm(arm_obj, f"back_hoof_{side}", rx=-14.0 * lift_b + 14.0 * max(0.0, -sb))

        bpy_mod.context.view_layer.update()
        z_min = _eval_min_z(bpy_mod, body_obj)
        ground_lift = 0.014 * max(0.0, -math.cos(2.0 * phi))
        _move_arm(arm_obj, "root", 0.0, 0.0, ground_lift - z_min)

    elif clip_name == "gallop":
        # Dynamic bounding whitetail gallop:
        # phi = 0: gathered flexion (spine arched, forelegs tucked back, hindlegs reaching under belly)
        # phi = pi: airborne extension (spine stretched open, forelegs reaching boldly forward, hindlegs kicking far back!)
        ext = -math.cos(phi)          # -1 at gather (f=0), +1 at full airborne extension (f=9)
        vel = math.sin(phi)
        susp = max(0.0, ext)

        _move_arm(arm_obj, "pelvis", 0.0, -0.05 * ext, 0.05 * ext)
        # Spine arches cleanly on gather (ext = -1) and stretches flat/slightly open on extension (ext = +1)
        _rot_arm(arm_obj, "pelvis", rx=8.0 * ext - 5.0 * vel)
        _rot_arm(arm_obj, "spine_01", rx=-7.0 * ext + 3.0 * vel)
        _rot_arm(arm_obj, "spine_02", rx=-6.0 * ext)
        _rot_arm(arm_obj, "chest", rx=-6.0 * ext - 3.0 * vel)
        # Neck stretches forward & steady on extension, lifts slightly on gather
        _rot_arm(arm_obj, "neck_01", rx=16.0 * ext + 6.0, rz=-11.0)
        _rot_arm(arm_obj, "neck_02", rx=-4.0 * ext - 2.0, rz=-8.0)
        _rot_arm(arm_obj, "head", rx=-8.0 * ext + 4.0, rz=-9.0)
        # Iconic whitetail white-flag tail held high and bounding!
        _rot_arm(arm_obj, "tail_01", rx=90.0 + 14.0 * math.sin(phi - 0.7), ry=4.0 * math.sin(phi))
        _rot_arm(arm_obj, "tail_02", rx=42.0 + 15.0 * math.sin(phi - 1.3), ry=5.0 * math.sin(phi))

        # Paired forelegs: reach boldly forward (-rx) on extension, fold tightly under chest (+rx) on gather
        for side, lead in (("L", 0.16), ("R", -0.16)):
            pf = phi + lead
            reach_f = -math.cos(pf)
            fold_f = max(0.0, math.cos(pf) + 0.30 * math.sin(pf))
            _rot_arm(arm_obj, f"shoulder_{side}", rx=-16.0 * reach_f)
            _rot_arm(arm_obj, f"front_upper_{side}", rx=-42.0 * reach_f + 8.0 * fold_f)
            _rot_arm(arm_obj, f"front_lower_{side}", rx=64.0 * fold_f + 12.0 * max(0.0, reach_f))
            _rot_arm(arm_obj, f"front_hoof_{side}", rx=-20.0 * fold_f + 14.0 * max(0.0, -reach_f))

        # Paired hindlegs: kick boldly backward (+rx) on extension, reach forward under belly (-rx) on gather
        for side, lead in (("L", -0.14), ("R", 0.14)):
            pb = phi + lead
            drive_b = -math.cos(pb)
            tuck_b = max(0.0, math.cos(pb))
            _rot_arm(arm_obj, f"hip_{side}", rx=14.0 * drive_b)
            _rot_arm(arm_obj, f"back_upper_{side}", rx=38.0 * drive_b - 6.0 * tuck_b)
            _rot_arm(arm_obj, f"back_lower_{side}", rx=18.0 * drive_b + 30.0 * tuck_b)
            _rot_arm(arm_obj, f"back_hoof_{side}", rx=24.0 * max(0.0, drive_b) - 16.0 * tuck_b)

        bpy_mod.context.view_layer.update()
        z_min = _eval_min_z(bpy_mod, body_obj)
        air_lift = 0.15 * (susp ** 1.3)
        _move_arm(arm_obj, "root", 0.0, 0.0, air_lift - z_min)

    bpy_mod.context.view_layer.update()


def bake_deer_nla_clips(
    bpy_mod: Any,
    arm_obj: Any,
    body_obj: Any,
) -> list[dict[str, Any]]:
    """Bake all 4 smooth 24 fps looping clips into Blender 5.2 NLA tracks."""
    clip_specs: tuple[tuple[str, int], ...] = (
        ("idle_graze", 60),
        ("alert", 36),
        ("trot", 24),
        ("gallop", 18),
    )

    scene = bpy_mod.context.scene
    scene.render.fps = FPS
    scene.render.fps_base = 1.0

    if arm_obj.animation_data is not None:
        arm_obj.animation_data_clear()
    arm_obj.animation_data_create()
    arm_obj.animation_data.use_nla = False

    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "QUATERNION"

    summaries: list[dict[str, Any]] = []
    created_tracks: list[Any] = []
    for cname, n_frames in clip_specs:
        act = bpy_mod.data.actions.new(name=cname)
        ad = arm_obj.animation_data

        prev_q: dict[str, np.ndarray] = {}
        first_q: dict[str, np.ndarray] = {}
        last_q: dict[str, np.ndarray] = {}
        min_z_clip = 999.0
        max_z_clip = -999.0

        for f in range(n_frames + 1):
            # Evaluate procedural pose cleanly with no active action or NLA interference
            ad.action = None
            apply_deer_clip_pose(bpy_mod, arm_obj, body_obj, cname, f, n_frames)

            # Capture exact pose before attaching action for keyframe insertion
            frame_quats: dict[str, tuple[float, float, float, float]] = {}
            frame_locs: dict[str, tuple[float, float, float]] = {}
            for pb in arm_obj.pose.bones:
                q = np.array(pb.rotation_quaternion[:], dtype=np.float64)
                if pb.name in prev_q and float(np.dot(q, prev_q[pb.name])) < 0.0:
                    q = -q
                prev_q[pb.name] = q
                if f == 0:
                    first_q[pb.name] = q.copy()
                if f == n_frames:
                    last_q[pb.name] = q.copy()
                frame_quats[pb.name] = (float(q[0]), float(q[1]), float(q[2]), float(q[3]))
                if pb.name in ("root", "pelvis"):
                    frame_locs[pb.name] = (float(pb.location.x), float(pb.location.y), float(pb.location.z))

            z_lo = _eval_min_z(bpy_mod, body_obj)
            min_z_clip = min(min_z_clip, z_lo)
            max_z_clip = max(max_z_clip, z_lo)

            ad.action = act
            for pb in arm_obj.pose.bones:
                pb.rotation_quaternion = frame_quats[pb.name]
                pb.keyframe_insert(data_path="rotation_quaternion", frame=f)
                if pb.name in frame_locs:
                    pb.location = frame_locs[pb.name]
                    pb.keyframe_insert(data_path="location", frame=f)

        max_loop_err = max(
            min(
                float(np.linalg.norm(first_q[bn] - last_q[bn])),
                float(np.linalg.norm(first_q[bn] + last_q[bn])),
            )
            for bn in first_q
        )
        if max_loop_err > 1e-4:
            raise RuntimeError(f"Loop closure error on {cname}: {max_loop_err:.6f}")

        tr = ad.nla_tracks.new()
        tr.name = cname
        st = tr.strips.new(cname, 0, act)
        if hasattr(ad, "action_slot") and hasattr(st, "action_slot"):
            st.action_slot = ad.action_slot
        st.action_frame_start = 0.0
        st.action_frame_end = float(n_frames)
        st.frame_start = 0.0
        st.frame_end = float(n_frames)
        st.scale = 1.0
        tr.mute = True
        created_tracks.append(tr)
        ad.action = None

        summaries.append({
            "name": cname,
            "frames": n_frames,
            "fps": FPS,
            "duration_sec": round(n_frames / float(FPS), 3),
            "hoof_min_z_m": round(min_z_clip, 4),
            "hoof_max_z_m": round(max_z_clip, 4),
            "loop_err": round(max_loop_err, 6),
        })

    arm_obj.animation_data.use_nla = True
    for tr in created_tracks:
        tr.mute = False
    _reset_pose(arm_obj)
    bpy_mod.context.view_layer.update()
    return summaries


def _solo_nla_track(arm_obj: Any, track_name: str | None) -> None:
    """Solo a single NLA track by name (or unmute all when track_name is None)."""
    for tr in arm_obj.animation_data.nla_tracks:
        tr.mute = (track_name is not None) and (tr.name != track_name)


def _load_png_rgb_topdown(bpy_mod: Any, img_path: pathlib.Path) -> np.ndarray:
    """Load rendered PNG into top-down float32 RGB array [0..1]."""
    img = bpy_mod.data.images.load(str(img_path), check_existing=False)
    w, h = int(img.size[0]), int(img.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy_mod.data.images.remove(img)
    return px.reshape(h, w, 4)[::-1, :, :3].copy()


def _save_rgb_png(bpy_mod: Any, out_path: pathlib.Path, rgb_topdown: np.ndarray) -> None:
    """Save top-down float32 RGB [0..1] array to lossless 8-bit PNG via Blender image writer."""
    h, w, _ = rgb_topdown.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :3] = np.clip(rgb_topdown[::-1, :, :], 0.0, 1.0)
    img = bpy_mod.data.images.new("_ContactSheetTmp", width=w, height=h, alpha=False)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()
    bpy_mod.data.images.remove(img)


def render_deer_contact_sheet(
    bpy_mod: Any,
    arm_obj: Any,
    antler_obj: Any,
    out_png: pathlib.Path,
) -> dict[str, Any]:
    """Render an 8-panel (4x2) Workbench textured verification contact sheet."""
    from mathutils import Vector

    scene = bpy_mod.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.display.shading.background_type = "WORLD"

    world = bpy_mod.data.worlds.new("_WBWorld")
    world.color = (0.19, 0.21, 0.24)
    prev_world = scene.world
    scene.world = world

    scene.render.resolution_x = 600
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"

    # Ground disc for clear hoof contact visual check
    bpy_mod.ops.mesh.primitive_cylinder_add(vertices=48, radius=1.10, depth=0.012, location=(0.0, 0.0, -0.006))
    floor_obj = bpy_mod.context.active_object
    floor_obj.name = "_VerifyFloor"
    floor_mat = bpy_mod.data.materials.new("_VerifyFloorMat")
    floor_mat.diffuse_color = (0.14, 0.16, 0.15, 1.0)
    floor_obj.data.materials.append(floor_mat)

    cam_data = bpy_mod.data.cameras.new("_VerifyCam")
    cam_data.clip_start = 0.05
    cam_obj = bpy_mod.data.objects.new("_VerifyCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    # 8 panels: idle_graze, alert (side + doe 3/4), trot x2 (side + 3/4), gallop x3 (side + 3/4)
    panels: tuple[tuple[str, str, int, tuple[float, float, float], tuple[float, float, float], float, bool], ...] = (
        ("1. IDLE_GRAZE (SIDE)", "idle_graze", 30, (3.60, -0.35, 0.90), (0.0, -0.35, 0.68), 40.0, False),
        ("2. ALERT BUCK (SIDE)", "alert", 18, (3.30, -0.05, 1.05), (0.0, -0.05, 0.92), 45.0, False),
        ("3. TROT A FL+BR (SIDE)", "trot", 6, (3.30, -0.02, 1.00), (0.0, -0.02, 0.90), 45.0, False),
        ("4. GALLOP EXT (SIDE)", "gallop", 9, (3.60, -0.08, 1.06), (0.0, -0.08, 0.96), 42.0, False),
        ("5. ALERT DOE (3/4 NO ANT)", "alert", 18, (2.35, -2.25, 1.24), (0.04, -0.10, 0.88), 46.0, True),
        ("6. TROT B FR+BL (3/4)", "trot", 18, (2.35, -2.20, 1.20), (0.0, -0.05, 0.90), 45.0, False),
        ("7. GALLOP GATHER (3/4)", "gallop", 0, (2.40, -2.25, 1.22), (0.0, -0.05, 0.90), 45.0, False),
        ("8. GALLOP EXT (3/4)", "gallop", 9, (2.55, -2.35, 1.26), (0.0, -0.08, 0.96), 42.0, False),
    )

    tmp_tile = out_png.parent / "_tmp_deer_tile.png"
    tiles: list[np.ndarray] = []

    for label, cname, frame, cpos, ctgt, lens, hide_antlers in panels:
        _solo_nla_track(arm_obj, cname)
        antler_obj.hide_render = hide_antlers
        antler_obj.hide_viewport = hide_antlers
        scene.frame_set(frame)
        bpy_mod.context.view_layer.update()

        cam_data.lens = lens
        cam_obj.location = cpos
        cam_obj.rotation_euler = (Vector(ctgt) - Vector(cpos)).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(tmp_tile)
        bpy_mod.ops.render.render(write_still=True)

        tile = _load_png_rgb_topdown(bpy_mod, tmp_tile)
        tiles.append(stamp_label(tile, label, scale=2))

    tmp_tile.unlink(missing_ok=True)
    sheet = np.vstack([np.hstack(tiles[:4]), np.hstack(tiles[4:])])
    _save_rgb_png(bpy_mod, out_png, sheet)

    # Restore clean state and clean up temporary render objects
    antler_obj.hide_render = False
    antler_obj.hide_viewport = False
    _solo_nla_track(arm_obj, None)
    scene.frame_set(0)
    _reset_pose(arm_obj)

    bpy_mod.data.objects.remove(floor_obj, do_unlink=True)
    bpy_mod.data.objects.remove(cam_obj, do_unlink=True)
    bpy_mod.data.cameras.remove(cam_data)
    bpy_mod.data.materials.remove(floor_mat)
    scene.world = prev_world
    bpy_mod.data.worlds.remove(world)
    bpy_mod.context.view_layer.update()

    return {"sheet_shape": list(sheet.shape), "path": str(out_png)}


def export_and_audit_glb(bpy_mod: Any, arm_obj: Any, out_glb: pathlib.Path) -> dict[str, Any]:
    """Export optimized animated GLB (JPEG 1024px, NLA_TRACKS, Y-up) and audit JSON chunk."""
    _solo_nla_track(arm_obj, None)
    bpy_mod.context.scene.frame_set(0)
    _reset_pose(arm_obj)
    bpy_mod.context.view_layer.update()

    out_glb.parent.mkdir(parents=True, exist_ok=True)
    bpy_mod.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_yup=True,
        export_apply=False,
        export_texcoords=True,
        export_normals=True,
        export_tangents=False,
        export_materials="EXPORT",
        export_image_format="JPEG",
        export_image_quality=84,
        export_jpeg_quality=84,
        export_skins=True,
        export_all_influences=False,
        export_animations=True,
        export_animation_mode="NLA_TRACKS",
        export_merge_animation="NLA_TRACK",
        export_reset_pose_bones=True,
        export_optimize_animation_size=True,
    )

    raw = out_glb.read_bytes()
    json_len = int.from_bytes(raw[12:16], "little")
    gdoc = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    anim_names = [str(a.get("name", "")) for a in gdoc.get("animations", [])]
    node_names = [str(n.get("name", "")) for n in gdoc.get("nodes", [])]
    img_mimes = [str(im.get("mimeType", "")) for im in gdoc.get("images", [])]
    size_bytes = int(out_glb.stat().st_size)

    return {
        "glb_path": str(out_glb),
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "animations": anim_names,
        "mesh_nodes": [n for n in node_names if n in ("DeerBody", "Antlers")],
        "skin_count": len(gdoc.get("skins", [])),
        "image_mimes": img_mimes,
    }


def main() -> int:
    """Run full whitetail deer AAA rigging, animation, Workbench QA, and GLB export pipeline."""
    import bmesh
    import bpy

    t0 = time.time()
    body_obj, align_stats = import_and_align_deer(bpy, bmesh)
    antler_obj, antler_stats = separate_antlers_cleanly(bpy, bmesh, body_obj)
    bone_specs, skel_meta = measure_deer_skeleton_spec(body_obj)
    arm_obj = build_armature(bpy, bone_specs, "Deer_Armature")
    skin_stats = skin_deer_meshes(bpy, arm_obj, body_obj, antler_obj, bone_specs)
    clip_stats = bake_deer_nla_clips(bpy, arm_obj, body_obj)
    render_stats = render_deer_contact_sheet(bpy, arm_obj, antler_obj, OUT_CONTACT)
    export_stats = export_and_audit_glb(bpy, arm_obj, OUT_GLB)

    qa = {
        "asset": "whitetail_deer",
        "elapsed_sec": round(time.time() - t0, 2),
        "alignment": align_stats,
        "antler_separation": antler_stats,
        "bone_count": len(bone_specs),
        "skeleton_meta": skel_meta,
        "skinning": skin_stats,
        "clips": clip_stats,
        "contact_sheet": render_stats,
        "export": export_stats,
    }
    print("DEER_AAA_QA:", json.dumps(qa, indent=2))

    # Hard quantitative QA assertions
    if skin_stats["DeerBody"]["unweighted"] != 0 or skin_stats["Antlers"]["unweighted"] != 0:
        raise RuntimeError(f"Unweighted vertices detected: {skin_stats}")
    if skin_stats["DeerBody"]["max_inf"] > MAX_INFLUENCES or skin_stats["Antlers"]["max_inf"] > MAX_INFLUENCES:
        raise RuntimeError(f"Exceeded max influences ({MAX_INFLUENCES}): {skin_stats}")
    expected_clips = {"idle_graze", "alert", "trot", "gallop"}
    if set(export_stats["animations"]) != expected_clips:
        raise RuntimeError(f"Exported animations mismatch: {export_stats['animations']}")
    if export_stats["size_bytes"] >= 2 * 1024 * 1024:
        raise RuntimeError(f"Exported GLB exceeds 2.0 MB budget: {export_stats['size_kb']} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
