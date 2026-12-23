/* 連接框「沒有帳戶？」那一行的名單(public_tiers 的 desktop.signup_links;畫面在 renderer/trade.js cxSignupRow)。
   網址會用系統瀏覽器打開,所以交易所與網域在這裡寫死配對;不合的那一筆丟掉,不修。tests/check_shell_signup_links.js 直接 require。 */
const HOSTS = { okx: ["okx.com", "www.okx.com"], bybit: ["partner.bybit.com"], bingx: ["bingx.com"] };
const MAX = 3, URL_MAX = 300;

const obj = (v) => !!v && typeof v === "object" && !Array.isArray(v);

function urlOf(raw, hosts) {
  if (typeof raw !== "string" || raw.length > URL_MAX) return null;
  let u;
  try { u = new URL(raw); } catch (_) { return null; }
  const ok = u.protocol === "https:" && !u.username && !u.password && !u.port && hosts.includes(u.hostname) && u.href.length <= URL_MAX;
  return ok ? u.href : null;
}

/* public_tiers body → [{ venue, url }];問不到、形狀不對 = [](整行不出)。順序照 api,同一家留第一筆 */
function linksOf(body, table = HOSTS) {
  const d = obj(body) ? body.desktop : null, list = obj(d) ? d.signup_links : null, out = [];
  if (!Array.isArray(list)) return out;
  for (const x of list) {
    if (!obj(x) || typeof x.venue !== "string" || !Object.prototype.hasOwnProperty.call(table, x.venue)) continue;
    const url = urlOf(x.url, table[x.venue]);
    if (url && !out.some((o) => o.venue === x.venue)) out.push({ venue: x.venue, url });
    if (out.length === MAX) break;
  }
  return out;
}

module.exports = { HOSTS, MAX, URL_MAX, linksOf };
