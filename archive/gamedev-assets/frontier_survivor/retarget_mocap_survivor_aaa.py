"""AAA 34-Bone Twist-Rig + Full Orthonormal 3D Frame Retargeting Pipeline
for Overgrown Frontier's playable survivor asset (v3).

Fixes & Upgrades:
  1. 34-bone anatomical skeleton fitted to exact measured mesh centroids of frontier_survivor.glb,
     including 2-joint articulated finger phalanges (fingers_01 + fingers_02) for true clenched fists
     and natural bottle grip/release (eliminating floppy 1-bone puppet paws).
  2. Collinear swing-twist decomposition around the animated bone shaft (swing_only = swing(u0, u_new),
     axial_twist = full_w @ swing_only^-1) — 100.000% collinear upperarm/forearm/thigh twist split,
     eliminating mid-bicep and mid-forearm S-kinks during high-twist punches and throws.
  3. Full 3x3 orthonormal anatomical limb basis alignment [u_shaft, u_radial_thumb, u_palm_dorsal]
     between RPM/UAL T-pose and our sculpted A-pose survivor — zero wrist/elbow roll mismatch.
  4. Adaptive scapulohumeral clavicle follow when arms elevate + boxer wrist/fist lock on punches +
     full-body kinetic-chain overhand bottle throw built over live MoCap stepping/pivoting footwork.
"""
import argparse
import json
import math
import os
import struct
import sys
import tempfile
from typing import Any

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, r"C:\GameDev\tools")
from blender_common import (  # noqa: E402
    fail,
    import_model,
    mesh_objects,
    reset_scene,
    script_args,
    select_only,
    world_bounds,
)


def smoothstep(edge0: float, edge1: float, x: float) -> float:
    if abs(edge1 - edge0) < 1e-8:
        return 0.0 if x < edge0 else 1.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def swing_matrix(u_from: Vector, u_to: Vector) -> Matrix:
    """Shortest-arc 3x3 rotation matrix mapping unit vector u_from onto unit vector u_to."""
    a = u_from.normalized()
    b = u_to.normalized()
    dot = max(-1.0, min(1.0, a.dot(b)))
    if dot > 0.999999:
        return Matrix.Identity(3)
    if dot < -0.999999:
        ortho = Vector((1.0, 0.0, 0.0)) if abs(a.x) < 0.9 else Vector((0.0, 1.0, 0.0))
        axis = (a.cross(ortho)).normalized()
        return Quaternion(axis, math.pi).to_matrix()
    axis = a.cross(b).normalized()
    angle = math.acos(dot)
    return Quaternion(axis, angle).to_matrix()


def make_orthonormal_basis(shaft: Vector, radial_hint: Vector) -> Matrix:
    """Build right-handed 3x3 orthonormal basis with columns [u_shaft, u_radial, u_cross]."""
    u = shaft.normalized()
    proj = radial_hint - u * radial_hint.dot(u)
    if proj.length < 1e-6:
        fallback = Vector((0.0, -1.0, 0.0)) if abs(u.y) < 0.9 else Vector((0.0, 0.0, 1.0))
        proj = fallback - u * fallback.dot(u)
    r = proj.normalized()
    w = u.cross(r).normalized()
    return Matrix(((u.x, r.x, w.x), (u.y, r.y, w.y), (u.z, r.z, w.z)))


def split_collinear_twist(full_w: Matrix, u_rest: Vector, twist_share: float) -> tuple[Matrix, Matrix, Vector]:
    """Split full_w into (proximal_w, distal_w) that BOTH map u_rest onto the exact same new_shaft!
    Eliminates mid-bicep and mid-forearm S-bend kinks at all pronation/supination angles."""
    u0 = u_rest.normalized()
    new_shaft = (full_w @ u0).normalized()
    swing_only = swing_matrix(u0, new_shaft)
    axial_twist = full_w @ swing_only.inverted()
    q_tw = axial_twist.to_quaternion().normalized()
    if q_tw.w < 0:
        q_tw = -q_tw
    q_prox = Quaternion((1.0, 0.0, 0.0, 0.0)).slerp(q_tw, 1.0 - twist_share)
    prox_w = q_prox.to_matrix() @ swing_only
    return prox_w, full_w, new_shaft


def strip_skin_glb(src_path: str, dst_path: str) -> None:
    with open(src_path, "rb") as f:
        magic, version, _length = struct.unpack("<4sII", f.read(12))
        j_len, j_type = struct.unpack("<I4s", f.read(8))
        j_bytes = f.read(j_len)
        rest = f.read()
    gltf = json.loads(j_bytes.decode("utf-8"))
    gltf.pop("skins", None)
    gltf.pop("meshes", None)
    for n in gltf.get("nodes", []):
        n.pop("skin", None)
        n.pop("mesh", None)
    new_j = json.dumps(gltf).encode("utf-8")
    while len(new_j) % 4 != 0:
        new_j += b" "
    total = 12 + 8 + len(new_j) + len(rest)
    with open(dst_path, "wb") as f:
        f.write(struct.pack("<4sII", magic, version, total))
        f.write(struct.pack("<I4s", len(new_j), j_type))
        f.write(new_j)
        f.write(rest)


# ---------------------------------------------------------------------------
# 1. 34-Bone Anatomical Human Skeleton Fitted to Measured Survivor Centroids
# Blender space: Z up, soles at Z=0, faces -Y, left = +X.
# ---------------------------------------------------------------------------
def build_anatomical_bones() -> list[dict[str, Any]]:
    # Exact measured slice centroids from frontier_survivor.glb:
    sh = Vector((0.205, -0.062, 1.432))
    el = Vector((0.308, -0.058, 1.160))
    wr = Vector((0.368, -0.115, 0.930))
    kn = Vector((0.383, -0.142, 0.852))
    pip = Vector((0.386, -0.142, 0.802))
    tp = Vector((0.380, -0.140, 0.752))
    ua_mid = sh.lerp(el, 0.50)
    fa_mid = el.lerp(wr, 0.50)

    hip = Vector((0.106, -0.082, 0.885))
    knee = Vector((0.128, -0.080, 0.485))
    ank = Vector((0.142, -0.042, 0.112))
    ball = Vector((0.150, -0.158, 0.038))
    toe = Vector((0.158, -0.242, 0.032))
    th_mid = hip.lerp(knee, 0.52)

    specs = [
        ("root", None, Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.22, 0.0)), False, False),
        ("pelvis", "root", Vector((0.0, -0.088, 0.885)), Vector((0.0, -0.098, 1.005)), True, False),
        ("spine_01", "pelvis", Vector((0.0, -0.098, 1.005)), Vector((0.0, -0.102, 1.155)), True, False),
        ("spine_02", "spine_01", Vector((0.0, -0.102, 1.155)), Vector((0.0, -0.108, 1.315)), True, False),
        ("spine_03", "spine_02", Vector((0.0, -0.108, 1.315)), Vector((0.0, -0.105, 1.468)), True, False),
        ("backpack", "spine_02", Vector((0.0, 0.055, 1.120)), Vector((0.0, 0.215, 1.320)), True, False),
        ("neck", "spine_03", Vector((0.0, -0.105, 1.468)), Vector((0.0, -0.118, 1.565)), True, False),
        ("head", "neck", Vector((0.0, -0.118, 1.565)), Vector((0.0, -0.126, 1.785)), True, False),
        # Arms + Twist + Palm + 2-Joint Fist-Curl Fingers (mirrored _L / _R)
        ("clavicle_L", "spine_03", Vector((0.038, -0.095, 1.434)), sh, True, True),
        ("upperarm_L", "clavicle_L", sh, ua_mid, True, True),
        ("upperarm_twist_L", "upperarm_L", ua_mid, el, True, True),
        ("forearm_L", "upperarm_twist_L", el, fa_mid, True, True),
        ("forearm_twist_L", "forearm_L", fa_mid, wr, True, True),
        ("hand_L", "forearm_twist_L", wr, kn, True, True),
        ("fingers_01_L", "hand_L", kn, pip, True, True),
        ("fingers_02_L", "fingers_01_L", pip, tp, True, True),
        # Legs + Twist (mirrored _L / _R)
        ("thigh_L", "pelvis", hip, th_mid, True, True),
        ("thigh_twist_L", "thigh_L", th_mid, knee, True, True),
        ("shin_L", "thigh_twist_L", knee, ank, True, True),
        ("foot_L", "shin_L", ank, ball, True, True),
        ("toe_L", "foot_L", ball, toe, True, True),
    ]

    bones = []
    for name, parent, h, t, deform, mirror in specs:
        bones.append({"name": name, "parent": parent, "head": h.copy(), "tail": t.copy(), "deform": deform})
        if mirror:
            rn = name[:-2] + "_R"
            rp = (parent[:-2] + "_R") if (parent and parent.endswith("_L")) else parent
            bones.append(
                {
                    "name": rn,
                    "parent": rp,
                    "head": Vector((-h.x, h.y, h.z)),
                    "tail": Vector((-t.x, t.y, t.z)),
                    "deform": deform,
                }
            )
    return bones


def create_armature(bones: list[dict[str, Any]]) -> Any:
    arm_data = bpy.data.armatures.new("SurvivorRig")
    rig = bpy.data.objects.new("SurvivorRig", arm_data)
    bpy.context.scene.collection.objects.link(rig)
    select_only([rig])
    bpy.ops.object.mode_set(mode="EDIT")
    created = {}
    for b in bones:
        eb = arm_data.edit_bones.new(b["name"])
        eb.head = b["head"]
        eb.tail = b["tail"]
        eb.use_deform = b["deform"]
        if b["parent"]:
            parent = created[b["parent"]]
            eb.parent = parent
            eb.use_connect = (parent.tail - eb.head).length < 1e-4
        created[b["name"]] = eb
    bpy.ops.armature.calculate_roll(type="GLOBAL_NEG_Y")
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


# ---------------------------------------------------------------------------
# 2. Smooth Geodesic Heat + 2-Joint Fist Curl & Deltoid Sleeve Skinning
# ---------------------------------------------------------------------------
def skin_anatomical_survivor(mesh: Any, rig: Any, height: float) -> None:
    mesh.vertex_groups.clear()
    for mod in [m for m in mesh.modifiers if m.type == "ARMATURE"]:
        mesh.modifiers.remove(mod)

    select_only([mesh])
    bpy.ops.object.duplicate()
    proxy = bpy.context.view_layer.objects.active
    proxy.name = "skin_proxy"
    proxy.parent = None
    proxy.data.remesh_voxel_size = height / 190.0
    proxy.data.use_remesh_fix_poles = False
    bpy.ops.object.voxel_remesh()

    select_only([proxy, rig], active=rig)
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")

    transfer = mesh.modifiers.new("TransferWeights", "DATA_TRANSFER")
    transfer.object = proxy
    transfer.use_vert_data = True
    transfer.data_types_verts = {"VGROUP_WEIGHTS"}
    transfer.vert_mapping = "POLYINTERP_NEAREST"
    select_only([mesh])
    bpy.ops.object.datalayout_transfer(modifier=transfer.name)
    bpy.ops.object.modifier_apply(modifier=transfer.name)
    bpy.data.objects.remove(proxy, do_unlink=True)

    mesh.parent = rig
    arm_mod = mesh.modifiers.new("Armature", "ARMATURE")
    arm_mod.object = rig

    vg_by_name = {vg.name: vg for vg in mesh.vertex_groups}
    for b in rig.data.bones:
        if b.use_deform and b.name not in vg_by_name:
            vg_by_name[b.name] = mesh.vertex_groups.new(name=b.name)

    arm_L = {
        "clavicle_L", "upperarm_L", "upperarm_twist_L", "forearm_L",
        "forearm_twist_L", "hand_L", "fingers_01_L", "fingers_02_L",
    }
    arm_R = {
        "clavicle_R", "upperarm_R", "upperarm_twist_R", "forearm_R",
        "forearm_twist_R", "hand_R", "fingers_01_R", "fingers_02_R",
    }
    arm_all = arm_L | arm_R
    distal_arm = {
        "forearm_L", "forearm_twist_L", "hand_L", "fingers_01_L", "fingers_02_L",
        "forearm_R", "forearm_twist_R", "hand_R", "fingers_01_R", "fingers_02_R",
    }
    leg_L = {"thigh_L", "thigh_twist_L", "shin_L", "foot_L", "toe_L"}
    leg_R = {"thigh_R", "thigh_twist_R", "shin_R", "foot_R", "toe_R"}
    torso_all = {"pelvis", "spine_01", "spine_02", "spine_03", "backpack"}
    idx_to_name = {vg.index: vg.name for vg in mesh.vertex_groups}

    mw = mesh.matrix_world
    verts = mesh.data.vertices
    n_pack = 0

    for v in verts:
        co = mw @ v.co
        x, y, z = co.x, co.y, co.z
        w = {idx_to_name[g.group]: g.weight for g in v.groups if g.weight > 1e-5}

        # A) Backpack & Bedroll Core Lock
        if y > 0.015 and 0.80 <= z <= 1.52:
            pack_t = smoothstep(0.015, 0.048, y)
            if pack_t > 0.01:
                for bn in list(w.keys()):
                    if bn in arm_all or bn in leg_L or bn in leg_R:
                        w[bn] *= (1.0 - pack_t)
                if pack_t >= 0.85:
                    strap_top = smoothstep(1.30, 1.44, z) * 0.25
                    w = {"backpack": 0.78 - strap_top, "spine_02": 0.22, "spine_03": strap_top}
                    n_pack += 1
                else:
                    w["backpack"] = w.get("backpack", 0.0) + pack_t * 0.88

        # B) Hanging Arms, Solid Wrists & 2-Joint Articulated Fingers Isolation
        if 0.66 <= z <= 1.40 and y < 0.025:
            arm_inner_x = 0.212 + max(0.0, (1.36 - z) * 0.155)
            for side_sign, sfx, opp_arm in ((1.0, "L", arm_R), (-1.0, "R", arm_L)):
                sx = x * side_sign
                if sx > arm_inner_x:
                    arm_t = smoothstep(arm_inner_x, arm_inner_x + 0.032, sx)
                    for bn in list(w.keys()):
                        if bn in torso_all or bn in leg_L or bn in leg_R or bn in opp_arm:
                            w[bn] *= (1.0 - arm_t)
                    if z < 0.945 and sx > 0.285:
                        if z < 0.798:
                            # Distal phalanges -> curl back into palm for a tight fist!
                            t2 = smoothstep(0.808, 0.768, z)
                            w = {f"fingers_02_{sfx}": 0.35 + 0.65 * t2, f"fingers_01_{sfx}": 0.65 * (1.0 - t2)}
                        elif z < 0.852:
                            # Proximal phalanges (knuckles -> mid-finger)
                            t1 = smoothstep(0.860, 0.815, z)
                            w = {f"fingers_01_{sfx}": 0.30 + 0.70 * t1, f"hand_{sfx}": 0.70 * (1.0 - t1)}
                        else:
                            # Solid palm / metacarpals + smooth forearm_twist wrist blend
                            ht = smoothstep(0.945, 0.875, z)
                            w = {f"hand_{sfx}": 0.25 + 0.75 * ht, f"forearm_twist_{sfx}": 0.75 * (1.0 - ht)}

        # C) Balanced Shoulder Cap & Deltoid Transition (prevents pinching during high overhead throws & punches!)
        if z > 1.38 and abs(x) < 0.220 and y < 0.030:
            cap_z = smoothstep(1.38, 1.445, z)
            cap_x = smoothstep(0.220, 0.160, abs(x))
            cap_t = cap_z * (0.35 + 0.65 * cap_x)
            if cap_t > 0.02:
                clav_name = "clavicle_L" if x >= 0 else "clavicle_R"
                for bn in list(w.keys()):
                    if bn in ("upperarm_L", "upperarm_twist_L", "upperarm_R", "upperarm_twist_R") or bn in distal_arm:
                        w[bn] *= (1.0 - cap_t * 0.74)
                w[clav_name] = w.get(clav_name, 0.0) + cap_t * 0.65
                w["spine_03"] = w.get("spine_03", 0.0) + cap_t * 0.35

        if abs(x) < 0.275 and 0.68 <= z <= 1.46:
            core_t = smoothstep(0.275, 0.212, abs(x))
            for bn in list(w.keys()):
                if bn in distal_arm:
                    w[bn] *= (1.0 - core_t)
                if z < 1.24 and bn in ("upperarm_L", "upperarm_twist_L", "upperarm_R", "upperarm_twist_R"):
                    w[bn] *= (1.0 - core_t)

        # D) Strict Left/Right Leg Separation inside leg corridor (|x| < 0.285)
        if z < 0.85 and abs(x) < 0.285:
            if x > 0.012:
                sep = smoothstep(0.012, 0.034, x)
                for bn in list(w.keys()):
                    if bn in leg_R or bn in arm_all:
                        w[bn] *= (1.0 - sep)
            elif x < -0.012:
                sep = smoothstep(0.012, 0.034, -x)
                for bn in list(w.keys()):
                    if bn in leg_L or bn in arm_all:
                        w[bn] *= (1.0 - sep)

        # E) Head & Beanie Rigidity
        if z > 1.54 and abs(x) < 0.15:
            ht = smoothstep(1.54, 1.60, z)
            for bn in list(w.keys()):
                if bn not in ("head", "neck"):
                    w[bn] *= (1.0 - ht)
            w["head"] = w.get("head", 0.0) + ht * 1.25

        cleaned = [(k, val) for k, val in w.items() if val > 1e-4]
        if not cleaned:
            if z > 1.54:
                cleaned = [("head", 1.0)]
            elif z >= 0.66 and abs(x) >= 0.285 and y < 0.025:
                cleaned = [("hand_L" if x >= 0 else "hand_R", 1.0)]
            elif z > 0.86:
                cleaned = [("spine_02", 1.0)]
            else:
                cleaned = [("thigh_L" if x >= 0 else "thigh_R", 1.0)]
        cleaned.sort(key=lambda kv: kv[1], reverse=True)
        cleaned = cleaned[:4]
        tot = sum(val for _, val in cleaned)
        cleaned = [(k, val / tot) for k, val in cleaned]

        for g in list(v.groups):
            mesh.vertex_groups[g.group].remove([v.index])
        for bn, val in cleaned:
            vg_by_name[bn].add([v.index], val, "REPLACE")

    # 6-pass smooth across welded topology for organic shoulder/elbow/wrist/knuckle creases
    select_only([mesh])
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
    bpy.ops.object.vertex_group_smooth(group_select_mode="ALL", factor=0.46, repeat=6, expand=0.0)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    unweighted = sum(1 for v in verts if not any(g.weight > 0.001 for g in v.groups))
    max_inf = max((sum(1 for g in v.groups if g.weight > 0.001) for v in verts), default=0)
    print(f"QA_SKIN verts={len(verts)} unweighted={unweighted} max_inf={max_inf} pack_verts={n_pack}")
    if unweighted > 0 or max_inf > 4:
        fail(f"Skin QA failed: unweighted={unweighted} max_inf={max_inf}")


