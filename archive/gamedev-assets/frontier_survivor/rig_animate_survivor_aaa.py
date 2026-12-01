"""AAA Human Rigging, Anatomical Weight Cleanup, Foot-Locked 7-Clip Animation & Pose Verification
for Overgrown Frontier's survivor mesh.

Usage:
  blender.exe -b --factory-startup --python-exit-code 1 -P rig_animate_survivor_aaa.py -- \
      --in frontier_survivor.glb --out frontier_survivor_aaa.glb --contact survivor_anim_contact.png
"""
import argparse
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, r"C:\GameDev\tools")
from blender_common import (  # noqa: E402
    export_glb,
    fail,
    import_model,
    mesh_objects,
    reset_scene,
    script_args,
    select_only,
    world_bounds,
)

FPS = 30
X = Vector((1.0, 0.0, 0.0))
Y = Vector((0.0, 1.0, 0.0))
Z = Vector((0.0, 0.0, 1.0))
sin = math.sin
cos = math.cos
pi = math.pi


def smoothstep(edge0, edge1, x):
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def bump(t, start, peak, end):
    if t <= start or t >= end:
        return 0.0
    if t < peak:
        return smoothstep(start, peak, t)
    return 1.0 - smoothstep(peak, end, t)


# ---------------------------------------------------------------------------
# 1. Clean 25-Bone Human Skeleton (no dot-sanitization ambiguity in Three.js)
# Blender space after clean_asset.py: Z up, feet at Z=0, faces -Y, left = +X.
# ---------------------------------------------------------------------------
def build_human_bones():
    specs = [
        ("root", None, [0.0, 0.0, 0.0], [0.0, 0.22, 0.0], False, False),
        ("pelvis", "root", [0.0, -0.09, 0.87], [0.0, -0.10, 1.01], True, False),
        ("spine_01", "pelvis", [0.0, -0.10, 1.01], [0.0, -0.10, 1.16], True, False),
        ("spine_02", "spine_01", [0.0, -0.10, 1.16], [0.0, -0.11, 1.32], True, False),
        ("spine_03", "spine_02", [0.0, -0.11, 1.32], [0.0, -0.11, 1.47], True, False),
        ("backpack", "spine_02", [0.0, 0.06, 1.12], [0.0, 0.22, 1.32], True, False),
        ("neck", "spine_03", [0.0, -0.11, 1.47], [0.0, -0.12, 1.56], True, False),
        ("head", "neck", [0.0, -0.12, 1.56], [0.0, -0.13, 1.78], True, False),
        # Arms (mirrored _L -> _R)
        ("clavicle_L", "spine_03", [0.04, -0.10, 1.42], [0.19, -0.08, 1.41], True, True),
        ("upperarm_L", "clavicle_L", [0.19, -0.08, 1.41], [0.29, -0.07, 1.15], True, True),
        ("forearm_L", "upperarm_L", [0.29, -0.07, 1.15], [0.36, -0.12, 0.92], True, True),
        ("hand_L", "forearm_L", [0.36, -0.12, 0.92], [0.39, -0.14, 0.77], True, True),
        # Legs (mirrored _L -> _R)
        ("thigh_L", "pelvis", [0.11, -0.08, 0.87], [0.13, -0.08, 0.48], True, True),
        ("shin_L", "thigh_L", [0.13, -0.08, 0.48], [0.14, -0.04, 0.11], True, True),
        ("foot_L", "shin_L", [0.14, -0.04, 0.11], [0.15, -0.16, 0.04], True, True),
        ("toe_L", "foot_L", [0.15, -0.16, 0.04], [0.16, -0.24, 0.03], True, True),
    ]
    bones = []
    for name, parent, head, tail, deform, mirror in specs:
        bones.append(
            {"name": name, "parent": parent, "head": Vector(head), "tail": Vector(tail), "deform": deform}
        )
        if mirror:
            r_name = name[:-2] + "_R"
            r_parent = (parent[:-2] + "_R") if (parent and parent.endswith("_L")) else parent
            bones.append(
                {
                    "name": r_name,
                    "parent": r_parent,
                    "head": Vector((-head[0], head[1], head[2])),
                    "tail": Vector((-tail[0], tail[1], tail[2])),
                    "deform": deform,
                }
            )
    return bones


