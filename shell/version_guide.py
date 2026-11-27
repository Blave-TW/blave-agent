"""The compare box's guide (canon strategy-versions §4 › 導讀, §9 › 比較端點回傳 `guide`).

Byte-identical in api/openclaw/version_guide.py and blave-agent/shell/version_guide.py: the web
compares through the api, the desktop's local view runs this file in its main process, and the
same two versions must split into the same parts on both. tests/fixtures/version_guide_cases.json
(same bytes in both repos) pins the results. Which changed line an item owns follows blave-agent
lib/strategy.py _changes / _claim, the reference. Standard library only.

A version blob may carry `base` (the version it was edited from) and `guide` (the agent's items,
each with the new-file `lines` and old-file `old_lines` it covers). Everything in a blob came off
the user's machine: every field is re-checked here, nothing is trusted to be the shape the lib
wrote.
"""

import ast
import difflib
import math
import unicodedata

MAX_ITEMS = 6           # lib GUIDE_MAX_ITEMS; a hand-edited 7th item's lines fall to `rest`
TITLE_MAX = 60          # lib GUIDE_TITLE_MAX — longer is cut, not refused
BODY_MAX = 200          # lib GUIDE_BODY_MAX
MAX_RANGES = 20         # lib GUIDE_MAX_RANGES
CONTEXT = 1             # unchanged lines shown around each part
CODE_MAX_LINES = 20000  # the compare's CODE_MAX_LINES: a file it would cut has no guide
LINES_MAX = 5000        # the compare's DIFF_MAX_LINES, over all parts of all groups
CHAIN_MAX = 30          # VERSIONS_KEEP: no walk can be longer than what is kept
# Characters of code: a blob is the user's own upload (4MB gz / 32MB raw allowed), and parsing and
# diffing thirty 1MB files takes the worker most of a minute. A real strategy file is tens of KB.
CODE_MAX_CHARS = 256 * 1024     # one version; longer has no guide
CHAIN_MAX_CHARS = 4 * 1024 * 1024   # every version the walk reads, together


def _meta_lines(code):
    """Line numbers of module-level VERSION_NOTE assignments — not a change to explain. A file
    that never spells the name is not parsed (most of the cost of a walk is ast.parse)."""
    if "VERSION_NOTE" not in code:
        return set()
    try:
        tree = ast.parse(code.lstrip("\ufeff"))
    except (SyntaxError, ValueError, RecursionError):
        return set()
    out = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "VERSION_NOTE" for t in node.targets):
            out.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return out


def _text(value, cap):
    """One line of plain text: control and format characters dropped, whitespace collapsed."""
    if not isinstance(value, str):
        return ""
    kept = "".join(c for c in value if c.isspace() or unicodedata.category(c)[0] != "C")
    return " ".join(kept.split())[:cap]


def _ranges(value, top):
    out = []
    for r in value[:MAX_RANGES] if isinstance(value, list) else ():
        if (isinstance(r, list) and len(r) == 2
                and all(isinstance(x, int) and not isinstance(x, bool) for x in r)
                and 1 <= r[0] <= r[1] <= top):
            out.append((r[0], r[1]))
    return out


def _items(raw, new_top, old_top):
    out = []
    for it in raw if isinstance(raw, list) else ():
        if len(out) == MAX_ITEMS:
            break
        title = _text(it.get("title"), TITLE_MAX) if isinstance(it, dict) else ""
        if title:
            out.append({"title": title, "body": _text(it.get("body"), BODY_MAX),
                        "lines": _ranges(it.get("lines"), new_top),
                        "old_lines": _ranges(it.get("old_lines"), old_top)})
    return out


def _claim(ops, old_meta, new_meta, items):
    """lib _claim over difflib's opcodes: an added line goes to the first item whose `lines` hold
    it; a deleted line to the first whose `old_lines` hold it, else to the one item owning every
    added line of the same opcode. Returns per item (deleted, added), and the unclaimed pair."""
    def owner(n, key):
        for k, it in enumerate(items):
            if any(s <= n <= e for s, e in it[key]):
                return k
        return None
    per = [(set(), set()) for _ in items]
    rest = (set(), set())
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        on_new = set()
        for j in range(j1 + 1, j2 + 1):
            if j not in new_meta:
                k = owner(j, "lines")
                on_new.add(k)
                (rest[1] if k is None else per[k][1]).add(j)
        implicit = next(iter(on_new)) if len(on_new) == 1 else None
        for i in range(i1 + 1, i2 + 1):
            if i not in old_meta:
                k = owner(i, "old_lines")
                k = implicit if k is None else k
                (rest[0] if k is None else per[k][0]).add(i)
    return per, rest


