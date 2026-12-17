"""Using the set (2026-11-19, OLD_VIDEO_ISSUES #3, #8, #9, #24): lie / sleep, eat, ride a bike, sit on a swing, hand
something over, and the always-on micro-motion that keeps busy characters from freezing between actions.

    alive_layer(a, t0, t1)                       additive drift (no pins), safe on top of any action
    lie(a, t, x, y, z=0, yaw=0, dur=0.45)         lie on the back (bed: z = mattress top); sleep = lie + face "sleep"
    eat(a, t0, t1, every=0.55)                    bring the right hand to the mouth again and again
    ride(scene, a, t0, t1, x1, y1)                pedal a bike from where he stands to (x1, y1); the bike prop follows
    give(giver, taker, t, item)                   arm out, the item jumps hands, both arms come back
"""
import math

import anim

F = anim.F30


def alive_layer(a, t0, t1, deg=1.6):
    """Small incommensurate drift on torso, head and arms, faded in/out over 0.2 s. Purely additive (no hold
    keys), so it can run under walks, poses and holds: nobody is ever a statue."""
    seed = sum(ord(c) for c in a.name)
    ph = [((seed * (i + 3) * 2654435761) % 1000) / 1000.0 * 2 * math.pi for i in range(8)]
    Ts = (47 * F, 71 * F, 89 * F)

    def n(i, t):
        return 0.6 * math.sin(2 * math.pi * t / Ts[i % 3] + ph[i]) + \
            0.4 * math.sin(2 * math.pi * t / Ts[(i + 1) % 3] + ph[(i + 4) % 8])

    def env(t):
        if t < t0 or t > t1:
            return 0.0
        return min(1.0, (t - t0) / 0.2, (t1 - t) / 0.2)

    @a.layer
    def _live(actor, t):
        e = env(t)
        if e <= 0:
            return {}
        return {"torso.roll": deg * n(0, t) * e, "head.tilt": deg * n(1, t) * e,
                "head.nod": deg * 0.8 * n(2, t) * e, "head.turn": deg * 1.4 * n(3, t) * e,
                "larm.swing": deg * n(4, t) * e, "rarm.swing": deg * n(5, t) * e}
    return t1


def lie(a, t, x, y, z=0.0, yaw=0.0, dur=0.45, face=None):
    """Lie flat on the back at (x, y) on a surface z high (floor 0, mattress top ~2.5), head toward `yaw`
    (yaw 0 = head at -y). Arms rest at the sides, a slight head lift so the face reads from a high camera."""
    if face:
        a.face(t, face)
    a.move(t, dur, {"root.x": x, "root.y": y, "root.z": z, "root.yaw": yaw, "torso.pitch": -90.0,
                    "torso.roll": 0.0, "torso.twist": 0.0, "head.nod": -12.0, "head.turn": 0.0, "head.tilt": 0.0,
                    "larm.swing": 0.0, "rarm.swing": 0.0, "larm.raise": 6.0, "rarm.raise": 6.0,
                    "lleg.swing": 0.0, "rleg.swing": 0.0, "lleg.raise": 2.0, "rleg.raise": 2.0}, ease="smooth")
    return t + dur


def hold_ropes(a, t):
    """On a swing: both hands up on the chains beside the head."""
    a.move(t, 0.25, {"larm.swing": 165.0, "rarm.swing": 165.0, "larm.raise": 6.0, "rarm.raise": 6.0}, ease="smooth")
    return t + 0.25


def sleep_layer(a, t0, t1):
    """Breathing while asleep: the chest rises and falls (torso pitch +-1.5 deg, 2.6 s)."""
    @a.layer
    def _breathe(actor, t):
        if t < t0 or t > t1:
            return {}
        return {"head.nod": 1.5 * math.sin(2 * math.pi * (t - t0) / 2.6)}
    return t1


