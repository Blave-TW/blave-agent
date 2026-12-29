/* 團隊主機(電腦版 0.2.0):設定 › 團隊、同意／移除／關掉／退出四個框、帳號與方案的成員版、雲端視角的團隊字。
   設計 .claude/output/designer/team-mvp-d0-2026-12-08(v2 SPEC + mockup-desktop.html);spec team-shared-host-mvp-2026-12-08 §3、§4.4、§5.3、§6、§8。
   主行程那一半在 shell/team.js(白名單、憑證、app_version)。總開關 main.js TEAM_ON 關著、或 api 沒明說這個帳號能用(讀團隊頁回
   eligible: true)時:分類鈕不出、這裡的每個入口回 false/null,app.js／trade.js 的呼叫點走原本那條,畫面跟 0.1.73 逐字相同。
   名字與團隊名是別人填的字:一律 textContent、截 20 字(spec §3.6 S11);代入後才補中英之間的空格(teamZs)。 */
const TEAM = { on: false, eligible: null, data: null, usage: null, loading: false, readErr: null, refused: null, msg: null, copied: false,
  gen: 0, inflight: false, failAt: 0, askN: 0, audit: { open: false, data: null, err: false, busy: false } };
// 畫面函式(帳號頁、雲端起點)順手補讀團隊時的節流:同時只一個請求、失敗後隔這麼久才再試(稽核 P1-2:失敗會重畫、重畫又重打)
const TEAM_RETRY_MS = 60 * 1000;
// 還不知道能不能用(eligible null)時問失敗:自己排下一次再問,間隔 1、2、4、8、16 分鐘封頂(其他畫面入口在 eligible 確定前都不會補讀)
function teamAskLater() {
  const gen = TEAM.gen, wait = TEAM_RETRY_MS * Math.pow(2, Math.min(TEAM.askN, 4)); TEAM.askN++;
  setTimeout(() => { if (gen === TEAM.gen && TEAM.eligible === null) teamEnsure(); }, wait + 50);
}
const TEAM_NAME_MAX = 20;

// eligible:api 讀團隊頁回的 eligible(名單外 false);null = 還沒問到或問失敗,當不能用。UPDATE_APP 只回給名單內的人,算能用
function teamFlag() { return TEAM.on === true; }
function teamOn() { return teamFlag() && TEAM.eligible === true; }
function teamClean(s) { return typeof s === "string" ? s.replace(/[\u0000-\u001f\u007f-\u009f​-‏‪-‮⁦-⁩]/g, "").trim().slice(0, TEAM_NAME_MAX) : ""; }
function teamZs(s) { return LANG !== "zh" ? s : s.replace(/([一-鿿])([A-Za-z0-9])/g, "$1 $2").replace(/([A-Za-z0-9])([一-鿿])/g, "$1 $2"); }
// 名字是別人填的字:代入時排在最後,名字裡寫了 {m} 之類的佔位不會再被換掉(i18n.js t() 依物件順序逐一替換)
const TEAM_NAME_VARS = ["name", "owner", "team"];
function tt(k, v) {
  if (!v) return t(k);
  const o = {};
  Object.keys(v).filter((x) => TEAM_NAME_VARS.indexOf(x) < 0).forEach((x) => { o[x] = v[x]; });
  TEAM_NAME_VARS.filter((x) => x in v).forEach((x) => { o[x] = v[x]; });
  return teamZs(t(k, o));
}
function teamMD(iso) { const d = new Date(iso); return isNaN(d) ? "" : String(d.getMonth() + 1).padStart(2, "0") + "/" + String(d.getDate()).padStart(2, "0"); }
// 扣款日已經過了、還沒扣到(整點續扣還沒跑,或在等鏈上的 USDT):那天不能再印成續扣日
const teamDue = (iso) => Date.parse(iso) <= Date.now();
function teamEl(tag, cls, txt) { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }
function teamBtn(cls, label, on, k) { const b = teamEl("button", cls, label); b.type = "button"; if (k) b.dataset.k = k; if (on) b.addEventListener("click", on); return b; }
function teamAct(action) { trackEvent("team_action", { action }); }

/* ── 狀態 ── */
const teamRole = () => (TEAM.data && ["owner", "member", "none"].indexOf(TEAM.data.role) >= 0 ? TEAM.data.role : null);
// 共用中 = 團隊主機開著(api team_host_detail.enabled_at)。v2 沒有「團隊主機 已開」那一列:有本期 AI 欄與額度那一行就代表在共用
const teamSharing = () => !!(TEAM.data && TEAM.data.role === "owner" && TEAM.data.team_host_detail && TEAM.data.team_host_detail.enabled_at);
const teamOwnerName = () => { const m = TEAM.data && Array.isArray(TEAM.data.members) ? TEAM.data.members.find((x) => x && x.owner) : null; return m ? teamClean(m.name) : ""; };
const teamName = () => teamClean(TEAM.data && TEAM.data.team && TEAM.data.team.name);
// 成員的 AI 由團隊付(account_status 的 payer;spec §5.3)。開關關著一律 false
function teamPayer() { return teamOn() && !!acct && acct.payer === "team"; }
function teamPayerName() { return (teamPayer() && teamClean(acct.payer_name)) || teamOwnerName(); }
// 雲端狀態信封上的團隊主機(cloud.js teamHostOf);開關關著或單人主機 = null
function teamCloud(st) { const c = teamOn() && st && st.cloud && st.cloud.code === "OK" ? st.cloud : null; return c && c.team_host ? c : null; }
function teamCloudMember(st) { const c = teamCloud(st); return !!c && c.team_host.role === "member"; }

