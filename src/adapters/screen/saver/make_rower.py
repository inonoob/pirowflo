"""Draws rower.png, the turning water rower of the screensaver (one row of pictures, top to bottom).

Only needed to change the picture: python3 make_rower.py (with numpy and Pillow, not on the Pi).
The rower is a small 3D model in the proportions of the side view. Every picture is a line drawing
in black and white; lines behind other parts are left out. While it turns once, someone rows: the
seat and the handle move and the water goes round.
"""

import math
import os

import numpy as np
from PIL import Image

W, H = 128, 54
FRAMES = 192            # one turn; the screen shows 8 a second
STROKE = 24             # pictures per stroke
FINE = 4                # the depth picture has this many points per pixel, in both directions
FAR = 3200.0            # distance of the eye
# (turn, height of the eye) in degrees on the way round. It turns slowly at three views: from the side,
# from the front corner, and from above on the other side.
PATH = ((0, 3), (90, 8), (150, 24), (205, 38), (270, 12), (330, 14), (360, 3))
SLOW = (0, 150, 205, 360)


def box(x0, x1, y0, y1, z0, z1):
    return prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1)


def prism(outline, z0, z1):
    """A side view outline (anticlockwise), pulled out from z0 to z1."""
    n = len(outline)
    pts = [(x, y, z1) for x, y in outline] + [(x, y, z0) for x, y in outline]
    faces = [list(range(n)), list(range(2 * n - 1, n - 1, -1))]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    return np.array(pts, float), faces


def bar(x0, y0, x1, y1, thick, z0, z1):
    """A slanted beam from one point to the other."""
    d = math.hypot(x1 - x0, y1 - y0)
    nx, ny = -(y1 - y0) / d * thick / 2, (x1 - x0) / d * thick / 2
    return prism([(x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny)], z0, z1)


TANK_X, TANK_Y = 210, (10, 88)
TANK_RINGS = ((96, 10), (118, 30), (120, 60), (104, 88))      # radius, height


def tank():
    n = 28
    pts = [(TANK_X + r * math.cos(2 * math.pi * i / n), y, -r * math.sin(2 * math.pi * i / n))
           for r, y in TANK_RINGS for i in range(n)]
    k = len(TANK_RINGS)
    faces = [[j * n + i, j * n + (i + 1) % n, (j + 1) * n + (i + 1) % n, (j + 1) * n + i]
             for j in range(k - 1) for i in range(n)]
    faces += [[(k - 1) * n + i for i in range(n)], [i for i in range(n - 1, -1, -1)]]
    return np.array(pts, float), faces


def parts(pull):
    """All parts; pull: 0 = at the front, 1 = at the end of the stroke."""
    seat = 470 + 330 * pull
    handle = 330 + 370 * pull
    grip = 135 + 45 * pull
    solid = [
        box(22, 955, -48, 8, 44, 62), box(22, 955, -48, 8, -62, -44),       # the rails
        box(925, 943, -44, 4, -44, 44),
        box(36, 82, 8, 165, -50, 50),                                      # the front post
        box(82, 290, 136, 152, -50, 50), box(82, 330, 90, 104, -50, 50),   # top and middle deck
        bar(290, 148, 408, 8, 24, 34, 50), bar(290, 148, 408, 8, 24, -50, -34),
        bar(338, 100, 430, 14, 10, 4, 32), bar(338, 100, 430, 14, 10, -32, -4),      # the feet
        box(seat - 54, seat + 54, 8, 58, -34, 34), box(seat - 58, seat + 58, 58, 82, -48, 48),
        bar(44, 172, 206, 316, 14, -24, 24),                              # the arm with the screen
        box(208, 226, 296, 336, -30, 30),
        box(handle - 7, handle + 7, grip - 7, grip + 7, -72, 72),
    ]
    return solid, ((82, 160, 0), (handle, grip, 0))


def camera(turn, height):
    a, e = math.radians(turn), math.radians(height)
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rx = np.array([[1, 0, 0], [0, math.cos(e), -math.sin(e)], [0, math.sin(e), math.cos(e)]])
    return rx @ ry


def look(points, m):
    """x, y as seen (y up) and the depth (bigger = nearer), with a little perspective."""
    p = (np.asarray(points, float) - (488, 130, 0)) @ m.T
    f = FAR / (FAR - p[:, 2])
    return np.column_stack((p[:, 0] * f, p[:, 1] * f, p[:, 2] * f))


def fill(depth, poly):
    """Puts a flat convex polygon into the depth picture."""
    x0, y0 = np.floor(poly[:, :2].min(0)).astype(int)
    x1, y1 = np.ceil(poly[:, :2].max(0)).astype(int) + 1
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, depth.shape[1]), min(y1, depth.shape[0])
    if x0 >= x1 or y0 >= y1:
        return
    gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
    q = np.roll(poly, -1, 0)
    cross = [(b[0] - a[0]) * (gy - a[1]) - (b[1] - a[1]) * (gx - a[0]) for a, b in zip(poly, q)]
    inside = np.all([c >= 0 for c in cross], 0) | np.all([c <= 0 for c in cross], 0)
    c = poly.mean(0)
    n = np.linalg.svd(poly - c)[2][2]
    if not inside.any() or abs(n[2]) < 1e-6:
        return
    z = c[2] - (n[0] * (gx - c[0]) + n[1] * (gy - c[1])) / n[2]
    part = depth[y0:y1, x0:x1]
    part[inside] = np.maximum(part[inside], z[inside])


