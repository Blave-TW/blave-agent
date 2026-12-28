"""lib/drawings.py: is what the rule draws like what the user drew? Every kind of drawing, drawn the way people do.

The drawings are made up here on public bars (their turns found by a zigzag of its own, ends a little off, run on, into
the future, or touching one turn only), with fixed seeds. What the rule draws is measured from scratch, with the lines the
strategy itself gets from `use`, against the limits in lib/drawings.py: LIKE of the picture's height for a line,
CHANNEL_OFF of its size for a shape. The dates of the drawing are no measure: a line that is matched swing by swing
exists only from its last swing + k bars on.

Run: cd blave-agent && .venv/bin/python tests/check_drawings_alike.py
"""
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from _drawings_made import LINES, MARKETS, SHAPES, Gen
from lib import drawings as D

N = int(os.environ.get("ALIKE_N", 100))


# ── what the strategy draws with `use` ────────────────────────────────────────
def on(q, n):
    return q[0][1] + (q[1][1] - q[0][1]) * (np.asarray(n, float) - q[0][0]) / (q[1][0] - q[0][0])


def lines_of(df, use):
    """(line under the lows, line over the highs) exactly as the strategy gets them."""
    return D.rule_lines(df, use)


def off_line(frames, drawn, a, e, since, last):
    """Closest line the rule stood on in since..last, carried to the two drawn ends: its gap at the worse one."""
    ids, best = frames[0]["id"].to_numpy(), np.inf
    for i in set(ids[since:last + 1]) - {0}:
        z = since + int(np.flatnonzero(ids[since:last + 1] == i)[0])
        best = min(best, max(abs(f["line"].iat[z] + f["slope"].iat[z] * (q - z) - on(d, q)) for f, d in zip(frames, drawn) for q in (a, e)))
    return best


def off(df, d, m, got):
    """How far the rule is from the drawing → in parts of the limit that applies to it."""
    use, kind, T, pos = got["use"], d["kind"], len(df) - 1, D._positions(D._naive(df), d["points"])
    a, e = max(0, min(i for i, _ in pos)), min(T, max(i for i, _ in pos))
    if kind in ("trend", "level", "zone"):
        if kind != "trend":
            a, e = max(0, T - 1000), T
            pos = [(a, got["price"]), (e, got["price"])]
        f = lines_of(df, use)[use["SIDE"] == "high"]
        limit = D.LIKE * D._height(df, D._positions(D._naive(df), d["points"]))
        if kind != "trend":
            limit = max(limit, use.get("TOL_BARS", D.LEVEL_BARS) * max(float(np.median((df["High"] - df["Low"]).iloc[q:])) for q in (-1001, -201)), got["tol"] * got["price"])
        now = (e, min(T, e + use["SWING_K"])) if use["KIND"] == "slope" and kind == "trend" else (a, T)
        return off_line([f], [pos], a, max(e, a + 1), *now) / limit
    if kind == "channel":
        return off_line(lines_of(df, use), D._edges(pos), a, e, a, T) / m["size"] / D.CHANNEL_OFF
    s, flip = -1.0 if use["DOWN"] else 1.0, D._flip(df) if use["DOWN"] else df
    opt = dict(use["OPTIONS"])
    if use["DOWN"] and opt.get("slopes"):
        opt["slopes"] = tuple(-q for q in opt["slopes"][::-1])
    recs = [f for _, f in D._records(flip, D.FIGURES[kind][0], use["SWING_K"], use["LOOKBACK"], **opt) if f["at"][-1] >= a]
    if kind == "fib":
        level = m["end"] - 0.618 * (m["end"] - m["start"])
        gaps = [max(abs(s * f["stop"] - m["start"]), abs(s * f["goal"] - m["end"]), abs(s * f["line"][1] - level)) for f in recs]
    elif kind == "triangle":
        low, high = D._edges(pos)
        gaps = [max(abs(s * p + s * w * (n - i) - on(q, n)) for (i, p, w), q in zip((f["line"], f["lower"])[::1 if s > 0 else -1], (high, low)) for n, _ in q) for f in recs]
    else:
        ends = (df["Low"], df["High"]) if s > 0 else (df["High"], df["Low"])
        gaps = [max(abs(ends[i % 2].iat[q] - p) for i, (q, (_, p)) in enumerate(zip(f["at"], pos))) for f in recs]
    size = abs(pos[1][1] - pos[0][1]) if kind == "fib" else max(p for _, p in pos) - min(p for _, p in pos) if kind != "triangle" else m["size"]
    return min(gaps, default=np.inf) / size / D.CHANNEL_OFF