/* ── 分類鈕與載入 ── */
function teamCatSync() {
  if (TEAM.eligible === null) teamEnsure();
  teamCatPaint();
}
function teamCatPaint() {
  const b = document.querySelector('.set-cat[data-set-cat="team"]'); if (!b) return;
  const show = teamOn() && hasToken;
  b.hidden = !show;
  if (!show && b.getAttribute("aria-current") === "true") setCat("display");
}
async function teamLoad() {
  if (!teamFlag() || !hasToken || TEAM.eligible === false) return null;
  const gen = TEAM.gen;
  TEAM.loading = !TEAM.data; if (TEAM.loading) teamPaint();
  TEAM.inflight = true;
  let r = null;
  try { r = await window.blave.team("team", {}).catch(() => null); } finally { if (gen === TEAM.gen) TEAM.inflight = false; }
  if (gen !== TEAM.gen) return null;   // 在途時換了帳號:這一份是上一個人的
  TEAM.loading = false;
  if (r && r.ok && r.body.eligible === false) { TEAM.eligible = false; TEAM.data = null; TEAM.readErr = null; teamCatPaint(); teamPaint(); return null; }
  if (r && r.ok && r.body.eligible === true) { TEAM.eligible = true; TEAM.data = r.body; TEAM.readErr = null; TEAM.failAt = 0; TEAM.askN = 0; }
  else if (r && r.code === "ACCOUNT_CHANGED") { teamReset(); return null; }
  else { if (r && r.code === "UPDATE_APP") TEAM.eligible = true; TEAM.readErr = r && r.code === "UPDATE_APP" ? "team.err.update" : "team.readFail"; TEAM.failAt = Date.now(); if (TEAM.eligible === null) teamAskLater(); }
  teamCatPaint();
  if (!teamOn()) return null;
  if (teamSharing()) { const u = await window.blave.team("ai_usage", {}).catch(() => null); if (gen !== TEAM.gen) return null; TEAM.usage = u && u.ok ? u.body : null; } else TEAM.usage = null;
  teamPaint();
  if (!$("set-plan").hidden) planPaint();
  if (typeof envPlanChanged === "function") envPlanChanged();   // 雲端起點那句「等 X 開放」照新讀到的團隊重畫
  return TEAM.data;
}
// 畫面函式裡要團隊資料時叫這支,不直接叫 teamLoad:已有資料、在途、剛失敗過都不打
function teamEnsure() {
  if (!teamFlag() || !hasToken || TEAM.data || TEAM.inflight || Date.now() - TEAM.failAt < TEAM_RETRY_MS) return;
  teamLoad();
}
// 登出、登入、換帳號(app.js 每個作廢策略庫快取的地方一起叫):上一個帳號的團隊、邀請連結、用量都不能留在畫面上;在途的回應由 gen 丟掉
function teamReset() {
  TEAM.gen++; TEAM.eligible = null; TEAM.data = null; TEAM.usage = null; TEAM.readErr = null; TEAM.refused = null; TEAM.msg = null; TEAM.copied = false;
  TEAM.inflight = false; TEAM.failAt = 0; TEAM.askN = 0; TEAM.audit = { open: false, data: null, err: false, busy: false };
  TEAM_BAL.state = null; TEAM_ERR.text = null; TEAM_ERR.refusal = null;
  if (typeof trHlFeeReset === "function") trHlFeeReset();
  if (typeof trOvOwner === "function") trOvOwner();
  teamCatPaint();
  teamPaint();
}
// 每次進 設定 › 團隊:本機記的拒收碼(同意時 api 回的)丟掉,照 api 現況重讀 machine_refusal
function teamOpen() { TEAM.msg = null; TEAM.refused = null; TEAM.audit.open = false; teamPaint(); teamLoad(); }

/* ── 錯誤碼 → 句子 ── */
function teamErrText(r, ctx) {
  const c = r && r.code;
  if (c === "UPDATE_APP") return t("team.err.update");
  if (c === "TRY_AGAIN" || c === "JOIN_BUSY" || c === "RATE_LIMITED" || c === "PLAN_BUSY") return t("team.err.busy");
  if (c === "TEAM_FULL") return t("team.j.full", { max: (TEAM.data && TEAM.data.team && TEAM.data.team.member_max) || 20 });
  if (c === "ALREADY_IN_TEAM") return t("team.j.other");
  if (c === "HAS_PENDING") return t("team.err.hasPending");
  if (c === "TEAM_HOST_SSH_NOT_READY") return t("team.err.sshNotReady");   // 平台還沒把這台的 SSH 收緊套好:沒開主機、沒扣錢
  if (c === "TEAM_HOST_STOPPED") return t("team.r.stopped");
  if (c === "TEAM_HOST_NO_REPORT") return t("team.r.noReport");
  if (c === "TEAM_HOST_UPDATE_MACHINE") return t("team.r.update");
  if (c === "TEAM_PAY_FAILED") return t({ declined: "team.j.declined", wallet_short: "team.j.short", no_card: "team.j.noFunds" }[r.cause] || "team.err.generic");
  return t("team.err.generic");
}
/* 不能共用的原因(設計 v2 §二、§十第七輪,照表的順序只出第一句;放在邀請連結下一行):開關(api 先問)→ 沒有 Linux 主機 → 停機 → 沒回報 → 太舊 → 試用 → 沒卡。
   api 的 team_host_detail.machine_refusal 帶開關與名下主機那幾條(share_refusal);開關二拉下沿用開關一那句(§五只有一句)。
   這時〔同意〕照現行:只是互看損益,不開框、不扣錢 */
const TEAM_REFUSE_KEY = { TEAM_HOST_NO_MACHINE: "team.r.noHost", TEAM_HOST_LINUX_ONLY: "team.r.noHost", TEAM_HOST_STOPPED: "team.r.stopped", TEAM_HOST_NO_REPORT: "team.r.noReport",
  TEAM_HOST_UPDATE_MACHINE: "team.r.update",
  TEAM_HOST_TRIAL: "team.r.trial", PAYER_NO_CARD: "team.r.card", TEAM_HOST_OFF: "team.r.off", TEAM_HOST_CUT: "team.r.off" };
