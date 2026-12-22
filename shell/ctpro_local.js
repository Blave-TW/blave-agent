/* CTPro 送單(電腦版 Windows 本機)— 主行程這一側;畫面在 renderer/trade.js(trCtp*)。
   四個動作都是 daemon 的 ctpro_local(daemon.js MAIN_ONLY_COMMANDS、runtime local_daemon.LOCAL_ONLY):
   folder 很快,照實回(資料夾被拒的原因碼 FOLDER_*);check／start／back 是長步驟(runtime 回 Deferred、要讀帳戶),
   這裡只等幾秒,收走了就回 SENT,結果看回報的 ctpro_local.last。路徑檔只有 runtime 寫(spec §5.7 ①)。
   資料夾的守門在 runtime(寫路徑檔的那一邊):這裡只開選擇器,選了什麼原樣交過去。
   不依賴 electron(tests/check_shell_ctpro.js 直接 require)。 */
const OPS = ["folder", "check", "start", "back", "close"];   // = runtime ctpro_local.LOCAL_OPS
const VENUES = ["capital", "president", "sinopac"];  // = runtime ctpro_local.VENUES
const DEFAULT_FOLDER = "C:\\Blave-CTPro";            // = runtime ctpro_local.DEFAULT_FOLDER
const TIMEOUT_MS = { folder: 15000, check: 5000, start: 5000, back: 5000, close: 5000 };
const ROOTS = ["TXF", "MXF", "TMF"];                 // = runtime ctpro_local.ROOTS(close:暫停中〔關閉部位〕只平那一個商品)
const codeOf = (err) => { const m = /^(?:\w+: )?([A-Z][A-Z_]+)(?::\s*(.*))?$/.exec(String(err || "")); return m ? { code: m[1], why: (m[2] || "").slice(0, 40) } : { code: "FAILED", why: "" }; };

function createCtpro({ host, win, pickDir, openDir }) {
  async function send(op, args) {
    const h = host();
    if (!h) return { code: "DAEMON_DOWN" };
    const r = await h.send("ctpro_local", Object.assign({ op }, args || {}), { trusted: true, timeoutMs: TIMEOUT_MS[op] });
    if (r && r.ok) return { code: "OK", result: r.result };
    if (r && r.error === "UNKNOWN_RESULT") return { code: "SENT" };   // daemon 收走了、還在跑:結果看狀態檔
    const c = codeOf(r && r.error);
    return c.code.indexOf("FOLDER_") === 0 && c.why ? { code: c.code, app: c.why } : { code: c.code };
  }
  async function step(op, o) {
    if (!win()) return { code: "NOT_WINDOWS" };
    if (OPS.indexOf(op) < 0) return { code: "BAD_ARGS" };
    if (op === "close") return ROOTS.indexOf(o && o.root) < 0 ? { code: "BAD_ARGS" } : send("close", { root: o.root });
    if (op === "back" && o && o.ctproOff === true) return send("back", { ctpro_off: true });   // 用戶勾了「CTPro 已關掉交易進行中」
    if (op !== "folder") return send(op);
    const venue = o && o.venue;
    if (VENUES.indexOf(venue) < 0) return { code: "BAD_ARGS" };
    let folder = DEFAULT_FOLDER;
    if (o.pick === true) {
      folder = await pickDir();
      if (!folder) return { code: "CANCELED" };
    }
    const r = await send("folder", { venue, folder });
    return Object.assign(r, { folder });
  }
  async function open(folder) {
    if (!win() || typeof folder !== "string" || !folder) return false;
    return (await openDir(folder)) === "";
  }
  return { step, open };
}
module.exports = { createCtpro, OPS, VENUES, ROOTS, DEFAULT_FOLDER, TIMEOUT_MS, codeOf };
