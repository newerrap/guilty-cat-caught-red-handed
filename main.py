#!/usr/bin/env python3
"""
Guilty Cat vs Knocked-Over Coffee Mug - make.fun bounty entry
Pure standard library PNG renderer: software rasterizer at 2x supersample,
box-downscale to 1024x1024, manual PNG encode via zlib+struct.
"""
import os
import stat
import struct
import zlib

# ----------------------------------------------------------------------
# Canvas setup
# ----------------------------------------------------------------------
SS = 2                 # supersample factor
W, H = 1024, 1024
BW, BH = W * SS, H * SS  # big framebuffer 2048x2048

# framebuffer as flat bytearray RGB
fb = bytearray(BW * BH * 3)

def set_px(x, y, color):
    if 0 <= x < BW and 0 <= y < BH:
        i = (y * BW + x) * 3
        fb[i] = color[0]
        fb[i+1] = color[1]
        fb[i+2] = color[2]

def get_px(x, y):
    i = (y * BW + x) * 3
    return (fb[i], fb[i+1], fb[i+2])

# ----------------------------------------------------------------------
# Primitives
# ----------------------------------------------------------------------

def fill_rect(x0, y0, x1, y1, color):
    x0i, x1i = int(min(x0, x1)), int(max(x0, x1))
    y0i, y1i = int(min(y0, y1)), int(max(y0, y1))
    x0i = max(0, x0i); y0i = max(0, y0i)
    x1i = min(BW - 1, x1i); y1i = min(BH - 1, y1i)
    for y in range(y0i, y1i + 1):
        row = y * BW
        for x in range(x0i, x1i + 1):
            i = (row + x) * 3
            fb[i] = color[0]; fb[i+1] = color[1]; fb[i+2] = color[2]

def fill_ellipse(cx, cy, rx, ry, color):
    if rx <= 0 or ry <= 0:
        return
    x0 = max(0, int(cx - rx) - 1)
    x1 = min(BW - 1, int(cx + rx) + 1)
    y0 = max(0, int(cy - ry) - 1)
    y1 = min(BH - 1, int(cy + ry) + 1)
    rx2 = rx * rx
    ry2 = ry * ry
    for y in range(y0, y1 + 1):
        dy = y - cy
        val = 1.0 - (dy * dy) / ry2
        if val < 0:
            continue
        dx = rx * (val ** 0.5)
        xa = max(0, int(cx - dx))
        xb = min(BW - 1, int(cx + dx))
        if xa > xb:
            continue
        row = y * BW
        i0 = (row + xa) * 3
        seg = bytes(color) * (xb - xa + 1)
        fb[i0:i0 + len(seg)] = seg

def fill_circle(cx, cy, r, color):
    fill_ellipse(cx, cy, r, r, color)

def _edge_fn(x, y, x0, y0, x1, y1):
    return (x - x0) * (y1 - y0) - (y - y0) * (x1 - x0)

def fill_polygon(points, color):
    """Scanline polygon fill (even-odd / nonzero via simple scan)."""
    if len(points) < 3:
        return
    ys = [p[1] for p in points]
    y0 = max(0, int(min(ys)))
    y1 = min(BH - 1, int(max(ys)))
    n = len(points)
    for y in range(y0, y1 + 1):
        yf = y + 0.5
        xs = []
        for i in range(n):
            ax, ay = points[i]
            bx, by = points[(i + 1) % n]
            if ay == by:
                continue
            if (yf >= ay and yf < by) or (yf >= by and yf < ay):
                t = (yf - ay) / (by - ay)
                xs.append(ax + t * (bx - ax))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            xa = max(0, int(round(xs[i])))
            xb = min(BW - 1, int(round(xs[i + 1])))
            if xa > xb:
                continue
            row = y * BW
            i0 = (row + xa) * 3
            seg = bytes(color) * (xb - xa + 1)
            fb[i0:i0 + len(seg)] = seg

