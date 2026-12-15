# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Universal Creator contributors
# Reusable spec-driven asset builder (M1 characters, M2 sets). Runs INSIDE Blender (bpy); started by stage.py:
#   blender -b --factory-startup --python blender_build.py -- JOB.json
# Character JOB = {"kind": "character", "spec": <uc.character/1>, "out": dir, "renders": [{"angle": deg, "pose": {...}}],
#   "resolution": [w, h], "samples": n, "shadow_samples": n, "denoise": bool}
#   -> <id>.blend, <render>_body.png (RGBA), <render>_shadow.png (RGBA, shadow only), <render>_depth.exr,
#      <render>_mask.png (16-bit), anchors.json, build_log.json
# Set JOB = {"kind": "set", "spec": <uc.set/1>, "out": dir, "resolution": [w, h], "samples": n, "denoise": bool}
#   -> <id>.blend, <id>_sharp.png, <id>_dof.png (depth-of-field from the depth pass), <id>_depth.exr, cameras.json, build_log.json
# Nothing in here is specific to one asset: every value comes from the spec. Pixel-affecting: bump IMPL in stage.py when
# this file changes (tests/impl_versions.py guard).
import bpy, json, math, os, shutil, sys, time
from mathutils import Vector, Euler, noise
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


def smooth_window(t, lo, hi, edge=0.15):
    if t <= lo or t >= hi: return 0.0
    e = (hi - lo) * edge; a = min((t - lo) / e, 1.0, (hi - t) / e)
    return a * a * (3 - 2 * a)


# ---------- geometry: lofted profile (character bodies, attached parts, set props) ----------
def section_fn(form):
    """form = {dimensions, profile}: returns point(t, th), the undisplaced surface point at height fraction t and section
    angle th (0 = facing camera, i.e. -Y). profile.bend offsets the spine along x/y (fractions of the height)."""
    D, P = form["dimensions"], form["profile"]
    W, Dp = monotone_curve(P["width"]), monotone_curve(P["depth"])
    bend = P.get("bend")
    bx = monotone_curve([[b[0], b[1]] for b in bend]) if bend else (lambda t: 0.0)
    by = monotone_curve([[b[0], b[2]] for b in bend]) if bend else (lambda t: 0.0)
    e = 2.0 / P["cross_section_exponent"]; ff = P.get("front_flatten", 0.0); H = D["height_m"]

    def point(t, th):
        cap = 1.0
        if t < P["cap_base"]: cap = math.sqrt(max(0.0, 1 - (1 - t / P["cap_base"]) ** 2))
        if t > 1 - P["cap_tip"]: cap = math.sqrt(max(0.0, 1 - (1 - (1 - t) / P["cap_tip"]) ** 2))
        w = W(t) * D["width_m"] / 2 * cap; d = Dp(t) * D["depth_m"] / 2 * cap
        s, c = math.sin(th), math.cos(th)
        x = w * math.copysign(abs(s) ** e, s)
        y = -d * math.copysign(abs(c) ** e, c) * ((1 - ff) if c > 0 else 1.0)
        return Vector((x + bx(t) * H, y - by(t) * H, t * H))
    return point


def ring_ts(n):
    return [(1 - math.cos(math.pi * i / n)) / 2 for i in range(1, n)]   # denser near the caps