def create_armature(bones):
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
# 2. Watertight Voxel-Proxy Skinning + Surgical Anatomical Weight Cleanup
# ---------------------------------------------------------------------------
def skin_and_cleanup_weights(mesh, rig, height):
    mesh.vertex_groups.clear()
    for mod in [m for m in mesh.modifiers if m.type == "ARMATURE"]:
        mesh.modifiers.remove(mod)

    # First bind via watertight voxel proxy so bone heat always converges smoothly
    select_only([mesh])
    bpy.ops.object.duplicate()
    proxy = bpy.context.view_layer.objects.active
    proxy.name = "skin_proxy"
    proxy.parent = None
    proxy.data.remesh_voxel_size = height / 175.0
    proxy.data.use_remesh_fix_poles = False
    bpy.ops.object.voxel_remesh()

    select_only([proxy, rig], active=rig)
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")

    # Apply DATA_TRANSFER *before* adding the Armature modifier so modifier order is clean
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

    # Ensure every deform bone has a vertex group
    vg_by_name = {vg.name: vg for vg in mesh.vertex_groups}
    for b in rig.data.bones:
        if b.use_deform and b.name not in vg_by_name:
            vg_by_name[b.name] = mesh.vertex_groups.new(name=b.name)

    arm_bones = {"clavicle_L", "upperarm_L", "forearm_L", "hand_L", "clavicle_R", "upperarm_R", "forearm_R", "hand_R"}
    arm_L_bones = {"upperarm_L", "forearm_L", "hand_L"}
    arm_R_bones = {"upperarm_R", "forearm_R", "hand_R"}
    forearm_hand = {"forearm_L", "hand_L", "forearm_R", "hand_R"}
    leg_L_bones = {"thigh_L", "shin_L", "foot_L", "toe_L"}
    leg_R_bones = {"thigh_R", "shin_R", "foot_R", "toe_R"}
    torso_bones = {"pelvis", "spine_01", "spine_02", "spine_03", "backpack"}
    idx_to_name = {vg.index: vg.name for vg in mesh.vertex_groups}

    mw = mesh.matrix_world
    verts = mesh.data.vertices
    n_backpack_locked = 0

    for v in verts:
        co = mw @ v.co
        x, y, z = co.x, co.y, co.z

        # Read current weights as dict
        w = {}
        for g in v.groups:
            if g.weight > 1e-5:
                w[idx_to_name[g.group]] = g.weight

        # A) Rigid Backpack & Rolled Sleeping Mat Lock:
        # Everything behind the jacket back plane (y > 0.015, z in [0.80, 1.52]) is backpack/bedroll!
        # Prevents arms/elbows from rubber-pulling the rolled sleeping mat ends or pack sides.
        if y > 0.015 and 0.80 <= z <= 1.52:
            pack_blend = smoothstep(0.015, 0.050, y)
            if pack_blend > 0.01:
                for bname in list(w.keys()):
                    if bname in arm_bones or bname in leg_L_bones or bname in leg_R_bones:
                        w[bname] *= (1.0 - pack_blend)
                if pack_blend >= 0.85:
                    w = {"backpack": 0.80, "spine_02": 0.20}
                    n_backpack_locked += 1
                else:
                    w["backpack"] = w.get("backpack", 0.0) + pack_blend * 0.9

        # B) Hanging Arms & Hands Isolation (keep arms/hands 100% free of waist/jacket/backpack/thigh pull)
        # Arm tube centerline runs from shoulder (0.20, -0.08, 1.40) -> wrist (0.36, -0.12, 0.92) -> fingertips (0.39, -0.14, 0.72)
        if 0.66 <= z <= 1.38 and y < 0.012:
            # Expected inner edge of hanging arm at height z
            arm_inner_x = 0.215 + max(0.0, (1.36 - z) * 0.16)
            if x > arm_inner_x:
                arm_t = smoothstep(arm_inner_x, arm_inner_x + 0.032, x)
                for bname in list(w.keys()):
                    if bname in torso_bones or bname in leg_L_bones or bname in leg_R_bones or bname in arm_R_bones:
                        w[bname] *= (1.0 - arm_t)
                # Explicit hand/finger lock below wrist (z < 0.94, x > 0.29) so fingertips NEVER detach!
                if z < 0.94 and x > 0.29:
                    hand_t = smoothstep(0.94, 0.87, z)
                    w = {"hand_L": 0.25 + 0.75 * hand_t, "forearm_L": 0.75 * (1.0 - hand_t)}
            elif x < -arm_inner_x:
                arm_t = smoothstep(arm_inner_x, arm_inner_x + 0.032, -x)
                for bname in list(w.keys()):
                    if bname in torso_bones or bname in leg_L_bones or bname in leg_R_bones or bname in arm_L_bones:
                        w[bname] *= (1.0 - arm_t)
                if z < 0.94 and x < -0.29:
                    hand_t = smoothstep(0.94, 0.87, z)
                    w = {"hand_R": 0.25 + 0.75 * hand_t, "forearm_R": 0.75 * (1.0 - hand_t)}

        # C) Torso Core & Hip-Pouch Protection (forearms/hands never pull jacket hem, waist, or thigh pouch)
        if abs(x) < 0.275 and 0.68 <= z <= 1.46:
            core_t = smoothstep(0.275, 0.215, abs(x))
            for bname in list(w.keys()):
                if bname in forearm_hand:
                    w[bname] *= (1.0 - core_t)
                if z < 1.24 and bname in ("upperarm_L", "upperarm_R"):
                    w[bname] *= (1.0 - core_t)

        # D) Strict Left/Right Leg Separation (ONLY inside leg corridor |x| < 0.285 — never touches hanging hands!)
        if z < 0.84 and abs(x) < 0.285:
            if x > 0.012:
                sep = smoothstep(0.012, 0.032, x)
                for bname in list(w.keys()):
                    if bname in leg_R_bones or bname in arm_bones:
                        w[bname] *= (1.0 - sep)
            elif x < -0.012:
                sep = smoothstep(0.012, 0.032, -x)
                for bname in list(w.keys()):
                    if bname in leg_L_bones or bname in arm_bones:
                        w[bname] *= (1.0 - sep)

        # E) Head & Knit Watch Cap Rigidity (no neck/shoulder pulling on face or beanie)
        if z > 1.54 and abs(x) < 0.15:
            head_t = smoothstep(1.54, 1.60, z)
            for bname in list(w.keys()):
                if bname not in ("head", "neck"):
                    w[bname] *= (1.0 - head_t)
            w["head"] = w.get("head", 0.0) + head_t * 1.2

        # Keep top 4 influences and normalize cleanly
        cleaned = [(k, val) for k, val in w.items() if val > 1e-4]
        if not cleaned:
            if z > 1.54:
                cleaned = [("head", 1.0)]
            elif z >= 0.66 and abs(x) >= 0.285 and y < 0.04:
                cleaned = [("hand_L" if x >= 0 else "hand_R", 1.0)]
            elif z > 0.86:
                cleaned = [("spine_02", 1.0)]
            else:
                cleaned = [("thigh_L" if x >= 0 else "thigh_R", 1.0)]
        cleaned.sort(key=lambda kv: kv[1], reverse=True)
        cleaned = cleaned[:4]
        total = sum(val for _, val in cleaned)
        cleaned = [(k, val / total) for k, val in cleaned]

        # Write back
        for g in list(v.groups):
            mesh.vertex_groups[g.group].remove([v.index])
        for bname, val in cleaned:
            vg_by_name[bname].add([v.index], val, "REPLACE")

    # Smooth joint transitions cleanly across the welded topology + strict max-4 limit & normalize
    select_only([mesh])
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
    bpy.ops.object.vertex_group_smooth(group_select_mode="ALL", factor=0.45, repeat=4, expand=0.0)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Fail-fast quantitative QA checks
    unweighted = sum(1 for v in verts if not any(g.weight > 0.001 for g in v.groups))
    max_inf = max((sum(1 for g in v.groups if g.weight > 0.001) for v in verts), default=0)
    print(f"QA_WEIGHTS verts={len(verts)} unweighted={unweighted} max_influences={max_inf} backpack_locked={n_backpack_locked}")
    if unweighted > 0:
        fail(f"Found {unweighted} unweighted vertices")
    if max_inf > 4:
        fail(f"Found vertex with {max_inf} > 4 bone influences")


