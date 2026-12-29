// 一次測試一個暫存資料夾:自己和子行程在 TMPDIR 底下建的,跑完、變紅、被中斷都一起刪。規則同 _own_tmp.py。
// 用法:第一次用到 os.tmpdir() 之前 require("./_own_tmp.js")()。被 SIGKILL 的那次由下一次掃掉。BLAVE_KEEP_TMP=1 留著並印出位置
const fs = require("fs"), os = require("os"), path = require("path");
let mine = null;

function sweep(tmp, now) {
  for (const name of fs.readdirSync(tmp)) {
    const m = /^(?:bt|flat-turn)-(\d+)-/.exec(name), p = path.join(tmp, name);
    if (!m) continue;
    try {
      if (now - fs.statSync(p).mtimeMs < 3600e3) continue;
      process.kill(Number(m[1]), 0);
    } catch (e) {
      if (e.code === "ESRCH") try { fs.rmSync(p, { recursive: true, force: true }); } catch (_) { /* 刪不掉(唯讀的子資料夾):略過 */ }
    }
  }
}

module.exports = function use() {
  if (mine) return mine;
  const posix = process.platform !== "win32", keep = process.env.BLAVE_KEEP_TMP === "1";
  if (posix) sweep(os.tmpdir(), Date.now());
  const dir = mine = fs.mkdtempSync(path.join(os.tmpdir(), keep ? "bt-keep-" : `bt-${process.pid}-`));
  for (const k of ["TMPDIR", "TEMP", "TMP"]) process.env[k] = dir;
  const clean = () => {
    if (keep) { console.error(`(temp folder kept: ${dir})`); return; }
    try { fs.rmSync(dir, { recursive: true, force: true, maxRetries: 2 }); } catch (_) { /* 還有子行程在寫:下一次掃 */ }
  };
  process.on("exit", clean);
  // once:刪完還原成預設,再送一次給自己,結束的樣子跟沒有這支時一樣
  for (const sig of posix ? ["SIGINT", "SIGTERM", "SIGHUP", "SIGALRM"] : []) process.once(sig, () => { clean(); process.kill(process.pid, sig); });
  return dir;
};
