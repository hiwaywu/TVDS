# make-icons.py - draws the launcher icon set under res/
#   python make-icons.py res
#
#   drawable-{xhdpi,xxhdpi,xxxhdpi}/ic_launcher.png   legacy icon (Android 5-7), rounded square
#   drawable-xxxhdpi/ic_launcher_bg.png + _fg.png     layers of the adaptive icon (Android 8+)
#   drawable-anydpi-v26/ic_launcher.xml               the adaptive icon that ties them together
#   drawable-*/banner.png                             only redrawn when a Segoe UI font is present
#
# The look matches the app: violet -> indigo -> cyan gradient, a white screen with a play
# triangle and a red "live" dot.
import os
import sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont

out = sys.argv[1] if len(sys.argv) > 1 else "res"
C1, C2, C3 = (139, 92, 246), (99, 102, 241), (34, 211, 238)
LIVE = (255, 59, 92)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(w, h):
    """Diagonal three-stop gradient, top-left violet to bottom-right cyan."""
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        for x in range(w):
            t = (x / max(1, w - 1) + y / max(1, h - 1)) / 2
            px[x, y] = lerp(C1, C2, t / .45) if t < .45 else lerp(C2, C3, (t - .45) / .55)
    # soft highlight in the top-left corner
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse([-w * .35, -h * .45, w * .75, h * .55], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(w * .12))
    return Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), im, glow)


def glyph(size, scale):
    """White screen + play triangle + live dot on transparency; `scale` = glyph width / size."""
    S = size
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    w = S * scale
    h = w * .72
    x0, y0 = (S - w) / 2, (S - h) / 2
    lw = max(2, int(w * .085))
    r = w * .2
    for layer, col, off in ((shadow, (20, 16, 60, 90), S * .018), (im, (255, 255, 255, 255), 0)):
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle([x0, y0 + off, x0 + w, y0 + h + off], radius=r, outline=col, width=lw)
        t = h * .36
        cx, cy = S / 2 + t * .12, y0 + h / 2 + off
        d.polygon([(cx - t * .5, cy - t * .58), (cx - t * .5, cy + t * .58), (cx + t * .55, cy)], fill=col)
    shadow = shadow.filter(ImageFilter.GaussianBlur(S * .02))
    base = Image.alpha_composite(shadow, im)
    d = ImageDraw.Draw(base)
    dr = w * .085
    dx, dy = x0 + w - lw * .5, y0 + lw * .5
    d.ellipse([dx - dr - lw * .6, dy - dr - lw * .6, dx + dr + lw * .6, dy + dr + lw * .6], fill=(255, 255, 255, 255))
    d.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=LIVE + (255,))
    return base


def legacy(size, path):
    S = size * 4
    bg = gradient(S, S).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=S * .23, fill=255)
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    im.paste(bg, (0, 0), mask)
    im = Image.alpha_composite(im, glyph(S, .56))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.resize((size, size), Image.LANCZOS).save(path)


def adaptive(px, folder):
    # 108 dp canvas, of which the centre 66 dp always shows: keep the glyph inside ~56 dp
    S = px * 4
    os.makedirs(folder, exist_ok=True)
    gradient(S, S).resize((px, px), Image.LANCZOS).save(os.path.join(folder, "ic_launcher_bg.png"))
    glyph(S, .44).resize((px, px), Image.LANCZOS).save(os.path.join(folder, "ic_launcher_fg.png"))


def banner(w, h, path):
    font = next((f for f in ("C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
                 if os.path.exists(f)), None)
    if not font:
        return
    S = 4
    im = gradient(w * S, h * S).convert("RGBA")
    gh = h * S
    g = glyph(int(gh * .9), .62)
    im.alpha_composite(g, (int(w * S * .06), int(gh * .05)))
    d = ImageDraw.Draw(im)
    d.text((w * S * .43, gh * .47), "TV", font=ImageFont.truetype(font, int(gh * .38)), fill=(255, 255, 255), anchor="lm")
    d.text((w * S * .435, gh * .74), "LIVE CHANNELS", font=ImageFont.truetype(font, int(gh * .09)),
           fill=(255, 255, 255, 220), anchor="lm")
    im.convert("RGB").resize((w, h), Image.LANCZOS).save(path)


legacy(96, out + "/drawable-xhdpi/ic_launcher.png")
legacy(144, out + "/drawable-xxhdpi/ic_launcher.png")
legacy(192, out + "/drawable-xxxhdpi/ic_launcher.png")
adaptive(432, out + "/drawable-xxxhdpi")
os.makedirs(out + "/drawable-anydpi-v26", exist_ok=True)
with open(out + "/drawable-anydpi-v26/ic_launcher.xml", "w", newline="\n") as f:
    f.write('<?xml version="1.0" encoding="utf-8"?>\n'
            '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
            '    <background android:drawable="@drawable/ic_launcher_bg" />\n'
            '    <foreground android:drawable="@drawable/ic_launcher_fg" />\n'
            '</adaptive-icon>\n')
if "--banner" in sys.argv:
    banner(320, 180, out + "/drawable-xhdpi/banner.png")
    banner(480, 270, out + "/drawable-xxhdpi/banner.png")
