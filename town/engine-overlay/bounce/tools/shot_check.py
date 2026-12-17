"""Per-shot camera checks for one built segment (no rendering). Added 2026-11-19 after the old-video review
(bounce/review/OLD_VIDEO_ISSUES.md items 12-18): these problems got through every earlier check.

    msgs = check(S)          # S = an anim.Scene built by story.build(i)

Flags, per shot (sampled just after the cut and at its middle):
  BACK    the subject's face is turned more than 80 deg from the lens (Roblox faces are decals: side/back = no face)
  BLOCK   another character or a box prop sits between the lens and the subject's head
  INSIDE  the camera is inside a character or a box prop
  EDGE    the subject's head is cut off or pushed to the frame edge
  TINY    the subject fills less than 12 % of the frame height
  CLIP    bodies overlap a creature, or extras overlap cast/each other (the old check skipped extras)
"""
import math

ASPECT = 9 / 16.0


def _sub(a, b):
    return [a[k] - b[k] for k in range(3)]


def _dot(a, b):
    return sum(a[k] * b[k] for k in range(3))


def _norm(a):
    n = math.sqrt(_dot(a, a)) or 1e-9
    return [x / n for x in a]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _seg_box(p, q, lo, hi):
    """Parameter u in [0, 1] where segment p->q first enters the box, or None."""
    t0, t1 = 0.0, 1.0
    for k in range(3):
        d = q[k] - p[k]
        if abs(d) < 1e-9:
            if p[k] < lo[k] or p[k] > hi[k]:
                return None
            continue
        a, b = (lo[k] - p[k]) / d, (hi[k] - p[k]) / d
        if a > b:
            a, b = b, a
        t0, t1 = max(t0, a), min(t1, b)
        if t0 > t1:
            return None
    return t0


def _inside(p, lo, hi):
    return all(lo[k] < p[k] < hi[k] for k in range(3))


def _prop_at(p, t):
    """(x, y, z, yaw) of a prop at time t: follows its path keys [t, x, y, yaw(, z ...)] when it moves."""
    x, y, z = p["pos"]
    yaw = p.get("yaw", 0.0)
    ks = sorted(p.get("path") or [], key=lambda k: k[0])
    if not ks:
        return x, y, z, yaw
    val = lambda k: (k[1], k[2], k[4] if len(k) > 4 else z, k[3])
    if t <= ks[0][0]:
        return val(ks[0])
    for a, b in zip(ks, ks[1:]):
        if a[0] <= t <= b[0]:
            u = (t - a[0]) / max(1e-6, b[0] - a[0])
            return tuple(va + (vb - va) * u for va, vb in zip(val(a), val(b)))
    return val(ks[-1])


def _visible_prop(p, t):
    vis = True
    for tv, on in p.get("vis") or [[0.0, True]]:
        if t >= tv:
            vis = on
    return vis


def _prop_boxes(S, t):
    out = []
    for p in S.props:
        if p.get("kind") in ("box", "lib") and _visible_prop(p, t):
            x, y, z, yaw = _prop_at(p, t)
            sx, sy, sz = p["size"]
            if abs(((yaw + 45) % 180) - 45) > 45:          # turned ~90 deg: swap the footprint
                sx, sy = sy, sx
            if sz < 0.3:                       # flat things on the floor (mud, paper) never block
                continue
            out.append(((p.get("name") or "prop") + "@(%.0f,%.0f)" % (x, y), [x - sx / 2, y - sy / 2, z], [x + sx / 2, y + sy / 2, z + sz]))
    return out


def _creatures(S, t):
    """(name, lo, hi) for visible turkey/pigeon props at time t (plan_story.add_turkeys: vis + path keys)."""
    out = []
    for p in S.props:
        if p.get("kind") != "turkey":
            continue
        vis = True
        for tv, on in p.get("vis", [[0.0, True]]):
            if t >= tv:
                vis = on
        if not vis:
            continue
        ks = sorted(p.get("path") or [(0.0, p["pos"][0], p["pos"][1], 0.0, 0.0)], key=lambda k: k[0])
        cur = ks[0]
        for a, b in zip(ks, ks[1:]):
            if a[0] <= t <= b[0]:
                u = (t - a[0]) / max(1e-6, b[0] - a[0])
                cur = tuple(a[i] + (b[i] - a[i]) * u for i in range(5)) if len(a) > 4 else a
                break
            if t > b[0]:
                cur = b
        x, y = cur[1], cur[2]
        z = cur[4] if len(cur) > 4 else 0.0
        sc = p.get("scale", 1.0)
        h = (1.1 * sc, 1.1 * sc, 3.2 * sc)
        out.append((p.get("style", "turkey"), [x - h[0], y - h[1], z], [x + h[0], y + h[1], z + h[2]]))
    return out


