/* Loaded before main.js (`electron -r shim.js`), only in the folder build. What Electron would leave outside the folder on
   Windows is switched off here, so the app's own code stays as shipped:
     - a notification registers a COM class in HKCU and writes a Start menu shortcut for the app's id
     - the app id itself, login items, the protocol handler, the jump list and recent files belong to an installed Blave
   Notifications are written to data\folder.log instead. The tray icon and the window titles say which copy this is. */
"use strict";
const Module = require("module"), fs = require("fs"), path = require("path"), EV = require("events");
const E = require("electron"), { app } = E, MARK = "Blave 開發版（資料夾）";
const LOG = path.join(process.env.BLAVE_HOME, "..", "folder.log");
const say = (s) => { try { fs.appendFileSync(LOG, `${new Date().toISOString()} ${s}\n`); } catch (_) { /* no log, same behaviour */ } };

const setId = app.setAppUserModelId && app.setAppUserModelId.bind(app);
app.setAppUserModelId = () => { if (setId) setId("org.blave.desktop.folder"); };
for (const k of ["setLoginItemSettings", "setAsDefaultProtocolClient", "removeAsDefaultProtocolClient", "setUserTasks", "setJumpList", "addRecentDocument", "clearRecentDocuments"])
  app[k] = () => { say("skipped " + k); return false; };

class Notification extends EV {
  constructor(o) { super(); this.o = o || {}; }
  static isSupported() { return true; }
  show() { say("notification: " + JSON.stringify({ title: this.o.title, body: this.o.body })); }
  close() {}
}
class Tray extends E.Tray {
  constructor(...a) { super(...a); super.setToolTip(MARK); }
  setToolTip(t) { super.setToolTip(`${MARK} ${t}`); }
}
app.on("browser-window-created", (_e, w) => {
  w.on("page-title-updated", (e) => { e.preventDefault(); w.setTitle(MARK); });
  w.setTitle(MARK);
});
const over = { Notification, Tray };
const front = new Proxy(E, { get: (t, k) => (Object.prototype.hasOwnProperty.call(over, k) ? over[k] : t[k]) });
const load = Module._load;
Module._load = function (req, ...a) { return req === "electron" ? front : load.call(this, req, ...a); };
say(`start pid ${process.pid}`);
