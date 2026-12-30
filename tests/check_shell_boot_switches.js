// shell/main.js 開頭的啟動參數檢查。把原文切出來跑,不起 Electron。
// 跑法:node tests/check_shell_boot_switches.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
let red = 0; const t = (n, ok, got) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || got === undefined ? "" : "  → " + JSON.stringify(got))); if (!ok) red++; };

const from = src.indexOf("const BAD_SWITCHES = ["), to = src.indexOf("\n}\n", src.indexOf("\nif (badArg) {"));
if (from < 0 || to < from) { console.log("FAIL  找不到啟動參數檢查的原文"); process.exit(1); }
const block = src.slice(from, to + 3);

// 名單在這裡另抄一份:main.js 少一個、多一個都紅
const NAMES = ["remote-debugging-port", "remote-debugging-pipe", "log-net-log", "ssl-key-log-file", "js-flags", "trace-startup", "enable-tracing",
  "trace-config-file", "trace-perfetto-config-file", "enable-background-tracing", "ignore-certificate-errors", "ignore-certificate-errors-spki-list",
  "use-mock-cert-verifier-for-testing", "disable-web-security", "unsafely-treat-insecure-origin-as-secure", "use-mock-keychain", "user-data-dir",
  "renderer-cmd-prefix", "utility-cmd-prefix", "gpu-launcher", "browser-subprocess-path"];
const MARK = "VALUE_MARK_7f3a";

// 整段原文在假的 app 裡跑一次。sw:帶了哪些參數(值一律是 MARK)
function boot({ sw = [], packaged = true, release = true, langs = ["zh-Hant-TW"], platform = "win32", env = {}, boxThrows = false }) {
  const log = [], ev = [], box = [];
  const cl = { hasSwitch: (s) => sw.includes(s), getSwitchValue: (s) => (sw.includes(s) ? MARK : "") };
  const ctx = {
    app: { isPackaged: packaged, commandLine: cl, exit: (c) => ev.push("exit:" + c), getPreferredSystemLanguages: () => { if (langs === "throw") throw new Error("not ready"); return langs; } },
    dialog: { showErrorBox: (title, body) => { ev.push("box"); box.push({ title, body }); if (boxThrows) throw new Error("no box"); } },
    mainLog: { write: (m) => log.push(m) },
    process: { env, platform, argv: ["blave", ...sw.map((s) => `--${s}=${MARK}`)] },
    require: (p) => { if (p !== "./package.json") throw new Error("unexpected require " + p); return release ? { blaveRelease: true } : {}; },
  };
  let threw = null;
  try { vm.runInNewContext(block, ctx); } catch (e) { threw = String(e); }
  return { log, ev, box, env, threw };
}
const quiet = (r) => !r.threw && !r.ev.length && !r.box.length && !r.log.length;

// ① 擋哪些
const missed = NAMES.filter((s) => boot({ sw: [s] }).ev.join() !== "box,exit:1");
t("正式版:名單上每一個都擋", missed.length === 0, missed);
const loose = NAMES.filter((s) => !quiet(boot({ sw: [s], release: false })) || !quiet(boot({ sw: [s], packaged: false })) || !quiet(boot({ sw: [s], packaged: false, release: false })));
t("一般打包、開發版:都不擋", loose.length === 0, loose);
t("正式版沒帶參數:照常開,不跳框、不寫 log", quiet(boot({})));
const over = ["updated", "blave-login", "proxy-server"].filter((s) => !quiet(boot({ sw: [s] })));
t("更新後重開、開機自動開、代理設定:照常開", over.length === 0, over);

const listed = vm.runInNewContext("[" + (block.match(/^const BAD_SWITCHES = \[([\s\S]*?)\];$/m) || ["", ""])[1] + "]");
t("名單跟這裡抄的完全相同", JSON.stringify([...listed].sort()) === JSON.stringify([...NAMES].sort()), [...listed].filter((s) => !NAMES.includes(s)).concat(NAMES.filter((s) => !listed.includes(s))));