def build_lofted(name, form):
    P = form["profile"]; R, M = P["rings"], P["segments"]; pt = section_fn(form)
    ts = ring_ts(R); ths = [2 * math.pi * j / M for j in range(M)]
    verts = [pt(0.0, 0.0)] + [pt(t, th) for t in ts for th in ths] + [pt(1.0, 0.0)]
    top = len(verts) - 1; idx = lambda i, j: 1 + i * M + (j % M)
    faces = [(0, idx(0, j + 1), idx(0, j)) for j in range(M)]
    faces += [(idx(i, j), idx(i, j + 1), idx(i + 1, j + 1), idx(i + 1, j)) for i in range(len(ts) - 1) for j in range(M)]
    faces += [(idx(len(ts) - 1, j), idx(len(ts) - 1, j + 1), top) for j in range(M)]
    me = bpy.data.meshes.new(name); me.from_pydata([tuple(v) for v in verts], [], faces); me.update()
    params = [(None, None)] + [(t, th) for t in ts for th in ths] + [(None, None)]
    return me, params


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def geometry_layers(form, me, params, seed):
    """Ordered geometry layers displace along the vertex normal (bump layers are handled in the material)."""
    disp = [0.0] * len(me.vertices)
    for L in form.get("surface_layers", []):
        for k, v in enumerate(me.vertices):
            t, th = params[k]
            if t is None: continue
            if L["type"] == "groove":
                front = max(math.cos(th), 0.0) ** 0.5
                disp[k] -= L["depth_m"] * math.exp(-(v.co.x / L["width_m"]) ** 2) * smooth_window(t, *L["t_range"]) * front
            elif L["type"] == "ribs":
                lo, hi = L["t_range"]; front = max(math.cos(th), 0.0) if L.get("front_only") else 1.0
                disp[k] += L["amplitude_m"] * math.sin(2 * math.pi * L["count"] * (t - lo) / (hi - lo)) * smooth_window(t, lo, hi) * front
            elif L["type"] == "crease":              # lengthwise creases around the section (wrinkles, lobes)
                lo, hi = L["t_range"]; win = smooth_window(t, lo, hi, L.get("edge", 0.15))
                if win == 0.0: continue
                s = L.get("seed", seed); u = (t - lo) / (hi - lo); acc = 0.0
                for c in range(L["count"]):
                    ph = math.radians(L.get("phase_deg", 0.0)) + 2 * math.pi * c / L["count"] + 2 * math.pi * L.get("twist", 0.0) * u
                    ph += L.get("wobble", 0.0) * noise.noise(Vector((u * 3.0, c * 1.7, s * 0.37)))
                    depth = 1.0 + L.get("depth_jitter", 0.0) * noise.noise(Vector((u * 2.0 + 5.1, c * 2.3, s * 0.11)))
                    acc += max(depth, 0.0) * math.exp(-(wrap(th - ph) / L["width_rad"]) ** 2)
                disp[k] -= L["depth_m"] * acc * win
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


def lofted_object(name, form, seed, subdivision=None):
    me, params = build_lofted(name, form)
    set_positions(me, geometry_layers(form, me, params, seed))
    for p in me.polygons: p.use_smooth = True
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    sub = form["profile"]["subdivision"] if subdivision is None else subdivision
    if sub:
        sd = ob.modifiers.new("subdiv", "SUBSURF"); sd.levels = 1; sd.render_levels = sub
    return ob, params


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
    if "gradient" in rec:                           # colour along the height (generated z: 0 base .. 1 tip)
        g = rec["gradient"]; sep = N.new("ShaderNodeSeparateXYZ"); Lk.new(coord.outputs["Generated"], sep.inputs["Vector"])
        color = mix(math_("MULTIPLY", maprange(sep.outputs["Z"], *g["t_range"]), g["strength"]), color, g["color"])
    if "color_variation" in rec:
        cv = rec["color_variation"]; nz = tex("ShaderNodeTexNoise", cv["scale"], seed + 1); nz.inputs["Detail"].default_value = 4
        color = mix(math_("MULTIPLY", maprange(nz.outputs["Fac"], 0.35, 0.65), cv["strength"]), color, cv["color"])
    if "cavity" in rec:                             # deeper colour in concave areas (grooves, creases): Cycles pointiness
        cv = rec["cavity"]; geo = N.new("ShaderNodeNewGeometry")
        color = mix(math_("MULTIPLY", maprange(geo.outputs["Pointiness"], 0.5, 0.5 - cv["contrast"]), cv["strength"]), color, cv["color"])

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
    c = rec["coat"]; bsdf.inputs["Coat IOR"].default_value = c.get("ior", 1.33)
    if c.get("roughness_variation"):                 # micro variation of the film: sheen breaks up instead of a uniform shell
        nz = tex("ShaderNodeTexNoise", c.get("variation_scale", 25.0), seed + 5); nz.inputs["Detail"].default_value = 5
        Lk.new(math_("MAXIMUM", math_("ADD", math_("MULTIPLY", math_("SUBTRACT", nz.outputs["Fac"], 0.5), c["roughness_variation"] * 2), c["roughness"]), 0.0),
               bsdf.inputs["Coat Roughness"])
    else:
        bsdf.inputs["Coat Roughness"].default_value = c["roughness"]
    if wet is None: bsdf.inputs["Coat Weight"].default_value = c["weight"]
    else: Lk.new(math_("MULTIPLY", math_("ADD", math_("MULTIPLY", wet, 0.7), 0.3), c["weight"]), bsdf.inputs["Coat Weight"])
    bsdf.inputs["Specular IOR Level"].default_value = rec.get("specular", 0.5)   # low under a wet coat: no milky base sheen
    bsdf.inputs["Transmission Weight"].default_value = rec.get("transmission", 0.0)
    if "emission" in rec:
        bsdf.inputs["Emission Color"].default_value = (*rec["emission"]["color"], 1.0)
        bsdf.inputs["Emission Strength"].default_value = rec["emission"]["strength"]
    return m


