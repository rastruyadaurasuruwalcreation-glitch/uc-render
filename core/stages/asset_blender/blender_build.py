# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Universal Creator contributors
# Reusable spec-driven character asset builder (M1). Runs INSIDE Blender (bpy); started by stage.py:
#   blender -b --factory-startup --python blender_build.py -- JOB.json
# JOB.json = {"spec": <uc.character/1>, "out": dir, "renders": [{"angle": deg, "pose": {...}}], "resolution": [w, h],
#             "samples": n, "shadow_samples": n, "denoise": bool}
# Writes into out: <id>.blend, <render>_body.png (RGBA), <render>_shadow.png (RGBA, shadow only), <render>_depth.exr,
# <render>_mask.png (16-bit), anchors.json, build_log.json. Nothing in here is specific to one character: every value
# comes from the spec. Pixel-affecting: bump IMPL in stage.py when this file changes (tests/impl_versions.py guard).
import bpy, json, math, os, shutil, sys, time
from mathutils import Vector, noise
from bpy_extras.object_utils import world_to_camera_view

T0 = time.time()
JOB = json.load(open(sys.argv[sys.argv.index("--") + 1]))
SPEC, OUT = JOB["spec"], JOB["out"]
LOG = {"blender_version": bpy.app.version_string, "warnings": [], "renders": []}


# ---------- curves ----------
def monotone_curve(pts):
    """Fritsch-Carlson monotone cubic through [t, v] points (no overshoot, so outlines never bulge past the spec)."""
    pts = sorted(pts); xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; n = len(pts)
    d = [(ys[i + 1] - ys[i]) / max(xs[i + 1] - xs[i], 1e-9) for i in range(n - 1)]
    m = [d[0]] + [0.0 if d[i - 1] * d[i] <= 0 else 2 / (1 / d[i - 1] + 1 / d[i]) for i in range(1, n - 1)] + [d[-1]]

    def f(t):
        if t <= xs[0]: return ys[0]
        if t >= xs[-1]: return ys[-1]
        i = max(k for k in range(n - 1) if xs[k] <= t); h = xs[i + 1] - xs[i]; s = (t - xs[i]) / h
        return ((2 * s**3 - 3 * s**2 + 1) * ys[i] + (s**3 - 2 * s**2 + s) * h * m[i]
                + (-2 * s**3 + 3 * s**2) * ys[i + 1] + (s**3 - s**2) * h * m[i + 1])
    return f


WIDTH, DEPTH = monotone_curve(SPEC["profile"]["width"]), monotone_curve(SPEC["profile"]["depth"])


def smooth_window(t, lo, hi, edge=0.15):
    if t <= lo or t >= hi: return 0.0
    e = (hi - lo) * edge; a = min((t - lo) / e, 1.0, (hi - t) / e)
    return a * a * (3 - 2 * a)


# ---------- geometry: lofted profile ----------
def section_point(spec, t, th):
    """Undisplaced surface point at height fraction t and section angle th (0 = facing camera, i.e. -Y)."""
    D, P = spec["dimensions"], spec["profile"]
    cap = 1.0
    if t < P["cap_base"]: cap = math.sqrt(max(0.0, 1 - (1 - t / P["cap_base"]) ** 2))
    if t > 1 - P["cap_tip"]: cap = math.sqrt(max(0.0, 1 - (1 - (1 - t) / P["cap_tip"]) ** 2))
    w = WIDTH(t) * D["width_m"] / 2 * cap; d = DEPTH(t) * D["depth_m"] / 2 * cap
    e = 2.0 / P["cross_section_exponent"]; s, c = math.sin(th), math.cos(th)
    x = w * math.copysign(abs(s) ** e, s)
    y = -d * math.copysign(abs(c) ** e, c) * ((1 - P.get("front_flatten", 0.0)) if c > 0 else 1.0)
    return Vector((x, y, t * D["height_m"]))


def ring_ts(n):
    return [(1 - math.cos(math.pi * i / n)) / 2 for i in range(1, n)]   # denser near the caps


