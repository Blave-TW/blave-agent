"""Minimal check for the reconciler's no-venue idle gate — no network, real files.

What it protects (measured 2026-09-09, uid 29026): the web unbound the venue,
the platform's _stop_reconciler() failed to confirm the daemon was stopped, and
this daemon then raised "no officially-supported venue bound" once per 300s
heartbeat for 16 hours — 190 Telegram messages the user could do nothing about
(they were the one who unbound it). The daemon now checks its own precondition
each round instead of relying on being killed from outside.

Bound = a credential pair in .env (the runtime's pair rule) AND, when the bind
manifest (manager/credentials.ui.json) is readable, listed in it. NOT
venue_wiring.detect_venue: that one skips _NON_AUTO ({sinopac, president,
capital}) and would idle every TW-broker machine forever — hence the capital /
sinopac / president cases below; real files, not a mocked lookup.

Fail-closed since 2026-10-13: signals now recompute with no venue bound, so a
reconciler that survived a full unbind (membership and routing kept, a TW
broker's login still cached) must idle even when the manifest is missing or
corrupt — .env alone decides then, and the keys are gone. The "stale manifest
lists sinopac, keys wiped" row is that survivor.

An account's process (BLAVE_ACCOUNT, one reconciler per exchange account) sees its own keys
under the venue's standard names (lib.accounts.account_env: binance__a3 → BINANCE_*), while the
manifest lists the account id. Its own id must be listed and then binds its venue; the legacy
account's entry does not bind it. A TW broker's rows keep their fixed names, so the manifest names
it by its bare id (capital, not capital__a2): for a hand-wired venue the bare id binds too, as in
venue_wiring.hand_wired_venue. Those rows reach the account's view only through accounts.json
(lib.accounts.owner_of), so its cases write that file.

The same ids answer _settles_here (CoinW takes no order around a funding settlement): a second account is its venue.

Run: cd blave-agent && python3 tests/check_reconciler_idle_gate.py
"""
import json, os, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import manager.reconciler as rec

ENV = {
    "none":      "BLAVE_API_KEY=a\nblave_secret_key=b\nOPENAI_API_KEY=c\n"
                 "DATA_POLY_API_KEY=d\nDATA_POLY_SECRET_KEY=e\nADMIN_PASSWORD=f\n",
    "binance":   "BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n",
    "bybit":     "BYBIT_API_KEY=x\nBYBIT_SECRET_KEY=y\n",
    "sinopac":   "SINOPAC_API_KEY=x\nSINOPAC_SECRET_KEY=y\n",
    "capital":   "CAPITAL_API_KEY=x\nCAPITAL_PASSWORD=y\n",
    "paper":     "PAPER_API_KEY=m\nPAPER_SECRET_KEY=m\n",
    "president": "president_account=a\npresident_password=vault:fp\npresident_ca_password=z\n",
    "lone":      "SINOPAC_API_KEY=x\n",
}
ENV["capital+bybit"] = ENV["capital"] + ENV["bybit"]
ENV["binance+a3"] = ENV["binance"] + "BINANCE__A3_API_KEY=x3\nBINANCE__A3_SECRET_KEY=y3\n"
ENV["binance+a4"] = ENV["binance+a3"] + "BINANCE__A4_API_KEY=x4\nBINANCE__A4_SECRET_KEY=y4\n"
ENV["binance+hl_a2"] = ENV["binance"] + "HYPERLIQUID__A2_API_KEY=0xa\nHYPERLIQUID__A2_SECRET_KEY=vault:0xb\n"
ENV["binance+bybit_a2"] = ENV["binance"] + "BYBIT__A2_API_KEY=x2\nBYBIT__A2_SECRET_KEY=y2\n"
ENV["sinopac+binance_a3"] = ENV["sinopac"] + "BINANCE__A3_API_KEY=x3\nBINANCE__A3_SECRET_KEY=y3\n"
ENV["sinopac+binance_a2"] = ENV["sinopac"] + "BINANCE__A2_API_KEY=x2\nBINANCE__A2_SECRET_KEY=y2\n"
ENV["binance+capital"] = ENV["binance"] + ENV["capital"]

