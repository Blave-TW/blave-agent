/* 用戶要的標的或週期 Blave 沒有資料(lib/drawings.py 寫的 state/data_gaps.jsonl,只有分類、沒有標的代號)→ 使用統計事件 data_gap。
   檔在 agent 與用戶策略寫得到的地方,內容不可信:每個值照 SPEC 的列舉重驗,不合的整行丟。
   游標是位元組位移,放在外殼自己的 state:沒有游標從 0 讀(第一筆也要算到),檔案變小就歸零。
   main.js 每分鐘掃一次。tests/check_shell_datagaps.js */
"use strict";
const fs = require("fs"), path = require("path");

const SPEC = require("./telemetry").EVENTS.data_gap;
const READ_MAX = 256 * 1024;

/** file 裡還沒看過的行 → 事件屬性;讀完把游標往後推(只推到最後一個完整的行) */
function read(file, cursorFile) {
  let size = 0; try { const st = fs.lstatSync(file); if (!st.isFile()) return []; size = st.size; } catch (_) { return []; }
  let at = 0; try { const c = JSON.parse(fs.readFileSync(cursorFile, "utf8")); if (c && Number.isInteger(c.at) && c.at >= 0) at = c.at; } catch (_) { at = 0; }
  if (at > size) at = 0;
  if (at === size) return [];
  let buf; try { const fd = fs.openSync(file, "r"); try { buf = Buffer.alloc(Math.min(size - at, READ_MAX)); buf = buf.subarray(0, fs.readSync(fd, buf, 0, buf.length, at)); } finally { fs.closeSync(fd); } } catch (_) { return []; }
  const end = buf.lastIndexOf(10) + 1;
  const next = end ? at + end : buf.length === READ_MAX ? at + buf.length : at;   // 一整段都沒有換行:不是我們寫的,跳過
  const out = [];
  for (const line of buf.subarray(0, end).toString("utf8").split("\n")) {
    let o; try { o = JSON.parse(line); } catch (_) { continue; }
    if (!o || typeof o !== "object") continue;
    const p = { market: o.market, interval: o.interval, why: o.why, src: "drawing" };
    if (Object.keys(SPEC).every((k) => SPEC[k].indexOf(p[k]) >= 0)) out.push(p);
  }
  if (next !== at) try { fs.mkdirSync(path.dirname(cursorFile), { recursive: true }); fs.writeFileSync(cursorFile + ".tmp", JSON.stringify({ at: next }), { mode: 0o600 }); fs.renameSync(cursorFile + ".tmp", cursorFile); } catch (_) { /* 下一輪再寫 */ }
  return out;
}

module.exports = { SPEC, read };
