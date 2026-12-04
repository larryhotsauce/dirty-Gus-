"""Render an oblique preview of a built .blend (Cycles CPU, low samples).
Usage: python3 blender/render_preview.py out/x.blend out/x.png [roads|-] [cx cy dist heading_deg]
(cx, cy in EPSG:6348; read out/<name>_origin.txt for the local origin)"""
import sys, math, bpy, mathutils
blend, png = sys.argv[1], sys.argv[2]
bpy.ops.wm.open_mainfile(filepath=blend)
sc = bpy.context.scene
if len(sys.argv) > 3 and sys.argv[3] == "roads":
    red = bpy.data.materials.new("red"); red.diffuse_color = (1, 0, 0, 1); red.use_nodes = True
    red.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.9, 0.05, 0.05, 1)
    for o in sc.objects:
        if o.name.startswith("1ROAD"): o.data.materials[0] = red
obs = [o for o in sc.objects if o.type == "MESH"]
pts = [o.matrix_world @ mathutils.Vector(c) for o in obs for c in o.bound_box]
lo = mathutils.Vector([min(p[i] for p in pts) for i in range(3)]); hi = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
ctr = (lo + hi) / 2; size = max(hi.x - lo.x, hi.y - lo.y)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam)
cam.location = ctr + mathutils.Vector((0, -size * 0.75, size * 0.55))
if len(sys.argv) > 7:
    import re, os
    ox, oy = map(float, re.findall(r"[\d.]+", open(blend.replace(".blend", "_origin.txt")).read())[-2:])
    cx, cy, dist, hd = map(float, sys.argv[4:8])
    hit = sc.ray_cast(bpy.context.evaluated_depsgraph_get(), mathutils.Vector((cx - ox, cy - oy, 500)), mathutils.Vector((0, 0, -1)))
    ctr = mathutils.Vector((cx - ox, cy - oy, hit[1].z if hit[0] else 10))
    h = math.radians(hd)
    cam.location = ctr + mathutils.Vector((-math.sin(h) * dist, -math.cos(h) * dist, dist * 0.45))
    size = dist
cam.rotation_euler = (ctr - cam.location).to_track_quat("-Z", "Y").to_euler()
cam.data.clip_end = size * 10; sc.camera = cam
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); sun.data.energy = 4
sun.rotation_euler = (math.radians(40), 0, math.radians(30)); sc.collection.objects.link(sun)
sc.render.engine = "CYCLES"; sc.cycles.samples = 16; sc.cycles.device = "CPU"
sc.render.resolution_x, sc.render.resolution_y = 1600, 1000
sc.world = bpy.data.worlds.new("w"); sc.world.color = (0.6, 0.7, 0.85)
sc.render.filepath = png; bpy.ops.render.render(write_still=True)