const TEAM_SWITCH_CODES = ["TEAM_HOST_OFF", "TEAM_HOST_CUT"];
const TEAM_MACHINE_CODES = ["TEAM_HOST_NO_MACHINE", "TEAM_HOST_LINUX_ONLY", "TEAM_HOST_STOPPED", "TEAM_HOST_NO_REPORT", "TEAM_HOST_UPDATE_MACHINE"];
function teamRefuseOf(code) { return typeof code === "string" && Object.hasOwn(TEAM_REFUSE_KEY, code) ? TEAM_REFUSE_KEY[code] : null; }
function teamRefuseKey() {
  const hd = TEAM.data && TEAM.data.team_host_detail, api = hd ? hd.machine_refusal : null, mr = teamRefuseOf(api);
  if (mr && TEAM_SWITCH_CODES.indexOf(api) >= 0) return mr;
  const st = typeof TR_BAGS !== "undefined" ? TR_BAGS.cloud.st : null, c = st && st.cloud && st.cloud.code === "OK" ? st.cloud : null;
  if (c && c.machine && (c.machine.state === "none" || (c.machine.os_type && /windows/i.test(c.machine.os_type)))) return "team.r.noHost";
  if (c && c.machine && c.machine.state === "stopped") return "team.r.stopped";
  if (mr) return mr;
  if (typeof planTrialOn === "function" && acct && planTrialOn(planVars())) return "team.r.trial";
  if (acct && typeof acctNoCard === "function" && acctNoCard(acct)) return "team.r.card";
  return teamRefuseOf(TEAM.refused);
}

/* ── 設定 › 團隊 ── */
function teamPaint() {
  const box = $("set-team"); if (!box || box.hidden) return;
  const focusK = document.activeElement && box.contains(document.activeElement) ? document.activeElement.dataset.k : null;
  box.textContent = "";
  if (!TEAM.data) {
    if (TEAM.readErr) { const p = teamEl("p", "tm-msg", t(TEAM.readErr)); p.setAttribute("role", "status"); p.append(" ", teamBtn("btn-quiet hit44", t("team.retry"), () => teamLoad(), "retry")); box.appendChild(p); }
    else box.appendChild(teamEl("p", "tm-msg", t("team.loading")));
    return;
  }
  const role = teamRole();
  if (role === "owner") teamOwnerPane(box);
  else if (role === "member") teamMemberPane(box);
  else { const s = teamSec(box, true); s.classList.add("is-top"); s.appendChild(teamBtn("btn-out", t("team.create"), () => teamCreate(), "create")); }
  // 頁面層的錯誤:一個槽,放在團隊名正下方(會出錯的動作大多在上半部,內容區自己捲),行首紅記號＋--ink-2 字,同框內錯誤(teamBoxErr)
  if (TEAM.msg) {
    const p = teamBoxErr(TEAM.msg), top = box.querySelector(".tm-top");
    p.classList.add("tm-err");
    if (top) top.after(p); else box.prepend(p);
    if (TEAM.msgNew) { TEAM.msgNew = false; const sc = box.closest(".set-content"); if (sc) sc.scrollTop = 0; }
  }
  if (focusK) { const again = [...box.querySelectorAll("[data-k]")].find((x) => x.dataset.k === focusK); if (again) again.focus(); }
}
function teamTop(box, own) {
  const top = teamEl("div", "tm-top"), h = teamEl("h5", "", teamName());
  h.title = teamName(); top.appendChild(h);
  if (own) top.appendChild(teamBtn("btn-quiet hit44", t("team.rename"), (e) => teamRenameAsk(e.currentTarget), "rename"));
  box.appendChild(top);
}
function teamSec(box, first) { const s = teamEl("div", "tm-sec" + (first ? " first" : "")); box.appendChild(s); return s; }

