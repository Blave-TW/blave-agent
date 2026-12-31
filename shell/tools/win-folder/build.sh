#!/bin/bash
# The app as one Windows folder that needs nothing installed and downloads nothing on that computer:
#   Electron, the bundled Python (tools/fetch-python.sh), every pinned package as a wheel, the app at one commit.
# Runs on a Mac, or in Git Bash on Windows. Takes committed files only, so no .env, key or sign-in can be in it.
#   build.sh <commit> <empty output folder> [--draft] [--kit <folder>]
#     --draft: the venue switches may still be off    --kit: a test kit; its .cmd and .txt go beside start.cmd
set -euo pipefail
die() { echo "build: $1" >&2; exit 1; }
[ $# -ge 2 ] || die "build.sh <commit> <empty output folder> [--draft] [--kit <folder>]"
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../../.." && pwd)"; OUT="$2"; DRAFT=""; KIT=""; C="$1"; shift 2
while [ $# -gt 0 ]; do case "$1" in --draft) DRAFT=--draft;; --kit) KIT="$(cd "$2" && pwd)"; shift;; *) die "unknown: $1";; esac; shift; done
SHA="$(git -C "$REPO" rev-parse --verify "$C^{commit}")"
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"; [ -z "$(ls -A "$OUT")" ] || die "$OUT is not empty"
[ "$(df -m "$OUT" | awk 'END{print $4}')" -gt 4500 ] || die "less than 4.5 GB free"
WORK="$OUT/work"; T="$OUT/BlaveDev"; mkdir -p "$WORK" "$T/agent" "$T/electron" "$T/wheels"

command -v shasum >/dev/null || {   # Git Bash has sha256sum only; every call here and in fetch-python.sh is `shasum -a 256 <file>`
  mkdir "$WORK/bin"; printf '#!/bin/sh\nshift 2\nexec sha256sum "$@"\n' > "$WORK/bin/shasum"; chmod +x "$WORK/bin/shasum"; PATH="$WORK/bin:$PATH"
}

echo "== app $SHA"
git -C "$REPO" archive "$SHA" lib manager references examples runtime allocators strategies/TEMPLATE_A.py strategies/TEMPLATE_C.py \
  AGENTS.md CLAUDE.md VERSION shell | tar -x -C "$T/agent"
on() { grep -qE "$2" "$T/agent/$1" || { [ "$DRAFT" = --draft ] && echo "   draft: $1 is still shut"; } || die "$1 is still shut in this commit"; }
for f in lib runtime; do on "$f/venue_traits.py" '^_FUBON_READ = True$'; on "$f/venue_traits.py" "^_FUBON_MODES = \\(['\"]futures['\"],?\\)"; done
for f in main.js renderer/trade.js; do on "shell/$f" 'FUBON_LOCAL_ON = true'; done

echo "== bundled Python and pip"
sh "$T/agent/shell/tools/fetch-python.sh" win-x64
find "$T/agent/shell/vendor/python-win-x64" -name '*.pdb' -delete

# the same Python for the machine that builds: wheels.py, pack.py, and unpacking (Git Bash may have no unzip)
if [ "$(uname -s)" = Darwin ]; then
  M="$(uname -m | sed 's/x86_64/x64/')"
  sh "$T/agent/shell/tools/fetch-python.sh" "$M"
  mv "$T/agent/shell/vendor/python-$M" "$WORK/python"; PY="$WORK/python/bin/python3"
else
  cp -R "$T/agent/shell/vendor/python-win-x64" "$WORK/python"; PY="$WORK/python/python.exe"
fi

echo "== JavaScript packages, from the lock file"
(cd "$T/agent/shell" && npm ci --omit=dev --ignore-scripts --no-bin-links --no-audit --no-fund --silent)
[ -z "$(find "$T/agent/shell/node_modules" -name '*.node' -print -quit)" ] || die "a native module: it would be this Mac's"

echo "== Electron"
V="$(node -p 'require(process.argv[1]).packages["node_modules/electron"].version' "$T/agent/shell/package-lock.json")"
Z="electron-v$V-win32-x64.zip"; U="https://github.com/electron/electron/releases/download/v$V"
(cd "$WORK" && npm pack --silent --ignore-scripts "electron@$V" >/dev/null && tar -xzf "electron-$V.tgz" package/checksums.json)
node -e 'const c=require("crypto"),fs=require("fs"),l=require(process.argv[1]).packages["node_modules/electron"].integrity;
  if("sha512-"+c.createHash("sha512").update(fs.readFileSync(process.argv[2])).digest("base64")!==l)process.exit(1)' \
  "$T/agent/shell/package-lock.json" "$WORK/electron-$V.tgz" || die "the electron package is not the lock file's"
WANT="$(node -p 'require(process.argv[1])[process.argv[2]]' "$WORK/package/checksums.json" "$Z")"
curl -fsSL --retry 3 -C - -o "$WORK/$Z" "$U/$Z"
[ "$(shasum -a 256 "$WORK/$Z" | cut -d' ' -f1)" = "$WANT" ] || die "$Z: SHA256"
"$PY" -X utf8 -I -m zipfile -e "$WORK/$Z" "$T/electron"

echo "== Python packages for Windows"
"$PY" -X utf8 -I "$HERE/wheels.py" "$T/agent" "$T/wheels" "$T/agent/shell/vendor/pip-wheel"

rm -rf "$T/agent/shell/tools"
cp "$HERE/folder.ps1" "$HERE/shim.js" "$HERE/start.cmd" "$HERE/stop.cmd" "$HERE/check.cmd" "$HERE/README.txt" "$T/"
if [ -n "$KIT" ]; then
  rm "$T/README.txt"; mkdir "$T/kit"; cp -R "$KIT/." "$T/kit/"; mv "$T/kit/"*.cmd "$T/kit/"*.txt "$T/"
  find "$T/kit" -name __pycache__ -prune -exec rm -rf {} +
fi
printf 'commit %s\r\n%s\r\n' "$SHA" "$DRAFT" > "$T/BUILD.txt"

echo "== nothing private inside"
BAD="$(find "$T" -type f \( -name '.env*' -o -name '*.pfx' -o -name '*.p12' -o -name '*.pem' -o -name 'connect.json' -o -name 'orders.jsonl' -o -name 'portfolio_config.json' -o -name '*.bin' \) \
  -not -path "$T/electron/*" -not -path '*/pip/_vendor/certifi/cacert.pem' -print)"
[ -z "$BAD" ] || die "should not be in here: $BAD"
"$PY" -X utf8 -I "$HERE/pack.py" "$T" "$OUT/BlaveDev.zip"
