// 連接框「沒有帳戶？」的名單(spec exchange-signup-links §3 A3、§8):網址會用系統瀏覽器打開,不合的那一筆不能進畫面。
// 跑法:node tests/check_shell_signup_links.js(不起 Electron)
const fs = require("fs"), path = require("path");
const read = (p) => fs.readFileSync(path.join(__dirname, "..", "shell", p), "utf8");
const { HOSTS, linksOf } = require("../shell/signuplinks");
let red = 0; const J = JSON.stringify, ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + J(got)); } };
const body = (list) => ({ desktop: { signup_links: list } }), one = (venue, url) => linksOf(body([{ venue, url }]));
const OKX = { venue: "okx", url: "https://okx.com/join/T" }, BYB = { venue: "bybit", url: "https://partner.bybit.com/b/T" }, BX = { venue: "bingx", url: "https://bingx.com/invite/T/" };

ok("三家照 api 的順序原樣交出去;只帶 venue、url 兩格", J(linksOf(body([BX, { ...OKX, label: "x" }, BYB]))) === J([BX, OKX, BYB]));
ok("okx 的 www 也收", one("okx", "https://www.okx.com/join/T").length === 1);
for (const [n, v, u] of [
  ["venue 是 constructor", "constructor", OKX.url], ["venue 是 __proto__", "__proto__", OKX.url], ["venue 不在表上", "binance", "https://www.binance.com/x"],
  ["venue 是陣列(轉成字串會變 okx)", ["okx"], OKX.url], ["venue 大寫", "OKX", OKX.url],
  ["http", "okx", "http://okx.com/join/T"], ["javascript:", "okx", "javascript:alert(1)//okx.com"], ["file:", "okx", "file://okx.com/x"],
  ["結尾相似", "okx", "https://evilokx.com/join/T"], ["子網域", "okx", "https://a.okx.com/join/T"], ["接在別人網域前面", "okx", "https://okx.com.evil.com/join/T"], ["結尾多一點", "okx", "https://okx.com./join/T"],
  ["bybit 主網域", "bybit", "https://www.bybit.com/b/T"], ["venue 與網域不配對", "okx", BYB.url],
  ["帳密藏真網域", "okx", "https://okx.com@evil.com/"], ["真網域帶帳密", "okx", "https://u:p@okx.com/join/T"], ["帶埠號", "okx", "https://okx.com:8443/join/T"],
  ["超過 300 字", "okx", "https://okx.com/" + "a".repeat(300)], ["編碼後才超過 300 字", "okx", "https://okx.com/" + "策".repeat(100)],
  ["不是網址", "okx", "okx.com/join/T"], ["空字串", "okx", ""], ["網址是陣列", "okx", [OKX.url]], ["沒有網址", "okx", undefined]]) ok("丟掉:" + n, J(one(v, u)) === "[]", one(v, u));
ok("剛好 300 字收", one("okx", "https://okx.com/" + "a".repeat(284)).length === 1);
ok("壞的那一筆丟掉,其他照留;同一家留第一筆,壞的不佔位", J(linksOf(body([null, "x", [], { venue: "okx", url: "http://okx.com" }, OKX, { venue: "okx", url: "https://okx.com/join/OTHER" }, BYB]))) === J([OKX, BYB]));
{ const table = { a: ["a.com"], b: ["b.com"], c: ["c.com"], d: ["d.com"] }, l = "abcd".split("").map((v) => ({ venue: v, url: `https://${v}.com/` }));
  ok("最多三家:4 筆只留前 3", linksOf(body(l), table).map((x) => x.venue).join("") === "abc" && linksOf(body(l.slice(0, 1)), table).length === 1); }
ok("問不到、形狀不對、空名單 = []", [null, undefined, "x", [], {}, { desktop: null }, { desktop: [] }, { desktop: {} }, body(null), body({ 0: OKX, length: 1 }), body("okx"), body([])].every((b) => J(linksOf(b)) === "[]"));

const trade = read("renderer/trade.js"), tiles = JSON.parse(/^const CX_TILE_ORDER = (\[[^\]]*\]);/m.exec(trade)[1]);
ok("名單上的每一家都是連接框裡有的", Object.keys(HOSTS).every((v) => tiles.includes(v)));
ok("畫面只拿得到驗過的那份:主行程接這支、preload 有出口、打包清單有這個檔",
  /handle\("signup-links", async \(\) => require\("\.\/signuplinks"\)\.linksOf\(await publicTiers\(false\)\), \[\]\);/.test(read("main.js")) && /signupLinks: \(\) => ipcRenderer\.invoke\("signup-links"\)/.test(read("preload.js")) && read("electron-builder.config.js").includes('"signuplinks.js"'));
{ // api 那棵有的話對真的名單(BLAVE_API_DIR;沒有就只講一聲)
  const p = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw"), f = fs.existsSync(p) ? fs.readdirSync(p).filter((x) => x.endsWith(".py")).map((x) => fs.readFileSync(path.join(p, x), "utf8")).find((s) => s.includes("partner.bybit.com/b/")) : null;
  if (!f) console.log("SKIP  api 那棵還沒有 signup_links(設 BLAVE_API_DIR)");
  else { const list = [...f.matchAll(/["']venue["']:\s*["'](\w+)["'],\s*["']url["']:\s*["']([^"']+)["']/g)].map((m) => ({ venue: m[1], url: m[2] })); ok("api 現在給的名單每一筆都過得了", list.length > 0 && linksOf(body(list)).length === list.length, list); } }
console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