// 團隊名 → 邀請連結(16)→ 待確認(32)→ 成員,含本期 AI 欄與最後一行團隊 AI 額度(32)→ 頁底(32)
function teamOwnerPane(box) {
  const d = TEAM.data, on = teamSharing(), why = on ? null : teamRefuseKey();
  teamTop(box, true);
  const inv = teamSec(box, true); inv.appendChild(teamEl("div", "tm-gl", t("team.invite")));
  if (d.invite && typeof d.invite.token === "string") {
    const row = teamEl("div", "tm-link"), f = teamEl("input", "f-input ro"); f.readOnly = true; f.value = teamInviteUrl(d.invite.token); f.setAttribute("aria-label", t("team.invite"));
    row.append(f, teamBtn("btn-out", t(TEAM.copied ? "team.copied" : "team.copy"), () => teamCopy(f.value), "copy"), teamBtn("btn-quiet hit44", t("team.reset"), (e) => teamResetAsk(e.currentTarget), "reset"));
    inv.appendChild(row);
  } else inv.appendChild(teamEl("p", "tm-msg", "—"));   // 讀不到:缺值「—」,不出〔複製〕〔重設〕(設計 §十)
  if (why) {
    const p = teamEl("p", "tm-reason", t(why)); p.setAttribute("role", "status");
    if (why === "team.r.card") p.appendChild(teamBtn("btn-quiet hit44", t("team.r.addCard"), () => bindGo("bind_set"), "card"));
    inv.appendChild(p);
  }
  const pend = Array.isArray(d.pending) ? d.pending : [];
  if (pend.length) {
    const s = teamSec(box); s.appendChild(teamEl("div", "tm-gl", t("team.pending")));
    pend.forEach((r) => {
      const row = teamEl("div", "tm-row"), n = teamEl("span", "tm-n"), nm = teamEl("span", "nm", teamClean(r.name));
      nm.title = teamClean(r.name); n.append(nm, teamEl("span", "sub", t("team.reqAt", { d: teamMD(r.requested_at) })));
      const a = teamEl("span", "tm-a");
      a.append(teamBtn("btn-quiet hit44", t("team.decline"), () => teamDo("reject", { request_id: r.request_id }, "reject"), "rej:" + r.request_id),
        teamBtn("btn-out", t(why ? "team.approve" : "team.approveDlg"), (e) => (why ? teamDo("approve", { request_id: r.request_id }, "approve") : teamJoinAsk({ request: r }, e.currentTarget)), "ok:" + r.request_id));
      row.append(n, a); s.appendChild(row);
    });
  }
  teamMembers(teamSec(box), on);
  const foot = teamEl("div", "tm-foot");
  if (on) foot.append(teamBtn("btn-quiet hit44", t("team.audit"), () => teamAuditToggle(), "audit"), teamBtn("btn-quiet hit44", t("team.stopShare"), (e) => teamCloseAsk(e.currentTarget), "close"));
  foot.appendChild(teamBtn("btn-quiet hit44", t("team.disband"), (e) => teamDissolveAsk(e.currentTarget), "dissolve"));
  box.appendChild(foot);
  if (on && TEAM.audit.open) box.appendChild(teamAuditList());   // 頁底〔檢查主機〕就地展開;再按一次收起
}
// 本期 AI 欄:每人占全隊本期用量的整數 %;還不能用團隊主機的人寫「—」(api members[].host_access === false)
function teamShare(m) {
  if (m.host_access === false) return "—";
  const u = TEAM.usage && Array.isArray(TEAM.usage.members) ? TEAM.usage.members.find((x) => x && x.member_key === m.member_key) : null;
  return u && typeof u.share_pct === "number" ? Math.round(u.share_pct) + "%" : "—";
}
function teamMembers(s, on) {
  const list = Array.isArray(TEAM.data.members) ? TEAM.data.members : [];
  if (on) {
    const head = teamEl("div", "tm-gl cols"), c = teamEl("span", "c"), tipl = teamEl("span", "tipl", t("team.colAi")), since = TEAM.usage && TEAM.usage.since ? teamMD(TEAM.usage.since) : "";
    if (since) { const tip = teamEl("span", "tip", t("team.colAiTip", { d: since })); tip.setAttribute("role", "tooltip"); tip.id = "tm-ai-tip"; tipl.tabIndex = 0; tipl.setAttribute("aria-describedby", tip.id); tipl.appendChild(tip); }
    c.appendChild(tipl); head.append(teamEl("span", "", t("team.members")), c, teamEl("span", "")); s.appendChild(head);
  } else s.appendChild(teamEl("div", "tm-gl", t("team.members")));
  list.forEach((m) => {
    const row = teamEl("div", "tm-row" + (on ? " cols" : "")), n = teamEl("span", "tm-n"), nm = teamEl("span", "nm", teamClean(m.name));
    nm.title = teamClean(m.name); n.appendChild(nm);
    if (m.owner) n.appendChild(teamEl("span", "tag", t("team.creator")));
    row.appendChild(n);
    if (on) row.appendChild(teamEl("span", "tm-v", teamShare(m)));
    const a = teamEl("span", "tm-a");
    if (!m.owner) {
      if (on && m.host_access === false) a.appendChild(teamBtn("btn-out", t("team.grant"), (e) => teamJoinAsk({ member: m }, e.currentTarget), "grant:" + m.member_key));
      else a.appendChild(teamBtn("btn-quiet hit44", t("team.remove"), (e) => teamRemoveAsk(m, e.currentTarget), "rm:" + m.member_key));
    }
    row.appendChild(a); s.appendChild(row);
  });
  if (!on) return;
  const pool = TEAM.usage && TEAM.usage.pool && typeof TEAM.usage.pool.used_pct === "number" ? Math.max(0, Math.min(100, Math.round(TEAM.usage.pool.used_pct))) : null;
  if (pool != null) {
    const m = teamEl("div", "tm-meter"), bar = teamEl("span", "meter"), fill = teamEl("i");
    bar.setAttribute("aria-hidden", "true"); fill.style.width = pool + "%"; bar.appendChild(fill);
    m.append(teamEl("span", "lb", t("team.ai")), bar, teamEl("span", "pct", t("team.used", { n: pool })));
    s.appendChild(m);
  }
  // 連線憑證自動換新(移除、退出、關掉時;spec §4.3):api 讀團隊時帶 team_host_detail.rotation(running／stuck),沒帶 = 沒在換。卡住時只換字、不給鈕
  const rot = TEAM.data.team_host_detail.rotation;
  // 卡住是 P1(金鑰可能外洩):行首加紅記號,同回合失敗卡(設計 SPEC §十 machine_token_rotation_stuck)
  if (rot === "running" || rot === "stuck") {
    const p = teamEl("p", "tm-msg" + (rot === "stuck" ? " tm-stuck" : "")); p.setAttribute("role", "status");
    if (rot === "stuck") { const m = teamEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); p.appendChild(m); }
    p.appendChild(teamEl("span", "", t(rot === "stuck" ? "team.stuck" : "team.rotating"))); s.appendChild(p);
  }
}
// 成員看到的團隊頁:團隊名、成員名單、〔退出團隊…〕
function teamMemberPane(box) {
  teamTop(box, false);
  const s = teamSec(box, true); s.appendChild(teamEl("div", "tm-gl", t("team.members")));
  (Array.isArray(TEAM.data.members) ? TEAM.data.members : []).forEach((m) => {
    const row = teamEl("div", "tm-row"), n = teamEl("span", "tm-n"), nm = teamEl("span", "nm", teamClean(m.name));
    nm.title = teamClean(m.name); n.appendChild(nm); if (m.owner) n.appendChild(teamEl("span", "tag", t("team.creator")));
    row.append(n, teamEl("span", "")); s.appendChild(row);
  });
  const foot = teamEl("div", "tm-foot"); foot.appendChild(teamBtn("btn-quiet hit44", t("team.leave"), (e) => teamLeaveAsk(e.currentTarget), "leave")); box.appendChild(foot);
}
const teamInviteUrl = (tok) => "https://blave.org/agent/" + LANG + "/pnl/join#" + tok;
async function teamCopy(v) {
  try { await navigator.clipboard.writeText(v); } catch (_) { return; }
  TEAM.copied = true; teamAct("invite_copy"); teamPaint(); srSay(t("team.copied"));
  setTimeout(() => { TEAM.copied = false; teamPaint(); }, 2000);
}
// 〔建立團隊〕一鍵建立,不問名字:預設「{顯示名稱}的團隊」;拿不到顯示名稱就不帶,由 api 照帳號名補(之後可以改名)
function teamCreate() {
  const me = acct && teamClean(acct.name);
  return teamDo("create", me ? { name: teamClean(tt("team.defName", { name: me })) } : {}, "create");
}
// 一般寫入(建立、拒絕、同意…):成功重讀,失敗把原因放在頁底那一行
async function teamDo(op, fields, action) {
  TEAM.msg = null;
  const r = await window.blave.team(op, fields).catch(() => null);
  if (r && r.ok) { if (action) teamAct(action); await teamLoad(); return r; }
  if (r && r.code === "ACCOUNT_CHANGED") return r;
  TEAM.msg = teamErrText(r); TEAM.msgNew = true; teamPaint(); srSay(TEAM.msg);
  return r;
}