def thick_line(x0, y0, x1, y1, width, color, rounded=True):
    """Draw a thick line as a rotated rectangle (+ optional round caps)."""
    dx = x1 - x0
    dy = y1 - y0
    length = (dx * dx + dy * dy) ** 0.5
    if length < 1e-6:
        if rounded:
            fill_circle(x0, y0, width / 2, color)
        return
    nx = -dy / length * (width / 2)
    ny = dx / length * (width / 2)
    poly = [
        (x0 + nx, y0 + ny),
        (x1 + nx, y1 + ny),
        (x1 - nx, y1 - ny),
        (x0 - nx, y0 - ny),
    ]
    fill_polygon(poly, color)
    if rounded:
        fill_circle(x0, y0, width / 2, color)
        fill_circle(x1, y1, width / 2, color)

def stroke_polygon(points, width, color):
    n = len(points)
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        thick_line(x0, y0, x1, y1, width, color, rounded=True)

def arc_ish(cx, cy, r, a0, a1, width, color, steps=24):
    """Approximate an arc stroke from angle a0 to a1 (radians) using thick line segments."""
    import math
    pts = []
    for i in range(steps + 1):
        t = a0 + (a1 - a0) * (i / steps)
        pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    for i in range(len(pts) - 1):
        thick_line(pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1], width, color, rounded=True)

# ----------------------------------------------------------------------
# Tiny bitmap font (5x7), scaled up, for caption text
# ----------------------------------------------------------------------
FONT = {
    'A': ["01110","10001","10001","11111","10001","10001","10001"],
    'B': ["11110","10001","10001","11110","10001","10001","11110"],
    'C': ["01111","10000","10000","10000","10000","10000","01111"],
    'D': ["11110","10001","10001","10001","10001","10001","11110"],
    'E': ["11111","10000","10000","11110","10000","10000","11111"],
    'F': ["11111","10000","10000","11110","10000","10000","10000"],
    'G': ["01111","10000","10000","10011","10001","10001","01111"],
    'H': ["10001","10001","10001","11111","10001","10001","10001"],
    'I': ["01110","00100","00100","00100","00100","00100","01110"],
    'K': ["10001","10010","10100","11000","10100","10010","10001"],
    'L': ["10000","10000","10000","10000","10000","10000","11111"],
    'M': ["10001","11011","10101","10101","10001","10001","10001"],
    'N': ["10001","11001","10101","10101","10011","10001","10001"],
    'O': ["01110","10001","10001","10001","10001","10001","01110"],
    'P': ["11110","10001","10001","11110","10000","10000","10000"],
    'R': ["11110","10001","10001","11110","10100","10010","10001"],
    'S': ["01111","10000","10000","01110","00001","00001","11110"],
    'T': ["11111","00100","00100","00100","00100","00100","00100"],
    'U': ["10001","10001","10001","10001","10001","10001","01110"],
    'W': ["10001","10001","10001","10101","10101","11011","10001"],
    'Y': ["10001","10001","01010","00100","00100","00100","00100"],
    '.': ["00000","00000","00000","00000","00000","01100","01100"],
    ' ': ["00000","00000","00000","00000","00000","00000","00000"],
}

def draw_text(x, y, text, scale, color, outline_color=None):
    """Draw text with 5x7 font, each cell scale x scale px. Optional outline."""
    cx = x
    for ch in text.upper():
        glyph = FONT.get(ch, FONT[' '])
        if outline_color:
            for oy in (-scale, 0, scale):
                for ox in (-scale, 0, scale):
                    if ox == 0 and oy == 0:
                        continue
                    _draw_glyph(cx + ox, y + oy, glyph, scale, outline_color)
        _draw_glyph(cx, y, glyph, scale, color)
        cx += 6 * scale
    return cx

def _draw_glyph(x, y, glyph, scale, color):
    for row_i, row in enumerate(glyph):
        for col_i, bit in enumerate(row):
            if bit == '1':
                fill_rect(x + col_i * scale, y + row_i * scale,
                          x + col_i * scale + scale - 1, y + row_i * scale + scale - 1, color)

def text_width(text, scale):
    return len(text) * 6 * scale - scale

