"""AAA 31-Bone Twist-Rig + Live-Actor Optical Motion Capture Retargeting Pipeline
for Overgrown Frontier's hostile scavenger raider asset.

Combines:
  1. Welded ~18k-vertex mesh + 31-bone anatomical skeleton (clavicles, upperarm/forearm/thigh
     twist bones, articulated hand + finger curl bones, 3-segment spine, neck/head).
  2. Geodesic voxel-heat skinning + hip-pouch torso lock + shoulder-cap stabilization +
     leg separation (0 unweighted verts, <= 4 influences/vert).
  3. Exact orthonormal rest-frame retargeting from:
       - ReadyPlayerMe Masculine Optical MoCap (idle, walk, jog, run)
       - Quaternius Universal Animation Library (attack=Punch_Cross, hit=Hit_Chest, death=Death01)
     with seamless loop closure and grounded sole / fall-floor calibration.
"""
import argparse
import json
import math
import os
import struct
import sys
import tempfile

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


def smoothstep(edge0, edge1, x):
    if abs(edge1 - edge0) < 1e-8:
        return 0.0 if x < edge0 else 1.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def swing_matrix(u_from: Vector, u_to: Vector) -> Matrix:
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


def decompose_swing_twist(rot_mat: Matrix, twist_axis: Vector):
    q = rot_mat.to_quaternion().normalized()
    ax = twist_axis.normalized()
    proj = ax * Vector((q.x, q.y, q.z)).dot(ax)
    q_twist = Quaternion((q.w, proj.x, proj.y, proj.z))
    if q_twist.magnitude < 1e-8:
        q_twist = Quaternion((1.0, 0.0, 0.0, 0.0))
    else:
        q_twist.normalize()
    q_swing = q @ q_twist.inverted()
    q_swing.normalize()
    return q_swing.to_matrix(), q_twist.to_matrix()


def strip_skin_glb(src_path: str, dst_path: str):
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
# 1. 31-Bone Anatomical Human Skeleton Fitted to frontier_raider.glb
# Blender space: Z up, soles at Z=0, faces -Y, left = +X.
# ---------------------------------------------------------------------------
def build_anatomical_bones():
    sh = Vector((0.205, 0.015, 1.445))
    el = Vector((0.325, 0.005, 1.165))
    wr = Vector((0.398, -0.075, 0.955))
    kn = Vector((0.410, -0.112, 0.880))
    tp = Vector((0.412, -0.115, 0.790))
    ua_mid = sh.lerp(el, 0.50)
    fa_mid = el.lerp(wr, 0.50)

    hip = Vector((0.118, -0.008, 0.895))
    knee = Vector((0.132, 0.016, 0.485))
    ank = Vector((0.160, 0.028, 0.115))
    ball = Vector((0.174, -0.088, 0.038))
    toe = Vector((0.180, -0.182, 0.032))
    th_mid = hip.lerp(knee, 0.52)

    specs = [
        ("root", None, Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.22, 0.0)), False, False),
        ("pelvis", "root", Vector((0.0, -0.010, 0.900)), Vector((0.0, -0.032, 1.025)), True, False),
        ("spine_01", "pelvis", Vector((0.0, -0.032, 1.025)), Vector((0.0, -0.040, 1.180)), True, False),
        ("spine_02", "spine_01", Vector((0.0, -0.040, 1.180)), Vector((0.0, -0.030, 1.345)), True, False),
        ("spine_03", "spine_02", Vector((0.0, -0.030, 1.345)), Vector((0.0, -0.015, 1.495)), True, False),
        ("neck", "spine_03", Vector((0.0, -0.015, 1.495)), Vector((0.0, -0.032, 1.575)), True, False),
        ("head", "neck", Vector((0.0, -0.032, 1.575)), Vector((0.0, -0.050, 1.805)), True, False),
        # Arms + Twist + Palm/Fingers (mirrored _L / _R)
        ("clavicle_L", "spine_03", Vector((0.035, -0.015, 1.460)), sh, True, True),
        ("upperarm_L", "clavicle_L", sh, ua_mid, True, True),
        ("upperarm_twist_L", "upperarm_L", ua_mid, el, True, True),
        ("forearm_L", "upperarm_twist_L", el, fa_mid, True, True),
        ("forearm_twist_L", "forearm_L", fa_mid, wr, True, True),
        ("hand_L", "forearm_twist_L", wr, kn, True, True),
        ("fingers_L", "hand_L", kn, tp, True, True),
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