# ---------- anchors, parts, rig, camera ----------
def anchor_index(params, t, deg):
    th = math.radians(deg) % (2 * math.pi)
    best, bk = None, 0
    for k, (pt, pth) in enumerate(params):
        if pt is None: continue
        dth = min(abs(pth - th), 2 * math.pi - abs(pth - th))
        s = (pt - t) ** 2 * 4 + dth ** 2 * 0.05
        if best is None or s < best: best, bk = s, k
    return bk


def make_part(spec, part, body_mat):
    name = f"{spec['id']}_{part['id']}"; seed = spec["bake"]["seed"]
    if part["primitive"] == "lofted":
        ob, _ = lofted_object(name, part, seed)
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0)
        ob = bpy.context.active_object; ob.name = name
        sx, sy, sz = part["size_m"]
        if part["primitive"] == "capsule":                 # cylinder between two hemispheres: stretch the halves apart
            r = min(sx, sy) / 2; half = max(sz / 2 - r, 0.0)
            for v in ob.data.vertices: v.co = Vector((v.co.x * sx / 2, v.co.y * sy / 2, v.co.z * r + math.copysign(half, v.co.z)))
        else:
            for v in ob.data.vertices: v.co = Vector((v.co.x * sx / 2, v.co.y * sy / 2, v.co.z * sz / 2))
        bpy.ops.object.shade_smooth()
    ob.rotation_euler = Euler([math.radians(a) for a in part.get("rotation_deg", (0, 0, 0))])
    mat = part.get("material", "body")
    ob.data.materials.append(body_mat if mat == "body" else make_material(name + "_mat", mat, part.get("surface_layers", []), seed))
    return ob


def area(name, loc, target, size, size_y, energy, color=(1, 1, 1), shadow=True):
    ld = bpy.data.lights.new(name, "AREA"); ld.shape = "RECTANGLE"; ld.size, ld.size_y, ld.energy = size, size_y, energy
    ld.color = color; ld.use_shadow = shadow
    ob = bpy.data.objects.new(name, ld); bpy.context.scene.collection.objects.link(ob); ob.location = loc
    ob.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler(); return ob


def world(color):
    w = bpy.data.worlds.new("uc_world"); w.use_nodes = True
    bg = w.node_tree.nodes["Background"]; bg.inputs["Color"].default_value = (*color, 1); bg.inputs["Strength"].default_value = 1.0
    bpy.context.scene.world = w


