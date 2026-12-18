"""The technology tree drawn like a normal tech tree: boxes joined by lines,
each technology on the left of the ones it unlocks.

Layout (computed once, the tree doesn't change during a game):
- Columns: by era and, inside each era, by depth (how many technologies of
  the same era it needs one after another). So lines always go right.
- A line that skips columns goes through "dummy" slots in the columns in
  between (a straight line where a box could be), so it never crosses boxes.
  Lines from the same technology share those slots.
- Rows: each column is sorted to put boxes next to what they need (a few
  passes of the barycenter method), then each box is placed as close as
  possible to the height of what it needs, so lines are mostly straight.
- Between two columns, the lines to each box turn in their own lane (a
  vertical channel), chosen so lanes of different boxes don't overlap.
"""

from __future__ import annotations

from functools import lru_cache

from rich.segment import Segment
from rich.style import Style
from textual.color import Color
from textual.geometry import Region, Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip

from engine import technology

CARD_W = 24          # box width (with its border)
CARD_H = 4           # border, name, status, border
SLOT_H = 5           # rows per slot: a box and a blank line
GAP = 9              # columns between two columns of boxes (the lines)
TOP = 2              # era names above
LEFT = 1

# Line directions of a cell (bits)
UP, DOWN, LEFT_, RIGHT = 1, 2, 4, 8
LINE_CHARS = {
    LEFT_ | RIGHT: "─", UP | DOWN: "│", LEFT_: "─", RIGHT: "─", UP: "│", DOWN: "│",
    DOWN | RIGHT: "╭", DOWN | LEFT_: "╮", UP | RIGHT: "╰", UP | LEFT_: "╯",
    UP | DOWN | RIGHT: "├", UP | DOWN | LEFT_: "┤", LEFT_ | RIGHT | DOWN: "┬",
    LEFT_ | RIGHT | UP: "┴", UP | DOWN | LEFT_ | RIGHT: "┼",
}


class _Node:
    def __init__(self, key, col: int, tech, source) -> None:
        self.key = key
        self.col = col
        self.tech = tech          # None for a dummy slot (a line going through)
        self.source = source      # technology the line comes from (itself if real)
        self.preds: list[_Node] = []
        self.succs: list[_Node] = []
        self.row = 0


