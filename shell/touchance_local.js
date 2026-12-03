/* 達錢 TOUCHANCE 行情連接(電腦版 Windows 本機)— 主行程這一側;畫面在 renderer/touchance.js。
   三個動作都是 daemon 的 touchance_local(daemon.js MAIN_ONLY_COMMANDS、runtime local_daemon.LOCAL_ONLY):
   check 是長步驟(daemon 回 Deferred,最長 60 秒),這裡只等 4 秒,收走了就回 SENT,結果看回報的 touchance_connect.check;
   start / stop 很快,照實回。沒有憑證:AppID／ServiceKey 是達錢公開範例的固定值,寫在 lib/touchance_quote.py,不經過這裡。
   不依賴 electron(tests/check_shell_touchance.js 直接 require)。 */
const OPS = ["check", "start", "stop"];   // = runtime touchance_local.LOCAL_OPS
const TIMEOUT_MS = { check: 4000, start: 10000, stop: 15000 };
const codeOf = (err) => { const m = /^(?:\w+: )?([A-Z][A-Z_]+)(?::|$)/.exec(String(err || "")); return m ? m[1] : "FAILED"; };

function createTouchance({ host, win }) {
  async function step(op) {
    if (!win()) return { code: "NOT_WINDOWS" };
    if (OPS.indexOf(op) < 0) return { code: "BAD_ARGS" };
    const h = host();
    if (!h) return { code: "DAEMON_DOWN" };
    const r = await h.send("touchance_local", { op }, { trusted: true, timeoutMs: TIMEOUT_MS[op] });
    if (r && r.ok) return { code: "OK", result: r.result };
    if (r && r.error === "UNKNOWN_RESULT") return { code: "SENT" };   // daemon 收走了、還在跑:結果看狀態檔
    return { code: codeOf(r && r.error) };
  }
  return { step };
}
module.exports = { createTouchance, OPS, TIMEOUT_MS, codeOf };
