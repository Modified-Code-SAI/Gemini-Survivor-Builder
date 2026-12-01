"""AAA Avian Flight Rigging & 2-Clip NLA Animation Pipeline for Pacific Raven.

Headless Blender 5.2.4 LTS pipeline for Overgrown Frontier wildlife:
  - Input:  C:\\GameDev\\assets\\library\\pacific_raven\\pacific_raven_clean.glb
  - Output: C:\\GameDev\\assets\\library\\pacific_raven\\pacific_raven_animated.glb (< 1.5 MB, 1024x1024 JPEG)
  - Output: C:\\GameDev\\assets\\library\\pacific_raven\\pacific_raven_anim_contact.png (8-panel Workbench sheet)
"""

from __future__ import annotations

import json
import math
import pathlib
import time
from typing import Any

import numpy as np

ASSET_DIR = pathlib.Path(r"C:\GameDev\assets\library\pacific_raven")
IN_GLB = ASSET_DIR / "pacific_raven_clean.glb"
OUT_GLB = ASSET_DIR / "pacific_raven_animated.glb"
OUT_CONTACT = ASSET_DIR / "pacific_raven_anim_contact.png"

FPS = 24
MAX_INFLUENCES = 4
TEX_SIZE = 1024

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


def import_and_align_raven(bpy_mod: Any, bmesh_mod: Any) -> tuple[Any, dict[str, Any]]:
    """Import raven GLB, weld, align beak -Y / wings +-X, center torso COM at origin, optimize material."""
    bpy_mod.ops.wm.read_factory_settings(use_empty=True)
    bpy_mod.ops.import_scene.gltf(filepath=str(IN_GLB))

    meshes = [o for o in bpy_mod.data.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"No mesh objects found in {IN_GLB}")

    bpy_mod.ops.object.select_all(action="DESELECT")
    for ob in meshes:
        ob.select_set(True)
    bpy_mod.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy_mod.ops.object.join()
    raven_obj = bpy_mod.context.view_layer.objects.active
    raven_obj.name = "PacificRaven"
    raven_obj.data.name = "PacificRavenMesh"

    for ob in list(bpy_mod.data.objects):
        if ob != raven_obj:
            bpy_mod.data.objects.remove(ob, do_unlink=True)

    # Bake current matrix_world and reset object transform
    mw = raven_obj.matrix_world.copy()
    raven_obj.data.transform(mw)
    raven_obj.matrix_world.identity()
    raven_obj.rotation_mode = "XYZ"

    # Weld split-triangle duplicates while preserving loop UVs
    bm = bmesh_mod.new()
    bm.from_mesh(raven_obj.data)
    bmesh_mod.ops.remove_doubles(bm, verts=bm.verts, dist=0.0001)
    bmesh_mod.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(raven_obj.data)
    bm.free()

    # Rotate -90 deg around Z so beak points strictly -Y and wings span +X (L) / -X (R)
    pts = np.empty(len(raven_obj.data.vertices) * 3, dtype=np.float64)
    raven_obj.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    rot_m90 = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    pts = pts @ rot_m90.T

    # Shift so torso center-of-mass sits cleanly at (0.0, 0.0, 0.0)
    torso_mask = (
        (np.abs(pts[:, 0]) < 0.12)
        & (pts[:, 1] > -0.28)
        & (pts[:, 1] < 0.22)
        & (pts[:, 2] > 0.24)
        & (pts[:, 2] < 0.60)
    )
    torso_com = pts[torso_mask].mean(axis=0) if np.any(torso_mask) else pts.mean(axis=0)
    pts -= torso_com[None, :]

    raven_obj.data.vertices.foreach_set("co", pts.astype(np.float32).ravel())
    raven_obj.data.update()
    raven_obj.data.polygons.foreach_set("use_smooth", [True] * len(raven_obj.data.polygons))

    # Resize embedded texture to 1024x1024 and tune iridescent dark raven plumage PBR
    tex_info: list[str] = []
    for mat in raven_obj.data.materials:
        if mat is None or mat.node_tree is None:
            continue
        mat.name = "PacificRaven_Mat"
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                # Subtle glossy iridescent dark plumage catching Pacific sunlight cleanly in Three.js
                node.inputs["Metallic"].default_value = 0.06
                node.inputs["Roughness"].default_value = 0.58
                if "Specular IOR Level" in node.inputs:
                    node.inputs["Specular IOR Level"].default_value = 0.68
            elif node.type == "TEX_IMAGE" and node.image is not None:
                img = node.image
                w, h = int(img.size[0]), int(img.size[1])
                if max(w, h) > TEX_SIZE:
                    img.scale(TEX_SIZE, TEX_SIZE)
                img.pack()
                tex_info.append(f"{img.name}:{img.size[0]}x{img.size[1]}")

    wingspan = float(pts[:, 0].max() - pts[:, 0].min())
    align_stats = {
        "wingspan_m": round(wingspan, 4),
        "torso_com_shift": [round(float(v), 4) for v in torso_com],
        "bounds_min": [round(float(v), 4) for v in pts.min(axis=0)],
        "bounds_max": [round(float(v), 4) for v in pts.max(axis=0)],
        "textures": tex_info,
    }
    return raven_obj, align_stats