/* ── 確認框(共用 app.js 的 confirmBox;stay = 送出後不關框,結果在框裡講;〔細節〕走 confirmBox 的 details,預設收合) ── */
function teamBoxErr(text) {
  const p = teamEl("div", "m-err"), mark = teamEl("span", "fault-mark"); mark.setAttribute("aria-hidden", "true");
  p.setAttribute("role", "alert"); p.append(mark, teamEl("span", "", text)); return p;
}
async function teamBoxRun(op, fields) {
  if ($("del-ok").classList.contains("is-busy")) return null;
  delOkBusy(true);
  const r = await window.blave.team(op, fields).catch(() => null);
  delOkBusy(false);
  return r;
}
// o.key = lines 裡要提一階(--ink)的那一句的索引:讀得到金鑰原文那句(設計 §三),不用紅
function teamBox(o) {
  confirmBox({ title: o.title, lines: o.lines || [], lead: o.lead || null, ok: o.ok, opener: o.opener, stay: true, extra: o.extra || null,
    details: o.more && o.more.length ? [{ items: o.more }] : null, detailsOpen: !!o.moreOpen, onOk: o.onOk, focus: "del-cancel" });
  if (o.key != null) { const p = $("del-body").querySelectorAll(":scope > p")[o.key]; if (p) p.classList.add("cf-ink"); }
  if (o.err) $("del-body").appendChild(o.err);   // 框內錯誤行排在〔細節〕之後、緊貼框腳(canon 確認框:失敗原因放框底;extra 會排在細節前面)
}
function teamSimpleAsk(o) {
  const run = async () => {
    const moreOpen = !!$("del-body").querySelector("details[open]");
    const r = await teamBoxRun(o.op, o.fields || {}); if (!r) return;
    if (r.ok) { delClose(false); if (o.action) teamAct(o.action); if (o.done) o.done(r); TEAM.audit.open = false; await teamLoad(); return; }
    if (r.code === "ACCOUNT_CHANGED") { delClose(false); return; }
    teamBox(Object.assign({}, o, { err: teamBoxErr(teamErrText(r)), moreOpen, onOk: run }));
  };
  teamBox(Object.assign({}, o, { onOk: run }));
}
// 金額明細格(設計 §三 A):金額照 api 原樣、mono;會當場扣的那一列是「今天扣／今天補扣」
/* 外語面(pricing.md 外語面幣別第 4 點:團隊頁的代付金額算刷卡那一筆,寫 TWD 附換算):換算接在第一個金額後面,同一個數字只換一次;
   有手訂價先用手訂價(planv3.js p3Hand:888 → 30 USD,跟方案頁、付款框同一個數字),表上沒有的金額才 ÷ 顯示匯率;
   zh(fxOn 為假)fxParen 回 "",畫面不變。鈕字〔付 N TWD〕照「鈕字只寫 TWD」不帶換算 */
function teamWell(q) {
  const dl = teamEl("dl", "well tm-well"), row = (k, v, sub, unit, fx) => {
    const r = teamEl("div", "r"), dt = teamEl("dt", "", k); if (sub) dt.appendChild(teamEl("small", "", sub));
    const dd = teamEl("dd", "", v); if (unit) dd.appendChild(teamEl("span", "u", "TWD" + (fx || ""))); r.append(dt, dd); dl.appendChild(r);
  };
  const n = Number(q.amount_twd), amt = n.toLocaleString("en-US"), fx = typeof fxParen === "function" && typeof fxByRate === "function" ? fxParen((typeof p3Hand === "function" && p3Hand(n)) || fxByRate(n)) : "";
  if (q.action === "schedule") { row(t("team.j.first"), teamMD(q.next_charge_at)); row(t("team.j.every"), amt, null, true, fx); }
  else {
    const tierK = q.cap_tier ? "p3.tier." + q.cap_tier : null;
    row(t(q.action === "retry" ? "team.j.retryToday" : "team.j.today"), amt, q.action === "resume" && tierK && t(tierK) !== tierK ? tt("team.j.hostTier", { tier: t(tierK) }) : null, true, fx);
    row(t("team.j.then"), amt, null, true);
  }
  return dl;
}
/* 同意入隊／〔開放…〕(spec §3.2;設計 v2 §一 1):先打一次不帶確認的 join_confirm 拿報價(api 回 PAY_CONFIRM_REQUIRED + quote;
   團隊主機還沒開也照回),框裡照報價畫;按下帶 confirm_twd＋confirm_action。還沒共用時同一個請求帶 enable_host:true,
   由 api 一起開團隊主機(S1 818f81fa):試用中或開關一關著只做一般同意(回 approved_only),其他開不了的原因照碼回、什麼都沒動。
   報價變了 → 用新報價重畫、框不關 */
