"""Mixed format: the layouts, as data. layout.py tries them, and parts.py and kinds.py draw what goes in each box.

A shot says where each person's head goes and which box each part of the page gets. Boxes are parts of the frame's
content area (0 to 1, from its top left), and an empty box gives its room to its neighbours. A shot may be mirrored,
which never counts as another layout. Heads are measured against the short side of the frame, so a size means the same
in both shapes: 0.28 or more is a close-up and under 0.18 is a wide view. `chest` shots put words across a person's
body, so no page with source text may use them.
"""
from __future__ import annotations

from dataclasses import dataclass

Area = tuple[float, float, float, float]
Tree = str | tuple                        # a part's name, or ("v" or "h", weight, tree, weight, tree, ...)
CLOSE, MEDIUM = 0.28, 0.18


def V(*parts: float | Tree) -> Tree:
    return ("v", *parts)


def H(*parts: float | Tree) -> Tree:
    return ("h", *parts)


@dataclass(frozen=True)
class Spot:
    """Where one person goes. Their head is as large as it can be between `least` and `most`. `x` is its middle, and
    nothing of them rises above `top`. `full` shows them to the shoes, and everyone else ends behind furniture."""
    most: float
    least: float
    x: float
    top: float
    full: bool = False
    back: bool = False                    # behind the other person


@dataclass(frozen=True)
class Shot:
    """`how` picks the way the main part is drawn, and `title` the paper under the title."""
    name: str
    areas: tuple[tuple[Area, Tree], ...]
    spots: tuple[Spot, ...] = ()
    how: str = ""
    title: str = "poster"
    items: tuple[int, int] = (0, 9)       # fewest and most things beside the main part
    chest: bool = False


def _leaves(tree: Tree) -> set[str]:
    return {tree} if isinstance(tree, str) else set().union(*(_leaves(t) for t in tree[2::2]))


def parts(shot: Shot) -> set[str]:
    """Every part this shot has a box for."""
    return set().union(*(_leaves(t) for _, t in shot.areas))


def boxes(tree: Tree, box: tuple, have: set[str], flip: bool, gap: float) -> dict[str, tuple]:
    """The box of every part that is on the page. The ones that are not give up their room."""
    if isinstance(tree, str):
        return {tree: box} if tree in have else {}
    kept = [(w, t) for w, t in zip(tree[1::2], tree[2::2]) if _leaves(t) & have]
    if not kept:
        return {}
    down, out = tree[0] == "v", {}
    if flip and not down:
        kept.reverse()
    x, y, w, h = box
    each = ((h if down else w) - gap * (len(kept) - 1)) / sum(k for k, _ in kept)
    at = y if down else x
    for k, t in kept:
        out.update(boxes(t, (x, at, w, k * each) if down else (at, y, k * each, h), have, flip, gap))
        at += k * each + gap
    return out


# ---------------------------------------------------------------- one person, in four views
def _solo(vertical: bool, main: Tree, extra: Tree, source: bool = False, how: str = "") -> list[Shot]:
    """The same content with a person shown four ways. With source text, they stand well clear of its card."""
    if vertical:
        views = [("over the head", (0, 0, 1, .50), (0, .57, .34, .43), Spot(.40, .26, .70, .55)),
                 ("beside", (0, 0, .55, .64), (0, .70, .50, .30), Spot(.34, .22, .84, .24)),
                 ("wide", (0, 0, 1, .50), (.42, .56, .58, .44), Spot(.17, .09, .18, .54, full=True))]
        chest = ("chest", (0, .64, 1, .36), (0, 0, .31, .60), Spot(.40, .30, .69, 0))
        calm = ("low", (0, 0, 1, .62), (.50, .70, .50, .28), Spot(.26, .15, .25, .68))
    else:
        views = [("beside", (.42, 0, .58, .64), (.42, .70, .58, .30), Spot(.46, .32, .16, 0)),
                 ("over the head", (0, 0, 1, .46), (0, .54, .56, .46), Spot(.40, .24, .82, .52)),
                 ("wide", (.25, 0, .75, .66), (.32, .72, .60, .28), Spot(.20, .09, .09, .24, full=True))]
        chest = ("chest", (.05, .63, .90, .37), (0, 0, .28, .58), Spot(.44, .32, .58, 0))
        calm = ("between", (0, .04, .50, .92), (.82, .10, .18, .80), Spot(.38, .24, .66, .14))
    return [Shot(name, ((a, main), (b, extra)), (spot,), how, chest=name == "chest")
            for name, a, b, spot in [*views, calm if source else chest]]


