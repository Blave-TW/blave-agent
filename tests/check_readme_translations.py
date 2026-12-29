"""README translations: the language bar and the drift warning.

Hard checks (exit 1): all seven READMEs carry the same language bar, with their own language in
bold and every other entry linking to a file that exists; no readme-i18n.com link is left; each
translation links to README.md near the top and carries one mark line, a digest of each English section
it was translated from. A digest of the text, not a commit: it stays right however the commits are made again.

Drift (warning only, exit 0): a section of README.md whose digest is not the one in the mark prints a warning
naming it, so the translation gets updated; then put the mark this prints in its place. The language bar is left
out of the digests — it changes whenever a language is added and says nothing about the translated text.

Run: cd blave-agent && .venv/bin/python tests/check_readme_translations.py
"""
import hashlib, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = [("English", "README.md"), ("繁體中文", "README.zh-TW.md"), ("简体中文", "README.zh-CN.md"),
         ("日本語", "README.ja.md"), ("Español", "README.es.md"), ("Português", "README.pt.md"),
         ("Tiếng Việt", "README.vi.md")]
TRANSLATIONS = [f for _, f in LANGS if f not in ("README.md", "README.zh-TW.md")]
# Everything before the first of these is the intro; each one runs to the next "## " heading.
SECTIONS = ["What You Get", "Quick Start", "Safety", "Code Signing Policy", "License"]
MARK_RE = re.compile(r"^<!-- translated from README\.md: (.+) -->$", re.M)

fails = 0
def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg); fails += (not cond)

def bar_for(name):
    return " | ".join(f"**{n}**" if n == name else f"[{n}]({f})" for n, f in LANGS)

def read(f):
    with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
        return fh.read()

def is_bar_line(line):
    return "readme-i18n.com" in line or bool(re.search(r"\]\(README[.\w-]*\.md\)", line) and " | " in line)

def segments(text):
    lines = []
    for l in text.split("\n"):
        if is_bar_line(l) or (not l.strip() and lines and not lines[-1].strip()):
            continue
        lines.append(l)
    heads = {l[3:].strip(): i for i, l in enumerate(lines) if l.startswith("## ")}
    out = {}
    first = heads.get(SECTIONS[0])
    out["(intro)"] = "\n".join(lines[:first]).strip() if first is not None else None
    for name in SECTIONS:
        i = heads.get(name)
        if i is None:
            out[name] = None; continue
        j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("## ")), len(lines))
        out[name] = "\n".join(lines[i:j]).strip()
    return out

texts = {}
for name, f in LANGS:
    path = os.path.join(ROOT, f)
    if not os.path.exists(path):
        check(False, f"{f} exists"); continue
    texts[f] = read(f)
    check(bar_for(name) in texts[f].split("\n"), f"{f}: language bar present, {name} in bold, same order as the others")
    check("readme-i18n.com" not in texts[f], f"{f}: no readme-i18n.com link left")
for _, f in LANGS:
    check(os.path.exists(os.path.join(ROOT, f)), f"language bar target {f} exists")

def digests(text):
    return {k: hashlib.sha256(v.encode()).hexdigest()[:12] for k, v in segments(text).items() if v is not None}

current = digests(texts.get("README.md", ""))
MARK = "<!-- translated from README.md: " + "; ".join(f"{k} {d}" for k, d in current.items()) + " -->"

sources = {}
for f in TRANSLATIONS:
    if f not in texts:
        continue
    top = "\n".join(texts[f].split("\n")[:22])
    check("](README.md)" in "\n".join(l for l in top.split("\n") if l.startswith("> ")), f"{f}: says near the top which file it is a translation of")
    marks = MARK_RE.findall(texts[f])
    got = dict(x.rsplit(" ", 1) for x in marks[0].split("; ")) if len(marks) == 1 and MARK_RE.search(top) else {}
    check(set(got) == {"(intro)", *SECTIONS} and all(re.fullmatch("[0-9a-f]{12}", d) for d in got.values()),
          f"{f}: one mark near the top, with a digest of every section")
    sources[f] = got

# the digests see a change: one word in one section, and nothing in the others; a language added to the bar is none
_en = texts.get("README.md", "")
_two = digests(_en.replace("\n## Safety\n", "\n## Safety\n\nOne more word.\n"))
check([k for k in current if _two.get(k) != current[k]] == ["Safety"], "a word added to one section changes that section's digest only")
check(digests(_en.replace(bar_for("English"), bar_for("English") + " | [Italiano](README.it.md)")) == current, "a language added to the bar changes none")

if fails:
    print(f"\n{fails} FAIL")
    sys.exit(1)

warned = 0
for k in ["(intro)", *SECTIONS]:
    if k not in current:
        warned += 1
        print(f"  ⚠️  README.md: section '{k}' not found — renamed? update SECTIONS here and the translations")
for f, got in sources.items():
    changed = [k for k in got if got[k] != current.get(k)]
    if changed:
        warned += 1
        print(f"  ⚠️  {f}: README.md has changed since it was translated, in: {', '.join(changed)}")
    else:
        print(f"  PASS  {f}: translated sections unchanged")
if warned:
    print(f"\nonce the translations follow, their mark is:\n{MARK}")

print(f"\nall hard checks pass; {warned} drift warning(s)" if warned else "\nall pass")