# ---------------------------------------------------------------------------
# 3. Natural Human Survival Animation Clips (30 fps, Armature-Space Rotations)
# Sign convention (Z up, faces -Y, left +X):
#   Downward bones (arms/legs):
#     -X = swing FORWARD (-Y), +X = swing BACKWARD (+Y) / knee flexion
#     For upperarm_L (+X): +Y adducts arm INWARD toward ribs; for upperarm_R (-X): -Y adducts INWARD
#   Upward bones (spine/neck/head):
#     +X = lean/pitch FORWARD (-Y), -X = lean/pitch BACKWARD / look UP
#     +Z = turn LEFT (CCW from above), -Z = turn RIGHT (CW from above)
# ---------------------------------------------------------------------------
def pose_idle(t):
    p = 2.0 * pi * t
    breath = sin(p)
    shift = sin(p * 0.5)
    scan = sin(p - 0.8) * 0.65 + sin(2.0 * p + 0.3) * 0.35
    pose = {
        "pelvis": (1.5, 1.2 * shift, 2.0 * shift),
        "spine_01": (2.0 + 0.8 * breath, -0.8 * shift, -1.5 * shift),
        "spine_02": (2.5 + 1.4 * breath, -0.6 * shift, -1.0 * shift),
        "spine_03": (1.5 + 1.6 * breath, 0.0, 1.0 * scan),
        "neck": (-2.5 - 1.0 * breath, 0.0, 4.0 * scan),
        "head": (-2.0 + 1.2 * sin(p + 0.5), 1.5 * shift, 6.5 * scan),
        # Lower arms smoothly out of A-pose into relaxed survival stance!
        "clavicle_L": (0.0, 2.5 + 1.2 * breath, -1.5),
        "clavicle_R": (0.0, -2.5 - 1.2 * breath, 1.5),
        "upperarm_L": (3.0 + 1.8 * breath, 16.5 + 0.8 * breath, 4.0),
        "upperarm_R": (4.5 + 1.8 * sin(p + 0.4), -16.5 - 0.8 * breath, -4.0),
        "forearm_L": (-19.0 - 2.0 * breath, 4.0, 6.0),
        "forearm_R": (-21.0 - 2.0 * sin(p + 0.4), -4.0, -6.0),
        "hand_L": (-4.0 * breath, 0.0, 6.0),
        "hand_R": (-4.0 * sin(p + 0.5), 0.0, -6.0),
        # Slight relaxed athletic stance (tiny soft knee bend, slight asymmetric weight)
        "thigh_L": (-5.0 - 1.5 * shift, 1.0, 2.0),
        "shin_L": (8.5 + 2.0 * shift, 0.0, 0.0),
        "foot_L": (-3.5 - 0.5 * shift, 0.0, 0.0),
        "thigh_R": (2.5 + 1.5 * shift, -1.0, -2.0),
        "shin_R": (4.0 - 1.5 * shift, 0.0, 0.0),
        "foot_R": (-6.5, 0.0, 0.0),
    }
    return pose, Vector((0.012 * shift, 0.0, 0.0)), True