CASES = [
    # (manifest, .env, expected, why)
    (None,                          "none",          False, "no manifest, no keys"),
    (None,                          "binance",       True,  "no manifest, keys (pre-manifest machine)"),
    ("{not json",                   "none",          False, "corrupt manifest, no keys"),
    ("{not json",                   "sinopac",       True,  "corrupt manifest, sinopac keys"),
    ({"ids": ["sinopac"]},          "none",          False, "stale manifest lists sinopac, keys wiped (unbind survivor)"),
    ({"ids": ["sinopac"]},          "lone",          False, "a lone API_KEY is not a pair"),
    ({"ids": []},                   "binance",       False, "manifest empty, hand-written keys"),
    ({"ids": []},                   "none",          False, "unbound: manifest says nothing is bound"),
    ({"ids": ["bybit"]},            "bybit",         True,  "a crypto venue is bound"),
    ({"ids": ["bybit"]},            "binance",       False, "manifest and .env name different venues"),
    ({"ids": ["paper"]},            "paper",         True,  "paper-only machine still reconciles"),
    ({"ids": ["capital"]},          "capital",       True,  "capital-only machine MUST NOT idle"),
    ({"ids": ["president"]},        "president",     True,  "president (cred_env names) MUST NOT idle"),
    ({"ids": ["capital", "bybit"]}, "capital+bybit", True,  "multi-venue"),
    ({"ids": "bybit"},              "none",          False, "non-list ids, no keys"),
    ({"ids": "bybit"},              "bybit",         True,  "non-list ids, keys"),
    (None,                          None,            False, "no .env at all"),
]
_MA = {"ids": ["binance", "binance__a3"]}
CASES = [(None,) + c for c in CASES] + [
    # (BLAVE_ACCOUNT, manifest, .env, expected, why)
    ("binance__a3", {"ids": ["sinopac", "binance__a3"]}, "sinopac+binance_a3", True,
     "scoped account beside a sinopac legacy account MUST NOT idle"),
    ("binance__a3", _MA,                                "binance+a3",         True,  "scoped account, legacy on the same venue"),
    ("binance",     _MA,                                "binance+a3",         True,  "legacy account of a multi-account machine"),
    ("binance__a4", _MA,                                "binance+a4",         False, "scoped account not in the manifest"),
    ("binance__a3", {"ids": ["binance"]},               "binance+a3",         False,
     "only the legacy account listed: its entry does not bind binance__a3"),
    ("binance__a3", _MA,                                "binance",            False, "scoped account listed, its keys gone"),
    ("bybit__a2",   {"ids": ["binance", "bybit__a2"]},  "binance+bybit_a2",   True,  "scoped account on another venue"),
    ("hyperliquid__a2", {"ids": ["binance", "hyperliquid__a2"]}, "binance+hl_a2", True, "Hyperliquid added beside Binance"),
    ("hyperliquid__a2", {"ids": ["binance"]},           "binance+hl_a2",      False, "…its keys there, the manifest does not list it"),
    ("sinopac",     {"ids": ["sinopac", "binance__a2"]}, "sinopac+binance_a2", True,  "sinopac legacy account beside a scoped one"),
    ("binance__a3", None,                               "binance+a3",         True,  "scoped account, no manifest: .env alone"),
    ("capital__a2", {"ids": ["binance", "capital"]},    "binance+capital",    True,
     "capital added beside a binance legacy account: the manifest names it by its bare id",
     ["binance", "capital__a2"]),
    ("capital__a2", {"ids": ["binance"]},               "binance+capital",    False,
     "capital added, the manifest does not list capital", ["binance", "capital__a2"]),
]
CASES = [c if len(c) == 6 else c + (None,) for c in CASES]

fails = 0
cwd = os.getcwd()
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "manager"))
    os.chdir(tmp)  # manifest and .env both resolve relative to cwd (the workspace)
    try:
        for account, doc, env, expected, why, accts in CASES:
            if account:
                os.environ["BLAVE_ACCOUNT"] = account
            else:
                os.environ.pop("BLAVE_ACCOUNT", None)
            path, accounts_path = "manager/credentials.ui.json", "manager/accounts.json"
            for p in (path, accounts_path, ".env"):
                if os.path.exists(p):
                    os.remove(p)
            if accts:
                with open(accounts_path, "w") as f:
                    json.dump({"v": 1, "accounts": {a: {"venue": a.split("__")[0], "name": a} for a in accts},
                               "next_seq": 9}, f)
            if doc is not None:
                with open(path, "w") as f:
                    f.write(doc if isinstance(doc, str) else json.dumps(doc))
            if env is not None:
                with open(".env", "w") as f:
                    f.write(ENV[env])
            got = rec._venue_bound()
            ok = got is expected
            fails += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {'reconcile' if expected else 'idle     '}  "
                  + (f"[{account}] " if account else "") + why + ("" if ok else f"  → got {got}"))
        os.environ.pop("BLAVE_ACCOUNT", None)
        real = rec._env_venue_ids
        rec._env_venue_ids = lambda: 1 / 0
        with open(".env", "w") as f:
            f.write(ENV["binance"])
        got = rec._venue_bound()
        rec._env_venue_ids = real
        fails += got is not False
        print(f"{'ok  ' if got is False else 'FAIL'} idle       the check itself raises → idle this round")
        pair = "{0}_API_KEY=x\n{0}_SECRET_KEY=y\n".format
        for account, names, ids, expected in (
                (None, ["COINW"], {"coinw"}, True), (None, ["COINW__A2"], {"coinw__a2"}, True), ("coinw__a2", ["COINW__A2"], {"coinw"}, True),
                (None, ["BINANCE", "COINW__A2"], {"binance", "coinw__a2"}, True), ("binance", ["BINANCE", "COINW__A2"], {"binance"}, False),
                (None, ["BINANCE"], {"binance"}, False), (None, ["BINANCE__A2"], {"binance__a2"}, False), (None, [], set(), False)):
            os.environ.pop("BLAVE_ACCOUNT", None)
            if account:
                os.environ["BLAVE_ACCOUNT"] = account
            with open(".env", "w") as f:
                f.write("".join(map(pair, names)))
            got = rec._env_venue_ids(), rec._settles_here()
            fails += got != (ids, expected)
            print(f"{'ok  ' if got == (ids, expected) else 'FAIL'} settles    " + (f"[{account}] " if account else "") + f"{names} → {expected}" + ("" if got == (ids, expected) else f"  → got {got}"))
        os.environ.pop("BLAVE_ACCOUNT", None)
        # one account per venue: venue_of changes no id, so the answer is the trait's as it stands
        odd = [v for v in rec.venue_traits.TRAITS if rec.venue_of(v) != v]
        fails += bool(odd)
        print(f"{'ok  ' if not odd else 'FAIL'} settles    venue_of leaves every bare venue id as it is" + (f"  → {odd}" if odd else ""))
    finally:
        os.chdir(cwd)

print("\ncheck_reconciler_idle_gate: " + ("PASS" if not fails else f"FAILED ({fails})"))
sys.exit(1 if fails else 0)
