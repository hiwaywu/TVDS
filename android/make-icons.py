# make-icons.py - draws res/drawable-*/ic_launcher.png and banner.png (Fire TV home tile)
#   python make-icons.py res
from PIL import Image, ImageDraw, ImageFont
import sys
out = sys.argv[1]
BG1, BG2 = (11, 22, 34), (6, 9, 13)
ACC, OK = (76, 194, 255), (61, 220, 132)
FONT = "C:/Windows/Fonts/segoeuib.ttf"

def grad(w, h):
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(BG1[i] * (1 - t) + BG2[i] * t) for i in range(3)))
    return im

def tv_glyph(d, cx, cy, s):
    # screen with two antennas and a play triangle; s = screen width
    w, h = s, s * 0.62
    x0, y0 = cx - w / 2, cy - h / 2 + s * 0.08
    lw = max(2, int(s * 0.055))
    d.line([(cx, y0), (cx - s * 0.2, y0 - s * 0.22)], fill=ACC, width=lw)
    d.line([(cx, y0), (cx + s * 0.2, y0 - s * 0.22)], fill=ACC, width=lw)
    d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=s * 0.1, outline=ACC, width=lw, fill=(14, 32, 48))
    t = s * 0.2
    px, py = cx - t * 0.35, y0 + h / 2
    d.polygon([(px, py - t * 0.6), (px, py + t * 0.6), (px + t, py)], fill=OK)

def icon(size, path):
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bg = grad(S, S).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.22, fill=255)
    im.paste(bg, (0, 0), mask)
    tv_glyph(ImageDraw.Draw(im), S / 2, S / 2, S * 0.62)
    im.resize((size, size), Image.LANCZOS).save(path)

def banner(w, h, path):
    S = 4
    im = grad(w * S, h * S)
    d = ImageDraw.Draw(im)
    gh = h * S
    tv_glyph(d, w * S * 0.27, gh * 0.5, gh * 0.5)
    f = ImageFont.truetype(FONT, int(gh * 0.38))
    d.text((w * S * 0.5, gh * 0.5), "TV", font=f, fill=(233, 239, 247), anchor="lm")
    f2 = ImageFont.truetype(FONT, int(gh * 0.09))
    d.text((w * S * 0.505, gh * 0.76), "LIVE CHANNELS", font=f2, fill=ACC, anchor="lm")
    im.resize((w, h), Image.LANCZOS).save(path)

icon(96, out + "/drawable-xhdpi/ic_launcher.png")
icon(144, out + "/drawable-xxhdpi/ic_launcher.png")
banner(320, 180, out + "/drawable-xhdpi/banner.png")
banner(480, 270, out + "/drawable-xxhdpi/banner.png")