def pose_walk(t):
    p = 2.0 * pi * t
    pose = {
        "pelvis": (4.0, 3.2 * sin(p), -6.5 * sin(p)),
        "spine_01": (4.5, -1.8 * sin(p), 3.0 * sin(p)),
        "spine_02": (3.5, -1.5 * sin(p), 5.0 * sin(p)),
        "spine_03": (2.0, -0.8 * sin(p), 4.5 * sin(p)),
        "neck": (-4.5, 0.0, -4.5 * sin(p)),
        "head": (-3.5 + 1.8 * cos(2.0 * p), 0.0, -4.0 * sin(p)),
    }
    for side, ph, sgn in (("_L", p, 1.0), ("_R", p + pi, -1.0)):
        # Contact at ph=0 (forward), passing at ph=pi/2 (push back), swing at ph=3pi/2
        swing = max(0.0, cos(ph))
        push = max(0.0, -sin(ph))
        thigh_x = -25.0 * sin(ph) - 7.0 * swing + 2.0
        shin_x = 46.0 * swing + 7.0 + 10.0 * push
        foot_x = -24.0 * swing + 16.0 * max(0.0, sin(ph - 0.35)) - 12.0 * push
        toe_x = 22.0 * push
        pose["thigh" + side] = (thigh_x, 0.0, sgn * 1.5)
        pose["shin" + side] = (shin_x, 0.0, 0.0)
        pose["foot" + side] = (foot_x, 0.0, 0.0)
        pose["toe" + side] = (toe_x, 0.0, 0.0)

        # Arms relaxed down from A-pose, swinging naturally opposite to leg
        arm = ph + pi
        arm_fwd = max(0.0, sin(arm))
        pose["clavicle" + side] = (0.0, sgn * 2.5, sgn * 3.5 * sin(arm))
        pose["upperarm" + side] = (-21.0 * sin(arm) + 3.0, sgn * 16.5, sgn * 3.0)
        pose["forearm" + side] = (-18.0 - 20.0 * arm_fwd, sgn * 4.0, sgn * 5.0)
        pose["hand" + side] = (-8.0 * sin(arm - 0.4), 0.0, sgn * 5.0)
    return pose, Vector((0.018 * sin(p), 0.0, 0.0)), True


def pose_run(t):
    p = 2.0 * pi * t
    pose = {
        "pelvis": (10.0, 4.5 * sin(p), -11.0 * sin(p)),
        "spine_01": (8.0, -2.5 * sin(p), 5.0 * sin(p)),
        "spine_02": (7.0, -2.0 * sin(p), 8.5 * sin(p)),
        "spine_03": (4.0, -1.0 * sin(p), 7.5 * sin(p)),
        "neck": (-9.0, 0.0, -7.5 * sin(p)),
        "head": (-8.0 + 2.5 * cos(2.0 * p), 0.0, -6.5 * sin(p)),
    }
    for side, ph, sgn in (("_L", p, 1.0), ("_R", p + pi, -1.0)):
        swing = max(0.0, cos(ph))
        push = max(0.0, -sin(ph))
        thigh_x = -42.0 * sin(ph) - 16.0 * swing + 6.0
        shin_x = 76.0 * swing + 14.0 + 18.0 * push
        foot_x = -32.0 * swing + 18.0 * max(0.0, sin(ph - 0.25)) - 18.0 * push
        toe_x = 28.0 * push
        pose["thigh" + side] = (thigh_x, 0.0, sgn * 2.0)
        pose["shin" + side] = (shin_x, 0.0, 0.0)
        pose["foot" + side] = (foot_x, 0.0, 0.0)
        pose["toe" + side] = (toe_x, 0.0, 0.0)

        # Vigorous bent-elbow sprint arm drive
        arm = ph + pi
        arm_fwd = max(0.0, sin(arm))
        pose["clavicle" + side] = (0.0, sgn * 4.0, sgn * 6.0 * sin(arm))
        pose["upperarm" + side] = (-44.0 * sin(arm) + 6.0, sgn * 17.5, sgn * 5.0)
        pose["forearm" + side] = (-68.0 - 24.0 * arm_fwd, sgn * 8.0, sgn * 10.0)
        pose["hand" + side] = (-10.0, 0.0, sgn * 6.0)
    # Airborne flight bounce at mid-stride (both feet briefly clear floor ~4cm)
    flight = max(0.0, -cos(2.0 * p)) * 0.045
    return pose, Vector((0.022 * sin(p), 0.0, flight)), True