# ---------------------------------------------------------------------------
# 3. Full 3x3 Orthonormal Frame Retargeting Engine (RPM + UAL -> Survivor)
# ---------------------------------------------------------------------------
ARM_BASIS_BONES = {
    "upperarm_L", "upperarm_R",
    "forearm_L", "forearm_R",
    "hand_L", "hand_R",
    "fingers_01_L", "fingers_01_R",
    "fingers_02_L", "fingers_02_R",
}

RPM_MAP = {
    "pelvis": ("Hips", "Spine", False),
    "spine_01": ("Spine", "Spine1", False),
    "spine_02": ("Spine1", "Spine2", False),
    "spine_03": ("Spine2", "Neck", False),
    "neck": ("Neck", "Head", False),
    "head": ("Head", None, False),
    "clavicle_L": ("LeftShoulder", "LeftArm", False),
    "clavicle_R": ("RightShoulder", "RightArm", False),
    "upperarm_L": ("LeftArm", "LeftForeArm", True),
    "upperarm_R": ("RightArm", "RightForeArm", True),
    "forearm_L": ("LeftForeArm", "LeftHand", True),
    "forearm_R": ("RightForeArm", "RightHand", True),
    "hand_L": ("LeftHand", "LeftHandMiddle1", True),
    "hand_R": ("RightHand", "RightHandMiddle1", True),
    "fingers_01_L": ("LeftHandMiddle1", "LeftHandMiddle2", True),
    "fingers_01_R": ("RightHandMiddle1", "RightHandMiddle2", True),
    "fingers_02_L": ("LeftHandMiddle2", "LeftHandMiddle3", True),
    "fingers_02_R": ("RightHandMiddle2", "RightHandMiddle3", True),
    "thigh_L": ("LeftUpLeg", "LeftLeg", True),
    "thigh_R": ("RightUpLeg", "RightLeg", True),
    "shin_L": ("LeftLeg", "LeftFoot", True),
    "shin_R": ("RightLeg", "RightFoot", True),
    "foot_L": ("LeftFoot", "LeftToeBase", True),
    "foot_R": ("RightFoot", "RightToeBase", True),
    "toe_L": ("LeftToeBase", "LeftToe_End", True),
    "toe_R": ("RightToeBase", "RightToe_End", True),
}

UAL_MAP = {
    "pelvis": ("DEF-hips", False),
    "spine_01": ("DEF-spine.001", False),
    "spine_02": ("DEF-spine.002", False),
    "spine_03": ("DEF-spine.003", False),
    "neck": ("DEF-neck", False),
    "head": ("DEF-head", False),
    "clavicle_L": ("DEF-shoulder.L", False),
    "clavicle_R": ("DEF-shoulder.R", False),
    "upperarm_L": ("DEF-upper_arm.L", True),
    "upperarm_R": ("DEF-upper_arm.R", True),
    "forearm_L": ("DEF-forearm.L", True),
    "forearm_R": ("DEF-forearm.R", True),
    "hand_L": ("DEF-hand.L", True),
    "hand_R": ("DEF-hand.R", True),
    "fingers_01_L": ("DEF-f_middle.01.L", True),
    "fingers_01_R": ("DEF-f_middle.01.R", True),
    "fingers_02_L": ("DEF-f_middle.02.L", True),
    "fingers_02_R": ("DEF-f_middle.02.R", True),
    "thigh_L": ("DEF-thigh.L", True),
    "thigh_R": ("DEF-thigh.R", True),
    "shin_L": ("DEF-shin.L", True),
    "shin_R": ("DEF-shin.R", True),
    "foot_L": ("DEF-foot.L", True),
    "foot_R": ("DEF-foot.R", True),
    "toe_L": ("DEF-toe.L", True),
    "toe_R": ("DEF-toe.R", True),
}


def sample_rpm_clip(
    clip_path: str, tpose_rs0: dict, tpose_ps0: dict, tpose_hips_z: float
) -> tuple[list[dict[str, Matrix]], list[Vector], dict[str, Vector], dict[str, Matrix], float]:
    before_objs = set(bpy.data.objects)
    before_acts = set(bpy.data.actions)
    imported = import_model(clip_path)
    nodes = {o.name: o for o in imported}
    new_acts = [a for a in bpy.data.actions if a not in before_acts]
    if not new_acts:
        fail(f"No action found in {clip_path}")
    act = new_acts[0]
    f0 = int(round(act.frame_range[0]))
    f1 = int(round(act.frame_range[1]))

    us0 = {}
    bs0 = {}
    for tname, (sname, schild, align_shaft) in RPM_MAP.items():
        if align_shaft and schild and sname in tpose_ps0 and schild in tpose_ps0:
            u = (tpose_ps0[schild] - tpose_ps0[sname]).normalized()
            us0[tname] = u
            if tname in ARM_BASIS_BONES:
                # In RPM T-pose, thumb/anterior edge points strictly forward (-Y)
                bs0[tname] = make_orthonormal_basis(u, Vector((0.0, -1.0, 0.0)))

    frames_rot = []
    frames_hips = []
    scene = bpy.context.scene
    for f in range(f0, f1 + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        f_rot = {}
        for tname, (sname, _schild, _align) in RPM_MAP.items():
            if sname in nodes and sname in tpose_rs0:
                r_cur = nodes[sname].matrix_world.to_3x3().normalized()
                f_rot[tname] = r_cur @ tpose_rs0[sname].inverted()
        h_pos = nodes["Hips"].matrix_world.translation.copy()
        frames_hips.append(h_pos)
        frames_rot.append(f_rot)

    for o in list(bpy.data.objects):
        if o not in before_objs:
            bpy.data.objects.remove(o, do_unlink=True)
    for a in new_acts:
        bpy.data.actions.remove(a)

    return frames_rot, frames_hips, us0, bs0, tpose_hips_z


def sample_ual_clips(
    ual_path: str, action_names: list[str]
) -> dict[str, tuple[list[dict[str, Matrix]], list[Vector], dict[str, Vector], dict[str, Matrix], float]]:
    before_objs = set(bpy.data.objects)
    before_acts = set(bpy.data.actions)
    imported = import_model(ual_path)
    ual_rig = next((o for o in imported if o.type == "ARMATURE"), None)
    if ual_rig is None:
        fail("No Armature in UAL gltf")
    bpy.context.view_layer.update()
    mw = ual_rig.matrix_world
    mw3 = mw.to_3x3().normalized()

    rs0 = {}
    us0 = {}
    bs0 = {}
    for tname, (sname, align_shaft) in UAL_MAP.items():
        b = ual_rig.data.bones.get(sname)
        if b:
            rs0[tname] = (mw3 @ b.matrix_local.to_3x3()).normalized()
            if align_shaft:
                u = ((mw @ b.tail_local) - (mw @ b.head_local)).normalized()
                us0[tname] = u
                if tname in ARM_BASIS_BONES:
                    bs0[tname] = make_orthonormal_basis(u, Vector((0.0, -1.0, 0.0)))
    hips_rest_z = (mw @ ual_rig.data.bones["DEF-hips"].head_local).z

    results = {}
    scene = bpy.context.scene
    ual_rig.animation_data_create()
    for aname in action_names:
        act = bpy.data.actions.get(aname)
        if not act:
            fail(f"UAL action not found: {aname}")
        ual_rig.animation_data.action = act
        f0 = int(round(act.frame_range[0]))
        f1 = int(round(act.frame_range[1]))
        frames_rot = []
        frames_hips = []
        for f in range(f0, f1 + 1):
            scene.frame_set(f)
            bpy.context.view_layer.update()
            f_rot = {}
            for tname, (sname, _align) in UAL_MAP.items():
                pb = ual_rig.pose.bones.get(sname)
                if pb and tname in rs0:
                    r_cur = (mw3 @ pb.matrix.to_3x3()).normalized()
                    f_rot[tname] = r_cur @ rs0[tname].inverted()
            h_pos = (mw @ ual_rig.pose.bones["DEF-hips"].head).copy()
            frames_hips.append(h_pos)
            frames_rot.append(f_rot)
        results[aname] = (frames_rot, frames_hips, us0, bs0, hips_rest_z)

    for o in list(bpy.data.objects):
        if o not in before_objs:
            bpy.data.objects.remove(o, do_unlink=True)
    for a in list(bpy.data.actions):
        if a not in before_acts:
            bpy.data.actions.remove(a)

    return results


def measure_lowest_sole_z(rig: Any) -> float:
    bpy.context.view_layer.update()
    mw = rig.matrix_world
    min_z = float("inf")
    for bname in ("foot_L", "toe_L", "foot_R", "toe_R"):
        pb = rig.pose.bones.get(bname)
        if pb:
            hz = (mw @ pb.head).z
            tz = (mw @ pb.tail).z
            min_z = min(min_z, hz - 0.038, tz - 0.030)
    return min_z


def compute_limb_align(bname: str, rest_u: dict, rest_b: dict, us0: dict, bs0: dict) -> Matrix:
    """Exact 3x3 basis alignment for arms/hands/fingers, shortest-arc swing for legs."""
    if bname in bs0 and bname in rest_b:
        return bs0[bname] @ rest_b[bname].transposed()
    if bname in us0 and bname in rest_u:
        return swing_matrix(rest_u[bname], us0[bname])
    return Matrix.Identity(3)


def apply_boxer_fist_curl(w_hand: Matrix, rest_b: dict, side: str, clench: float) -> tuple[Matrix, Matrix]:
    """Curl fingers_01 and fingers_02 cleanly into the palm for a compact, flat-knuckle boxer fist!"""
    b_f1 = rest_b[f"fingers_01_{side}"]
    b_f2 = rest_b[f"fingers_02_{side}"]
    b_hand_cur = w_hand @ rest_b[f"hand_{side}"]
    u_shaft = Vector((b_hand_cur[0][0], b_hand_cur[1][0], b_hand_cur[2][0])).normalized()
    u_cross = Vector((b_hand_cur[0][2], b_hand_cur[1][2], b_hand_cur[2][2])).normalized()
    palm_in = u_cross if side == "L" else (-u_cross)
    flex_axis = u_shaft.cross(palm_in).normalized()
    # Moderate 54 / 108 deg curl tucks the sculpted mitt into a tight compact fist without hooking downward
    q1 = Quaternion(flex_axis, math.radians(54.0 * clench)).to_matrix()
    q2 = Quaternion(flex_axis, math.radians(108.0 * clench)).to_matrix()
    b1_cur = q1 @ b_hand_cur
    b2_cur = q2 @ b_hand_cur
    return b1_cur @ b_f1.transposed(), b2_cur @ b_f2.transposed()


def apply_retargeted_frame(
    rig: Any,
    rest_m: dict,
    rest_u: dict,
    rest_b: dict,
    f_rot: dict,
    us0: dict,
    bs0: dict,
    hips_offset: Vector,
    fist_clench: tuple[float, float] = (0.0, 0.0),
    lock_punch_wrists: bool = False,
) -> None:
    """Apply world-space retargeted pose to our 34-bone twist rig with collinear twist split & 3D basis lock!"""
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)

    w_target = {}
    for bname in ("pelvis", "spine_01", "spine_02", "spine_03", "neck", "head"):
        w_target[bname] = f_rot.get(bname, Matrix.Identity(3))
    w_target["backpack"] = w_target["spine_02"]

    # First evaluate upperarm full world orientations so clavicles can apply adaptive scapulohumeral follow!
    ua_full = {}
    ua_shaft = {}
    for side, flare_deg in (("L", -3.8), ("R", 3.8)):
        bname = f"upperarm_{side}"
        wd = f_rot.get(bname, Matrix.Identity(3))
        align = compute_limb_align(bname, rest_u, rest_b, us0, bs0)
        fw = wd @ align
        ns = (fw @ rest_u[bname]).normalized()
        # Apply gentle outward pocket-clearance flare ONLY when arms hang low (never distort high punches/throws!)
        low_t = smoothstep(-0.35, -0.82, ns.z)
        if low_t > 0.01:
            flare = Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(flare_deg * low_t)).to_matrix()
            fw = flare @ fw
            ns = (fw @ rest_u[bname]).normalized()
        ua_full[side] = fw
        ua_shaft[side] = ns

    # Clavicles: adaptive scapulohumeral follow (0.55 when arms hang relaxed, ramping to 0.85 when arms elevate/punch!)
    for side in ("L", "R"):
        bname = f"clavicle_{side}"
        wd = f_rot.get(bname, Matrix.Identity(3))
        elev = smoothstep(-0.55, 0.15, ua_shaft[side].z)
        reach_fwd = smoothstep(-0.25, -0.80, ua_shaft[side].y)
        clav_follow = 0.55 + 0.30 * max(elev, reach_fwd)
        q_clav = Quaternion((1.0, 0.0, 0.0, 0.0)).slerp(wd.to_quaternion().normalized(), clav_follow)
        w_target[bname] = q_clav.to_matrix()

    # Collinear twist-split limb segments: upperarm, forearm, thigh!
    for side in ("L", "R"):
        prox_ua, dist_ua, _ = split_collinear_twist(ua_full[side], rest_u[f"upperarm_{side}"], 0.55)
        w_target[f"upperarm_{side}"] = prox_ua
        w_target[f"upperarm_twist_{side}"] = dist_ua

        fa_name = f"forearm_{side}"
        wd_fa = f_rot.get(fa_name, Matrix.Identity(3))
        full_fa = wd_fa @ compute_limb_align(fa_name, rest_u, rest_b, us0, bs0)
        prox_fa, dist_fa, _ = split_collinear_twist(full_fa, rest_u[fa_name], 0.60)
        w_target[fa_name] = prox_fa
        w_target[f"forearm_twist_{side}"] = dist_fa

        th_name = f"thigh_{side}"
        wd_th = f_rot.get(th_name, Matrix.Identity(3))
        full_th = wd_th @ compute_limb_align(th_name, rest_u, rest_b, us0, bs0)
        prox_th, dist_th, _ = split_collinear_twist(full_th, rest_u[th_name], 0.45)
        w_target[th_name] = prox_th
        w_target[f"thigh_twist_{side}"] = dist_th

    # Lower legs & feet
    for bname in ("shin_L", "shin_R", "foot_L", "foot_R", "toe_L", "toe_R"):
        wd = f_rot.get(bname, Matrix.Identity(3))
        w_target[bname] = wd @ compute_limb_align(bname, rest_u, rest_b, us0, bs0)

    # Hands & 2-Joint Articulated Fingers (with optional boxer wrist alignment & clenched fist curl!)
    clench_L, clench_R = fist_clench
    for side, clench in (("L", clench_L), ("R", clench_R)):
        hname = f"hand_{side}"
        wd_h = f_rot.get(hname, Matrix.Identity(3))
        raw_hand_w = wd_h @ compute_limb_align(hname, rest_u, rest_b, us0, bs0)

        if lock_punch_wrists and clench > 0.05:
            # Align wrist solidly with forearm_twist shaft, pronating extended strikes palm-down for flat top knuckles!
            fa_cur_b = w_target[f"forearm_twist_{side}"] @ rest_b[f"forearm_{side}"]
            fa_shaft = Vector((fa_cur_b[0][0], fa_cur_b[1][0], fa_cur_b[2][0])).normalized()
            # When arm extends forward (-Y), pronate thumb inward (+X for R, -X for L) with slight +4 deg boxer wrist lift
            ext_fwd = smoothstep(-0.35, -0.82, fa_shaft.y)
            if ext_fwd > 0.05:
                inward_thumb = Vector((1.0 if side == "R" else -1.0, 0.0, 0.18)).normalized()
                lifted_shaft = (fa_shaft + Vector((0.0, 0.0, 0.07 * ext_fwd))).normalized()
                pronated_b = make_orthonormal_basis(lifted_shaft, inward_thumb)
                locked_hand_w = pronated_b @ rest_b[hname].transposed()
                # Also blend forearm_twist subtly toward pronated roll so wrist & forearm form one seamless line
                pronated_fa_w = make_orthonormal_basis(fa_shaft, inward_thumb) @ rest_b[f"forearm_{side}"].transposed()
                qfa0 = w_target[f"forearm_twist_{side}"].to_quaternion().normalized()
                qfa1 = pronated_fa_w.to_quaternion().normalized()
                if qfa0.dot(qfa1) < 0:
                    qfa1 = -qfa1
                w_target[f"forearm_twist_{side}"] = qfa0.slerp(qfa1, 0.65 * ext_fwd * clench).to_matrix()
            else:
                locked_hand_w = fa_cur_b @ rest_b[hname].transposed()
            qh = raw_hand_w.to_quaternion().normalized()
            ql = locked_hand_w.to_quaternion().normalized()
            if qh.dot(ql) < 0:
                ql = -ql
            w_target[hname] = qh.slerp(ql, min(1.0, clench * 0.94)).to_matrix()
        else:
            w_target[hname] = raw_hand_w

        f1_name = f"fingers_01_{side}"
        f2_name = f"fingers_02_{side}"
        raw_f1 = f_rot.get(f1_name, Matrix.Identity(3)) @ compute_limb_align(f1_name, rest_u, rest_b, us0, bs0)
        raw_f2 = f_rot.get(f2_name, Matrix.Identity(3)) @ compute_limb_align(f2_name, rest_u, rest_b, us0, bs0)

        if clench > 0.02:
            fist_f1, fist_f2 = apply_boxer_fist_curl(w_target[hname], rest_b, side, 1.0)
            for fname, raw_fw, fist_fw in ((f1_name, raw_f1, fist_f1), (f2_name, raw_f2, fist_f2)):
                qa = raw_fw.to_quaternion().normalized()
                qb = fist_fw.to_quaternion().normalized()
                if qa.dot(qb) < 0:
                    qb = -qb
                w_target[fname] = qa.slerp(qb, clench).to_matrix()
        else:
            w_target[f1_name] = raw_f1
            w_target[f2_name] = raw_f2

    # Hierarchical local basis assignment
    for b in rig.data.bones:
        bname = b.name
        if bname == "root" or bname not in w_target:
            continue
        pb = rig.pose.bones[bname]
        w_cur = w_target[bname]
        p_bone = b.parent
        w_par = w_target.get(p_bone.name, Matrix.Identity(3)) if p_bone else Matrix.Identity(3)
        m0 = rest_m[bname]
        local_rot = m0.inverted() @ w_par.inverted() @ w_cur @ m0
        pb.rotation_quaternion = local_rot.to_quaternion().normalized()
        if bname == "pelvis":
            pb.location = m0.inverted() @ hips_offset