def _duo(vertical: bool, main: Tree, extra: Tree) -> list[Shot]:
    """The same content with two people, in four views."""
    if vertical:
        rows = [("near and far", (0, 0, 1, .38), (.60, .40, .40, .16), (Spot(.36, .26, .27, .41),
                                                                        Spot(.22, .13, .82, .58, back=True))),
                ("face to face", (0, 0, 1, .36), (.36, .76, .28, .24), (Spot(.28, .18, .20, .40),
                                                                        Spot(.28, .18, .82, .40))),
                ("high and low", (0, 0, .52, .48), (0, 0, 0, 0), (Spot(.34, .24, .30, .52),
                                                                      Spot(.24, .15, .80, .10, back=True))),
                ("wide", (0, 0, 1, .42), (.68, .62, .32, .38), (Spot(.16, .09, .16, .47, full=True),
                                                                Spot(.16, .09, .48, .47, full=True)))]
    else:
        rows = [("near and far", (.40, 0, .60, .42), (.42, .50, .24, .50), (Spot(.46, .30, .16, 0),
                                                                            Spot(.26, .14, .84, .48, back=True))),
                ("face to face", (.32, 0, .36, .56), (.36, .62, .28, .38), (Spot(.40, .24, .15, .12),
                                                                            Spot(.40, .24, .85, .12))),
                ("side by side", (0, 0, .42, .62), (0, .68, .42, .32), (Spot(.38, .24, .60, .16),
                                                                        Spot(.30, .18, .88, .30, back=True))),
                ("wide", (.36, 0, .64, .60), (.70, .64, .30, .36), (Spot(.19, .09, .08, .26, full=True),
                                                                    Spot(.19, .09, .27, .26, full=True)))]
    out = []
    for name, a, b, spots in rows:
        areas = ((a, main), (b, extra)) if b[2] else ((a, V(2, main, 1, extra)),)
        out.append(Shot(name, areas, spots))
    return out


def _page(name: str, *areas: tuple[Area, Tree], **more) -> Shot:
    return Shot(name, areas, **more)


def _main(name: str, tree: Tree, how: str = "", **more) -> Shot:
    """One tree over the whole content area."""
    return Shot(name, (((0, 0, 1, 1), tree),), how=how, **more)