def pose_crouch_idle(t):
    p = 2.0 * pi * t
    breath = sin(p)
    scan = sin(p - 0.6)
    pose = {
        "pelvis": (14.0, 2.0, -8.0),
        "spine_01": (13.0 + 1.0 * breath, -1.0, 3.0),
        "spine_02": (12.0 + 1.5 * breath, 0.0, 4.0),
        "spine_03": (7.0 + 1.5 * breath, 0.0, 2.0),
        "neck": (-16.0 - 1.0 * breath, 0.0, 3.5 * scan),
        "head": (-15.0, 0.0, 6.0 * scan),
        # Arms lowered and tucked alertly in front of knees/chest (TLOU stealth pose)
        "clavicle_L": (4.0, 4.0, -6.0),
        "clavicle_R": (4.0, -4.0, 6.0),
        "upperarm_L": (-26.0 + 2.0 * breath, 15.0, 8.0),
        "upperarm_R": (-20.0 + 2.0 * breath, -15.0, -10.0),
        "forearm_L": (-54.0 - 2.5 * breath, 12.0, 14.0),
        "forearm_R": (-60.0 - 2.5 * breath, -12.0, -14.0),
        "hand_L": (-8.0, 0.0, 10.0),
        "hand_R": (-10.0, 0.0, -10.0),
        # Deep, athletic staggered stealth crouch (hips deeply lowered, boots flat!)
        "thigh_L": (-76.0, 4.0, 7.0),
        "shin_L": (106.0, 0.0, 0.0),
        "foot_L": (-30.0, 0.0, 0.0),
        "toe_L": (6.0, 0.0, 0.0),
        "thigh_R": (-56.0, -4.0, -8.0),
        "shin_R": (102.0, 0.0, 0.0),
        "foot_R": (-46.0, 0.0, 0.0),
        "toe_R": (24.0, 0.0, 0.0),
    }
    return pose, Vector((0.0, 0.0, 0.0)), True


def pose_crouch_walk(t):
    p = 2.0 * pi * t
    pose = {
        "pelvis": (14.0, 4.5 * sin(p), -9.0 * sin(p)),
        "spine_01": (12.0, -2.5 * sin(p), 4.0 * sin(p)),
        "spine_02": (11.0, -2.0 * sin(p), 5.0 * sin(p)),
        "spine_03": (6.0, 0.0, 4.0 * sin(p)),
        "neck": (-14.0, 0.0, -4.0 * sin(p)),
        "head": (-14.0, 0.0, -4.5 * sin(p)),
    }
    for side, ph, sgn in (("_L", p, 1.0), ("_R", p + pi, -1.0)):
        swing = max(0.0, cos(ph))
        push = max(0.0, -sin(ph))
        # Stay deeply crouched throughout every step!
        thigh_x = -62.0 - 20.0 * sin(ph) - 10.0 * swing
        shin_x = 96.0 + 22.0 * swing - 6.0 * sin(ph)
        foot_x = -(thigh_x + shin_x) * 0.85 - 10.0 * push
        toe_x = 18.0 * push
        pose["thigh" + side] = (thigh_x, sgn * 3.0, sgn * 5.0)
        pose["shin" + side] = (shin_x, 0.0, 0.0)
        pose["foot" + side] = (foot_x, 0.0, 0.0)
        pose["toe" + side] = (toe_x, 0.0, 0.0)

        arm = ph + pi
        pose["clavicle" + side] = (3.0, sgn * 3.5, sgn * 4.0 * sin(arm))
        pose["upperarm" + side] = (-22.0 - 15.0 * sin(arm), sgn * 15.5, sgn * 7.0)
        pose["forearm" + side] = (-54.0 - 14.0 * max(0.0, sin(arm)), sgn * 10.0, sgn * 10.0)
        pose["hand" + side] = (-8.0, 0.0, sgn * 8.0)
    return pose, Vector((0.025 * sin(p), 0.0, 0.0)), True


