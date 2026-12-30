"""CrowPanel 1.46" stand v3: 45 deg, curved shell. Display + v5 sleeve screw onto a flat seat disc, disc drops into
the shell from the front, bottom plate closes it and carries a zip-tie anchor for the USB cable. mm, manifold3d.
Display frame: z=0 is the display's back face, display is z<0, +y = top. Desk frame: X right, Y away from user, Z up."""
import sys, numpy as np, trimesh
from math import *
from manifold3d import Manifold, Mesh, CrossSection, OpType
TILT, FRONT = 45.0, 12.0
RO, WALL = 33.25, 2.8                      # ring radius, shell wall
HW, YF, YR = 41.0, -28.5, 47.0             # footprint: half width, front, rear
PLATE = 3.2                                # bottom plate thickness = shell's lower edge height
SEAT_T, SEAT = 5.5, 2.6                    # disc thickness, thickness at the display screws
LEDGE, LEDGE_R = 3.2, 24.5                 # shell ledge the disc sits on: thickness, bore (1.3 of wall inside the screw holes)
HOLES = [(-16.16, -20.39), (14.16, -13.11), (-15.62, 20.74)]
DISC_SCREWS = [(27.5 * cos(radians(a)), 27.5 * sin(radians(a))) for a in (190, 270, 350)]
BOSS = [(-33.5, -3), (33.5, -3), (-14, 38.5), (14, 38.5)]
FEET = [(-15, -21), (15, -21), (-25, 33), (25, 33)]
CABLE_W, CABLE_H, TIE_Y = 10.0, 8.0, 31.0  # cable opening above the plate; zip-tie position
TRAY, TRAY_H = [(60.4, 14.2, 0, 5.4), (20.6, 14.2, 17.6, 19.4), (20.6, 14.2, -17.6, 19.4)], 4.0   # weight pockets: w, d, x, y; rim height
s, c = sin(radians(TILT)), cos(radians(TILT)); H0 = FRONT + RO * s
M = np.array([[-1, 0, 0, 0], [0, c, s, 0], [0, s, -c, H0]])          # display frame -> desk frame
AX = np.array([0, s, -c])

def cyl(r, z0, z1, x=0, y=0, r2=None): return Manifold.cylinder(z1 - z0, r, r if r2 is None else r2, 128 if r > 10 else 40).translate([x, y, z0])
def box(w, d, h, x=0, y=0, z=0): return Manifold.cube([w, d, h]).translate([x - w / 2, y - d / 2, z])
def rev(p): return Manifold.revolve(CrossSection([p]), 160)
def D(m): return m.transform(M)

def surface(n=360, k=90):
    a = np.linspace(0, 2 * pi, n, endpoint=False)[:, None]; q = np.linspace(0, 1, k + 1)[None, :, None]
    r0 = np.concatenate([RO * np.cos(a), RO * np.sin(a), np.full_like(a, 3)], 1) @ M[:, :3].T + M[:, 3]
    p1 = np.concatenate([-HW * np.cos(a), (YF + YR) / 2 + (YR - YF) / 2 * np.sin(a), 0 * a], 1)
    L = np.linalg.norm(p1 - r0, axis=1, keepdims=True); m0 = AX * L * .75; m1 = np.array([0, 0, -1]) * L * .55 + (p1 - r0) * .45
    r0, p1, m0, m1 = (v[:, None, :] for v in (r0, p1, m0, m1))
    return r0 * (2*q**3 - 3*q*q + 1) + m0 * (q**3 - 2*q*q + q) + p1 * (3*q*q - 2*q**3) + m1 * (q**3 - q*q)
def solid(P):
    n, k = P.shape[:2]; i = np.arange(n)[:, None]; j = np.arange(k - 1)[None]; g = lambda a, b: (a % n) * k + b
    A, B, C, E = (np.broadcast_to(x, (n, k - 1)).ravel() for x in (g(i, j), g(i, j + 1), g(i + 1, j + 1), g(i + 1, j)))
    V = np.concatenate([P.reshape(-1, 3), P[:, 0].mean(0)[None], P[:, -1].mean(0)[None]]); i = i.ravel()
    F = np.concatenate([np.c_[A, B, C], np.c_[A, C, E], np.c_[np.full(n, n * k), g(i, 0), g(i + 1, 0)], np.c_[np.full(n, n * k + 1), g(i + 1, k - 1), g(i, k - 1)]])
    t = trimesh.Trimesh(V, F, process=False)
    if t.volume < 0: F = F[:, ::-1]
    m = Manifold(Mesh(V.astype(np.float32), F.astype(np.uint32))); assert m.status().name == "NoError", m.status(); return m
def offset(P, d):
    du = np.roll(P, -1, 0) - np.roll(P, 1, 0); dv = np.gradient(P, axis=1); n = np.cross(du, dv); n /= np.linalg.norm(n, axis=2, keepdims=True)
    mid = P.mean((0, 1)); n *= np.sign(((P - mid) * n).sum()); return P - n * d