def build_body(spec):
    P = spec["profile"]; R, M = P["rings"], P["segments"]
    ts = ring_ts(R); ths = [2 * math.pi * j / M for j in range(M)]
    verts = [Vector((0, 0, 0))] + [section_point(spec, t, th) for t in ts for th in ths] + [Vector((0, 0, spec["dimensions"]["height_m"]))]
    top = len(verts) - 1; idx = lambda i, j: 1 + i * M + (j % M)
    faces = [(0, idx(0, j + 1), idx(0, j)) for j in range(M)]
    faces += [(idx(i, j), idx(i, j + 1), idx(i + 1, j + 1), idx(i + 1, j)) for i in range(len(ts) - 1) for j in range(M)]
    faces += [(idx(len(ts) - 1, j), idx(len(ts) - 1, j + 1), top) for j in range(M)]
    me = bpy.data.meshes.new(spec["id"] + "_body"); me.from_pydata([tuple(v) for v in verts], [], faces); me.update()
    params = [(None, None)] + [(t, th) for t in ts for th in ths] + [(None, None)]
    return me, params


def geometry_layers(spec, me, params):
    """Ordered geometry layers displace along the vertex normal (bump layers are handled in the material)."""
    seed = spec["bake"]["seed"]; disp = [0.0] * len(me.vertices)
    for L in spec["surface_layers"]:
        for k, v in enumerate(me.vertices):
            t, th = params[k]
            if t is None: continue
            if L["type"] == "groove":
                front = max(math.cos(th), 0.0) ** 0.5
                disp[k] -= L["depth_m"] * math.exp(-(v.co.x / L["width_m"]) ** 2) * smooth_window(t, *L["t_range"]) * front
            elif L["type"] == "ribs":
                lo, hi = L["t_range"]; front = max(math.cos(th), 0.0) if L.get("front_only") else 1.0
                disp[k] += L["amplitude_m"] * math.sin(2 * math.pi * L["count"] * (t - lo) / (hi - lo)) * smooth_window(t, lo, hi) * front
            elif L["type"] == "noise" and L["mode"] == "geometry":
                off = Vector((L.get("seed", seed) * 7.31, 3.7, 1.3))
                disp[k] += L["amplitude"] * noise.noise(v.co * L["scale"] + off)
    return [v.co + v.normal * disp[k] for k, v in enumerate(me.vertices)]


def apply_pose(spec, rest, pose):
    H = spec["dimensions"]["height_m"]; sq = pose.get("squash", 1.0); r = 1 / math.sqrt(sq)
    out = []
    for p in rest:
        tn = max(p.z / H, 0.0)
        out.append(Vector((p.x * r + pose.get("lean", 0.0) * H * tn ** 2,
                           p.y * r - pose.get("curl", 0.0) * H * tn ** 2.5, p.z * sq)))
    zmin = min(p.z for p in out)
    return [p - Vector((0, 0, zmin)) for p in out]


def set_positions(me, pos):
    me.vertices.foreach_set("co", [c for p in pos for c in p]); me.update()


# ---------- material recipe ----------
def sock(node, name, kind=None, out=False):
    for s in (node.outputs if out else node.inputs):
        if s.name == name and (kind is None or s.type == kind) and s.enabled:
            return s
    raise KeyError(f"{node.bl_idname}: no {'output' if out else 'input'} {name} {kind or ''}")