def rig_soft3pt_v1(H, C):
    """Shared soft 3-point rig, scaled to the character height H around target C (camera looks along +Y)."""
    E = 220.0 * (H / 1.2) ** 2
    def at(d, k): return C + Vector(d).normalized() * k * H
    area("key", at((-0.3, -1.0, 0.3), 3.0), C, 0.6 * H, 0.8 * H, E)
    area("fill", at((1.1, -0.8, 0.15), 3.2), C, 2.2 * H, 2.2 * H, 0.12 * E)
    area("rim", at((0.6, 1.1, 0.8), 2.6), C, 0.6 * H, 1.6 * H, 1.3 * E)
    world((0.02, 0.02, 0.022))


def rig_soft_wet_v2(H, C):
    """Shared rig for characters AND sets (M2). High soft key (short contact shadow), a broad glossy-only sheen card near
    the camera whose reflection spreads a wet sheen across camera-facing surfaces, soft fill, and a rim that lights edges
    but casts no shadow (no long shadow towards the camera)."""
    E = 220.0 * (H / 1.2) ** 2
    def at(d, k): return C + Vector(d).normalized() * k * H
    area("key", at((-0.45, -0.75, 1.0), 3.0), C, 1.1 * H, 1.1 * H, 1.15 * E)
    # card at -5 deg elevation: with the camera ~8 deg above, its mirror reflection lands on near-vertical camera-facing surfaces
    sh = area("sheen", at((0.0, -1.0, -0.09), 3.4), C, 3.0 * H, 2.2 * H, 2.4 * E, shadow=False)
    sh.visible_diffuse = False                      # reflections only: a wet sheen without flattening the shading
    area("fill", at((1.1, -0.8, 0.15), 3.2), C, 2.2 * H, 2.2 * H, 0.05 * E)
    area("rim", at((0.6, 1.1, 0.8), 2.6), C, 0.6 * H, 1.6 * H, 1.1 * E, shadow=False)
    world((0.02, 0.02, 0.022))


RIGS = {"soft3pt_v1": rig_soft3pt_v1, "soft_wet_v2": rig_soft_wet_v2}


def camera(spec, H, top):
    cs = spec["bake"]["camera"]; cd = bpy.data.cameras.new("cam"); cd.sensor_fit = "VERTICAL"; cd.sensor_height = 24.0
    cd.lens = cs["focal_mm"]; cd.shift_x = -cs.get("offset_x", 0.0); cd.clip_start = 0.01 * H; cd.clip_end = 100 * H
    ob = bpy.data.objects.new("cam", cd); bpy.context.scene.collection.objects.link(ob); bpy.context.scene.camera = ob
    vfov = 2 * math.atan(12.0 / cs["focal_mm"]); dist = (top / cs["frame_fill"]) / 2 / math.tan(vfov / 2)
    C = Vector((0, 0, cs.get("target_t", 0.5) * top)); e = math.radians(cs.get("elevation_deg", 5.0))
    ob.location = C + Vector((0, -math.cos(e), math.sin(e))) * dist
    ob.rotation_euler = (C - ob.location).to_track_quat("-Z", "Y").to_euler()
    return ob, C


def render_setup(sc, samples_seed, look=True):
    r = sc.render; r.engine = "CYCLES"; r.resolution_x, r.resolution_y = JOB["resolution"]; r.resolution_percentage = 100
    r.use_persistent_data = True
    r.image_settings.file_format = "PNG"; r.image_settings.color_depth = "8"
    sc.view_settings.view_transform = "AgX"
    try: sc.view_settings.look = "AgX - Medium High Contrast"
    except TypeError: LOG["warnings"].append("AgX look missing: look None")
    cy = sc.cycles; cy.device = "CPU"; cy.seed = samples_seed; cy.use_adaptive_sampling = True; cy.adaptive_threshold = 0.01
    import _cycles
    den = JOB["denoise"] and bool(getattr(_cycles, "with_openimagedenoise", False))
    if JOB["denoise"] and not den: LOG["warnings"].append("OpenImageDenoise not in this Blender build: rendered without denoise")
    cy.use_denoising = den
    if den: cy.denoiser = "OPENIMAGEDENOISE"; cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    LOG["denoiser"] = "OPENIMAGEDENOISE" if den else None
    sc.view_layers[0].use_pass_z = True
    return r, cy