def _table(v: bool) -> dict[str, list[Shot]]:
    talk = V(1.1, "text", 1, "ask")
    with_text = V(1, "text", 2.7, "main")
    out = {
        "skit": _solo(v, talk, "items") + _duo(v, talk, "items"),
        "headline": _solo(v, "main", "items"),
        "document": _solo(v, "main", V(1, "text", 1.3, "items") if not v else "text", source=True),
        "number": _solo(v, "main", "items") + _solo(v, "main", "items", source=True)[3:],
        "compare": _solo(v, V(1, "text", 2.3, "main"), "items", source=True, how="side"),
        "checklist": _solo(v, with_text, "items") + _solo(v, with_text, "items", source=True)[3:],
        "peak": _solo(v, "main", "items"),
        "close": _solo(v, V(2, "main", 1, "ask"), "items") + _duo(v, V(2, "main", 1, "ask"), "items")}
    if v:
        out["headline"] += [
            _page("over a thing", ((0, 0, 1, .42), "main"), ((.12, .46, .88, .54), "items"), items=(1, 1)),
            _page("under a thing", ((0, 0, .86, .50), "items"), ((0, .56, 1, .44), "main"), items=(1, 1))]
        out["document"] += [
            _main("title over card", V(1, "text", 2.8, "main")),
            _main("card over title", V(2.6, "main", 1, "text")),
            _page("off-centre", ((0, 0, .62, .24), "text"), ((.08, .32, .92, .66), "main")),
            _page("with a thing", ((0, 0, 1, .52), "main"), ((0, .60, .46, .38), "text"),
                  ((.54, .60, .46, .40), "items"), items=(1, 1))]
        out["number"] += [
            _page("over a thing", ((0, 0, 1, .50), "main"), ((.10, .57, .90, .43), "items"), items=(1, 1)),
            _page("under a thing", ((0, 0, .86, .46), "items"), ((0, .54, 1, .46), "main"), items=(1, 1)),
            _page("alone", ((0, .06, 1, .86), "main"), items=(0, 0)),
            _page("alone low", ((.06, .34, .94, .64), "main"), items=(0, 0))]
        out["compare"] += [
            _main("side by side", V(1, "text", 2.8, "main"), "side"),
            _main("title under", V(2.5, "main", 1, "text"), "side"),
            _main("one over the other", V(1, "text", 3.6, "main"), "stack"),
            _main("stepped", V(.8, "text", 3.6, "main"), "stagger")]
        out["checklist"] += [
            _main("on a sheet", V(1, "text", 3.4, "main"), "sheet"),
            _main("in strips", V(1, "text", 3.4, "main"), "strips"),
            _main("title under", V(3.2, "main", 1, "text"), "strips"),
            _main("stepped", V(1, "text", 3.4, "main"), "stagger")]
        out["peak"] += [
            _page("over a thing", ((0, 0, 1, .46), "main"), ((.10, .52, .90, .48), "items"), items=(1, 1)),
            _page("alone", ((0, .14, 1, .72), "main"), items=(0, 0))]
        out["metaphor"] = [
            _page("big thing", ((0, 0, 1, .17), "text"), ((0, .20, 1, .52), "i0"), ((0, .76, 1, .24), "items")),
            _page("thing low", ((0, 0, 1, .24), "items"), ((0, .28, .62, .16), "text"), ((.04, .47, .96, .53), "i0")),
            _page("thing beside", ((0, 0, .70, .20), "text"), ((0, .25, .62, .75), "i0"),
                  ((.67, .25, .33, .75), "items")),
            _page("title under", ((.10, 0, .90, .54), "i0"), ((0, .58, 1, .20), "items"), ((0, .82, 1, .18), "text"))]
        out["bars"] = [_main("standing", V(1, "text", 3.6, "main"), "up"),
                       _main("lying", V(3.2, "main", 1, "text"), "right"),
                       _page("tall", ((0, 0, .56, .26), "text"), ((0, .30, 1, .70), "main"), how="up", title="block"),
                       _main("lying under title", V(1.3, "text", 3.4, "main"), "right")]
        out["line"] = [_main("title over", V(1, "text", 3.4, "main"), "sheet"),
                       _main("title under", V(3.4, "main", 1, "text"), "bare"),
                       _page("big title", ((0, 0, .80, .36), "text"), ((0, .41, 1, .59), "main"), how="sheet")]
        out["waffle"] = [_page("squares first", ((0, 0, 1, .60), "grid"), ((0, .66, 1, .34), "main")),
                         _page("figure first", ((0, 0, 1, .50), "main"), ((0, .56, 1, .44), "grid")),
                         _page("tower", ((0, 0, .36, 1), "grid"), ((.44, .22, .56, .56), "main"), how="tall")]
        out["timeline"] = [_main("down", V(1, "text", 4.4, "main"), "down"),
                           _main("zigzag", V(1, "text", 4.6, "main"), "zigzag"),
                           _main("stairs", V(4.4, "main", 1, "text"), "stairs")]
        out["steps"] = [_main("rows", V(1, "text", 4.2, "main"), "rows"),
                        _main("climbing", V(4.4, "main", 1, "text"), "climb"),
                        _main("zigzag", V(1, "text", 4.2, "main"), "zigzag")]
        out["chapter"] = []
        return out
    out["headline"] += [
        _page("over a thing", ((0, 0, 1, .42), "main"), ((.30, .48, .70, .52), "items"), items=(1, 1)),
        _page("beside a thing", ((0, .05, .56, .90), "main"), ((.60, 0, .40, 1), "items"), items=(1, 1))]
    out["document"] += [
        _main("beside title", H(2.1, "main", 1, V(1, "text", 1.3, "items"))),
        _main("title over", V(1, "text", 3.2, "main")),
        _page("off-centre", ((0, .05, .34, .50), "text"), ((.40, .10, .60, .85), "main")),
        _page("with a thing", ((0, 0, .60, .62), "main"), ((0, .70, .60, .30), "text"), ((.66, 0, .34, 1), "items"),
              items=(1, 1))]
    out["number"] += [
        _page("beside a thing", ((0, .05, .56, .90), "main"), ((.60, 0, .40, 1), "items"), items=(1, 1)),
        _page("over a thing", ((0, 0, .72, .56), "main"), ((.50, .60, .50, .40), "items"), items=(1, 1)),
        _page("alone", ((.10, .06, .80, .88), "main"), items=(0, 0)),
        _page("alone low", ((0, .30, .64, .68), "main"), items=(0, 0))]
    out["compare"] += [
        _main("side by side", V(1, "text", 3.2, "main"), "side"),
        _main("title beside", H(1, "text", 2.6, "main"), "side"),
        _main("one over the other", H(1, "text", 2.2, "main"), "stack"),
        _main("stepped", V(1, "text", 3.6, "main"), "stagger")]
    out["checklist"] += [
        _main("on a sheet", V(1, "text", 3.4, "main"), "sheet"),
        _main("title beside", H(1, "text", 2, "main"), "strips"),
        _main("title under", V(3.2, "main", 1, "text"), "strips"),
        _main("stepped", H(1, "text", 2, "main"), "stagger")]
    out["peak"] += [
        _page("beside a thing", ((0, .05, .58, .90), "main"), ((.62, 0, .38, 1), "items"), items=(1, 1)),
        _page("alone", ((.06, .08, .88, .84), "main"), items=(0, 0))]
    out["metaphor"] = [
        _page("thing beside", ((0, 0, .46, 1), "i0"), ((.50, 0, .50, .28), "text"), ((.50, .34, .50, .66), "items")),
        _page("thing between", ((0, 0, .28, .34), "text"), ((.30, 0, .40, 1), "i0"), ((.73, .05, .27, .90), "items")),
        _page("big thing", ((0, 0, 1, .18), "text"), ((0, .22, .66, .78), "i0"), ((.69, .22, .31, .78), "items"))]
    out["bars"] = [_main("standing", V(1, "text", 3.8, "main"), "up"),
                   _main("lying", H(1, "text", 2.4, "main"), "right"),
                   _main("standing beside title", H(2.4, "main", 1, "text"), "up")]
    out["line"] = [_main("title over", V(1, "text", 3.8, "main"), "sheet"),
                   _main("title beside", H(1, "text", 2.6, "main"), "bare"),
                   _main("title under", V(3.8, "main", 1, "text"), "sheet")]
    out["waffle"] = [_main("squares first", H(1, "grid", 1.15, "main")),
                     _main("figure over", V(1, "main", 1.3, "grid"), "flat"),
                     _page("tower", ((.06, 0, .22, 1), "grid"), ((.36, .12, .60, .76), "main"), how="tall")]
    out["timeline"] = [_main("across", V(1, "text", 4, "main"), "across"),
                       _main("zigzag", V(1, "text", 4.4, "main"), "zigzag"),
                       _main("title beside", H(1, "text", 2.8, "main"), "down")]
    out["steps"] = [_main("across", V(1, "text", 4, "main"), "across"),
                    _main("climbing", V(1, "text", 4.4, "main"), "climb"),
                    _main("title beside", H(1, "text", 2.4, "main"), "rows")]
    out["chapter"] = [_page("number beside", ((.03, .08, .70, .84), "main"), ((.77, .05, .23, .90), "items"),
                            how="side"),
                      _page("number over", ((.27, .05, .70, .90), "main"), ((.02, .10, .22, .80), "items"), how="over"),
                      _page("banner", ((0, .30, 1, .62), "main"), ((.70, 0, .28, .26), "items"), how="banner")]
    return out


SHOTS: dict[bool, dict[str, list[Shot]]] = {v: _table(v) for v in (True, False)}        # by "is it vertical?"
# a spare shot for thumbnail art: one person and one large thing
THUMB = Shot("thumbnail", (((.46, .06, .54, .94), "items"),), (Spot(.52, .30, .20, 0),))
# a comma in a saved layout means it is mirrored
assert not any("," in s.name for table in SHOTS.values() for shots in table.values() for s in shots)