def build_overhand_throw_clip(
    pc_rot: list,
    pc_hips: list,
    pc_us0: dict,
    pc_bs0: dict,
    rest_u: dict,
    rest_b: dict,
    src_hips_rest_z: float,
) -> tuple[list[dict[str, Matrix]], list[Vector], dict, dict, float, list[tuple[float, float]]]:
    """Build a full-body kinetic-chain overhand bottle throw (24 frames) layered over real MoCap
    Punch_Cross stepping/heel-pivoting lower-body footwork + exact 3x3 orthonormal arm/hand bases!"""
    n = min(24, len(pc_rot))

    # Pre-bake real MoCap lower-body & base stance aligned into target space (us0={}, bs0={})
    aligned_pc = []
    for i in range(n):
        fr = {}
        for bn, m in pc_rot[i].items():
            fr[bn] = m @ compute_limb_align(bn, rest_u, rest_b, pc_us0, pc_bs0)
        aligned_pc.append(fr)

    # Keyframes: (u, upper_blend, add_pelvis_yaw, spine_yaw, spine_pitch, clav_R_elev,
    #             ua_R_dir, ua_R_rad, fa_R_dir, fa_R_rad, hd_R_dir, hd_R_rad,
    #             ua_L_dir, ua_L_rad, fa_L_dir, fa_L_rad, grip_R)
    # World convention: -Y = forward, +Z = up, +X = survivor's left, -X = survivor's right.
    kfs = [
        # u=0.00: Athletic ready stance
        (0.00, 0.00, 0.0, 0.0, 0.0, 0.0,
         None, None, None, None, None, None, None, None, None, None, 0.35),
        # u=0.16: Quick gather from belt pouch — right hand grips bottle at right hip as torso coils
        (0.16, 0.92, -12.0, -18.0, 6.0, 2.0,
         Vector((-0.44, +0.20, -0.87)), Vector((0.0, -1.0, 0.0)),
         Vector((-0.24, -0.62, -0.75)), Vector((+0.25, -0.65, +0.72)),
         Vector((-0.20, -0.70, -0.68)), Vector((+0.25, -0.60, +0.76)),
         Vector((+0.34, -0.45, -0.82)), Vector((0.0, -0.85, +0.52)),
         Vector((+0.12, -0.86, -0.50)), Vector((-0.20, -0.45, +0.87)),
         0.85),
        # u=0.36: Athletic Ear-Level 3/4 Wind-up — crouched forward (+7 deg), coiled right (-38 deg),
        #         right elbow pulled back behind shoulder, bottle cocked beside right ear (never above head!),
        #         left lead arm pointing toward target!
        (0.36, 1.00, -18.0, -38.0, 7.0, 8.0,
         Vector((-0.74, +0.66, -0.12)), Vector((+0.24, +0.42, +0.87)),
         Vector((-0.20, +0.46, +0.86)), Vector((+0.90, -0.22, +0.36)),
         Vector((-0.14, +0.40, +0.90)), Vector((+0.92, -0.18, +0.35)),
         Vector((+0.28, -0.82, -0.50)), Vector((-0.15, -0.48, +0.86)),
         Vector((+0.05, -0.96, +0.27)), Vector((-0.12, +0.27, +0.95)),
         0.90),
        # u=0.52: Explosive 3/4 Whip & Bottle Release — hips & rear heel fire, chest drives forward (+16 deg),
        #         right arm whips straight downrange at eye level with clean straight wrist & open fingers!
        (0.52, 1.00, 10.0, 24.0, 16.0, 10.0,
         Vector((-0.20, -0.96, +0.18)), Vector((+0.88, -0.16, +0.44)),
         Vector((-0.06, -0.99, +0.10)), Vector((+0.94, -0.04, +0.34)),
         Vector((-0.04, -0.99, +0.02)), Vector((+0.96, -0.02, +0.28)),
         Vector((+0.30, +0.24, -0.92)), Vector((-0.10, -0.94, -0.32)),
         Vector((-0.10, -0.78, -0.62)), Vector((-0.15, -0.60, +0.78)),
         0.00),
        # u=0.74: Natural Diagonal Follow-Through Across Left Hip — right arm sweeps past left thigh
        (0.74, 0.90, 10.0, 28.0, 14.0, -4.0,
         Vector((+0.22, -0.74, -0.63)), Vector((+0.82, +0.42, -0.38)),
         Vector((+0.48, -0.52, -0.71)), Vector((+0.78, +0.52, +0.34)),
         Vector((+0.46, -0.48, -0.75)), Vector((+0.80, +0.50, +0.33)),
         Vector((+0.24, +0.18, -0.95)), Vector((-0.08, -0.96, -0.25)),
         Vector((+0.06, -0.52, -0.85)), Vector((-0.12, -0.84, +0.53)),
         0.15),
        # u=1.00: Smooth athletic recovery back to stance
        (1.00, 0.00, 0.0, 0.0, 0.0, 0.0,
         None, None, None, None, None, None, None, None, None, None, 0.25),
    ]

    def build_arm_rot(bname: str, shaft_v: Vector, rad_v: Vector) -> Matrix:
        b_des = make_orthonormal_basis(shaft_v, rad_v)
        return b_des @ rest_b[bname].transposed()

    frames_rot = []
    frames_hips = []
    grip_curve = []

    for i in range(n):
        u = i / (n - 1)
        seg = 0
        for s in range(len(kfs) - 1):
            if kfs[s][0] <= u <= kfs[s + 1][0]:
                seg = s
                break
        k0 = kfs[seg]
        k1 = kfs[seg + 1]
        t = smoothstep(0.0, 1.0, (u - k0[0]) / max(1e-5, k1[0] - k0[0]))

        base_fr = aligned_pc[i]

        def eval_kf(k: tuple) -> tuple[dict[str, Matrix], float]:
            (_ku, blend, pyaw, syaw, spitch, celev,
             uar, uar_r, far, far_r, hdr, hdr_r, ual, ual_r, fal, fal_r, grip) = k
            if blend <= 1e-4:
                return dict(base_fr), grip
            r = dict(base_fr)
            q_pelv = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(pyaw))
            q_sp1 = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.34)) @ Quaternion(
                Vector((1.0, 0.0, 0.0)), math.radians(spitch * 0.34)
            )
            q_sp2 = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.70)) @ Quaternion(
                Vector((1.0, 0.0, 0.0)), math.radians(spitch * 0.70)
            )
            q_sp3 = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw)) @ Quaternion(
                Vector((1.0, 0.0, 0.0)), math.radians(spitch)
            )

            r["pelvis"] = q_pelv.to_matrix() @ base_fr["pelvis"]
            r["spine_01"] = q_sp1.to_matrix() @ r["pelvis"]
            r["spine_02"] = q_sp2.to_matrix() @ r["pelvis"]
            r["spine_03"] = q_sp3.to_matrix() @ r["pelvis"]
            # Eyes & head stay locked forward (-Y) on the target!
            r["neck"] = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.28)).to_matrix()
            r["head"] = Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(max(-4.0, spitch * 0.25))).to_matrix()

            q_clav_r = Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(celev)) @ Quaternion(
                Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.65)
            )
            r["clavicle_R"] = q_clav_r.to_matrix()
            r["clavicle_L"] = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.45)).to_matrix()

            r["upperarm_R"] = build_arm_rot("upperarm_R", uar, uar_r)
            r["forearm_R"] = build_arm_rot("forearm_R", far, far_r)
            r["hand_R"] = build_arm_rot("hand_R", hdr, hdr_r)
            r["fingers_01_R"] = build_arm_rot("fingers_01_R", hdr, hdr_r)
            r["fingers_02_R"] = build_arm_rot("fingers_02_R", hdr, hdr_r)

            r["upperarm_L"] = build_arm_rot("upperarm_L", ual, ual_r)
            r["forearm_L"] = build_arm_rot("forearm_L", fal, fal_r)
            r["hand_L"] = build_arm_rot("hand_L", fal, fal_r)
            r["fingers_01_L"] = build_arm_rot("fingers_01_L", fal, fal_r)
            r["fingers_02_L"] = build_arm_rot("fingers_02_L", fal, fal_r)

            if blend < 0.999:
                mixed = dict(base_fr)
                for bn in r:
                    qa = base_fr.get(bn, Matrix.Identity(3)).to_quaternion().normalized()
                    qb = r[bn].to_quaternion().normalized()
                    if qa.dot(qb) < 0:
                        qb = -qb
                    mixed[bn] = qa.slerp(qb, blend).to_matrix()
                return mixed, grip
            return r, grip

        r0, g0 = eval_kf(k0)
        r1, g1 = eval_kf(k1)
        fr_out = {}
        for bn in set(r0.keys()) | set(r1.keys()):
            qa = r0.get(bn, Matrix.Identity(3)).to_quaternion().normalized()
            qb = r1.get(bn, Matrix.Identity(3)).to_quaternion().normalized()
            if qa.dot(qb) < 0:
                qb = -qb
            fr_out[bn] = qa.slerp(qb, t).to_matrix()
        frames_rot.append(fr_out)
        frames_hips.append(pc_hips[i].copy())
        grip_curve.append((0.25, g0 + (g1 - g0) * t))

    return frames_rot, frames_hips, {}, {}, src_hips_rest_z, grip_curve


# ---------------------------------------------------------------------------
# 3b. Canonical Hand Tool Grip Basis & Kinetic-Chain Tool Swings (Axe / Pickaxe)
# ---------------------------------------------------------------------------
def canonical_tool_grip_transform() -> tuple[Vector, Matrix]:
    """Return canonical tool grip (offset, rot_3x3) in hand_R bone-local space.

    Canonical tools (felling_axe.glb, pickaxe.glb) have:
      - Origin (0, 0, 0) at lower handle grip center inside the right palm
      - Local +Y = up along the handle shaft toward the head (~0.76 m)
      - Local -Z = cutting blade edge / sharp pickaxe point (forward strike direction)
      - Local +X = flat right face of blade
    """
    offset = Vector((0.0, 0.052, 0.0))
    tilt_rad = math.radians(44.0)
    tool_x0 = Vector((0.0, 0.0, 1.0))
    tool_y0 = Vector((-math.cos(tilt_rad), -math.sin(tilt_rad), 0.0)).normalized()
    tool_z0 = tool_x0.cross(tool_y0).normalized()
    # Rotate +10 deg around tool_Z so tool_Y tilts slightly inward (-Z_bone -> +X_world in idle/walk),
    # keeping tools cleanly upright beside the right thigh while clearing the forearm/sleeve.
    inward_rad = math.radians(10.0)
    ci, si = math.cos(inward_rad), math.sin(inward_rad)
    tool_x = (tool_x0 * ci + tool_y0 * si).normalized()
    tool_y = (-tool_x0 * si + tool_y0 * ci).normalized()
    tool_z = tool_x.cross(tool_y).normalized()
    rot_m = Matrix((
        (tool_x.x, tool_y.x, tool_z.x),
        (tool_x.y, tool_y.y, tool_z.y),
        (tool_x.z, tool_y.z, tool_z.z),
    ))
    return offset, rot_m


def _threejs_intrinsic_euler_xyz(rot_m: Matrix) -> tuple[float, float, float]:
    """Decompose 3x3 rotation matrix R = Rx(ex) @ Ry(ey) @ Rz(ez) (Three.js default Euler 'XYZ')."""
    ey = math.asin(max(-1.0, min(1.0, float(rot_m[0][2]))))
    if abs(math.cos(ey)) > 1e-6:
        ex = math.atan2(float(-rot_m[1][2]), float(rot_m[2][2]))
        ez = math.atan2(float(-rot_m[0][1]), float(rot_m[0][0]))
    else:
        ex = math.atan2(float(rot_m[2][1]), float(rot_m[1][1]))
        ez = 0.0
    return ex, ey, ez


