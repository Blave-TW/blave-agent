"""One zip whose names Windows reads right (UTF-8), with a list of every file's SHA256 beside it: pack.py <folder> <zip>.
No folder at the top of it: Explorer's "Extract All" makes one of its own."""
import hashlib
import os
import sys
import zipfile

top, out = os.path.abspath(sys.argv[1]), sys.argv[2]
files = sorted(os.path.relpath(os.path.join(d, n), top) for d, _s, ns in os.walk(top) for n in ns)
links = [f for f in files if os.path.islink(os.path.join(top, f))]
if links:
    sys.exit(f"links do not survive the zip: {links[:5]}")
rows, longest = [], max(files, key=len)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for f in files:
        with open(os.path.join(top, f), "rb") as h:
            rows.append(f"{hashlib.sha256(h.read()).hexdigest()}  {f.replace(os.sep, '/')}")
        z.write(os.path.join(top, f), f,
                zipfile.ZIP_STORED if f.endswith((".whl", ".pak")) else None)
with open(out + ".files.txt", "w", encoding="utf-8") as h:
    h.write("\n".join(rows) + "\n")
with zipfile.ZipFile(out) as z:
    if z.testzip():
        sys.exit("the zip does not read back")
with open(out, "rb") as h:
    sha = hashlib.file_digest(h, "sha256").hexdigest()
print(f"{len(files)} files, zip {os.path.getsize(out) // 2 ** 20} MB, SHA256 {sha}\nlongest name inside: {len(longest)} characters ({longest})")