# ----------------------------------------------------------------------
# Colours
# ----------------------------------------------------------------------
WALL = (238, 221, 195)
WALL_SHADE = (224, 204, 173)
FLOOR = (176, 124, 78)
FLOOR_DARK = (150, 102, 60)
PLANK_LINE = (128, 86, 48)
FRAME_DARK = (60, 40, 30)
FRAME_LIGHT = (90, 62, 40)
WINDOW_SKY = (167, 211, 226)
OUTLINE = (30, 22, 20)
CAT_ORANGE = (224, 141, 58)
CAT_ORANGE_DARK = (196, 113, 42)
CAT_CREAM = (250, 231, 196)
CAT_STRIPE = (178, 99, 40)
PINK = (247, 160, 165)
WHITE = (255, 255, 255)
EYE_WHITE = (255, 255, 255)
PUPIL_BLACK = (20, 15, 15)
MUG_WHITE = (250, 250, 248)
MUG_RED = (196, 48, 42)
COFFEE = (84, 52, 30)
COFFEE_LIGHT = (112, 70, 40)
STEAM = (225, 232, 232)
BLUSH = (233, 120, 120)
SWEAT = (140, 205, 230)
CAPTION_BAND = (25, 20, 18)
CAPTION_TEXT = (255, 221, 90)

# ----------------------------------------------------------------------
# Scene drawing
# ----------------------------------------------------------------------

def draw_background():
    fill_rect(0, 0, BW, BH, WALL)
    fill_rect(0, 0, BW, int(BH * 0.18), WALL_SHADE)
    # floor
    floor_y = int(BH * 0.66)
    fill_rect(0, floor_y, BW, BH, FLOOR)
    for i in range(6):
        yy = floor_y + i * (BH - floor_y) // 6
        fill_rect(0, yy, BW, yy + 4, PLANK_LINE)
    fill_rect(0, floor_y - 6, BW, floor_y + 6, FLOOR_DARK)
    # window / picture frame upper right
    fx0, fy0, fx1, fy1 = int(BW*0.62), int(BH*0.08), int(BW*0.92), int(BH*0.40)
    fill_rect(fx0-16, fy0-16, fx1+16, fy1+16, FRAME_DARK)
    fill_rect(fx0-8, fy0-8, fx1+8, fy1+8, FRAME_LIGHT)
    fill_rect(fx0, fy0, fx1, fy1, WINDOW_SKY)
    # window cross bars
    midx = (fx0+fx1)//2
    midy = (fy0+fy1)//2
    fill_rect(midx-6, fy0, midx+6, fy1, FRAME_LIGHT)
    fill_rect(fx0, midy-6, fx1, midy+6, FRAME_LIGHT)
    # simple cloud on window
    fill_ellipse(fx0 + int((fx1-fx0)*0.3), fy0 + int((fy1-fy0)*0.3), 70, 30, WHITE)
    fill_ellipse(fx0 + int((fx1-fx0)*0.65), fy0 + int((fy1-fy0)*0.35), 50, 24, WHITE)

