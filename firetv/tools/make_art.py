"""Draws the TV app's launcher art: banner (320x180, Fire TV home row) and icon (192x192).
Everything is drawn at 4x and downsampled for clean anti-aliasing.
usage: python firetv/tools/make_art.py firetv/res/drawable-xhdpi <preview dir>"""
import sys, os
from PIL import Image, ImageDraw, ImageFont, ImageFilter

out, prev = sys.argv[1], sys.argv[2]
K = 4
FONT = 'C:/Windows/Fonts/segoeuib.ttf'
BLACK = 'C:/Windows/Fonts/seguibl.ttf' if os.path.exists('C:/Windows/Fonts/seguibl.ttf') else FONT

def lerp(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def gradient(w, h, c1, c2, diag=True):
    im = Image.new('RGB', (w, h))
    px = im.load()
    for y in range(h):
        for x in range(w):
            t = ((x / w) * 0.6 + (y / h) * 0.4) if diag else y / h
            px[x, y] = lerp(c1, c2, t)
    return im

def glow(size, center, radius, color, alpha):
    g = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(g)
    cx, cy = center
    d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=color + (alpha,))
    return g.filter(ImageFilter.GaussianBlur(radius * 0.45))

def tv_glyph(s):
    """TV set: antennas, rounded screen with a warm gradient, white play mark, small stand. s = box size."""
    g = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(g)
    sw, sh = int(s * 0.86), int(s * 0.60)          # screen
    x0, y0 = (s - sw) // 2, int(s * 0.25)
    lw = max(2, int(s * 0.045))
    # antennas
    cx = s // 2
    d.line([cx, y0 + lw, int(s * 0.30), int(s * 0.04)], fill=(235, 240, 248, 255), width=lw)
    d.line([cx, y0 + lw, int(s * 0.70), int(s * 0.04)], fill=(235, 240, 248, 255), width=lw)
    r = int(lw * 1.1)
    for ax in (int(s * 0.30), int(s * 0.70)):
        d.ellipse([ax - r, int(s * 0.04) - r, ax + r, int(s * 0.04) + r], fill=(235, 240, 248, 255))
    # screen fill: red -> orange gradient, masked to a rounded rect
    scr = gradient(sw, sh, (255, 59, 48), (255, 149, 0)).convert('RGBA')
    m = Image.new('L', (sw, sh), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=int(sh * 0.22), fill=255)
    g.paste(scr, (x0, y0), m)
    # glossy top highlight
    hl = Image.new('RGBA', (sw, sh), (0, 0, 0, 0))
    ImageDraw.Draw(hl).rounded_rectangle([0, 0, sw - 1, int(sh * 0.48)], radius=int(sh * 0.22), fill=(255, 255, 255, 38))
    g.alpha_composite(Image.composite(hl, Image.new('RGBA', (sw, sh), (0, 0, 0, 0)), m), (x0, y0))
    # play triangle
    tw = int(sh * 0.36)
    tcx, tcy = x0 + sw // 2 + int(tw * 0.12), y0 + sh // 2
    d.polygon([(tcx - tw // 2, tcy - int(tw * 0.58)), (tcx - tw // 2, tcy + int(tw * 0.58)), (tcx + int(tw * 0.55), tcy)],
              fill=(255, 255, 255, 255))
    # stand
    sy = y0 + sh + int(s * 0.03)
    d.rounded_rectangle([int(s * 0.36), sy, int(s * 0.64), sy + int(s * 0.05)], radius=int(s * 0.025), fill=(235, 240, 248, 230))
    return g

def banner(W, H):
    w, h = W * K, H * K
    im = gradient(w, h, (12, 18, 34), (34, 14, 40)).convert('RGBA')
    im.alpha_composite(glow((w, h), (int(w * 0.30), int(h * 0.50)), int(h * 0.55), (255, 90, 40), 120))
    im.alpha_composite(glow((w, h), (int(w * 0.95), int(h * 0.05)), int(h * 0.45), (80, 120, 255), 70))
    gs = int(h * 0.64)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(BLACK, int(h * 0.40))
    bb = d.textbbox((0, 0), 'TV', font=f)
    tw = bb[2] - bb[0]
    gap = int(w * 0.05)
    x = (w - (gs + gap + tw)) // 2                     # centre glyph + wordmark as one group
    im.alpha_composite(tv_glyph(gs), (x, (h - gs) // 2))
    d.text((x + gs + gap - bb[0], int(h * 0.53)), 'TV', font=f, fill=(244, 247, 252, 255), anchor='lm')
    return im.resize((W, H), Image.LANCZOS).convert('RGB')

def icon(S):
    s = S * K
    im = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    tile = gradient(s, s, (14, 20, 38), (38, 16, 44)).convert('RGBA')
    tile.alpha_composite(glow((s, s), (s // 2, int(s * 0.55)), int(s * 0.42), (255, 90, 40), 110))
    m = Image.new('L', (s, s), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=255)
    im.paste(tile, (0, 0), m)
    gs = int(s * 0.72)
    im.alpha_composite(tv_glyph(gs), ((s - gs) // 2, int(s * 0.12)))
    return im.resize((S, S), Image.LANCZOS)

b, i = banner(320, 180), icon(192)
b.save(os.path.join(out, 'banner.png'), optimize=True)
i.save(os.path.join(out, 'icon.png'), optimize=True)
# preview: banner as it sits on a Fire TV row (x2) + icon
p = Image.new('RGB', (760, 420), (22, 24, 28))
p.paste(b.resize((640, 360), Image.LANCZOS), (20, 30))
p.paste(i.resize((96, 96), Image.LANCZOS), (664 - 0, 30), i.resize((96, 96), Image.LANCZOS))
p.save(os.path.join(prev, 'art_preview.png'))
print('ok')