def create_armature(bones):
    arm_data = bpy.data.armatures.new("RaiderRig")
    rig = bpy.data.objects.new("RaiderRig", arm_data)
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
# 2. Smooth Geodesic Heat + Hip-Pouch & Shoulder Cap Anatomical Skinning
# ---------------------------------------------------------------------------
def skin_anatomical_raider(mesh, rig, height):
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

    arm_L = {"clavicle_L", "upperarm_L", "upperarm_twist_L", "forearm_L", "forearm_twist_L", "hand_L", "fingers_L"}
    arm_R = {"clavicle_R", "upperarm_R", "upperarm_twist_R", "forearm_R", "forearm_twist_R", "hand_R", "fingers_R"}
    arm_all = arm_L | arm_R
    distal_arm = {
        "forearm_L", "forearm_twist_L", "hand_L", "fingers_L",
        "forearm_R", "forearm_twist_R", "hand_R", "fingers_R",
    }
    leg_L = {"thigh_L", "thigh_twist_L", "shin_L", "foot_L", "toe_L"}
    leg_R = {"thigh_R", "thigh_twist_R", "shin_R", "foot_R", "toe_R"}
    torso_all = {"pelvis", "spine_01", "spine_02", "spine_03"}
    idx_to_name = {vg.index: vg.name for vg in mesh.vertex_groups}

    mw = mesh.matrix_world
    verts = mesh.data.vertices

    for v in verts:
        co = mw @ v.co
        x, y, z = co.x, co.y, co.z
        w = {idx_to_name[g.group]: g.weight for g in v.groups if g.weight > 1e-5}

        # A) Hanging Arms, Wrists & Articulated Fingers Isolation (clear of hip pouches!)
        if 0.72 <= z <= 1.42:
            arm_inner_x = 0.228 + max(0.0, (1.38 - z) * 0.26)
            if x > arm_inner_x:
                arm_t = smoothstep(arm_inner_x, arm_inner_x + 0.032, x)
                for bn in list(w.keys()):
                    if bn in torso_all or bn in leg_L or bn in leg_R or bn in arm_R:
                        w[bn] *= (1.0 - arm_t)
                if z < 0.96 and x > 0.335:
                    if z < 0.870:
                        f_t = smoothstep(0.890, 0.820, z)
                        w = {"fingers_L": 0.25 + 0.75 * f_t, "hand_L": 0.75 * (1.0 - f_t)}
                    else:
                        h_t = smoothstep(0.965, 0.895, z)
                        w = {"hand_L": 0.25 + 0.75 * h_t, "forearm_twist_L": 0.75 * (1.0 - h_t)}
            elif x < -arm_inner_x:
                arm_t = smoothstep(arm_inner_x, arm_inner_x + 0.032, -x)
                for bn in list(w.keys()):
                    if bn in torso_all or bn in leg_L or bn in leg_R or bn in arm_L:
                        w[bn] *= (1.0 - arm_t)
                if z < 0.96 and x < -0.335:
                    if z < 0.870:
                        f_t = smoothstep(0.890, 0.820, z)
                        w = {"fingers_R": 0.25 + 0.75 * f_t, "hand_R": 0.75 * (1.0 - f_t)}
                    else:
                        h_t = smoothstep(0.965, 0.895, z)
                        w = {"hand_R": 0.25 + 0.75 * h_t, "forearm_twist_R": 0.75 * (1.0 - h_t)}

        # B) Shoulder Cap Stabilization (z > 1.38, |x| < 0.245 rides on clavicle + spine_03)
        if z > 1.38 and abs(x) < 0.245:
            cap_z = smoothstep(1.38, 1.45, z)
            cap_x = smoothstep(0.245, 0.175, abs(x))
            cap_t = cap_z * (0.45 + 0.55 * cap_x)
            if cap_t > 0.02:
                clav_name = "clavicle_L" if x >= 0 else "clavicle_R"
                for bn in list(w.keys()):
                    if bn in ("upperarm_L", "upperarm_twist_L", "upperarm_R", "upperarm_twist_R") or bn in distal_arm:
                        w[bn] *= (1.0 - cap_t * 0.88)
                w[clav_name] = w.get(clav_name, 0.0) + cap_t * 0.62
                w["spine_03"] = w.get("spine_03", 0.0) + cap_t * 0.38

        # C) Torso Core & Hip Pouches Isolation (never pulled by forearms/hands!)
        if abs(x) < 0.295 and 0.74 <= z <= 1.48:
            core_t = smoothstep(0.295, 0.220, abs(x))
            for bn in list(w.keys()):
                if bn in distal_arm:
                    w[bn] *= (1.0 - core_t)
                if z < 1.24 and bn in ("upperarm_L", "upperarm_twist_L", "upperarm_R", "upperarm_twist_R"):
                    w[bn] *= (1.0 - core_t)
            # Belt hip pouches (z in [0.90, 1.07], |x| in [0.16, 0.28]) lock cleanly to pelvis/spine_01
            if 0.90 <= z <= 1.07 and 0.16 <= abs(x) <= 0.285:
                for bn in list(w.keys()):
                    if bn in arm_all:
                        w[bn] = 0.0
                w["pelvis"] = w.get("pelvis", 0.0) + 0.65
                w["spine_01"] = w.get("spine_01", 0.0) + 0.35

        # D) Strict Left/Right Leg Separation inside leg corridor (|x| < 0.295)
        if z < 0.86 and abs(x) < 0.295:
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

        # E) Hood & Gas-Mask Head Rigidity
        if z > 1.54 and abs(x) < 0.165:
            ht = smoothstep(1.54, 1.61, z)
            for bn in list(w.keys()):
                if bn not in ("head", "neck"):
                    w[bn] *= (1.0 - ht)
            w["head"] = w.get("head", 0.0) + ht * 1.25

        cleaned = [(k, val) for k, val in w.items() if val > 1e-4]
        if not cleaned:
            if z > 1.54:
                cleaned = [("head", 1.0)]
            elif z >= 0.72 and abs(x) >= 0.32:
                cleaned = [("hand_L" if x >= 0 else "hand_R", 1.0)]
            elif z > 0.88:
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

    select_only([mesh])
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
    bpy.ops.object.vertex_group_smooth(group_select_mode="ALL", factor=0.48, repeat=6, expand=0.0)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    unweighted = sum(1 for v in verts if not any(g.weight > 0.001 for g in v.groups))
    max_inf = max((sum(1 for g in v.groups if g.weight > 0.001) for v in verts), default=0)
    print(f"QA_SKIN verts={len(verts)} unweighted={unweighted} max_inf={max_inf}")
    if unweighted > 0 or max_inf > 4:
        fail(f"Skin QA failed: unweighted={unweighted} max_inf={max_inf}")