// ② 環境變數
const envs = () => ({ SSLKEYLOGFILE: MARK, sslkeylogfile: MARK, SslKeyLogFile: MARK, PATH: "/bin", SSL_CERT_FILE: "/c" });
t("正式版:大寫、小寫、混寫都清,別的不動", JSON.stringify(boot({ env: envs() }).env) === '{"PATH":"/bin","SSL_CERT_FILE":"/c"}', boot({ env: envs() }).env);
t("一般打包、開發版:環境變數不動", [{ release: false }, { packaged: false }].every((o) => Object.keys(boot({ env: envs(), ...o }).env).length === 5));

// ③ 跳一句再退出
{ const r = boot({ sw: ["user-data-dir"] }); t("先跳框、再退出", r.ev.join() === "box,exit:1", r.ev); }
{ const r = boot({ sw: ["user-data-dir"], boxThrows: true }); t("框出錯:照樣退出", !r.threw && r.ev.join() === "box,exit:1", [r.threw, r.ev]); }
{ const bad = NAMES.filter((s) => { const r = boot({ sw: [s] }), all = JSON.stringify([r.log, r.box]); return all.includes(MARK) || r.log.join() !== "[boot] refused start switch: " + s || !r.box[0].body.includes(`--${s}`); });
  t("框和 log 都有參數名、都沒有值", bad.length === 0, bad); }

// ④ 字(核准的原文另抄一份)
const ZH = "Blave 沒打開", EN = "Blave didn’t open", F = "user-data-dir";
const zhB = (mac) => `Blave 不允許捷徑裡的 --${F}。從捷徑拿掉它，或從${mac ? "「應用程式」" : "「開始」功能表"}打開 Blave。`;
const enB = (mac) => `Blave doesn’t allow --${F} in its shortcut. Remove it from the shortcut, or open Blave from ${mac ? "your Applications folder" : "the Start menu"}.`;
const said = (langs, platform) => { const r = boot({ sw: [F], langs, platform }); return r.ev.join() === "box,exit:1" ? r.box[0] : r; };
const same = (b, title, body) => b.title === title && b.body === body;
for (const [platform, mac] of [["win32", false], ["darwin", true]]) {
  t(`${platform}:中文系統出中文`, ["zh-Hant-TW", "zh-TW", "zh-Hans-CN", "ZH"].every((l) => same(said([l, "en-US"], platform), ZH, zhB(mac))), said(["zh-TW"], platform));
  t(`${platform}:其他語言出英文(只看第一順位)`, ["en-US", "ja-JP", "es"].every((l) => same(said([l, "zh-TW"], platform), EN, enB(mac))), said(["ja-JP"], platform));
  t(`${platform}:讀不到或讀取出錯,中英一起放、中文在前`, [[], [""], null, undefined, "throw"].every((l) => same(said(l === undefined ? null : l, platform), `${ZH} / ${EN}`, `${zhB(mac)}\n\n${enB(mac)}`)), said("throw", platform));
}

// ⑤ 原文鎖:三處都在最外層,而且在 app ready 之前
const ready = src.indexOf("app.whenReady()");
const at = (re) => { const m = src.match(re); return m ? m.index : -1; };
const calls = [at(/^dropKeyLog\(process\.env, app\.isPackaged, RELEASE_PKG\);$/m), at(/^const badArg = badSwitch\(\(s\) => app\.commandLine\.hasSwitch\(s\), app\.isPackaged, RELEASE_PKG\);$/m), at(/^if \(badArg\) \{$/m)];
t("清環境變數 → 檢查 → 擋下,照這個順序,都在 app.whenReady 之前", ready > 0 && calls.every((i, n) => i > 0 && i < ready && (n === 0 || i > calls[n - 1])), [ready, calls]);
t("各只叫一次", (src.match(/\bdropKeyLog\(/g) || []).length === 2 && (src.match(/\bbadSwitch\(/g) || []).length === 2);

console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