def pose_jump(t):
    # 0.00..0.18: crouch anticipation
    # 0.18..0.34: explosive upward launch
    # 0.34..0.76: airborne tucked flight
    # 0.76..1.00: braced landing absorb -> recovery
    prep = bump(t, 0.0, 0.14, 0.28)
    launch = bump(t, 0.18, 0.30, 0.44)
    air = bump(t, 0.24, 0.54, 0.80)
    land = bump(t, 0.72, 0.84, 1.0)
    squat = max(prep, land * 0.95)

    # Pure airborne arc (handled cleanly relative to planted soles; controller adds world physics too,
    # so keep local arc modest +0.26m so mesh doesn't double-launch excessively)
    air_arc = 0.0
    if 0.24 < t < 0.78:
        u = (t - 0.24) / (0.78 - 0.24)
        air_arc = 4.0 * u * (1.0 - u) * 0.22

    pose = {
        "pelvis": (10.0 * squat - 6.0 * launch + 4.0 * air, 0.0, 0.0),
        "spine_01": (10.0 * squat - 5.0 * launch + 5.0 * air, 0.0, 0.0),
        "spine_02": (9.0 * squat - 4.0 * launch + 6.0 * air, 0.0, 0.0),
        "spine_03": (5.0 * squat - 2.0 * launch, 0.0, 0.0),
        "neck": (-10.0 * squat + 3.0 * air, 0.0, 0.0),
        "head": (-9.0 * squat + 4.0 * air, 0.0, 0.0),
        # Arms swing back on prep, drive UP/FORWARD on launch, balance outward in air!
        "clavicle_L": (0.0, 2.0 - 8.0 * air, 0.0),
        "clavicle_R": (0.0, -2.0 + 8.0 * air, 0.0),
        "upperarm_L": (28.0 * prep - 68.0 * launch - 46.0 * air + 12.0 * land, 15.0 - 22.0 * air, 6.0),
        "upperarm_R": (28.0 * prep - 72.0 * launch - 42.0 * air + 12.0 * land, -15.0 + 22.0 * air, -6.0),
        "forearm_L": (-26.0 - 34.0 * launch - 44.0 * air - 24.0 * land, 5.0, 6.0),
        "forearm_R": (-26.0 - 34.0 * launch - 48.0 * air - 24.0 * land, -5.0, -6.0),
        "hand_L": (-10.0 * air, 0.0, 6.0),
        "hand_R": (-10.0 * air, 0.0, -6.0),
        # Legs: deep prep squat -> straight push -> athletic tucked knees -> landing absorb
        "thigh_L": (-54.0 * squat + 10.0 * launch - 52.0 * air, 0.0, 3.0),
        "shin_L": (86.0 * squat - 6.0 * launch + 82.0 * air, 0.0, 0.0),
        "foot_L": (-30.0 * squat + 24.0 * launch + 18.0 * air, 0.0, 0.0),
        "toe_L": (12.0 * squat, 0.0, 0.0),
        "thigh_R": (-50.0 * squat + 12.0 * launch - 36.0 * air, 0.0, -3.0),
        "shin_R": (82.0 * squat - 6.0 * launch + 68.0 * air, 0.0, 0.0),
        "foot_R": (-30.0 * squat + 24.0 * launch + 22.0 * air, 0.0, 0.0),
        "toe_R": (12.0 * squat, 0.0, 0.0),
    }
    return pose, Vector((0.0, 0.0, air_arc)), True


def pose_attack(t):
    # High, unmistakable overhead-to-diagonal survival melee slash (reads cleanly from over-the-shoulder camera!)
    wind = bump(t, 0.0, 0.28, 0.46)
    strike = bump(t, 0.30, 0.52, 0.94)
    follow = bump(t, 0.48, 0.68, 1.0)
    pose = {
        "pelvis": (7.0 * strike, 4.0 * wind - 5.0 * strike, -22.0 * wind + 28.0 * strike),
        "spine_01": (-5.0 * wind + 12.0 * strike, 0.0, -16.0 * wind + 24.0 * strike),
        "spine_02": (-7.0 * wind + 12.0 * strike, 0.0, -18.0 * wind + 26.0 * strike),
        "spine_03": (-5.0 * wind + 9.0 * strike, 0.0, -14.0 * wind + 20.0 * strike),
        "neck": (4.0 * strike, 0.0, 20.0 * wind - 26.0 * strike),
        "head": (3.0 * strike, 0.0, 18.0 * wind - 24.0 * strike),
        # Right striking arm: raises HIGH & WIDE above right shoulder on wind-up, then whips hard diagonally down-left!
        "clavicle_R": (-12.0 * wind + 10.0 * strike, 18.0 * wind - 12.0 * strike, -18.0 * wind + 24.0 * strike),
        "upperarm_R": (-142.0 * wind - 88.0 * strike + 14.0 * follow, -14.0 + 46.0 * wind + 22.0 * strike, -24.0 * wind - 42.0 * strike),
        "forearm_R": (-62.0 * wind - 22.0 * strike - 24.0 * follow, -10.0 * wind, -14.0 * strike),
        "hand_R": (-18.0 * wind + 24.0 * strike, 0.0, -10.0),
        # Left counterbalance arm: guards forward-out during wind, whips back-out during slash
        "clavicle_L": (0.0, 4.0 - 8.0 * wind, 12.0 * wind - 16.0 * strike),
        "upperarm_L": (-42.0 * wind + 38.0 * strike, 16.0 - 16.0 * wind + 8.0 * strike, 12.0 * wind),
        "forearm_L": (-56.0 * wind - 38.0 * strike - 16.0, 8.0, 10.0),
        "hand_L": (-10.0, 0.0, 8.0),
        # Athletic planted lunge stance
        "thigh_L": (-12.0 * wind - 34.0 * strike, 2.0, 6.0),
        "shin_L": (16.0 * wind + 40.0 * strike, 0.0, 0.0),
        "foot_L": (-4.0 * wind - 6.0 * strike, 0.0, 0.0),
        "thigh_R": (12.0 * wind + 22.0 * strike, -2.0, -6.0),
        "shin_R": (14.0 * wind + 18.0 * strike, 0.0, 0.0),
        "foot_R": (-16.0 * strike, 0.0, 0.0),
        "toe_R": (18.0 * strike, 0.0, 0.0),
    }
    return pose, Vector((0.0, -0.11 * strike + 0.04 * wind, 0.0)), True


