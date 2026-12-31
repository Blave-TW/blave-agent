// 靈感捕捉的歷史(shell/ideas.js;spec inspiration-page-2026-12-29 §3.4、§3.5)與〔找靈感〕送來的 find 白名單。真檔案、不開視窗。
// 跑法:node tests/check_shell_ideas.js
const path = require("path"), fs = require("fs"), os = require("os");
const I = require("../shell/ideas"), wsfile = require("../shell/wsfile");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  " + JSON.stringify(d).slice(0, 400))); if (!c) red++; };
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-ideas-")), file = path.join(tmp, "state", "ideas.json"), bad = file + ".bad";
let told = 0, clock = 1798600000000;
const mk = (io) => I.createIdeas({ file, io, now: () => (clock += 1000), onChange: () => { told++; } });
const S = "https://www.tradingview.com/script/AbC123-RSI/", H = mk();
const reset = () => { fs.rmSync(path.dirname(file), { recursive: true, force: true }); };
const raw = () => fs.readFileSync(file, "utf8");

// ── find 白名單 ──
ok("find:不認得的渠道、市場丟掉,順序照渠道表", JSON.stringify(I.findOf({ ch: ["web", "threads", "lib", "web"], mkt: "mars", x: 1 })) === '{"ch":["lib","web"],"mkt":"any"}');
ok("find:渠道一個都不剩、形狀不對、沒帶 → null,不出錯", [undefined, null, "x", {}, { ch: "lib" }, { ch: [] }, { ch: ["threads"] }].every((x) => I.findOf(x) === null));

// ── 存、列、重複 ──
ok("沒有檔 = 空的(不是讀不到)", JSON.stringify(H.list()) === "[]" && !fs.existsSync(file));
const a = H.add({ idea: "RSI 低於 30 買\n進‮", name: "RSI", url: S, author: "alice_bob", ch: "tv" });
ok("存一筆:0600、只留一行、拿掉反向字元、帶作者;通知畫面一次", a.ok && a.id && (process.platform === "win32" || (fs.statSync(file).mode & 0o777) === 0o600) && H.list()[0].idea === "RSI 低於 30 買 進" && H.list()[0].author === "alice_bob" && told === 1, H.list());
ok("同一個網址(大小寫主機、追蹤參數、#、結尾斜線不同)再存:算成功、不多一列、舊日期不動", (() => { const d = H.list()[0].date, r = H.add({ idea: "別的字", name: "B", url: "https://WWW.tradingview.com/script/AbC123-RSI?utm_source=x#c", ch: "tv" }); return r.ok && !r.id && H.list().length === 1 && H.list()[0].date === d; })());
ok("同一輪、同一頁的第二個點子:可以多一列(mine = 這一輪自己存的)", H.add({ idea: "第二個", name: "B", url: S, ch: "tv" }, new Set([a.id])).id && H.list().length === 2);
H.add({ idea: "畫線", name: "線", url: "https://www.tradingview.com/chart/", ch: "tv", author: "x" }); H.add({ idea: "畫線", name: "線", url: "https://www.tradingview.com/chart/", ch: "tv" });
ok("圖表 = 畫線:每次一筆、不收作者", H.list().filter((r) => r.kind === "chart" && !r.author).length === 2);
ok("策略庫:同一支只有一筆", H.add({ ch: "lib", library_id: 168, idea: "DOGE", name: "DOGE" }).id && !H.add({ ch: "lib", library_id: 168, idea: "x", name: "x" }).id && H.list()[0].library_id === 168);
ok("列表頁、不是 http(s)、帶帳密、沒有字 → 不存", [{ url: "https://www.tradingview.com/scripts/?script_type=strategies", ch: "tv" }, { url: "javascript:alert(1)", ch: "web" }, { url: "https://u:p@a.com/", ch: "web" }].every((x) => !H.add(Object.assign({ idea: "i", name: "n" }, x)).ok) && !H.add({ idea: "‮", name: "n", url: "https://a.com/x", ch: "web" }).ok);
ok("網址找得到那一筆;沒存過的 → null", H.byUrl(S + "#x").name === "B" && H.byUrl("https://a.com/none") === null && H.byUrl("nope") === null);