def area(poly):
    x, y = poly[:, 0], poly[:, 1]
    return float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum() / 2)


def edges(pts, faces, seen):
    """The lines of a part: its sharp edges and its outline."""
    of = {}
    for i, f in enumerate(faces):
        for a, b in zip(f, f[1:] + f[:1]):
            of.setdefault((min(a, b), max(a, b)), []).append(i)
    normal = []
    for f in faces:
        v = np.cross(pts[f[1]] - pts[f[0]], pts[f[2]] - pts[f[1]])
        normal.append(v / np.linalg.norm(v))
    front = [area(seen[f]) > 0 for f in faces]
    for (a, b), (i, j) in of.items():
        if (front[i] or front[j]) and (front[i] != front[j] or normal[i] @ normal[j] < 0.75):
            yield seen[a], seen[b]


def line(img, depth, a, b, near):
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / FINE * 2) + 2
    for k in range(n):
        p = a + (b - a) * k / (n - 1)
        x, y = int(p[0] // FINE), int(p[1] // FINE)
        if 0 <= x < W and 0 <= y < H:
            # seen if it is in front of what is around it, at one of the points next to it
            cx, cy = int(p[0]), int(p[1])
            area_ = depth[max(cy - 1, 0):cy + 2, max(cx - 1, 0):cx + 2]
            if area_.size and p[2] >= area_.min() - near:
                img[y, x] = 1


def way():
    """Turn and height of the eye for every picture."""
    turn = np.arange(0, 360, 0.1)
    wait = 0.5 + 0.5 * np.cos(np.radians(turn)) ** 2       # quicker where it is seen end-on
    wait += sum(1.6 * np.exp(-((turn - v) / 14) ** 2) for v in SLOW)
    turns = np.interp(np.arange(FRAMES) / FRAMES, np.cumsum(wait) / wait.sum(), turn, left=0)
    out = []
    for t in turns:
        (t0, h0), (t1, h1) = next((a, b) for a, b in zip(PATH, PATH[1:]) if a[0] <= t < b[0])
        out.append((t, h0 + (h1 - h0) * (0.5 - 0.5 * math.cos(math.pi * (t - t0) / (t1 - t0)))))
    return out


def pulled(step):
    """How far the stroke is: the pull takes a third, the way back two thirds."""
    s = step / STROKE
    s = s * 3 / 2 if s < 1 / 3 else 0.5 + (s - 1 / 3) * 3 / 4
    return 0.5 - 0.5 * math.cos(2 * math.pi * s)


def size(m):
    """The scale at which the whole rower fits, wherever the seat and the handle are."""
    pts = np.vstack([look(p, m) for pull in (0, 1) for p, _ in parts(pull)[0] + [tank()]])
    lo, hi = pts.min(0), pts.max(0)
    return min((W - 3) / (hi[0] - lo[0]), (H - 2) / (hi[1] - lo[1])), (lo + hi) / 2


def picture(k, eye):
    m = camera(*eye)
    scale, middle = size(m)

    def place(points):
        p = look(points, m)
        return np.column_stack(((p[:, 0] - middle[0]) * scale * FINE + W * FINE / 2,
                                H * FINE / 2 - (p[:, 1] - middle[1]) * scale * FINE, p[:, 2] * scale * FINE))

    solid, strap = parts(pulled(k % STROKE))
    solid = solid + [tank()]
    depth = np.full((H * FINE, W * FINE), -1e9)
    seen = [place(p) for p, _ in solid]
    # y goes down in the picture: turn the faces round, so that area() > 0 is the front
    faces = [[f[::-1] for f in fs] for _, fs in solid]
    for s, fs in zip(seen, faces):
        for f in fs:
            if area(s[f]) > 0:
                fill(depth, s[f])
    img = np.zeros((H, W), np.uint8)
    for (p, _), s, fs in zip(solid, seen, faces):
        for a, b in edges(p, fs, s):
            line(img, depth, a, b, 1.5)
    a, b = place(strap)
    line(img, depth, a, b, 1.5)
    # the water: dots on the tank that go round with it
    turn = 2 * math.pi * k / FRAMES * 3
    dots = [(TANK_X + 119 * math.cos(t), y, 119 * math.sin(t)) for j, y in enumerate((24, 40, 56))
            for t in (turn + 2 * math.pi * (i + j / 3) / 15 for i in range(15))]
    for p in place(dots):
        line(img, depth, p, p, 4)
    return img


def main():
    strip = np.vstack([picture(k, eye) for k, eye in enumerate(way())])
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rower.png")
    Image.fromarray(strip * 255).convert("1", dither=Image.Dither.NONE).save(out, optimize=True)


if __name__ == "__main__":
    main()