def eat(a, t0, t1, every=0.55):
    """Hand to mouth and back, repeated (pair with a held cookie / pizza_slice / tray)."""
    t = t0
    up = {"rarm.swing": 142.0, "rarm.raise": -18.0, "rarm.twist": 25.0, "head.nod": -6.0}
    down = {"rarm.swing": 70.0, "rarm.raise": -6.0, "rarm.twist": 0.0, "head.nod": 2.0}
    while t + every <= t1:
        a.move(t, every * 0.4, up, ease="smooth")
        a.move(t + every * 0.55, every * 0.4, down, ease="smooth")
        t += every
    return t


def ride(scene, a, t0, t1, x1, y1, bike_color=None):
    """Pedal a bike from the actor's spot to (x1, y1) between t0 and t1. The rider sits up on the seat (root
    raised, legs pedalling, hands on the bars); a library bike prop follows the same path underneath."""
    x0, y0 = a.value("root.x", t0), a.value("root.y", t0)
    yaw = math.degrees(math.atan2(-(x1 - x0), (y1 - y0)))
    a.move(t0, 0.2, {"root.yaw": yaw, "root.ground": 0.0, "root.z": 1.25, "torso.pitch": 18.0,
                     "larm.swing": 62.0, "rarm.swing": 62.0, "larm.raise": 8.0, "rarm.raise": 8.0}, ease="smooth")
    a.move(t0 + 0.2, t1 - t0 - 0.2, {"root.x": x1, "root.y": y1}, ease="linear")

    @a.layer
    def _pedal(actor, t):
        if t < t0 or t > t1:
            return {}
        ph = 2 * math.pi * (t - t0) / 0.6
        return {"lleg.swing": 45 + 30 * math.sin(ph), "rleg.swing": 45 + 30 * math.sin(ph + math.pi)}
    keys = []
    n = 12
    for i in range(n + 1):
        tt = t0 + (t1 - t0) * i / n
        u = max(0.0, (tt - t0 - 0.2) / max(1e-6, t1 - t0 - 0.2))
        keys.append((tt, x0 + (x1 - x0) * u, y0 + (y1 - y0) * u, yaw, 0.0))
    scene.props.append(dict(kind="lib", prop="bike", name="bike", pos=(x0, y0, 0.0), yaw=yaw, size=(0.7, 4.6, 3.0),
                            path=keys))
    return t1


def give(giver, taker, t, item, hold_from=None, hold_to=None):
    """Hand-over at t: the giver's arm reaches out holding `item`, it jumps to the taker's reaching hand, both arms
    come back down 0.6 s later. Uses the hand-prop system (actor.held)."""
    for a in (giver, taker):
        if not hasattr(a, "held"):
            a.held = []
    giver.held.append([item, round(hold_from if hold_from is not None else t - 0.6, 3), round(t, 3)])
    taker.held.append([item, round(t, 3), round(hold_to if hold_to is not None else t + 2.0, 3)])
    gx, gy = giver.value("root.x", t), giver.value("root.y", t)
    tx, ty = taker.value("root.x", t), taker.value("root.y", t)
    face_g = math.degrees(math.atan2(-(tx - gx), (ty - gy)))
    # claude-bot: turn only halfway to each other ("cheat out", like stage actors) so the camera in front still
    # sees both faces; a full turn showed the taker's back (BACK on the climax beat)
    def half(a):
        a = (a + 180.0) % 360.0 - 180.0
        return 0.5 * a
    giver.move(t - 0.7, 0.25, {"root.yaw": half(face_g)}, ease="smooth")          # turn to each other first
    taker.move(t - 0.6, 0.25, {"root.yaw": half(face_g + 180.0)}, ease="smooth")
    reach = {"rarm.swing": 88.0, "rarm.raise": -6.0}
    giver.move(t - 0.4, 0.3, reach, ease="smooth")
    taker.move(t - 0.2, 0.25, reach, ease="smooth")
    giver.move(t + 0.3, 0.35, {"rarm.swing": 0.0, "rarm.raise": 0.0}, ease="smooth")
    return t + 0.65