def draw_cat(cx, cy, scale):
    """Draw the big orange tabby cat, sitting, guilty face, one paw raised.
    cx, cy approx chest centre. scale ~ body size factor."""
    s = scale

    # ---- tail, curled around to the right, behind body ----
    # Smooth curved tail: a curling path from the cat's hip, sweeping out
    # and looping back in front of the base, drawn as overlapping circles
    # (thick rounded strokes) with stripe marks along it, tapering at the tip.
    import math as _m
    tail_path = []
    n_tail = 22
    for i in range(n_tail + 1):
        t = i / n_tail
        # parametric curl: sweeps right/down then curls up and back left
        ang = -0.25 + t * (2.35)          # radians, sweeps around
        rad = (0.55 + 0.55 * t) * s        # grows outward as it curls
        px = cx + 0.70*s + rad * _m.cos(ang) * 0.62
        py = cy + 0.55*s + rad * _m.sin(ang) * 0.62 - 0.15*s
        tail_path.append((px, py))
    # outline pass: thick dark strokes beneath, tapering toward the tip
    for i in range(len(tail_path) - 1):
        t = i / (len(tail_path) - 1)
        width = (0.34 - 0.17 * t) * s
        thick_line(tail_path[i][0], tail_path[i][1], tail_path[i+1][0], tail_path[i+1][1], width, OUTLINE, rounded=True)
    # colour pass: slightly narrower orange strokes on top
    for i in range(len(tail_path) - 1):
        t = i / (len(tail_path) - 1)
        width = (0.26 - 0.14 * t) * s
        thick_line(tail_path[i][0], tail_path[i][1], tail_path[i+1][0], tail_path[i+1][1], width, CAT_ORANGE, rounded=True)
    # stripe marks along the tail, evenly spaced, perpendicular-ish bands
    for i in range(2, len(tail_path) - 2, 3):
        t = i / (len(tail_path) - 1)
        width = (0.26 - 0.14 * t) * s
        tx, ty = tail_path[i]
        fill_ellipse(tx, ty, width * 0.55, width * 0.30, CAT_STRIPE)
    # dark round tip
    tip_t = 1.0
    tip_w = (0.26 - 0.14*tip_t) * s
    fill_circle(tail_path[-1][0], tail_path[-1][1], tip_w*0.6, OUTLINE)

    # ---- body (sitting, rounded bottom-heavy blob) ----
    body_pts = [
        (cx - 0.78*s, cy + 0.95*s),
        (cx - 0.92*s, cy + 0.35*s),
        (cx - 0.80*s, cy - 0.35*s),
        (cx - 0.45*s, cy - 0.75*s),
        (cx + 0.0*s,  cy - 0.88*s),
        (cx + 0.45*s, cy - 0.75*s),
        (cx + 0.80*s, cy - 0.35*s),
        (cx + 0.92*s, cy + 0.35*s),
        (cx + 0.78*s, cy + 0.95*s),
    ]
    outline_body = [(x*1.0 + (x-cx)*0.05, (y + (y-cy)*0.03) if y > cy else y - 0.04*s) for x, y in body_pts]
    fill_polygon(outline_body, OUTLINE)
    fill_polygon(body_pts, CAT_ORANGE)
    # belly patch
    fill_ellipse(cx, cy + 0.25*s, 0.40*s, 0.55*s, CAT_CREAM)
    # body stripes
    for i, dx in enumerate([-0.55, -0.25, 0.25, 0.55]):
        fill_ellipse(cx + dx*s, cy - 0.45*s + abs(dx)*0.2*s, 0.08*s, 0.22*s, CAT_STRIPE)

    # ---- ears: flattened sideways/down (guilty) ----
    for side in (-1, 1):
        ex = cx + side*0.62*s
        ey = cy - 1.05*s
        ear_pts = [
            (ex - side*0.30*s, ey + 0.28*s),
            (ex - side*0.05*s, ey - 0.05*s),
            (ex + side*0.28*s, ey + 0.22*s),
        ]
        fill_polygon([(x-(x-ex)*-0.15, y-0.05*s) for x,y in ear_pts], OUTLINE)
        fill_polygon(ear_pts, CAT_ORANGE)
        inner = [(ex - side*0.18*s, ey+0.22*s), (ex - side*0.02*s, ey+0.02*s), (ex + side*0.16*s, ey+0.18*s)]
        fill_polygon(inner, PINK)

    # ---- head ----
    hx, hy = cx, cy - 1.05*s
    fill_ellipse(hx, hy, 0.62*s, 0.52*s, OUTLINE)
    fill_ellipse(hx, hy, 0.56*s, 0.46*s, CAT_ORANGE)
    # head stripes (top)
    for i, dx in enumerate([-0.32, -0.12, 0.12, 0.32]):
        fill_ellipse(hx + dx*s, hy - 0.38*s, 0.045*s, 0.14*s, CAT_STRIPE)
    # cheek fluff / muzzle cream patch
    fill_ellipse(hx, hy + 0.18*s, 0.42*s, 0.28*s, CAT_CREAM)

    # ---- guilty eyes: huge, wide, pupils darted to one side ----
    eye_dx = 0.25*s
    eye_y = hy - 0.06*s
    eye_rx, eye_ry = 0.225*s, 0.26*s
    for side in (-1, 1):
        ex = hx + side*eye_dx
        # eyebrow (raised, worried) - angled dark thick line above eye
        thick_line(ex - 0.16*s, eye_y - 0.33*s, ex + 0.18*s*side*0 + 0.16*s, eye_y - 0.42*s*(1 if side<0 else 1),
                    0.05*s, OUTLINE, rounded=True)
        fill_ellipse(ex, eye_y, eye_rx + 0.035*s, eye_ry + 0.035*s, OUTLINE)
        fill_ellipse(ex, eye_y, eye_rx, eye_ry, EYE_WHITE)
        # pupil darted hard to one side (both look same direction, away from mug which is to the right)
        pupil_off = -0.13*s  # shift left (away from mug on the right)
        fill_circle(ex + pupil_off, eye_y + 0.03*s, 0.085*s, PUPIL_BLACK)
        fill_circle(ex + pupil_off - 0.025*s, eye_y - 0.02*s, 0.024*s, WHITE)

    # worried raised eyebrows (separate clearer shapes)
    thick_line(hx - 0.42*s, hy - 0.40*s, hx - 0.14*s, hy - 0.50*s, 0.045*s, OUTLINE, rounded=True)
    thick_line(hx + 0.14*s, hy - 0.50*s, hx + 0.42*s, hy - 0.40*s, 0.045*s, OUTLINE, rounded=True)

    # ---- nose ----
    nose_pts = [(hx-0.05*s, hy+0.16*s), (hx+0.05*s, hy+0.16*s), (hx, hy+0.24*s)]
    fill_polygon(nose_pts, OUTLINE)
    fill_polygon([(hx-0.035*s, hy+0.17*s),(hx+0.035*s, hy+0.17*s),(hx, hy+0.22*s)], PINK)

    # ---- small tight wavy worried mouth ----
    mx, my = hx, hy + 0.28*s
    pts = []
    import math
    for i in range(9):
        t = i / 8
        xx = mx - 0.18*s + 0.36*s*t
        yy = my + 0.05*s*math.sin(t*math.pi*3)
        pts.append((xx, yy))
    for i in range(len(pts)-1):
        thick_line(pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1], 0.025*s, OUTLINE, rounded=True)

    # ---- whiskers drooping ----
    for side in (-1, 1):
        for i, wy in enumerate([0.14, 0.20, 0.26]):
            x0 = hx + side*0.30*s
            y0 = hy + wy*s
            x1 = hx + side*0.70*s
            y1 = y0 + 0.10*s
            thick_line(x0, y0, x1, y1, 0.012*s, OUTLINE, rounded=True)

    # ---- blush marks ----
    for side in (-1, 1):
        fill_ellipse(hx + side*0.44*s, hy + 0.14*s, 0.09*s, 0.05*s, BLUSH)

    # ---- sweat drop flying off head ----
    sweat_x, sweat_y = hx + 0.58*s, hy - 0.52*s
    fill_ellipse(sweat_x, sweat_y, 0.07*s, 0.10*s, OUTLINE)
    fill_ellipse(sweat_x, sweat_y, 0.05*s, 0.08*s, SWEAT)

    # ---- front paws down (one normal), one RAISED mid-air frozen ----
    # left paw (viewer's left) down on floor
    fill_ellipse(cx - 0.40*s, cy + 0.98*s, 0.18*s, 0.13*s, OUTLINE)
    fill_ellipse(cx - 0.40*s, cy + 0.96*s, 0.15*s, 0.10*s, CAT_CREAM)
    # right paw (viewer's right) raised mid-air, frozen
    paw_x, paw_y = cx + 0.55*s, cy + 0.15*s
    fill_ellipse(paw_x, paw_y, 0.16*s, 0.12*s, OUTLINE)
    fill_ellipse(paw_x, paw_y, 0.13*s, 0.09*s, CAT_CREAM)
    # leg connecting raised paw to body
    thick_line(cx + 0.45*s, cy + 0.55*s, paw_x, paw_y, 0.20*s, OUTLINE, rounded=True)
    thick_line(cx + 0.45*s, cy + 0.55*s, paw_x, paw_y, 0.15*s, CAT_ORANGE, rounded=True)

    # coffee drip falling from raised paw
    drip_x = paw_x + 0.02*s
    for i, dy in enumerate([0.18, 0.30, 0.42]):
        fill_circle(drip_x, paw_y + dy*s, 0.035*s - i*0.006*s, OUTLINE)
        fill_circle(drip_x, paw_y + dy*s, 0.025*s - i*0.005*s, COFFEE)

    return hx, hy  # return head centre for reference

