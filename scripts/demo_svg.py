"""Animated terminal demo (docs/assets/demo.svg) from real codebaton output.

Capture into DIR first:
    codebaton status > DIR/status.txt
    codebaton watch --once > DIR/watch.txt
    printf "q\\n" | codebaton > DIR/menu.txt
    codebaton report --since all > DIR/report.txt
Usage: python scripts/demo_svg.py DIR docs/assets/demo.svg

Commands are typed character by character, then their output appears line by line. The
hand-over messages are the exact strings cli.py prints; the checkpoint id is illustrative.
"""

import re
import sys
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape

TYPE_SPEED = 0.07  # seconds per typed character
LINE_GAP = 0.09  # seconds between output lines
FONT, LH, PAD_X, TOP = 18, 28, 24, 72
CHAR_W = 10.8  # room per character: fits the widest common monospace fonts
COLS = 80  # keep text readable when GitHub scales the terminal to the README width
WHITE, BLUE, DIM = "#e6edf3", "#79c0ff", "#8b949e"
GREEN, YELLOW, RED = "#7ee787", "#e3b341", "#ff7b72"


def read(directory: Path, name: str) -> list[str]:
    lines = []
    for line in (directory / name).read_text(encoding="utf-8").splitlines():
        line = re.sub(r",? ?updated [0-9dhm ]+ ago", "", line).rstrip()  # data-age column
        line = re.sub(r" · 20\d\d-\S+ → 20\d\d-\S+", "", line)  # report date range
        lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def scenes(d: Path) -> list[list[tuple]]:
    menu = [line for line in read(d, "menu.txt") if line.strip() != "codebaton"]
    menu[-1] = menu[-1].split("[1]:")[0] + "[1]:"  # stop at the prompt
    menu_rows = [(line, GREEN if line.endswith("<- recommended") else WHITE) for line in menu]
    return [
        [("type", "codebaton status"), ("out", read(d, "status.txt")), ("hold", 3.5)],
        [("type", "codebaton watch --once"), ("out", read(d, "watch.txt")), ("hold", 4.5)],
        [
            ("type", "codebaton"),
            ("rows", menu_rows),
            ("hold", 1.6),
            ("rows", [("⏎", DIM)], "append"),
            ("rows", [("Opening claude_code. Exit it normally (/exit) to come back here.", GREEN)]),
            ("hold", 3.0),
        ],
        [
            ("comment", "# inside Claude Code: the status line after each reply"),
            (
                "slow",
                [
                    ("codebaton · Claude · 5h 31%/50% · wk 23%/50% · next: Codex", GREEN),
                    ("codebaton · Claude · 5h 47%/50% · wk 23%/50% · near threshold", YELLOW),
                    (
                        "codebaton · Claude · 5h 52%/50% · wk 23%/50% · ⚠ /exit → Codex",
                        RED,
                    ),
                ],
            ),
            ("hold", 3.0),
        ],
        [
            ("type", "/exit", "> "),
            (
                "rows",
                [
                    ("Checkpoint saved: 3f2a9c1e7b4d", WHITE),
                    ("", WHITE),
                    ("claude_code reached its threshold (52% / 50%).", YELLOW),
                    (
                        "Continue in codex? It will pick up from .codebaton/handoff.md. [Y/n]:",
                        WHITE,
                    ),
                ],
            ),
            ("hold", 1.4),
            ("rows", [("y", WHITE)], "append"),
            (
                "rows",
                [
                    ("Opening codex. Exit it normally (/exit) to come back here.", GREEN),
                    ("", WHITE),
                    ("# Codex reads .codebaton/handoff.md and carries on with the same task", DIM),
                ],
            ),
            ("hold", 4.0),
        ],
        [("type", "codebaton report --since all"), ("out", read(d, "report.txt")), ("hold", 4.5)],
    ]


