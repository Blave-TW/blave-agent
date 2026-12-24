"""tests/_flatten_tw_parked_book.py is run by three files, a broker each: together they are all of it, and nothing twice.
What a file really ran is compared at its own end with its list in the fixture; here, that no list is without its file, and
that no part of the body waits for a broker that has none (it would never run, and nothing would say so). Reads files only."""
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
runs = {v: re.findall(r'"_flatten_tw_parked_book\.py"\), init_globals=\{"ONLY": "(\w+)"\}', read(f"check_flatten_tw_parked_book_{v}.py")) for v in files if v}
check(runs == {v: [v] for v in brokers} and files == set(brokers), "每一家剛好一支,跑的是自己那家", (files, runs))
check(sorted(listed) == brokers and all(listed.values()), "每一家都有自己的項目清單", {v: len(x) for v, x in listed.items()})
both = [m for i, v in enumerate(brokers) for w in brokers[i + 1:] for m in set(listed.get(v, ())) & set(listed.get(w, ()))]
check(not both, "同一項不會兩支都跑", both)

RUN = {"check", "world", "play", "run", "press", "failed"}


def says(node):
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant)}


def owned(n):
    """a part of the body that is one broker's: `for vid in MINE`, or of a few named ones, or `if "<broker>" in MINE`"""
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