def draw_mug_and_spill(mx, my, scale):
    s = scale
    # Flat pool on the floor, sized and placed by EXACT pixel target (not
    # scale-relative) so it stays a contained puddle under/around the mug
    # rather than a giant blob: ~380x110 in the FINAL 1024 image, i.e.
    # 760x220 here in the 2x supersampled framebuffer. Centred slightly
    # left of the mug, with its bottom edge safely above the caption band
    # and its top edge below the mug's vertical centre (my).
    # Fixed, EXACT pixel geometry (supersample = 2x final) so the pool stays
    # precisely contained: final target centre (795,790), final target bbox
    # x 580..1010, y 700..880. All offsets below are fixed pixels (not
    # scale-relative) so droplets cannot overshoot the budget.
    pud_cx = mx - 7          # slightly left of mug centre (mx ~= final 799)
    pud_cy = my + 65         # below mug's vertical centre (my ~= final 758)
    pud_rx = 330.0           # supersample half-width (-> 165 final, 330 final diameter)
    pud_ry = 110.0           # supersample half-height (-> 55 final, 110 final diameter)
    fill_ellipse(pud_cx, pud_cy, pud_rx + 10, pud_ry + 10, OUTLINE)
    fill_ellipse(pud_cx, pud_cy, pud_rx, pud_ry, COFFEE)
    # glossy highlight lobes, kept well inside the pool's own bounds
    fill_ellipse(pud_cx - pud_rx*0.35, pud_cy - pud_ry*0.25, pud_rx*0.40, pud_ry*0.40, COFFEE_LIGHT)
    fill_ellipse(pud_cx + pud_rx*0.38, pud_cy + pud_ry*0.20, pud_rx*0.30, pud_ry*0.35, COFFEE_LIGHT)

    # small splash droplets at FIXED pixel offsets just beyond the pool edge
    # (8 points around the ellipse perimeter, offset by a constant 20px)
    import math as _m2
    for i in range(8):
        ang = i * (2 * _m2.pi / 8)
        ex = _m2.cos(ang) * (pud_rx + 20)
        ey = _m2.sin(ang) * (pud_ry + 20)
        fill_circle(pud_cx + ex, pud_cy + ey, 16 + 4, OUTLINE)
        fill_circle(pud_cx + ex, pud_cy + ey, 16, COFFEE)

    # 3 small brown paw prints trailing left toward the cat, placed clearly
    # OUTSIDE the dark pool (starting beyond its left edge) on bare floor
    paw_start_x = pud_cx - pud_rx - 70
    for i, dx in enumerate([0, 110, 220]):
        ppx = paw_start_x - dx
        ppy = pud_cy - 20 - i * 18
        fill_ellipse(ppx, ppy, 22, 16, OUTLINE)
        fill_ellipse(ppx, ppy, 17, 12, COFFEE_LIGHT)
        for tdx, tdy in [(-16, -17), (0, -22), (16, -17)]:
            fill_ellipse(ppx + tdx, ppy + tdy, 7, 5, COFFEE_LIGHT)

    # mug knocked on its side (lying horizontally) - sized ~2.2x larger
    # than before so it reads clearly as a mug, not a pill
    body_len, body_rad = 1.21*s, 0.484*s
    mug_cx, mug_cy = mx + 0.05*s, my - 0.15*s
    # outline body (capsule) via two circles + rect
    fill_ellipse(mug_cx - body_len/2, mug_cy, body_rad+0.03*s, body_rad+0.03*s, OUTLINE)
    fill_rect(mug_cx - body_len/2, mug_cy - body_rad - 0.03*s, mug_cx + body_len/2, mug_cy + body_rad + 0.03*s, OUTLINE)
    fill_ellipse(mug_cx + body_len/2, mug_cy, body_rad+0.03*s, body_rad+0.03*s, OUTLINE)
    fill_ellipse(mug_cx - body_len/2, mug_cy, body_rad, body_rad, MUG_WHITE)
    fill_rect(mug_cx - body_len/2, mug_cy - body_rad, mug_cx + body_len/2, mug_cy + body_rad, MUG_WHITE)
    fill_ellipse(mug_cx + body_len/2, mug_cy, body_rad, body_rad, MUG_WHITE)
    # red stripe band: confined to the MIDDLE third of the body so the end-cap
    # and coffee-opening circles (drawn next) don't overwrite it
    stripe_x0 = mug_cx - body_len*0.22
    stripe_x1 = mug_cx + body_len*0.08
    fill_rect(stripe_x0, mug_cy - body_rad*0.98, stripe_x1, mug_cy + body_rad*0.98, MUG_RED)
    # mouth opening (dark coffee inside) at the open end facing viewer-ish (right end)
    # kept smaller than body_rad so it doesn't swallow the red stripe
    fill_ellipse(mug_cx + body_len/2, mug_cy, body_rad*0.78, body_rad*0.78, OUTLINE)
    fill_ellipse(mug_cx + body_len/2, mug_cy, body_rad*0.60, body_rad*0.60, COFFEE)
    # handle
    handle_cx = mug_cx - body_len/2 - 0.05*s
    arc_ish(handle_cx, mug_cy, body_rad*0.75, -1.3, 1.3, 0.06*s, OUTLINE, steps=16)
    arc_ish(handle_cx, mug_cy, body_rad*0.60, -1.1, 1.1, 0.035*s, MUG_WHITE, steps=16)

    # steam curls rising from the puddle
    import math
    for i, sx in enumerate([-0.3, 0.1, 0.5]):
        base_x = mx + sx*s
        base_y = my - 0.25*s
        pts = []
        for t in range(8):
            tt = t / 7
            xx = base_x + 0.08*s*math.sin(tt*3.2 + i)
            yy = base_y - tt*0.55*s
            pts.append((xx, yy))
        for j in range(len(pts)-1):
            thick_line(pts[j][0], pts[j][1], pts[j+1][0], pts[j+1][1], 0.025*s*(1-0.5*j/len(pts)), STEAM, rounded=True)

    # tipped sugar cube + spoon for extra joke
    sc_x, sc_y = mx + 0.95*s, my - 0.35*s
    fill_rect(sc_x-0.07*s, sc_y-0.07*s, sc_x+0.07*s, sc_y+0.07*s, OUTLINE)
    fill_rect(sc_x-0.055*s, sc_y-0.055*s, sc_x+0.055*s, sc_y+0.055*s, WHITE)
    spoon_x0, spoon_y0 = mx + 0.70*s, my - 0.55*s
    spoon_x1, spoon_y1 = mx + 1.05*s, my - 0.20*s
    thick_line(spoon_x0, spoon_y0, spoon_x1, spoon_y1, 0.035*s, OUTLINE, rounded=True)
    thick_line(spoon_x0, spoon_y0, spoon_x1, spoon_y1, 0.022*s, (200,200,205), rounded=True)
    fill_ellipse(spoon_x0, spoon_y0, 0.06*s, 0.08*s, OUTLINE)
    fill_ellipse(spoon_x0, spoon_y0, 0.045*s, 0.065*s, (200,200,205))