def file_out(nt, base, name, fmt, mode, depth, src):
    n = nt.nodes.new("CompositorNodeOutputFile"); n.base_path = base; n.file_slots[0].path = name + "_"
    n.format.file_format = fmt; n.format.color_mode = mode; n.format.color_depth = depth
    nt.links.new(src, n.inputs[0]); return n


def take_pass(tmpd, kind, dest):
    got = [f for f in os.listdir(tmpd) if f.startswith(kind + "_")]
    if len(got) != 1: raise SystemExit(f"{kind} pass not written: {got}")
    shutil.move(os.path.join(tmpd, got[0]), dest)


# ---------- character ----------
def build_character():
    sc = bpy.context.scene; seed = SPEC["bake"]["seed"]
    for o in list(bpy.data.objects): bpy.data.objects.remove(o)
    body, params = lofted_object(SPEC["id"], SPEC, seed); me = body.data
    rest = [v.co.copy() for v in me.vertices]
    mat = make_material(SPEC["id"] + "_mat", SPEC["material"], SPEC["surface_layers"], seed); me.materials.append(mat)
    anchors = [dict(a, k=anchor_index(params, a["t"], a["angle_deg"])) for a in SPEC["anchors"]]
    names = {a["name"] for a in anchors}
    for p in SPEC["attached_parts"]:
        if p["anchor"] not in names: raise SystemExit(f"attached part {p['id']}: unknown anchor {p['anchor']}")
    parts = [(p, make_part(SPEC, p, mat)) for p in SPEC["attached_parts"]]
    for p, ob in parts: ob.parent = body

    H = SPEC["dimensions"]["height_m"]
    pose0 = JOB["renders"][0]["pose"]; set_positions(me, apply_pose(SPEC, rest, pose0))
    place_parts = lambda: [setattr(ob, "location", me.vertices[next(a["k"] for a in anchors if a["name"] == p["anchor"])].co + Vector(p.get("offset_m", (0, 0, 0)))) for p, ob in parts]
    place_parts(); bpy.context.view_layer.update()
    top = max([v.co.z for v in me.vertices] + [(ob.matrix_world @ Vector(c)).z for _, ob in parts for c in ob.bound_box])   # frame parts too
    ground = bpy.data.objects.new("ground", bpy.data.meshes.new("ground")); sc.collection.objects.link(ground)
    s = 6 * H; ground.data.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)]); ground.is_shadow_catcher = True
    cam, C = camera(SPEC, H, top); RIGS[SPEC["bake"]["lighting_rig"]](H, C)

    r, cy = render_setup(sc, seed); r.film_transparent = True; r.image_settings.color_mode = "RGBA"
    os.makedirs(OUT, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, SPEC["id"] + ".blend"), compress=True)
    LOG["setup_s"] = round(time.time() - T0, 2); LOG["vertices"] = len(me.vertices)

    sc.use_nodes = True; nt = sc.node_tree; nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers"); comp = nt.nodes.new("CompositorNodeComposite"); nt.links.new(rl.outputs["Image"], comp.inputs["Image"])
    tmpd = os.path.join(OUT, "_passes")
    file_out(nt, tmpd, "depth", "OPEN_EXR", "RGB", "32", rl.outputs["Depth"]); file_out(nt, tmpd, "mask", "PNG", "BW", "16", rl.outputs["Alpha"])

    cam_dir = (C - cam.location).normalized(); out_anchors = []
    for job in JOB["renders"]:
        rid = f"{SPEC['id']}_a{int(round(job['angle'])) % 360:03d}_{job['pose']['id']}"
        set_positions(me, apply_pose(SPEC, rest, job["pose"])); body.rotation_euler = (0, 0, math.radians(-job["angle"]))
        place_parts(); bpy.context.view_layer.update()
        mw = body.matrix_world; nm = mw.to_3x3()
        pts = {a["name"]: (mw @ (me.vertices[a["k"]].co + me.vertices[a["k"]].normal * a.get("offset_m", 0.0)), (nm @ me.vertices[a["k"]].normal).normalized()) for a in anchors}
        low = [mw @ v.co for v in me.vertices if v.co.z < 0.01 * H]
        pts["ground_contact"] = (sum(low, Vector()) / len(low) * Vector((1, 1, 0)), Vector((0, 0, -1)))
        rec = {"render": rid, "angle_deg": job["angle"], "pose": job["pose"], "image_size": JOB["resolution"], "anchors": {}}
        for n, (w, nrm) in pts.items():
            v = world_to_camera_view(sc, cam, w)
            rec["anchors"][n] = {"world_m": [round(x, 5) for x in w], "normal": [round(x, 4) for x in nrm],
                                 "pixel": [round(v.x * JOB["resolution"][0], 2), round((1 - v.y) * JOB["resolution"][1], 2)],
                                 "facing_camera": n == "ground_contact" or nrm.dot(cam_dir) < 0}
        v0, v1 = world_to_camera_view(sc, cam, pts["ground_contact"][0]), world_to_camera_view(sc, cam, pts["ground_contact"][0] + Vector((0, 0, 1)))
        rec["px_per_m_at_contact"] = round((v1.y - v0.y) * JOB["resolution"][1], 2)
        out_anchors.append(rec)
        t = time.time()                                # body: character only, ground hidden, depth + mask passes
        ground.hide_render = True
        body.visible_camera = True
        for _, ob in parts: ob.visible_camera = True
        sc.use_nodes = True; cy.samples = JOB["samples"]; r.filepath = os.path.join(OUT, rid + "_body.png")
        shutil.rmtree(tmpd, ignore_errors=True); bpy.ops.render.render(write_still=True)
        take_pass(tmpd, "depth", os.path.join(OUT, f"{rid}_depth.exr")); take_pass(tmpd, "mask", os.path.join(OUT, f"{rid}_mask.png"))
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


