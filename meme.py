#!/usr/bin/env python3
"""Meme maker: text on an image or an animated GIF, with Pillow.

Usage:
  meme.py list [WORDS]            meme templates baked into the image (name, file, text boxes)
  meme.py fonts [WORDS]           installed fonts (name and path)
  meme.py SOURCE [options] -o OUT

SOURCE is a template (name, part of a name, or imgflip id, see `list`) or an
image / GIF file. Options, any combination:
  -t, --top TEXT          classic white outlined text at the top
  -b, --bottom TEXT       ... at the bottom
  -c, --caption TEXT      modern caption: black text on a white band above the image
  --box "X,Y,W,H=TEXT"    text fitted in a box; fractions of the image (0-1) or pixels.
                          Repeat for templates with several boxes (Two Buttons, Expanding Brain...).
  --font NAME|PATH        default: Anton (Impact-like) for -t/-b/--box, DejaVu Sans Bold for -c
  --color COLOR           text color for -t/-b/--box (default white); --stroke COLOR (default black)
  --no-upper              keep the case (top/bottom/box text is upper-cased by default)
  --width PX              resize the result to this width (keeps the ratio)
OUT: .png / .jpg / .webp, or .gif to keep the animation of a GIF source.

Examples:
  meme.py drake --box "0.5,0,0.5,0.5=faire ffmpeg à la main" --box "0.5,0.5,0.5,0.5=meme.py" -o /workspace/m.png
  meme.py /workspace/chat.gif -c "moi quand le build passe du premier coup" -o /workspace/m.gif
"""
import argparse
import json
import os
import re
import sys
import unicodedata

TEMPLATE_DIR = os.environ.get("MEME_TEMPLATE_DIR", "/opt/memes")
FONT_DIRS = [os.environ.get("MEME_FONT_DIR", "/opt/fonts"), "/usr/share/fonts", os.path.expanduser("~/.fonts"),
             os.path.expanduser("~/.local/share/fonts"), "/workspace/fonts"]
DEFAULT_IMPACT = "Anton-Regular"
DEFAULT_CAPTION = "DejaVuSans-Bold"


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


# ---------------------------------------------------------------------------
# Templates and fonts
# ---------------------------------------------------------------------------