# ---------------------------------------------------------------------------
# 3. Exact Orthonormal Motion-Capture Retargeting Engine (RPM + UAL -> Raider)
# ---------------------------------------------------------------------------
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
    "fingers_L": ("LeftHandMiddle1", "LeftHandMiddle3", True),
    "fingers_R": ("RightHandMiddle1", "RightHandMiddle3", True),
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
    "fingers_L": ("DEF-f_middle.01.L", True),
    "fingers_R": ("DEF-f_middle.01.R", True),
    "thigh_L": ("DEF-thigh.L", True),
    "thigh_R": ("DEF-thigh.R", True),
    "shin_L": ("DEF-shin.L", True),
    "shin_R": ("DEF-shin.R", True),
    "foot_L": ("DEF-foot.L", True),
    "foot_R": ("DEF-foot.R", True),
    "toe_L": ("DEF-toe.L", True),
    "toe_R": ("DEF-toe.R", True),
}


def sample_rpm_clip(clip_path: str, tpose_rs0: dict, tpose_ps0: dict, tpose_hips_z: float):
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
    for tname, (sname, schild, align_shaft) in RPM_MAP.items():
        if align_shaft and schild and sname in tpose_ps0 and schild in tpose_ps0:
            us0[tname] = (tpose_ps0[schild] - tpose_ps0[sname]).normalized()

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

    return frames_rot, frames_hips, us0, tpose_hips_z