def make_material(name, rec, layers, seed):
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; N, Lk = nt.nodes, nt.links
    bsdf = N["Principled BSDF"]; coord = N.new("ShaderNodeTexCoord")
    co = coord.outputs["Object"]

    def tex(kind, scale, s=0, **kw):
        mp = N.new("ShaderNodeMapping"); mp.inputs["Location"].default_value = (s * 13.7, s * 5.1, s * 2.9)
        Lk.new(co, mp.inputs["Vector"]); n = N.new(kind); n.inputs["Scale"].default_value = scale
        for k, v in kw.items(): setattr(n, k, v)
        Lk.new(mp.outputs["Vector"], n.inputs["Vector"]); return n

    def maprange(src, a, b, c=0.0, d=1.0):
        r = N.new("ShaderNodeMapRange"); Lk.new(src, r.inputs["Value"])
        r.inputs["From Min"].default_value, r.inputs["From Max"].default_value = a, b
        r.inputs["To Min"].default_value, r.inputs["To Max"].default_value = c, d
        return r.outputs["Result"]

    def math_(op, a, b):
        n = N.new("ShaderNodeMath"); n.operation = op
        for i, x in enumerate((a, b)):
            if isinstance(x, (int, float)): n.inputs[i].default_value = x
            else: Lk.new(x, n.inputs[i])
        return n.outputs["Value"]

    def mix(fac, a, b):
        n = N.new("ShaderNodeMix"); n.data_type = "RGBA"
        for x, s in ((fac, sock(n, "Factor", "VALUE")), (a, sock(n, "A", "RGBA")), (b, sock(n, "B", "RGBA"))):
            if isinstance(x, (list, tuple)): s.default_value = (*x, 1.0) if len(x) == 3 else x
            elif isinstance(x, (int, float)): s.default_value = x
            else: Lk.new(x, s)
        return sock(n, "Result", "RGBA", out=True)

    color = list(rec["base_color"])
    if "color_variation" in rec:
        cv = rec["color_variation"]; nz = tex("ShaderNodeTexNoise", cv["scale"], seed + 1); nz.inputs["Detail"].default_value = 4
        color = mix(math_("MULTIPLY", maprange(nz.outputs["Fac"], 0.35, 0.65), cv["strength"]), color, cv["color"])
    def bump(h, strength, dist, prev):
        b = N.new("ShaderNodeBump"); b.inputs["Strength"].default_value = strength; b.inputs["Distance"].default_value = dist
        Lk.new(h, b.inputs["Height"])
        if prev is not None: Lk.new(prev, b.inputs["Normal"])
        return b.outputs["Normal"]

    # the liquid film smooths the bumps: the coat follows only a fraction of them (scattered glints instead of a plastic shell)
    normal = coat_n = None; follow = rec.get("liquid", {}).get("film_follow", 0.0)
    for i, L in enumerate(layers):
        if L["type"] == "papillae":
            vo = tex("ShaderNodeTexVoronoi", L["density"], L.get("seed", seed + 10 + i))
            h = maprange(vo.outputs["Distance"], 0.0, L["size"], 1.0, 0.0)
            h = math_("POWER", h, 0.6)                       # rounded dome, not a cone
            if L.get("coverage", 1.0) < 1.0:
                sep = N.new("ShaderNodeSeparateColor"); Lk.new(vo.outputs["Color"], sep.inputs["Color"])
                h = math_("MULTIPLY", h, math_("LESS_THAN", sep.outputs["Red"], L["coverage"]))
            if "tip_color" in L:
                color = mix(math_("MULTIPLY", h, L.get("tip_mix", 0.5)), color, L["tip_color"])
            strength, dist = L["strength"], 0.5 / L["density"]   # bump height ~ half a cell: slopes stay scale-independent
        elif L["type"] == "noise" and L["mode"] == "bump":
            nz = tex("ShaderNodeTexNoise", L["scale"], L.get("seed", seed + 20 + i)); nz.inputs["Detail"].default_value = 6
            h = nz.outputs["Fac"]; strength, dist = min(L["amplitude"], 1.0), 0.5 / L["scale"]
        else:
            continue
        normal = bump(h, strength, dist, normal)
        if follow > 0: coat_n = bump(h, strength * follow, dist, coat_n)
    if normal is not None: Lk.new(normal, bsdf.inputs["Normal"])
    if coat_n is not None: Lk.new(coat_n, bsdf.inputs["Coat Normal"])
    if isinstance(color, list): bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    else: Lk.new(color, bsdf.inputs["Base Color"])

    ss = rec["subsurface"]; bsdf.subsurface_method = "RANDOM_WALK"
    bsdf.inputs["Subsurface Weight"].default_value = ss["weight"]
    bsdf.inputs["Subsurface Radius"].default_value = ss["radius_m"]; bsdf.inputs["Subsurface Scale"].default_value = 1.0
    rough = rec["roughness"]; r = rough["value"]
    wet = None
    if "liquid" in rec:
        lq = rec["liquid"]; nz = tex("ShaderNodeTexNoise", lq["patch_scale"], seed + 3); nz.inputs["Detail"].default_value = 3
        wet = maprange(nz.outputs["Fac"], 0.55 - lq["coverage"] * 0.3, 0.75 - lq["coverage"] * 0.3)
    rv = r
    if rough.get("variation"):
        nz = tex("ShaderNodeTexNoise", 9.0, seed + 4); rv = math_("ADD", math_("MULTIPLY", math_("SUBTRACT", nz.outputs["Fac"], 0.5), rough["variation"] * 2), r)
    if wet is not None: rv = math_("SUBTRACT", rv, math_("MULTIPLY", wet, 0.12))
    if isinstance(rv, float): bsdf.inputs["Roughness"].default_value = rv
    else: Lk.new(rv, bsdf.inputs["Roughness"])
    c = rec["coat"]; bsdf.inputs["Coat Roughness"].default_value = c["roughness"]; bsdf.inputs["Coat IOR"].default_value = c.get("ior", 1.33)
    if wet is None: bsdf.inputs["Coat Weight"].default_value = c["weight"]
    else: Lk.new(math_("MULTIPLY", math_("ADD", math_("MULTIPLY", wet, 0.7), 0.3), c["weight"]), bsdf.inputs["Coat Weight"])
    bsdf.inputs["Transmission Weight"].default_value = rec.get("transmission", 0.0)
    return m