def templates():
    try:
        with open(os.path.join(TEMPLATE_DIR, "index.json"), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return []


def find_template(query):
    items = templates()
    q = norm(query)
    for t in items:
        if t["id"] == query or norm(t["name"]) == q:
            return t
    hits = [t for t in items if q and all(w in norm(t["name"]) for w in q.split())]
    return hits[0] if hits else None


def fonts():
    out = {}
    for d in FONT_DIRS:
        for root, _, files in os.walk(d):
            for f in files:
                if f.lower().endswith((".ttf", ".otf", ".ttc")):
                    out.setdefault(os.path.splitext(f)[0], os.path.join(root, f))
    return out


def find_font(name):
    if os.path.isfile(name):
        return name
    all_fonts = fonts()
    q = norm(name)
    for stem, path in sorted(all_fonts.items(), key=lambda kv: len(kv[0])):
        if norm(stem) == q:
            return path
    for stem, path in sorted(all_fonts.items(), key=lambda kv: len(kv[0])):
        if q and all(w in norm(stem) for w in q.split()):
            return path
    sys.exit(f"font not found: {name} (see `meme.py fonts`)")


def fetch_templates(dest):
    """Build time: download imgflip's 100 most used templates."""
    import urllib.request
    os.makedirs(dest, exist_ok=True)
    ua = {"User-Agent": "claude-bot meme template fetch"}
    with urllib.request.urlopen(urllib.request.Request("https://api.imgflip.com/get_memes", headers=ua), timeout=30) as r:
        memes = json.load(r)["data"]["memes"]
    index = []
    for m in memes:
        ext = os.path.splitext(m["url"])[1] or ".jpg"
        path = os.path.join(dest, f"{m['id']}{ext}")
        try:
            with urllib.request.urlopen(urllib.request.Request(m["url"], headers=ua), timeout=30) as r, open(path, "wb") as f:
                f.write(r.read())
        except OSError as e:
            print(f"skip {m['name']}: {e}", file=sys.stderr)
            continue
        index.append({"id": m["id"], "name": m["name"], "file": path, "width": m["width"],
                      "height": m["height"], "boxes": m.get("box_count", 2)})
    with open(os.path.join(dest, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    print(f"{len(index)} templates in {dest}")


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def wrap(draw, text, font, max_w):
    lines = []
    for para in text.split("\n"):
        words, cur = para.split(), ""
        for w in words:
            trial = f"{cur} {w}".strip()
            if not cur or draw.textlength(trial, font=font) <= max_w:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def fit(draw, text, font_path, max_w, max_h, start):
    from PIL import ImageFont
    size = max(8, int(start))
    while True:
        font = ImageFont.truetype(font_path, size)
        lines = wrap(draw, text, font, max_w)
        asc, desc = font.getmetrics()
        line_h = int((asc + desc) * 1.05)
        widest = max((draw.textlength(l, font=font) for l in lines), default=0)
        if (line_h * len(lines) <= max_h and widest <= max_w) or size <= 8:
            return font, lines, line_h
        size = max(8, int(size * 0.9))


def draw_block(img, text, box, font_path, fill, stroke, valign):
    from PIL import ImageDraw
    x, y, w, h = box
    draw = ImageDraw.Draw(img)
    pad = max(2, int(min(w, h) * 0.03))
    font, lines, line_h = fit(draw, text, font_path, w - 2 * pad, h - 2 * pad, h / 2)
    sw = max(1, font.size // 14) if stroke else 0
    total = line_h * len(lines)
    top = y + pad if valign == "top" else y + h - pad - total if valign == "bottom" else y + (h - total) / 2
    for i, line in enumerate(lines):
        lw = draw.textlength(line, font=font)
        pos = (x + (w - lw) / 2, top + i * line_h)
        # Outline first, plain fill on top: fonts with overlapping contours
        # (Anton) leave holes inside letters when stroke and fill are drawn
        # in one call.
        if sw:
            draw.text(pos, line, font=font, fill=stroke, stroke_width=sw, stroke_fill=stroke)
        draw.text(pos, line, font=font, fill=fill)


def parse_box(spec, W, H):
    m = re.match(r"^\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*=(.*)$", spec, re.S)
    if not m:
        sys.exit(f'bad --box "{spec}": expected "X,Y,W,H=TEXT"')
    nums = [float(v) for v in m.groups()[:4]]
    frac = all(v <= 1 for v in nums)
    x, y, w, h = (nums[0] * W, nums[1] * H, nums[2] * W, nums[3] * H) if frac else nums
    return (int(x), int(y), int(w), int(h)), m.group(5)


def render(frame, a, impact, caption_font):
    from PIL import Image, ImageDraw
    img = frame.convert("RGBA")
    W, H = img.size
    up = (lambda s: s) if a.no_upper else (lambda s: s.upper())
    if a.top:
        draw_block(img, up(a.top), (0, 0, W, int(H * 0.25)), impact, a.color, a.stroke, "top")
    if a.bottom:
        draw_block(img, up(a.bottom), (0, int(H * 0.75), W, H - int(H * 0.75)), impact, a.color, a.stroke, "bottom")
    for spec in a.box or []:
        box, txt = parse_box(spec, W, H)
        draw_block(img, up(txt), box, impact, a.color, a.stroke, "middle")
    if a.caption:
        probe = ImageDraw.Draw(img)
        pad = max(8, W // 25)
        font, lines, line_h = fit(probe, a.caption, caption_font, W - 2 * pad, H * 0.6, max(16, W // 12))
        band = line_h * len(lines) + 2 * pad
        out = Image.new("RGBA", (W, H + band), "white")
        out.paste(img, (0, band))
        d = ImageDraw.Draw(out)
        for i, line in enumerate(lines):
            lw = d.textlength(line, font=font)
            d.text(((W - lw) / 2, pad + i * line_h), line, font=font, fill="black")
        img = out
    if a.width:
        img = img.resize((a.width, round(img.height * a.width / img.width)), Image.Resampling.LANCZOS)
    return img


def make(a):
    from PIL import Image, ImageSequence
    src = a.source
    if not os.path.isfile(src):
        t = find_template(src)
        if not t:
            sys.exit(f"no template or file matches {src!r} (see `meme.py list`)")
        src = t["file"]
    impact = find_font(a.font or DEFAULT_IMPACT)
    caption_font = find_font(a.font or DEFAULT_CAPTION)
    im = Image.open(src)
    out = a.output
    animated = getattr(im, "is_animated", False) and out.lower().endswith((".gif", ".webp"))
    if animated:
        frames, durations = [], []
        for fr in ImageSequence.Iterator(im):
            frames.append(render(fr, a, impact, caption_font))
            durations.append(fr.info.get("duration", im.info.get("duration", 80)))
        if len(frames) > 400:
            sys.exit("more than 400 frames: cut the GIF first")
        frames[0].save(out, save_all=True, append_images=frames[1:], duration=durations,
                       loop=im.info.get("loop", 0), disposal=2, optimize=False)
    else:
        img = render(im, a, impact, caption_font)
        if out.lower().endswith((".jpg", ".jpeg")):
            img = img.convert("RGB")
            img.save(out, quality=90)
        else:
            img.save(out)
    print(f"{out} ({os.path.getsize(out) // 1024} KB{', animated' if animated else ''})")


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print((__doc__ or "").strip())
        return 0
    if argv[0] == "list":
        q = norm(" ".join(argv[1:]))
        items = [t for t in templates() if all(w in norm(t["name"]) for w in q.split())]
        for t in items:
            print(f"{t['name']} | id {t['id']} | {t['boxes']} text boxes | {t['width']}x{t['height']} | {t['file']}")
        print(f"-- {len(items)} template(s)" + ("" if templates() else f": none installed in {TEMPLATE_DIR}"))
        return 0
    if argv[0] == "fonts":
        q = norm(" ".join(argv[1:]))
        for stem, path in sorted(fonts().items()):
            if all(w in norm(stem) for w in q.split()):
                print(f"{stem} | {path}")
        return 0
    if argv[0] == "fetch-templates":
        fetch_templates(argv[1] if len(argv) > 1 else TEMPLATE_DIR)
        return 0
    p = argparse.ArgumentParser(prog="meme.py", add_help=False)
    p.add_argument("source")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("-t", "--top")
    p.add_argument("-b", "--bottom")
    p.add_argument("-c", "--caption")
    p.add_argument("--box", action="append")
    p.add_argument("--font")
    p.add_argument("--color", default="white")
    p.add_argument("--stroke", default="black")
    p.add_argument("--no-upper", action="store_true")
    p.add_argument("--width", type=int)
    a = p.parse_args(argv)
    if not (a.top or a.bottom or a.caption or a.box):
        sys.exit("nothing to write: give --top, --bottom, --caption or --box")
    make(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
