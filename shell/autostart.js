/* 開機自動開啟 Blave(spec desktop-autostart-2026-12-03)。Electron 的 app 由呼叫端傳進來,tests/check_shell_autostart.js 用假物件跑。
   Mac 走 SMAppService(mainAppService),開或關以 status 為準:在系統設定關掉時 openAtLogin 可能還是 true。
   Windows 寫 HKCU Run,機碼名是 NAME,帶 --blave-login 認出開機啟動。讀的時候不能看 openAtLogin:Electron 只拿 App ID
   那個機碼名去比(browser_win.cc GetLoginItemSettings),那一筆我們從來不寫,永遠是 false;要在 launchItems 找 NAME 這一筆,
   工作管理員停用的(enabled false)算關。NAME 不能改也不能拿掉,舊用戶會留下兩筆機碼;args 不比,Chromium 會把開關參數拆掉 */
const ARG = "--blave-login";
const NAME = "Blave";
const MAC_TYPE = "mainAppService";

// 開發版會註冊到 Electron 本體;Mac 不在「應用程式」時登入項目指到之後不存在的路徑(DMG、App Translocation)
function supported({ platform, packaged, headless, inApps }) {
  if (!packaged || headless) return false;
  if (platform === "darwin") return inApps === true;
  return platform === "win32";
}
const query = (platform, exe) => (platform === "darwin" ? { type: MAC_TYPE } : { path: exe, args: [ARG] });
const samePath = (a, b) => typeof a === "string" && typeof b === "string" && a.toLowerCase() === b.toLowerCase();
function isOn(app, platform, exe) {
  let s;
  try { s = app.getLoginItemSettings(query(platform, exe)) || {}; } catch (_) { return false; }
  if (platform === "darwin") return typeof s.status === "string" ? s.status === "enabled" : s.openAtLogin === true;
  return (Array.isArray(s.launchItems) ? s.launchItems : []).some((i) => i && i.name === NAME && samePath(i.path, exe) && i.enabled !== false);
}
// 回系統實際狀態,不回呼叫端要的值:Mac 可能要用戶核准
function apply(app, platform, exe, on) {
  const win = platform === "win32" ? { name: NAME, ...(on ? { enabled: true } : {}) } : {};
  try { app.setLoginItemSettings({ openAtLogin: on === true, ...query(platform, exe), ...win }); } catch (e) { console.error("[autostart] " + ((e && e.message) || e)); }
  return isOn(app, platform, exe);
}
function openedAtLogin(app, platform, argv) {
  if (platform === "win32") return Array.isArray(argv) && argv.includes(ARG);
  if (platform !== "darwin") return false;
  try { return (app.getLoginItemSettings({ type: MAC_TYPE }) || {}).wasOpenedAtLogin === true; } catch (_) { return false; }
}
// 本機用真錢啟動下單成功那一下才替他打開;pref 是 ui-prefs 的 loginItem,有布林值 = 決定過(含用戶關掉的),不再動
const autoPlan = ({ pref, real, supported: sup }) => sup === true && real === true && typeof pref !== "boolean";
/* 開機提醒(Wei 12-03):本機對帳器每次開 app 都是停的,開機啟動後要提醒用戶按「啟動下單」。
   只發給上次在用真錢自動下單、不是自己暫停的人(暫停是他自己的動作,§2 不回音)。
   liveMark:true／false 寫進 ui-prefs tradeLiveReal;null = 看不出來(剛啟動、對帳器死掉、結束中收工)不動,所以重開機前那一刻的狀態留得住。
   paperOnly = 在下單的只有模擬帳戶;null = 模擬在下單、真錢帳戶沒暫停卻沒在跑,一樣不動 */
function liveMark({ live, paperOnly, halted, quitting }) {
  if (quitting) return null;
  if (live) return paperOnly === null ? null : !paperOnly;
  return halted ? false : null;
}
// 畫面交字之前等著(中文用戶不先看到英文);等太久用英文退路照發。回 true 發、false 不發、null 再等
const LABEL_WAIT_MS = 60000;
function bootNotify({ wasLiveReal, labelsIn, hidden, live, waitedMs }) {
  if (wasLiveReal !== true || !hidden || live) return false;
  return labelsIn || waitedMs >= LABEL_WAIT_MS ? true : null;
}
module.exports = { supported, isOn, apply, openedAtLogin, autoPlan, liveMark, bootNotify, LABEL_WAIT_MS, ARG };