async function teamJoinAsk(who, opener) {
  const target = who.request ? { request_id: who.request.request_id } : { member_key: who.member.member_key };
  const name = teamClean(who.request ? who.request.name : who.member.name);
  TEAM.msg = null;
  const first = await window.blave.team("join_confirm", target).catch(() => null);
  if (!first || first.code === "ACCOUNT_CHANGED") return;
  if (first.code !== "PAY_CONFIRM_REQUIRED" || !first.quote) {
    TEAM.msg = first.ok ? null : first.code === "BAD_RESPONSE" ? t("team.j.quoteFail") : teamErrText(first, "join"); if (first.ok) await teamLoad(); else { TEAM.msgNew = true; teamPaint(); srSay(TEAM.msg); } return;
  }
  function draw(q, err, moreOpen) {
    const more = [];
    if (q.action === "schedule") { more.push(t("team.j.sch", { d: teamMD(q.next_charge_at) })); if (q.member_cancelled) more.push(t("team.j.can")); }
    if (q.action === "resume") more.push(t("team.j.res"));
    if (q.action === "retry") more.push(t("team.j.ret"));
    more.push(t("team.j.all"));
    const pay = q.action === "schedule" ? t(who.member ? "team.j.grantGo" : "team.j.go") : t("team.j.pay", { a: Number(q.amount_twd).toLocaleString("en-US") });
    teamBox({ title: tt(who.member ? "team.j.gt" : "team.j.t", { name }), lead: teamWell(q), lines: [t("team.j.key")], key: 0, more, moreOpen, ok: pay, opener,
      err: err ? teamBoxErr(err) : null, onOk: () => run(q) });
  }
  async function run(q) {
    const moreOpen = !!$("del-body").querySelector("details[open]"), enabling = !teamSharing() && !!who.request;
    const r = await teamBoxRun("join_confirm", Object.assign({ confirm_twd: q.amount_twd, confirm_action: q.action }, target, enabling ? { enable_host: true } : {})); if (!r) return;
    if (r.ok && r.body && r.body.approved_only) {   // 試用中或開關一關著:只同意(互看損益,沒開主機、沒扣錢);原因句出在邀請連結下面
      // 開關與名下主機那幾條不記在本機:api 的 machine_refusal 照現況帶(同下面 409 那條),平台把開關打開後不會卡著「暫停開放」
      const rs = typeof r.body.reason === "string" ? r.body.reason : null;
      delClose(false); TEAM.refused = rs && TEAM_SWITCH_CODES.indexOf(rs) < 0 && TEAM_MACHINE_CODES.indexOf(rs) < 0 ? rs : null; teamAct("approve"); await teamLoad(); return;
    }
    if (r.ok) { delClose(false); if (enabling) teamAct("host_on"); trackEvent("team_join_confirmed", { action: q.action }); await teamLoad(); return; }
    if (r.code === "ACCOUNT_CHANGED") { delClose(false); return; }
    const why = r.code === "TEAM_PAY_REFUSED" ? r.reason : r.code;
    if (enabling && teamRefuseOf(why)) {   // 不能共用:框關掉,原因句出在邀請連結下面
      delClose(false);
      // 名下主機那幾條記在 api 那一欄:下次讀團隊照 api 現況蓋掉,開機或回報恢復之後不會卡著舊句
      if (TEAM_MACHINE_CODES.indexOf(why) >= 0 || TEAM_SWITCH_CODES.indexOf(why) >= 0) { if (TEAM.data) TEAM.data.team_host_detail = Object.assign({}, TEAM.data.team_host_detail, { machine_refusal: why }); }
      else TEAM.refused = why;
      teamPaint();
      // 焦點回到這位申請者那一列的〔同意〕(框關掉、整頁重畫後 opener 已不在)
      const ok = [...$("set-team").querySelectorAll("[data-k]")].find((x) => x.dataset.k === "ok:" + who.request.request_id); if (ok) ok.focus();
      return;
    }
    if (r.code === "PAY_CONFIRM_REQUIRED" && r.quote) { draw(r.quote, t("team.j.changed"), moreOpen); return; }
    draw(q, teamErrText(r, "join"), moreOpen);
  }
  draw(first.quote, null);
}
function teamRemoveAsk(m, opener) {
  const on = teamSharing(), name = teamClean(m.name), b = m.billing || {};
  if (!on) { teamSimpleAsk({ title: tt("team.rm.t", { name }), lines: [t("team.rm.plain")], ok: t("team.rm.go"), opener, op: "remove", fields: { member_key: m.member_key }, done: () => trackEvent("team_member_removed", { evicted: "n" }) }); return; }
  // 〔細節〕裡的〔檢查主機〕:就地列出,不另開框
  const audit = teamEl("div", "tm-au-in");
  const go = teamBtn("btn-quiet hit44", t("team.audit"), () => { go.remove(); audit.appendChild(teamAuditList()); TEAM.audit.inBox = audit; teamAuditLoad(); });
  audit.appendChild(go);
  const more = [t("team.rm.1"), t("team.rm.2")].concat(b.paid_by_owner && b.next_charge_at && !teamDue(b.next_charge_at) ? [t("team.rm.3", { d: teamMD(b.next_charge_at) })] : []).concat([audit]);
  teamSimpleAsk({ title: tt("team.rm.t", { name }), lines: [t("team.rm.key")], key: 0, more, ok: t("team.rm.go"), opener, op: "remove", fields: { member_key: m.member_key },
    done: () => trackEvent("team_member_removed", { evicted: "y" }) });
}
function teamCloseAsk(opener) { teamSimpleAsk({ title: t("team.cl.t"), lines: [t("team.cl.key"), t("team.cl.pay")], key: 0, ok: t("team.cl.go"), opener, op: "host/disable", action: "host_off" }); }
function teamResetAsk(opener) { teamSimpleAsk({ title: t("team.resetT"), lines: [t("team.resetB")], ok: t("team.reset"), opener, op: "invite/reset", action: "invite_reset" }); }
function teamLeaveAsk(opener) {
  const host = !!(TEAM.data && TEAM.data.team_host);
  teamSimpleAsk({ title: t("team.lv.t"), lines: [t(host ? "team.lv.key" : "team.lv.plain")], ok: t("team.lv.go"), opener, op: "leave", action: "leave" });
}
// 解散沿用現行框;共用中加一句「所有成員立刻斷線，請到各交易所換新金鑰。」
function teamDissolveAsk(opener) {
  const on = teamSharing();
  teamSimpleAsk({ title: tt("team.ds.t", { team: teamName() }), lines: [t("team.ds.1")].concat(on ? [t("team.cl.key")] : []), key: on ? 1 : null, ok: t("team.ds.go"), opener, op: "dissolve", action: "dissolve" });
}
function teamRenameAsk(opener) {
  const inp = teamEl("input", "f-input"); inp.id = "tm-rename"; inp.value = teamName(); inp.maxLength = TEAM_NAME_MAX; inp.setAttribute("aria-label", t("team.teamName"));
  const o = { title: t("team.renameT"), lines: [], ok: t("team.save"), opener, stay: true, focus: "tm-rename" };
  const run = async () => {
    const v = inp.value.trim(); if (!v) { inp.focus(); return; }
    const r = await teamBoxRun("rename", { name: v }); if (!r) return;
    if (r.ok) { delClose(false); teamAct("rename"); await teamLoad(); return; }
    if (r.code === "ACCOUNT_CHANGED") { delClose(false); return; }
    const box = teamEl("div"); box.append(inp, teamBoxErr(teamErrText(r)));
    confirmBox(Object.assign({}, o, { extra: box, onOk: run }));
  };
  confirmBox(Object.assign({}, o, { extra: inp, onOk: run }));
}