def log_canonical_tool_grip() -> None:
    """Print exact canonical hand_R tool grip transform in Blender bone-local AND Three.js glTF space."""
    offset, rot_m = canonical_tool_grip_transform()
    b_euler = rot_m.to_euler("XYZ")
    b_quat = rot_m.to_quaternion().normalized()
    # Blender glTF export_yup=True applies a single rigid -90 deg X root rotation to the armature,
    # keeping every bone-local frame (X_bone, Y_bone, Z_bone) and child local transform on hand_R
    # identical in Three.js glTF space; Three.js uses intrinsic Euler('XYZ') and (x, y, z, w) quats.
    t_ex, t_ey, t_ez = _threejs_intrinsic_euler_xyz(rot_m)
    print(
        "TOOL_GRIP_BLENDER_HAND_R "
        f"offset=({offset.x:.6f}, {offset.y:.6f}, {offset.z:.6f}) "
        f"euler_xyz=({b_euler.x:.6f}, {b_euler.y:.6f}, {b_euler.z:.6f}) "
        f"quat_wxyz=({b_quat.w:.6f}, {b_quat.x:.6f}, {b_quat.y:.6f}, {b_quat.z:.6f})"
    )
    print(
        "TOOL_GRIP_THREEJS_GLTF_HAND_R "
        f"pos=({offset.x:.6f}, {offset.y:.6f}, {offset.z:.6f}) "
        f"euler_xyz=({t_ex:.6f}, {t_ey:.6f}, {t_ez:.6f}) "
        f"quat_xyzw=({b_quat.x:.6f}, {b_quat.y:.6f}, {b_quat.z:.6f}, {b_quat.w:.6f})"
    )


def _slerp_mat(m0: Matrix, m1: Matrix, t: float) -> Matrix:
    """Shortest-arc quaternion slerp between two 3x3 rotation matrices."""
    q0 = m0.to_quaternion().normalized()
    q1 = m1.to_quaternion().normalized()
    if q0.dot(q1) < 0.0:
        q1 = -q1
    return q0.slerp(q1, t).to_matrix()


def _extract_z_yaw_rad(rot_m: Matrix) -> float:
    """Extract world +Z yaw angle (rad, + = left/+X, - = right/-X) for a forward (-Y) character."""
    fwd = rot_m @ Vector((0.0, -1.0, 0.0))
    if fwd.x * fwd.x + fwd.y * fwd.y < 1e-8:
        return 0.0
    return math.atan2(float(fwd.x), float(-fwd.y))


def _eval_piecewise_warp(u: float, warp_pts: list[tuple[float, float]]) -> float:
    """Piecewise-linear timeline remap mapping output normalized u in [0, 1] to source u_src in [0, 1]."""
    if u <= warp_pts[0][0]:
        return warp_pts[0][1]
    for s in range(len(warp_pts) - 1):
        u0, s0 = warp_pts[s]
        u1, s1 = warp_pts[s + 1]
        if u0 <= u <= u1:
            frac = (u - u0) / max(1e-6, u1 - u0)
            return s0 + (s1 - s0) * frac
    return warp_pts[-1][1]


def _resample_aligned_mocap(
    src_rot: list,
    src_hips: list,
    src_us0: dict,
    src_bs0: dict,
    rest_u: dict,
    rest_b: dict,
    n_out: int,
    warp_pts: list[tuple[float, float]],
    lunge_scale: float = 1.0,
) -> tuple[list[dict[str, Matrix]], list[Vector]]:
    """Pre-align and smoothly resample an optical MoCap clip across [0, 1] onto n_out frames."""
    n_src = len(src_rot)
    if n_src < 2:
        fail(f"Source MoCap clip too short to resample: {n_src}")

    aligned_src: list[dict[str, Matrix]] = []
    for i in range(n_src):
        fr: dict[str, Matrix] = {}
        for bn, m in src_rot[i].items():
            fr[bn] = m @ compute_limb_align(bn, rest_u, rest_b, src_us0, src_bs0)
        aligned_src.append(fr)

    base0 = aligned_src[0]
    hips0 = src_hips[0]
    out_rot: list[dict[str, Matrix]] = []
    out_hips: list[Vector] = []

    for i in range(n_out):
        u = i / max(1, n_out - 1)
        u_src = max(0.0, min(1.0, _eval_piecewise_warp(u, warp_pts)))
        f_pos = u_src * (n_src - 1)
        i0 = int(math.floor(f_pos))
        i1 = min(n_src - 1, i0 + 1)
        ft = f_pos - i0

        fr_i: dict[str, Matrix] = {}
        r0 = aligned_src[i0]
        r1 = aligned_src[i1]
        for bn in r0:
            m_interp = _slerp_mat(r0[bn], r1.get(bn, r0[bn]), ft)
            if lunge_scale < 0.999 and bn in base0:
                m_interp = _slerp_mat(base0[bn], m_interp, lunge_scale)
            fr_i[bn] = m_interp

        h_interp = src_hips[i0].lerp(src_hips[i1], ft)
        if lunge_scale < 0.999:
            h_interp = hips0.lerp(h_interp, lunge_scale)

        out_rot.append(fr_i)
        out_hips.append(h_interp)

    return out_rot, out_hips


def _build_tool_swing_clip(
    src_rot: list,
    src_hips: list,
    src_us0: dict,
    src_bs0: dict,
    rest_u: dict,
    rest_b: dict,
    src_hips_rest_z: float,
    n_frames: int,
    warp_pts: list[tuple[float, float]],
    lunge_scale: float,
    pelvis_yaw_mix: float,
    kfs: list[tuple],
) -> tuple[list[dict[str, Matrix]], list[Vector], dict, dict, float, list[tuple[float, float]]]:
    """Layer full-body kinetic-chain tool swing biomechanics over real optical MoCap lower-body footwork."""
    base_rots, base_hips = _resample_aligned_mocap(
        src_rot, src_hips, src_us0, src_bs0, rest_u, rest_b, n_frames, warp_pts, lunge_scale
    )

    def build_arm_rot(bname: str, shaft_v: Vector, rad_v: Vector) -> Matrix:
        b_des = make_orthonormal_basis(shaft_v, rad_v)
        return b_des @ rest_b[bname].transposed()

    frames_rot: list[dict[str, Matrix]] = []
    frames_hips: list[Vector] = []
    grip_curve: list[tuple[float, float]] = []

    for i in range(n_frames):
        u = i / max(1, n_frames - 1)
        seg = 0
        for s in range(len(kfs) - 1):
            if kfs[s][0] <= u <= kfs[s + 1][0]:
                seg = s
                break
        k0 = kfs[seg]
        k1 = kfs[seg + 1]
        t = smoothstep(0.0, 1.0, (u - k0[0]) / max(1e-5, k1[0] - k0[0]))

        base_fr = base_rots[i]

        def eval_kf(k: tuple) -> tuple[dict[str, Matrix], float, float]:
            (
                _ku,
                pyaw,
                ppitch,
                syaw,
                spitch,
                celev,
                uar,
                uar_r,
                far,
                far_r,
                hdr,
                hdr_r,
                ual,
                ual_r,
                fal,
                fal_r,
                grip_l,
                grip_r,
            ) = k
            r = dict(base_fr)
            base_pelvis = base_fr.get("pelvis", Matrix.Identity(3))
            base_pyaw = _extract_z_yaw_rad(base_pelvis)
            pelvis_pr = Quaternion(Vector((0.0, 0.0, 1.0)), -base_pyaw).to_matrix() @ base_pelvis
            final_pyaw = base_pyaw * (1.0 - pelvis_yaw_mix) + math.radians(pyaw) * pelvis_yaw_mix

            q_pelv = (
                Quaternion(Vector((0.0, 0.0, 1.0)), final_pyaw)
                @ Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(ppitch))
            )
            r["pelvis"] = q_pelv.to_matrix() @ pelvis_pr

            for bn, frac in (("spine_01", 0.34), ("spine_02", 0.70), ("spine_03", 1.00)):
                y_ang = final_pyaw + (math.radians(syaw) - final_pyaw) * frac
                p_ang = math.radians(ppitch) + (math.radians(spitch) - math.radians(ppitch)) * frac
                q_sp = (
                    Quaternion(Vector((0.0, 0.0, 1.0)), y_ang)
                    @ Quaternion(Vector((1.0, 0.0, 0.0)), p_ang)
                )
                r[bn] = q_sp.to_matrix() @ _slerp_mat(pelvis_pr, Matrix.Identity(3), frac * 0.75)

            # Eyes and head stay locked forward (-Y) on the tree trunk / rock outcrop target
            r["neck"] = (
                Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.28))
                @ Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(spitch * 0.35))
            ).to_matrix()
            r["head"] = (
                Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.08))
                @ Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(max(-6.0, spitch * 0.25)))
            ).to_matrix()

            q_clav_r = (
                Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(celev))
                @ Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.72))
            )
            r["clavicle_R"] = q_clav_r.to_matrix()
            r["clavicle_L"] = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.48)).to_matrix()

            r["upperarm_R"] = build_arm_rot("upperarm_R", uar, uar_r)
            r["forearm_R"] = build_arm_rot("forearm_R", far, far_r)
            r["hand_R"] = build_arm_rot("hand_R", hdr, hdr_r)
            r["fingers_01_R"] = build_arm_rot("fingers_01_R", hdr, hdr_r)
            r["fingers_02_R"] = build_arm_rot("fingers_02_R", hdr, hdr_r)

            r["upperarm_L"] = build_arm_rot("upperarm_L", ual, ual_r)
            r["forearm_L"] = build_arm_rot("forearm_L", fal, fal_r)
            r["hand_L"] = build_arm_rot("hand_L", fal, fal_r)
            r["fingers_01_L"] = build_arm_rot("fingers_01_L", fal, fal_r)
            r["fingers_02_L"] = build_arm_rot("fingers_02_L", fal, fal_r)

            return r, grip_l, grip_r

        r0, gl0, gr0 = eval_kf(k0)
        r1, gl1, gr1 = eval_kf(k1)
        fr_out: dict[str, Matrix] = {}
        for bn in set(r0.keys()) | set(r1.keys()):
            fr_out[bn] = _slerp_mat(r0.get(bn, Matrix.Identity(3)), r1.get(bn, Matrix.Identity(3)), t)

        frames_rot.append(fr_out)
        frames_hips.append(base_hips[i].copy())
        grip_curve.append((gl0 + (gl1 - gl0) * t, gr0 + (gr1 - gr0) * t))

    return frames_rot, frames_hips, {}, {}, src_hips_rest_z, grip_curve


def build_axe_swing_clip(
    pc_rot: list,
    pc_hips: list,
    pc_us0: dict,
    pc_bs0: dict,
    rest_u: dict,
    rest_b: dict,
    src_hips_rest_z: float,
) -> tuple[list[dict[str, Matrix]], list[Vector], dict, dict, float, list[tuple[float, float]]]:
    """Build a 26-frame (@ 24 fps, ~1.08 s) lumberjack felling-axe chop layered over grounded optical MoCap
    Punch_Cross athletic chopping footwork with front-centerline cleave and edge-first blade alignment."""
    # World convention: -Y = forward, +Z = up, +X = survivor's left, -X = survivor's right.
    # Keyframe tuple:
    #   (u, pelvis_yaw, pelvis_pitch, spine_yaw, spine_pitch, clav_R_elev,
    #    ua_R_dir, ua_R_rad, fa_R_dir, fa_R_rad, hd_R_dir, hd_R_rad,
    #    ua_L_dir, ua_L_rad, fa_L_dir, fa_L_rad, grip_L, grip_R)
    ready_arms = (
        Vector((-0.20, -0.18, -0.96)), Vector((+0.40, -0.90, +0.15)),
        Vector((-0.12, -0.58, -0.80)), Vector((+0.65, -0.60, +0.46)),
        Vector((-0.08, -0.55, -0.83)), Vector((+0.70, -0.58, +0.42)),
        Vector((+0.24, -0.22, -0.95)), Vector((-0.25, -0.92, +0.28)),
        Vector((+0.12, -0.58, -0.81)), Vector((-0.42, -0.75, +0.50)),
    )

    kfs = [
        # u=0.00: Natural athletic ready stance (tool upright in right hand)
        (0.00, -12.0, 0.0, -4.0, 2.0, 0.0, *ready_arms, 0.25, 0.90),
        # u=0.24: Wide Lumberjack Backswing / Windup — torso coils right (-46 deg), pelvis -20 deg,
        #         right arm drawn wide out-right, axe head 81 cm outside right shoulder (zero beanie overlap!)
        (
            0.24, -20.0, 0.0, -46.0, 2.0, 6.0,
            Vector((-0.92, +0.30, -0.24)), Vector((+0.22, +0.10, +0.97)),
            Vector((-0.55, -0.78, +0.30)), Vector((+0.35, -0.35, +0.87)),
            Vector((-0.08, -0.93, -0.36)), Vector((+0.38, -0.24, +0.89)),
            Vector((+0.12, -0.72, -0.68)), Vector((-0.20, -0.55, +0.81)),
            Vector((-0.52, -0.78, -0.35)), Vector((-0.15, -0.38, +0.91)),
            0.35, 0.98,
        ),
        # u=0.35: Wide outer sweep waypoint accelerating cleanly forward-inward
        (
            0.35, -4.0, 0.0, -8.0, 8.0, 6.0,
            Vector((-0.70, -0.66, -0.27)), Vector((+0.48, -0.30, +0.82)),
            Vector((-0.12, -0.96, -0.25)), Vector((+0.60, -0.08, +0.79)),
            Vector((+0.24, -0.90, -0.36)), Vector((+0.52, -0.05, +0.85)),
            Vector((+0.32, -0.55, -0.77)), Vector((-0.15, -0.72, +0.68)),
            Vector((+0.05, -0.82, -0.57)), Vector((-0.25, -0.52, +0.82)),
            0.35, 0.98,
        ),
        # u=0.44: Explosive Mid-Chop Acceleration — horizontal-diagonal cleave driving across chest!
        (
            0.44, 8.0, 0.0, 20.0, 12.0, 4.0,
            Vector((-0.34, -0.89, -0.30)), Vector((+0.60, -0.10, +0.79)),
            Vector((+0.64, -0.70, -0.32)), Vector((+0.44, +0.10, +0.89)),
            Vector((+0.84, +0.14, -0.52)), Vector((+0.36, -0.04, +0.93)),
            Vector((+0.42, -0.10, -0.90)), Vector((-0.12, -0.96, +0.25)),
            Vector((+0.28, -0.58, -0.76)), Vector((-0.28, -0.72, +0.63)),
            0.35, 0.98,
        ),
        # u=0.48: Peak Impact — right hand extends forward-across centerline (x~-0.05, y~-0.65, z~1.21 m),
        #         axe shaft projects forward-horizontally (+0.27 m OTS visibility margin past right elbow!)
        (
            0.48, 14.0, 0.0, 32.0, 14.0, 2.0,
            Vector((-0.16, -0.95, -0.27)), Vector((+0.60, +0.02, +0.80)),
            Vector((+0.68, -0.68, -0.28)), Vector((+0.42, +0.08, +0.90)),
            Vector((+0.88, +0.28, -0.38)), Vector((+0.36, -0.16, +0.92)),
            Vector((+0.40, +0.26, -0.88)), Vector((-0.10, -0.94, -0.32)),
            Vector((+0.35, -0.32, -0.88)), Vector((-0.25, -0.85, +0.46)),
            0.35, 0.98,
        ),
        # u=0.55: Extension through centerline into horizontal cleave follow-through
        (
            0.55, 14.0, 0.0, 36.0, 13.0, 0.0,
            Vector((+0.08, -0.92, -0.38)), Vector((+0.56, +0.14, +0.82)),
            Vector((+0.92, +0.04, -0.38)), Vector((+0.34, +0.08, +0.94)),
            Vector((+0.68, +0.70, -0.22)), Vector((+0.32, -0.06, +0.95)),
            Vector((+0.42, +0.32, -0.85)), Vector((-0.10, -0.92, -0.38)),
            Vector((+0.38, -0.24, -0.89)), Vector((-0.24, -0.86, +0.44)),
            0.35, 0.98,
        ),
        # u=0.72: Heavy Follow-Through — carries axe cleanly across to left hip
        (
            0.72, 12.0, 0.0, 34.0, 10.0, -4.0,
            Vector((+0.52, -0.52, -0.68)), Vector((+0.48, +0.42, +0.77)),
            Vector((+0.88, +0.28, -0.38)), Vector((+0.32, +0.24, +0.92)),
            Vector((+0.44, +0.84, -0.32)), Vector((+0.24, +0.08, +0.97)),
            Vector((+0.44, +0.38, -0.81)), Vector((-0.10, -0.88, -0.46)),
            Vector((+0.42, -0.14, -0.90)), Vector((-0.24, -0.88, +0.40)),
            0.30, 0.95,
        ),
        # u=0.86: Smooth recovery pass-through clearing torso back to right side
        (
            0.86, -4.0, 0.0, 6.0, 5.0, -2.0,
            Vector((+0.05, -0.45, -0.89)), Vector((+0.55, -0.65, +0.52)),
            Vector((+0.15, -0.60, -0.79)), Vector((+0.65, -0.55, +0.52)),
            Vector((+0.18, -0.58, -0.79)), Vector((+0.68, -0.52, +0.52)),
            Vector((+0.32, +0.02, -0.95)), Vector((-0.20, -0.94, +0.26)),
            Vector((+0.22, -0.45, -0.87)), Vector((-0.36, -0.80, +0.48)),
            0.25, 0.92,
        ),
        # u=1.00: Smooth recovery back to athletic ready stance (upright axe hold)
        (1.00, -12.0, 0.0, -4.0, 2.0, 0.0, *ready_arms, 0.25, 0.90),
    ]

    # Align grounded Punch_Cross optical MoCap stance, weight pivot, and recovery to our chop arc
    warp_pts = [(0.00, 0.00), (0.24, 0.16), (0.48, 0.44), (0.72, 0.68), (1.00, 1.00)]
    return _build_tool_swing_clip(
        pc_rot,
        pc_hips,
        pc_us0,
        pc_bs0,
        rest_u,
        rest_b,
        src_hips_rest_z,
        n_frames=26,
        warp_pts=warp_pts,
        lunge_scale=1.0,
        pelvis_yaw_mix=0.75,
        kfs=kfs,
    )


