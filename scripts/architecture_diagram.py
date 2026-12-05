"""Regenerate docs/assets/architecture.svg, the C4 level 3 component diagram.

Usage: python scripts/architecture_diagram.py docs/assets/architecture.svg

When a milestone ships, change its box from soon=True to a solid kind and re-run.
"""

import sys
from pathlib import Path
from xml.sax.saxutils import escape

W, H = 1290, 990
out = []
add = out.append

COLORS = {
    "core": ("#e8f0fe", "#3367d6"),
    "edge": ("#e6f4ea", "#188038"),
    "hook": ("#f3e8fd", "#8430ce"),
    "ext": ("#f1f3f4", "#5f6368"),
    "person": ("#fef7e0", "#b06000"),
    "soon": ("#ffffff", "#9aa0a6"),
}


def box(x, y, w, h, kind, title, lines=(), file=None, soon=False):
    fill, stroke = COLORS[kind]
    dash = ' stroke-dasharray="7 5"' if soon else ""
    add(
        f'<g><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="2"{dash}/>'
    )
    ty = y + 28
    color = "#5f6368" if soon else "#202124"
    add(f'<text x="{x + 14}" y="{ty}" class="t" fill="{color}">{escape(title)}</text>')
    for i, line in enumerate(lines):
        add(f'<text x="{x + 14}" y="{ty + 22 + i * 18}" class="s">{escape(line)}</text>')
    if file:
        add(f'<text x="{x + 14}" y="{y + h - 12}" class="f">{escape(file)}</text>')
    if soon:
        add(
            f'<rect x="{x + w - 112}" y="{y - 11}" width="104" height="22" rx="11" fill="#fbbc04"/>'
            f'<text x="{x + w - 60}" y="{y + 5}" class="badge" text-anchor="middle">COMING SOON</text>'
        )
    add("</g>")