# ---------- set (environment) ----------
def set_prop(spec, p, mats):
    seed = spec["bake"]["seed"]; shape = p["shape"]
    if shape == "lofted":
        ob, _ = lofted_object(spec["id"] + "_" + p["id"], p, seed)
    else:
        sx, sy, sz = p["size_m"]
        if shape == "box": bpy.ops.mesh.primitive_cube_add(size=1.0)
        elif shape == "cylinder": bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=1.0)
        else: bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=0.5)
        ob = bpy.context.active_object; ob.name = spec["id"] + "_" + p["id"]; ob.scale = (sx, sy, sz)
        bpy.ops.object.transform_apply(scale=True)
        if p.get("bevel_m"):
            bv = ob.modifiers.new("bevel", "BEVEL"); bv.width = p["bevel_m"]; bv.segments = 6; bv.limit_method = "ANGLE"
        if p.get("noise_m"):                        # organic unevenness on primitive props (walls, floors)
            sd = ob.modifiers.new("subdiv", "SUBSURF"); sd.subdivision_type = "SIMPLE"; sd.levels = sd.render_levels = 5
            tx = bpy.data.textures.new(ob.name + "_tx", "CLOUDS"); tx.noise_scale = p.get("noise_scale_m", 1.0)
            dm = ob.modifiers.new("disp", "DISPLACE"); dm.texture = tx; dm.strength = p["noise_m"]; dm.mid_level = 0.5
        bpy.ops.object.shade_smooth()
    ob.data.materials.append(mats[p["material"]])
    obs = [ob]; rp = p.get("repeat")
    for i in range(1, rp["count"] if rp else 1):
        c = ob.copy(); bpy.context.scene.collection.objects.link(c); obs.append(c)
    for i, o in enumerate(obs):
        o.location = Vector(p["location_m"]) + (Vector(rp["step_m"]) * i if rp else Vector())
        o.rotation_euler = Euler([math.radians(a) for a in p.get("rotation_deg", (0, 0, 0))])
    return obs