# ---------- anchors, parts, rig, camera ----------
def anchor_index(spec, params, t, deg):
    th = math.radians(deg) % (2 * math.pi)
    best, bk = None, 0
    for k, (pt, pth) in enumerate(params):
        if pt is None: continue
        dth = min(abs(pth - th), 2 * math.pi - abs(pth - th))
        s = (pt - t) ** 2 * 4 + dth ** 2 * 0.05
        if best is None or s < best: best, bk = s, k
    return bk


def make_part(spec, part, body_mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0)
    ob = bpy.context.active_object; ob.name = f"{spec['id']}_{part['id']}"
    sx, sy, sz = part["size_m"]
    if part["primitive"] == "capsule":                 # cylinder between two hemispheres: stretch the halves apart
        r = min(sx, sy) / 2; half = max(sz / 2 - r, 0.0)
        for v in ob.data.vertices: v.co = Vector((v.co.x * sx / 2, v.co.y * sy / 2, v.co.z * r + math.copysign(half, v.co.z)))
    else:
        for v in ob.data.vertices: v.co = Vector((v.co.x * sx / 2, v.co.y * sy / 2, v.co.z * sz / 2))
    bpy.ops.object.shade_smooth()
    mat = part.get("material", "body")
    ob.data.materials.append(body_mat if mat == "body" else make_material(ob.name + "_mat", mat, [], spec["bake"]["seed"]))
    return ob


def area(name, loc, target, size, size_y, energy):
    ld = bpy.data.lights.new(name, "AREA"); ld.shape = "RECTANGLE"; ld.size, ld.size_y, ld.energy = size, size_y, energy
    ob = bpy.data.objects.new(name, ld); bpy.context.scene.collection.objects.link(ob); ob.location = loc
    ob.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler(); return ob


def rig_soft3pt_v1(H, C):
    """Shared soft 3-point rig, scaled to the character height H around target C (camera looks along +Y)."""
    E = 220.0 * (H / 1.2) ** 2
    def at(d, k): return C + Vector(d).normalized() * k * H
    area("key", at((-0.3, -1.0, 0.3), 3.0), C, 0.6 * H, 0.8 * H, E)
    area("fill", at((1.1, -0.8, 0.15), 3.2), C, 2.2 * H, 2.2 * H, 0.12 * E)
    area("rim", at((0.6, 1.1, 0.8), 2.6), C, 0.6 * H, 1.6 * H, 1.3 * E)
    w = bpy.data.worlds.new("uc_world"); w.use_nodes = True
    bg = w.node_tree.nodes["Background"]; bg.inputs["Color"].default_value = (0.02, 0.02, 0.022, 1); bg.inputs["Strength"].default_value = 1.0
    bpy.context.scene.world = w


RIGS = {"soft3pt_v1": rig_soft3pt_v1}


