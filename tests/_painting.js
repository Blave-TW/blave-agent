// 開窗測試共用:真的按下去之前,先確認那一頁正在畫。
//
// 測試視窗被別的視窗蓋住時,macOS 會停掉它的畫面:才開的分頁一格都不畫,滑鼠與按鍵送得出去、頁面收不到。
// 那時紅的是「按了沒反應」,看起來像產品壞了。這裡只管前提成不成立:
//   在畫 → 照常按;沒在畫 → 把測試視窗帶回最上層(不搶鍵盤焦點)再等;還是沒有 → 丟例外,那支測試算沒過。
// 不替測試重按、不改判準、不略過。
//
//   await PAINT.ready(win, [wc, frame]);           每一格都要在畫;frame = 要按的東西所在的 iframe(任何有 executeJavaScript 的)
//   catch (e) { ok(PAINT.label(e) || "…", false, …) }
const NAME = "測試視窗沒在畫", PAGE_ONLY = "測試視窗有在畫、分頁沒畫(先查產品,不要直接重跑)";
const nap = (ms) => new Promise((r) => setTimeout(r, ms));
// 跟產品問同一件事(shell/browser/index.js pageVisible),多要一格:連著兩格才算有在畫。在頁面裡跑
const FRAMES = 'document.visibilityState!=="visible"?false:new Promise((r)=>{requestAnimationFrame(()=>requestAnimationFrame(()=>r(true)));setTimeout(()=>r(false),1000)})';
const one = (f) => Promise.race([Promise.resolve().then(() => f.executeJavaScript(FRAMES)).then((x) => x === true, () => false), nap(3000).then(() => false)]);

async function painting(frames, ms) {
  for (const end = Date.now() + ms; ;) {
    if ((await Promise.all(frames.map(one))).every(Boolean)) return true;
    if (Date.now() >= end) return false;
    await nap(100);
  }
}
/** o:{ before, after } 帶回來之前、之後各等多久(毫秒) */
async function ready(win, frames, o) {
  const { before, after } = Object.assign({ before: 3000, after: 10000 }, o), t0 = Date.now(), waited = () => ((Date.now() - t0) / 1000).toFixed(1) + " 秒";
  if (!frames.length || !frames.every((f) => f && f.executeJavaScript)) throw new Error("PAINT.ready: 沒有給要看的頁面");
  if (await painting(frames, before)) { if (Date.now() - t0 > 1000) console.log("      等了 " + waited() + "才在畫"); return; }
  // 之後就留在最上層:放回去的話,正在用電腦的人點一下又蓋住
  win.setAlwaysOnTop(true); win.showInactive();
  if (await painting(frames, after)) { console.log("      測試視窗原本沒在畫,帶回最上層之後有了(共等 " + waited() + ")"); return; }
  // 外層視窗自己在畫、裡面的分頁卻沒有:不是被蓋住,可能是產品沒把分頁畫出來。兩種要分開說,不然會被當成重跑就好
  const spent = waited(), name = (await one(win.webContents)) ? PAGE_ONLY : NAME;
  throw Object.assign(new Error(name + ":帶回最上層之後還是沒有,共等 " + spent), { painting: name });
}
const label = (e) => (e && e.painting) || null;

module.exports = { ready, label };