def build_pickaxe_swing_clip(
    pc_rot: list,
    pc_hips: list,
    pc_us0: dict,
    pc_bs0: dict,
    rest_u: dict,
    rest_b: dict,
    src_hips_rest_z: float,
) -> tuple[list[dict[str, Matrix]], list[Vector], dict, dict, float, list[tuple[float, float]]]:
    """Build a 28-frame (@ 24 fps, ~1.17 s) overhead downward mining strike layered over optical MoCap
    Punch_Cross braced lower-body footwork with steep vertical pickaxe snap into front-centerline OTS view."""
    ready_arms = (
        Vector((-0.20, -0.18, -0.96)), Vector((+0.40, -0.90, +0.15)),
        Vector((-0.12, -0.58, -0.80)), Vector((+0.65, -0.60, +0.46)),
        Vector((-0.08, -0.55, -0.83)), Vector((+0.70, -0.58, +0.42)),
        Vector((+0.24, -0.22, -0.95)), Vector((-0.25, -0.92, +0.28)),
        Vector((+0.12, -0.58, -0.81)), Vector((-0.42, -0.75, +0.50)),
    )

    kfs = [
        # u=0.00: Natural athletic ready stance (upright carry)
        (0.00, -12.0, 0.0, -4.0, 2.0, 0.0, *ready_arms, 0.25, 0.90),
        # u=0.14: Forward-up overhead lift waypoint (clears torso/head cleanly in vertical plane)
        (
            0.14, -11.0, -2.0, -10.0, -4.0, 10.0,
            Vector((-0.28, -0.82, +0.50)), Vector((+0.90, -0.28, +0.33)),
            Vector((-0.20, -0.86, +0.47)), Vector((+0.92, -0.18, +0.35)),
            Vector((-0.16, -0.94, +0.30)), Vector((+0.92, -0.10, +0.38)),
            Vector((+0.34, -0.52, -0.78)), Vector((-0.18, -0.74, +0.65)),
            Vector((+0.20, -0.82, -0.54)), Vector((-0.24, -0.52, +0.82)),
            0.35, 0.98,
        ),
        # u=0.28: High Overhead Windup — torso tilts slightly back (-10 deg, yaw -16 deg), clav +18 deg,
        #         pickaxe poised cleanly ABOVE right shoulder (sharp orange spike aimed forward-up, clear of crown!)
        (
            0.28, -10.0, -4.0, -16.0, -10.0, 18.0,
            Vector((-0.38, +0.22, +0.90)), Vector((+0.82, +0.15, +0.55)),
            Vector((-0.24, -0.58, +0.78)), Vector((+0.82, +0.10, +0.56)),
            Vector((-0.18, -0.88, +0.44)), Vector((+0.80, +0.05, +0.60)),
            Vector((+0.32, -0.68, -0.66)), Vector((-0.16, -0.62, +0.77)),
            Vector((+0.16, -0.88, -0.45)), Vector((-0.22, -0.42, +0.88)),
            0.40, 0.98,
        ),
        # u=0.39: Steep vertical overhead downswing acceleration
        (
            0.39, 2.0, 2.0, 6.0, 10.0, 10.0,
            Vector((-0.06, -0.94, +0.34)), Vector((+0.98, -0.06, +0.18)),
            Vector((+0.02, -0.96, -0.28)), Vector((+0.99, +0.02, +0.14)),
            Vector((+0.04, -0.68, -0.73)), Vector((+0.99, +0.04, +0.14)),
            Vector((+0.38, -0.20, -0.90)), Vector((-0.15, -0.94, +0.30)),
            Vector((+0.28, -0.62, -0.73)), Vector((-0.26, -0.72, +0.64)),
            0.35, 0.98,
        ),
        # u=0.48: Downward Overhead Slam (Peak Impact) — torso hinges forward (+20 deg, yaw +14 deg),
        #         right arm reaches cleanly forward & inward toward centerline so full pickaxe shaft and
        #         sharp orange point slam straight down into rock right in front of the player (OTS visible!)
        (
            0.48, 6.0, 6.0, 14.0, 20.0, 2.0,
            Vector((-0.02, -0.78, -0.62)), Vector((+0.99, +0.02, +0.10)),
            Vector((+0.08, -0.42, -0.90)), Vector((+0.99, +0.04, +0.06)),
            Vector((+0.08, +0.42, -0.90)), Vector((+0.99, +0.04, +0.06)),
            Vector((+0.36, +0.34, -0.87)), Vector((-0.12, -0.90, -0.42)),
            Vector((+0.32, -0.18, -0.93)), Vector((-0.26, -0.88, +0.40)),
            0.35, 0.98,
        ),
        # u=0.64: Impact Recoil / Low Follow-Through — solid heavy settle against stone at low forward finish
        (
            0.64, 6.0, 5.0, 12.0, 18.0, -2.0,
            Vector((-0.04, -0.70, -0.71)), Vector((+0.99, +0.02, +0.10)),
            Vector((+0.06, -0.38, -0.92)), Vector((+0.99, +0.04, +0.06)),
            Vector((+0.06, +0.34, -0.94)), Vector((+0.99, +0.04, +0.06)),
            Vector((+0.35, +0.26, -0.90)), Vector((-0.12, -0.92, -0.36)),
            Vector((+0.28, -0.26, -0.92)), Vector((-0.26, -0.86, +0.44)),
            0.30, 0.96,
        ),
        # u=0.82: Smooth recovery lift raising pickaxe back toward upright carry
        (
            0.82, -4.0, 2.0, 4.0, 10.0, -1.0,
            Vector((-0.18, -0.40, -0.90)), Vector((+0.75, -0.58, +0.32)),
            Vector((-0.10, -0.52, -0.85)), Vector((+0.85, -0.38, +0.36)),
            Vector((-0.06, -0.28, -0.96)), Vector((+0.85, -0.38, +0.36)),
            Vector((+0.30, -0.04, -0.95)), Vector((-0.20, -0.95, +0.24)),
            Vector((+0.20, -0.46, -0.86)), Vector((-0.34, -0.80, +0.48)),
            0.25, 0.92,
        ),
        # u=1.00: Smooth recovery back to upright carry stance
        (1.00, -12.0, 0.0, -4.0, 2.0, 0.0, *ready_arms, 0.25, 0.90),
    ]

    warp_pts = [(0.00, 0.00), (0.28, 0.18), (0.48, 0.44), (0.64, 0.62), (1.00, 1.00)]
    return _build_tool_swing_clip(
        pc_rot,
        pc_hips,
        pc_us0,
        pc_bs0,
        rest_u,
        rest_b,
        src_hips_rest_z,
        n_frames=28,
        warp_pts=warp_pts,
        lunge_scale=1.0,
        pelvis_yaw_mix=0.75,
        kfs=kfs,
    )


# ---------------------------------------------------------------------------
# 3c. Canonical Left-Hand Compound Bow Grip & Kinetic-Chain Bow Shoot Clip
# ---------------------------------------------------------------------------
def canonical_bow_grip_transform(rest_m_hand_l: Matrix, rest_b_hand_l: Matrix) -> tuple[Vector, Matrix]:
    """Return canonical aiming compound bow grip (offset, rot_3x3) in hand_L bone-local space.

    Canonical compound_bow.glb axes (glTF/Three.js):
      - Origin (0, 0, 0) at left-hand riser grip
      - Local +Y = straight UP along the bow riser
      - Local -Z = facing FORWARD downrange toward the target (+Z = bowstring back toward archer)
      - Local +X = archer's right / cable-guard side (-X is left / sight-window arrow-rest side)
    Solved directly against a natural compound-archery lifeline grip (10 deg downward knuckle angle,
    -30 deg inward knuckle cant) so extending the left arm downrange (-Y) holds the bow strictly
    vertical (+Z_world) and straight downrange (-Y_world).
    """
    offset = Vector((0.0, 0.052, 0.0))
    pr = math.radians(10.0)
    cr = math.radians(-30.0)
    u_aim = Vector((0.0, -math.cos(pr), -math.sin(pr))).normalized()
    r_aim = Vector((math.sin(cr), 0.0, math.cos(cr))).normalized()
    b_aim = make_orthonormal_basis(u_aim, r_aim)
    m_hand_aim = (b_aim @ rest_b_hand_l.transposed()) @ rest_m_hand_l
    # Desired Blender world bow basis when aiming straight downrange (-Y):
    #   bow +X = (-1, 0, 0) (archer's right / cable-guard side; -X is left / sight-window arrow-rest side)
    #   bow +Y = ( 0, 0, 1) (straight UP)
    #   bow +Z = ( 0, 1, 0) (BACK toward string, so bow -Z = (0, -1, 0) FORWARD downrange!)
    m_bow_aim = Matrix((
        (-1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0),
        (0.0, 1.0, 0.0),
    ))
    rot_m = m_hand_aim.transposed() @ m_bow_aim
    return offset, rot_m


def canonical_bow_carry_transform(rest_m_hand_l: Matrix, rest_b_hand_l: Matrix) -> tuple[Vector, Matrix]:
    """Return canonical relaxed bow carry (offset, rot_3x3) in hand_L bone-local space.

    Solved against the survivor's relaxed idle/walk left-hand pose so the compound bow hangs
    cleanly upright & slightly forward outside the left thigh, with front limbs/sight facing
    forward (-Y_world) and bowstring cleanly outside/behind (+X/+Y_world) — zero forearm,
    sleeve, chest, leg, or bedroll clipping, with a smooth 45 deg slerp to bow aim.
    """
    offset = Vector((0.0, 0.052, 0.0))
    u_idle = Vector((0.1181, -0.4598, -0.8801)).normalized()
    r_idle = Vector((-0.4690, -0.8071, 0.3587)).normalized()
    b_idle = make_orthonormal_basis(u_idle, r_idle)
    m_hand_idle = (b_idle @ rest_b_hand_l.transposed()) @ rest_m_hand_l

    bow_y = Vector((0.14, -0.32, 0.94)).normalized()
    back_hint = Vector((0.32, 0.94, 0.12))
    bow_z = (back_hint - bow_y * back_hint.dot(bow_y)).normalized()
    bow_x = bow_y.cross(bow_z).normalized()
    m_bow_carry = Matrix((
        (bow_x.x, bow_y.x, bow_z.x),
        (bow_x.y, bow_y.y, bow_z.y),
        (bow_x.z, bow_y.z, bow_z.z),
    ))
    rot_m = m_hand_idle.transposed() @ m_bow_carry
    return offset, rot_m


def log_canonical_bow_grip(rest_m_hand_l: Matrix, rest_b_hand_l: Matrix) -> None:
    """Print exact canonical hand_L bow aim & carry transforms in Blender bone-local AND Three.js glTF space."""
    for label, (offset, rot_m) in (
        ("BOW_GRIP", canonical_bow_grip_transform(rest_m_hand_l, rest_b_hand_l)),
        ("BOW_CARRY", canonical_bow_carry_transform(rest_m_hand_l, rest_b_hand_l)),
    ):
        b_euler = rot_m.to_euler("XYZ")
        b_quat = rot_m.to_quaternion().normalized()
        t_ex, t_ey, t_ez = _threejs_intrinsic_euler_xyz(rot_m)
        print(
            f"{label}_BLENDER_HAND_L "
            f"offset=({offset.x:.6f}, {offset.y:.6f}, {offset.z:.6f}) "
            f"euler_xyz=({b_euler.x:.6f}, {b_euler.y:.6f}, {b_euler.z:.6f}) "
            f"quat_wxyz=({b_quat.w:.6f}, {b_quat.x:.6f}, {b_quat.y:.6f}, {b_quat.z:.6f})"
        )
        print(
            f"{label}_THREEJS_GLTF_HAND_L "
            f"pos=({offset.x:.6f}, {offset.y:.6f}, {offset.z:.6f}) "
            f"euler_xyz=({t_ex:.6f}, {t_ey:.6f}, {t_ez:.6f}) "
            f"quat_xyzw=({b_quat.x:.6f}, {b_quat.y:.6f}, {b_quat.z:.6f}, {b_quat.w:.6f})"
        )


