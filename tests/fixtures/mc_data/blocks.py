"""A made-up block of 1-minute bars in the layout lib/mc_data.py reads."""
import struct
import sys
from datetime import date

MIN = 600000000


def content(start, n, price, step=MIN):
    """The bytes before packing: first time, then differences; open, high, low, close; volume in the 8th column."""
    t0 = (start - date(1, 1, 1)).days * 864000000000 + MIN
    q, d = (lambda *v: struct.pack("<%dq" % n, *v)), (lambda *v: struct.pack("<%dd" % n, *v))
    c = [price + i * 7 % 5 for i in range(n)]
    vol = [1 + i % 9 for i in range(n)]
    return (q(t0 | 1 << 62, *([step] * (n - 1))) + d(*c) + d(*(x + 2 for x in c)) + d(*(x - 2 for x in c)) + d(*(x + 1 for x in c))
            + q(*vol) + q(*([0] * n)) + q(*vol) + q(*([0] * n)) * 2 + struct.pack("<%di" % n, *([0] * n)))


def head(start, n):
    t0 = (start - date(1, 1, 1)).days * 864000000000 + MIN
    h = struct.pack("<QIQIIII", 0, n * 88, t0 | 1 << 62, 7, n, 88, 40)
    return h + struct.pack("<i", sum(b - 256 if b > 127 else b for b in h))


def block(start, n, price, step=MIN):
    import pyppmd
    e = pyppmd.Ppmd7Encoder(6, 4 << 20)
    return head(start, n) + e.encode(content(start, n, price, step)) + e.flush(endmark=False)


if __name__ == "__main__":
    sys.stdout.buffer.write(block(date.fromisoformat(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])))