def arrow(points, label=None, lx=None, ly=None, dashed=False, color="#5f6368", anchor="middle"):
    d = "M" + " L".join(f"{px},{py}" for px, py in points)
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    marker = "ahs" if dashed else "ah"
    add(
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2"{dash} marker-end="url(#{marker})"/>'
    )
    if label:
        if lx is None:
            (x1, y1), (x2, y2) = points[0], points[-1]
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2 - 6
        add(f'<text x="{lx}" y="{ly}" class="a" text-anchor="{anchor}">{escape(label)}</text>')


add(
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
    "font-family=\"-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif\">"
)
add("<title>codebaton component diagram (C4 level 3)</title>")
add("""<defs>
<marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#5f6368"/></marker>
<marker id="ahs" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#9aa0a6"/></marker>
<style>
.t{font-size:16px;font-weight:700}
.s{font-size:13px;fill:#3c4043}
.f{font-size:11px;fill:#5f6368;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.a{font-size:12px;fill:#3c4043;font-style:italic}
.h{font-size:24px;font-weight:700;fill:#202124}
.sub{font-size:14px;fill:#5f6368}
.lbl{font-size:13px;font-weight:700;fill:#5f6368;letter-spacing:.5px}
.badge{font-size:10px;font-weight:800;fill:#202124;letter-spacing:.6px}
</style></defs>""")
add(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
add('<text x="40" y="44" class="h">codebaton: how it works</text>')
add(
    '<text x="40" y="68" class="sub">Component diagram (C4 level 3). Solid boxes are built in v0.1; dashed boxes are the next milestones.</text>'
)

# container boundary
add(
    '<rect x="300" y="96" width="660" height="870" rx="16" fill="#fafbff" stroke="#3367d6" stroke-width="1.5" stroke-dasharray="4 4"/>'
)
add('<text x="318" y="120" class="lbl">CODEBATON  ·  Python CLI on your machine</text>')
# external group boundary
add(
    '<rect x="1000" y="96" width="260" height="420" rx="16" fill="none" stroke="#5f6368" stroke-width="1.5" stroke-dasharray="4 4"/>'
)
add('<text x="1016" y="120" class="lbl">AGENT CLIs  ·  unchanged</text>')

C1, C2, C3, BW = 322, 540, 758, 180
R1, R2, R3, R4, BH = 140, 290, 440, 590, 104

# people / external (left)
box(24, R1, 226, BH, "person", "🧑‍💻 You", ["type `codebaton`", "in any git project"])
box(
    24,
    R3,
    226,
    BH,
    "ext",
    "📈 Usage data",
    [
        "Claude: rate limits in",
        "its replies & status line",
    ],
    "~/.codex/sessions/*.jsonl",
)
box(
    24,
    866,
    226,
    84,
    "soon",
    "🤖 MCP clients",
    ["Claude, Codex, Cursor…", "ask usage / handoff"],
    soon=True,
)

# core
box(C1, R1, BW, BH, "core", "⌨️ CLI", ["start · use · watch", "status · report · init"], "cli.py")
box(
    C2,
    R1,
    BW,
    BH,
    "core",
    "⚙️ Config",
    ["thresholds, order,", "model tiers (validated)"],
    "config.py · router.yaml",
)
box(
    C3,
    R1,
    BW,
    BH,
    "core",
    "🛡️ Policy",
    ["org policy + allow_*", "→ native CLI flags"],
    "config.py · core/policy.py",
)
box(
    C1,
    R2,
    BW,
    BH,
    "core",
    "📊 Budget",
    ["% used vs threshold", "per agent, per window"],
    "core/budget.py",
)
box(
    C2,
    R2,
    C3 + BW - C2,
    BH,
    "edge",
    "🧭 Agent launcher",
    [
        "menu → recommends the first agent under its",
        "threshold → hands your terminal to its real CLI",
    ],
    "launcher.py",
)
box(
    C1,
    R3,
    BW,
    BH,
    "core",
    "📡 Usage readers",
    ["reported %, Codex logs,", "manual fallback"],
    "plugins/usage/",
)
box(
    C2,
    R3,
    BW,
    BH,
    "core",
    "🧠 Local models",
    ["memory check, picker,", "Ollama on demand"],
    "local_models.py",
)
box(
    C3,
    R3,
    BW,
    BH,
    "hook",
    "🪝 Session hooks",
    ["status line, Stop hook,", "Codex notify"],
    "hooks.py",
)
box(
    C1,
    R4,
    BW,
    BH,
    "core",
    "📈 Watch & report",
    ["live bars, reset times;", "team report (JSON/CSV)"],
    "monitor.py · report.py",
)
box(
    C2,
    R4,
    BW,
    BH,
    "core",
    "🧾 Audit log",
    ["every routing decision", "and checkpoint"],
    "core/audit.py",
)
box(
    C3,
    R4,
    BW,
    BH,
    "core",
    "📝 Handoff store",
    ["notes for the next agent", "+ git checkpoints"],
    "core/handoff.py",
)

# coming soon (inside container)
add('<text x="318" y="742" class="lbl">NEXT MILESTONES</text>')
box(
    C1,
    760,
    298,
    88,
    "soon",
    "✅ Quality gates  (M2)",
    ["tests · lint · LLM judge per task;", "low score → stronger model"],
    soon=True,
)
box(
    C3 + BW - 298,
    760,
    298,
    88,
    "soon",
    "🎨 Style contract  (M2)",
    ["one coding style every agent", "follows, checked automatically"],
    soon=True,
)
box(
    C1,
    866,
    298,
    84,
    "soon",
    "🔌 MCP server  (M3)",
    ["usage, handoff & checkpoint", "tools for any agent"],
    soon=True,
)
box(
    C3 + BW - 298,
    866,
    298,
    84,
    "soon",
    "⚡ Light local harness",
    ["small prompt so local models", "edit code in seconds"],
    soon=True,
)

# external agents
box(
    1020,
    140,
    220,
    96,
    "ext",
    "🟠 Claude Code",
    ["claude --settings (hooks)", "Opus · Sonnet · Haiku"],
)
box(1020, 266, 220, 96, "ext", "🟢 Codex", ["codex -c notify=…", "astra · sol · luna"])
box(1020, 392, 220, 96, "ext", "🦙 Ollama", ["local model, free", "via Codex or plain chat"])
box(
    1020,
    590,
    220,
    BH,
    "ext",
    "📁 Your repo",
    ["code + shared notes", "+ checkpoint commits"],
    "git",
)

# arrows
arrow([(250, 192), (C1, 192)], "runs", 276, 184)
arrow(
    [(C1 + BW / 2, R1 + BH), (C1 + BW / 2, R2)],
    "1 · usage?",
    C1 + BW / 2 + 8,
    R1 + BH + 28,
    anchor="start",
)
arrow([(C1 + BW, 192), (C2, 192)])
arrow([(C1 + BW, R2 + 52), (C2, R2 + 52)], "2", C1 + BW + 19, R2 + 44)
arrow([(C2 + BW / 2, R1 + BH), (C2 + BW / 2, R2)])
arrow(
    [(C3 + BW / 2, R1 + BH), (C3 + BW / 2, R2)],
    "flags",
    C3 + BW / 2 + 8,
    R1 + BH + 28,
    anchor="start",
)
arrow([(C1 + BW / 2, R3), (C1 + BW / 2, R2 + BH)])
arrow([(250, R3 + 52), (C1, R3 + 52)], "reads", 276, R3 + 44)
arrow(
    [(C2 + BW / 2, R3), (C2 + BW / 2, R2 + BH)],
    "server ready",
    C2 + BW / 2 + 8,
    R3 - 12,
    anchor="start",
)
arrow([(C3 + BW, R2 + 52), (1020, R2 + 52)], "3 · opens", 980, R2 + 44)
arrow([(1020, R3 + 52), (C3 + BW, R3 + 52)], "4 · after", 982, R3 + 40)
add(f'<text x="980" y="{R3 + 76}" class="a" text-anchor="middle">each reply</text>')
arrow(
    [(C3 + BW / 2, R3 + BH), (C3 + BW / 2, R4)],
    "checkpoint",
    C3 + BW / 2 + 8,
    R4 - 12,
    anchor="start",
)
arrow([(C3, R4 + 52), (C2 + BW, R4 + 52)])
arrow([(C3 + BW, R4 + 52), (1020, R4 + 52)], "commit", 990, R4 + 44)
arrow([(1180, 488), (1180, R4)], "edit code", 1188, 560, anchor="start")
# coming soon links
arrow(
    [(C1 + 150, 760), (C1 + 150, 722), (C3 + BW / 2, 722), (C3 + BW / 2, R4 + BH)],
    dashed=True,
    color="#9aa0a6",
)
arrow([(250, 908), (C1, 908)], dashed=True, color="#9aa0a6")
arrow([(C3 + BW, 940), (1272, 940), (1272, 440), (1240, 440)], dashed=True, color="#9aa0a6")
arrow([(C1 + BW / 2, R3 + BH), (C1 + BW / 2, R4)])
arrow([(C2, R4 + 52), (C1 + BW, R4 + 52)])
add("</svg>")
Path(sys.argv[1]).write_text("\n".join(out), encoding="utf-8")
