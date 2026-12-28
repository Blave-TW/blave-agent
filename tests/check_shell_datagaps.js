// 沒有資料的標的(shell/datagaps.js;spec tv-embedded-drawing-2026-12-24 §6.2):游標讀得到第一筆、只收列舉值、送出的形狀。
// 用真的 createTelemetry 驗送出;main.js 的接線;有 api 原始碼時逐值比對。
// 跑法:node tests/check_shell_datagaps.js
const fs = require("fs"), os = require("os"), path = require("path");
const G = require("../shell/datagaps.js"), TM = require("../shell/telemetry.js");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "blave-gaps-")), file = path.join(dir, "data_gaps.jsonl"), cur = path.join(dir, "ud", "state", "cur.json");
const row = (o) => JSON.stringify(Object.assign({ ts: 1, market: "us_stock", interval: "5m", why: "no_interval" }, o)) + "\n";
(async () => {
  try {
    ok("沒有檔:空的", G.read(file, cur).length === 0 && !fs.existsSync(cur));
    fs.writeFileSync(file, row()); const a = G.read(file, cur);
    ok("第一次看到就讀得到第一筆", JSON.stringify(a) === '[{"market":"us_stock","interval":"5m","why":"no_interval","src":"drawing"}]', a);
    ok("讀過的不再讀", G.read(file, cur).length === 0);
    fs.appendFileSync(file, row({ why: "no_symbol" }) + row({ market: "hk_stock", interval: "1d", why: "no_market" }) + '{"market":"us_st'); ok("只收新的完整行", G.read(file, cur).map((x) => x.why).join() === "no_symbol,no_market");
    fs.appendFileSync(file, 'ock","interval":"1h","why":"no_interval"}\n'); ok("寫到一半的那行下一次補讀", G.read(file, cur).map((x) => x.interval).join() === "1h");
    fs.appendFileSync(file, row({ market: "NASDAQ:AAPL" }) + row({ interval: "7m" }) + row({ why: "timeout" }) + "junk\n[]\nnull\n" + row({ symbol: "AAPL", src: "x" }));
    const b = G.read(file, cur); ok("不在列舉的整行丟;多的欄位帶不出去", JSON.stringify(b) === '[{"market":"us_stock","interval":"5m","why":"no_interval","src":"drawing"}]', b);
    fs.writeFileSync(file, row({ interval: "1h" })); ok("檔案變小:從頭讀", G.read(file, cur).map((x) => x.interval).join() === "1h");
    fs.writeFileSync(file, "x".repeat(300 * 1024)); G.read(file, cur); fs.appendFileSync(file, "\n" + row({ interval: "2h" })); G.read(file, cur); ok("塞滿沒有換行的東西:跳過,不卡死", G.read(file, cur).concat().length === 0 && JSON.parse(fs.readFileSync(cur, "utf8")).at === fs.statSync(file).size);
    if (process.platform !== "win32") { const real = path.join(dir, "real"); fs.writeFileSync(real, row()); fs.rmSync(file); fs.symlinkSync(real, file); fs.rmSync(cur); ok("連結不跟", G.read(file, cur).length === 0); }

    ok("屬性順序:market 在最前面(api 那張表只有一欄)", Object.keys(G.SPEC).join() === "market,interval,why,src");
    const mn = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    ok("接線:每分鐘掃一次、入口關著不掃、跟資料頁的開關無關、游標在外殼的 state", /setInterval\(\(\) => \{\n    if \(!tvDrawOn\(\)\) return;\n    try \{ for \(const ev of require\("\.\/datagaps"\)\.read\(path\.join\(WS, "state", "data_gaps\.jsonl"\), path\.join\(app\.getPath\("userData"\), "state", "data_gaps_cursor\.json"\)\)\) tmSafe\(\(\) => tm\(\)\.track\("data_gap", ev\)\); \}/.test(mn));
    ok("畫面送不了這個事件", !TM.FROM_RENDERER.includes("data_gap"));
    const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy)) console.log("SKIP  api 端比對(需要 BLAVE_API_DIR 或 monorepo 版面)");
    else { const py = fs.readFileSync(apiPy, "utf8"), vals = (k) => { const m = new RegExp('"data_gap": \\{[^}]*"' + k + '": \\(([^()]*)\\)').exec(py) || new RegExp('"data_gap": \\{"interval"[^}]*"' + k + '": \\(([^()]*)\\)').exec(py); return m ? [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]).join() : null; };
      ok("四格的值跟 api 逐序相同", Object.keys(G.SPEC).every((k) => vals(k) === G.SPEC[k].join()), Object.keys(G.SPEC).map(vals)); }
    const sent = [], tm = TM.createTelemetry({ dir: path.join(dir), endpoint: "https://x.test/t", appVersion: "0.2.9", osVersion: "15.5", lang: "zh-TW", post: (u, x) => { sent.push(x); return Promise.resolve({ status: 200 }); } });
    ok("送出:只有四格列舉值", tm.track("data_gap", { market: "us_stock", interval: "5m", why: "no_interval", src: "drawing", symbol: "NASDAQ:AAPL" }) === true);
    await new Promise((r) => setTimeout(r, 20)); ok("…標的代號不在裡面", JSON.stringify(sent[0].props) === '{"market":"us_stock","interval":"5m","why":"no_interval","src":"drawing"}' && !/AAPL/.test(JSON.stringify(sent)), sent);
    ok("表外的值不送", !tm.track("data_gap", { market: "us_stock", interval: "5m", why: "timeout", src: "drawing" }) && !tm.track("data_gap", { market: "AAPL", interval: "5m", why: "no_symbol", src: "drawing" }));
    ok("同一種一天一則;換一種再送", tm.track("data_gap", { market: "us_stock", interval: "5m", why: "no_interval", src: "drawing" }) === false && tm.track("data_gap", { market: "us_stock", interval: "1h", why: "no_interval", src: "drawing" }) === true);
    tm.setEnabled(false); ok("用戶關掉使用統計:不送", tm.track("data_gap", { market: "crypto", interval: "1m", why: "no_symbol", src: "drawing" }) === false);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