def keeps_anchors(df, got):
    """Run over the whole history, does the strategy draw the very swings calibrate matched?"""
    use, want = got["use"], [int(D._naive(df).searchsorted(pd.Timestamp(q["bar"]))) for q in got["anchors"]]
    if use["KIND"] in ("trend", "channel"):
        f = lines_of(df, use)[use["SIDE"] == "high"]
        return bool(((f["a1"] == want[0]) & (f["a2"] == want[1])).any())
    opt = dict(use["OPTIONS"])
    if use["DOWN"] and opt.get("slopes"):
        opt["slopes"] = tuple(-q for q in opt["slopes"][::-1])
    return any(list(f["at"]) == want for _, f in D._records(D._flip(df) if use["DOWN"] else df, D.FIGURES[use["KIND"]][0], use["SWING_K"], use["LOOKBACK"], **opt))


def shape_off(df, d, got):
    """How far the turns the strategy draws are from the drawn ones as a shape: in bars, and in where each stands between the lowest and the
    highest of its own figure → in parts of a sixteenth of the drawing's length (three bars at least), and of 35% of the height."""
    pos, at = D._positions(D._naive(df), d["points"]), [int(D._naive(df).searchsorted(pd.Timestamp(q["bar"]))) for q in got["anchors"]]
    share = lambda v: (np.array(v, float) - min(v)) / (max(v) - min(v))
    away = max(abs(q - i) for q, (i, _) in zip(at, pos)) / max(3, (pos[-1][0] - pos[0][0]) // 16)
    return max(away, np.abs(share([q["price"] for q in got["anchors"]]) - share([p for _, p in pos])).max() / 0.35)


def on_it(df, d):
    """How far from a level (the middle of a rectangle) still is it, in price: 5% of the height of its picture, inside the rectangle,
    or half a usual bar. Worked out here, with its own numbers, never the program's."""
    at, ps = [int(df.index.searchsorted(pd.Timestamp(p["time"]), side="right")) - 1 for p in d["points"]], [p["price"] for p in d["points"]]
    room = max(20, (max(at) - min(at)) // 3)
    seen = df.iloc[max(0, min(at) - room):max(max(at) + room, min(at) + 60)]
    bar = max(float((df["High"] - df["Low"]).iloc[-n:].median()) for n in (201, 1001))
    return max(0.05 * (seen["High"].max() - seen["Low"].min()), (max(ps) - min(ps)) / 2, 0.5 * bar) * (1 + 1e-9)


bad, clear_of = 0, []       # clear_of: what each drawing was called, and how many bar heights off the swings its rule runs


def t(name, ok, got=None):
    global bad
    bad += not ok
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"  got: {got!r}"), flush=True)


table = {}
for kind in LINES + SHAPES:
    rng, got_n, tries = np.random.default_rng([7, sum(map(ord, kind))]), 0, 0
    gens = [Gen(df, rng, hand) for df in MARKETS.values() for hand in ("careful", "sloppy")]
    row = table[kind] = {"same": [], "similar": [], "clear": [], "far": [], "elsewhere": [], "lost": [], "moved": [], "anew": [], "none": [], "today": [], "last": [], "eye": [], "later": []}
    while got_n < N and tries < 60 * N:
        tries += 1
        g = gens[tries % len(gens)]
        made = g.make(kind)
        if made is None:
            continue
        got_n += 1
        d, m = made
        df = g.df.iloc[:m["T"] + 1]
        c = D.calibrate(df, d)
        if not c["use"]:
            row["none"].append(c["why"])
            continue
        # a line drawn clear of the swings is matched by moving the rule: counted apart, any line near them would pass
        clear_of.append((c["like"], abs(c["use"].get("OFFSET", 0.0))))
        # a level the rule came as close to as before, but goes by another one on the last bar: no longer called similar
        once = "now" in c and "gap_ends" not in c
        if kind in ("double", "shoulders", "flag") and c["moved"]:       # drawn beside the wicks: matched by its shape, so its distance in price is no measure
            row["eye"].append(shape_off(df, d, c))
            row["later"] += [k for k in range(3, 28) if (b := D._figure_at(df, {**c, "options": {q: v for q, v in c["options"].items() if q != "size"}}, k, c["lookback"])) is not None and str(D._naive(df)[b]) < c["drawn_at"]]
            row["lost"] += [] if keeps_anchors(df, c) else [c["use"]]
            continue
        row["clear" if c["use"].get("OFFSET") else "elsewhere" if once else c["like"]].append(off(df, d, m, c))
        if d["kind"] in ("level", "zone") and c["like"] == "similar":
            ln = lines_of(df, c["use"])[c["use"]["SIDE"] == "high"]
            row["today" if ln["id"].iloc[-1] > 0 else "last"].append(abs(float(ln["line"][ln["id"] > 0].iloc[-1]) - c["price"]) <= on_it(df, d))
        if c["k"] and c["use"]["KIND"] == d["kind"] and not keeps_anchors(df, c):
            row["lost"].append(c["use"])
        if d["kind"] == "trend":             # the same line drawn where it means nothing
            up = rng.choice([1, -1]) * rng.uniform(0.1, 0.3) * D._height(df, D._positions(D._naive(df), d["points"]))
            away = dict(d, points=[dict(p, price=p["price"] + up) for p in d["points"]])
            row["moved"].append(off(df, away, m, c) <= 1)
            anew = D.calibrate(df, away)
            clear_of.append((anew["like"], abs((anew["use"] or {}).get("OFFSET", 0.0))))
            row["anew"].append(anew["like"] if not (anew["use"] or {}).get("OFFSET") else "clear")
    share = lambda values, limit: np.mean([v <= limit for v in values]) if values else 1.0
    t(f"{kind}: whatever is drawn is tested, with a word on how alike it is", got_n == N and not row["none"], (got_n, row["none"][:3]))
    t(f"{kind}: matched swing by swing → the strategy draws those very swings, always", not row["lost"], row["lost"][:2])
    t(f"{kind}: moved clear of the swings only a little, and then it is the drawn line", share(row["clear"], 1.02) >= 0.98, sorted(row["clear"])[-3:])
    t(f"{kind}: called similar only when it is", share(row["similar"], 1.02) >= 0.98, sorted(row["similar"])[-3:])
    t(f"{kind}: a level called similar is the one the rule goes by now", all(row["today"]), row["today"].count(False))
    t(f"{kind}: …or, with none now, the last one it had", all(row["last"]), row["last"].count(False))
    t(f"{kind}: with those it goes by at other times, still that close", share(row["similar"] + row["elsewhere"], 1.02) >= 0.98, sorted(row["elsewhere"])[-3:])
    t(f"{kind}: matched by its shape → its turns are at the drawn ones, as high to each other as they are", all(q <= 1 for q in row["eye"]) and (not row["eye"] or kind in ("double", "shoulders", "flag")), sorted(row["eye"])[-3:])
    t(f"{kind}: …by the setting that knows it first", not row["later"], row["later"])
    if kind in SHAPES and row["same"]:
        t(f"{kind}: matched ones are within {D.CHANNEL_OFF:.0%} of its size", share(row["same"], 1) >= (0.90 if kind in ("channel", "triangle") else 0.98), sorted(row["same"])[-5:])
    if os.environ.get("ALIKE_TABLE"):
        print(kind, {k: len(v) for k, v in row.items() if k not in ("moved", "anew")}, "read anew when moved", {k: row["anew"].count(k) for k in ("same", "similar", "clear", "far", None)}, set(row["none"]), "moved", np.mean(row["moved"] or [0]).round(3), "same p95", np.round(np.percentile(row["same"] or [0], [50, 95, 100]), 2),
              "similar", np.round(np.percentile(row["similar"] or [0], [50, 95, 100]), 2), "far", np.round(np.percentile(row["far"] or [9], [0, 5, 50]), 2), flush=True)