def build_bow_shoot_clip(
    pc_rot: list,
    pc_hips: list,
    pc_us0: dict,
    pc_bs0: dict,
    rest_u: dict,
    rest_b: dict,
    src_hips_rest_z: float,
) -> tuple[list[dict[str, Matrix]], list[Vector], dict, dict, float, list[tuple[float, float]]]:
    """Build a 28-frame (@ 24 fps, ~1.17 s) compound bow draw, anchor, release, and recovery clip
    layered over grounded braced Punch_Cross stance footwork (feet planted, soles at z=0.00 m)."""
    n_frames = 28
    warp_pts = [(0.00, 0.00), (0.50, 0.35), (1.00, 1.00)]
    # Moderate lunge_scale=0.25 keeps feet solidly planted in athletic archery stance with subtle weight shift
    base_rots, base_hips = _resample_aligned_mocap(
        pc_rot, pc_hips, pc_us0, pc_bs0, rest_u, rest_b, n_frames, warp_pts, lunge_scale=0.25
    )

    def build_arm_rot(bname: str, shaft_v: Vector, rad_v: Vector) -> Matrix:
        b_des = make_orthonormal_basis(shaft_v, rad_v)
        return b_des @ rest_b[bname].transposed()

    pr = math.radians(10.0)
    cr = math.radians(-30.0)
    hd_l_aim = Vector((0.0, -math.cos(pr), -math.sin(pr))).normalized()
    hd_l_aim_rad = Vector((math.sin(cr), 0.0, math.cos(cr))).normalized()

    # Left-bow-arm aim vectors (rock-steady straight downrange -Y, slight 11 deg athletic elbow brace)
    bow_arm_aim = (
        Vector((-0.12, -0.99, +0.02)), Vector((-0.26, +0.00, +0.96)),
        Vector((-0.30, -0.95, +0.08)), Vector((-0.34, +0.06, +0.94)),
        hd_l_aim, hd_l_aim_rad,
    )

    # Relaxed ready stance (bow held cleanly at left side, right hand relaxed at right hip)
    ready_pose = (
        Vector((+0.20, -0.22, -0.95)), Vector((-0.20, -0.94, +0.26)),
        Vector((+0.10, -0.58, -0.81)), Vector((-0.38, -0.78, +0.49)),
        Vector((+0.06, -0.56, -0.83)), Vector((-0.40, -0.76, +0.50)),
        Vector((-0.20, -0.18, -0.96)), Vector((+0.40, -0.90, +0.15)),
        Vector((-0.12, -0.58, -0.80)), Vector((+0.65, -0.60, +0.46)),
        Vector((-0.08, -0.55, -0.83)), Vector((+0.70, -0.58, +0.42)),
    )

    # Keyframe tuple:
    #   (u, pelvis_yaw, spine_yaw, spine_pitch, clav_L_elev, clav_R_elev,
    #    ua_L_dir, ua_L_rad, fa_L_dir, fa_L_rad, hd_L_dir, hd_L_rad,
    #    ua_R_dir, ua_R_rad, fa_R_dir, fa_R_rad, hd_R_dir, hd_R_rad,
    #    grip_L, grip_R)
    kfs = [
        # u=0.00: Grounded athletic ready stance (bow upright-forward beside left thigh)
        (0.00, -14.0, -6.0, 2.0, 0.0, 0.0, *ready_pose, 0.90, 0.25),
        # u=0.14: Raise bow smoothly forward-up & bring right draw hand up to nock string cleanly
        (
            0.14, -20.0, -24.0, 2.0, 3.0, 6.0,
            Vector((-0.04, -0.90, -0.43)), Vector((-0.24, -0.40, +0.88)),
            Vector((-0.18, -0.94, -0.28)), Vector((-0.30, -0.24, +0.92)),
            Vector((-0.06, -0.88, -0.47)), Vector((-0.40, -0.22, +0.89)),
            Vector((-0.44, -0.84, -0.32)), Vector((+0.62, -0.35, +0.70)),
            Vector((+0.48, -0.82, +0.32)), Vector((+0.42, +0.18, +0.89)),
            Vector((+0.36, -0.88, +0.32)), Vector((+0.40, +0.10, +0.91)),
            0.94, 0.85,
        ),
        # u=0.26: Draw Pulling Back — torso opens -36 deg right (left shoulder downrange -Y!),
        #         left arm locked on target holding bow strictly vertical, right elbow high pulling string!
        (
            0.26, -24.0, -36.0, 2.0, 4.0, 9.0,
            *bow_arm_aim,
            Vector((-0.78, -0.56, +0.28)), Vector((+0.40, -0.22, +0.89)),
            Vector((+0.78, -0.62, +0.08)), Vector((+0.20, +0.22, +0.95)),
            Vector((+0.55, -0.83, +0.08)), Vector((+0.25, +0.12, +0.96)),
            0.96, 0.90,
        ),
        # u=0.44: Enter Full Anchor Hold — right hand anchored solidly beside right jawline/cheek
        (
            0.44, -28.0, -38.0, 2.0, 4.0, 10.0,
            *bow_arm_aim,
            Vector((-0.92, +0.20, +0.34)), Vector((+0.26, -0.10, +0.96)),
            Vector((+0.84, -0.54, +0.02)), Vector((+0.16, +0.26, +0.95)),
            Vector((+0.64, -0.76, +0.06)), Vector((+0.22, +0.18, +0.96)),
            0.96, 0.92,
        ),
        # u=0.50: Peak Anchor Hold (rock-steady aiming plateau before release!)
        (
            0.50, -28.0, -38.0, 2.0, 4.0, 10.0,
            *bow_arm_aim,
            Vector((-0.92, +0.22, +0.33)), Vector((+0.26, -0.10, +0.96)),
            Vector((+0.84, -0.54, +0.02)), Vector((+0.16, +0.26, +0.95)),
            Vector((+0.64, -0.76, +0.06)), Vector((+0.22, +0.18, +0.96)),
            0.96, 0.92,
        ),
        # u=0.58: Crisp Release! — left bow arm stays rock-steady on target while right fingers snap OPEN
        #         (grip_R = 0.05) and right hand recoils ~11 cm back past right ear in clean follow-through!
        (
            0.58, -28.0, -38.0, 2.0, 4.0, 10.0,
            *bow_arm_aim,
            Vector((-0.84, +0.48, +0.24)), Vector((+0.30, +0.12, +0.95)),
            Vector((+0.88, -0.25, +0.40)), Vector((+0.05, +0.42, +0.90)),
            Vector((+0.80, +0.25, +0.54)), Vector((-0.10, +0.52, +0.85)),
            0.95, 0.05,
        ),
        # u=0.68: Archer Follow-Through settle (bow remains aimed smoothly on target before lowering)
        (
            0.68, -26.0, -34.0, 2.0, 3.0, 6.0,
            Vector((-0.10, -0.98, -0.14)), Vector((-0.26, -0.12, +0.96)),
            Vector((-0.26, -0.96, -0.06)), Vector((-0.34, -0.04, +0.94)),
            Vector((-0.02, -0.86, -0.51)), Vector((-0.42, -0.18, +0.89)),
            Vector((-0.72, +0.36, -0.59)), Vector((+0.42, -0.25, +0.87)),
            Vector((+0.48, -0.55, -0.68)), Vector((+0.45, -0.22, +0.86)),
            Vector((+0.38, -0.58, -0.72)), Vector((+0.48, -0.22, +0.85)),
            0.92, 0.15,
        ),
        # u=0.84: Smooth lowering transition back toward ready stance
        (
            0.84, -18.0, -16.0, 2.0, 1.0, 1.0,
            Vector((+0.10, -0.58, -0.81)), Vector((-0.22, -0.78, +0.58)),
            Vector((+0.00, -0.72, -0.69)), Vector((-0.36, -0.64, +0.68)),
            Vector((+0.02, -0.68, -0.73)), Vector((-0.40, -0.64, +0.66)),
            Vector((-0.36, -0.12, -0.92)), Vector((+0.42, -0.84, +0.34)),
            Vector((-0.10, -0.56, -0.82)), Vector((+0.60, -0.58, +0.55)),
            Vector((-0.08, -0.55, -0.83)), Vector((+0.66, -0.58, +0.48)),
            0.90, 0.22,
        ),
        # u=1.00: Smooth recovery back to ready stance
        (1.00, -14.0, -6.0, 2.0, 0.0, 0.0, *ready_pose, 0.90, 0.25),
    ]

    frames_rot: list[dict[str, Matrix]] = []
    frames_hips: list[Vector] = []
    grip_curve: list[tuple[float, float]] = []

    for i in range(n_frames):
        u = i / max(1, n_frames - 1)
        seg = 0
        for s in range(len(kfs) - 1):
            if kfs[s][0] <= u <= kfs[s + 1][0]:
                seg = s
                break
        k0 = kfs[seg]
        k1 = kfs[seg + 1]
        t = smoothstep(0.0, 1.0, (u - k0[0]) / max(1e-5, k1[0] - k0[0]))

        base_fr = base_rots[i]

        def eval_kf(k: tuple) -> tuple[dict[str, Matrix], float, float]:
            (
                _ku,
                pyaw,
                syaw,
                spitch,
                celev_l,
                celev_r,
                ual,
                ual_r,
                fal,
                fal_r,
                hdl,
                hdl_r,
                uar,
                uar_r,
                far,
                far_r,
                hdr,
                hdr_r,
                grip_l,
                grip_r,
            ) = k
            r = dict(base_fr)
            base_pelvis = base_fr.get("pelvis", Matrix.Identity(3))
            base_pyaw = _extract_z_yaw_rad(base_pelvis)
            pelvis_pr = Quaternion(Vector((0.0, 0.0, 1.0)), -base_pyaw).to_matrix() @ base_pelvis
            final_pyaw = base_pyaw * 0.20 + math.radians(pyaw) * 0.80

            r["pelvis"] = Quaternion(Vector((0.0, 0.0, 1.0)), final_pyaw).to_matrix() @ pelvis_pr

            for bn, frac in (("spine_01", 0.34), ("spine_02", 0.70), ("spine_03", 1.00)):
                y_ang = final_pyaw + (math.radians(syaw) - final_pyaw) * frac
                p_ang = math.radians(spitch) * frac
                q_sp = (
                    Quaternion(Vector((0.0, 0.0, 1.0)), y_ang)
                    @ Quaternion(Vector((1.0, 0.0, 0.0)), p_ang)
                )
                r[bn] = q_sp.to_matrix() @ _slerp_mat(pelvis_pr, Matrix.Identity(3), frac * 0.80)

            # Head turns back over the left shoulder so eyes lock 100% straight downrange (-Y)!
            r["neck"] = (
                Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.36))
                @ Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(spitch * 0.40))
            ).to_matrix()
            r["head"] = Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(3.0)).to_matrix()

            # Clavicle elevation: -Y_rot lifts left shoulder (+X), +Y_rot lifts right shoulder (-X)
            r["clavicle_L"] = (
                Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(-celev_l))
                @ Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.65))
            ).to_matrix()
            r["clavicle_R"] = (
                Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(celev_r))
                @ Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(syaw * 0.72))
            ).to_matrix()

            r["upperarm_L"] = build_arm_rot("upperarm_L", ual, ual_r)
            r["forearm_L"] = build_arm_rot("forearm_L", fal, fal_r)
            r["hand_L"] = build_arm_rot("hand_L", hdl, hdl_r)
            r["fingers_01_L"] = build_arm_rot("fingers_01_L", hdl, hdl_r)
            r["fingers_02_L"] = build_arm_rot("fingers_02_L", hdl, hdl_r)

            r["upperarm_R"] = build_arm_rot("upperarm_R", uar, uar_r)
            r["forearm_R"] = build_arm_rot("forearm_R", far, far_r)
            r["hand_R"] = build_arm_rot("hand_R", hdr, hdr_r)
            r["fingers_01_R"] = build_arm_rot("fingers_01_R", hdr, hdr_r)
            r["fingers_02_R"] = build_arm_rot("fingers_02_R", hdr, hdr_r)

            return r, grip_l, grip_r

        r0, gl0, gr0 = eval_kf(k0)
        r1, gl1, gr1 = eval_kf(k1)
        fr_out: dict[str, Matrix] = {}
        for bn in set(r0.keys()) | set(r1.keys()):
            fr_out[bn] = _slerp_mat(r0.get(bn, Matrix.Identity(3)), r1.get(bn, Matrix.Identity(3)), t)

        frames_rot.append(fr_out)
        frames_hips.append(base_hips[i].copy())
        grip_curve.append((gl0 + (gl1 - gl0) * t, gr0 + (gr1 - gr0) * t))

    return frames_rot, frames_hips, {}, {}, src_hips_rest_z, grip_curve


def bake_retargeted_action(
    rig: Any,
    rest_m: dict,
    rest_u: dict,
    rest_b: dict,
    surv_hips_z: float,
    name: str,
    frames_rot: list,
    frames_hips: list,
    us0: dict,
    bs0: dict,
    src_hips_rest_z: float,
    loop: bool,
    strip_xy_drift: bool = True,
    ground_clip: bool = True,
    fist_curve: list | None = None,
    lock_punch_wrists: bool = False,
) -> tuple[Any, int, bool]:
    n = len(frames_rot)
    if n < 2:
        fail(f"Clip {name} too short: {n}")

    h0 = frames_hips[0]
    h1 = frames_hips[-1]
    scale_z = surv_hips_z / max(0.4, src_hips_rest_z)

    hips_offsets = []
    for i in range(n):
        u = i / (n - 1)
        hp = frames_hips[i]
        if strip_xy_drift:
            drift_x = h0.x + (h1.x - h0.x) * u
            drift_y = h0.y + (h1.y - h0.y) * u
            dx = (hp.x - drift_x) * scale_z
            dy = (hp.y - drift_y) * scale_z
        else:
            dx = (hp.x - h0.x) * scale_z
            dy = (hp.y - h0.y) * scale_z
        dz = (hp.z - src_hips_rest_z) * scale_z
        hips_offsets.append(Vector((dx, dy, dz)))

    rots_closed = list(frames_rot)
    if loop and n >= 8:
        blend_len = max(3, n // 6)
        for k in range(blend_len):
            idx = n - blend_len + k
            w = smoothstep(0.0, 1.0, (k + 1) / blend_len)
            hips_offsets[idx] = hips_offsets[idx].lerp(hips_offsets[0], w)
            blended_r = {}
            for bn in rots_closed[idx]:
                qa = rots_closed[idx][bn].to_quaternion()
                qb = rots_closed[0][bn].to_quaternion()
                if qa.dot(qb) < 0:
                    qb = -qb
                blended_r[bn] = qa.slerp(qb, w).to_matrix()
            rots_closed[idx] = blended_r

    sole_samples = []
    for i in range(n):
        fc = fist_curve[i] if fist_curve else (0.0, 0.0)
        apply_retargeted_frame(
            rig, rest_m, rest_u, rest_b, rots_closed[i], us0, bs0, hips_offsets[i], fc, lock_punch_wrists
        )
        sole_samples.append(measure_lowest_sole_z(rig))

    if ground_clip:
        baseline_z = float(np.percentile(sole_samples, 8))
        for i in range(n):
            hips_offsets[i].z -= baseline_z
            rem = sole_samples[i] - baseline_z
            if rem < -0.004:
                hips_offsets[i].z -= (rem + 0.002)
    else:
        min_air_sole = min(sole_samples)
        if min_air_sole < 0.005:
            lift = 0.008 - min_air_sole
            for i in range(n):
                hips_offsets[i].z += lift

    action = bpy.data.actions.new(name)
    rig.animation_data.action = action
    min_sole = float("inf")
    max_sole = float("-inf")
    for i in range(n):
        frame_no = i + 1
        fc = fist_curve[i] if fist_curve else (0.0, 0.0)
        apply_retargeted_frame(
            rig, rest_m, rest_u, rest_b, rots_closed[i], us0, bs0, hips_offsets[i], fc, lock_punch_wrists
        )
        sz = measure_lowest_sole_z(rig)
        min_sole = min(min_sole, sz)
        max_sole = max(max_sole, sz)
        for pb in rig.pose.bones:
            pb.keyframe_insert("rotation_quaternion", frame=frame_no)
            if pb.name == "pelvis":
                pb.keyframe_insert("location", frame=frame_no)

    print(f"MOCAP_BAKED {name:14s} frames={n:3d} loop={str(loop):5s} sole_z=[{min_sole:+.4f}, {max_sole:+.4f}]m")
    return action, n, loop


# ---------------------------------------------------------------------------
# 4. 12-Panel Multi-Angle Verification Sheet (Front-3/4 + Over-the-Shoulder + Jump/Run)
# ---------------------------------------------------------------------------
def render_12panel_contact(rig: Any, out_path: str) -> None:
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = 400
    scene.render.resolution_y = 500
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"

    world = bpy.data.worlds.new("mocap_contact_world")
    world.color = (0.14, 0.15, 0.17)
    scene.world = world

    bpy.ops.mesh.primitive_plane_add(size=4.5, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    fmat = bpy.data.materials.new("mocap_floor")
    fmat.diffuse_color = (0.24, 0.25, 0.23, 1.0)
    floor.data.materials.append(fmat)

    cam_data = bpy.data.cameras.new("mocap_cam")
    cam_data.lens = 56
    cam = bpy.data.objects.new("mocap_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    for tr in rig.animation_data.nla_tracks:
        tr.mute = True

    front_dir = Vector((0.82, -1.0, 0.18)).normalized()
    ots_dir = Vector((-0.52, +1.0, 0.24)).normalized()  # Rear-right over-the-shoulder game camera!

    # 3 rows x 4 cols:
    # Row 0 (top): Studio Front-3/4 of Right Cross, Left Jab, Throw Windup, Throw Release
    # Row 1 (mid): In-Game Over-The-Shoulder Rear-Right of Right Cross, Left Jab, Throw Windup, Throw Release
    # Row 2 (bot): Front-3/4 of Idle, Run, Jump Takeoff, Jump Land
    picks = [
        ("attack", 0.40, front_dir, 3.35),
        ("attack_left", 0.34, front_dir, 3.35),
        ("throw", 0.36, front_dir, 3.45),
        ("throw", 0.52, front_dir, 3.45),
        ("attack", 0.40, ots_dir, 3.25),
        ("attack_left", 0.34, ots_dir, 3.25),
        ("throw", 0.36, ots_dir, 3.35),
        ("throw", 0.52, ots_dir, 3.35),
        ("idle", 0.30, front_dir, 3.45),
        ("run", 0.28, front_dir, 3.45),
        ("jump_start", 0.30, front_dir, 3.55),
        ("jump_land", 0.22, front_dir, 3.45),
    ]
    tiles = []
    tmp_tile = os.path.join(bpy.app.tempdir, "mocap_tile_v3.png")
    target = Vector((0.0, -0.06, 0.94))
    for cname, frac, cdir, dist in picks:
        cam.location = target + cdir * dist
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        act = bpy.data.actions.get(cname)
        rig.animation_data.action = act
        f0, f1 = act.frame_range
        f_pick = max(1, int(round(f0 + (f1 - f0) * frac)))
        scene.frame_set(f_pick)
        bpy.context.view_layer.update()
        scene.render.filepath = tmp_tile
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(tmp_tile)
        arr = np.array(img.pixels[:], dtype=np.float32).reshape(500, 400, 4)
        bpy.data.images.remove(img)
        tiles.append(arr)

    row0 = np.concatenate(tiles[0:4], axis=1)
    row1 = np.concatenate(tiles[4:8], axis=1)
    row2 = np.concatenate(tiles[8:12], axis=1)
    # Note: Blender PNG pixel array row 0 is bottom of image, so stack [row2, row1, row0]
    grid = np.concatenate([row2, row1, row0], axis=0)
    out_img = bpy.data.images.new("mocap_grid_v3", width=400 * 4, height=500 * 3, alpha=True)
    out_img.pixels.foreach_set(grid.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"WROTE_CONTACT {out_path}")

    bpy.data.objects.remove(floor, do_unlink=True)
    bpy.data.objects.remove(cam, do_unlink=True)
    rig.animation_data.action = None
    for tr in rig.animation_data.nla_tracks:
        tr.mute = False
    for pb in rig.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)


def _create_proxy_tool_objects() -> tuple[
    Any,
    list[Any],
    Any,
    list[Any],
    list[Any],
    list[Any],
]:
    """Create temporary canonical visual proxy Felling Axe and Pickaxe in tool-local space
    (+Y = wooden haft ~0.76 m, -Z = bright orange-red cutting edge / sharp pickaxe point).
    Caller MUST delete all returned objects, meshes, and materials before GLB export."""
    scene_col = bpy.context.scene.collection

    wood_mat = bpy.data.materials.new("tool_proxy_wood")
    wood_mat.diffuse_color = (0.48, 0.28, 0.14, 1.0)
    grip_mat = bpy.data.materials.new("tool_proxy_grip")
    grip_mat.diffuse_color = (0.14, 0.12, 0.11, 1.0)
    steel_mat = bpy.data.materials.new("tool_proxy_steel")
    steel_mat.diffuse_color = (0.24, 0.27, 0.31, 1.0)
    edge_mat = bpy.data.materials.new("tool_proxy_edge")
    edge_mat.diffuse_color = (1.00, 0.22, 0.05, 1.0)
    created_mats = [wood_mat, grip_mat, steel_mat, edge_mat]
    created_meshes: list[Any] = []

    def make_root(name: str) -> Any:
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_size = 0.05
        scene_col.objects.link(empty)
        return empty

    def add_part(
        name: str,
        parent_obj: Any,
        kind: str,
        loc: tuple[float, float, float],
        rot_deg: tuple[float, float, float],
        mat: Any,
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        radius: float = 0.02,
        radius2: float = 0.002,
        depth: float = 0.5,
    ) -> Any:
        if kind == "cylinder":
            bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=radius, depth=depth, location=(0.0, 0.0, 0.0))
        elif kind == "cone":
            bpy.ops.mesh.primitive_cone_add(
                vertices=12, radius1=radius, radius2=radius2, depth=depth, location=(0.0, 0.0, 0.0)
            )
        else:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.0))
        obj = bpy.context.active_object
        obj.name = name
        obj.parent = parent_obj
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.location = loc
        obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        obj.scale = scale
        obj.data.materials.append(mat)
        created_meshes.append(obj.data)
        return obj

    # 1. Proxy Felling Axe (canonical: origin at grip, +Y shaft 0.76 m, -Z bright cutting blade edge)
    axe_root = make_root("tool_proxy_axe_root")
    axe_parts = [
        add_part("tool_proxy_axe_haft", axe_root, "cylinder", (0.0, 0.24, 0.0), (90.0, 0.0, 0.0), wood_mat, radius=0.018, depth=0.76),
        add_part("tool_proxy_axe_grip", axe_root, "cylinder", (0.0, 0.00, 0.0), (90.0, 0.0, 0.0), grip_mat, radius=0.022, depth=0.14),
        add_part("tool_proxy_axe_poll", axe_root, "cube", (0.0, 0.56, +0.015), (0.0, 0.0, 0.0), steel_mat, scale=(0.038, 0.072, 0.070)),
        add_part("tool_proxy_axe_cheek", axe_root, "cube", (0.0, 0.56, -0.045), (0.0, 0.0, 0.0), steel_mat, scale=(0.024, 0.105, 0.060)),
        add_part("tool_proxy_axe_edge", axe_root, "cube", (0.0, 0.56, -0.112), (0.0, 0.0, 0.0), edge_mat, scale=(0.016, 0.155, 0.085)),
    ]

    # 2. Proxy Pickaxe (canonical: origin at grip, +Y shaft 0.76 m, -Z bright sharp pick point, +Z rear adze)
    pick_root = make_root("tool_proxy_pick_root")
    pick_parts = [
        add_part("tool_proxy_pick_haft", pick_root, "cylinder", (0.0, 0.24, 0.0), (90.0, 0.0, 0.0), wood_mat, radius=0.018, depth=0.76),
        add_part("tool_proxy_pick_grip", pick_root, "cylinder", (0.0, 0.00, 0.0), (90.0, 0.0, 0.0), grip_mat, radius=0.022, depth=0.14),
        add_part("tool_proxy_pick_collar", pick_root, "cube", (0.0, 0.57, 0.000), (0.0, 0.0, 0.0), steel_mat, scale=(0.052, 0.068, 0.074)),
        add_part("tool_proxy_pick_point", pick_root, "cone", (0.0, 0.555, -0.145), (172.0, 0.0, 0.0), edge_mat, radius=0.026, radius2=0.002, depth=0.24),
        add_part("tool_proxy_pick_adze", pick_root, "cube", (0.0, 0.560, +0.115), (8.0, 0.0, 0.0), steel_mat, scale=(0.040, 0.026, 0.180)),
    ]

    return axe_root, axe_parts, pick_root, pick_parts, created_meshes, created_mats


