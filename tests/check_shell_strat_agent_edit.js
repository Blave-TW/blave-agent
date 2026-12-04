// agent 改側欄資料夾的時候用戶也在動(0.1.69 測試版實測 2026-12-04,shots 02／03／04):用真的 stratflags.js＋stratgroups.js＋app.js 的
// stratRefresh 跑在一個最小 DOM 上,不起 Electron。
//   ① 新增／改名資料夾的名稱框開著:begin 回 busy(不寫檔);begin 之後才開的,push 不收、回 conflict,畫面把自己那份再寫回去
//   ② 回合結束:名稱框還有焦點(用戶在打字)就不替他送出、不搶焦點;焦點已經離開才照失焦規則送出
//   ③ agent 換整包重畫:清單捲回頂端(組標題是 sticky,停在舊捲動位置時只看得到每組的最後幾支,像只畫了一半),選中的那支捲回看得見
//   ④ 雲端分頁同一件事:push 收下後下一次 envPaintSide 的版面(sgLayout SF_CLOUD)捲回頂端、選中的雲端策略捲回看得見;只做一次
//   ⑤ 回合結束:策略改名列的名稱框還有焦點(用戶在打字)就不替他送出;焦點已經離開才照失焦規則收
// 跑法:node tests/check_shell_strat_agent_edit.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 400))); if (!c) red++; };
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const cutFn = (s, name) => { let i = s.indexOf("async function " + name + "("); if (i < 0) i = s.indexOf("function " + name + "("); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } };
// minimal DOM for stratgroups/stratflags
class CL { constructor(e){this.e=e;} get s(){return new Set((this.e.className||"").split(/\s+/).filter(Boolean));}
  contains(c){return this.s.has(c);} add(...c){const s=this.s;c.forEach(x=>s.add(x));this.e.className=[...s].join(" ");}
  remove(...c){const s=this.s;c.forEach(x=>s.delete(x));this.e.className=[...s].join(" ");}
  toggle(c,f){const has=this.contains(c);const on=f===undefined?!has:!!f;on?this.add(c):this.remove(c);return on;} }