between = [like for like, away in clear_of if 1.5 < away <= 3.0]
t("more than 1.5 bar heights clear of the swings is never called similar, and is still tested", len(between) > 20 and "similar" not in between, (len(between), between.count("similar")))
every = lambda col: [v for kind in LINES for v in table[kind][col]]
same, moved = every("same"), every("moved")
t("lines matched swing by swing: 95 in 100 within 8% of the picture's height", len(same) > 100 and np.mean([v <= 0.08 / D.LIKE for v in same]) >= 0.95, sorted(same)[-12:])
# keeps the limit honest: a looser one would let any line pass
t("the same lines moved 10-30% of the height off: at most 5 in 100 pass", len(moved) > 400 and np.mean(moved) <= 0.05, np.mean(moved))
t("read anew, a line moved off its swings is mostly told apart: at most 20 in 100 pass for one drawn on them", np.mean([v in ("same", "similar") for v in every("anew")]) <= 0.20, np.mean([v in ("same", "similar") for v in every("anew")]))
alike = {kind: (len(r["same"]) + len(r["eye"]) + len(r["similar"]) + len(r["elsewhere"])) / N for kind, r in table.items()}
least = {"rise_lows": 0.7, "fall_highs": 0.7, "rise_highs": 0.6, "fall_lows": 0.7, "flat_highs": 0.65, "flat_lows": 0.65, "one_touch": 0.4, "level": 0.85, "zone": 0.85,
         "channel": 0.75, "triangle": 0.35, "fib_up": 0.75, "fib_down": 0.75, "double": 0.2, "shoulders": 0.2, "flag": 0.1}
if N == 100:
    t("a horizontal line in 60 of 100, a rectangle in 70, is the one the rule goes by now", len(table["level"]["today"]) >= 60 and len(table["zone"]["today"]) >= 70, [len(table[q]["today"]) for q in ("level", "zone")])
    t("how often the rule is like the drawing does not get worse", all(alike[q] >= least[q] for q in least), alike)
print("levels the rule goes by now:", " ".join(f"{q} {len(table[q]['today']) / N:.0%} (none now, theirs the last: {len(table[q]['last']) / N:.0%})" for q in ("level", "zone")))
print("alike:", " ".join(f"{k} {v:.0%}+{len(table[k]['clear'])}" for k, v in alike.items()), "(+ those drawn clear of the swings)")
print("ok" if not bad else "FAILED", bad)
sys.exit(1 if bad else 0)
