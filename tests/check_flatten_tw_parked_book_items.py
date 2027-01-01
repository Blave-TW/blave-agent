"""tests/_flatten_tw_parked_book.py is run by several files, a broker each, and a broker's in one file or a share of the body
each: together they are all of it, and nothing twice. What a file really ran is compared at its own end with its list in the
fixture; here, that no list is without its file, and that no part of the body waits for a broker or a share that has none (it
would never run, and nothing would say so). Reads files only."""
import ast
import glob
import json
import os
import re
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:700]}"))
    fails += 0 if ok else 1


def read(path):
    with open(os.path.join(TESTS, path), encoding="utf-8") as f:
        return f.read()


tree = ast.parse(read("_flatten_tw_parked_book.py"))
brokers = sorted(next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "BROKERS"))
listed = json.loads(read(os.path.join("fixtures", "flatten_tw_parked_book.json")))

files = {os.path.basename(p)[len("check_flatten_tw_parked_book_"):-3] for p in glob.glob(os.path.join(TESTS, "check_flatten_tw_parked_book*.py"))} - {"items"}
runs = {v: re.findall(r'"_flatten_tw_parked_book\.py"\), init_globals=\{"ONLY": "(\w+)"(?:, "SHARE": (\d+))?\}', read(f"check_flatten_tw_parked_book_{v}.py")) for v in files if v}
mine = [n for n in tree.body if isinstance(n, ast.Assign) and "MINE" in {getattr(x, "id", "") for t in n.targets for x in ast.walk(t)}]
cut = [int(m.group(1)) for m in (re.fullmatch(r"MINE = share\((\d+)\)", ast.unparse(n)) for n in mine) if m]
check(len(cut) == len(mine) > 1 and cut == list(range(1, len(mine) + 1)) and sum(isinstance(x, ast.Name) and x.id == "MINE" and isinstance(x.ctx, ast.Store) for x in ast.walk(tree)) == len(mine),
      "本體照順序切成幾份,一份接一份,沒有別的地方改", [ast.unparse(n) for n in mine])
whole = {v: ({v: [(v, "")]}, {f"{v}{'' if k == 1 else f'_{k}'}": [(v, str(k))] for k in cut}) for v in brokers}
got = {v: {f: r for f, r in runs.items() if re.fullmatch(rf"{v}(_\d+)?", f)} for v in brokers}
check(all(got[v] in whole[v] for v in brokers) and files == {f for x in got.values() for f in x}, "每一家不是一支跑完,就是每一份剛好一支,跑的是自己那家", (files, runs))
check(sorted(listed) == brokers and all(len(x) == len(cut) and all(x) for x in listed.values()), "每一家的每一份都有自己的項目清單", {v: [len(y) for y in x] for v, x in listed.items()})
lists = [(v, k, set(x)) for v, xs in listed.items() for k, x in enumerate(xs)]
both = [(a[:2], b[:2], m) for i, a in enumerate(lists) for b in lists[i + 1:] for m in a[2] & b[2]]
check(not both, "同一項不會兩支都跑", both)

RUN = {"check", "world", "play", "run", "press", "failed"}


def says(node):
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant)}


def owned(n):
    """a part of the body that is one broker's, in the share it stands in: `for vid in MINE`, or of a few named ones, or `if "<broker>" in MINE`"""
    if isinstance(n, ast.For):
        return "MINE" in ast.unparse(n.iter) and says(n.iter) <= set(brokers)
    return isinstance(n, ast.If) and re.fullmatch(r"'(\w+)' in MINE", ast.unparse(n.test)) and says(n.test) <= set(brokers)


parts = [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.Import, ast.ImportFrom))
         and any(isinstance(x, ast.Call) and getattr(x.func, "id", "") in RUN for x in ast.walk(n))]
loose = [(n.lineno, ast.unparse(n)[:80]) for n in parts[:-1] if not owned(n)]
check(len(parts) > 1 and not loose, "每一段都寫明是哪一家跑的,名字都對得上", loose)
check(parts and "ran == listed" in ast.unparse(parts[-1]), "最後一段拿跑到的比清單", ast.unparse(parts[-1])[:200] if parts else None)

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
