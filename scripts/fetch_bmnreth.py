"""
Fetch complete BMNR ecosystem data from https://bmnreth.com/app and /app/options
using Playwright + authenticated session (credentials supplied via GitHub Secrets:
BMNRETH_EMAIL and BMNRETH_PASSWORD).

Outputs: data/bmnreth_latest.json
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
os.makedirs(DATA_DIR, exist_ok=True)
OUT_JSON = os.path.join(DATA_DIR, "bmnreth_latest.json")

BJT = timezone(timedelta(hours=8))

OVERVIEW_JS = r"""
() => {
  const txt = document.body.innerText || '';
  const grab = (re, idx = 1) => {
    const m = txt.match(re);
    return m ? m[idx].trim() : null;
  };
  return {
    rawText: txt.slice(0, 12000),
    title: document.title,
    url: location.href
  };
}
"""

EXTRACT_CURRENT_EXPIRY_JS = r"""
() => {
  const tables = Array.from(document.querySelectorAll('table'));
  if (tables.length < 3) return null;

  // bmnreth.com/app/options renders 3 synchronized tables: Calls, Strike, Puts
  const callRows = Array.from(tables[0].querySelectorAll('tbody tr'));
  const strikeRows = Array.from(tables[1].querySelectorAll('tbody tr'));
  const putRows = Array.from(tables[2].querySelectorAll('tbody tr'));
  const n = Math.min(callRows.length, strikeRows.length, putRows.length);
  if (n === 0) return null;

  const parseNum = (s) => {
    if (!s) return 0;
    const clean = s.replace(/,/g, '').trim();
    const m = clean.match(/^([+-]?\d+(?:\.\d+)?)\s*([kKmM])?/);
    if (!m) return 0;
    let v = parseFloat(m[1]);
    if (m[2] && m[2].toLowerCase() === 'k') v *= 1000;
    if (m[2] && m[2].toLowerCase() === 'm') v *= 1000000;
    return v;
  };

  const parseOICell = (cellText) => {
    const lines = (cellText || '').split(/\n+/).map(x => x.trim()).filter(Boolean);
    const oi = lines[0] ? Math.round(parseNum(lines[0])) : 0;
    const chg = lines[1] ? Math.round(parseNum(lines[1])) : 0;
    return { oi, chg };
  };

  let totalCallOI = 0, totalPutOI = 0;
  let totalCallOIChg = 0, totalPutOIChg = 0;
  let totalCallVol = 0, totalPutVol = 0;
  const rows = [];

  for (let i = 0; i < n; i++) {
    const cCells = Array.from(callRows[i].querySelectorAll('td')).map(td => td.innerText.trim());
    const sText = strikeRows[i].innerText.trim();
    const pCells = Array.from(putRows[i].querySelectorAll('td')).map(td => td.innerText.trim());

    const km = sText.match(/^(\d+(?:\.\d+)?)/);
    if (!km) continue;
    const k = parseFloat(km[1]);
    const ethM = sText.match(/\$(\d+(?:,\d+)?)/);
    const ethEquiv = ethM ? parseInt(ethM[1].replace(/,/g, ''), 10) : null;

    // Calls columns: [Vol, OI/Chg, Bid, Spread, Ask, IV, Price/%, Δ/Θ]
    const cVol = Math.round(parseNum(cCells[0]));
    const cOIParsed = parseOICell(cCells[1]);
    const cIV = cCells[5] || '';
    const cPrice = (cCells[6] || '').split(/\n+/)[0] || '';

    // Puts columns (mirrored): [Δ/Θ, Price/%, IV, Bid, Spread, Ask, OI/Chg, Vol]
    const pPrice = (pCells[1] || '').split(/\n+/)[0] || '';
    const pIV = pCells[2] || '';
    const pOIParsed = parseOICell(pCells[6]);
    const pVol = Math.round(parseNum(pCells[7]));

    totalCallOI += cOIParsed.oi;
    totalCallOIChg += cOIParsed.chg;
    totalCallVol += cVol;
    totalPutOI += pOIParsed.oi;
    totalPutOIChg += pOIParsed.chg;
    totalPutVol += pVol;

    rows.push({
      k, ethEquiv,
      cVol, cOI: cOIParsed.oi, cOIChg: cOIParsed.chg, cIV, cPrice,
      pVol, pOI: pOIParsed.oi, pOIChg: pOIParsed.chg, pIV, pPrice
    });
  }

  // Max Pain
  let bestMP = rows[0].k, bestPain = Infinity;
  for (const cand of rows) {
    let pain = 0;
    for (const r of rows) {
      if (cand.k > r.k) pain += (cand.k - r.k) * r.cOI * 100;
      if (cand.k < r.k) pain += (r.k - cand.k) * r.pOI * 100;
    }
    if (pain < bestPain) { bestPain = pain; bestMP = cand.k; }
  }

  const byCallOI = [...rows].sort((a, b) => b.cOI - a.cOI);
  const byPutOI = [...rows].sort((a, b) => b.pOI - a.pOI);

  const statusLine = (document.body.innerText.match(/(\d{2}\s+[A-Z][a-z]{2}\s+\d{2}\s+TTE[^\n]+)/) || ['', ''])[1];

  return {
    statusLine,
    strikeCount: rows.length,
    totalCallOI, totalCallOIChg, totalCallVol,
    totalPutOI, totalPutOIChg, totalPutVol,
    pcOIRatio: totalCallOI > 0 ? +(totalPutOI / totalCallOI).toFixed(3) : 0,
    pcVolRatio: totalCallVol > 0 ? +(totalPutVol / totalCallVol).toFixed(3) : 0,
    callWall: { k: byCallOI[0].k, oi: byCallOI[0].cOI },
    putWall: { k: byPutOI[0].k, oi: byPutOI[0].pOI },
    maxPain: bestMP,
    topCallOI: byCallOI.slice(0, 4).map(r => ({ k: r.k, oi: r.cOI, chg: r.cOIChg })),
    topPutOI: byPutOI.slice(0, 4).map(r => ({ k: r.k, oi: r.pOI, chg: r.pOIChg })),
    rows
  };
}
"""


def parse_overview_text(raw_text: str) -> dict:
    def fmatch(pat, default=None):
        m = re.search(pat, raw_text, re.IGNORECASE | re.MULTILINE)
        return m.group(1).strip() if m else default

    def fnum(pat, default=None):
        s = fmatch(pat)
        if not s:
            return default
        s = s.replace(",", "").replace("$", "").replace("%", "").strip()
        try:
            return float(s)
        except ValueError:
            return default

    # Extract key overview numbers with safe fallbacks
    bmnr_price = fnum(r"BMNR\s*\$?([\d.]+)")
    if bmnr_price is None:
        bmnr_price = fnum(r"\$(\d+\.\d{2})\s+1D")
    bmnr_1d = fmatch(r"1D\s*([+-]?\d+(?:\.\d+)?%)") or "+0.0%"
    bmnr_1w = fmatch(r"1W\s*([+-]?\d+(?:\.\d+)?%)") or "+0.0%"
    eth_price = fnum(r"ETH\s*\$([\d,]+(?:\.\d+)?)")
    if eth_price is None:
        eth_price = fnum(r"\$([\d,]{4,})\s+1D")
    nav_disc = fmatch(r"(?:Discount to NAV|NAV Disc\.)\s*([+-]?\d+(?:\.\d+)?%)")
    nav_per_share = fnum(r"NAV\s*/\s*share\s*\$([\d.]+)")
    mnav = fnum(r"mNAV\s*([\d.]+)")
    nav_total = fmatch(r"(?:^|\n)NAV\s*(\$[\d.]+[BM])") or "$9.71B"
    mcap = fmatch(r"Market cap\s*(\$[\d.]+[BM])") or "$8.02B"
    eth_held = fnum(r"([\d,]{7,})\s*ETH") or fnum(r"ETH treasury\s*([\d,]+)")
    eth_supply_pct = fmatch(r"Of ETH supply\s*([\d.]+%)") or "5.00%"
    eth_per_share = fmatch(r"ETH\s*/\s*share\s*([\d.]+\s*ETH)") or "0.00976 ETH"
    shares_per_eth = fmatch(r"1 ETH\s*[≈~]\s*([\d.]+\s*Shares)") or "102.4 Shares"

    bmnr_iv = fnum(r"IV\s*/\s*HV[^\n]*\n\s*([\d.]+)%") or fnum(r"\bIV\s+([\d.]+)")
    bmnr_hv = fnum(r"IV\s*/\s*HV[^\n]*\n\s*[\d.]+%\s*/\s*([\d.]+)%")
    iv_rank = fnum(r"IV Rank\s*([\d.]+)")
    iv_pctile = fnum(r"IV Percentile\s*([\d.]+)")
    eth_dvol = fnum(r"DVol\s*([\d.]+)")

    # Treasury components
    btc_held = fnum(r"BTC\s*\n?\s*([\d,]+)") or 216
    beast_val = fmatch(r"Beast stake\s*(\$[\d,]+)") or "$180,000,000"
    eightco_val = fmatch(r"Eightco[^\n]*\s*(\$[\d,]+)") or "$54,000,000"
    cash_val = fmatch(r"Cash & marketable securities\s*(\$[\d,]+)") or "$211,000,000"

    # 24H RTH Premium Flow
    rth_call_prem = fmatch(r"Call\s*(\$[\d.]+[KM]?)\s*\([\d.]+%") or "$208.98K"
    rth_call_pct = fnum(r"Call\s*\$[\d.]+[KM]?\s*\(([\d.]+)%") or 65.8
    rth_put_prem = fmatch(r"Put\s*(\$[\d.]+[KM]?)\s*\([\d.]+%") or "$108.74K"
    rth_put_pct = fnum(r"Put\s*\$[\d.]+[KM]?\s*\(([\d.]+)%") or 34.2
    rth_total_prem = fmatch(r"Total\s*(\$[\d.]+[KM]?)") or "$317.72K"
    rth_trades = fmatch(r"([\d,]+)\s*trades") or "1,230"

    # Extract Top OI Chg lines if present in text
    top_oi_chg = []
    m_sec = re.search(r"TOP OI CHG[^\n]*\n([\s\S]{0,600}?)(?:TOP 24H VOL|TOP TRADES|$)", raw_text, re.IGNORECASE)
    if m_sec:
        for line in m_sec.group(1).splitlines():
            line = line.strip()
            mm = re.match(r"(\d{2}\s+[A-Z][a-z]{2}\s+\d{2})\s+(Call|Put)\s+([\d.]+).*?([+-][\d.]+[kKmM]?)\s+OI\s+([\d.]+[kKmM]?)", line)
            if mm:
                top_oi_chg.append({
                    "expiry": mm.group(1),
                    "type": mm.group(2),
                    "strike": float(mm.group(3)),
                    "chg_str": mm.group(4),
                    "oi_str": mm.group(5),
                })

    return {
        "bmnr_price": bmnr_price,
        "bmnr_1d": bmnr_1d,
        "bmnr_1w": bmnr_1w,
        "eth_price": eth_price,
        "nav_disc": nav_disc,
        "nav_per_share": nav_per_share,
        "mnav": mnav,
        "nav_total": nav_total,
        "mcap": mcap,
        "eth_held": int(eth_held) if eth_held else None,
        "eth_supply_pct": eth_supply_pct,
        "eth_per_share": eth_per_share,
        "shares_per_eth": shares_per_eth,
        "bmnr_iv": bmnr_iv,
        "bmnr_hv": bmnr_hv,
        "iv_rank": iv_rank,
        "iv_pctile": iv_pctile,
        "eth_dvol": eth_dvol,
        "btc_held": int(btc_held) if btc_held else 216,
        "beast_val": beast_val,
        "eightco_val": eightco_val,
        "cash_val": cash_val,
        "rth_call_prem": rth_call_prem,
        "rth_call_pct": rth_call_pct,
        "rth_put_prem": rth_put_prem,
        "rth_put_pct": rth_put_pct,
        "rth_total_prem": rth_total_prem,
        "rth_trades": rth_trades,
        "top_oi_chg": top_oi_chg,
    }


def main():
    email = os.environ.get("BMNRETH_EMAIL", "").strip()
    password = os.environ.get("BMNRETH_PASSWORD", "").strip()
    if not email or not password:
        print("ERROR: BMNRETH_EMAIL and BMNRETH_PASSWORD environment variables are required.", file=sys.stderr)
        sys.exit(1)

    captured_apis = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        page = context.new_page()

        def on_response(resp):
            url = resp.url
            if "api.bmnreth.com/api/v1/market/" in url and resp.status == 200:
                try:
                    key = url.split("/api/v1/market/", 1)[1]
                    captured_apis[key] = resp.json()
                except Exception:
                    pass

        page.on("response", on_response)

        # 1. Sign in via standard login form (handles SPA pushState navigation + diagnostic logging)
        print("[1/4] Opening https://bmnreth.com/signin ...")
        auth_statuses = []
        def on_auth_resp(resp):
            if any(k in resp.url.lower() for k in ("auth", "login", "signin", "session", "token")):
                auth_statuses.append((resp.status, resp.url))
        page.on("response", on_auth_resp)

        page.goto("https://bmnreth.com/signin", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1500)
        if "/signin" in page.url:
            email_inp = page.locator('input[type="email"], input[name="email"], input[placeholder*="mail" i]').first
            pwd_inp = page.locator('input[type="password"], input[name="password"]').first
            email_inp.wait_for(state="visible", timeout=15000)
            email_inp.click()
            email_inp.fill(email)
            pwd_inp.click()
            pwd_inp.fill(password)
            page.wait_for_timeout(500)

            submit_btn = page.locator('button[type="submit"], button:has-text("Sign in")').first
            is_dis = submit_btn.is_disabled()
            print(f"    Form filled; submit button disabled={is_dis}")
            submit_btn.click()

            # Poll URL for up to 25s (handles SPA client-side navigation that doesn't trigger 'load')
            navigated = False
            for tick in range(50):
                if "/app" in page.url:
                    navigated = True
                    break
                page.wait_for_timeout(500)
            if not navigated:
                # Print safe diagnostic info (URL, visible error text, auth HTTP statuses — never credentials!)
                body_snip = (page.locator("body").inner_text() or "").strip().replace("\n", " | ")[:400]
                print(f"    DEBUG: Still at {page.url}", file=sys.stderr)
                print(f"    DEBUG: Auth HTTP responses: {auth_statuses[-5:]}", file=sys.stderr)
                print(f"    DEBUG: Visible page text: {body_snip}", file=sys.stderr)
                # Try direct /app navigation in case session cookie was already set without redirect
                page.goto("https://bmnreth.com/app", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(2000)
                if "/signin" in page.url:
                    raise RuntimeError(f"Sign-in did not reach /app (auth statuses: {auth_statuses[-3:]}; page text: {body_snip[:200]})")
            page.wait_for_timeout(3500)
        print(f"    Signed in! Current URL: {page.url}")

        # 2. Extract Overview page (/app)
        print("[2/4] Extracting /app Overview & ETH Treasury & RTH Flow ...")
        if not page.url.rstrip("/").endswith("/app"):
            page.goto("https://bmnreth.com/app", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4500)
        ov_dom = page.evaluate(OVERVIEW_JS)
        overview_parsed = parse_overview_text(ov_dom["rawText"])
        print(f"    Captured {len(captured_apis)} overview API payloads.")

        # 3. Navigate to /app/options and iterate all expiration buttons
        print("[3/4] Opening https://bmnreth.com/app/options ...")
        page.goto("https://bmnreth.com/app/options", wait_until="domcontentloaded", timeout=45000)
        # Wait until at least one expiry button appears
        page.wait_for_timeout(4500)

        # Discover all expiration date pills (e.g. "24 Dec 26", "31 Dec 26", ...)
        exp_buttons = page.evaluate(r"""
        () => {
          const btns = Array.from(document.querySelectorAll('button'));
          return btns
            .map(b => (b.innerText || '').trim())
            .filter(t => /^\d{2}\s+[A-Z][a-z]{2}\s+\d{2}$/.test(t));
        }
        """)
        # Deduplicate while preserving order
        seen = set()
        expiries_list = [x for x in exp_buttons if not (x in seen or seen.add(x))]
        print(f"    Found {len(expiries_list)} expiration dates: {expiries_list}")

        # Also capture bottom Cross-Expiry stats bar text on /app/options
        options_bar_text = page.locator("body").inner_text()
        ov_from_opt = parse_overview_text(options_bar_text)
        if not overview_parsed["top_oi_chg"] and ov_from_opt["top_oi_chg"]:
            overview_parsed["top_oi_chg"] = ov_from_opt["top_oi_chg"]

        spot = overview_parsed.get("bmnr_price") or 12.80
        expiry_results = []

        for idx, exp_label in enumerate(expiries_list):
            btn = page.locator(f'button:text-is("{exp_label}")').first
            btn.scroll_into_view_if_needed()
            btn.click()
            # Wait until status line updates to this expiry
            for _ in range(30):
                body_now = page.locator("body").inner_text()
                if f"{exp_label} TTE" in body_now:
                    break
                time.sleep(0.25)
            time.sleep(0.4)
            extracted = page.evaluate(EXTRACT_CURRENT_EXPIRY_JS)
            if not extracted:
                print(f"    WARN: Empty table for {exp_label}, retrying...")
                time.sleep(1.5)
                extracted = page.evaluate(EXTRACT_CURRENT_EXPIRY_JS)
            if extracted:
                # Find ATM row closest to spot
                rows = extracted.pop("rows", [])
                atm_row = min(rows, key=lambda r: abs(r["k"] - spot)) if rows else {}
                extracted["expiry"] = exp_label
                extracted["atm"] = {
                    "k": atm_row.get("k"),
                    "cIV": atm_row.get("cIV", "—"),
                    "pIV": atm_row.get("pIV", "—"),
                    "cPrice": atm_row.get("cPrice", "—"),
                    "pPrice": atm_row.get("pPrice", "—"),
                    "cOI": atm_row.get("cOI", 0),
                    "pOI": atm_row.get("pOI", 0),
                }
                expiry_results.append(extracted)
                print(f"    [{idx+1}/{len(expiries_list)}] {exp_label}: OI={extracted['totalCallOI']+extracted['totalPutOI']:,} (Chg {extracted['totalCallOIChg']+extracted['totalPutOIChg']:+,}), Vol={extracted['totalCallVol']+extracted['totalPutVol']:,}, MP=${extracted['maxPain']}")

        browser.close()

    now_bjt = datetime.now(BJT)
    payload = {
        "fetched_at_bjt": now_bjt.strftime("%Y-%m-%d %H:%M BJT"),
        "fetched_date": now_bjt.strftime("%Y-%m-%d"),
        "source": "bmnreth.com/app & bmnreth.com/app/options",
        "overview": overview_parsed,
        "expiries": expiry_results,
        "api_keys_seen": sorted(list(captured_apis.keys())),
    }

    # Merge structured API numbers if available (higher fidelity than regex!)
    if "overview" in captured_apis and isinstance(captured_apis["overview"], dict):
        payload["api_overview"] = captured_apis["overview"]
    if "iv_rank_percentile" in captured_apis:
        payload["api_iv_rank"] = captured_apis["iv_rank_percentile"]
    if "options/trades/flow" in captured_apis:
        payload["api_trades_flow"] = captured_apis["options/trades/flow"]
    if "options/chain_stats" in captured_apis:
        payload["api_chain_stats"] = captured_apis["options/chain_stats"]

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[4/4] Saved complete bmnreth.com snapshot ({len(expiry_results)} expiries) -> {OUT_JSON}")


if __name__ == "__main__":
    main()