def camera(spec, H, top):
    cs = spec["bake"]["camera"]; cd = bpy.data.cameras.new("cam"); cd.sensor_fit = "VERTICAL"; cd.sensor_height = 24.0
    cd.lens = cs["focal_mm"]; cd.shift_x = -cs.get("offset_x", 0.0); cd.clip_start = 0.01 * H; cd.clip_end = 100 * H
    ob = bpy.data.objects.new("cam", cd); bpy.context.scene.collection.objects.link(ob); bpy.context.scene.camera = ob
    vfov = 2 * math.atan(12.0 / cs["focal_mm"]); dist = (top / cs["frame_fill"]) / 2 / math.tan(vfov / 2)
    C = Vector((0, 0, cs.get("target_t", 0.5) * top)); e = math.radians(cs.get("elevation_deg", 5.0))
    ob.location = C + Vector((0, -math.cos(e), math.sin(e))) * dist
    ob.rotation_euler = (C - ob.location).to_track_quat("-Z", "Y").to_euler()
    return ob, C


# ---------- scene + render ----------
def main():
    sc = bpy.context.scene
    for o in list(bpy.data.objects): bpy.data.objects.remove(o)
    me, params = build_body(SPEC)
    body = bpy.data.objects.new(SPEC["id"], me); sc.collection.objects.link(body)
    rest = geometry_layers(SPEC, me, params)
    for p in me.polygons: p.use_smooth = True
    if SPEC["profile"]["subdivision"]:
        sd = body.modifiers.new("subdiv", "SUBSURF"); sd.levels = 1; sd.render_levels = SPEC["profile"]["subdivision"]
    mat = make_material(SPEC["id"] + "_mat", SPEC["material"], SPEC["surface_layers"], SPEC["bake"]["seed"]); me.materials.append(mat)
    anchors = [dict(a, k=anchor_index(SPEC, params, a["t"], a["angle_deg"])) for a in SPEC["anchors"]]
    parts = [(p, make_part(SPEC, p, mat)) for p in SPEC["attached_parts"]]
    for p, ob in parts: ob.parent = body
    names = {a["name"] for a in anchors}
    for p, _ in parts:
        if p["anchor"] not in names: raise SystemExit(f"attached part {p['id']}: unknown anchor {p['anchor']}")

    H = SPEC["dimensions"]["height_m"]
    pose0 = JOB["renders"][0]["pose"]; set_positions(me, apply_pose(SPEC, rest, pose0))
    top = max(v.co.z for v in me.vertices)
    ground = bpy.data.objects.new("ground", bpy.data.meshes.new("ground")); sc.collection.objects.link(ground)
    s = 20 * H; ground.data.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)]); ground.is_shadow_catcher = True
    cam, C = camera(SPEC, H, top); RIGS[SPEC["bake"]["lighting_rig"]](H, C)

    r = sc.render; r.engine = "CYCLES"; r.resolution_x, r.resolution_y = JOB["resolution"]; r.resolution_percentage = 100
    r.film_transparent = True; r.use_persistent_data = True
    r.image_settings.file_format = "PNG"; r.image_settings.color_mode = "RGBA"; r.image_settings.color_depth = "8"
    sc.view_settings.view_transform = "AgX"
    try: sc.view_settings.look = "AgX - Medium High Contrast"
    except TypeError: LOG["warnings"].append("AgX look missing: look None")
    cy = sc.cycles; cy.device = "CPU"; cy.seed = SPEC["bake"]["seed"]; cy.use_adaptive_sampling = True; cy.adaptive_threshold = 0.01
    import _cycles
    den = JOB["denoise"] and bool(getattr(_cycles, "with_openimagedenoise", False))
    if JOB["denoise"] and not den: LOG["warnings"].append("OpenImageDenoise not in this Blender build: rendered without denoise")
    cy.use_denoising = den
    if den: cy.denoiser = "OPENIMAGEDENOISE"; cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    LOG["denoiser"] = "OPENIMAGEDENOISE" if den else None
    sc.view_layers[0].use_pass_z = True

    os.makedirs(OUT, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, SPEC["id"] + ".blend"), compress=True)
    LOG["setup_s"] = round(time.time() - T0, 2); LOG["vertices"] = len(me.vertices)

    sc.use_nodes = True; nt = sc.node_tree; nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers"); comp = nt.nodes.new("CompositorNodeComposite"); nt.links.new(rl.outputs["Image"], comp.inputs["Image"])
    tmpd = os.path.join(OUT, "_passes")
    def fout(name, fmt, mode, depth, src):
        n = nt.nodes.new("CompositorNodeOutputFile"); n.base_path = tmpd; n.file_slots[0].path = name + "_"
        n.format.file_format = fmt; n.format.color_mode = mode; n.format.color_depth = depth
        nt.links.new(rl.outputs[src], n.inputs[0])
    fout("depth", "OPEN_EXR", "RGB", "32", "Depth"); fout("mask", "PNG", "BW", "16", "Alpha")

    cam_dir = (C - cam.location).normalized(); out_anchors = []
    for job in JOB["renders"]:
        rid = f"{SPEC['id']}_a{int(round(job['angle'])) % 360:03d}_{job['pose']['id']}"
        set_positions(me, apply_pose(SPEC, rest, job["pose"])); body.rotation_euler = (0, 0, math.radians(-job["angle"]))
        bpy.context.view_layer.update()
        mw = body.matrix_world; nm = mw.to_3x3()
        pts = {a["name"]: (mw @ (me.vertices[a["k"]].co + me.vertices[a["k"]].normal * a.get("offset_m", 0.0)), (nm @ me.vertices[a["k"]].normal).normalized()) for a in anchors}
        for p, ob in parts: ob.location = me.vertices[next(a["k"] for a in anchors if a["name"] == p["anchor"])].co + Vector(p.get("offset_m", (0, 0, 0)))
        low = [mw @ v.co for v in me.vertices if v.co.z < 0.01 * H]
        pts["ground_contact"] = (sum(low, Vector()) / len(low) * Vector((1, 1, 0)), Vector((0, 0, -1)))
        rec = {"render": rid, "angle_deg": job["angle"], "pose": job["pose"], "image_size": JOB["resolution"], "anchors": {}}
        for n, (w, nrm) in pts.items():
            v = world_to_camera_view(sc, cam, w)
            rec["anchors"][n] = {"world_m": [round(x, 5) for x in w], "normal": [round(x, 4) for x in nrm],
                                 "pixel": [round(v.x * JOB["resolution"][0], 2), round((1 - v.y) * JOB["resolution"][1], 2)],
                                 "facing_camera": n == "ground_contact" or nrm.dot(cam_dir) < 0}
        out_anchors.append(rec)
        t = time.time()                                # body: character only, ground hidden, depth + mask passes
        ground.hide_render = True
        body.visible_camera = True
        for _, ob in parts: ob.visible_camera = True
        sc.use_nodes = True; cy.samples = JOB["samples"]; r.filepath = os.path.join(OUT, rid + "_body.png")
        shutil.rmtree(tmpd, ignore_errors=True); bpy.ops.render.render(write_still=True)
        for kind, ext in (("depth", "exr"), ("mask", "png")):
            got = [f for f in os.listdir(tmpd) if f.startswith(kind + "_")]
            if len(got) != 1: raise SystemExit(f"{kind} pass not written: {got}")
            shutil.move(os.path.join(tmpd, got[0]), os.path.join(OUT, f"{rid}_{kind}.{ext}"))
        tb = time.time() - t; t = time.time()             # shadow: shadow catcher sees the hidden character's shadow
        ground.hide_render = False
        body.visible_camera = False
        for _, ob in parts: ob.visible_camera = False
        sc.use_nodes = False; cy.samples = JOB["shadow_samples"]; r.filepath = os.path.join(OUT, rid + "_shadow.png")
        bpy.ops.render.render(write_still=True)
        LOG["renders"].append({"id": rid, "body_s": round(tb, 2), "shadow_s": round(time.time() - t, 2)})
    shutil.rmtree(tmpd, ignore_errors=True)
    json.dump({"schema": "uc.anchors/1", "character": SPEC["id"], "units": "m", "pixel_origin": "top-left",
               "note": "anchors sit on the subdivision control cage (sub-millimetre offset from the smoothed surface)",
               "renders": out_anchors}, open(os.path.join(OUT, "anchors.json"), "w"), indent=1)
    LOG["total_s"] = round(time.time() - T0, 2)
    json.dump(LOG, open(os.path.join(OUT, "build_log.json"), "w"), indent=1)


main()
