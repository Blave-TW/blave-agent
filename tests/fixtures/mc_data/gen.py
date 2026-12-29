"""Builds plain.*.gz and changed.*.gz: made-up MultiCharts databases, for tests/check_mc_data.py.

Only run to rebuild the files:  python gen.py <empty work folder>
Needs a Firebird 2.5 embedded engine and `fdb` (FIREBIRD=<engine folder>, PYTHONPATH=<fdb>), and PACK_PYTHON = a
Python that has pyppmd (it may be another one than the engine runs under).
"""
import datetime as dt
import gzip
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
import fdb

fdb.load_api(os.environ["FIREBIRD"] + "/Firebird")
W = sys.argv[1]


def block(start, n, price):
    return subprocess.check_output([os.environ["PACK_PYTHON"], f"{HERE}/blocks.py", str(start), str(n), str(price)])


D1, D2 = dt.date(2026, 1, 5), dt.date(2026, 2, 4)


def mk(name, page, *ddl):
    c = fdb.create_database("create database '%s/%s' user 'SYSDBA' password 'masterkey' page_size %d" % (W, name, page))
    for q in ddl:
        c.execute_immediate(q)
        c.commit()
    return c


def save(name):
    with open(f"{W}/{name}", "rb") as f, gzip.GzipFile(f"{HERE}/{name}.gz", "wb", 9, mtime=0) as g:
        g.write(f.read())


INS = 'insert into BLOB_DATA(SYMBOL_ID,DATA_KEY,"START",DATA) values(?,?,?,?)'

# plain: 8192-byte pages, the columns in their usual order, nothing ever changed
p = mk("plain.FBPORTFOLIO", 8192, "create table PORTFOLIO (SYMBOL integer not null, SYMBOL_NAME varchar(63) not null, SYMBOL_ROOT varchar(63))")
t = mk("plain.TSSTORAGE", 8192, 'create table BLOB_DATA (SYMBOL_ID integer not null, DATA_KEY smallint not null, "START" date not null, DATA blob, primary key(SYMBOL_ID,DATA_KEY,"START"))')
p.cursor().execute("insert into PORTFOLIO values(7,'PLAIN',null)")
c = t.cursor()
c.execute(INS, (7, 221, D1, block(D1, 30, 100)))         # small enough to sit inside the row's page
c.execute(INS, (7, 221, D2, block(D2, 9000, 200)))
for db in (p, t):
    db.commit()
    db.close()

# changed: 4096-byte pages, columns reordered, one dropped, one added later, more transactions than one status page
# holds, a replaced block, a deleted row, rolled back and never committed work
p = mk("changed.FBPORTFOLIO", 4096, "create table PORTFOLIO (SYMBOL_ROOT varchar(63), SYMBOL_NAME varchar(63) not null, SYMBOL integer not null)")
t = mk("changed.TSSTORAGE", 4096, 'create table BLOB_DATA (DATA blob, "START" date not null, OLD1 varchar(9), SYMBOL_ID integer not null)',
       "alter table BLOB_DATA add DATA_KEY smallint", "alter table BLOB_DATA drop OLD1", "alter table BLOB_DATA alter SYMBOL_ID position 1")
u, c = p.cursor(), t.cursor()
for i, n in ((1, "EMPTY"), (10, "TWO"), (11, "SAME"), (12, "SAME"), (13, "DELETED"), (14, "ROLLED BACK"), (15, "OPEN"), (16, "中文商品"), (17, "BROKEN")):
    u.execute("insert into PORTFOLIO(SYMBOL,SYMBOL_NAME) values(?,?)", (i, n.encode()))
p.commit()
p.execute_immediate("alter table PORTFOLIO add EXTRA integer")
p.commit()
c.execute(INS, (10, 221, D1, block(D1, 500, 1)))         # replaced below, after the transactions
for i in (13, 11):
    c.execute(INS, (i, 221, D1, block(D1, 400, i * 100)))
c.execute(INS, (12, 221, D2, block(D2, 700, 1200)))
c.execute(INS, (16, 221, D1, block(D1, 300, 1600)))
c.execute(INS, (10, 222, D1, b"not minutes"))
c.execute(INS, (1, 999, D1, b"0123456789abcdef" * 330000))   # two levels of pages
bad = bytearray(block(D1, 9000, 1700))
bad[len(bad) // 2] ^= 255
c.execute(INS, (17, 221, D1, bytes(bad)))
c.execute(INS, (17, 221, D2, block(D2, 300, 1700)))
t.commit()
for _ in range(16500):
    c.execute("select 1 from RDB$DATABASE")
    t.commit()
UPD = 'update BLOB_DATA set DATA=? where SYMBOL_ID=? and DATA_KEY=221 and "START"=?'
c.execute(UPD, (block(D1, 9000, 1000), 10, D1))
c.execute(INS, (10, 221, D2, block(D2, 1000, 2000)))
c.execute("delete from BLOB_DATA where SYMBOL_ID=13")
t.commit()
c.execute(INS, (14, 221, D1, block(D1, 100, 1400)))
c.execute(UPD, (block(D2, 50, 1), 10, D2))
t.rollback()
other = t.trans()                                       # stays open: what it wrote must not be seen
o = other.cursor()
o.execute(INS, (15, 221, D1, block(D1, 100, 1500)))
o.execute(UPD, (block(D1, 50, 1), 10, D1))
c.execute("insert into BLOB_DATA(SYMBOL_ID,DATA_KEY,\"START\") values(2,1,?)", (D1,))
t.commit()                                              # writes the shared pages out, the open work included
for db in ("plain", "changed"):
    for f in ("FBPORTFOLIO", "TSSTORAGE"):
        save(f"{db}.{f}")
os._exit(0)                                             # never rolls the open transaction back