P = surface(); OUTER = solid(P)
def inner(d=WALL):
    Q = offset(P, d); Q = np.concatenate([Q, Q[:, -1:] - [0, 0, 6]], 1); return solid(Q)
def above(z): return box(300, 300, 200, z=z)

def shell():
    cav = inner() ^ D(cyl(60, SEAT_T + .1 + LEDGE, 200))                    # hollow behind the ledge
    p = OUTER - cav
    for x, y in BOSS: p += cyl(3.8, PLATE, PLATE + 9, x, y) ^ OUTER
    p -= D(cyl(30.45, -1, SEAT_T + .1) + cyl(LEDGE_R, 0, 20) + cyl(31.7, -1, 3, r2=31.7))
    p ^= above(PLATE)
    for x, y in DISC_SCREWS: p -= D(cyl(1.7, 0, 20, x, y))
    for x, y in BOSS: p -= cyl(1.35, 0, PLATE + 7.6, x, y)
    o = CrossSection([[(-CABLE_W / 2, -5), (CABLE_W / 2, -5), (CABLE_W / 2, CABLE_H - 3), (CABLE_W / 2 - 3, CABLE_H), (3 - CABLE_W / 2, CABLE_H), (-CABLE_W / 2, CABLE_H - 3)]])
    return p - o.extrude(30).rotate([90, 0, 0]).translate([0, YR + 8, PLATE])

def disc():
    p = rev([(0, 0), (31.5, 0), (31.5, 1.7), (30.2, 3), (30.2, SEAT_T), (0, SEAT_T)]) - cyl(24.8, -1, 9)
    pts = [(k * x, k * y) for x, y in HOLES for k in (1, -1)]               # display either way up; 90 deg turns crowded the holes
    lobes = Manifold()
    for x, y in pts: lobes += cyl(4.2, 0, SEAT, x, y) + box(8.4, 12, SEAT, y=6).rotate([0, 0, degrees(atan2(y, x)) - 90]).translate([x, y, 0])
    p += lobes ^ cyl(30, 0, SEAT)
    for i in range(8): p += (box(.9, .9, 1.4, x=31.4).rotate([0, 0, 22.5 + 45 * i]) ^ cyl(31.85, .3, 1.7, r2=31.85))   # grip ribs for the ring
    for x, y in pts:                                                        # head pocket opens inward, so no thin walls
        p -= cyl(1.25, -1, 9, x, y) + cyl(2.6, SEAT, 9, x, y) + box(5.2, 12, 9, y=-6, z=SEAT).rotate([0, 0, degrees(atan2(y, x)) - 90]).translate([x, y, 0])
    for x, y in DISC_SCREWS: p -= cyl(1.35, .6, 9, x, y)                    # blind, M3 self-tapping
    return p

def plate():
    p = OUTER - above(PLATE - .1)
    for x, y in BOSS:                                                       # M3 pan head pocket faces the bed: its roof closes in two bridged
        r = cyl(3.3, -1, 9, x, y)                                           # layers (slot, then square), so no hole loop prints in mid-air
        p -= cyl(1.7, -1, 9, x, y) + cyl(3.3, -1, 1.8, x, y) + (r ^ box(3.4, 9, 2, x, y, 0)) + (r ^ box(3.4, 3.4, 2.2, x, y, 0))
    for x, y in FEET: p -= cyl(4.2, -1, 1.0, x, y)
    for x in (-5, 5): p -= box(2.4, 4.4, 20, x, TIE_Y, -1)                  # zip-tie slots, tie recessed underneath
    return p - box(12.4, 4.4, 2.6, 0, TIE_Y, -1) + tray()

def tray():
    """Low rim for stick-on 1/4 oz wheel weights (about 19 x 13 x 4): three in front, one behind on each side, stacked up to 4 high."""
    def u(g): return sum((box(w + 2 * g, d + 2 * g, TRAY_H, x, y, PLATE - .1) for w, d, x, y in TRAY[1:]), box(TRAY[0][0] + 2 * g, TRAY[0][1] + 2 * g, TRAY_H, TRAY[0][2], TRAY[0][3], PLATE - .1))
    r = (u(1.6) - u(0)) ^ inner(WALL + .6)
    for x, y in BOSS: r -= cyl(4.6, 0, 20, x, y)
    return Manifold.batch_boolean([m for m in r.decompose() if m.volume() > 15], OpType.Add)

PARTS = {"1-shell": shell, "2-seat-disc": disc, "3-bottom-plate": plate}
def tm(m):
    g = m.to_mesh(); return trimesh.Trimesh(g.vert_properties[:, :3], g.tri_verts, process=False)
if __name__ == "__main__":
    for n, f in PARTS.items():
        m = f(); print(n, "bodies", len(m.decompose()), "cm3 %.1f" % (m.volume() / 1000), end=" ")
        t = tm(m); t.apply_translation([0, 0, -t.bounds[0][2]]); t.export(n + ".stl"); print("size", t.extents.round(1), flush=True)