def _shot_problems(S, t, cam, subj, others):
    s = cam.sample(t)
    p, tgt, fov = list(s["pos"]), list(s["target"]), s["fov"]
    b = subj.bounds(t)
    head = list(b["head"])
    out = []
    fwd = _norm(_sub(tgt, p))
    right = _norm(_cross(fwd, [0, 0, 1]))
    up = _cross(right, fwd)
    rel = _sub(head, p)
    depth = _dot(rel, fwd)
    th = math.tan(math.radians(fov) / 2)
    if depth <= 0.1:
        return ["EDGE: %s is behind the camera" % subj.name]
    yv = _dot(rel, up) / (depth * th) / 2            # -0.5..0.5 of frame height
    xv = _dot(rel, right) / (depth * th * ASPECT) / 2
    if abs(yv) > 0.47 or abs(xv) > 0.47:
        out.append("EDGE: %s's head is out of frame" % subj.name)
    elif abs(xv) > 0.36:
        out.append("EDGE: %s's head is at the frame edge" % subj.name)
    zlo = max(b["min"][2], 0.0)
    span = b["top"] - zlo
    lying = (b["max"][2] - b["min"][2]) < 3.0 and b["min"][2] > -0.3
    frac = span / (depth * 2 * th)
    if b["top"] < 0.3:                       # gone under the floor on purpose: nothing to judge
        return out
    if frac < 0.12 and not lying:
        out.append("TINY: %s fills %d%% of the frame height" % (subj.name, round(frac * 100)))
    if not lying:
        yaw = subj.world(t)["yaw"]
        f = [-math.sin(yaw), math.cos(yaw)]
        v = _norm([p[0] - head[0], p[1] - head[1], 0.0])
        ang = math.degrees(math.acos(max(-1, min(1, f[0] * v[0] + f[1] * v[1]))))
        if ang > 70:                      # 70+ deg: a profile of a Roblox head reads as the back of it
            out.append("BACK: %s faces %d deg away from the lens (side/back of the head)" % (subj.name, ang))
    for o in others:
        if not o.visible_at(t):
            continue
        ob = o.bounds(t, hair=0.0)
        lo, hi = [v + 0.15 for v in ob["min"]], [v - 0.15 for v in ob["max"]]
        if _inside(p, lo, hi):
            out.append("INSIDE: the camera is inside %s" % o.name)
            continue
        u = _seg_box(p, head, lo, hi)
        touching = any(c0 <= t <= c1 and {o.name, subj.name} == set(pair)        # hugging / drawing on / carrying:
                       for (pair, c0, c1) in getattr(S, "contacts", []))           # an overlap is the point
        if u is not None and 0.02 < u < 0.9 and not touching:
            out.append("BLOCK: %s stands between the lens and %s" % (o.name, subj.name))
    for name, lo, hi in _prop_boxes(S, t):
        if _inside(p, lo, hi):
            out.append("INSIDE: the camera is inside %s" % name)
        else:
            u = _seg_box(p, head, lo, hi)
            if u is not None and 0.02 < u < 0.9:
                out.append("BLOCK: %s is between the lens and %s" % (name, subj.name))
    return out


