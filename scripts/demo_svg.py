"""Animated terminal demo (docs/assets/demo.svg) from real codebaton output.

Capture: `codebaton watch --once > DIR/watch.txt`, `printf "q\\n" | codebaton > DIR/menu.txt`.
Usage: python scripts/demo_svg.py DIR docs/assets/demo.svg
"""

import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

here = Path(sys.argv[1])
out = Path(sys.argv[2])


def clean(text: str) -> list[str]:
    lines = []
    for line in text.splitlines():
        line = re.sub(r",? ?updated [0-9dhm ]+ ago", "", line).rstrip()  # crop data-age column
        lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


watch = clean((here / "watch.txt").read_text())
menu = [line for line in clean((here / "menu.txt").read_text()) if line.strip() != "codebaton"]
status = [
    ("baton · Claude · 5h 31% · wk 23% / 50% · next: Codex", "#7ee787"),
    ("baton · Claude · 5h 47% · wk 23% / 50% · near threshold", "#e3b341"),
    (
        "baton · Claude · 5h 52% · wk 23% / 50% · ⚠ over threshold: /exit to continue in Codex",
        "#ff7b72",
    ),
]

FONT, LH, PAD_X, TOP = 14, 21, 24, 64
W = 940
scenes = [
    ("$ codebaton watch --once", [(line, None) for line in watch], 7.0),
    ("$ codebaton", [(line, None) for line in menu], 7.5),
    ("# inside Claude Code, the status line after each reply:", status, 7.5),
]
T = sum(s[2] for s in scenes)
rows = max(len(s[1]) for s in scenes) + 2
H = TOP + rows * LH + 24

css, body = [], []


def kf(name: str, start: float, end: float) -> None:
    a, b = start / T * 100, end / T * 100
    eps = 0.01
    css.append(
        f"@keyframes {name}{{0%,{max(a - eps, 0):.3f}%{{opacity:0}}{a:.3f}%,{b:.3f}%{{opacity:1}}"
        f"{min(b + eps, 100):.3f}%,100%{{opacity:0}}}}"
        f".{name}{{opacity:0;animation:{name} {T}s infinite}}"
    )


t = 0.0
n = 0
for prompt, lines, dur in scenes:
    end = t + dur - 0.3
    y = TOP
    n += 1
    name = f"e{n}"
    kf(name, t + 0.2, end)
    body.append(f'<text x="{PAD_X}" y="{y}" class="{name}" fill="#79c0ff">{escape(prompt)}</text>')
    for i, (line, color) in enumerate(lines, start=1):
        n += 1
        name = f"e{n}"
        appear = t + 0.9 + (i * 0.9 if color else i * 0.06)
        kf(name, appear, end)
        fill = color or "#e6edf3"
        weight = ' font-weight="700"' if color else ""
        body.append(
            f'<text x="{PAD_X}" y="{y + i * LH}" class="{name}" fill="{fill}"{weight} '
            f'xml:space="preserve">{escape(line)}</text>'
        )
    t += dur

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<title>codebaton demo: live usage, agent menu and the in-session status line</title>
<style>text{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:{FONT}px;white-space:pre}}{"".join(css)}</style>
<rect width="{W}" height="{H}" rx="10" fill="#0d1117"/>
<rect width="{W}" height="34" rx="10" fill="#161b22"/><rect y="24" width="{W}" height="10" fill="#161b22"/>
<circle cx="20" cy="17" r="6" fill="#ff5f57"/><circle cx="40" cy="17" r="6" fill="#febc2e"/><circle cx="60" cy="17" r="6" fill="#28c840"/>
<text x="{W / 2}" y="22" text-anchor="middle" fill="#8b949e" style="font-size:12px">codebaton</text>
{chr(10).join(body)}
</svg>'''
out.write_text(svg, encoding="utf-8")
print(f"{out}: {len(svg) // 1024} KB, {T}s loop, {W}x{H}")