/* ── 檢查主機(spec §4.4 host_audit;唯讀,就地展開):頁底與移除框的〔細節〕共用同一份清單 ── */
function teamAuditToggle() {
  TEAM.audit.open = !TEAM.audit.open; TEAM.audit.inBox = null;
  teamPaint();
  if (TEAM.audit.open) teamAuditLoad();
}
async function teamAuditLoad() {
  const A = TEAM.audit; A.busy = true; A.err = false; A.data = null; teamAuditRepaint();
  const r = await window.blave.team("host/audit", {}).catch(() => null);
  A.busy = false; A.err = !(r && r.ok); A.data = r && r.ok ? r.body : null;
  if (r && r.ok) teamAct("audit");
  teamAuditRepaint();
}
function teamAuditRepaint() {
  const A = TEAM.audit;
  if (A.inBox && A.inBox.isConnected) { A.inBox.textContent = ""; A.inBox.appendChild(teamAuditList()); }
  else if (A.open) teamPaint();
}
function teamAuditList() {
  const A = TEAM.audit, box = teamEl("div", "tm-au");
  if (A.busy) { box.appendChild(teamEl("p", "au-none", t("team.loading"))); return box; }
  if (A.err) { const p = teamEl("p", "au-none", t("team.au.fail")); p.setAttribute("role", "status"); p.append(" ", teamBtn("btn-quiet hit44", t("team.retry"), () => teamAuditLoad())); box.appendChild(p); return box; }
  const list = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, 200).map((x) => x.slice(0, 300)) : []);
  [["team.au.cron", list(A.data && A.data.crontab), "team.au.noCron"], ["team.au.files", list(A.data && A.data.changed_files), "team.au.noFiles"]].forEach(([h, items, none]) => {
    box.appendChild(teamEl("h6", "au-h", t(h)));
    if (!items.length) { box.appendChild(teamEl("p", "au-none", t(none))); return; }
    const ul = teamEl("ul", "au-list"); ul.tabIndex = 0; ul.setAttribute("aria-label", t(h)); items.forEach((x) => ul.appendChild(teamEl("li", "", x))); box.appendChild(ul);
  });
  box.setAttribute("aria-live", "polite");
  return box;
}

/* ── 帳號與方案:成員版(設計 §四;spec §5.3)。錢包、儲值、綁卡、自動儲值、升級、年繳都不出。回 true = 這一頁由這裡畫完 ── */
const TEAM_BAL = { state: null };
function teamBalSet(r) { TEAM_BAL.state = r && r.payer === "team" ? r.teamCredit : null; }
function teamPlanRows(box) {
  if (!teamPayer()) return false;
  teamEnsure();
  const owner = teamPayerName(), team = teamName(), pl = (acct && acct.plan) || {};
  const st = { ok: "team.ac.ok", low: "team.ac.low", used_up: "team.ac.up" }[TEAM_BAL.state] || null;
  const row = (k, v, sub) => {
    const r = teamEl("div", "ac-row"), val = teamEl("span", "v", v);
    if (sub) val.appendChild(teamEl("small", "", sub));
    r.append(teamEl("span", "k", t(k)), val); box.appendChild(r);
  };
  // 扣款失敗、已取消的不是在等扣款:日期過了就不出小字
  const when = !pl.paid_until ? null : !teamDue(pl.paid_until) ? t("team.ac.planS", { d: teamMD(pl.paid_until) }) : pl.failing || pl.cancel_at_period_end ? null : t("team.ac.planDue");
  row("team.ac.plan", team ? tt("team.ac.planV", { team }) : "—", when);
  row("team.ac.ai", owner ? tt("team.ac.aiV", { owner }) : t("team.ac.aiV0"), st ? t(st) : null);
  row("team.ac.host", owner ? tt("team.ac.hostV", { owner }) : t("team.ac.hostV0"), acct && acct.own_machine === true ? t("team.ac.hostOwn") : null);
  return true;
}

/* ── 對話:成員碰到 TEAM_PAYER_EMPTY(402)那張卡,沒有鈕、沒有帳單網址 ── */
// 只有 reason 是 TEAM_PAYER_EMPTY 才講「請建立者儲值」;別的不能跑的原因(付款人方案停了等)講這一輪沒跑、稍後再送(稽核 P2-5)
function teamPayerEmptyCard(card, s) {
  if (!teamPayer()) return false;
  const empty = !!s && s.reason === "TEAM_PAYER_EMPTY";
  card.set(sysLz(() => { const owner = teamPayerName(); return { text: !empty ? t("team.payerNa") : owner ? tt("team.payerEmpty", { owner }) : t("team.payerEmpty0") }; }));
  if (empty && !card._teamShown) { card._teamShown = true; trackEvent("team_ai_payer_empty", {}); }
  return true;
}
// 對話欄計費那一行(app.js mpBillPaint):成員寫誰付費,不寫「從 Blave 餘額扣款」
function teamPayerLine() { const owner = teamPayerName(); return owner ? tt("team.ac.aiV", { owner }) : t("team.ac.aiV0"); }