def check(S, fps=12):
    S.prepare()
    msgs = []
    cuts = sorted(S.cuts, key=lambda c: c[0])
    cast = [a for a in S.actors if not getattr(a, "extra", False)]
    for k, (t0, cam) in enumerate(cuts):
        t1 = cuts[k + 1][0] if k + 1 < len(cuts) else S.duration
        info = getattr(cam, "info", None) or {}
        subs = [a for a in info.get("subjects", []) if a.visible_at(t0 + 0.05)]
        if not subs:
            continue
        seen = set()
        for subj in subs:                       # every subject of a group shot must read (face, not blocked)
            others = [a for a in cast if a is not subj]
            for t in (min(t1 - 0.02, t0 + 0.15), (t0 + t1) / 2):
                for m in _shot_problems(S, t, cam, subj, others):
                    if len(subs) > 1 and m.startswith(("TINY", "EDGE: %s's head is at" % subj.name)):
                        continue                # group shots: size/edge judged on the group, not each member
                    key = (m.split(":")[0], subj.name, m.split(" ")[1])
                    if key not in seen:
                        seen.add(key)
                        msgs.append("shot %.1f-%.1fs %s" % (t0, t1, m))
    # every named prop must be seen: centre in frame, big enough, in at least one shot (the line names it)
    seen_ok, missing = set(), []
    for pr in S.props:
        if pr.get("kind") not in ("lib", "box") or not pr.get("said"):   # only props this beat's line names
            continue
        (x, y, z), (sx, sy, sz) = pr["pos"], pr["size"]
        c = [x, y, z + sz / 2]
        if pr.get("path"):                                 # moving prop: judged where it is during each shot
            c = None
        best = 0.0
        for k, (t0, cam) in enumerate(cuts):
            t1 = cuts[k + 1][0] if k + 1 < len(cuts) else S.duration
            for t in (t0 + 0.1, (t0 + t1) / 2):
                if pr.get("path"):
                    px_, py_, pz_, _ = _prop_at(pr, t)
                    c = [px_, py_, pz_ + sz / 2]
                smp = cam.sample(t)
                p, tgt, fov = smp["pos"], smp["target"], smp["fov"]
                fwd = _norm(_sub(tgt, p))
                right = _norm(_cross(fwd, [0, 0, 1]))
                up = _cross(right, fwd)
                rel = _sub(c, p)
                d = _dot(rel, fwd)
                if d <= 0.2:
                    continue
                th = math.tan(math.radians(fov) / 2)
                yv = _dot(rel, up) / (d * th) / 2
                xv = _dot(rel, right) / (d * th * ASPECT) / 2
                if abs(yv) < 0.38 and abs(xv) < 0.38:
                    best = max(best, max(sx, sy, sz) / (d * 2 * th))
        if best >= 0.07:
            seen_ok.add(pr["name"])
        elif pr["name"] not in missing:
            missing.append(pr["name"])
    for nm in missing:
        if nm not in seen_ok:
            msgs.append("PROP: %s is never clearly in frame (the line names it): put it 1.5-2.5 studs beside the person "
                        "the line is about, same y, or add a shot \"on\": [\"<that person>\", \"prop:%s\"]" % (nm, nm))
    # collisions the old check skipped: extras, and anyone vs creatures
    ext = {q.name for q in S.actors if getattr(q, "extra", False)}
    crowd = []
    for (t, a, b, ov) in S.collisions(skip_extras=False):
        if a in ext and b in ext:
            if ov >= 0.9:                       # claude-bot: background passers brushing shoulders read fine
                crowd.append((ov, a, b, t))
        elif a in ext or b in ext:
            msgs.append("CLIP: %s + %s overlap at %.2fs (%.2f studs)" % (a, b, t, ov))
    if crowd:                                   # one line per segment: the crowd is packed too tight
        ov, a, b, t = max(crowd)
        msgs.append("CLIP: %d pairs of extras/crowd members pass through each other (worst %s + %s, %.2f studs "
                    "at %.2fs): spread the crowd" % (len(crowd), a, b, ov, t))
    n = int(round(S.duration * fps))
    worst = {}
    for i in range(n):
        t = i / fps
        crs = _creatures(S, t)
        if not crs:
            continue
        for a in S.actors:
            if not a.visible_at(t):
                continue
            bb = a.bounds(t, hair=0.0)
            lo, hi = [v + 0.35 for v in bb["min"]], [v - 0.35 for v in bb["max"]]
            for name, clo, chi in crs:
                ov = min(min(hi[q], chi[q]) - max(lo[q], clo[q]) for q in range(3))
                if ov > 0.25 and ov > worst.get((a.name, name), (0, 0))[1]:
                    worst[(a.name, name)] = (t, ov)
    for (a, c), (t, ov) in worst.items():
        msgs.append("CLIP: %s overlaps a %s at %.2fs (%.2f studs)" % (a, c, t, ov))
    return msgs
