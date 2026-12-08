"""Today's holdings of 0050 / 0051, read from the issuer's own public page (元大投信).

Only the current list exists there — no history. Backtesting past years on it carries
survivorship bias, and a sector or theme list is not a stand-in for it:
references/twstock.md › ETF holdings. Fetched by the user's agent on the user's own machine
(desktop or their own cloud machine), source line kept in every reply.

    from lib.tw_etf import etf_holdings
    df = etf_holdings("0050")      # stock_id, name, weight (%), shares; df.attrs['source']
"""
import pandas as pd
import requests

_API = "https://etfapi.yuantaetfs.com/ectranslation/api/bridge"
_PAGE = "https://www.yuantaetfs.com/product/detail/{code}/ratio"
_SIZE = {"0050": 50, "0051": 100}   # members of the index each tracks


class HoldingsUnavailable(RuntimeError):
    """The issuer's answer is missing or does not look like a holdings list."""


def etf_holdings(code="0050", timeout=20):
    """→ DataFrame stock_id, name, weight (percent of the fund), shares — one row per stock held,
    largest weight first. attrs: etf, as_of ('YYYY-MM-DD', the issuer's trade date), source (the
    attribution line a reply carries), url (the issuer's page).
    Raises ValueError for a code other than 0050 / 0051 and HoldingsUnavailable when the issuer
    cannot be reached or its answer does not look like that ETF's list (page changed)."""
    code = str(code).strip()
    if code not in _SIZE:
        raise ValueError(f"etf_holdings covers {sorted(_SIZE)}, not {code!r}")
    try:
        r = requests.get(_API, params={"APIType": "ETFAPI", "CompanyName": "YUANTAFUNDS",
                                       "FuncId": "PCF/Daily", "ticker": code}, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise HoldingsUnavailable(f"{code}: issuer unreachable ({type(e).__name__}: {e})") from e
    rows = ((data or {}).get("FundWeights") or {}).get("StockWeights") or []
    date = str(((data or {}).get("PCF") or {}).get("trandate") or "")
    df = pd.DataFrame([{"stock_id": str(x.get("code") or "").strip(), "name": x.get("name"),
                        "weight": x.get("weights"), "shares": x.get("qty")} for x in rows],
                      columns=["stock_id", "name", "weight", "shares"])
    df["weight"] = pd.to_numeric(df["weight"], errors="coerce")
    n, total = len(df), df["weight"].sum()
    if not (0.9 * _SIZE[code] <= n <= 1.1 * _SIZE[code]) or len(date) != 8 or not date.isdigit() \
            or df["stock_id"].duplicated().any() or not df["stock_id"].str.fullmatch(r"\d{4}[0-9A-Z]?").all() \
            or df["weight"].isna().any() or not 90 <= total <= 101:
        raise HoldingsUnavailable(f"{code}: the issuer's answer does not look like its holdings "
                                  f"({n} rows, weights {total:.1f}%, date {date or 'missing'})")
    df = df.sort_values("weight", ascending=False, kind="stable").reset_index(drop=True)
    url = _PAGE.format(code=code)
    df.attrs = {"etf": code, "as_of": f"{date[:4]}-{date[4:6]}-{date[6:]}", "url": url,
                "source": f"資料來源：元大投信 {code} 基金持股權重（{url}）"}
    return df