def draw_caption():
    band_h = int(BH * 0.135)
    y0 = BH - band_h
    fill_rect(0, y0, BW, BH, CAPTION_BAND)
    fill_rect(0, y0, BW, y0 + 8, OUTLINE)
    line1 = "IT WAS LIKE THAT"
    line2 = "WHEN I GOT HERE."

    # Compute scale from available width, not a fixed fraction of band height.
    # Task margins are specified in FINAL (1024) coords: <=920px wide, inside
    # x 40..984. This framebuffer is supersampled 2x, so double everything.
    margin_x = 40 * SS               # 80px supersample
    max_width = (1024 - 2*40) * SS   # 1840px supersample (920 final width budget)

    longer = line1 if text_width(line1, 1) >= text_width(line2, 1) else line2
    # text_width(text, scale) = len(text)*6*scale - scale = scale*(6*len-1)
    unit_w = 6 * len(longer) - 1
    scale_w = max_width // unit_w

    # also bound by available line height: two lines + gap must fit band
    # glyph is 7 rows tall; reserve top/bottom margin inside the band
    usable_h = band_h - int(band_h * 0.22)   # leave top+bottom margin
    # two lines of 7*scale with a gap of ~3*scale between/around them
    # total vertical units ~= 7 + 3 + 7 = 17 scale units
    scale_h = usable_h // 17

    scale = max(4, min(scale_w, scale_h))

    w1 = text_width(line1, scale)
    w2 = text_width(line2, scale)
    x1 = (BW - w1) // 2
    x2 = (BW - w2) // 2

    line_h = 7 * scale
    gap = 3 * scale
    top_margin = (band_h - (2*line_h + gap)) // 2
    ty1 = y0 + top_margin
    ty2 = ty1 + line_h + gap

    draw_text(x1, ty1, line1, scale, CAPTION_TEXT, outline_color=OUTLINE)
    draw_text(x2, ty2, line2, scale, CAPTION_TEXT, outline_color=OUTLINE)