def sample_ual_clips(ual_path: str, action_names: list[str]):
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
    for tname, (sname, align_shaft) in UAL_MAP.items():
        b = ual_rig.data.bones.get(sname)
        if b:
            rs0[tname] = (mw3 @ b.matrix_local.to_3x3()).normalized()
            if align_shaft:
                us0[tname] = ((mw @ b.tail_local) - (mw @ b.head_local)).normalized()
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
        results[aname] = (frames_rot, frames_hips, us0, hips_rest_z)

    for o in list(bpy.data.objects):
        if o not in before_objs:
            bpy.data.objects.remove(o, do_unlink=True)
    for a in list(bpy.data.actions):
        if a not in before_acts:
            bpy.data.actions.remove(a)

    return results


def measure_lowest_sole_z(rig):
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


def measure_lowest_body_z(rig):
    bpy.context.view_layer.update()
    mw = rig.matrix_world
    min_z = measure_lowest_sole_z(rig)
    for bname, pad in (
        ("pelvis", 0.11),
        ("spine_02", 0.12),
        ("head", 0.11),
        ("shin_L", 0.06),
        ("shin_R", 0.06),
        ("hand_L", 0.04),
        ("hand_R", 0.04),
    ):
        pb = rig.pose.bones.get(bname)
        if pb:
            min_z = min(min_z, (mw @ pb.head).z - pad, (mw @ pb.tail).z - pad)
    return min_z


def apply_retargeted_frame(rig, rest_m: dict, rest_u: dict, f_rot: dict, us0: dict, hips_offset: Vector):
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)

    w_target = {}
    for bname in ("pelvis", "spine_01", "spine_02", "spine_03", "neck", "head"):
        w_target[bname] = f_rot.get(bname, Matrix.Identity(3))

    for bname in ("clavicle_L", "clavicle_R"):
        wd = f_rot.get(bname, Matrix.Identity(3))
        q_clav = Quaternion((1.0, 0.0, 0.0, 0.0)).slerp(wd.to_quaternion().normalized(), 0.55)
        w_target[bname] = q_clav.to_matrix()

    for bname in ("hand_L", "hand_R", "fingers_L", "fingers_R", "shin_L", "shin_R", "foot_L", "foot_R", "toe_L", "toe_R"):
        wd = f_rot.get(bname, Matrix.Identity(3))
        if bname in us0 and bname in rest_u:
            align = swing_matrix(rest_u[bname], us0[bname])
            w_target[bname] = wd @ align
        else:
            w_target[bname] = wd

    # Subtle +5.5 deg outward flare on upper arms so elbows/hands clear the belt hip pouches!
    flare_L = Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(-5.5)).to_matrix()
    flare_R = Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(5.5)).to_matrix()

    for base_b, twist_b, twist_share, extra_flare in (
        ("upperarm_L", "upperarm_twist_L", 0.55, flare_L),
        ("upperarm_R", "upperarm_twist_R", 0.55, flare_R),
        ("forearm_L", "forearm_twist_L", 0.60, None),
        ("forearm_R", "forearm_twist_R", 0.60, None),
        ("thigh_L", "thigh_twist_L", 0.45, None),
        ("thigh_R", "thigh_twist_R", 0.45, None),
    ):
        wd = f_rot.get(base_b, Matrix.Identity(3))
        align = swing_matrix(rest_u[base_b], us0[base_b]) if (base_b in us0 and base_b in rest_u) else Matrix.Identity(3)
        full_w = wd @ align
        if extra_flare is not None:
            full_w = extra_flare @ full_w
        new_shaft = (full_w @ rest_u[base_b]).normalized()
        swing_m, twist_m = decompose_swing_twist(full_w, new_shaft)
        q_tw = twist_m.to_quaternion()
        q_partial = Quaternion((1.0, 0.0, 0.0, 0.0)).slerp(q_tw, 1.0 - twist_share)
        w_target[base_b] = q_partial.to_matrix() @ swing_m
        w_target[twist_b] = full_w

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