class El {
  constructor(tag,doc){this.tagName=tag.toUpperCase();this.ownerDocument=doc;this.children=[];this.parentElement=null;this.attrs={};this.dataset={};this.className="";this.style={};this._t="";this.hidden=false;this.listeners={};this.id="";}
  get classList(){return new CL(this);}
  get textContent(){return this._t+this.children.map(c=>c.textContent).join("");} set textContent(v){this._t=String(v);this.children.forEach(c=>c.parentElement=null);this.children=[];}
  setAttribute(k,v){this.attrs[k]=String(v);if(k==="id")this.id=v;} getAttribute(k){return k in this.attrs?this.attrs[k]:null;} removeAttribute(k){delete this.attrs[k];} hasAttribute(k){return k in this.attrs;}
  addEventListener(t,f){(this.listeners[t]=this.listeners[t]||[]).push(f);} removeEventListener(){}
  _detach(){if(this.parentElement){const p=this.parentElement;p.children.splice(p.children.indexOf(this),1);this.parentElement=null;}}
  appendChild(c){if(c.isFrag){c.children.slice().forEach(x=>this.appendChild(x));return c;}c._detach();c.parentElement=this;this.children.push(c);return c;}
  append(...cs){cs.forEach(c=>typeof c==="string"?(this._t+=c):this.appendChild(c));}
  insertBefore(c,ref){if(!ref)return this.appendChild(c);c._detach();c.parentElement=this;this.children.splice(this.children.indexOf(ref),0,c);return c;}
  before(c){this.parentElement.insertBefore(c,this);} after(c){const p=this.parentElement,i=p.children.indexOf(this);c._detach();c.parentElement=p;p.children.splice(p.children.indexOf(this)+1,0,c);}
  remove(){this._detach();}
  get nextElementSibling(){const p=this.parentElement;if(!p)return null;return p.children[p.children.indexOf(this)+1]||null;}
  get previousElementSibling(){const p=this.parentElement;if(!p)return null;return p.children[p.children.indexOf(this)-1]||null;}
  get firstChild(){return this.children[0]||null;} get lastChild(){return this.children[this.children.length-1]||null;}
  get isConnected(){let n=this;while(n.parentElement)n=n.parentElement;return n===this.ownerDocument.body;}
  contains(n){while(n){if(n===this)return true;n=n.parentElement;}return false;}
  closest(sel){let n=this;while(n){if(match(n,sel))return n;n=n.parentElement;}return null;}
  focus(){this.ownerDocument.activeElement=this;} blur(){if(this.ownerDocument.activeElement===this)this.ownerDocument.activeElement=this.ownerDocument.body;}
  select(){} scrollIntoView(){} getBoundingClientRect(){return{left:0,top:0,right:10,bottom:10,width:10,height:10};} get offsetWidth(){return 10;} get offsetHeight(){return 10;}
  querySelectorAll(sel){return qsa(this,sel);} querySelector(sel){return qsa(this,sel)[0]||null;}
  set innerHTML(v){this._t="";} 
}
function parseCompound(s){const r={tag:null,cls:[],attrs:[],id:null};let m;const re=/([.#]?[\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g;while((m=re.exec(s))){if(m[1]){if(m[1][0]===".")r.cls.push(m[1].slice(1));else if(m[1][0]==="#")r.id=m[1].slice(1);else r.tag=m[1].toUpperCase();}else r.attrs.push([m[2],m[3]]);}return r;}
function matchC(n,c){if(c.tag&&n.tagName!==c.tag)return false;if(c.id&&n.id!==c.id)return false;const s=n.classList.s;if(!c.cls.every(x=>s.has(x)))return false;
  return c.attrs.every(([k,v])=>{if(k.startsWith("data-")){const dk=k.slice(5).replace(/-(\w)/g,(_,x)=>x.toUpperCase());if(k==="data-gid"||true){const val=n.dataset[dk]!==undefined?n.dataset[dk]:n.attrs[k];return v===undefined?val!==undefined:String(val)===v;}}if(k==="hidden")return n.hidden;const val=n.attrs[k];return v===undefined?val!==undefined:val===v;});}
function match(n,sel){return sel.split(",").some(s=>{const parts=s.trim().split(/\s+/);return matchC(n,parseCompound(parts[parts.length-1]));});}
function all(n,out=[]){n.children.forEach(c=>{out.push(c);all(c,out);});return out;}
function qsa(root,sel){const res=[];sel.split(",").forEach(s0=>{let s=s0.trim();let scope=false;if(s.startsWith(":scope >")){scope=true;s=s.slice(8).trim();}
  const parts=s.split(/\s+/);const first=parseCompound(parts[0]);let cands=scope?root.children.filter(c=>matchC(c,first)):all(root).filter(c=>matchC(c,first));
  for(let i=1;i<parts.length;i++){const c=parseCompound(parts[i]);const next=[];cands.forEach(x=>all(x).forEach(y=>{if(matchC(y,c)&&!next.includes(y))next.push(y);}));cands=next;}
  cands.forEach(c=>{if(!res.includes(c))res.push(c);});});return res;}
function makeDoc(){const doc={};doc.body=new El("body",doc);doc.activeElement=doc.body;doc.createElement=(t)=>new El(t,doc);doc.createElementNS=(ns,t)=>new El(t,doc);
  doc.createDocumentFragment=()=>{const f=new El("frag",doc);f.isFrag=true;return f;};doc.addEventListener=()=>{};doc.contains=(n)=>n.isConnected;doc.getElementById=(id)=>all(doc.body).find(n=>n.id===id)||null;return doc;}


const NAMES = [...Array(10)].map((_, i) => "tw" + i).concat([...Array(14)].map((_, i) => "cr" + i));
const AGENT = { v: 1, folders: [{ id: "fcrypto01", name: "加密幣", emoji: null }, { id: "ftw000001", name: "台股", emoji: null }],
  map: Object.fromEntries(NAMES.map((n) => [n, n.startsWith("cr") ? "fcrypto01" : "ftw000001"])) };
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));
async function boot() {
  const doc = makeDoc(), writes = [];
  ["strat-list", "strat-list-cloud", "strat-empty", "strat-head", "strat-add"].forEach((id) => { const e = doc.createElement("div"); e.id = id; doc.body.appendChild(e); });
  const ctx = { document: doc, console, setTimeout, clearTimeout, Promise, Set, Map, JSON, Math, Object, Array, String, Number,
    window: { blave: { platform: "darwin", stratPrefs: async () => ({ stratOrder: [], stratFlags: {}, stratGroups: { v: 1, folders: [], map: {} }, stratGroupsCollapsed: { local: [], cloud: [] } }),
      stratPrefsSet: async (w) => { writes.push(JSON.parse(JSON.stringify(w))); }, cloudStratPrefsSet: async () => ({ ok: true }), onSgAgent() {}, sgAgentReply: async () => {},
      listStrategies: () => new Promise((r) => setTimeout(() => r(NAMES.map((n) => ({ name: n, displayName: n }))), 5)) },
      crypto: { getRandomValues: (a) => { for (let i = 0; i < a.length; i++) a[i] = Math.floor(Math.random() * 256); return a; } }, addEventListener() {}, innerWidth: 1000, innerHeight: 800 },
    t: (k) => k, trackFeature() {}, srSay() {}, csAnyTurn: () => false, busyLock() {}, armedDelete: () => doc.createElement("button"), stratTip: (a) => a,
    stratNameFill: (n, v) => { n.textContent = v; }, RP: { list: [], name: null, loaded: false }, stratSelect() {}, envPaintLocalDots() {}, libStratChanged() {}, wcSync() {}, LANG: "zh",
    RPC: { name: null }, ENV: { sig: { side: "x" }, cloudDirty: false }, trPollSoon() {}, busyOn: () => false, confirmBox() {},
    TR_BAGS: { local: { api: { tradeSend: async () => ({ ok: true, result: {} }) } }, cloud: { st: null, api: { tradeSend: async () => ({ ok: true, result: {} }) } } } };
  ctx.$ = (id) => doc.getElementById(id);
  vm.createContext(ctx);
  vm.runInContext(read("stratflags.js") + "\n" + read("stratgroups.js") + "\n" + read("stratrename.js") + "\n" + cutFn(read("app.js"), "stratRefresh")
    + "\nthis.A = { SF, SFC, SG, SRN, SF_LOCAL, SF_CLOUD, sgEditOpen, sgEditCommit, stratRefresh, sgAgentBegin, sgAgentPush, sgLayout, srnOpen, srnCommit };", ctx);
  await ctx.A.stratRefresh(false); await tick(20);
  writes.length = 0;
  return { A: ctx.A, ctx, doc, box: doc.getElementById("strat-list"), writes };
}
const typeName = (doc, v) => { const i = doc.activeElement; i.value = v; return i; };

(async () => {
  // ── ① ──
  { const { A, doc } = await boot();
    A.sgEditOpen(A.SF_LOCAL, "create");
    const r = await A.sgAgentBegin("local");
    ok("① 名稱框開著時 begin:回 busy(ok:false),agent 不寫檔、之後重送", r && r.ok === false && A.SG.editing === true && doc.activeElement.className === "sg-input", JSON.stringify(r)); }
  { const { A, doc, writes } = await boot();
    const b = await A.sgAgentBegin("local");
    A.sgEditOpen(A.SF_LOCAL, "create");
    const p = A.sgAgentPush("local", AGENT); await tick(350);   // 寫回走 sfSave 的 300 ms 合併
    ok("① begin 之後才開名稱框:push 不收(applied:false → 主行程回 conflict),畫面那份不換、名稱框還開著、焦點還在",
      b.ok === true && p.applied === false && A.SF.groups.folders.length === 0 && A.SG.editing === true && doc.activeElement.className === "sg-input", JSON.stringify(p));
    ok("① …而且畫面把自己那份資料夾再寫回去(檔案已被 agent 寫過:用戶看到的就是存下的)", writes.some((w) => w.stratGroups && w.stratGroups.folders.length === 0), JSON.stringify(writes)); }
  // ── ② ──
  { const { A, doc } = await boot();
    A.sgEditOpen(A.SF_LOCAL, "create");
    const input = typeName(doc, "我的");
    A.sgEditCommit();
    ok("② 回合結束時名稱框有焦點:不送出、不搶焦點,打到一半的字還在", A.SG.editing === true && doc.activeElement === input && input.value === "我的");
    input.value = "我的資料夾"; input.blur(); (input.listeners.blur || []).forEach((f) => f({ relatedTarget: null }));
    ok("② …用戶自己離開名稱框才送出,名字是他打完的那個", A.SG.editing === false && A.SF.groups.folders.length === 1 && A.SF.groups.folders[0].name === "我的資料夾"); }
  { const { A, doc } = await boot();
    A.sgEditOpen(A.SF_LOCAL, "create");
    typeName(doc, "別處"); doc.activeElement = doc.body;
    A.sgEditCommit();
    ok("② 焦點已經不在名稱框(切到別的視窗元件):回合結束照失焦規則送出", A.SG.editing === false && A.SF.groups.folders.length === 1 && A.SF.groups.folders[0].name === "別處"); }
  // ── ③ ──
  { const { A, ctx, box } = await boot();
    box.scrollTop = 900;   // 用戶捲在清單底部(shots 01)
    await A.sgAgentBegin("local");
    const p = A.sgAgentPush("local", AGENT); await tick(40);
    ok("③ agent 換整包:重畫後清單捲回頂端(組標題 sticky,停在底部只看得到加密幣最後一支)", p.applied === true && box.querySelectorAll(":scope > .sg-head").length === 3 && box.scrollTop === 0, "scrollTop " + box.scrollTop);
    const shown = box.querySelectorAll(":scope > .strat-wrap").filter((w) => !w.hidden).length;
    ok("③ 24 支都在、沒有被藏起來的列", shown === 24, shown); }
  { const { A, ctx, box } = await boot();
    ctx.RP.name = "tw9"; let revealed = null;
    const real = ctx.sgReveal; ctx.sgReveal = (env, n) => { revealed = env + ":" + n; return real(env, n); };
    box.scrollTop = 900;
    await A.sgAgentBegin("local"); A.sgAgentPush("local", AGENT); await tick(40);
    ok("③ 有選中的策略:捲回頂端後再把它捲到看得見", box.scrollTop === 0 && revealed === "local:tw9", revealed); }
  // ── ④ 雲端分頁 ──
  { const { A, ctx, doc } = await boot();
    const cbox = doc.getElementById("strat-list-cloud");
    const paintCloud = () => {   // envPaintSide 的那一段:列建好之後 sgLayout(box, SF_CLOUD, list)
      cbox.children.slice().forEach((c) => c.remove());
      NAMES.forEach((n) => { const w = doc.createElement("div"); w.className = "strat-wrap cs-row"; w.dataset.name = n; cbox.appendChild(w); });
      A.sgLayout(cbox, A.SF_CLOUD, NAMES.map((n) => ({ name: n })));
    };
    paintCloud(); cbox.scrollTop = 900; ctx.RPC.name = "cr2";
    let revealed = null; const real = ctx.sgReveal; ctx.sgReveal = (env, n) => { revealed = env + ":" + n; return real(env, n); };
    await A.sgAgentBegin("cloud");
    A.SFC.cur.groups = AGENT;   // api 回的新快照(覆蓋層拿掉後照它畫)
    const p = A.sgAgentPush("cloud", AGENT);
    paintCloud();
    ok("④ 雲端 push 收下後的那次重畫:捲回頂端、選中的雲端策略捲回看得見", p.applied === true && cbox.scrollTop === 0 && revealed === "cloud:cr2", "scrollTop " + cbox.scrollTop + " " + revealed);
    cbox.scrollTop = 500; revealed = null; paintCloud();
    ok("④ …只做一次:之後一般的輪詢重畫不動用戶的捲動位置", cbox.scrollTop === 500 && revealed === null, cbox.scrollTop); }
  // ── ⑤ 策略改名列 ──
  { const { A, ctx, doc, box } = await boot();
    ctx.RP.list = NAMES.map((n) => ({ name: n, displayName: n, renamable: true }));
    const wrap = box.querySelectorAll(":scope > .strat-wrap")[0];
    A.srnOpen(A.SF_LOCAL, wrap, ctx.RP.list.find((x) => x.name === wrap.dataset.name));
    const input = doc.activeElement; input.value = "新名";
    A.srnCommit(true);
    ok("⑤ 回合結束時改名框有焦點:不送出、不搶焦點,打到一半的字還在", !!A.SRN.edit && A.SRN.edit.saving === false && doc.activeElement === input && input.value === "新名");
    doc.activeElement = doc.body; A.srnCommit(true); await tick(5);
    ok("⑤ 焦點已經離開:回合結束照失焦規則收(送出改名)", !A.SRN.edit || A.SRN.edit.saving === true); }
  { const { A, ctx, doc, box } = await boot();
    ctx.RP.list = NAMES.map((n) => ({ name: n, displayName: n, renamable: true }));
    const wrap = box.querySelectorAll(":scope > .strat-wrap")[0];
    A.srnOpen(A.SF_LOCAL, wrap, ctx.RP.list.find((x) => x.name === wrap.dataset.name));
    A.srnCommit(); await tick(5);
    ok("⑤ 開資料夾編輯列(不帶參數的 srnCommit)照舊照失焦規則收,焦點在框裡也收", !A.SRN.edit); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