# ----------------------------------------------------------------------
# Compose scene
# ----------------------------------------------------------------------
draw_background()

cat_scale = BH * 0.28
cat_cx = BW * 0.33
cat_cy = BH * 0.62

mug_cx = BW * 0.78
mug_cy = BH * 0.74

# draw puddle+mug first (background layer), then cat on top, but with enough
# horizontal separation that the cat's body/paw silhouette does not cover
# the mug or puddle at all
draw_mug_and_spill(mug_cx, mug_cy, BH * 0.15)
draw_cat(cat_cx, cat_cy, cat_scale)
draw_caption()

# ----------------------------------------------------------------------
# Box downscale 2x -> 1x
# ----------------------------------------------------------------------
def box_downscale(src, sw, sh, factor):
    dw, dh = sw // factor, sh // factor
    dst = bytearray(dw * dh * 3)
    fac2 = factor * factor
    for y in range(dh):
        sy0 = y * factor
        for x in range(dw):
            sx0 = x * factor
            r = g = b = 0
            for yy in range(factor):
                row = (sy0 + yy) * sw
                for xx in range(factor):
                    i = (row + sx0 + xx) * 3
                    r += src[i]; g += src[i+1]; b += src[i+2]
            di = (y * dw + x) * 3
            dst[di] = r // fac2
            dst[di+1] = g // fac2
            dst[di+2] = b // fac2
    return dst