def measure_raven_skeleton_spec(raven_obj: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Measure exact avian wing/body/tail/leg centroids from centered PacificRaven mesh."""
    pts = np.empty(len(raven_obj.data.vertices) * 3, dtype=np.float64)
    raven_obj.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    def _centroid(mask: np.ndarray, fallback: tuple[float, float, float]) -> np.ndarray:
        if np.any(mask):
            return pts[mask].mean(axis=0)
        return np.array(fallback, dtype=np.float64)

    # Core torso, neck, head, beak, tail
    body_back = _centroid(
        (np.abs(pts[:, 0]) < 0.11) & (pts[:, 1] >= 0.02) & (pts[:, 1] <= 0.16) & (pts[:, 2] > -0.14),
        (0.0, 0.08, -0.02),
    )
    body_front = _centroid(
        (np.abs(pts[:, 0]) < 0.11) & (pts[:, 1] >= -0.26) & (pts[:, 1] <= -0.14) & (pts[:, 2] > -0.10),
        (0.0, -0.20, 0.03),
    )
    head_base = _centroid(
        (np.abs(pts[:, 0]) < 0.10) & (pts[:, 1] >= -0.42) & (pts[:, 1] <= -0.28) & (pts[:, 2] > -0.05),
        (0.0, -0.35, 0.03),
    )
    beak_tip = _centroid(
        (np.abs(pts[:, 0]) < 0.05) & (pts[:, 1] <= -0.50),
        (0.0, -0.57, 0.01),
    )
    tail_root = _centroid(
        (np.abs(pts[:, 0]) < 0.12) & (pts[:, 1] >= 0.14) & (pts[:, 1] <= 0.24) & (pts[:, 2] < 0.05),
        (0.0, 0.19, -0.14),
    )
    tail_mid = _centroid(
        (np.abs(pts[:, 0]) < 0.15) & (pts[:, 1] >= 0.28) & (pts[:, 1] <= 0.38) & (pts[:, 2] < 0.0),
        (0.0, 0.33, -0.24),
    )
    tail_tip = _centroid(
        (np.abs(pts[:, 0]) < 0.16) & (pts[:, 1] >= 0.42) & (pts[:, 2] < -0.05),
        (0.0, 0.48, -0.31),
    )

    # Keep spine/head/tail strictly centered on X = 0 for clean symmetric flight
    for arr in (body_back, body_front, head_base, beak_tip, tail_root, tail_mid, tail_tip):
        arr[0] = 0.0

    # Measure Left/Right wings strictly above legs/tail (z > -0.05 and y < 0.22)
    wing_info: dict[str, dict[str, np.ndarray]] = {}
    wing_angles_deg: dict[str, float] = {}
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        w_in = _centroid(
            (pts[:, 0] * sgn >= 0.08) & (pts[:, 0] * sgn < 0.22) & (pts[:, 2] > -0.05) & (pts[:, 1] < 0.22),
            (sgn * 0.13, -0.09, 0.06),
        )
        w_mid = _centroid(
            (pts[:, 0] * sgn >= 0.22) & (pts[:, 0] * sgn < 0.42) & (pts[:, 2] > -0.05) & (pts[:, 1] < 0.22),
            (sgn * 0.34, -0.12, 0.30),
        )
        w_out = _centroid(
            (pts[:, 0] * sgn >= 0.42) & (pts[:, 0] * sgn < 0.62) & (pts[:, 2] > -0.05) & (pts[:, 1] < 0.22),
            (sgn * 0.50, -0.16, 0.46),
        )
        w_tip = _centroid(
            (pts[:, 0] * sgn >= 0.54) & (pts[:, 2] > 0.25) & (pts[:, 1] < 0.22),
            (sgn * 0.60, -0.18, 0.57),
        )
        shoulder = np.array([sgn * 0.085, float(w_in[1]), float(w_in[2] - 0.015)], dtype=np.float64)
        elbow = np.array([float(w_mid[0]), float(w_mid[1]), float(w_mid[2])], dtype=np.float64)
        wrist = np.array([float(w_out[0]), float(w_out[1]), float(w_out[2])], dtype=np.float64)
        tip = np.array([sgn * max(0.58, abs(float(w_tip[0]))), float(w_tip[1]), float(w_tip[2])], dtype=np.float64)

        wing_info[side] = {
            "shoulder": shoulder,
            "elbow": elbow,
            "wrist": wrist,
            "tip": tip,
        }
        v_span = tip - shoulder
        wing_angles_deg[side] = round(math.degrees(math.atan2(float(v_span[2]), abs(float(v_span[0])))), 2)

    # Measure Left/Right legs
    leg_info: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        hip = _centroid(
            (pts[:, 0] * sgn > 0.01) & (pts[:, 0] * sgn < 0.14) & (pts[:, 1] > -0.22) & (pts[:, 1] < 0.16)
            & (pts[:, 2] >= -0.20) & (pts[:, 2] < -0.10),
            (sgn * 0.075, 0.02, -0.15),
        )
        claw = _centroid(
            (pts[:, 0] * sgn > 0.01) & (pts[:, 0] * sgn < 0.14) & (pts[:, 1] > -0.22) & (pts[:, 1] < 0.16)
            & (pts[:, 2] >= -0.44) & (pts[:, 2] < -0.26),
            (sgn * 0.078, -0.09, -0.34),
        )
        hip[2] = max(float(hip[2]), -0.13)
        leg_info[side] = (hip, claw)

    bones: list[dict[str, Any]] = [
        {"name": "root", "parent": None, "head": [0.0, 0.0, 0.0], "tail": [0.0, -0.10, 0.0], "connect": False, "deform": False},
        {"name": "body", "parent": "root", "head": body_back.tolist(), "tail": body_front.tolist(), "connect": False, "deform": True},
        {"name": "neck", "parent": "body", "head": body_front.tolist(), "tail": head_base.tolist(), "connect": True, "deform": True},
        {"name": "head", "parent": "neck", "head": head_base.tolist(), "tail": beak_tip.tolist(), "connect": True, "deform": True},
        {"name": "tail_01", "parent": "body", "head": tail_root.tolist(), "tail": tail_mid.tolist(), "connect": False, "deform": True},
        {"name": "tail_02", "parent": "tail_01", "head": tail_mid.tolist(), "tail": tail_tip.tolist(), "connect": True, "deform": True},
    ]

    for side in ("L", "R"):
        w = wing_info[side]
        hip, claw = leg_info[side]
        bones.extend([
            {"name": f"wing_upper_{side}", "parent": "body", "head": w["shoulder"].tolist(), "tail": w["elbow"].tolist(), "connect": False, "deform": True},
            {"name": f"wing_mid_{side}", "parent": f"wing_upper_{side}", "head": w["elbow"].tolist(), "tail": w["wrist"].tolist(), "connect": True, "deform": True},
            {"name": f"wing_tip_{side}", "parent": f"wing_mid_{side}", "head": w["wrist"].tolist(), "tail": w["tip"].tolist(), "connect": True, "deform": True},
            {"name": f"leg_{side}", "parent": "body", "head": hip.tolist(), "tail": claw.tolist(), "connect": False, "deform": True},
        ])

    meta = {
        "rest_wing_dihedral_deg": wing_angles_deg,
        "wing_L_shoulder": [round(float(v), 4) for v in wing_info["L"]["shoulder"]],
        "wing_L_tip": [round(float(v), 4) for v in wing_info["L"]["tip"]],
        "wing_R_shoulder": [round(float(v), 4) for v in wing_info["R"]["shoulder"]],
        "wing_R_tip": [round(float(v), 4) for v in wing_info["R"]["tip"]],
    }
    return bones, meta


def build_armature(bpy_mod: Any, bone_specs: list[dict[str, Any]], name: str) -> Any:
    """Create Blender Armature cleanly in EDIT mode with deterministic rolls."""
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


def skin_raven_mesh(
    bpy_mod: Any,
    arm_obj: Any,
    raven_obj: Any,
    bone_specs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Voxel-proxy heat skinning + strict L/R wing vs torso/tail/head/leg isolation."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.geometry import barycentric_transform

    bone_names = [str(b["name"]) for b in bone_specs]
    b_idx = {bn: i for i, bn in enumerate(bone_names)}
    b_map = {str(b["name"]): b for b in bone_specs}
    n_bones = len(bone_names)

    n_verts = len(raven_obj.data.vertices)
    pts = np.empty(n_verts * 3, dtype=np.float64)
    raven_obj.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)

    # 1. Manifold voxel proxy + Blender Bone Heat (ARMATURE_AUTO)
    proxy_mesh = raven_obj.data.copy()
    proxy_obj = bpy_mod.data.objects.new("_RavenVoxelProxy", proxy_mesh)
    bpy_mod.context.scene.collection.objects.link(proxy_obj)
    rmod = proxy_obj.modifiers.new(name="VoxelRemesh", type="REMESH")
    rmod.mode = "VOXEL"
    rmod.voxel_size = 0.012
    rmod.use_smooth_shade = False

    bpy_mod.ops.object.select_all(action="DESELECT")
    proxy_obj.select_set(True)
    bpy_mod.context.view_layer.objects.active = proxy_obj
    bpy_mod.ops.object.modifier_apply(modifier=rmod.name)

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

    w_mat = np.zeros((n_verts, n_bones), dtype=np.float64)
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
                        w_mat[vi] = (u * w_proxy[ia] + vb * w_proxy[ib] + wb * w_proxy[ic]) / s_uv

    bpy_mod.data.objects.remove(proxy_obj, do_unlink=True)
    bpy_mod.data.meshes.remove(proxy_mesh)

    # 2. Analytic bone-segment distance fallback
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
        sigma = 0.065 if ("leg" in bn or "tail" in bn) else 0.090
        w_analytic[:, bi] = np.exp(-((dist_mat[:, bi] / sigma) ** 2))

    no_heat = w_mat.sum(axis=1) <= 1e-4
    if np.any(no_heat):
        w_mat[no_heat] = w_analytic[no_heat]
    w_mat[:, b_idx["root"]] = 0.0

    # 3. Strict avian spatial isolation: L/R wings vs torso, tail, head, and legs!
    wl_idx = [b_idx[n] for n in ("wing_upper_L", "wing_mid_L", "wing_tip_L")]
    wr_idx = [b_idx[n] for n in ("wing_upper_R", "wing_mid_R", "wing_tip_R")]
    all_wing_idx = wl_idx + wr_idx
    tail_idx = [b_idx["tail_01"], b_idx["tail_02"]]
    head_idx = [b_idx["neck"], b_idx["head"]]
    leg_idx = [b_idx["leg_L"], b_idx["leg_R"]]

    # Clean regions:
    # - Tail fan: y > 0.16 and z < 0.06
    tail_mask = (pts[:, 1] > 0.16) & (pts[:, 2] < 0.08)
    # - Head/beak: y < -0.26 and |x| < 0.12
    head_lock = (pts[:, 1] < -0.34) & (np.abs(pts[:, 0]) < 0.11)
    neck_head_zone = (pts[:, 1] < -0.20) & (np.abs(pts[:, 0]) < 0.12) & (pts[:, 2] < 0.22)
    # - Legs: low z (< -0.10), |x| < 0.14, y in [-0.22, 0.17]
    leg_l_mask = (pts[:, 2] < -0.12) & (pts[:, 0] >= 0.0) & (pts[:, 0] < 0.14) & (pts[:, 1] > -0.22) & (pts[:, 1] < 0.17)
    leg_r_mask = (pts[:, 2] < -0.12) & (pts[:, 0] < 0.0) & (pts[:, 0] > -0.14) & (pts[:, 1] > -0.22) & (pts[:, 1] < 0.17)
    # - Free wing blades (strictly above legs/tail): |x| > 0.135, z > -0.02, y < 0.22
    wing_l_blade = (pts[:, 0] > 0.135) & (pts[:, 2] > -0.02) & (pts[:, 1] < 0.22)
    wing_r_blade = (pts[:, 0] < -0.135) & (pts[:, 2] > -0.02) & (pts[:, 1] < 0.22)

    # Zero opposite-wing and cross-region bleed globally
    for bi in wl_idx:
        w_mat[(pts[:, 0] < 0.04) | tail_mask | neck_head_zone | leg_l_mask | leg_r_mask, bi] = 0.0
    for bi in wr_idx:
        w_mat[(pts[:, 0] > -0.04) | tail_mask | neck_head_zone | leg_l_mask | leg_r_mask, bi] = 0.0

    # Smooth longitudinal feather weighting along each wing blade so feathers bend organically without kinks
    for side_mask, w_chain, sgn in ((wing_l_blade, wl_idx, 1.0), (wing_r_blade, wr_idx, -1.0)):
        u_idx, m_idx, t_idx = w_chain
        b_idx_body = b_idx["body"]
        for vi in np.flatnonzero(side_mask):
            ax = abs(float(pts[vi, 0]))
            # Shoulder blend from body (ax = 0.135) into wing_upper (ax = 0.19)
            w_sh = smoothstep(0.135, 0.190, ax)
            # Smooth transition upper -> mid around ax = 0.30..0.39, mid -> tip around ax = 0.44..0.52
            t_mid = smoothstep(0.28, 0.39, ax)
            t_tip = smoothstep(0.43, 0.53, ax)
            w_mat[vi, :] = 0.0
            w_mat[vi, b_idx_body] = 1.0 - w_sh
            w_mat[vi, u_idx] = w_sh * (1.0 - t_mid)
            w_mat[vi, m_idx] = w_sh * t_mid * (1.0 - t_tip)
            w_mat[vi, t_idx] = w_sh * t_mid * t_tip

    # Isolate tail cleanly (never pulled by wings or legs)
    for bi in tail_idx:
        w_mat[(pts[:, 1] < 0.12) | (pts[:, 2] > 0.10), bi] = 0.0
    for vi in np.flatnonzero(tail_mask):
        y_v = float(pts[vi, 1])
        t_out = smoothstep(0.16, 0.25, y_v)
        t_tip = smoothstep(0.32, 0.43, y_v)
        w_mat[vi, :] = 0.0
        w_mat[vi, b_idx["body"]] = 1.0 - t_out
        w_mat[vi, b_idx["tail_01"]] = t_out * (1.0 - t_tip)
        w_mat[vi, b_idx["tail_02"]] = t_out * t_tip

    # Isolate legs cleanly from each other, tail, and wings
    w_mat[pts[:, 0] < -0.01, b_idx["leg_L"]] = 0.0
    w_mat[pts[:, 0] > 0.01, b_idx["leg_R"]] = 0.0
    for bi in leg_idx:
        w_mat[(pts[:, 2] > -0.04) | (pts[:, 1] > 0.18) | (np.abs(pts[:, 0]) > 0.15), bi] = 0.0
    for lmask, lbi in ((leg_l_mask, b_idx["leg_L"]), (leg_r_mask, b_idx["leg_R"])):
        for vi in np.flatnonzero(lmask):
            t_leg = smoothstep(-0.11, -0.18, float(pts[vi, 2]))
            w_mat[vi, :] = 0.0
            w_mat[vi, b_idx["body"]] = 1.0 - t_leg
            w_mat[vi, lbi] = t_leg

    # Isolate neck & head cleanly (beak/skull 100% locked to head!)
    for bi in head_idx:
        w_mat[(pts[:, 1] > -0.14) | (np.abs(pts[:, 0]) > 0.14) | (pts[:, 2] > 0.26), bi] = 0.0
    w_mat[head_lock, :] = 0.0
    w_mat[head_lock, b_idx["head"]] = 1.0

    # Fill any empty rows before smoothing
    empty = w_mat.sum(axis=1) <= 1e-8
    if np.any(empty):
        for vi in np.flatnonzero(empty):
            w_mat[vi, int(np.argmin(dist_mat[vi]))] = 1.0
    w_mat /= w_mat.sum(axis=1, keepdims=True)

    # 4. Run 4 Laplacian smoothing passes while re-enforcing strict isolation
    adj: list[list[int]] = [[] for _ in range(n_verts)]
    for e in raven_obj.data.edges:
        a, b = int(e.vertices[0]), int(e.vertices[1])
        adj[a].append(b)
        adj[b].append(a)

    for _ in range(4):
        w_prev = w_mat.copy()
        for vi in range(n_verts):
            if head_lock[vi] or not adj[vi]:
                continue
            nbr = w_prev[adj[vi]].mean(axis=0)
            w_mat[vi] = 0.65 * w_prev[vi] + 0.35 * nbr

        for bi in wl_idx:
            w_mat[(pts[:, 0] < 0.04) | tail_mask | neck_head_zone | leg_l_mask | leg_r_mask, bi] = 0.0
        for bi in wr_idx:
            w_mat[(pts[:, 0] > -0.04) | tail_mask | neck_head_zone | leg_l_mask | leg_r_mask, bi] = 0.0
        for bi in tail_idx:
            w_mat[(pts[:, 1] < 0.12) | (pts[:, 2] > 0.10), bi] = 0.0
        for bi in leg_idx:
            w_mat[(pts[:, 2] > -0.04) | (pts[:, 1] > 0.18) | (np.abs(pts[:, 0]) > 0.15), bi] = 0.0
        w_mat[pts[:, 0] < -0.01, b_idx["leg_L"]] = 0.0
        w_mat[pts[:, 0] > 0.01, b_idx["leg_R"]] = 0.0
        for bi in all_wing_idx + leg_idx + head_idx:
            w_mat[tail_mask, bi] = 0.0
        for bi in tail_idx + head_idx + leg_idx:
            w_mat[wing_l_blade | wing_r_blade, bi] = 0.0
        w_mat[head_lock, :] = 0.0
        w_mat[head_lock, b_idx["head"]] = 1.0
        w_mat[:, b_idx["root"]] = 0.0
        w_mat = limit_and_normalize(w_mat, max_inf=MAX_INFLUENCES)

    w_mat = limit_and_normalize(w_mat, max_inf=MAX_INFLUENCES)

    # Write vertex groups & attach Armature modifier
    raven_obj.vertex_groups.clear()
    vgs = [raven_obj.vertex_groups.new(name=bn) for bn in bone_names]
    nz_v, nz_b = np.nonzero(w_mat > 0.0)
    for vi, bi in zip(nz_v.tolist(), nz_b.tolist()):
        vgs[bi].add([vi], float(w_mat[vi, bi]), "REPLACE")

    for mod in [m for m in raven_obj.modifiers if m.type == "ARMATURE"]:
        raven_obj.modifiers.remove(mod)
    raven_obj.parent = arm_obj
    raven_obj.matrix_parent_inverse = arm_obj.matrix_world.inverted()
    amod = raven_obj.modifiers.new(name="Armature", type="ARMATURE")
    amod.object = arm_obj
    amod.use_vertex_groups = True

    counts = (w_mat > 0.0).sum(axis=1)
    return {
        "voxel_heat_used": heat_ok,
        "PacificRaven": {
            "verts": int(n_verts),
            "unweighted": int((counts == 0).sum()),
            "max_inf": int(counts.max()) if len(counts) else 0,
        },
    }


def _reset_pose(arm_obj: Any) -> None:
    """Reset all pose bones to identity."""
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


def apply_raven_clip_pose(
    bpy_mod: Any,
    arm_obj: Any,
    clip_name: str,
    frame: int,
    n_frames: int,
) -> None:
    """Author avian flight poses in armature space (+sgn*ry folds each wing symmetrically DOWN)."""
    _reset_pose(arm_obj)
    u = float(frame % n_frames) / float(n_frames)
    phi = 2.0 * math.pi * u

    if clip_name == "glide":
        # Majestic soaring dihedral: level body pitch, fold rest +45 deg V-wings DOWN ~35 deg + thermal tip flex
        sway = math.sin(phi)
        _move_arm(arm_obj, "body", 0.0, 0.0, 0.016 * sway)
        # Pitch body nose-down ~16 deg from landing sculpt so torso & tail fly sleekly horizontal!
        _rot_arm(arm_obj, "body", rx=16.0 + 1.5 * math.cos(phi), ry=3.5 * sway)
        # Level head forward & subtle alert raven scan left/right
        _rot_arm(arm_obj, "neck", rx=-8.0, rz=6.0 * sway)
        _rot_arm(arm_obj, "head", rx=-8.0 + 2.0 * math.cos(2.0 * phi), rz=11.0 * sway)
        # Level fanned tail into sleek horizontal soaring stabilizer
        _rot_arm(arm_obj, "tail_01", rx=16.0 + 2.5 * math.cos(phi), ry=4.0 * sway)
        _rot_arm(arm_obj, "tail_02", rx=4.0 + 2.5 * sway)

        # Symmetrical folded soaring wings (+sgn*ry folds wing DOWN from rest +45 deg V into ~10 deg dihedral)
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            _rot_arm(
                arm_obj,
                f"wing_upper_{side}",
                rx=-6.0,
                ry=sgn * (35.0 + 2.5 * sway),
                rz=-sgn * 3.0,
            )
            _rot_arm(
                arm_obj,
                f"wing_mid_{side}",
                ry=sgn * (3.0 + 3.5 * math.sin(phi - 0.7)),
            )
            _rot_arm(
                arm_obj,
                f"wing_tip_{side}",
                ry=sgn * (-4.0 + 5.5 * math.sin(phi - 1.3)),
            )
            # Tuck legs cleanly back toward tail in streamlined flight (+rx swings downward leg toward +Y)
            _rot_arm(arm_obj, f"leg_{side}", rx=82.0, ry=-sgn * 4.0)

    elif clip_name == "flap":
        # Fluid aerodynamic wingbeat:
        # phi = 0 (f=0): upstroke peak (wings lifted high in graceful V, ry = -4 deg -> ~+49 deg world)
        # phi = pi/2 (f=5): mid-downstroke power sweep (wings horizontal, wrist/tips flexing slightly up against air)
        # phi = pi (f=10): bottom downstroke peak (~72 deg sweep down from upstroke -> ~-23 deg world!)
        # phi = 3*pi/2 (f=15): upstroke recovery (wrist folds cleanly to spill air on recovery)
        down_01 = 0.5 * (1.0 - math.cos(phi))
        lag60 = math.radians(60.0)
        lag95 = math.radians(95.0)

        # Chest vertical counter-bob: body rises as wings push air DOWN on downstroke
        bob_z = -0.042 * math.cos(phi - 0.35)
        _move_arm(arm_obj, "body", 0.0, 0.0, bob_z)
        _rot_arm(arm_obj, "body", rx=12.0 + 5.0 * math.sin(phi))
        # Stabilized head countering body pitch/bob
        _rot_arm(arm_obj, "neck", rx=-6.0 - 2.5 * math.sin(phi))
        _rot_arm(arm_obj, "head", rx=-6.0 - 2.5 * math.sin(phi))
        # Tail pumps gently to balance wingbeat thrust
        _rot_arm(arm_obj, "tail_01", rx=16.0 + 6.0 * math.sin(phi - 0.6))
        _rot_arm(arm_obj, "tail_02", rx=4.0 + 7.0 * math.sin(phi - 1.2))

        for side, sgn in (("L", 1.0), ("R", -1.0)):
            # Full 72 deg wingbeat sweep: -4 deg (high upstroke) -> +68 deg (deep power downstroke)
            upper_down = -4.0 + 72.0 * down_01
            upper_sweep = -sgn * (7.0 * math.sin(phi))
            upper_pitch = -8.0 * math.sin(phi)
            # 60 deg phase-lagged wrist & primary-tip flex (aerodynamic air load lag without over-kinking)
            mid_flex = 16.0 * (-math.cos(phi - lag60))
            tip_flex = 20.0 * (-math.cos(phi - lag95))

            _rot_arm(arm_obj, f"wing_upper_{side}", rx=upper_pitch, ry=sgn * upper_down, rz=upper_sweep)
            _rot_arm(arm_obj, f"wing_mid_{side}", ry=sgn * mid_flex)
            _rot_arm(arm_obj, f"wing_tip_{side}", ry=sgn * tip_flex)
            # Legs tucked back sleekly during flight
            _rot_arm(arm_obj, f"leg_{side}", rx=78.0 + 4.0 * math.sin(phi - 0.5), ry=-sgn * 4.0)

    bpy_mod.context.view_layer.update()


def bake_raven_nla_clips(bpy_mod: Any, arm_obj: Any) -> list[dict[str, Any]]:
    """Bake glide (36f) and flap (20f) 24 fps loops into Blender 5.2 NLA tracks cleanly."""
    clip_specs: tuple[tuple[str, int], ...] = (
        ("glide", 36),
        ("flap", 20),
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

        for f in range(n_frames + 1):
            # Evaluate pose with zero action or NLA interference so f=0 is never clobbered
            ad.action = None
            apply_raven_clip_pose(bpy_mod, arm_obj, cname, f, n_frames)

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
                if pb.name in ("root", "body"):
                    frame_locs[pb.name] = (float(pb.location.x), float(pb.location.y), float(pb.location.z))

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
            "loop_err": round(max_loop_err, 6),
        })

    arm_obj.animation_data.use_nla = True
    for tr in created_tracks:
        tr.mute = False
    _reset_pose(arm_obj)
    bpy_mod.context.view_layer.update()
    return summaries


def _solo_nla_track(arm_obj: Any, track_name: str | None) -> None:
    """Solo one NLA track by name (or unmute all when track_name is None)."""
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
    """Save top-down float32 RGB [0..1] array to lossless 8-bit PNG."""
    h, w, _ = rgb_topdown.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :3] = np.clip(rgb_topdown[::-1, :, :], 0.0, 1.0)
    img = bpy_mod.data.images.new("_ContactSheetTmp", width=w, height=h, alpha=False)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()
    bpy_mod.data.images.remove(img)


def render_raven_contact_sheet(
    bpy_mod: Any,
    arm_obj: Any,
    out_png: pathlib.Path,
) -> dict[str, Any]:
    """Render an 8-panel (4x2) Workbench verification sheet: glide x2 + flap 4 phases (side & front-3/4)."""
    from mathutils import Vector

    scene = bpy_mod.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.display.shading.show_shadows = False
    scene.display.shading.show_cavity = True
    scene.display.shading.background_type = "WORLD"

    world = bpy_mod.data.worlds.new("_WBWorld")
    # Mid-light overcast sky backdrop so black raven plumage reads with crisp silhouette!
    world.color = (0.44, 0.48, 0.54)
    prev_world = scene.world
    scene.world = world

    scene.render.resolution_x = 600
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"

    cam_data = bpy_mod.data.cameras.new("_VerifyCam")
    cam_data.clip_start = 0.05
    cam_obj = bpy_mod.data.objects.new("_VerifyCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    # 8 panels: glide x2 (side + front-3/4) + flap at 4 phases (0=up, 5=mid-down, 10=down, 15=recovery)
    panels: tuple[tuple[str, str, int, tuple[float, float, float], tuple[float, float, float], float], ...] = (
        ("1. GLIDE (SIDE)", "glide", 9, (2.15, -0.04, 0.08), (0.0, -0.04, -0.02), 45.0),
        ("2. FLAP UP F0 (SIDE)", "flap", 0, (2.25, -0.04, 0.16), (0.0, -0.04, 0.10), 42.0),
        ("3. FLAP MID-DN F5 (SIDE)", "flap", 5, (2.25, -0.04, 0.08), (0.0, -0.04, 0.02), 42.0),
        ("4. FLAP DOWN F10 (SIDE)", "flap", 10, (2.25, -0.04, -0.06), (0.0, -0.04, -0.10), 42.0),
        ("5. GLIDE (FRONT 3/4)", "glide", 18, (1.45, -1.75, 0.52), (0.0, -0.05, 0.0), 44.0),
        ("6. FLAP UP F0 (3/4)", "flap", 0, (1.45, -1.80, 0.56), (0.0, -0.05, 0.12), 42.0),
        ("7. FLAP DOWN F10 (3/4)", "flap", 10, (1.45, -1.80, 0.42), (0.0, -0.05, -0.08), 42.0),
        ("8. FLAP RECOV F15 (3/4)", "flap", 15, (1.45, -1.80, 0.48), (0.0, -0.05, 0.02), 42.0),
    )

    tmp_tile = out_png.parent / "_tmp_raven_tile.png"
    tiles: list[np.ndarray] = []

    for label, cname, frame, cpos, ctgt, lens in panels:
        _solo_nla_track(arm_obj, cname)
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

    _solo_nla_track(arm_obj, None)
    scene.frame_set(0)
    _reset_pose(arm_obj)
    bpy_mod.data.objects.remove(cam_obj, do_unlink=True)
    bpy_mod.data.cameras.remove(cam_data)
    scene.world = prev_world
    bpy_mod.data.worlds.remove(world)
    bpy_mod.context.view_layer.update()

    return {"sheet_shape": list(sheet.shape), "path": str(out_png)}


def export_and_audit_glb(bpy_mod: Any, arm_obj: Any, out_glb: pathlib.Path) -> dict[str, Any]:
    """Export optimized animated raven GLB (< 1.5 MB, 1024px JPEG, NLA_TRACKS, Y-up)."""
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
        "mesh_nodes": [n for n in node_names if n == "PacificRaven"],
        "skin_count": len(gdoc.get("skins", [])),
        "image_mimes": img_mimes,
    }


def main() -> int:
    """Run full Pacific Raven AAA rigging, flight animation, Workbench QA, and GLB export."""
    import bmesh
    import bpy

    t0 = time.time()
    raven_obj, align_stats = import_and_align_raven(bpy, bmesh)
    bone_specs, skel_meta = measure_raven_skeleton_spec(raven_obj)
    arm_obj = build_armature(bpy, bone_specs, "Raven_Armature")
    skin_stats = skin_raven_mesh(bpy, arm_obj, raven_obj, bone_specs)
    clip_stats = bake_raven_nla_clips(bpy, arm_obj)
    render_stats = render_raven_contact_sheet(bpy, arm_obj, OUT_CONTACT)
    export_stats = export_and_audit_glb(bpy, arm_obj, OUT_GLB)

    qa = {
        "asset": "pacific_raven",
        "elapsed_sec": round(time.time() - t0, 2),
        "alignment": align_stats,
        "bone_count": len(bone_specs),
        "skeleton_meta": skel_meta,
        "skinning": skin_stats,
        "clips": clip_stats,
        "contact_sheet": render_stats,
        "export": export_stats,
    }
    print("RAVEN_AAA_QA:", json.dumps(qa, indent=2))

    if skin_stats["PacificRaven"]["unweighted"] != 0:
        raise RuntimeError(f"Unweighted vertices detected: {skin_stats}")
    if skin_stats["PacificRaven"]["max_inf"] > MAX_INFLUENCES:
        raise RuntimeError(f"Exceeded max influences ({MAX_INFLUENCES}): {skin_stats}")
    expected_clips = {"glide", "flap"}
    if set(export_stats["animations"]) != expected_clips:
        raise RuntimeError(f"Exported animations mismatch: {export_stats['animations']}")
    if export_stats["size_bytes"] >= int(1.5 * 1024 * 1024):
        raise RuntimeError(f"Exported GLB exceeds 1.5 MB budget: {export_stats['size_kb']} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