class _Layout:
    def __init__(self) -> None:
        techs = technology.TECHNOLOGIES
        eras = list(technology.Era)
        depth: dict = {}

        def d(t) -> int:
            if t not in depth:
                same = [r for r in t.requires if r.era is t.era]
                depth[t] = 0 if not same else 1 + max(d(r) for r in same)
            return depth[t]

        keys = sorted({(eras.index(t.era), d(t)) for t in techs})
        col_of = {k: i for i, k in enumerate(keys)}
        self.n_cols = len(keys)
        self.col_era = [eras[k[0]] for k in keys]
        nodes: dict = {t: _Node(t, col_of[(eras.index(t.era), d(t))], t, t) for t in techs}
        # Segments between two nodes of neighbouring columns, with the
        # (from, to) technologies whose line uses them
        self.segments: dict[tuple, set] = {}
        for t in techs:
            for r in t.requires:
                prev = nodes[r]
                for c in range(nodes[r].col + 1, nodes[t].col):
                    key = ("dummy", r.name, c)
                    if key not in nodes:
                        nodes[key] = _Node(key, c, None, r)
                    self._link(prev, nodes[key], r, t)
                    prev = nodes[key]
                self._link(prev, nodes[t], r, t)
        self.nodes = list(nodes.values())
        self._order()
        self._place()
        self.x = [LEFT + c * (CARD_W + GAP) for c in range(self.n_cols)]
        self.width = self.x[-1] + CARD_W + 1
        self.height = TOP + (max(n.row for n in self.nodes) + 1) * SLOT_H
        self.has_succs = {n.tech for n in self.nodes if n.tech is not None and n.succs}
        self.cards = {n.tech: Region(self.x[n.col], self.y(n.row), CARD_W, CARD_H)
                      for n in self.nodes if n.tech is not None}

    def _link(self, u: _Node, v: _Node, source, target) -> None:
        key = (u.key, v.key)
        if key not in self.segments:
            self.segments[key] = set()
            u.succs.append(v)
            v.preds.append(u)
        self.segments[key].add((source, target))

    def _order(self) -> None:
        """Sort each column to keep boxes near the ones they're joined to."""
        order = {t: i for i, t in enumerate(technology.TECHNOLOGIES)}
        cols: list[list[_Node]] = [[] for _ in range(self.n_cols)]
        for n in sorted(self.nodes, key=lambda n: (order[n.source], n.tech is None)):
            cols[n.col].append(n)
        pos = {}

        def number():
            for col in cols:
                for i, n in enumerate(col):
                    pos[n] = i

        number()
        for _ in range(12):
            for c in range(1, self.n_cols):
                cols[c].sort(key=lambda n: sum(pos[p] for p in n.preds) / len(n.preds) if n.preds else pos[n])
                number()
            for c in range(self.n_cols - 2, -1, -1):
                cols[c].sort(key=lambda n: sum(pos[s] for s in n.succs) / len(n.succs) if n.succs else pos[n])
                number()
        self.cols = cols

    def _place(self) -> None:
        """Rows: each box as close as possible to the boxes it's joined to
        (left and right), keeping the column's order and one slot each.
        A few sweeps; each column is solved with _fit."""
        for col in self.cols:
            for i, n in enumerate(col):
                n.row = i
        for _ in range(8):
            for c in range(1, self.n_cols):
                self._fit(self.cols[c], lambda n: n.preds)
            for c in range(self.n_cols - 2, -1, -1):
                self._fit(self.cols[c], lambda n: n.succs)
        lowest = min(n.row for n in self.nodes)
        for n in self.nodes:
            n.row -= lowest

    @staticmethod
    def _fit(col: list, neighbours) -> None:
        """Rows for a column: as close as possible (least squares) to the
        average row of each node's neighbours, increasing by at least 1
        (isotonic regression with the pool adjacent violators algorithm on
        row - index, which must not decrease)."""
        want = []
        for i, n in enumerate(col):
            near = neighbours(n)
            target = sum(m.row for m in near) / len(near) if near else n.row
            want.append(target - i)
        blocks: list[list] = []   # [sum, count]
        for w in want:
            blocks.append([w, 1])
            while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
                total, count = blocks.pop()
                blocks[-1][0] += total
                blocks[-1][1] += count
        i, last = 0, None
        for total, count in blocks:
            value = round(total / count)
            for _ in range(count):
                row = value + i
                if last is not None and row <= last:
                    row = last + 1
                col[i].row = last = row
                i += 1

    @staticmethod
    def y(row: int) -> int:
        return TOP + row * SLOT_H

    def lanes(self, c: int) -> dict:
        """Lane (x) where the lines to each node of column c + 1 turn
        (computed once: the layout doesn't change)."""
        cache = self.__dict__.setdefault("_lanes_cache", {})
        if c not in cache:
            cache[c] = self._lanes(c)
        return cache[c]

    def _lanes(self, c: int) -> dict:
        groups: dict = {}
        for n in self.cols[c + 1]:
            ys = [p.row for p in n.preds if p.col == c]
            if ys and any(r != n.row for r in ys):
                groups[n] = (min(ys + [n.row]), max(ys + [n.row]))
        first = self.x[c] + CARD_W + 1
        count = GAP - 2
        used: list[list[tuple]] = [[] for _ in range(count)]
        result = {}
        # Longer spans first, spread over the lanes
        for n, (a, b) in sorted(groups.items(), key=lambda g: g[1][0] - g[1][1]):
            free = [i for i in range(count) if all(b < s or a > e for s, e in used[i])]
            lane = free[len(free) // 2] if free else min(range(count), key=lambda i: len(used[i]))
            used[lane].append((a, b))
            result[n] = first + lane
        return result


LAYOUT: _Layout | None = None


def layout() -> _Layout:
    global LAYOUT
    if LAYOUT is None:
        LAYOUT = _Layout()
    return LAYOUT


@lru_cache(maxsize=512)
def _style(color: str, bgcolor: str, bold: bool = False) -> Style:
    """Styles are shared: building one per cell made drawing slow."""
    return Style(color=color, bgcolor=bgcolor, bold=bold)


class TechTree(ScrollView, can_focus=True):
    """The whole tree, as one big drawing that scrolls both ways.
    Click a box (or move with the arrows) to choose it; Enter researches it.

    It's drawn once (a list of Strips, one per row) and only drawn again
    when something changes (choose, redraw); scrolling only crops those
    rows, so it stays fast (a widget with render() would build the whole
    drawing again on every repaint, e.g. each mouse move)."""

    BINDINGS = [
        ("up", "move(0, -1)", "Up"), ("down", "move(0, 1)", "Down"),
        ("left", "move(-1, 0)", "Left"), ("right", "move(1, 0)", "Right"),
        ("enter", "research", "Research"),
    ]


    class Chosen(Message):
        def __init__(self, tech) -> None:
            super().__init__()
            self.tech = tech

    class ResearchRequested(Message):
        pass

    def __init__(self, state, selected, **kwargs) -> None:
        super().__init__(**kwargs)
        self.state = state        # function: tech -> (state, status text)
        self.selected = selected
        self.lay = layout()
        self.virtual_size = Size(self.lay.width, self.lay.height)
        self._strips: list[Strip] | None = None

    def redraw(self) -> None:
        """Something changed (selection, research): draw it again."""
        self._strips = None
        self.refresh()

    def render_line(self, y: int) -> Strip:
        if self._strips is None:
            self._strips = self._build()
        scroll_x, scroll_y = self.scroll_offset
        row = y + scroll_y
        width = self.size.width
        if row >= len(self._strips):
            return Strip.blank(width, _style(self._colors()["fg"], self._colors()["bg"]))
        return self._strips[row].crop_extend(scroll_x, scroll_x + width, None)

    # ---------- Choosing ----------

    def choose(self, tech) -> None:
        self.selected = tech
        self.redraw()
        region = self.lay.cards[tech]
        self.scroll_to_region(region.grow((1, GAP, 1, GAP)), animate=False)
        self.post_message(self.Chosen(tech))

    def on_click(self, event) -> None:
        x, y = event.x + self.scroll_offset.x, event.y + self.scroll_offset.y
        for tech, region in self.lay.cards.items():
            if region.contains(x, y):
                self.choose(tech)
                return

    def action_move(self, dx: int, dy: int) -> None:
        here = self.lay.cards[self.selected]
        options = []
        for tech, region in self.lay.cards.items():
            if tech is self.selected:
                continue
            ddx, ddy = region.x - here.x, region.y - here.y
            if dx and ddx * dx > 0:      # a box on that side: nearest column, then nearest row
                options.append((abs(ddx), abs(ddy), tech))
            elif dy and ddx == 0 and ddy * dy > 0:
                options.append((abs(ddy), 0, tech))
        if options:
            self.choose(min(options, key=lambda o: (o[0], o[1]))[2])

    def action_research(self) -> None:
        self.post_message(self.ResearchRequested())

    # ---------- Drawing ----------

    def _colors(self) -> dict:
        cached = self.__dict__.get("_colors_cache")
        if cached:
            return cached
        theme = self.app.current_theme
        bg = Color.parse(theme.background or "#000000")
        fg = Color.parse(theme.foreground or "#ffffff")
        primary = Color.parse(theme.primary)
        colors = {
            "bg": bg.hex, "fg": fg.hex, "muted": fg.blend(bg, 0.55).hex,
            "line": fg.blend(bg, 0.7).hex, "success": theme.success or "#00ff00",
            "accent": theme.accent or "#ffff00", "primary": theme.primary,
            "secondary": theme.secondary or theme.primary,
            "card": Color.parse(theme.surface or theme.background).hex,
            "selected": primary.blend(bg, 0.7).hex,
        }
        self._colors_cache = colors
        return colors

    def _build(self) -> list[Strip]:
        lay, colors = self.lay, self._colors()
        W, H = lay.width, lay.height
        mask = [[0] * W for _ in range(H)]
        prio = [[0] * W for _ in range(H)]
        chars: list[list] = [[None] * W for _ in range(H)]   # fixed char and style
        sel = self.selected
        researched = {t for t in technology.TECHNOLOGIES if self.state(t)[0] == "researched"}

        def mark(x, y, bits, p):
            mask[y][x] |= bits
            prio[y][x] = max(prio[y][x], p)

        def hline(x1, x2, y, p):
            if x1 > x2:
                x1, x2 = x2, x1
            for x in range(x1, x2 + 1):
                mark(x, y, (LEFT_ if x > x1 else 0) | (RIGHT if x < x2 else 0) or (LEFT_ | RIGHT), p)

        def vline(x, y1, y2, p):
            if y1 > y2:
                y1, y2 = y2, y1
            for y in range(y1, y2 + 1):
                mark(x, y, (UP if y > y1 else 0) | (DOWN if y < y2 else 0), p)

        nodes = {n.key: n for n in lay.nodes}
        for c in range(lay.n_cols - 1):
            lanes = lay.lanes(c)
            gx0 = lay.x[c] + CARD_W
            gx1 = lay.x[c + 1] - 1
            for (uk, vk), pairs in lay.segments.items():
                u, v = nodes[uk], nodes[vk]
                if u.col != c:
                    continue
                p = 2 if any(sel in pair for pair in pairs) else (1 if u.source in researched else 0)
                yu, yv = lay.y(u.row) + 1, lay.y(v.row) + 1
                if yu == yv:
                    hline(gx0, gx1, yu, p)
                else:
                    xm = lanes[v]
                    hline(gx0, xm, yu, p)
                    mark(xm, yu, 0, p)
                    vline(xm, yu, yv, p)
                    hline(xm, gx1, yv, p)
                    # The corners join the horizontal and the vertical parts
                    mark(xm, yu, LEFT_, p)
                    mark(xm, yv, RIGHT, p)
                if v.tech is not None:
                    chars[yv][gx1] = ("▶", None)
        # Lines going through a column (dummy slots)
        for n in lay.nodes:
            if n.tech is None:
                pairs = set().union(*(lay.segments[(n.key, s.key)] for s in n.succs))
                p = 2 if any(sel in pair for pair in pairs) else (1 if n.source in researched else 0)
                hline(lay.x[n.col], lay.x[n.col] + CARD_W - 1, lay.y(n.row) + 1, p)

        line_colors = {0: colors["line"], 1: colors["success"], 2: colors["primary"]}
        base = _style(colors["fg"], colors["bg"])
        grid: list[list] = [[(" ", base)] * W for _ in range(H)]
        for y in range(H):
            for x in range(W):
                if not (chars[y][x] or mask[y][x]):
                    continue
                style = _style(line_colors[prio[y][x]], colors["bg"], prio[y][x] == 2)
                if chars[y][x]:
                    grid[y][x] = (chars[y][x][0], style)
                elif mask[y][x]:
                    grid[y][x] = (LINE_CHARS.get(mask[y][x], "┼"), style)

        # Era names above their columns
        start = 0
        for c in range(1, lay.n_cols + 1):
            if c == lay.n_cols or lay.col_era[c] is not lay.col_era[start]:
                x1, x2 = lay.x[start], lay.x[c - 1] + CARD_W - 1
                label = f" {lay.col_era[start].label} "
                width = x2 - x1 + 1
                band = ("─" * ((width - len(label)) // 2) + label).ljust(width, "─")
                for i, ch in enumerate(band):
                    style = _style(colors["accent"] if ch != "─" else colors["muted"], colors["bg"], ch != "─")
                    grid[0][x1 + i] = (ch, style)
                start = c

        # Boxes
        border_colors = {"researched": colors["success"], "researching": colors["accent"],
                         "available": colors["primary"], "locked": colors["muted"]}
        for tech, region in lay.cards.items():
            state, status = self.state(tech)
            border = colors["secondary"] if tech.is_final and state != "researched" else border_colors[state]
            bg = colors["selected"] if tech is sel else colors["card"]
            b = _style(border, bg, tech is sel)
            name_style = _style(colors["muted"] if state in ("locked", "researched") else colors["fg"], bg, True)
            status_style = _style(border if state != "locked" else colors["muted"], bg)
            x, y, w = region.x, region.y, region.width
            inner = w - 2
            name = tech.name if len(tech.name) <= inner else tech.name[:inner - 1] + "…"
            rows = [
                [("╭", b)] + [("─", b)] * inner + [("╮", b)],
                [("│", b)] + [(ch, name_style) for ch in name.ljust(inner)] + [("│", b)],
                [("│", b)] + [(ch, status_style) for ch in status.rjust(inner)[:inner]] + [("│", b)],
                [("╰", b)] + [("─", b)] * inner + [("╯", b)],
            ]
            for dy, row in enumerate(rows):
                for dx, cell in enumerate(row):
                    grid[y + dy][x + dx] = cell
            # Where the lines leave the box: ├ on its right border
            if tech in lay.has_succs:
                grid[y + 1][x + w - 1] = ("├", b)

        # One Strip per row, joining the cells of the same style
        strips = []
        for row in grid:
            segments, run, run_style = [], [], None
            for ch, style in row:
                if style is not run_style and run:
                    segments.append(Segment("".join(run), run_style))
                    run = []
                run_style = style
                run.append(ch)
            if run:
                segments.append(Segment("".join(run), run_style))
            strips.append(Strip(segments, W))
        return strips