def build(d: Path) -> str:
    items: list[
        tuple[float, float | None, int, str, str, bool]
    ] = []  # start, end, row, text, colour, bold
    t = 0.0
    max_rows = 0
    for scene in scenes(d):
        start_items = len(items)
        row = 0
        for step in scene:
            kind = step[0]
            if kind == "type":
                text, prompt = step[1], (step[2] if len(step) > 2 else "$ ")
                t += 0.6
                for i in range(len(text) + 1):  # each prefix with a cursor, then the final line
                    end = t + TYPE_SPEED
                    items.append((t, end, row, prompt + text[:i] + "▌", BLUE, False))
                    t = end
                items.append((t, None, row, prompt + text, BLUE, False))
                t += 0.5
                row += 1
            elif kind == "comment":
                t += 0.4
                items.append((t, None, row, step[1], BLUE, False))
                row += 1
                t += 0.8
            elif kind in ("out", "rows", "slow"):
                rows = [(line, WHITE) for line in step[1]] if kind == "out" else step[1]
                append = len(step) > 2 and step[2] == "append"
                for line, colour in rows:
                    if append:  # typed answer on the previous line, after the prompt
                        prev = items[-1]
                        items.append(
                            (t, None, row - 1, " " * (len(prev[3]) + 1) + line, colour, False)
                        )
                        t += 0.3
                        continue
                    wrapped = textwrap.wrap(
                        line,
                        width=COLS,
                        subsequent_indent="    ",
                        replace_whitespace=False,
                        break_on_hyphens=False,
                    ) or [""]
                    for part in wrapped:
                        items.append((t, None, row, part, colour, kind == "slow"))
                        row += 1
                    t += 1.4 if kind == "slow" else LINE_GAP
            elif kind == "hold":
                t += step[1]
        for i in range(start_items, len(items)):  # the scene clears at its end
            s, e, r, txt, c, b = items[i]
            items[i] = (s, e if e is not None else t, r, txt, c, b)
        max_rows = max(max_rows, row)
        t += 0.4
    total = t
    height = max(520, TOP + max_rows * LH + 28)
    width = round(2 * PAD_X + CHAR_W * COLS)

    css, body = [], []
    for n, (start, end, row, text, colour, bold) in enumerate(items):
        a, b = start / total * 100, end / total * 100
        css.append(
            f"@keyframes k{n}{{0%,{a:.3f}%{{opacity:0}}{a + 0.001:.3f}%,{b:.3f}%{{opacity:1}}"
            f"{b + 0.001:.3f}%,100%{{opacity:0}}}}.k{n}{{animation:k{n} {total:.1f}s step-end infinite}}"
        )
        weight = ' font-weight="700"' if bold else ""
        # Pin each line to an exact width so columns line up whatever monospace font renders it.
        fit = (
            f' textLength="{len(text) * CHAR_W:.1f}" lengthAdjust="spacing"' if text.strip() else ""
        )
        body.append(
            f'<text x="{PAD_X}" y="{TOP + row * LH}" class="k{n}" fill="{colour}"{weight}{fit}>'
            f"{escape(text)}</text>"
        )
    return (
        f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<title>codebaton demo: status, watch, the agent menu, the in-session status line, an automatic hand-over to Codex, and the report</title>
<style>text{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:{FONT}px;white-space:pre;opacity:0}}{"".join(css)}</style>
<rect width="{width}" height="{height}" rx="10" fill="#0d1117"/>
<rect width="{width}" height="34" rx="10" fill="#161b22"/><rect y="24" width="{width}" height="10" fill="#161b22"/>
<circle cx="20" cy="17" r="6" fill="#ff5f57"/><circle cx="40" cy="17" r="6" fill="#febc2e"/><circle cx="60" cy="17" r="6" fill="#28c840"/>
<text x="{width / 2}" y="22" text-anchor="middle" fill="{DIM}" style="font-size:12px;opacity:1">codebaton</text>
{chr(10).join(body)}
</svg>
""",
        total,
    )


if __name__ == "__main__":
    svg, total = build(Path(sys.argv[1]))
    out = Path(sys.argv[2])
    out.write_text(svg, encoding="utf-8")
    print(f"{out}: {len(svg) // 1024} KB, {total:.1f}s loop")