/* ── 雲端視角 ── */
// 頂列狀態字開頭那一段:成員「團隊主機（建立者）」、建立者「團隊主機」;單人主機 null
function teamTbLead(st) {
  const c = teamCloud(st); if (!c) return null;
  const owner = teamClean(c.team_host.owner_name);
  return c.team_host.role === "member" && owner ? tt("team.tb", { owner }) : t("team.tbOwn");   // 讀不到名字就不寫括號,不出「團隊主機（）」
}
// 別人拿著部署鎖時多一格「X正在修改」;拿鎖的是自己時不出
function teamTbEditing(st) {
  const c = teamCloud(st), l = c && c.deploy_lock; if (!l || l.mine || !l.holder_name) return null;
  return tt("team.editing", { name: teamClean(l.holder_name) });
}
// 成員看建立者停機的主機:只講等誰開機,沒有開機、付款那類鈕(只有建立者能開)
function teamStoppedText(st) {
  const c = teamCloud(st); if (!c || c.team_host.role !== "member") return null;
  const owner = teamClean(c.team_host.owner_name);
  return owner ? tt("team.hostStopped", { owner }) : t("team.hostStopped0");
}
// 在隊但還不能用團隊主機:雲端起點頂上一句「等 X 開放團隊主機。」;起點原本的開通內容照留
function teamCloudWait() {
  if (!teamOn()) return null;
  if (!TEAM.data) { teamEnsure(); return null; }   // 雲端起點直接打開時團隊還沒讀過(稽核 S-4):讀一次,回來由 teamLoad 重畫
  if (TEAM.data.role !== "member" || !TEAM.data.team_host) return null;
  if (TEAM.data.team_host_detail && TEAM.data.team_host_detail.member_access) return null;
  const owner = teamOwnerName();
  return owner ? tt("team.mWait", { owner }) : t("team.mWait0");
}
/* 剛被同意:頂列「雲端」那格右上一顆中性灰點,不自動切過去(他可能正在本機做事)。看過(切到雲端那一邊)就清;
   每台團隊主機記一次(localStorage,鍵是建立者 uid;api 還沒帶 uid 時退用建立者名字) */
const TEAM_SEEN_KEY = "team_host_seen";
function teamSeenId(st) { const c = teamCloud(st); if (!c || c.team_host.role !== "member") return null; return c.team_host.owner_uid != null ? "u" + c.team_host.owner_uid : c.team_host.owner_name ? "n" + c.team_host.owner_name : null; }
function teamSeenList() { try { const v = JSON.parse(localStorage.getItem(TEAM_SEEN_KEY) || "[]"); return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(-50) : []; } catch (_) { return []; } }
function teamNewDot(st, onCloud) {
  const id = teamSeenId(st); if (!id) return false;
  const seen = teamSeenList();
  if (seen.indexOf(id) >= 0) return false;
  if (onCloud) { try { localStorage.setItem(TEAM_SEEN_KEY, JSON.stringify(seen.concat(id))); } catch (_) { } return false; }
  return true;
}
// 事件列的操作者欄:只在團隊主機上出(單人主機逐字照舊);沒有 actor 的事件(機器自己的)留空
function teamEvWho(st, data) {
  if (!teamCloud(st)) return null;
  return data && typeof data.actor_name === "string" ? teamClean(data.actor_name) : "";
}

/* ── 部署鎖與版本的拒收(設計 §五;cloudcmd.js teamRefusal 認碼)── */
const TEAM_ERR = { text: null, refusal: null };
function teamRefusalText(res) {
  const rf = teamOn() && res && res.team ? res.team : null; if (!rf) return null;
  const st = typeof TR_BAGS !== "undefined" ? TR_BAGS.cloud.st : null, c = teamCloud(st);
  // 機器寫「建立者」(指令沒帶 actor 的舊路徑)時換成建立者的名字;讀不到名字(機器只寫 uid、或建立者的名字也讀不到)寫「有人」
  const holder = teamClean(rf.name || (rf.owner && c ? c.team_host.owner_name || "" : ""));
  let text = null;
  if (rf.code === "DEPLOY_LOCKED") text = holder ? tt(rf.min > 1 ? "team.lock" : "team.lock1", { name: holder, m: rf.min || 1 }) : t(rf.min > 1 ? "team.lockAnon" : "team.lock1Anon", { m: rf.min || 1 });
  else if (rf.code === "CONFIG_CHANGED") text = holder ? tt("team.chg", { name: holder }) : t("team.chg0");
  else if (rf.code === "UPDATE_APP") text = t("team.err.update");
  else if (rf.code === "CFG_UNREAD") text = t("team.cfgUnread");   // 這一份回報沒有存檔版本:沒送出(trade.js envApi 先擋)
  if (text) { TEAM_ERR.text = text; TEAM_ERR.refusal = rf; }
  return text;
}
/* 那一行句尾的鈕。text 要是剛畫的那一句才給(同一句換過就不認):
   - DEPLOY_LOCKED、建立者:一下放開(team/lock/release,不另外問),再交給 again。鈕字照放開之後會發生什麼(設計 SPEC §十):
     金額(確認框裡、策略組合儲存列)寫〔強制放開〕,放開後錯誤句收掉、焦點回〔儲存〕,由他自己確認;
     下單方式(沒有確認框,saveToo)寫〔強制放開並儲存〕,放開後直接重送
   - CONFIG_CHANGED:〔重新載入〕(重讀,丟掉這次沒存的修改) */
function teamErrBtn(text, again, onReload, saveToo) {
  if (!teamOn() || !text || text !== TEAM_ERR.text || !TEAM_ERR.refusal) return null;
  const rf = TEAM_ERR.refusal, st = typeof TR_BAGS !== "undefined" ? TR_BAGS.cloud.st : null, c = teamCloud(st);
  if ((rf.code === "CONFIG_CHANGED" || rf.code === "CFG_UNREAD") && onReload) return teamBtn("btn-quiet hit44", t("team.chg.reload"), () => { teamAct("cfg_reload"); onReload(); });
  if (rf.code !== "DEPLOY_LOCKED" || !c || c.team_host.role !== "owner" || !again) return null;
  const b = teamBtn("btn-quiet hit44", t(saveToo ? "team.lock.forceSave" : "team.lock.force"), async () => {
    if (b.disabled) return; b.disabled = true;
    const r = await window.blave.team("lock/release", {}).catch(() => null);
    if (!(r && r.ok)) { b.disabled = false; srSay(teamErrText(r)); return; }
    teamAct("lock_release"); TEAM_ERR.text = null; TEAM_ERR.refusal = null;
    if (again() === false) srSay(t("team.err.busy"));   // 鎖放開了、這一刻重送不了(上一個還在路上、已換了視角):講一聲,不靜默
  });
  return b;
}

/* ── 開機接線 ── */
(function teamBoot() {
  Promise.resolve().then(() => window.blave.featureFlags()).then((f) => { TEAM.on = !!(f && f.team === true); teamCatSync(); }).catch(() => { TEAM.on = false; });
})();
