#!/usr/bin/env python3
"""render_video.py — render demo.mp4 from video/session.json (real live output).

Terminal-style frames rendered with PIL, encoded with ffmpeg, EN
subtitles from the script burned in. No narration (optional in script).
"""

import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
W, H = 1280, 720
FPS = 30
BG = (13, 17, 23)
BAR = (22, 27, 34)
FG = (201, 209, 217)
GREEN = (63, 185, 80)
CYAN = (88, 166, 255)
YELLOW = (210, 153, 34)
MUTED = (139, 148, 158)
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

font = ImageFont.truetype(MONO, 20)
font_b = ImageFont.truetype(MONO_B, 20)
font_title = ImageFont.truetype(SANS_B, 54)
font_sub = ImageFont.truetype(SANS, 26)
font_big = ImageFont.truetype(SANS_B, 40)
LH = 27
TOP = 84
LEFT = 36
MAX_LINES = (H - TOP - 90) // LH

session = json.loads((HERE / "session.json").read_text())
segs = {s["title"]: s["lines"] for s in session["segments"]}

frames_dir = Path("/tmp/archil-frames")
if frames_dir.exists():
    shutil.rmtree(frames_dir)
frames_dir.mkdir(parents=True)

frame_no = 0


def base():
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 52], fill=BAR)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([18 + i * 26, 18, 34 + i * 26, 34], fill=c)
    d.text((110, 15), "ReconAgent — live on Archil (aws-us-east-1)", font=font_b, fill=MUTED)
    return img, d


def save(img):
    global frame_no
    img.save(frames_dir / f"f{frame_no:05d}.png")
    frame_no += 1


def hold(img, seconds):
    for _ in range(int(seconds * FPS)):
        save(img)


def color_for(line):
    if line.startswith("$"):
        return CYAN
    if line.startswith("  ->"):
        return YELLOW
    if line.startswith(("  matched", "  amount", "  missing", "  duplicate", "  unparseable")):
        return GREEN
    if line.startswith("#"):
        return CYAN
    if "run=" in line and "matched=" in line:
        return MUTED
    return FG


def draw_lines(lines, upto=None):
    img, d = base()
    shown = lines if upto is None else lines[:upto]
    if len(shown) > MAX_LINES:
        shown = shown[-MAX_LINES:]
    y = TOP
    for ln in shown:
        d.text((LEFT, y), ln[:96], font=font, fill=color_for(ln))
        y += LH
    return img


def reveal(lines, seconds):
    """Reveal lines progressively over `seconds`, then hold 1.2s."""
    n = len(lines)
    total = int(seconds * FPS)
    for f in range(total):
        upto = max(1, int(n * (f + 1) / total))
        save(draw_lines(lines, upto))
    hold(draw_lines(lines), 1.2)


def center_text(lines_spec):
    img, d = base()
    total_h = sum(s for _, s, _ in lines_spec) + 18 * (len(lines_spec) - 1)
    y = (H - total_h) // 2
    for text, size, color in lines_spec:
        f = ImageFont.truetype(SANS_B if size > 30 else SANS, size)
        w = d.textlength(text, font=f)
        d.text(((W - w) / 2, y), text, font=f, fill=color)
        y += size + 18
    return img


# 0-7 title
hold(center_text([
    ("ReconAgent", 64, GREEN),
    ("ledger reconciliation on Archil", 30, FG),
    ("Archil Holiday Hackathon · LumiaProAI", 22, MUTED),
]), 7)

# 7-19 heads
reveal(segs["heads"], 9)
# 19-29 problems
reveal(segs["problems"], 7)
# 29-52 demo (real live run, progressive)
reveal(segs["demo"], 20)

# 52-64 summary zoom
hold(center_text([
    ("21 matched · 1 amount mismatch", 40, GREEN),
    ("5 missing · 2 duplicates · 1 unreadable row", 34, FG),
    ("every planted discrepancy found — live on Archil", 24, MUTED),
]), 11)

# 64-76 report
reveal(segs["report"], 9)
# 76-86 status
reveal(segs["status"], 7)

# 86-93 end card
hold(center_text([
    ("ReconAgent — built on Archil", 44, GREEN),
    ("disks + serverless exec · code in the description", 26, FG),
    ("github.com/Chaly-87/lumia-archil-agent", 24, CYAN),
]), 7)

print(f"frames: {frame_no} ({frame_no / FPS:.1f}s)")

srt = """1
00:00:00,500 --> 00:00:07,000
ReconAgent: an agent that reconciles messy ledger exports on Archil.

2
00:00:07,500 --> 00:00:19,000
Two exports of the same money - different headers, dates and number formats.

3
00:00:19,500 --> 00:00:29,000
Duplicates, a wrong amount, missing rows, one broken date - planted on purpose.

4
00:00:29,500 --> 00:00:51,000
The agent uploads both files to an Archil disk and runs the reconciliation serverless, next to the data.

5
00:00:52,000 --> 00:01:03,000
21 matched. 1 amount mismatch. 5 missing. 2 duplicates. 1 unreadable row. All found.

6
00:01:03,500 --> 00:01:15,000
A human-readable report, stored on the disk.

7
00:01:15,500 --> 00:01:25,000
Run it again: the audit log on the disk remembers every run.

8
00:01:25,500 --> 00:01:32,500
ReconAgent - built on Archil. Code in the description.
"""
(HERE / "legendas.srt").write_text(srt)

out = HERE.parent / "demo.mp4"
subprocess.run([
    "ffmpeg", "-y", "-framerate", str(FPS), "-i", str(frames_dir / "f%05d.png"),
    "-vf", f"subtitles={HERE}/legendas.srt:force_style='FontSize=22,PrimaryColour=&HFFFFFF,OutlineColour=&H000000,BorderStyle=1,Outline=2,MarginV=28'",
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS), "-crf", "20",
    "-movflags", "+faststart", str(out),
], check=True, capture_output=True)
print(f"wrote {out}")
