/* 開機自動開啟 Blave(spec desktop-autostart-2026-12-03)。Electron 的 app 由呼叫端傳進來,tests/check_shell_autostart.js 用假物件跑。
   Mac 走 SMAppService(mainAppService),開或關以 status 為準:在系統設定關掉時 openAtLogin 可能還是 true。
   Windows 寫 HKCU Run,帶 --blave-login 認出開機啟動;讀的時候要帶同一組 path／args,openAtLogin 才準;工作管理員停用的那筆算關 */
const ARG = "--blave-login";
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
  if (s.openAtLogin !== true) return false;
  const it = (Array.isArray(s.launchItems) ? s.launchItems : []).find((i) => i && samePath(i.path, exe));
  return !(it && it.enabled === false);
}
// 回系統實際狀態,不回呼叫端要的值:Mac 可能要用戶核准
function apply(app, platform, exe, on) {
  const win = platform === "win32" ? { name: "Blave", ...(on ? { enabled: true } : {}) } : {};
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
module.exports = { supported, isOn, apply, openedAtLogin, autoPlan, ARG };
