// 帶給 api 的電腦版版號:連接 Hyperliquid(本機、雲端兩支)、雲端狀態、雲端指令、帳號狀態都帶 app_version／X-Blave-App-Version,
// 只有版號;讀不到就不帶、照樣送。main.js 的函式切原文出來跑,不開 Electron。跑法:node tests/check_shell_send_version.js
const fs = require("fs"), os = require("os"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), PKG = require("../shell/package.json").version;
const { sendVersion } = require("../shell/minversion.js");
const H = require("../shell/hyperliquid_local.js"), CMD = require("../shell/cloudcmd.js"), CL = require("../shell/cloud.js");
let red = 0; const t = (n, ok, got) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || got === undefined ? "" : "  " + JSON.stringify(got))); if (!ok) red++; };
const J = JSON.stringify, keys = (o) => Object.keys(o).sort();
const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
const cut = (head) => { const i = main.indexOf("\n" + head); if (i < 0) throw new Error("main.js 找不到 " + head); return main.slice(i + 1, main.indexOf("\n}\n", i) + 2); };
const line = (head) => { const i = main.indexOf("\n" + head); if (i < 0) throw new Error("main.js 找不到 " + head); return main.slice(i + 1, main.indexOf("\n", i + 1)); };

const THROW = () => { throw new Error("no version"); };
const BAD = [THROW, () => "", () => undefined, () => null, () => 28, () => "dev", () => "0.2", () => "0.2.8\r\nX-Evil: 1", () => "0.2.8 mac", () => "v0.2.8"];
t("sendVersion:A.B.C 與預發佈尾碼原樣帶", ["0.2.8", "0.2.8-beta.1", "10.0.12"].every((v) => sendVersion(() => v) === v));
t("sendVersion:丟例外、空的、不是字串、不像版號、夾換行 → null", BAD.every((f) => sendVersion(f) === null));

/* main.js 那四處照原文跑;app 與 package.json 換成假的,createX 是真的模組,post／getJSON 記下送了什麼 */
function rig({ packaged, version, pkg = PKG }) {
  const R = { posts: [], gets: [], dir: fs.mkdtempSync(path.join(os.tmpdir(), "blave-ver-")) };
  const creds = () => ({ token: "tok", appSecret: "sec", who: "w" });
  const app = { isPackaged: packaged, getVersion: version, getPath: () => R.dir };
  const req = (m) => (m === "./package.json" ? { get version() { return typeof pkg === "function" ? pkg() : pkg; } }
    : m === "./telemetry" ? { anyBacktest: () => false, statusHeaders: () => ({ "X-Blave-Telemetry": "off" }) } : require(path.join(SHELL, m)));
  const env = { app, require: req, API_BASE: "https://x", blaveCreds: creds, BrowserWindow: { getAllWindows: () => [] },
    postJSON: async (u, b) => { R.posts.push([u.replace("https://x", ""), JSON.parse(J(b))]); return { status: 503, body: {} }; },
    getJSON: async (u, h) => { R.gets.push([u.replace("https://x", ""), h]); return { status: 503, body: {} }; },
    safeStorage: {}, _tradeHost: null, openExternalSafe() {}, tm: () => ({ installId: () => "i", isEnabled: () => false }),
    loadToken: () => "acct", syncDataAccess() {}, currentWho: () => "w", loadConnection: () => null, STRAT_DIR: () => R.dir, rotator: () => ({ recover: async () => false }), isOurPageUrl: () => false };
  const src = "let _cloud = null, _cloudCmd = null, _hyperliquid = null, btSeen = false, authRevoked = false;\n"
    + [line("const apiVersion = "), cut("function cloudHost("), cut("function cloudCmd("), cut("function hyperliquid("), cut("async function accountStatus(")].join("\n")
    + "\nreturn { cloudHost, cloudCmd, hyperliquid, accountStatus };";
  Object.assign(R, new Function(...Object.keys(env), src)(...Object.values(env)));
  return R;
}
/* 四條路各送一次 → { 路徑: 那次的 body／headers } */
async function sendAll(o) {
  const R = rig(o), out = {};
  await R.cloudHost().refresh(true);
  await R.cloudCmd().send("halt", {});
  await R.hyperliquid().connect({ env: "cloud", account: "new", lang: "zh", guard: () => true });
  await R.accountStatus();
  for (const [u, b] of R.posts.concat(R.gets)) out[u] = b;
  fs.rmSync(R.dir, { recursive: true, force: true });
  return out;
}
const HL = H.CLOUD_ENDPOINT, STATE = CL.ENDPOINT, SEND = CMD.ENDPOINT, STATUS = "/openclaw/proxy/v1/account_status";
const got = (o) => [o[HL], o[STATE], o[SEND]].map((b) => b && b.app_version).concat(o[STATUS] && o[STATUS]["X-Blave-App-Version"]);

(async () => {
  t("端點常數都在", [HL, STATE, SEND].every((e) => typeof e === "string" && e), [HL, STATE, SEND]);
  const p = await sendAll({ packaged: true, version: () => "0.2.8" });
  t("打包版:四條路都帶 app.getVersion()", J(got(p)) === J(Array(4).fill("0.2.8")), got(p));
  t("欄位恰好是這些(只多版號與「認得下單設定讀不到那兩種列」,沒有別的裝置資訊)", J(keys(p[STATE])) === '["app_secret","app_version","settings_unread","token"]' && p[STATE].settings_unread === 1 && J(keys(p[SEND])) === '["app_secret","app_version","args","cmd","request_id","token"]'
    && J(keys(p[HL])) === '["account","app_secret","app_version","lang","request_id","token"]' && J(keys(p[STATUS])) === '["X-Blave-App-Version","X-Blave-Telemetry","x-api-key"]', p);
  const d = await sendAll({ packaged: false, version: () => "44.13.3" });
  t("開發版:帶 shell/package.json 的版號,不是 Electron 的", J(got(d)) === J(Array(4).fill(PKG)), got(d));
  for (const [name, o] of [["打包版丟例外", { packaged: true, version: THROW }], ["打包版空字串", { packaged: true, version: () => "" }], ["開發版 package.json 讀不到", { packaged: false, version: () => "44.13.3", pkg: THROW }]]) {
    const n = await sendAll(o);
    t("讀不到版號(" + name + "):四條路照樣送,只少那一欄", [HL, STATE, SEND].every((u) => n[u] && J(keys(n[u])) === J(keys(p[u]).filter((k) => k !== "app_version")))
      && n[STATUS] && J(keys(n[STATUS])) === J(keys(p[STATUS]).filter((k) => k !== "X-Blave-App-Version")), n);
  }

  const hlSrc = fs.readFileSync(path.join(SHELL, "hyperliquid_local.js"), "utf8");
  t("本機連接(/pending)跟雲端那支走同一個 api()", (hlSrc.match(/\bpost\(/g) || []).length === 1 && /\bapi\(LOCAL_ENDPOINT/.test(hlSrc) && /\bapi\(CLOUD_ENDPOINT/.test(hlSrc));

  console.log(red ? `\n${red} 紅` : "\n全綠");
  process.exit(red ? 1 : 0);
})();