def bake_retargeted_action(
    rig,
    rest_m: dict,
    rest_u: dict,
    raider_hips_z: float,
    name: str,
    frames_rot: list,
    frames_hips: list,
    us0: dict,
    src_hips_rest_z: float,
    loop: bool,
    strip_xy_drift: bool = True,
    ground_mode: str = "stance",
):
    n = len(frames_rot)
    if n < 2:
        fail(f"Clip {name} too short: {n}")

    h0 = frames_hips[0]
    h1 = frames_hips[-1]
    scale_z = raider_hips_z / max(0.4, src_hips_rest_z)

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

    if ground_mode == "stance":
        sole_samples = []
        for i in range(n):
            apply_retargeted_frame(rig, rest_m, rest_u, rots_closed[i], us0, hips_offsets[i])
            sole_samples.append(measure_lowest_sole_z(rig))
        baseline_z = float(np.percentile(sole_samples, 8))
        for i in range(n):
            hips_offsets[i].z -= baseline_z
            rem = sole_samples[i] - baseline_z
            if rem < -0.004:
                hips_offsets[i].z -= (rem + 0.002)
    elif ground_mode == "fall":
        # Anchor standing start at Z=0 and keep body parts above floor during collapse!
        apply_retargeted_frame(rig, rest_m, rest_u, rots_closed[0], us0, hips_offsets[0])
        base0 = measure_lowest_sole_z(rig)
        for i in range(n):
            hips_offsets[i].z -= base0
            apply_retargeted_frame(rig, rest_m, rest_u, rots_closed[i], us0, hips_offsets[i])
            body_z = measure_lowest_body_z(rig)
            if body_z < 0.0:
                hips_offsets[i].z -= body_z

    action = bpy.data.actions.new(name)
    rig.animation_data.action = action
    min_sole = float("inf")
    max_sole = float("-inf")
    for i in range(n):
        frame_no = i + 1
        apply_retargeted_frame(rig, rest_m, rest_u, rots_closed[i], us0, hips_offsets[i])
        sz = measure_lowest_sole_z(rig) if ground_mode == "stance" else measure_lowest_body_z(rig)
        min_sole = min(min_sole, sz)
        max_sole = max(max_sole, sz)
        for pb in rig.pose.bones:
            pb.keyframe_insert("rotation_quaternion", frame=frame_no)
            if pb.name == "pelvis":
                pb.keyframe_insert("location", frame=frame_no)

    print(f"MOCAP_BAKED {name:14s} frames={n:3d} loop={str(loop):5s} min_z=[{min_sole:+.4f}, {max_sole:+.4f}]m")
    return action, n, loop


