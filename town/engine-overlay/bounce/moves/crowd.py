"""Background life: extras walking the set's lanes and idle groups chatting (core/setinfo.py lanes / spots).

    import crowd
    crowd.walkers(S, t0, t1, n=6, seed=1)                 # extras walk the set's lanes, both directions
    crowd.groups(S, t0, t1, n=3, seed=2)                  # idle extras at the set's spots: alive, look, gesture
    crowd.walkers(S, t0, t1, lanes=[(-40, -5, 40, -5)], gait="scurry")   # explicit lanes / gait (fire drill)

Times are scene-local seconds. Extras are named x0, x1 ... (never collide with story actors). They start spread
along the lane so some are in frame on the first frame, walk at their own pace, and keep walking past the end of
the segment (lanes are long). Main actors stay inside info["stage"]; lanes sit outside the acting line.
"""
import random

import setinfo
import walk as W
import act as A
import sit as SI

EXTRAS = ["ben", "zoe", "theo", "nora", "kai", "lily", "milo", "ivy", "dex", "teacher", "principal", "mayor", "jax"]
_count = {}


def _name(S):
    k = _count.get(id(S), 0)
    _count[id(S)] = k + 1
    return "x%d" % k


def _pick(rng, avatars, avoid):
    pool = [a for a in (avatars or EXTRAS) if a not in avoid] or EXTRAS
    return rng.choice(pool)


def walkers(S, t0, t1, n=6, seed=1, lanes=None, avatars=None, gait="walk", avoid=("red", "mia"), speed=4.6,
            keep_out=None):
    """n extras on the lanes. keep_out=(x0, y0, x1, y1): never start inside this box (e.g. the hero's mark)."""
    info = setinfo.get(S.set)
    lanes = lanes or info["lanes"]
    if not lanes:
        return []
    rng = random.Random(seed)
    out = []
    dur = t1 - t0
    used = {}                                  # claude-bot: lane -> start points taken (no two walkers overlap)
    for i in range(n):
        li = i % len(lanes)
        x0, y0, x1, y1 = lanes[li]
        front = (y0 + y1) / 2 > 0.5            # lane between the actors and the default camera
        if li % 2:                             # claude-bot: one direction per lane (no one walks through anyone)
            x0, y0, x1, y1 = x1, y1, x0, y0
        ok = False
        for _ in range(60):
            u = rng.uniform(0.15, 0.85)
            sx, sy = x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
            if keep_out and keep_out[0] <= sx <= keep_out[2] and keep_out[1] <= sy <= keep_out[3]:
                continue
            if front and abs(sx) < 11.0:
                continue
            if any(abs(sx - q) < 3.5 for q in used.get(li, [])):
                continue
            ok = True
            break
        if not ok:
            continue
        used.setdefault(li, []).append(sx)
        if front and (x1 - x0) * sx < 0:       # front-lane extras always walk AWAY from the action
            x0, y0, x1, y1 = x1, y1, x0, y0
        yaw = W._heading(sx, sy, x1, y1) if hasattr(W, "_heading") else 0.0
        a = S.actor(_name(S), avatar=_pick(rng, avatars, avoid), x=sx, y=sy, yaw=yaw)
        # walk far enough to stay moving through the whole segment
        L = max(8.0, speed * (dur + 1.0))     # claude-bot: same pace for all, so nobody catches up with anyone
        dx, dy = x1 - sx, y1 - sy
        d = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        ex, ey = sx + dx / d * L, sy + dy / d * L
        W.walk(a, t0, ex, ey, scene=S, gait=gait, stop_at_end=False)
        if rng.random() < 0.5:
            a.face(t0, rng.choice(("happy", "neutral", "smug", "blank")))
        a.extra = True
        out.append(a)
    return out


def groups(S, t0, t1, n=3, seed=2, spots=None, avatars=None, avoid=("red", "mia")):
    """Idle extras standing at spots, breathing, looking around, now and then a gesture."""
    info = setinfo.get(S.set)
    spots = list(spots or info["spots"])
    rng = random.Random(seed)
    rng.shuffle(spots)
    out = []
    for i, (x, y, yaw) in enumerate(spots[:n]):
        for (lx0, ly0, lx1, ly1) in info.get("lanes", []):     # claude-bot: stand clear of the walkers' lanes
            if abs(ly0 - ly1) < 0.01 and abs(y - ly0) < 2.6:
                y = ly0 + (2.6 if y >= ly0 else -2.6)
        for (qx, qy) in [(o.value("root.x", t0), o.value("root.y", t0)) for o in out]:
            if abs(qx - x) < 3.8 and abs(qy - y) < 2.0:                 # claude-bot: arms never touch
                x = qx + (3.8 if x >= qx else -3.8)
        a = S.actor(_name(S), avatar=_pick(rng, avatars, avoid), x=x, y=y, yaw=yaw)
        SI.hold(a, t0, t1, kind="alive")
        tt = t0 + rng.uniform(0.2, 0.8)
        while tt < t1 - 0.6:
            r = rng.random()
            if r < 0.35:
                A.look(a, tt, turn=rng.uniform(-40, 40), nod=rng.uniform(-6, 8))
            elif r < 0.55:
                A.nod(a, tt)
            elif r < 0.7:
                A.pose(a, tt, rng.choice(("shrug", "hips", "arms_crossed")))
            tt += rng.uniform(0.9, 1.8)
        a.face(t0, rng.choice(("happy", "neutral", "joy", "smug")))
        a.extra = True
        out.append(a)
    return out