def set_camera(cs, res):
    cd = bpy.data.cameras.new("cam"); cd.sensor_fit = "HORIZONTAL"; cd.sensor_width = 36.0; cd.lens = cs["focal_mm"]
    cd.clip_start, cd.clip_end = 0.05, 500.0
    ob = bpy.data.objects.new("cam", cd); bpy.context.scene.collection.objects.link(ob); bpy.context.scene.camera = ob
    ob.location = Vector(cs["location_m"]); tgt = Vector(cs["target_m"])
    ob.rotation_euler = (tgt - ob.location).to_track_quat("-Z", "Y").to_euler()
    cd.dof.focus_distance = (Vector(cs.get("focus_m", cs["target_m"])) - ob.location).length
    cd.dof.aperture_fstop = cs.get("fstop", 2.8)
    return ob


def build_set():
    sc = bpy.context.scene; B = SPEC["bake"]; seed = B["seed"]
    for o in list(bpy.data.objects): bpy.data.objects.remove(o)
    mats = {k: make_material(f"{SPEC['id']}_{k}", v["material"], v.get("bump_layers", []), seed) for k, v in SPEC["materials"].items()}
    nprops = sum(len(set_prop(SPEC, p, mats)) for p in SPEC["props"])
    rg = B["rig_anchor"]; RIGS[B["lighting_rig"]](rg["height_m"], Vector(rg["location_m"]) + Vector((0, 0, rg["height_m"] / 2)))
    world(B.get("world_color", (0.02, 0.02, 0.022)))
    for L in SPEC.get("lights", []):
        if L["type"] == "area":
            area(L["id"], Vector(L["location_m"]), Vector(L["target_m"]), L["size_m"][0], L["size_m"][1], L["energy_w"], tuple(L["color"]), L.get("shadow", True))
        else:
            ld = bpy.data.lights.new(L["id"], "POINT"); ld.energy = L["energy_w"]; ld.color = tuple(L["color"]); ld.shadow_soft_size = L.get("radius_m", 0.1)
            ob = bpy.data.objects.new(L["id"], ld); sc.collection.objects.link(ob); ob.location = L["location_m"]
    cam = set_camera(B["camera"], JOB["resolution"])
    r, cy = render_setup(sc, seed); r.film_transparent = False; r.image_settings.color_mode = "RGB"
    sc.view_settings.exposure = B.get("exposure", 0.0)
    os.makedirs(OUT, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, SPEC["id"] + ".blend"), compress=True)
    LOG["setup_s"] = round(time.time() - T0, 2); LOG["props"] = nprops

    # one render: sharp plate (composite), depth EXR, and a depth-of-field plate made from the depth pass (Defocus node)
    sc.use_nodes = True; nt = sc.node_tree; nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers"); comp = nt.nodes.new("CompositorNodeComposite"); nt.links.new(rl.outputs["Image"], comp.inputs["Image"])
    # stylised depth blur, not lens optics (a real wide lens at this distance is nearly all in focus):
    # radius = blur_max_px * |1 - focus/depth|, capped at blur_max_px (scaled from a 3840-wide plate)
    bmax = B["camera"].get("blur_max_px", 48) * JOB["resolution"][0] / 3840
    def cmath(op, a, b):
        n = nt.nodes.new("CompositorNodeMath"); n.operation = op
        for i, x in enumerate((a, b)):
            if isinstance(x, (int, float)): n.inputs[i].default_value = x
            else: nt.links.new(x, n.inputs[i])
        return n.outputs[0]
    rad = cmath("MINIMUM", cmath("MULTIPLY", cmath("ABSOLUTE", cmath("SUBTRACT", 1.0, cmath("DIVIDE", cam.data.dof.focus_distance, rl.outputs["Depth"])), 0.0), bmax), bmax)
    df = nt.nodes.new("CompositorNodeDefocus"); df.use_zbuffer = False; df.z_scale = 1.0; df.blur_max = bmax
    nt.links.new(rl.outputs["Image"], df.inputs["Image"]); nt.links.new(rad, df.inputs["Z"])
    tmpd = os.path.join(OUT, "_passes")
    file_out(nt, tmpd, "depth", "OPEN_EXR", "RGB", "32", rl.outputs["Depth"]); file_out(nt, tmpd, "dof", "PNG", "RGB", "8", df.outputs["Image"])
    t = time.time(); cy.samples = JOB["samples"]; r.filepath = os.path.join(OUT, SPEC["id"] + "_sharp.png")
    shutil.rmtree(tmpd, ignore_errors=True); bpy.ops.render.render(write_still=True)
    take_pass(tmpd, "depth", os.path.join(OUT, SPEC["id"] + "_depth.exr")); take_pass(tmpd, "dof", os.path.join(OUT, SPEC["id"] + "_dof.png"))
    shutil.rmtree(tmpd, ignore_errors=True)
    LOG["renders"].append({"id": SPEC["id"], "body_s": round(time.time() - t, 2), "shadow_s": 0.0})

    # cameras.json: wide camera + crop framings of the master plate (a crop of the plate == a longer lens, same position)
    W, Hh = JOB["resolution"]; cd = cam.data
    def px(p):
        v = world_to_camera_view(sc, cam, Vector(p)); return [round(v.x * W, 2), round((1 - v.y) * Hh, 2)], v.z
    marks = {}
    for m in SPEC.get("marks", []):
        g, z = px(m["location_m"]); top, _ = px(Vector(m["location_m"]) + Vector((0, 0, 1)))
        marks[m["name"]] = {"world_m": m["location_m"], "pixel": g, "distance_m": round(z, 3), "px_per_m": round(g[1] - top[1], 2)}
    framings = [{"id": "wide", "crop_px": [0, 0, W, Hh], "focal_mm": cd.lens}]
    for f in B["camera"].get("framings", []):
        cx, cy_ = f["center"]; w, h = W / f["zoom"], Hh / f["zoom"]
        x0 = min(max(cx * W - w / 2, 0), W - w); y0 = min(max(cy_ * Hh - h / 2, 0), Hh - h)
        framings.append({"id": f["id"], "crop_px": [round(x0), round(y0), round(w), round(h)], "focal_mm": round(cd.lens * f["zoom"], 2),
                         "shift": [round(((x0 + w / 2) / W - 0.5) * f["zoom"], 4), round((0.5 - (y0 + h / 2) / Hh) * f["zoom"] * Hh / W, 4)]})
    json.dump({"schema": "uc.set_cameras/1", "set": SPEC["id"], "image_size": [W, Hh], "pixel_origin": "top-left",
               "camera": {"location_m": [round(x, 4) for x in cam.location], "rotation_euler_rad": [round(x, 5) for x in cam.rotation_euler],
                          "focal_mm": cd.lens, "sensor_width_mm": cd.sensor_width, "focus_distance_m": round(cd.dof.focus_distance, 3),
                          "fstop": cd.dof.aperture_fstop},
               "lighting_rig": B["lighting_rig"], "rig_anchor": B["rig_anchor"], "framings": framings, "marks": marks,
               "note": "framings are crops of the master plate (equivalent focal = wide focal x zoom, same camera position)"},
              open(os.path.join(OUT, "cameras.json"), "w"), indent=1)


(build_set if JOB.get("kind") == "set" else build_character)()
LOG["total_s"] = round(time.time() - T0, 2)
json.dump(LOG, open(os.path.join(OUT, "build_log.json"), "w"), indent=1)