small = box_downscale(fb, BW, BH, SS)

# ----------------------------------------------------------------------
# PNG encoding (zlib + struct), RGB 8-bit, filter type 0 (None) per row
# ----------------------------------------------------------------------
def write_png(path, pixels, w, h):
    def chunk(tag, data):
        c = tag + data
        crc = zlib.crc32(c) & 0xffffffff
        return struct.pack('>I', len(data)) + c + struct.pack('>I', crc)

    sig = b'\x89PNG\r\n\x1a\n'
    ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)  # color type 2 = RGB

    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)  # filter type None
        row_start = y * stride
        raw.extend(pixels[row_start:row_start + stride])

    compressed = zlib.compress(bytes(raw), 9)

    png_bytes = sig + chunk(b'IHDR', ihdr) + chunk(b'IDAT', compressed) + chunk(b'IEND', b'')

    tmp_path = path + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(png_bytes)
    os.replace(tmp_path, path)
    return len(png_bytes)

def resolve_output_path():
    primary = '/output'
    try:
        os.makedirs(primary, exist_ok=True)
        testfile = os.path.join(primary, '.wtest')
        with open(testfile, 'wb') as f:
            f.write(b'x')
        os.remove(testfile)
        return os.path.join(primary, 'entry.png')
    except Exception:
        fallback = os.path.join('.', 'output')
        os.makedirs(fallback, exist_ok=True)
        return os.path.join(fallback, 'entry.png')

if __name__ == '__main__':
    out_path = resolve_output_path()
    size = write_png(out_path, small, W, H)
    try:
        os.chmod(out_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
    except Exception:
        pass
    print(f"Wrote {out_path} ({size} bytes, {W}x{H})")