# ---------------------------------------------------------------------------
# 4. 6-Panel Contact Sheet (Idle, Walk, Jog, Run, Attack, Death)
# ---------------------------------------------------------------------------
def render_6panel_contact(rig, out_path: str):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = 420
    scene.render.resolution_y = 560
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"

    world = bpy.data.worlds.new("mocap_contact_world")
    world.color = (0.14, 0.15, 0.17)
    scene.world = world

    bpy.ops.mesh.primitive_plane_add(size=5.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    fmat = bpy.data.materials.new("mocap_floor")
    fmat.diffuse_color = (0.24, 0.25, 0.23, 1.0)
    floor.data.materials.append(fmat)

    cam_data = bpy.data.cameras.new("mocap_cam")
    cam_data.lens = 55
    cam = bpy.data.objects.new("mocap_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    target = Vector((0.0, -0.02, 0.88))
    cam_dir = Vector((0.80, -1.0, 0.22)).normalized()
    cam.location = target + cam_dir * 3.55
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()

    for tr in rig.animation_data.nla_tracks:
        tr.mute = True

    picks = [
        ("idle", 0.30),
        ("walk", 0.22),
        ("jog", 0.25),
        ("run", 0.28),
        ("attack", 0.44),
        ("death", 0.88),
    ]
    tiles = []
    tmp_tile = os.path.join(bpy.app.tempdir, "raider_tile.png")
    for cname, frac in picks:
        act = bpy.data.actions.get(cname)
        rig.animation_data.action = act
        f0, f1 = act.frame_range
        f_pick = max(1, int(round(f0 + (f1 - f0) * frac)))
        scene.frame_set(f_pick)
        bpy.context.view_layer.update()
        scene.render.filepath = tmp_tile
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(tmp_tile)
        arr = np.array(img.pixels[:], dtype=np.float32).reshape(560, 420, 4)
        bpy.data.images.remove(img)
        tiles.append(arr)

    top_row = np.concatenate(tiles[:3], axis=1)
    bot_row = np.concatenate(tiles[3:], axis=1)
    grid = np.concatenate([bot_row, top_row], axis=0)
    out_img = bpy.data.images.new("raider_grid", width=420 * 3, height=560 * 2, alpha=True)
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


def fix_occluded_albedo(mesh):
    """Clean bright unprojected white spots in armpit/collar seams and inside palms."""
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
    patched_jacket = 0
    patched_hands = 0
    for poly in mesh.data.polygons:
        c = mw @ poly.center
        uvs = [uv_data[li].uv for li in poly.loop_indices]
        u0 = max(0, int(math.floor(min(uv.x for uv in uvs) * w)) - 2)
        u1 = min(w - 1, int(math.ceil(max(uv.x for uv in uvs) * w)) + 2)
        v0 = max(0, int(math.floor(min(uv.y for uv in uvs) * h)) - 2)
        v1 = min(h - 1, int(math.ceil(max(uv.y for uv in uvs) * h)) + 2)
        patch = arr[v0 : v1 + 1, u0 : u1 + 1]

        # 1. Inner hands/palms white background patches -> weathered skin tone
        if abs(c.x) > 0.34 and 0.77 <= c.z <= 0.96:
            mask = (patch[:, :, 0] > 0.68) & (patch[:, :, 1] > 0.65) & (patch[:, :, 2] > 0.62)
            if np.any(mask):
                patched_hands += int(np.sum(mask))
                patch[mask, 0] = 0.42
                patch[mask, 1] = 0.30
                patch[mask, 2] = 0.24
        # 2. Collar / armpit / torso bright white projection slivers -> dark weathered jacket charcoal
        elif 1.12 <= c.z <= 1.56 and abs(c.x) <= 0.28:
            mask = (patch[:, :, 0] > 0.46) & (patch[:, :, 1] > 0.46) & (patch[:, :, 2] > 0.44)
            if np.any(mask):
                patched_jacket += int(np.sum(mask))
                patch[mask, 0] = 0.115
                patch[mask, 1] = 0.115
                patch[mask, 2] = 0.100

    if patched_jacket > 0 or patched_hands > 0:
        img.pixels.foreach_set(arr.ravel())
        img.pack()
    print(f"OCCLUDED_ALBEDO_CLEANUP jacket_texels={patched_jacket} hand_texels={patched_hands}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--contact", required=True)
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
        ("idle", "M_Standing_Idle_001.glb", True, True, "stance"),
        ("walk", "M_Walk_001.glb", True, True, "stance"),
        ("jog", "M_Jog_001.glb", True, True, "stance"),
        ("run", "M_Run_001.glb", True, True, "stance"),
    ]
    sampled_clips = []
    for cname, fname, is_loop, strip_xy, gmode in rpm_specs:
        f_rot, f_hips, us0, hz = sample_rpm_clip(
            os.path.join(mocap_dir, fname), tpose_rs0, tpose_ps0, tpose_hips_z
        )
        sampled_clips.append((cname, f_rot, f_hips, us0, hz, is_loop, strip_xy, gmode))

    ual_data = sample_ual_clips(ual_path, ["Punch_Cross", "Hit_Chest", "Death01"])
    for cname, ual_name, is_loop, strip_xy, gmode in (
        ("attack", "Punch_Cross", False, True, "stance"),
        ("hit", "Hit_Chest", False, True, "stance"),
        ("death", "Death01", False, False, "fall"),
    ):
        u_rot, u_hips, u_us0, u_hz = ual_data[ual_name]
        sampled_clips.append((cname, u_rot, u_hips, u_us0, u_hz, is_loop, strip_xy, gmode))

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
    fix_occluded_albedo(mesh)

    lo, hi = world_bounds([mesh])
    height = hi.z - lo.z

    bones = build_anatomical_bones()
    rig = create_armature(bones)
    skin_anatomical_raider(mesh, rig, height)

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

    raider_hips_z = (mw @ b_dict["pelvis"].head_local).z
    rig.animation_data_create()

    baked = []
    for cname, f_rot, f_hips, us0, hz, is_loop, strip_xy, gmode in sampled_clips:
        act, n_frames, lp = bake_retargeted_action(
            rig, rest_m, rest_u, raider_hips_z, cname, f_rot, f_hips, us0, hz, is_loop, strip_xy, gmode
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

    render_6panel_contact(rig, args.contact)

    for obj in bpy.data.objects:
        obj.select_set(obj == rig or obj == mesh)
    bpy.context.view_layer.objects.active = rig
    options = dict(
        filepath=args.out,
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_skins=True,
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