def render_tool_contact(rig: Any, out_path: str) -> None:
    """Render 12-panel Workbench verification sheet with temporary proxy Felling Axe / Pickaxe
    mounted on hand_R via canonical_tool_grip_transform(). Deletes ALL proxy objects before returning."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = 400
    scene.render.resolution_y = 500
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"

    prev_world = scene.world
    tool_world = bpy.data.worlds.new("tool_contact_world")
    tool_world.color = (0.14, 0.15, 0.17)
    scene.world = tool_world

    bpy.ops.mesh.primitive_plane_add(size=4.5, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = "tool_contact_floor"
    floor_mesh = floor.data
    fmat = bpy.data.materials.new("tool_contact_floor_mat")
    fmat.diffuse_color = (0.24, 0.25, 0.23, 1.0)
    floor.data.materials.append(fmat)

    cam_data = bpy.data.cameras.new("tool_contact_cam")
    cam_data.lens = 56
    cam = bpy.data.objects.new("tool_contact_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    grip_offset, grip_rot = canonical_tool_grip_transform()
    grip_mat = Matrix.Translation(grip_offset) @ grip_rot.to_4x4()
    axe_root, axe_parts, pick_root, pick_parts, proxy_meshes, proxy_mats = _create_proxy_tool_objects()

    try:
        for tr in rig.animation_data.nla_tracks:
            tr.mute = True

        front_dir = Vector((0.82, -1.0, 0.18)).normalized()
        ots_dir = Vector((-0.52, +1.0, 0.24)).normalized()

        # 3 rows x 4 cols:
        # Row 0 (top, Front-3/4): idle, walk, axe_swing windup (u=0.24), axe_swing impact (u=0.48)
        # Row 1 (mid, OTS rear-right): idle, axe_swing windup (u=0.24), axe_swing impact (u=0.48), follow-through (u=0.72)
        # Row 2 (bot, Pickaxe Front-3/4 & OTS): overhead windup (u=0.28), downward impact (u=0.48) x2
        picks = [
            ("idle", 0.30, front_dir, 3.45, 0.94, "axe"),
            ("walk", 0.28, front_dir, 3.45, 0.94, "axe"),
            ("axe_swing", 0.24, front_dir, 3.60, 0.96, "axe"),
            ("axe_swing", 0.48, front_dir, 3.60, 0.96, "axe"),
            ("idle", 0.30, ots_dir, 3.35, 0.94, "axe"),
            ("axe_swing", 0.24, ots_dir, 3.55, 0.96, "axe"),
            ("axe_swing", 0.48, ots_dir, 3.55, 0.96, "axe"),
            ("axe_swing", 0.72, ots_dir, 3.55, 0.96, "axe"),
            ("pickaxe_swing", 0.28, front_dir, 4.05, 1.08, "pickaxe"),
            ("pickaxe_swing", 0.48, front_dir, 3.60, 0.90, "pickaxe"),
            ("pickaxe_swing", 0.28, ots_dir, 4.05, 1.08, "pickaxe"),
            ("pickaxe_swing", 0.48, ots_dir, 3.60, 0.90, "pickaxe"),
        ]

        tiles = []
        tmp_tile = os.path.join(bpy.app.tempdir, "tool_contact_tile.png")
        pb_hand = rig.pose.bones.get("hand_R")
        if pb_hand is None:
            fail("Missing hand_R pose bone for tool contact verification")

        for cname, frac, cdir, dist, tgt_z, tool_kind in picks:
            target = Vector((0.0, -0.06, tgt_z))
            cam.location = target + cdir * dist
            cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()

            act = bpy.data.actions.get(cname)
            if act is None:
                fail(f"Missing action for tool contact sheet: {cname}")
            rig.animation_data.action = act
            f0, f1 = act.frame_range
            f_pick = max(1, int(round(f0 + (f1 - f0) * frac)))
            scene.frame_set(f_pick)
            bpy.context.view_layer.update()

            # Mount canonical tool directly onto hand_R head-origin bone frame (matches glTF/Three.js 1:1)
            world_tool_mat = rig.matrix_world @ pb_hand.matrix @ grip_mat
            axe_root.matrix_world = world_tool_mat
            pick_root.matrix_world = world_tool_mat
            for p_obj in axe_parts:
                p_obj.hide_render = tool_kind != "axe"
            for p_obj in pick_parts:
                p_obj.hide_render = tool_kind != "pickaxe"
            bpy.context.view_layer.update()

            scene.render.filepath = tmp_tile
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(tmp_tile)
            arr = np.array(img.pixels[:], dtype=np.float32).reshape(500, 400, 4)
            bpy.data.images.remove(img)
            tiles.append(arr)

        row0 = np.concatenate(tiles[0:4], axis=1)
        row1 = np.concatenate(tiles[4:8], axis=1)
        row2 = np.concatenate(tiles[8:12], axis=1)
        grid = np.concatenate([row2, row1, row0], axis=0)
        out_img = bpy.data.images.new("tool_contact_grid", width=400 * 4, height=500 * 3, alpha=True)
        out_img.pixels.foreach_set(grid.ravel())
        out_img.filepath_raw = out_path
        out_img.file_format = "PNG"
        out_img.save()
        bpy.data.images.remove(out_img)
        print(f"WROTE_TOOL_CONTACT {out_path}")
    finally:
        # Remove ALL temporary tool proxy objects, meshes, materials, floor, cam, and world BEFORE GLB export!
        for p_obj in axe_parts + pick_parts:
            if p_obj.name in bpy.data.objects:
                bpy.data.objects.remove(p_obj, do_unlink=True)
        for root_obj in (axe_root, pick_root):
            if root_obj.name in bpy.data.objects:
                bpy.data.objects.remove(root_obj, do_unlink=True)
        for m_data in proxy_meshes:
            if m_data.users == 0:
                bpy.data.meshes.remove(m_data)
        for mat in proxy_mats:
            if mat.users == 0:
                bpy.data.materials.remove(mat)
        if floor.name in bpy.data.objects:
            bpy.data.objects.remove(floor, do_unlink=True)
        if floor_mesh.users == 0:
            bpy.data.meshes.remove(floor_mesh)
        if fmat.users == 0:
            bpy.data.materials.remove(fmat)
        if cam.name in bpy.data.objects:
            bpy.data.objects.remove(cam, do_unlink=True)
        if cam_data.users == 0:
            bpy.data.cameras.remove(cam_data)
        scene.world = prev_world
        if tool_world.users == 0:
            bpy.data.worlds.remove(tool_world)

        rig.animation_data.action = None
        for tr in rig.animation_data.nla_tracks:
            tr.mute = False
        for pb in rig.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.location = (0.0, 0.0, 0.0)


def _create_proxy_bow_objects() -> tuple[Any, list[Any], list[Any], list[Any]]:
    """Create temporary canonical visual proxy Compound Bow in tool-local space:
    origin (0,0,0) at left-hand riser grip, +Y straight UP along riser, -Z bright orange front sight
    and stabilizer facing downrange, +Z crisp white bowstring behind.
    Caller MUST delete all returned objects, meshes, and materials before GLB export."""
    scene_col = bpy.context.scene.collection

    riser_mat = bpy.data.materials.new("bow_proxy_riser")
    riser_mat.diffuse_color = (0.14, 0.16, 0.18, 1.0)
    limb_mat = bpy.data.materials.new("bow_proxy_limb")
    limb_mat.diffuse_color = (0.20, 0.24, 0.17, 1.0)
    sight_mat = bpy.data.materials.new("bow_proxy_sight_orange")
    sight_mat.diffuse_color = (1.00, 0.24, 0.05, 1.0)
    string_mat = bpy.data.materials.new("bow_proxy_string_white")
    string_mat.diffuse_color = (0.96, 0.96, 0.96, 1.0)
    created_mats = [riser_mat, limb_mat, sight_mat, string_mat]
    created_meshes: list[Any] = []

    bow_root = bpy.data.objects.new("bow_proxy_root", None)
    bow_root.empty_display_size = 0.05
    scene_col.objects.link(bow_root)

    def add_part(
        name: str,
        kind: str,
        loc: tuple[float, float, float],
        rot_deg: tuple[float, float, float],
        mat: Any,
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        radius: float = 0.02,
        depth: float = 0.5,
    ) -> Any:
        if kind == "cylinder":
            bpy.ops.mesh.primitive_cylinder_add(vertices=14, radius=radius, depth=depth, location=(0.0, 0.0, 0.0))
        else:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.0))
        obj = bpy.context.active_object
        obj.name = name
        obj.parent = bow_root
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.location = loc
        obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        obj.scale = scale
        obj.data.materials.append(mat)
        created_meshes.append(obj.data)
        return obj

    parts = [
        # Vertical riser (+Y) & palm grip wrap
        add_part("bow_proxy_riser", "cube", (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), riser_mat, scale=(0.032, 0.50, 0.044)),
        add_part("bow_proxy_grip", "cylinder", (0.0, 0.0, 0.0), (90.0, 0.0, 0.0), limb_mat, radius=0.022, depth=0.12),
        # Upper & lower split limbs curving back toward +Z + eccentric cams
        add_part("bow_proxy_limb_top", "cube", (0.0, +0.36, +0.095), (+34.0, 0.0, 0.0), limb_mat, scale=(0.028, 0.34, 0.026)),
        add_part("bow_proxy_limb_bot", "cube", (0.0, -0.36, +0.095), (-34.0, 0.0, 0.0), limb_mat, scale=(0.028, 0.34, 0.026)),
        add_part("bow_proxy_cam_top", "cylinder", (0.0, +0.50, +0.190), (0.0, 90.0, 0.0), riser_mat, radius=0.055, depth=0.022),
        add_part("bow_proxy_cam_bot", "cylinder", (0.0, -0.50, +0.190), (0.0, 90.0, 0.0), riser_mat, radius=0.055, depth=0.022),
        # High-contrast bright orange front sight + forward stabilizer facing strictly -Z (downrange!)
        add_part("bow_proxy_sight", "cube", (0.0, +0.11, -0.075), (0.0, 0.0, 0.0), sight_mat, scale=(0.048, 0.068, 0.095)),
        add_part("bow_proxy_stab", "cylinder", (0.0, -0.10, -0.130), (0.0, 0.0, 0.0), riser_mat, radius=0.011, depth=0.22),
        add_part("bow_proxy_stab_tip", "cube", (0.0, -0.10, -0.240), (0.0, 0.0, 0.0), sight_mat, scale=(0.030, 0.030, 0.038)),
        # Crisp bright white bowstring at +Z (back toward archer!)
        add_part("bow_proxy_string", "cylinder", (0.0, 0.0, +0.215), (90.0, 0.0, 0.0), string_mat, radius=0.005, depth=1.00),
    ]
    return bow_root, parts, created_meshes, created_mats


def render_bow_contact(rig: Any, rest_m_hand_l: Matrix, rest_b_hand_l: Matrix, out_path: str) -> None:
    """Render 6-panel (2x3) Workbench verification sheet with temporary compound bow proxy
    mounted on hand_L via canonical_bow_grip_transform(). Deletes ALL proxy objects before returning."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = 400
    scene.render.resolution_y = 500
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"

    prev_world = scene.world
    bow_world = bpy.data.worlds.new("bow_contact_world")
    bow_world.color = (0.14, 0.15, 0.17)
    scene.world = bow_world

    bpy.ops.mesh.primitive_plane_add(size=4.5, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = "bow_contact_floor"
    floor_mesh = floor.data
    fmat = bpy.data.materials.new("bow_contact_floor_mat")
    fmat.diffuse_color = (0.24, 0.25, 0.23, 1.0)
    floor.data.materials.append(fmat)

    cam_data = bpy.data.cameras.new("bow_contact_cam")
    cam_data.lens = 56
    cam = bpy.data.objects.new("bow_contact_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    bow_aim_offset, bow_aim_rot = canonical_bow_grip_transform(rest_m_hand_l, rest_b_hand_l)
    bow_aim_mat = Matrix.Translation(bow_aim_offset) @ bow_aim_rot.to_4x4()
    bow_carry_offset, bow_carry_rot = canonical_bow_carry_transform(rest_m_hand_l, rest_b_hand_l)
    bow_carry_mat = Matrix.Translation(bow_carry_offset) @ bow_carry_rot.to_4x4()
    bow_root, bow_parts, proxy_meshes, proxy_mats = _create_proxy_bow_objects()

    try:
        for tr in rig.animation_data.nla_tracks:
            tr.mute = True

        front_dir = Vector((0.82, -1.0, 0.18)).normalized()
        ots_dir = Vector((-0.52, +1.0, 0.24)).normalized()

        # 2 rows x 3 cols:
        # Row 0 (top, Front-3/4): idle (carry grip), bow_shoot full draw (u=0.46, aim grip), release (u=0.58)
        # Row 1 (bot, OTS rear-right): idle (carry grip), bow_shoot full draw (u=0.46, aim grip), release (u=0.58)
        picks = [
            ("idle", 0.30, front_dir, 3.45, 0.96, bow_carry_mat),
            ("bow_shoot", 0.46, front_dir, 3.65, 1.04, bow_aim_mat),
            ("bow_shoot", 0.58, front_dir, 3.65, 1.04, bow_aim_mat),
            ("idle", 0.30, ots_dir, 3.35, 0.96, bow_carry_mat),
            ("bow_shoot", 0.46, ots_dir, 3.60, 1.04, bow_aim_mat),
            ("bow_shoot", 0.58, ots_dir, 3.60, 1.04, bow_aim_mat),
        ]

        tiles = []
        tmp_tile = os.path.join(bpy.app.tempdir, "bow_contact_tile.png")
        pb_hand_l = rig.pose.bones.get("hand_L")
        if pb_hand_l is None:
            fail("Missing hand_L pose bone for bow contact verification")

        for cname, frac, cdir, dist, tgt_z, grip_m in picks:
            target = Vector((0.0, -0.06, tgt_z))
            cam.location = target + cdir * dist
            cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()

            act = bpy.data.actions.get(cname)
            if act is None:
                fail(f"Missing action for bow contact sheet: {cname}")
            rig.animation_data.action = act
            f0, f1 = act.frame_range
            f_pick = max(1, int(round(f0 + (f1 - f0) * frac)))
            scene.frame_set(f_pick)
            bpy.context.view_layer.update()

            bow_root.matrix_world = rig.matrix_world @ pb_hand_l.matrix @ grip_m
            bpy.context.view_layer.update()

            scene.render.filepath = tmp_tile
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(tmp_tile)
            arr = np.array(img.pixels[:], dtype=np.float32).reshape(500, 400, 4)
            bpy.data.images.remove(img)
            tiles.append(arr)

        row0 = np.concatenate(tiles[0:3], axis=1)
        row1 = np.concatenate(tiles[3:6], axis=1)
        # Blender PNG pixel array row 0 is bottom of image, so stack [row1, row0]
        grid = np.concatenate([row1, row0], axis=0)
        out_img = bpy.data.images.new("bow_contact_grid", width=400 * 3, height=500 * 2, alpha=True)
        out_img.pixels.foreach_set(grid.ravel())
        out_img.filepath_raw = out_path
        out_img.file_format = "PNG"
        out_img.save()
        bpy.data.images.remove(out_img)
        print(f"WROTE_BOW_CONTACT {out_path}")
    finally:
        for p_obj in bow_parts:
            if p_obj.name in bpy.data.objects:
                bpy.data.objects.remove(p_obj, do_unlink=True)
        if bow_root.name in bpy.data.objects:
            bpy.data.objects.remove(bow_root, do_unlink=True)
        for m_data in proxy_meshes:
            if m_data.users == 0:
                bpy.data.meshes.remove(m_data)
        for mat in proxy_mats:
            if mat.users == 0:
                bpy.data.materials.remove(mat)
        if floor.name in bpy.data.objects:
            bpy.data.objects.remove(floor, do_unlink=True)
        if floor_mesh.users == 0:
            bpy.data.meshes.remove(floor_mesh)
        if fmat.users == 0:
            bpy.data.materials.remove(fmat)
        if cam.name in bpy.data.objects:
            bpy.data.objects.remove(cam, do_unlink=True)
        if cam_data.users == 0:
            bpy.data.cameras.remove(cam_data)
        scene.world = prev_world
        if bow_world.users == 0:
            bpy.data.worlds.remove(bow_world)

        rig.animation_data.action = None
        for tr in rig.animation_data.nla_tracks:
            tr.mute = False
        for pb in rig.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.location = (0.0, 0.0, 0.0)


def fix_occluded_armpit_albedo(mesh: Any) -> None:
    if not mesh.data.materials or not mesh.data.uv_layers.active:
        return
    mat = mesh.data.materials[0]
    if not mat or not mat.use_nodes:
        return
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if not bsdf or not bsdf.inputs["Base Color"].links:
        return
    tex_node = bsdf.inputs["Base Color"].links[0].from_node
    if tex_node.type != "TEX_IMAGE" or not tex_node.image:
        return
    img = tex_node.image
    w, h = img.size
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    arr = arr.reshape(h, w, 4)

    mw = mesh.matrix_world
    uv_data = mesh.data.uv_layers.active.data
    patched = 0
    for poly in mesh.data.polygons:
        c = mw @ poly.center
        if 0.14 <= abs(c.x) <= 0.255 and -0.11 <= c.y <= 0.065 and 1.15 <= c.z <= 1.41:
            uvs = [uv_data[li].uv for li in poly.loop_indices]
            u0 = max(0, int(math.floor(min(uv.x for uv in uvs) * w)) - 2)
            u1 = min(w - 1, int(math.ceil(max(uv.x for uv in uvs) * w)) + 2)
            v0 = max(0, int(math.floor(min(uv.y for uv in uvs) * h)) - 2)
            v1 = min(h - 1, int(math.ceil(max(uv.y for uv in uvs) * h)) + 2)
            patch = arr[v0 : v1 + 1, u0 : u1 + 1]
            mask = (patch[:, :, 0] > patch[:, :, 1] * 1.06) & (patch[:, :, 0] > 0.15)
            if np.any(mask):
                patched += int(np.sum(mask))
                patch[mask, 0] = 0.085
                patch[mask, 1] = 0.098
                patch[mask, 2] = 0.075
    if patched > 0:
        img.pixels.foreach_set(arr.ravel())
        img.pack()
    print(f"ARMPIT_SHADOW_CLEANUP patched_texels={patched}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--contact", required=True)
    p.add_argument("--tool-contact", dest="tool_contact", default=None)
    p.add_argument("--bow-contact", dest="bow_contact", default=None)
    args = p.parse_args(script_args())

    mocap_dir = r"C:\GameDev\assets\inbox\mocap_masculine"
    ual_path = r"C:\GameDev\assets\inbox\ual_standard\AnimationLibrary_Godot_Standard.gltf"

    tmp_tpose = os.path.join(tempfile.gettempdir(), "rpm_tpose_nodes.glb")
    strip_skin_glb(os.path.join(mocap_dir, "Masculine_TPose.glb"), tmp_tpose)
    reset_scene()
    tp_objs = {o.name: o for o in import_model(tmp_tpose)}
    bpy.context.view_layer.update()
    tpose_rs0 = {k: o.matrix_world.to_3x3().normalized() for k, o in tp_objs.items()}
    tpose_ps0 = {k: o.matrix_world.translation.copy() for k, o in tp_objs.items()}
    tpose_hips_z = tpose_ps0["Hips"].z

    reset_scene()
    rpm_specs = [
        ("idle", "M_Standing_Idle_001.glb", True, True),
        ("walk", "M_Walk_001.glb", True, True),
        ("jog", "M_Jog_001.glb", True, True),
        ("run", "M_Run_001.glb", True, True),
        ("walk_back", "M_Walk_Backwards_001.glb", True, True),
        ("strafe_left", "M_Walk_Strafe_Left_002.glb", True, True),
        ("strafe_right", "M_Walk_Strafe_Right_002.glb", True, True),
        ("crouch_walk", "M_Crouch_Walk_003.glb", True, True),
    ]
    sampled_clips = []
    for cname, fname, is_loop, gclip in rpm_specs:
        f_rot, f_hips, us0, bs0, hz = sample_rpm_clip(
            os.path.join(mocap_dir, fname), tpose_rs0, tpose_ps0, tpose_hips_z
        )
        sampled_clips.append((cname, f_rot, f_hips, us0, bs0, hz, is_loop, gclip, None, False))

    ual_data = sample_ual_clips(
        ual_path,
        ["Crouch_Idle_Loop", "Punch_Cross", "Punch_Jab", "Jump_Start", "Jump_Loop", "Jump_Land"],
    )
    pc_cache = ual_data["Punch_Cross"]

    for cname, ual_name, is_loop, gclip, trim_start, is_punch in (
        ("crouch_idle", "Crouch_Idle_Loop", True, True, 0, False),
        ("attack", "Punch_Cross", False, True, 0, True),
        ("attack_left", "Punch_Jab", False, True, 0, True),
        ("jump_start", "Jump_Start", False, False, 2, False),
        ("jump_air", "Jump_Loop", True, False, 0, False),
        ("jump_land", "Jump_Land", False, True, 2, False),
    ):
        u_rot, u_hips, u_us0, u_bs0, u_hz = ual_data[ual_name]
        if trim_start > 0 and len(u_rot) > trim_start + 4:
            u_rot = u_rot[trim_start:]
            u_hips = u_hips[trim_start:]
        fcurve = None
        if is_punch:
            nf = len(u_rot)
            fcurve = []
            for idx in range(nf):
                u = idx / max(1, nf - 1)
                # Smoothly clench both fists into solid boxer guard & straight-wrist strike, relaxing at end
                c = smoothstep(0.0, 0.14, u) * (1.0 - smoothstep(0.78, 1.0, u) * 0.75)
                fcurve.append((0.75 * c + 0.15, 0.75 * c + 0.15))
                if cname == "attack":
                    fcurve[-1] = (0.80 * c + 0.15, 0.98 * c + 0.02)
                else:
                    fcurve[-1] = (0.98 * c + 0.02, 0.80 * c + 0.15)
        sampled_clips.append((cname, u_rot, u_hips, u_us0, u_bs0, u_hz, is_loop, gclip, fcurve, is_punch))

    # 3. Reset clean scene, import & weld frontier_survivor.glb, build 34-bone twist rig & skin
    reset_scene()
    bpy.context.scene.render.fps = 24
    imported = import_model(args.src)
    meshes = mesh_objects(imported)
    if not meshes:
        fail(f"No mesh in {args.src}")
    select_only(meshes)
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    if len(meshes) > 1:
        select_only(meshes, active=meshes[0])
        bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active
    select_only([mesh])
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=0.0001)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.shade_smooth()
    fix_occluded_armpit_albedo(mesh)

    lo, hi = world_bounds([mesh])
    height = hi.z - lo.z

    bones = build_anatomical_bones()
    rig = create_armature(bones)
    skin_anatomical_survivor(mesh, rig, height)

    bpy.context.view_layer.update()
    mw = rig.matrix_world
    mw3 = mw.to_3x3().normalized()
    rest_m = {b.name: (mw3 @ b.matrix_local.to_3x3()).normalized() for b in rig.data.bones}
    b_dict = {b.name: b for b in rig.data.bones}
    rest_u = {}
    for b in rig.data.bones:
        rest_u[b.name] = ((mw @ b.tail_local) - (mw @ b.head_local)).normalized()
    for prox, dist in (
        ("upperarm_L", "upperarm_twist_L"),
        ("upperarm_R", "upperarm_twist_R"),
        ("forearm_L", "forearm_twist_L"),
        ("forearm_R", "forearm_twist_R"),
        ("thigh_L", "thigh_twist_L"),
        ("thigh_R", "thigh_twist_R"),
    ):
        full_vec = ((mw @ b_dict[dist].tail_local) - (mw @ b_dict[prox].head_local)).normalized()
        rest_u[prox] = full_vec
        rest_u[dist] = full_vec

    # Build 3x3 anatomical rest bases for arms/hands/fingers (thumb/radial edge points forward -Y in survivor sculpt!)
    rest_b = {}
    for bname in ARM_BASIS_BONES:
        rest_b[bname] = make_orthonormal_basis(rest_u[bname], Vector((0.0, -1.0, 0.0)))

    # Build full-body kinetic-chain overhand bottle throw layered over live Punch_Cross footwork
    th_rot, th_hips, th_us0, th_bs0, th_hz, th_grip = build_overhand_throw_clip(
        pc_cache[0], pc_cache[1], pc_cache[2], pc_cache[3], rest_u, rest_b, pc_cache[4]
    )
    sampled_clips.append(("throw", th_rot, th_hips, th_us0, th_bs0, th_hz, False, True, th_grip, False))

    # Print exact canonical hand_R tool grip & hand_L bow grip in both Blender bone-local & Three.js glTF space
    log_canonical_tool_grip()
    log_canonical_bow_grip(rest_m["hand_L"], rest_b["hand_L"])

    # Build full-body kinetic-chain felling-axe chop (26f) layered over grounded Punch_Cross footwork
    axe_rot, axe_hips, axe_us0, axe_bs0, axe_hz, axe_grip = build_axe_swing_clip(
        pc_cache[0], pc_cache[1], pc_cache[2], pc_cache[3], rest_u, rest_b, pc_cache[4]
    )
    sampled_clips.append(("axe_swing", axe_rot, axe_hips, axe_us0, axe_bs0, axe_hz, False, True, axe_grip, False))

    # Build full-body kinetic-chain overhead pickaxe strike (28f) layered over live Punch_Cross footwork
    pick_rot, pick_hips, pick_us0, pick_bs0, pick_hz, pick_grip = build_pickaxe_swing_clip(
        pc_cache[0], pc_cache[1], pc_cache[2], pc_cache[3], rest_u, rest_b, pc_cache[4]
    )
    sampled_clips.append(("pickaxe_swing", pick_rot, pick_hips, pick_us0, pick_bs0, pick_hz, False, True, pick_grip, False))

    # Build full-body kinetic-chain compound bow draw, anchor, release, and recovery (28f)
    bow_rot, bow_hips, bow_us0, bow_bs0, bow_hz, bow_grip = build_bow_shoot_clip(
        pc_cache[0], pc_cache[1], pc_cache[2], pc_cache[3], rest_u, rest_b, pc_cache[4]
    )
    sampled_clips.append(("bow_shoot", bow_rot, bow_hips, bow_us0, bow_bs0, bow_hz, False, True, bow_grip, False))

    surv_hips_z = (mw @ b_dict["pelvis"].head_local).z
    rig.animation_data_create()

    baked = []
    for cname, f_rot, f_hips, us0, bs0, hz, is_loop, gclip, fcurve, lock_wr in sampled_clips:
        act, n_frames, lp = bake_retargeted_action(
            rig,
            rest_m,
            rest_u,
            rest_b,
            surv_hips_z,
            cname,
            f_rot,
            f_hips,
            us0,
            bs0,
            hz,
            is_loop,
            ground_clip=gclip,
            fist_curve=fcurve,
            lock_punch_wrists=lock_wr,
        )
        baked.append((cname, act, n_frames, lp))

    rig.animation_data.action = None
    for pb in rig.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)

    for cname, act, _nf, _lp in baked:
        track = rig.animation_data.nla_tracks.new()
        track.name = cname
        strip = track.strips.new(cname, 1, act)
        strip.name = cname
        if getattr(strip, "action_slot", None) is None and getattr(act, "slots", None):
            strip.action_slot = act.slots[0]

    render_12panel_contact(rig, args.contact)

    if args.tool_contact:
        render_tool_contact(rig, args.tool_contact)

    if args.bow_contact:
        render_bow_contact(rig, rest_m["hand_L"], rest_b["hand_L"], args.bow_contact)

    leftover_proxies = [
        o.name for o in bpy.data.objects if o.name.startswith(("tool_proxy_", "bow_proxy_"))
    ]
    if leftover_proxies:
        fail(f"Temporary proxy objects were not cleaned up before GLB export: {leftover_proxies}")

    for obj in bpy.data.objects:
        obj.select_set(obj == rig or obj == mesh)
    bpy.context.view_layer.objects.active = rig
    options = dict(
        filepath=args.out,
        export_format="GLB",
        use_selection=True,
        export_skins=True,
        export_yup=True,
        export_def_bones=False,
        export_animations=True,
        export_animation_mode="NLA_TRACKS",
        export_image_format="JPEG",
    )
    try:
        bpy.ops.export_scene.gltf(export_image_quality=90, **options)
    except TypeError:
        bpy.ops.export_scene.gltf(**options)

    size_mb = os.path.getsize(args.out) / (1024.0 * 1024.0)
    print(
        f"WROTE_MOCAP_GLB {args.out} ({size_mb:.2f} MB) bones={len(rig.data.bones)} clips="
        + ",".join(n for n, _, _, _ in baked)
    )


if __name__ == "__main__":
    main()