def _parts(a, b, ops, dels, adds):
    """Hunks marking only these changed lines: another part's deleted line is left out, its added
    line reads as unchanged — the new file with just this part's edits on it. Inside one opcode
    the deletions sit right before this part's first added line.
    [{b_start, lines: [[ctx|add|del, text], …]}]; b_start = new-file line of the first row
    (for a row that is a deletion, the line it sits before; the last line for a deletion at the
    end of the file)."""
    rows = []
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            rows.extend(("ctx", b[j], j) for j in range(j1, j2))
            continue
        cut = next((j for j in range(j1, j2) if j + 1 in adds), j1)
        rows.extend(("ctx", b[j], j) for j in range(j1, cut))
        rows.extend(("del", a[i], cut) for i in range(i1, i2) if i + 1 in dels)
        rows.extend(("add" if j + 1 in adds else "ctx", b[j], j) for j in range(cut, j2))
    marked = [k for k, r in enumerate(rows) if r[0] != "ctx"]
    out, k = [], 0
    while k < len(marked):
        first = last = marked[k]
        k += 1
        while k < len(marked) and marked[k] - last - 1 <= 2 * CONTEXT:
            last = marked[k]
            k += 1
        lo, hi = max(0, first - CONTEXT), min(len(rows), last + CONTEXT + 1)
        out.append({"b_start": min(rows[lo][2] + 1, max(len(b), 1)),
                    "lines": [[t, s] for t, s, _ in rows[lo:hi]]})
    return out


def _group(old_code, new_code, raw_items, old_meta, new_meta):
    """(items, rest) for one version against its base, or None when no item holds a changed line
    (an item that describes nothing in the diff is dropped — worse than no item)."""
    a, b = old_code.splitlines(), new_code.splitlines()
    if len(a) > CODE_MAX_LINES or len(b) > CODE_MAX_LINES:
        return None
    items = _items(raw_items, len(b), len(a))
    ops = difflib.SequenceMatcher(None, a, b).get_opcodes()
    per, rest = _claim(ops, old_meta, new_meta, items)
    out = [{"title": it["title"], "body": it["body"], "hunks": _parts(a, b, ops, d, ad)}
           for it, (d, ad) in zip(items, per) if d or ad]
    if not out:
        return None
    return out, (_parts(a, b, ops, *rest) if rest[0] or rest[1] else [])


def build(load, a, b):
    """The compare's `guide` for versions a → b: walk from b back along each blob's `base` to a,
    one group per version on the way, oldest first —
    {from, to, groups: [{n, at, base, items: [{title, body, hunks}], rest: [hunks]}]}.
    None (the box shows the plain diff) when the walk misses a, a version on it has no usable
    guide, a blob or its code is missing, a file is too long (lines or CODE_MAX_CHARS), the walk
    reads more than CHAIN_MAX_CHARS of code, or the parts run past LINES_MAX.
    `load(n)` → that version's blob (dict) or None. Each number is loaded once, each file parsed
    once, and only the two versions of the current step are held: the walk goes downward, so a
    version is done with once its base has been compared against it."""
    if any(isinstance(x, bool) or not isinstance(x, int) for x in (a, b)) or b <= a:
        return None
    blob, groups, n, total, chars, meta = load(b), [], b, 0, 0, None
    for _ in range(CHAIN_MAX):
        base = blob.get("base") if isinstance(blob, dict) else None
        if (isinstance(base, bool) or not isinstance(base, int) or not a <= base < n
                or not isinstance(blob.get("guide"), list)):
            return None
        prev = load(base)
        new_code, old_code = blob.get("code"), prev.get("code") if isinstance(prev, dict) else None
        if not isinstance(new_code, str) or not isinstance(old_code, str):
            return None
        chars += len(old_code) + (len(new_code) if meta is None else 0)
        if max(len(old_code), len(new_code)) > CODE_MAX_CHARS or chars > CHAIN_MAX_CHARS:
            return None
        new_meta = _meta_lines(new_code) if meta is None else meta
        meta = _meta_lines(old_code)   # the next step's new side
        got = _group(old_code, new_code, blob["guide"], meta, new_meta)
        if got is None:
            return None
        items, rest = got
        total += sum(len(h["lines"]) for it in items for h in it["hunks"])
        total += sum(len(h["lines"]) for h in rest)
        if total > LINES_MAX:
            return None
        at = blob.get("at")
        at = at if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) else None
        groups.append({"n": n, "at": at, "base": base, "items": items, "rest": rest})
        if base == a:
            return {"from": a, "to": b, "groups": groups[::-1]}
        blob, n = prev, base
    return None


if __name__ == "__main__":
    # The desktop's local view: `python -I -c <this file>`, stdin {"dir": versions dir, "a", "b"},
    # stdout {"guide": …} in ASCII (a Windows console encoding cannot garble it).
    import json
    import os
    import sys

    req = json.loads(sys.stdin.buffer.read().decode("utf-8"))

    def _load(n):
        try:
            with open(os.path.join(req["dir"], "v%d.json" % n), encoding="utf-8") as f:
                blob = json.load(f)
        except (OSError, ValueError):
            return None
        return {k: blob.get(k) for k in ("code", "base", "guide", "at")} if isinstance(blob, dict) else None

    print(json.dumps({"guide": build(_load, req.get("a"), req.get("b"))}))