CLIPS = [
    ("idle", pose_idle, 72, True),
    ("walk", pose_walk, 30, True),
    ("run", pose_run, 22, True),
    ("crouch_idle", pose_crouch_idle, 60, True),
    ("crouch_walk", pose_crouch_walk, 32, True),
    ("jump", pose_jump, 30, False),
    ("attack", pose_attack, 26, False),
]


def apply_pose(rig, rest, pose, world_offset):
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        rx, ry, rz = pose.get(pb.name, (0.0, 0.0, 0.0))
        world = Quaternion(Z, math.radians(rz)) @ Quaternion(Y, math.radians(ry)) @ Quaternion(X, math.radians(rx))
        m = rest[pb.name]
        pb.rotation_quaternion = (m.inverted() @ world.to_matrix() @ m).to_quaternion()
        if pb.name == "pelvis":
            pb.location = m.inverted() @ world_offset
        else:
            pb.location = (0.0, 0.0, 0.0)


def measure_lowest_foot_z(rig, foot_probe_bones):
    bpy.context.view_layer.update()
    mw = rig.matrix_world
    min_z = float("inf")
    for bname in foot_probe_bones:
        pb = rig.pose.bones.get(bname)
        if pb:
            h_z = (mw @ pb.head).z
            t_z = (mw @ pb.tail).z
            # Sole sits ~0.030m below toe/foot tail center (rest toe tail z = 0.03)
            min_z = min(min_z, h_z - 0.040, t_z - 0.030)
    return min_z


def bake_all_clips(rig, rest):
    rig.animation_data_create()
    foot_probes = ("foot_L", "toe_L", "foot_R", "toe_R")
    baked = []

    for name, func, length, loop in CLIPS:
        action = bpy.data.actions.new(name)
        rig.animation_data.action = action
        last = length + 1 if loop else length
        min_z_err = 0.0
        for frame in range(1, last + 1):
            t = (frame - 1) / length if loop else (frame - 1) / (length - 1)
            pose, offset, ground_lock = func(t)
            # First pass: apply without Z-lock to measure exact foot sole height
            base_off = Vector((offset.x, offset.y, 0.0))
            apply_pose(rig, rest, pose, base_off)
            if ground_lock:
                lowest = measure_lowest_foot_z(rig, foot_probes)
                # Shift pelvis so lowest planted boot sole rests flush at Z = 0 + intentional flight lift
                corrected_z = -lowest + offset.z
                final_off = Vector((offset.x, offset.y, corrected_z))
                apply_pose(rig, rest, pose, final_off)
                if offset.z == 0.0:
                    min_z_err = max(min_z_err, abs(measure_lowest_foot_z(rig, foot_probes)))
            for pb in rig.pose.bones:
                pb.keyframe_insert("rotation_quaternion", frame=frame)
                if pb.name == "pelvis":
                    pb.keyframe_insert("location", frame=frame)
        print(f"BAKED clip={name} frames={length} loop={loop} max_ground_err={min_z_err:.4f}m")
        baked.append((name, action, length, loop))

    rig.animation_data.action = None
    for pb in rig.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)

    for name, action, _length, _loop in baked:
        track = rig.animation_data.nla_tracks.new()
        track.name = name
        strip = track.strips.new(name, 1, action)
        strip.name = name
        if getattr(strip, "action_slot", None) is None and getattr(action, "slots", None):
            strip.action_slot = action.slots[0]

    return baked