// ── 刪、復原、壞檔 ──
fs.writeFileSync(bad, '[{"author":"alice_bob"'); fs.rmSync(file); reset(); H.add({ idea: "i1", name: "n1", url: S, ch: "tv", author: "alice_bob" }); H.add({ idea: "i2", name: "n2", url: "https://a.com/2", ch: "web" });
fs.writeFileSync(bad, '[{"author":"alice_bob"');
const id1 = H.list()[1].id;
ok("刪一筆:檔案與壞檔那一份都搜不到作者名", H.remove(id1) && !raw().includes("alice_bob") && !fs.existsSync(bad) && H.list().length === 1);
ok("復原:整筆回來、放回原本的位置;離開頁之後就沒了", H.undo(id1) && H.list()[1].id === id1 && H.list()[1].author === "alice_bob" && H.remove(id1) && (H.undoClear(), !H.undo(id1)) && !raw().includes("alice_bob"));
ok("刪不存在的 → false", !H.remove("0123456789abcdef"));
{ reset(); H.add({ idea: "i", name: "n", url: S, ch: "tv", author: "alice_bob" }); fs.mkdirSync(bad); fs.writeFileSync(path.join(bad, "x"), "1"); const id = H.list()[0].id;
  ok("壞檔那一份刪不掉 → 這次不算刪成,歷史也不動", !H.remove(id) && H.list().length === 1); }

// ── 讀不到、壞掉 ──
reset(); H.add({ idea: "舊的", name: "舊", url: S, ch: "tv" });
{ let fail = true; const L = mk({ read: (f, m) => { if (fail) throw Object.assign(new Error("busy"), { code: "EBUSY" }); return wsfile.read(f, m); }, replace: wsfile.replace });
  ok("讀失敗(檔案被鎖住):list 回 null、這次不寫、不改名", L.list() === null && !L.add({ idea: "新", name: "新", url: "https://a.com/n", ch: "web" }).ok && !L.remove("x") && !fs.existsSync(bad));
  fail = false; ok("…下一次再存:舊的都還在", L.add({ idea: "新", name: "新", url: "https://a.com/n", ch: "web" }).ok && L.list().map((r) => r.name).join() === "新,舊"); }
fs.writeFileSync(file, "{壞"); ok("內容不合法:改名留一份、從空的開始、還存得進去", JSON.stringify(H.list()) === "[]" && fs.readFileSync(bad, "utf8") === "{壞" && H.add({ idea: "i", name: "n", url: S, ch: "tv" }).ok && H.list().length === 1);
fs.writeFileSync(file, "{更壞"); H.list(); ok("壞檔只留最近一份", fs.readFileSync(bad, "utf8") === "{更壞" && fs.readdirSync(path.dirname(file)).join() === "ideas.json.bad");
if (process.platform !== "win32") { const out = path.join(tmp, "outside.json"); fs.writeFileSync(out, "[]"); fs.symlinkSync(out, file); H.list(); H.add({ idea: "i", name: "n", url: S, ch: "tv" });
  ok("檔案被換成連到外面的捷徑:不跟過去寫", fs.readFileSync(out, "utf8") === "[]" && !fs.lstatSync(file).isSymbolicLink()); }

// ── 檔裡被塞東西 ──
{ reset(); fs.mkdirSync(path.dirname(file), { recursive: true }); const good = { id: "00112233445566aa", date: 1, idea: "好", name: "好", ch: "web", url: "https://a.com/ok" };
  const evil = [{ url: "javascript:alert(1)" }, { url: "file:///etc/passwd" }, { ch: "tv" }, { ch: "threads" }, { id: "../x" }, { date: "now" }, { idea: "" }, { ch: "lib" }].map((x, i) => Object.assign({}, good, { id: "00112233445566b" + i }, x));
  fs.writeFileSync(file, JSON.stringify([good, ...evil, null, 5, Object.assign({}, good)]));
  ok("壞網址、不認得的渠道、編號不合、重號:都不列,也點不開", H.list().length === 1 && H.list()[0].idea === "好" && evil.every((e) => e.id === "../x" || H.get(e.id) === null), H.list()); }

// ── 原文不在、上限、同時寫 ──
{ const id = H.list()[0].id, n = told; H.gone(id, true); H.gone(id, true); ok("原文不在:記一次、點子留著;開得到就收掉", H.list()[0].gone === true && told === n + 1 && (H.gone(id, false), H.list()[0].gone === undefined)); }
{ reset(); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, JSON.stringify([...Array(I.MAX)].map((_, i) => ({ id: i.toString(16).padStart(16, "0"), date: i + 1, idea: "i" + i, name: "n", ch: "web", url: "https://a.com/" + i }))));
  H.add({ idea: "最新", name: "n", url: S, ch: "tv" }); const l = H.list(); ok("滿 1,000 筆丟最舊的", l.length === I.MAX && l[0].idea === "最新" && l[l.length - 1].idea === "i1"); }
{ reset(); const other = mk(); for (let i = 0; i < 20; i++) (i % 2 ? H : other).add({ idea: "i" + i, name: "n", url: "https://a.com/" + i, ch: "web" }); ok("兩邊輪流寫:一筆都沒掉", H.list().length === 20); }

fs.rmSync(tmp, { recursive: true, force: true });
console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
