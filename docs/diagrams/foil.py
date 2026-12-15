"""Card-and-chip architecture diagrams as plain SVG, no dependencies.

Look: one light rounded panel, white cards with a soft shadow, red line icons
and connectors, a red status chip under each card. Style after the process flow
in github.com/turbra/acm-foil (Apache-2.0).
"""
from html import escape
import sys

RED, DARK, INK, GREY, LINE = "#ee0000", "#be0000", "#151515", "#6a6e73", "#c7c7c7"
SANS = "'Red Hat Display','Red Hat Text',Arial,sans-serif"
MONO = "'Red Hat Mono','Liberation Mono',Menlo,Consolas,monospace"

# Line icons, drawn in a box about 64 x 64.
ICONS = {
    "doc": "M6 0H42L58 16V64H6Z M42 0V16H58 M18 28H38 M18 40H46 M18 52H34",
    "screen": "M2 4H62V48H2Z M14 18H34 M14 32H48 M32 48V62 M22 62H42",
    "target": "M32 3A29 29 0 1 1 31.9 3Z M32 3V19 M32 45V61 M3 32H19 M45 32H61",
    "shield": "M32 0L60 12V34C60 50 48 60 32 66C16 60 4 50 4 34V12Z M20 33L29 42L45 24",
    "sync": "M56 24A26 26 0 0 0 10 20 M10 6V20H24 M8 40A26 26 0 0 0 54 44 M54 58V44H40",
    "label": "M4 6H34L60 32L34 58L4 28Z M18 18A3 3 0 1 1 17.9 18Z",
    "globe": "M32 3A29 29 0 1 1 31.9 3Z M3 32H61 M32 3C14 20 14 44 32 61 M32 3C50 20 50 44 32 61",
    "cluster": "M4 4H28V28H4Z M36 4H60V28H36Z M4 36H28V60H4Z M36 36H60V60H36Z",
    "server": "M2 6H62V28H2Z M2 36H62V58H2Z M12 17H30 M12 47H30 M50 17H52 M50 47H52",
    "chart": "M4 2V60H62 M14 46L28 30L40 38L58 12",
    "scale": "M4 60V44H18V60Z M26 60V28H40V60Z M48 60V10H62V60Z",
    "users": "M22 6A10 10 0 1 1 21.9 6Z M2 56C2 40 10 34 22 34C34 34 42 40 42 56 M46 10A8 8 0 0 1 46 26 M50 36C58 38 62 44 62 54",
    "database": "M6 12C6 -1 58 -1 58 12C58 25 6 25 6 12Z M6 12V52C6 65 58 65 58 52V12 M6 32C6 45 58 45 58 32",
    "lock": "M8 28H56V62H8Z M18 28V18C18 -2 46 -2 46 18V28 M32 40V50",
}


class Diagram:
    def __init__(self, width, height, title, desc):
        self.w, self.h, self.o = width, height, []
        self.lines, self.top = [], []
        self.title, self.desc = title, desc

    def _text(self, out, x, y, s, size, fill=INK, bold=False, anchor="start", font=SANS):
        out.append(f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" fill="{fill}" '
                   f'font-weight="{700 if bold else 400}" text-anchor="{anchor}">{escape(s)}</text>')

    def card(self, x, y, title, icon, lines, chip=None, step=None, w=364, h=196):
        """White card. Lines starting with ` are set in mono. Returns its edges."""
        o = self.o
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="#ffffff" '
                 f'stroke="{LINE}" stroke-width="1.4" filter="url(#shadow)"/>')
        self._text(o, x + w / 2, y + 42, title, 27, bold=True, anchor="middle")
        o.append(f'<path d="{ICONS[icon]}" transform="translate({x + 34} {y + 78})" fill="none" stroke="{RED}" '
                 'stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>')
        for i, s in enumerate(lines):
            mono = s.startswith("`")
            s = s.strip("`")
            size = 18 if mono else 21
            if len(s) * size * (0.6 if mono else 0.47) > w - 122 - 12:
                print(f"warning: text may overflow card '{title}': {s}", file=sys.stderr)
            self._text(o, x + 122, y + 92 + i * 33, s, size, font=MONO if mono else SANS)
        if chip:
            cx = x + w / 2
            o.append(f'<rect x="{cx - 129}" y="{y + h + 18}" width="258" height="44" rx="8" fill="#fafafa" '
                     f'stroke="{RED}" stroke-width="2"/>')
            self._text(o, cx, y + h + 46, chip, 18, DARK, True, "middle")
        if step:
            self.badge(x, y, step)
        return {"l": x, "r": x + w, "t": y, "b": y + h, "cx": x + w / 2, "cy": y + h / 2}

    def badge(self, x, y, n):
        self.top.append(f'<circle cx="{x}" cy="{y}" r="20" fill="{RED}" stroke="#fafafa" stroke-width="4"/>')
        self._text(self.top, x, y + 7.5, str(n), 21, "#ffffff", True, "middle")

    def link(self, d, dash=False, muted=False, arrow=True):
        """Connector. dash = only sometimes, muted = assumed or out of scope."""
        c, m = (GREY, "grey") if muted else (RED, "red")
        self.lines.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{2.4 if muted else 3.1}" '
                          f'stroke-linecap="round" stroke-linejoin="round"'
                          + (' stroke-dasharray="3 10"' if muted else ' stroke-dasharray="12 9"' if dash else "")
                          + (f' marker-end="url(#{m})"' if arrow else "") + "/>")

    def heading(self, x, y, s):
        self._text(self.o, x, y, s, 24, GREY, True)

    def note(self, x, y, s, anchor="start"):
        self._text(self.top, x, y, s, 18, GREY, anchor=anchor)

    def legend(self, x, y, items):
        """items: (text, kwargs for link)"""
        for s, kw in items:
            self.link(f"M{x} {y}H{x + 56}", **kw)
            self._text(self.top, x + 70, y + 6, s, 18, GREY)
            x += 70 + len(s) * 9 + 50

    def save(self, path):
        def mark(i, c):
            return (f'<marker id="{i}" markerWidth="16" markerHeight="16" refX="13" refY="8" orient="auto" '
                    f'markerUnits="userSpaceOnUse"><path d="M2 2L14 8L2 14Z" fill="{c}"/></marker>')
        head = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" '
                f'role="img" aria-label="{escape(self.desc)}">',
                '<defs><filter id="shadow" x="-8%" y="-12%" width="116%" height="132%"><feDropShadow dx="0" dy="8" '
                'stdDeviation="10" flood-color="#000000" flood-opacity="0.12"/></filter>'
                + mark("red", RED) + mark("grey", GREY) + "</defs>",
                f'<rect width="{self.w}" height="{self.h}" fill="#f7f7f7"/>',
                f'<rect x="24" y="28" width="{self.w - 48}" height="{self.h - 72}" rx="22" fill="#fafafa" '
                f'stroke="{LINE}" stroke-width="1.4" filter="url(#shadow)"/>']
        t = []
        self._text(t, self.w / 2, 100, self.title, 42, bold=True, anchor="middle")
        with open(path, "w") as f:
            f.write("\n".join(head + t + self.lines + self.o + self.top + ["</svg>"]) + "\n")