# ---------------------------------------------------------------------------
# 4. Fast 6-Panel Visual Contact Sheet (Workbench Textured, < 5 seconds!)
# ---------------------------------------------------------------------------
def render_contact_sheet(rig, rest, mesh, out_path):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = 480
    scene.render.resolution_y = 600
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"

    world = bpy.data.worlds.new("contact_world")
    world.color = (0.14, 0.15, 0.17)
    scene.world = world

    # Reference floor plane at Z = 0 so boot grounding is immediately visible!
    bpy.ops.mesh.primitive_plane_add(size=4.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    fmat = bpy.data.materials.new("contact_floor")
    fmat.diffuse_color = (0.24, 0.25, 0.23, 1.0)
    floor.data.materials.append(fmat)

    cam_data = bpy.data.cameras.new("contact_cam")
    cam_data.lens = 58
    cam = bpy.data.objects.new("contact_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    # 3/4 rear-right / front-right hero angle showing silhouette, arms, legs, backpack & boots!
    target = Vector((0.0, -0.05, 0.90))
    cam_dir = Vector((0.85, -1.0, 0.18)).normalized()
    cam.location = target + cam_dir * 3.45
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()

    # Disable NLA so direct pose eval works cleanly
    for tr in rig.animation_data.nla_tracks:
        tr.mute = True

    panels = [
        ("idle", pose_idle, 0.25),
        ("walk", pose_walk, 0.25),
        ("run", pose_run, 0.25),
        ("crouch", pose_crouch_idle, 0.25),
        ("jump", pose_jump, 0.52),
        ("attack", pose_attack, 0.50),
    ]
    foot_probes = ("foot_L", "toe_L", "foot_R", "toe_R")
    tiles = []
    tmp_tile = os.path.join(bpy.app.tempdir, "surv_contact_tile.png")
    for label, func, t in panels:
        pose, offset, ground_lock = func(t)
        apply_pose(rig, rest, pose, Vector((offset.x, offset.y, 0.0)))
        if ground_lock:
            lowest = measure_lowest_foot_z(rig, foot_probes)
            apply_pose(rig, rest, pose, Vector((offset.x, offset.y, -lowest + offset.z)))
        bpy.context.view_layer.update()
        scene.render.filepath = tmp_tile
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(tmp_tile)
        arr = np.array(img.pixels[:], dtype=np.float32).reshape(600, 480, 4)
        bpy.data.images.remove(img)
        tiles.append(arr)
        print(f"PANEL_RENDERED {label}")

    # Stitch 2x3 contact sheet (row 0 = bottom in Blender pixels: crouch/jump/attack bottom, idle/walk/run top)
    top_row = np.concatenate(tiles[:3], axis=1)
    bot_row = np.concatenate(tiles[3:], axis=1)
    grid = np.concatenate([bot_row, top_row], axis=0)
    out_img = bpy.data.images.new("contact", width=480 * 3, height=600 * 2, alpha=True)
    out_img.pixels.foreach_set(grid.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"WROTE_CONTACT {out_path}")

    # Cleanup helper objects & restore NLA + rest pose
    bpy.data.objects.remove(floor, do_unlink=True)
    bpy.data.objects.remove(cam, do_unlink=True)
    for tr in rig.animation_data.nla_tracks:
        tr.mute = False
    for pb in rig.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--contact", required=True)
    args = p.parse_args(script_args())

    reset_scene()
    bpy.context.scene.render.fps = FPS
    imported = import_model(args.src)
    meshes = mesh_objects(imported)
    if not meshes:
        fail(f"No mesh objects in {args.src}")
    select_only(meshes)
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    if len(meshes) > 1:
        select_only(meshes, active=meshes[0])
        bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active
    select_only([mesh])
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Weld split glTF triangle corners so vertex weights interpolate smoothly across every joint
    # with zero micro-seam cracks (UVs are stored per loop, so textures stay 100% intact!).
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=0.0001)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.shade_smooth()

    lo, hi = world_bounds([mesh])
    height = hi.z - lo.z
    print(f"INPUT_BOUNDS lo=({lo.x:.3f},{lo.y:.3f},{lo.z:.3f}) hi=({hi.x:.3f},{hi.y:.3f},{hi.z:.3f}) h={height:.3f}m")

    bones = build_human_bones()
    rig = create_armature(bones)
    skin_and_cleanup_weights(mesh, rig, height)

    world_rot = rig.matrix_world.to_3x3().normalized()
    rest = {b.name: (world_rot @ b.matrix_local.to_3x3()) for b in rig.data.bones}

    baked = bake_all_clips(rig, rest)
    render_contact_sheet(rig, rest, mesh, args.contact)

    # Export clean GLB with all 7 NLA animation clips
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
        f"WROTE_GLB {args.out} ({size_mb:.2f} MB) bones={len(rig.data.bones)} clips="
        + ",".join(n for n, _, _, _ in baked)
    )


if __name__ == "__main__":
    main()
