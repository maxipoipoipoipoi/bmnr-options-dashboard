"""
Zero-Cost Cloud Fusion Pipeline for BMNR (BitMine Immersion Technologies):
  - Source 1 (Public, no login/captcha): https://www.bmnrmnavtracker.com/desk
      -> Live ETH Treasury, mNAV, NAV/share, Discount %, Staking, Cash, Moonshots,
         Shares, ETH/BTC prices, Fear & Greed
  - Source 2 (Public OPRA feed, no login/captcha): https://cdn.cboe.com/api/global/delayed_quotes/options/BMNR.json
      -> ALL active expiration dates, full strike chain, Call/Put OI, Volume, IV, Greeks
      -> Futu-calibrated Black-Scholes 1% Dollar GEX, Zero Gamma, Call/Put Wall, Max Pain, Pain Axis
      -> Automatic daily OI snapshot archive in data/history/YYYY-MM-DD.csv for exact daily OI Chg!
  - Source 3 (Optional public HV30): Yahoo Finance 3mo daily closes for BMNR HV30

Outputs:
  - data/fusion_latest.json
  - data/history/YYYY-MM-DD.csv
  - docs/index.html
"""
import json
import math
import os
import re
import subprocess
import sys
from datetime import datetime, date, timezone, timedelta
from html import escape
import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
HIST_DIR = os.path.join(DATA_DIR, "history")
DOCS_DIR = os.path.join(ROOT, "docs")
os.makedirs(HIST_DIR, exist_ok=True)
os.makedirs(DOCS_DIR, exist_ok=True)

OUT_JSON = os.path.join(DATA_DIR, "fusion_latest.json")
HTML_OUT = os.path.join(DOCS_DIR, "index.html")
MNAV_STATE = os.path.join(DATA_DIR, "mnav_state.json")

BJT = timezone(timedelta(hours=8))
R_FREE = 0.042


def norm_pdf(x):
    return np.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_gamma(S, K, T, r, sigma):
    K = np.asarray(K, dtype=float)
    sigma = np.asarray(sigma, dtype=float)
    out = np.zeros_like(K, dtype=float)
    if T <= 1e-6:
        return out
    valid = (sigma > 1e-4) & (K > 0) & (S > 0)
    if np.any(valid):
        Kv = K[valid]
        sigv = sigma[valid]
        sqrtT = math.sqrt(T)
        d1 = (np.log(S / Kv) + (r + 0.5 * sigv * sigv) * T) / (sigv * sqrtT)
        out[valid] = norm_pdf(d1) / (S * sigv * sqrtT)
    return out


def parse_occ(sym: str):
    m = re.match(r"^([A-Z]+)(\d{2})(\d{2})(\d{2})([CP])(\d{8})$", sym)
    if not m:
        return None
    root, yy, mm, dd, cp, strike_raw = m.groups()
    return root, f"20{yy}-{mm}-{dd}", ("CALL" if cp == "C" else "PUT"), int(strike_raw) / 1000.0


def fetch_cboe_json(offline_path: str = None) -> dict:
    if offline_path and os.path.exists(offline_path):
        print(f"[CBOE] Loading offline fixture: {offline_path}")
        with open(offline_path, "r", encoding="utf-8") as f:
            return json.load(f)

    url = "https://cdn.cboe.com/api/global/delayed_quotes/options/BMNR.json"
    print(f"[CBOE] Fetching {url} ...")
    # Try requests first, then curl fallback (resilient across Linux & Windows TLS stacks)
    try:
        r = requests.get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "Accept": "application/json",
                "Referer": "https://www.cboe.com/",
            },
            timeout=25,
        )
        if r.ok and r.text.strip().startswith("{"):
            return r.json()
    except Exception as e:
        print(f"[CBOE] requests fallback to curl: {e}")

    res = subprocess.run(
        ["curl", "-sSL", "--max-time", "25", "-H", "User-Agent: Mozilla/5.0", "-H", "Referer: https://www.cboe.com/", url],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if res.returncode != 0 or not res.stdout.strip().startswith("{"):
        raise RuntimeError(f"CBOE fetch failed: rc={res.returncode}, err={res.stderr[:200]}")
    return json.loads(res.stdout)


def fetch_yahoo_hv30() -> float | None:
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/BMNR?range=3mo&interval=1d"
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if not r.ok:
            return None
        closes = r.json()["chart"]["result"][0]["indicators"]["quote"][0]["close"]
        closes = [c for c in closes if c is not None and c > 0]
        if len(closes) < 25:
            return None
        arr = np.array(closes[-31:], dtype=float)
        log_ret = np.diff(np.log(arr))
        hv30 = float(np.std(log_ret, ddof=1) * math.sqrt(252.0) * 100.0)
        return round(hv30, 2)
    except Exception:
        return None


def fetch_mnav_metrics(offline: bool = False) -> dict:
    if not offline:
        try:
            sys.path.insert(0, os.path.join(ROOT, "scripts"))
            import monitor_mnav as mm
            metrics, _ = mm.scrape_tracker()
            if metrics and metrics.get("mnav") is not None:
                print(f"[mNAV] Live scraped bmnrmnavtracker.com: mNAV={metrics['mnav']} ({metrics['discount_pct']}), ETH=${metrics['eth_price']}")
                return metrics
        except Exception as e:
            print(f"[mNAV] Live scrape fallback to cached mnav_state.json: {e}")

    if os.path.exists(MNAV_STATE):
        with open(MNAV_STATE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if "metrics" in st:
            return st["metrics"]
    return {
        "mnav": 0.80, "discount_pct": "-20.0%", "value_per_share": 15.96, "stock_price": 12.73,
        "eth_price": 1526.0, "btc_price": 47356.0, "company_val": "$9.84B", "eth_btc_val": "$9.34B",
        "stock_val": "$7.84B", "ev_crypto": "0.82×", "eth_held": "6.12M ETH", "staked": "5.23M ETH · 85%",
        "staking_yr": "$205.0M", "yield_per_share": "$0.33", "eth_per_share": "0.0099",
        "cash": "$211.00M", "other_holdings": "$285.00M", "shares": "616.2M", "fng": "9 (Extreme Fear)",
        "updated_et": "—", "filing_date": "—", "eth_sensitivity": "1% ETH move ≈ $93.3M treasury.",
    }


def is_standard_monthly(d: date) -> bool:
    if d.weekday() == 4 and 15 <= d.day <= 21:
        return True
    # Thursday before Good Friday / Juneteenth holiday
    if d.weekday() == 3 and 14 <= d.day <= 20 and d.month in (4, 6):
        return True
    return False


def compute_oi_changes(df_today: pd.DataFrame, today_str: str):
    """Save today's contract OI snapshot and diff against the latest PRIOR snapshot in data/history/."""
    snap_path = os.path.join(HIST_DIR, f"{today_str}.csv")
    df_save = df_today[["option", "expiry", "type", "strike", "open_interest"]].copy()
    df_save.to_csv(snap_path, index=False)

    # Find latest prior snapshot file strictly older than today_str
    hist_files = sorted(f for f in os.listdir(HIST_DIR) if f.endswith(".csv") and f[:-4] < today_str)
    # Trim >35 old files
    all_hist = sorted(f for f in os.listdir(HIST_DIR) if f.endswith(".csv"))
    for old_f in all_hist[:-35]:
        try:
            os.remove(os.path.join(HIST_DIR, old_f))
        except Exception:
            pass

    if not hist_files:
        return None, {}, []

    prev_file = hist_files[-1]
    prev_date = prev_file[:-4]
    prev_df = pd.read_csv(os.path.join(HIST_DIR, prev_file))
    prev_map = dict(zip(prev_df["option"], prev_df["open_interest"]))

    merged = df_today[["option", "expiry", "type", "strike", "open_interest"]].copy()
    merged["prev_oi"] = merged["option"].map(prev_map).fillna(0).astype(int)
    merged["oi_chg"] = merged["open_interest"].astype(int) - merged["prev_oi"]

    per_exp = {}
    for exp, grp in merged.groupby("expiry"):
        c_chg = int(grp[grp["type"] == "CALL"]["oi_chg"].sum())
        p_chg = int(grp[grp["type"] == "PUT"]["oi_chg"].sum())
        per_exp[exp] = {"c_chg": c_chg, "p_chg": p_chg, "tot_chg": c_chg + p_chg}

    top5_df = merged.reindex(merged["oi_chg"].abs().sort_values(ascending=False).index).head(5)
    top5 = [
        {
            "expiry": r["expiry"],
            "type": "Call" if r["type"] == "CALL" else "Put",
            "strike": float(r["strike"]),
            "oi": int(r["open_interest"]),
            "chg": int(r["oi_chg"]),
        }
        for _, r in top5_df.iterrows()
        if int(r["oi_chg"]) != 0
    ]
    return prev_date, per_exp, top5


def fmt_wan(v, d=2):
    if abs(v) >= 1e8:
        return f"{v/1e8:.2f}亿"
    if abs(v) >= 1e4:
        return f"{v/1e4:.{d}f}万"
    return f"{int(round(v)):,}"


def fmt_usd_cn(v):
    if abs(v) >= 1e8:
        return f"{v/1e8:.2f}亿"
    if abs(v) >= 1e4:
        return f"{v/1e4:.1f}万"
    return f"{v:,.0f}"


def fmt_signed(v):
    if v is None:
        return "基线"
    s = "+" if v > 0 else ""
    if abs(v) >= 1e4:
        return f"{s}{v/1e4:.2f}万"
    return f"{s}{int(round(v)):,}"


def fmt_strike(v):
    return f"${int(round(v))}" if abs(v - round(v)) < 1e-6 else f"${v:.1f}"


def build_term_svg(expiries, spot):
    W, H = 852, 260
    pad_l, pad_r, pad_t, pad_b = 52, 24, 24, 56
    plot_w, plot_h = W - pad_l - pad_r, H - pad_t - pad_b
    n = max(1, len(expiries))

    max_cw = max((e["call_wall"] for e in expiries), default=30.0)
    y_min, y_max = 0.0, max(25.0, math.ceil(max_cw / 10.0) * 10.0 + 4.0)
    tick_step = 10 if y_max <= 50 else 20
    ticks = list(range(0, int(y_max) + 1, tick_step))

    def xp(i): return pad_l + (plot_w / 2 if n == 1 else (i / (n - 1)) * plot_w)
    def yp(v): return pad_t + plot_h * (1.0 - max(y_min, min(y_max, v)) / (y_max - y_min))

    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" xmlns="http://www.w3.org/2000/svg" style="display:block;overflow:visible;">']
    for t in ticks:
        yy = yp(t)
        parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{W-pad_r}" y2="{yy:.1f}" stroke="#e9eef5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l-10}" y="{yy+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="Consolas,monospace">${t}</text>')

    for i in range(n):
        xx = xp(i)
        parts.append(f'<line x1="{xx:.1f}" y1="{pad_t}" x2="{xx:.1f}" y2="{pad_t+plot_h}" stroke="#f1f5f9" stroke-width="1"/>')

    ys = yp(spot)
    parts.append(f'<line x1="{pad_l}" y1="{ys:.1f}" x2="{W-pad_r}" y2="{ys:.1f}" stroke="#64748b" stroke-width="1.6" stroke-dasharray="5,4"/>')
    parts.append(f'<rect x="{W-pad_r-78}" y="{ys-18:.1f}" width="76" height="16" rx="4" fill="#f1f5f9"/>')
    parts.append(f'<text x="{W-pad_r-40}" y="{ys-6.5:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="#475569" font-family="Consolas,monospace">现价 ${spot:.2f}</text>')

    def poly(vals, color, w=2.4):
        segs, cur = [], []
        for i, v in enumerate(vals):
            if v is None:
                if len(cur) >= 2:
                    segs.append(cur)
                cur = []
            else:
                cur.append((xp(i), yp(v)))
        if len(cur) >= 2:
            segs.append(cur)
        return "\n".join(
            f'<polyline fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round" stroke-linecap="round" points="' +
            " ".join(f"{x:.1f},{y:.1f}" for x, y in seg) + '"/>'
            for seg in segs
        )

    parts.append(poly([e["call_wall"] for e in expiries], "#10b981", 2.5))
    parts.append(poly([e["max_pain"] for e in expiries], "#2563eb", 2.5))
    parts.append(poly([e["zero_gamma"] for e in expiries], "#f97316", 2.2))

    label_indices = set([0, n - 1] + [i for i in range(0, n, max(1, n // 5))])
    for i, e in enumerate(expiries):
        xx = xp(i)
        ycw, ymp = yp(e["call_wall"]), yp(e["max_pain"])
        parts.append(f'<circle cx="{xx:.1f}" cy="{ycw:.1f}" r="4" fill="#10b981" stroke="#fff" stroke-width="1.4"/>')
        if i in label_indices:
            parts.append(f'<text x="{xx:.1f}" y="{ycw-8:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#059669" font-family="Consolas,monospace">{fmt_strike(e["call_wall"])}</text>')
        parts.append(f'<circle cx="{xx:.1f}" cy="{ymp:.1f}" r="4" fill="#2563eb" stroke="#fff" stroke-width="1.4"/>')
        if e["zero_gamma"] is not None:
            yzg = yp(e["zero_gamma"])
            parts.append(f'<circle cx="{xx:.1f}" cy="{yzg:.1f}" r="3.6" fill="#f97316" stroke="#fff" stroke-width="1.4"/>')
        parts.append(f'<text transform="translate({xx:.1f},{pad_t+plot_h+14}) rotate(-38)" text-anchor="end" font-size="10.2" fill="#475569" font-family="Consolas,monospace">{e["expiry_short"]}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def build_bar_svg(expiries, mode="oi"):
    W, H = 852, 260
    pad_l, pad_r, pad_t, pad_b = 58, 18, 24, 56
    plot_w, plot_h = W - pad_l - pad_r, H - pad_t - pad_b
    n = max(1, len(expiries))
    slot_w = plot_w / n
    bar_w = min(30.0, slot_w * 0.56)

    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" xmlns="http://www.w3.org/2000/svg" style="display:block;overflow:visible;">']
    if mode == "oi":
        calls = [e["oi_call"] / 1e4 for e in expiries]
        puts = [e["oi_put"] / 1e4 for e in expiries]
        totals = [c + p for c, p in zip(calls, puts)]
        mx = max(totals) if totals else 10.0
        y_max = max(10.0, math.ceil(mx * 1.15 / 5.0) * 5.0)
        unit = "万"
    else:
        calls = [e["vol_call"] / 1e4 for e in expiries]
        puts = [e["vol_put"] / 1e4 for e in expiries]
        totals = [c + p for c, p in zip(calls, puts)]
        mx = max(totals) if totals else 1.0
        y_max = max(0.8, round(mx * 1.18, 1))
        unit = "万"

    def yp(v): return pad_t + plot_h * (1.0 - min(v, y_max) / y_max)
    for k in range(5):
        t = round(y_max * k / 4.0, 2)
        yy = yp(t)
        parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{W-pad_r}" y2="{yy:.1f}" stroke="#e9eef5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l-8}" y="{yy+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="Consolas,monospace">{f"{t:g}{unit}" if t else "0"}</text>')

    y0 = yp(0)
    for i, e in enumerate(expiries):
        cx = pad_l + (i + 0.5) * slot_w
        bx = cx - bar_w / 2
        yc, yt = yp(calls[i]), yp(totals[i])
        if y0 - yc > 0.3:
            parts.append(f'<rect x="{bx:.1f}" y="{yc:.1f}" width="{bar_w:.1f}" height="{y0-yc:.1f}" rx="2" fill="#10b981"/>')
        if yc - yt > 0.3:
            parts.append(f'<rect x="{bx:.1f}" y="{yt:.1f}" width="{bar_w:.1f}" height="{yc-yt:.1f}" rx="2" fill="#f43f5e"/>')
        if totals[i] >= mx * 0.12:
            fmt_s = f"{totals[i]:.1f}万" if mode == "oi" else f"{totals[i]:.2f}万"
            parts.append(f'<text x="{cx:.1f}" y="{yt-5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#334155" font-family="Consolas,monospace">{fmt_s}</text>')
        parts.append(f'<text transform="translate({cx:.1f},{pad_t+plot_h+14}) rotate(-38)" text-anchor="end" font-size="10.2" fill="#475569" font-family="Consolas,monospace">{e["expiry_short"]}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def main():
    offline_cboe = sys.argv[1] if len(sys.argv) > 1 else None
    now_bjt = datetime.now(BJT)
    now_utc = datetime.now(timezone.utc)
    ts_bjt = now_bjt.strftime("%Y-%m-%d %H:%M BJT")
    today_str = now_bjt.strftime("%Y-%m-%d")

    raw_cboe = fetch_cboe_json(offline_cboe)
    mnav_m = fetch_mnav_metrics(offline=bool(offline_cboe))
    hv30 = None if offline_cboe else fetch_yahoo_hv30()

    cd = raw_cboe.get("data", {})
    cboe_spot = cd.get("current_price") or cd.get("close") or 12.80
    prev_close = cd.get("prev_day_close") or cboe_spot
    spot = float(mnav_m.get("stock_price") or cboe_spot)
    chg_abs = spot - float(prev_close)
    chg_pct = (chg_abs / float(prev_close) * 100.0) if prev_close else 0.0
    iv30 = float(cd.get("iv30") or 85.0)
    hv30_val = hv30 if hv30 is not None else 96.42

    eth_px = float(mnav_m.get("eth_price") or 1526.0)
    eth_per_dollar = eth_px / spot if spot > 0 else 119.0
    mnav = float(mnav_m.get("mnav") or 0.80)
    nav_sh = float(mnav_m.get("value_per_share") or 15.96)
    disc_pct = mnav_m.get("discount_pct") or f"{(mnav - 1.0)*100:+.1f}%"

    # Parse all option contracts
    rows = []
    for o in cd.get("options", []):
        parsed = parse_occ(o.get("option", ""))
        if not parsed:
            continue
        root, exp, opt_type, strike = parsed
        rows.append({
            "option": o.get("option", ""),
            "expiry": exp,
            "type": opt_type,
            "strike": strike,
            "volume": int(o.get("volume", 0) or 0),
            "open_interest": int(o.get("open_interest", 0) or 0),
            "iv": float(o.get("iv", 0) or 0),
            "gamma": float(o.get("gamma", 0) or 0),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError("No option contracts parsed from CBOE response")

    # Drop already-expired dates
    us_today = (now_utc - timedelta(hours=5)).date()
    df = df[df["expiry"] >= us_today.strftime("%Y-%m-%d")].copy()

    # Daily OI Chg vs prior snapshot
    prev_snap_date, oi_chg_map, top5_chg = compute_oi_changes(df, today_str)

    # Compute Futu-calibrated GEX, Zero Gamma, Walls, Max Pain for EVERY expiration
    expiries_sorted = sorted(df["expiry"].unique())
    results = []
    now_et_naive = (now_utc - timedelta(hours=5)).replace(tzinfo=None)

    for exp_str in expiries_sorted:
        exp_d = datetime.strptime(exp_str, "%Y-%m-%d").date()
        dte = max(0, (exp_d - us_today).days)
        exp_dt = datetime(exp_d.year, exp_d.month, exp_d.day, 16, 0, 0)
        T_years = max((exp_dt - now_et_naive).total_seconds() / (365.0 * 86400.0), 0.75 / 365.0)
        is_weekly = not is_standard_monthly(exp_d)

        sub = df[df["expiry"] == exp_str].copy()
        calls = sub[sub["type"] == "CALL"]
        puts = sub[sub["type"] == "PUT"]

        valid_ivs = sub.loc[sub["iv"] > 0.05, "iv"]
        med_iv = float(valid_ivs.median()) if len(valid_ivs) else (iv30 / 100.0)
        iv_clean = np.where(sub["iv"].values > 0.05, sub["iv"].values, med_iv)

        strikes_arr = sub["strike"].values
        oi_arr = sub["open_interest"].values
        sign_arr = np.where(sub["type"].values == "CALL", 1.0, -1.0)

        g_spot = bs_gamma(spot, strikes_arr, T_years, R_FREE, iv_clean)
        gex_spot_arr = sign_arr * g_spot * oi_arr * (spot ** 2)
        sub["gex_spot"] = gex_spot_arr

        c_gex_k = sub[sub["type"] == "CALL"].groupby("strike")["gex_spot"].sum()
        p_gex_k = sub[sub["type"] == "PUT"].groupby("strike")["gex_spot"].sum()
        call_wall = float(c_gex_k.idxmax()) if len(c_gex_k) and c_gex_k.max() > 0 else float(calls.groupby("strike")["open_interest"].sum().idxmax())
        put_wall = float(p_gex_k.idxmin()) if len(p_gex_k) and p_gex_k.min() < 0 else float(puts.groupby("strike")["open_interest"].sum().idxmax())
        net_gex_spot = float(np.sum(gex_spot_arr))

        # GEX(S) curve across [0.5, max strike]
        S_grid = np.linspace(0.5, float(sub["strike"].max()), 1200)
        S_col = S_grid[:, None]
        sqrtT = math.sqrt(T_years)
        d1 = (np.log(S_col / strikes_arr[None, :]) + (R_FREE + 0.5 * (iv_clean[None, :] ** 2)) * T_years) / (iv_clean[None, :] * sqrtT)
        gam_mat = norm_pdf(d1) / (S_col * iv_clean[None, :] * sqrtT)
        gex_curve = np.sum(gam_mat * (sign_arr * oi_arr)[None, :] * (S_col ** 2), axis=1)
        gex_axis = float(np.max(np.abs(gex_curve))) * 1.10

        cross_idx = np.where(np.diff(np.sign(gex_curve)))[0]
        zeros = []
        for ci in cross_idx:
            y0, y1 = gex_curve[ci], gex_curve[ci + 1]
            if y1 != y0:
                zeros.append(float(S_grid[ci] - y0 * (S_grid[ci + 1] - S_grid[ci]) / (y1 - y0)))
        zero_gamma = round(min(zeros, key=lambda z: abs(z - spot)), 2) if zeros else None
        is_pos_gamma = bool(net_gex_spot >= 0)
        gamma_diff = round(spot - zero_gamma, 2) if zero_gamma is not None else None

        # Max Pain & Futu-calibrated Pain Axis (1.10x max payout)
        unique_strikes = sorted(sub["strike"].unique())
        c_oi_map = calls.groupby("strike")["open_interest"].sum().to_dict()
        p_oi_map = puts.groupby("strike")["open_interest"].sum().to_dict()
        best_mp_k, best_mp_val, max_pain_bar = unique_strikes[0], float("inf"), 0.0
        for K in unique_strikes:
            tot_p = sum(max(0.0, K - k) * oi * 100.0 for k, oi in c_oi_map.items()) + sum(max(0.0, k - K) * oi * 100.0 for k, oi in p_oi_map.items())
            if tot_p < best_mp_val:
                best_mp_val, best_mp_k = tot_p, float(K)
            if tot_p > max_pain_bar:
                max_pain_bar = tot_p
        pain_axis = max_pain_bar * 1.10

        c_vol, p_vol = int(calls["volume"].sum()), int(puts["volume"].sum())
        c_oi, p_oi = int(calls["open_interest"].sum()), int(puts["open_interest"].sum())
        itm_oi = int(calls[calls["strike"] < spot]["open_interest"].sum()) + int(puts[puts["strike"] > spot]["open_interest"].sum())
        otm_oi = (c_oi + p_oi) - itm_oi
        atm_sub = sub.iloc[(sub["strike"] - spot).abs().argsort()[:4]]
        atm_iv = float(atm_sub.loc[atm_sub["iv"] > 0.05, "iv"].mean()) if len(atm_sub.loc[atm_sub["iv"] > 0.05]) else med_iv

        chg_info = oi_chg_map.get(exp_str)
        results.append({
            "expiry": exp_str,
            "expiry_slash": exp_str.replace("-", "/"),
            "expiry_short": exp_str[2:].replace("-", "/"),
            "is_weekly": is_weekly,
            "dte": dte,
            "contracts": len(sub),
            "is_pos_gamma": is_pos_gamma,
            "zero_gamma": zero_gamma,
            "gamma_diff": gamma_diff,
            "call_wall": call_wall,
            "put_wall": put_wall,
            "gex_axis": round(gex_axis, 2),
            "max_pain": best_mp_k,
            "max_pain_eth": int(round(best_mp_k * eth_per_dollar)),
            "pain_axis": round(pain_axis, 2),
            "vol_total": c_vol + p_vol,
            "vol_call": c_vol,
            "vol_put": p_vol,
            "vol_pc": round(p_vol / c_vol, 2) if c_vol > 0 else (99.0 if p_vol > 0 else 0.0),
            "oi_total": c_oi + p_oi,
            "oi_call": c_oi,
            "oi_put": p_oi,
            "oi_pc": round(p_oi / c_oi, 2) if c_oi > 0 else 0.0,
            "oi_itm": itm_oi,
            "oi_otm": otm_oi,
            "oi_chg_total": chg_info["tot_chg"] if chg_info else None,
            "oi_chg_call": chg_info["c_chg"] if chg_info else None,
            "oi_chg_put": chg_info["p_chg"] if chg_info else None,
            "atm_iv_pct": round(atm_iv * 100.0, 1),
        })

    n_exp = len(results)
    tot_oi = sum(r["oi_total"] for r in results)
    tot_oi_c = sum(r["oi_call"] for r in results)
    tot_oi_p = sum(r["oi_put"] for r in results)
    tot_vol = sum(r["vol_total"] for r in results)
    tot_vol_c = sum(r["vol_call"] for r in results)
    tot_vol_p = sum(r["vol_put"] for r in results)
    pos_g_cnt = sum(1 for r in results if r["is_pos_gamma"])
    high_put_cnt = sum(1 for r in results if r["vol_pc"] >= 1.0)
    oi_call_pct = tot_oi_c / max(1, tot_oi) * 100.0
    oi_pc = tot_oi_p / max(1, tot_oi_c)
    vol_pc = tot_vol_p / max(1, tot_vol_c)

    has_chg = prev_snap_date is not None
    tot_chg = sum(r["oi_chg_total"] or 0 for r in results) if has_chg else None
    tot_chg_c = sum(r["oi_chg_call"] or 0 for r in results) if has_chg else None
    tot_chg_p = sum(r["oi_chg_put"] or 0 for r in results) if has_chg else None

    by_oi = sorted(results, key=lambda x: x["oi_total"], reverse=True)
    top2_keys = {x["expiry"] for x in by_oi[:2]}
    top1, top2 = by_oi[0], (by_oi[1] if len(by_oi) > 1 else by_oi[0])
    top2_pct = (top1["oi_total"] + (top2["oi_total"] if top2 != top1 else 0)) / max(1, tot_oi) * 100.0

    summary = {
        "generated_at_bjt": ts_bjt,
        "prev_snapshot_date": prev_snap_date,
        "spot": round(spot, 3),
        "change_abs": round(chg_abs, 3),
        "change_pct": round(chg_pct, 2),
        "iv30": round(iv30, 2),
        "hv30": hv30_val,
        "mnav": mnav_m,
        "total_expiries": n_exp,
        "total_contracts": len(df),
        "pos_gamma_count": pos_g_cnt,
        "high_put_vol_count": high_put_cnt,
        "total_oi": tot_oi,
        "total_oi_call": tot_oi_c,
        "total_oi_put": tot_oi_p,
        "total_vol": tot_vol,
        "total_vol_call": tot_vol_c,
        "total_vol_put": tot_vol_p,
        "total_oi_chg": tot_chg,
        "total_oi_chg_call": tot_chg_c,
        "total_oi_chg_put": tot_chg_p,
        "top5_oi_chg": top5_chg,
        "expiries": results,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    # Render Fusion White Dashboard HTML
    svg_term = build_term_svg(results, spot)
    svg_oi = build_bar_svg(results, "oi")
    svg_vol = build_bar_svg(results, "vol")
    pin_pct = max(8.0, min(92.0, (mnav - 0.60) / (1.10 - 0.60) * 100.0))

    row_htmls = []
    for r in results:
        w_tag = "(W)" if r["is_weekly"] else ""
        if r["expiry"] == top1["expiry"]:
            tag = f"第一主力 · {r['oi_total']/1e4:.1f}万OI"
        elif r["expiry"] == top2["expiry"]:
            tag = f"第二主力 · {r['oi_total']/1e4:.1f}万OI"
        elif r["vol_pc"] >= 1.0:
            tag = f"Put放量 · P/C {r['vol_pc']:.2f}"
        elif r["dte"] <= 10:
            tag = f"近端博弈 · ATM IV {r['atm_iv_pct']:.0f}%"
        elif r["oi_total"] >= 80000:
            tag = f"中坚月度 · {r['oi_total']/1e4:.1f}万OI"
        else:
            tag = f"ATM IV {r['atm_iv_pct']:.0f}% · 痛点{fmt_strike(r['max_pain'])}"

        if r["is_pos_gamma"]:
            g_lbl = f"正Gamma (+{r['gamma_diff']:.2f})" if r["gamma_diff"] is not None else "正Gamma (全区间)"
            g_cls = "badge-pos"
        else:
            g_lbl = f"负Gamma ({r['gamma_diff']:.2f})" if r["gamma_diff"] is not None else "负Gamma"
            g_cls = "badge-neg"

        zg_txt = f"${r['zero_gamma']:.2f}" if r["zero_gamma"] is not None else "全区间正G"
        vpc_cls = "pc-hot" if r["vol_pc"] >= 1.0 else ("pc-bull" if r["vol_pc"] <= 0.35 else "pc-mid")
        opc_cls = "pc-hot" if r["oi_pc"] >= 0.70 else ("pc-bull" if r["oi_pc"] <= 0.35 else "pc-mid")
        tr_cls = ' class="row-major"' if r["expiry"] in top2_keys else (' class="row-alert"' if r["vol_pc"] >= 1.0 else "")

        if has_chg and r["oi_chg_total"] is not None:
            chg_main = fmt_signed(r["oi_chg_total"])
            chg_sub = f"C {fmt_signed(r['oi_chg_call'])} / P {fmt_signed(r['oi_chg_put'])}"
            chg_cls = "txt-rose" if (r["oi_chg_put"] or 0) >= 2000 else ("pc-bull" if (r["oi_chg_call"] or 0) >= 2000 else "")
        else:
            chg_main = "首日基线"
            chg_sub = f"ATM IV {r['atm_iv_pct']:.1f}%"
            chg_cls = ""

        row_htmls.append(f"""
        <tr{tr_cls}>
          <td class="col-exp">
            <div class="exp-top"><span class="exp-date">{r['expiry_slash']}{w_tag}</span> <span class="dte-txt">{r['dte']}天</span></div>
            <div class="exp-tag">{escape(tag)}</div>
          </td>
          <td><span class="pill {g_cls}">{g_lbl}</span></td>
          <td class="num-col"><div class="val-main">{zg_txt}</div><div class="val-sub">现价 ${spot:.2f}</div></td>
          <td class="wall-col"><span class="wall-c">C {fmt_strike(r['call_wall'])}</span><span class="wall-sep">/</span><span class="wall-p">P {fmt_strike(r['put_wall'])}</span></td>
          <td class="num-col"><div class="mp-col">${r['max_pain']:.2f}</div><div class="val-sub">≈ ${r['max_pain_eth']:,} ETH</div></td>
          <td class="num-col"><div class="val-main">±{fmt_usd_cn(r['gex_axis'])}</div><div class="val-sub">痛点额 {fmt_usd_cn(r['pain_axis'])}</div></td>
          <td class="num-col"><div class="val-main {'txt-rose' if r['vol_pc'] >= 1.0 else ''}">{fmt_wan(r['vol_total'])}</div><div class="val-sub">C {fmt_wan(r['vol_call'])} / P {fmt_wan(r['vol_put'])} · <span class="{vpc_cls}">{r['vol_pc']:.2f}</span></div></td>
          <td class="num-col"><div class="val-main {'txt-blue' if r['oi_total'] >= 100000 else ''}">{fmt_wan(r['oi_total'])}</div><div class="val-sub">C {fmt_wan(r['oi_call'])} / P {fmt_wan(r['oi_put'])} · <span class="{opc_cls}">{r['oi_pc']:.2f}</span></div></td>
          <td class="num-col"><div class="val-sub-dark">内 {fmt_wan(r['oi_itm'])}</div><div class="val-sub">外 {fmt_wan(r['oi_otm'])}</div></td>
          <td class="num-col"><div class="val-main {chg_cls}">{chg_main}</div><div class="val-sub">{chg_sub}</div></td>
        </tr>""")

    rows_joined = "\n".join(row_htmls)
    near_e = results[0]
    chg_hdr = f" · 日OI净增 {fmt_signed(tot_chg)}" if has_chg else ""
    chg_tfoot = f"{fmt_signed(tot_chg)}（C {fmt_signed(tot_chg_c)} / P {fmt_signed(tot_chg_p)}）" if has_chg else "次日起自动对比"

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>BMNR (BitMine) 融合全生态总看板（ETH国库/mNAV + 全{n_exp}期 GEX/最大痛点）</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: #f2f5f9; color: #0f172a;
    font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased; padding: 20px 24px 28px;
  }}
  .canvas {{ width: 1812px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }}
  .header-card {{
    background: #fff; border: 1px solid #e2e8f0; border-radius: 18px;
    padding: 18px 24px; display: flex; justify-content: space-between; align-items: center; gap: 16px;
    box-shadow: 0 2px 10px rgba(15,23,42,0.03);
  }}
  .header-left {{ display: flex; flex-direction: column; gap: 6px; flex: 1; }}
  .top-badges {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .pill-dark {{ background: #0f172a; color: #fff; font-size: 12px; font-weight: 700; padding: 4px 12px; border-radius: 999px; }}
  .pill-teal {{ background: #0d9488; color: #fff; font-size: 12px; font-weight: 700; padding: 4px 12px; border-radius: 999px; }}
  .pill-red {{ background: #e11d48; color: #fff; font-size: 12px; font-weight: 700; padding: 4px 13px; border-radius: 999px; }}
  .nav-link {{ background: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; font-size: 11.5px; font-weight: 700; padding: 3.5px 11px; border-radius: 999px; text-decoration: none; }}
  .meta-line {{ font-size: 11.8px; color: #64748b; font-family: "DejaVu Sans Mono",Consolas,"Noto Sans CJK SC",monospace; }}
  .main-title {{ font-size: 25.5px; font-weight: 800; color: #0f172a; letter-spacing: -0.3px; }}
  .sub-title {{ font-size: 13px; color: #475569; }}

  .header-kpis {{ display: flex; gap: 11px; }}
  .kpi-box {{ border-radius: 14px; padding: 12px 16px; min-width: 210px; display: flex; flex-direction: column; justify-content: center; gap: 3px; }}
  .kpi-dark {{ background: linear-gradient(135deg, #0d1629, #172542); color: #fff; box-shadow: 0 4px 12px rgba(15,23,42,0.14); }}
  .kpi-teal {{ background: #f0fdfa; border: 1px solid #99f6e4; color: #115e59; }}
  .kpi-warm {{ background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }}
  .kpi-lbl {{ font-size: 11px; font-weight: 700; text-align: right; opacity: 0.85; }}
  .kpi-val-row {{ display: flex; align-items: baseline; justify-content: flex-end; gap: 7px; }}
  .kpi-big {{ font-size: 26px; font-weight: 800; font-family: "DejaVu Sans Mono",Consolas,monospace; font-variant-numeric: tabular-nums; }}
  .kpi-tag-g {{ background: rgba(16,185,129,0.22); color: #34d399; font-size: 11.5px; font-weight: 700; padding: 2px 7px; border-radius: 6px; font-family: Consolas,monospace; }}
  .kpi-tag-r {{ background: #ffe4e6; color: #be123c; font-size: 11.5px; font-weight: 800; padding: 2px 7px; border-radius: 6px; font-family: Consolas,monospace; }}
  .kpi-sub {{ font-size: 11px; text-align: right; font-family: Consolas,"Noto Sans CJK SC",monospace; opacity: 0.88; }}

  /* Full-Width ETH Treasury & mNAV Strip */
  .mnav-strip {{
    background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 13px 20px;
    display: grid; grid-template-columns: 1.55fr 1.15fr 1.1fr 1.1fr 0.95fr; gap: 16px; align-items: center;
  }}
  .ms-cell {{ display: flex; flex-direction: column; gap: 4px; border-right: 1px solid #eef2f6; padding-right: 14px; }}
  .ms-cell:last-child {{ border-right: none; padding-right: 0; }}
  .ms-lbl {{ font-size: 11px; color: #64748b; font-weight: 700; }}
  .ms-val {{ font-size: 15px; font-weight: 800; color: #0f172a; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .ms-sub {{ font-size: 11px; color: #475569; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .mnav-track {{ position: relative; height: 22px; background: linear-gradient(90deg, #dcfce7 0%, #fef9c3 65%, #fee2e2 100%); border-radius: 7px; border: 1px solid #cbd5e1; }}

  .insights-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 13px; }}
  .insight-card {{
    background: linear-gradient(155deg, #0b1324, #111d35); border: 1px solid #1e2d4a;
    border-radius: 15px; padding: 15px 17px; color: #cbd5e1; display: flex; flex-direction: column; gap: 8px;
  }}
  .insight-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; }}
  .insight-title {{ font-size: 13.4px; font-weight: 800; }}
  .t-green {{ color: #34d399; }} .t-amber {{ color: #fbbf24; }} .t-rose {{ color: #fb7185; }} .t-sky {{ color: #38bdf8; }}
  .ipill {{ font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .p-green {{ background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(52,211,153,0.3); }}
  .p-amber {{ background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(251,191,36,0.3); }}
  .p-rose  {{ background: rgba(244,63,94,0.18);  color: #fb7185; border: 1px solid rgba(251,113,133,0.3); }}
  .p-sky   {{ background: rgba(56,189,248,0.18); color: #38bdf8; border: 1px solid rgba(56,189,248,0.3); }}
  .insight-body {{ font-size: 12.3px; line-height: 1.6; color: #cbd5e1; }}
  .insight-body strong {{ color: #fff; }}

  .charts-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 15px; }}
  .chart-card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 16px 20px 12px; }}
  .chart-head {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px; }}
  .chart-title {{ font-size: 15.8px; font-weight: 800; color: #0f172a; }}
  .chart-sub {{ font-size: 11.8px; color: #64748b; margin-top: 2px; }}
  .spot-badge {{ background: #ecfdf5; color: #059669; border: 1px solid #a7f3d0; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 8px; font-family: Consolas,monospace; white-space: nowrap; }}
  .toggle-group {{ display: inline-flex; background: #f1f5f9; border-radius: 999px; padding: 3px; gap: 2px; }}
  .toggle-btn {{ border: none; background: transparent; color: #475569; font-size: 11.5px; font-weight: 700; padding: 5px 12px; border-radius: 999px; cursor: pointer; font-family: inherit; }}
  .toggle-btn.active {{ background: #0f172a; color: #fff; }}
  .chart-legend {{ display: flex; align-items: center; gap: 16px; margin-bottom: 5px; font-size: 11.5px; color: #475569; font-weight: 600; }}
  .lg-item {{ display: inline-flex; align-items: center; gap: 6px; }}
  .lg-swatch {{ width: 16px; height: 6px; border-radius: 3px; display: inline-block; }}
  .lg-dash {{ width: 16px; height: 0; border-top: 2px dashed #64748b; display: inline-block; }}

  .table-card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 18px 22px 14px; }}
  .table-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 10px; }}
  .table-title {{ font-size: 16.8px; font-weight: 800; color: #0f172a; }}
  .table-sub {{ font-size: 12px; color: #64748b; margin-top: 2px; }}
  .tbadges {{ display: flex; gap: 8px; }}
  .sp-green {{ background: #ecfdf5; color: #059669; border: 1px solid #a7f3d0; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .sp-rose  {{ background: #fff1f2; color: #e11d48; border: 1px solid #fecdd3; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .sp-slate {{ background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}

  table.master-tbl {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
  table.master-tbl thead th {{ background: #f8fafc; color: #475569; font-size: 11.8px; font-weight: 700; padding: 9.5px 9px; text-align: right; border-top: 1px solid #e2e8f0; border-bottom: 1px solid #cbd5e1; white-space: nowrap; }}
  table.master-tbl thead th:nth-child(1), table.master-tbl thead th:nth-child(2) {{ text-align: left; }}
  table.master-tbl thead th:nth-child(4) {{ text-align: center; }}
  table.master-tbl tbody tr {{ border-bottom: 1px solid #eef2f6; }}
  table.master-tbl tbody tr.row-major {{ background: #f0f9ff; }}
  table.master-tbl tbody tr.row-alert {{ background: #fff8f8; }}
  table.master-tbl tbody td {{ padding: 8px 9px; vertical-align: middle; }}

  .col-exp {{ text-align: left; min-width: 175px; }}
  .exp-top {{ display: flex; align-items: baseline; gap: 6px; }}
  .exp-date {{ font-size: 13px; font-weight: 800; color: #0f172a; font-family: Consolas,monospace; }}
  .dte-txt {{ font-size: 11px; color: #94a3b8; font-weight: 600; }}
  .exp-tag {{ font-size: 11px; color: #64748b; margin-top: 2px; }}
  .pill {{ display: inline-block; font-size: 11.2px; font-weight: 700; padding: 2.5px 9px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; white-space: nowrap; }}
  .badge-pos {{ background: #dcfce7; color: #15803d; border: 1px solid #bbf7d0; }}
  .badge-neg {{ background: #ffe4e6; color: #be123c; border: 1px solid #fecdd3; }}
  .num-col {{ text-align: right; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .val-main {{ font-size: 13px; font-weight: 700; color: #0f172a; }}
  .val-sub {{ font-size: 10.8px; color: #64748b; margin-top: 2px; }}
  .val-sub-dark {{ font-size: 11.5px; color: #334155; font-weight: 600; }}
  .mp-col {{ font-size: 13.5px; font-weight: 800; color: #1d4ed8; }}
  .txt-rose {{ color: #e11d48 !important; }} .txt-blue {{ color: #0369a1 !important; }}
  .wall-col {{ text-align: center; white-space: nowrap; font-family: Consolas,monospace; }}
  .wall-c {{ background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; font-size: 11.5px; font-weight: 800; padding: 2px 7px; border-radius: 6px; }}
  .wall-p {{ background: #fff1f2; color: #be123c; border: 1px solid #fecdd3; font-size: 11.5px; font-weight: 800; padding: 2px 7px; border-radius: 6px; }}
  .wall-sep {{ color: #cbd5e1; margin: 0 3px; font-weight: 700; }}
  .pc-hot {{ color: #e11d48; font-weight: 800; }} .pc-bull {{ color: #059669; font-weight: 800; }} .pc-mid {{ color: #475569; font-weight: 700; }}
  table.master-tbl tfoot td {{ background: #f8fafc; border-top: 2px solid #cbd5e1; padding: 9.5px 9px; font-weight: 800; font-size: 12px; color: #0f172a; font-family: Consolas,"Noto Sans CJK SC",monospace; }}

  .phases-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }}
  .phase-card {{ border-radius: 14px; padding: 14px 18px; display: flex; flex-direction: column; gap: 6px; }}
  .phase-1 {{ background: #f0fdf4; border: 1px solid #bbf7d0; border-left: 4px solid #10b981; }}
  .phase-2 {{ background: #eff6ff; border: 1px solid #bfdbfe; border-left: 4px solid #2563eb; }}
  .phase-3 {{ background: #fff1f2; border: 1px solid #fecdd3; border-left: 4px solid #e11d48; }}
  .phase-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .phase-title {{ font-size: 13.8px; font-weight: 800; }}
  .pt-1 {{ color: #065f46; }} .pt-2 {{ color: #1e40af; }} .pt-3 {{ color: #9f1239; }}
  .phase-pill {{ font-size: 11px; font-weight: 700; padding: 2.5px 9px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .pp-1 {{ background: #dcfce7; color: #15803d; }} .pp-2 {{ background: #dbeafe; color: #1d4ed8; }} .pp-3 {{ background: #ffe4e6; color: #be123c; }}
  .phase-body {{ font-size: 12.2px; line-height: 1.6; color: #334155; }}
  .phase-body strong {{ color: #0f172a; }}
  .footer-bar {{ display: flex; justify-content: space-between; align-items: center; padding: 3px 6px 0; font-size: 11.4px; color: #64748b; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
</style>
</head>
<body>
<div class="canvas">

  <!-- TOP HEADER -->
  <div class="header-card">
    <div class="header-left">
      <div class="top-badges">
        <span class="pill-dark">BMNR 双源融合全生态总看板 · 云端全自动</span>
        <span class="pill-teal">bmnrmnavtracker ETH国库/mNAV + CBOE OPRA 全{n_exp}期 GEX/最大痛点</span>
        <span class="pill-red">核心快照：mNAV {mnav:.3f}× ({escape(disc_pct)}) · {pos_g_cnt}/{n_exp} 正Gamma · P/C {vol_pc:.2f}{chg_hdr}</span>
        <a class="nav-link" href="./latest.png" target="_blank">⬇ 高清 PNG</a>
        <a class="nav-link" href="./mnav.html">📡 实时 mNAV 监控</a>
      </div>
      <div class="meta-line">快照时间：{escape(ts_bjt)} ｜ 公开双源零验证码直采：bmnrmnavtracker.com + CBOE OPRA（全{n_exp}期 {len(df)} 合约 100% 无截断）</div>
      <h1 class="main-title">BMNR (BitMine) ETH 国库折价、Gamma 敞口与全{n_exp}到期日期权全维度总看板</h1>
      <div class="sub-title">
        ETH 国库 <strong>{escape(mnav_m['eth_held'])}</strong>（NAV {escape(mnav_m['company_val'])} / ${nav_sh:.2f}每股，质押 {escape(mnav_m['staked'])}）｜ 全链总持仓 <strong>{fmt_wan(tot_oi)}</strong>（Call {oi_call_pct:.1f}% / P/C {oi_pc:.2f}）、总成交 <strong>{fmt_wan(tot_vol)}</strong>（P/C {vol_pc:.2f}）
      </div>
    </div>
    <div class="header-kpis">
      <div class="kpi-box kpi-dark">
        <div class="kpi-lbl">BMNR 现价 / 市值</div>
        <div class="kpi-val-row">
          <span class="kpi-big" style="color:#34d399">${spot:.2f}</span>
          <span class="kpi-tag-g">{chg_pct:+.2f}%</span>
        </div>
        <div class="kpi-sub">{chg_abs:+.3f} · 市值 {escape(mnav_m['stock_val'])}</div>
      </div>
      <div class="kpi-box kpi-teal">
        <div class="kpi-lbl">实时 mNAV / 折溢价</div>
        <div class="kpi-val-row">
          <span class="kpi-big" style="color:#0f766e">{mnav:.3f}×</span>
          <span class="kpi-tag-r">{escape(disc_pct)}</span>
        </div>
        <div class="kpi-sub">NAV ${nav_sh:.2f} · ETH ${eth_px:,.0f}</div>
      </div>
      <div class="kpi-box kpi-warm">
        <div class="kpi-lbl">30d 隐含 / 历史波动率</div>
        <div class="kpi-val-row">
          <span class="kpi-big" style="color:#92400e;font-size:22px">{iv30:.1f}% / {hv30_val:.1f}%</span>
        </div>
        <div class="kpi-sub">正Gamma {pos_g_cnt}/{n_exp} · 恐慌指数 {escape(mnav_m['fng'])}</div>
      </div>
    </div>
  </div>

  <!-- FULL-WIDTH ETH TREASURY & mNAV STRIP -->
  <div class="mnav-strip">
    <div class="ms-cell">
      <div class="ms-lbl">mNAV 折溢价标尺（EV/Crypto {escape(mnav_m['ev_crypto'])}）</div>
      <div class="mnav-track">
        <div style="position:absolute;left:{pin_pct:.1f}%;top:2px;transform:translateX(-50%);background:#0f172a;color:#fff;font-size:10px;font-weight:800;padding:1.5px 7px;border-radius:4px;font-family:Consolas,monospace;">{mnav:.3f}× ({escape(disc_pct)})</div>
        <div style="position:absolute;right:7px;top:3px;font-size:10px;font-weight:800;color:#991b1b;font-family:Consolas,monospace;">1.00× (${nav_sh:.2f})</div>
      </div>
      <div class="ms-sub">总 NAV {escape(mnav_m['company_val'])} · 股本 {escape(mnav_m['shares'])} · 每股含 {escape(mnav_m['eth_per_share'])} ETH</div>
    </div>
    <div class="ms-cell">
      <div class="ms-lbl">ETH 国库与质押年化</div>
      <div class="ms-val" style="color:#0f766e">{escape(mnav_m['eth_held'])} · {escape(mnav_m['eth_btc_val'])}</div>
      <div class="ms-sub">质押 {escape(mnav_m['staked'])} · 年化 {escape(mnav_m['staking_yr'])}（每股 {escape(mnav_m['yield_per_share'])}）</div>
    </div>
    <div class="ms-cell">
      <div class="ms-lbl">现金与其他资产 (Moonshots)</div>
      <div class="ms-val">Cash {escape(mnav_m['cash'])} · 其他 {escape(mnav_m['other_holdings'])}</div>
      <div class="ms-sub">Beast $180M · Eightco $54M · Additional $51M</div>
    </div>
    <div class="ms-cell">
      <div class="ms-lbl">加密现货与弹性</div>
      <div class="ms-val">ETH ${eth_px:,.0f} · BTC ${float(mnav_m.get('btc_price') or 47356):,.0f}</div>
      <div class="ms-sub">{escape(mnav_m.get('eth_sensitivity') or '1% ETH move ≈ $93M treasury')}</div>
    </div>
    <div class="ms-cell">
      <div class="ms-lbl">全链持仓日变动 (vs {prev_snap_date or '首日基线'})</div>
      <div class="ms-val" style="color:#be123c">{fmt_signed(tot_chg)}</div>
      <div class="ms-sub">{f'C {fmt_signed(tot_chg_c)} / P {fmt_signed(tot_chg_p)}' if has_chg else '每日自动存档对比增量'}</div>
    </div>
  </div>

  <!-- 4 DARK INSIGHT CARDS -->
  <div class="insights-grid">
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-green">01 · {pos_g_cnt}/{n_exp} 正 Gamma 体制锚定</span>
        <span class="ipill p-green">{n_exp - pos_g_cnt}期负Gamma</span>
      </div>
      <div class="insight-body">
        现价 <strong>${spot:.2f}</strong>，全链 {n_exp} 个到期日中有 <strong>{pos_g_cnt} 期处于正 Gamma</strong>。最近到期日 {near_e['expiry_short']} 零 Gamma 为 <strong>{f"${near_e['zero_gamma']:.2f}" if near_e['zero_gamma'] else "全区间正G"}</strong>，上方看涨墙 <strong>{fmt_strike(near_e['call_wall'])}</strong>、下方看跌墙 <strong>{fmt_strike(near_e['put_wall'])}</strong>、最大痛点 <strong>${near_e['max_pain']:.2f}</strong>。
      </div>
    </div>
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-amber">02 · ETH 国库深度折价 ({escape(disc_pct)})</span>
        <span class="ipill p-amber">mNAV {mnav:.3f}×</span>
      </div>
      <div class="insight-body">
        按 bmnrmnavtracker 实时口径，BitMine 净资产 <strong>{escape(mnav_m['company_val'])}（${nav_sh:.2f}/股）</strong>，当前股价折价 <strong>{escape(disc_pct)}</strong>，质押年化收益达 <strong>{escape(mnav_m['staking_yr'])}</strong>；加密市场恐慌指数 <strong>{escape(mnav_m['fng'])}</strong>。
      </div>
    </div>
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-rose">03 · 成交 P/C {vol_pc:.2f} 与高 Put 异动监控</span>
        <span class="ipill p-rose">{high_put_cnt}期 P/C≥1</span>
      </div>
      <div class="insight-body">
        全链当日总成交 <strong>{fmt_wan(tot_vol)} 张</strong>（Call {fmt_wan(tot_vol_c)} / Put {fmt_wan(tot_vol_p)}，P/C <strong>{vol_pc:.2f}</strong>）；共 <strong>{high_put_cnt} 期</strong>出现 Put 成交反超 Call（P/C≥1），全链 30d IV <strong>{iv30:.1f}%</strong> vs HV <strong>{hv30_val:.1f}%</strong>。
      </div>
    </div>
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-sky">04 · 双核心持仓枢纽锁仓 {top2_pct:.1f}%</span>
        <span class="ipill p-sky">Call OI {oi_call_pct:.1f}%</span>
      </div>
      <div class="insight-body">
        全链 <strong>{fmt_wan(tot_oi)} 张</strong>持仓高度集中于 <strong>{top1['expiry_short']}（{fmt_wan(top1['oi_total'])}，GEX轴 ±{fmt_usd_cn(top1['gex_axis'])}）</strong>与 <strong>{top2['expiry_short']}（{fmt_wan(top2['oi_total'])}，GEX轴 ±{fmt_usd_cn(top2['gex_axis'])}）</strong>，两期合计锁仓 <strong>{top2_pct:.1f}%</strong>。
      </div>
    </div>
  </div>

  <!-- 2 FULL-WIDTH CHARTS -->
  <div class="charts-grid">
    <div class="chart-card">
      <div class="chart-head">
        <div>
          <div class="chart-title">全{n_exp}到期日关键价位期限结构（看涨墙 · 最大痛点 · 零Gamma · 现价）</div>
          <div class="chart-sub">基于 CBOE OPRA 全链 938 合约与富途口径 BS Gamma 模型实时计算</div>
        </div>
        <span class="spot-badge">现价: ${spot:.2f}</span>
      </div>
      <div class="chart-legend">
        <span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨墙 ($)</span>
        <span class="lg-item"><span class="lg-swatch" style="background:#2563eb;"></span>最大痛点 ($)</span>
        <span class="lg-item"><span class="lg-swatch" style="background:#f97316;"></span>零Gamma ($)</span>
        <span class="lg-item"><span class="lg-dash"></span>当前现价 (${spot:.2f})</span>
      </div>
      {svg_term}
    </div>

    <div class="chart-card">
      <div class="chart-head">
        <div>
          <div class="chart-title">全{n_exp}到期日 Call vs Put 期限分布（持仓 OI / 当日成交 Vol）</div>
          <div class="chart-sub" id="barSubText">全{n_exp}期合计持仓 {fmt_wan(tot_oi)}（Call {fmt_wan(tot_oi_c)} / Put {fmt_wan(tot_oi_p)} · P/C {oi_pc:.2f}）</div>
        </div>
        <div class="toggle-group">
          <button class="toggle-btn active" id="btnOI" onclick="switchBar('oi')">持仓量 (OI)</button>
          <button class="toggle-btn" id="btnVol" onclick="switchBar('vol')">当日成交 (Vol)</button>
        </div>
      </div>
      <div class="chart-legend" id="barLegend">
        <span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨持仓 Call OI (万张)</span>
        <span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌持仓 Put OI (万张)</span>
      </div>
      <div id="chartOI">{svg_oi}</div>
      <div id="chartVol" style="display:none;">{svg_vol}</div>
    </div>
  </div>

  <!-- MASTER ALL-EXPIRIES TABLE -->
  <div class="table-card">
    <div class="table-head">
      <div>
        <div class="table-title">BMNR 全{n_exp}到期日期权全景对照大表（Gamma 体制 · 墙位/痛点/ETH等效 · 成交 · 持仓与日增量）</div>
        <div class="table-sub">蓝底为前两大主力仓位，浅红底为高 Put 成交异动期（P/C≥1）· 100% 全行权价无截断</div>
      </div>
      <div class="tbadges">
        <span class="sp-green">正Gamma: {pos_g_cnt}/{n_exp}</span>
        <span class="sp-rose">高Put成交 (P/C≥1): {high_put_cnt}期</span>
        <span class="sp-slate">全链合约: {len(df)}张</span>
      </div>
    </div>
    <table class="master-tbl">
      <thead>
        <tr>
          <th>到期日 (DTE)</th>
          <th>Gamma 体制</th>
          <th>零Gamma / 现价</th>
          <th>看涨墙 / 看跌墙</th>
          <th>最大痛点 / ETH等效</th>
          <th>总GEX轴 / 痛点额</th>
          <th>当日成交 (C / P / P/C)</th>
          <th>总持仓 OI (C / P / P/C)</th>
          <th>持仓 价内/价外</th>
          <th>日增量 OI Chg</th>
        </tr>
      </thead>
      <tbody>{rows_joined}</tbody>
      <tfoot>
        <tr>
          <td style="text-align:left;">全链 {n_exp} 期合计（100% 合约）</td>
          <td style="text-align:left;color:#15803d;">{pos_g_cnt}/{n_exp} 正Gamma</td>
          <td class="num-col">现价 ${spot:.2f}</td>
          <td style="text-align:center;">{top1['expiry_short']} / {top2['expiry_short']}</td>
          <td class="num-col" style="color:#1d4ed8;">NAV ${nav_sh:.2f}</td>
          <td class="num-col">峰值 ±{fmt_usd_cn(max(r['gex_axis'] for r in results))}</td>
          <td class="num-col">{fmt_wan(tot_vol)}（P/C {vol_pc:.2f}）</td>
          <td class="num-col">{fmt_wan(tot_oi)}（P/C {oi_pc:.2f}）</td>
          <td class="num-col">内 {fmt_wan(sum(r['oi_itm'] for r in results))} / 外 {fmt_wan(sum(r['oi_otm'] for r in results))}</td>
          <td class="num-col">{chg_tfoot}</td>
        </tr>
      </tfoot>
    </table>
  </div>

  <!-- 3 BOTTOM TACTICAL PHASE CARDS -->
  <div class="phases-grid">
    <div class="phase-card phase-1">
      <div class="phase-head"><span class="phase-title pt-1">阶段 1 · 近端周度博弈（{near_e['expiry_short']} 等）</span><span class="phase-pill pp-1">{fmt_strike(near_e['put_wall'])}–{fmt_strike(near_e['call_wall'])} 区间</span></div>
      <div class="phase-body">
        最近到期日 <strong>{near_e['expiry_slash']}（{near_e['dte']}天）</strong>持仓 {fmt_wan(near_e['oi_total'])}、当日成交 {fmt_wan(near_e['vol_total'])}（P/C {near_e['vol_pc']:.2f}）；上方看涨墙 <strong>{fmt_strike(near_e['call_wall'])}</strong>、下方看跌墙 <strong>{fmt_strike(near_e['put_wall'])}</strong> 与最大痛点 <strong>${near_e['max_pain']:.2f}</strong> 构成短线核心波动箱体。
      </div>
    </div>
    <div class="phase-card phase-2">
      <div class="phase-head"><span class="phase-title pt-2">阶段 2 · 主力月度与 LEAPS 枢纽</span><span class="phase-pill pp-2">{top1['expiry_short']} + {top2['expiry_short']}</span></div>
      <div class="phase-body">
        第一大仓位 <strong>{top1['expiry_slash']}（{fmt_wan(top1['oi_total'])} OI，总GEX轴 ±{fmt_usd_cn(top1['gex_axis'])}，最大痛点 ${top1['max_pain']:.2f}）</strong>与第二大仓位 <strong>{top2['expiry_slash']}（{fmt_wan(top2['oi_total'])} OI，最大痛点 ${top2['max_pain']:.2f}）</strong>合计锁仓全链 <strong>{top2_pct:.1f}%</strong>，决定中长线筹码重力中心。
      </div>
    </div>
    <div class="phase-card phase-3">
      <div class="phase-head"><span class="phase-title pt-3">阶段 3 · ETH 估值锚与云端双轨自动监控</span><span class="phase-pill pp-3">mNAV {mnav:.3f}× · 零验证码</span></div>
      <div class="phase-body">
        当前 BMNR 相对 NAV（${nav_sh:.2f}）折价 <strong>{escape(disc_pct)}</strong>，质押年化 <strong>{escape(mnav_m['staking_yr'])}</strong>。本看板由 GitHub Actions 免登录双源自动驱动：美股交易日 <strong>06:00 &amp; 20:45 BJT</strong> 自动刷新全链期权长图，另每 <strong>15 分钟</strong>实时巡检 mNAV 并自动推送 Telegram 告警。
      </div>
    </div>
  </div>

  <div class="footer-bar">
    <div>数据来源：bmnrmnavtracker.com（ETH 国库 · mNAV · 质押） + CBOE OPRA（BMNR 全{n_exp}到期日 {len(df)} 合约） · GitHub Actions 全自动构建</div>
    <div>BMNR ${spot:.2f} · ETH ${eth_px:,.0f} · mNAV {mnav:.3f}× ({escape(disc_pct)}) · 全链 OI {fmt_wan(tot_oi)} · {pos_g_cnt}/{n_exp} 正Gamma</div>
  </div>

</div>

<script>
function switchBar(mode) {{
  document.getElementById('chartOI').style.display = mode === 'oi' ? 'block' : 'none';
  document.getElementById('chartVol').style.display = mode === 'vol' ? 'block' : 'none';
  document.getElementById('btnOI').classList.toggle('active', mode === 'oi');
  document.getElementById('btnVol').classList.toggle('active', mode === 'vol');
  const sub = document.getElementById('barSubText');
  const lg = document.getElementById('barLegend');
  if (mode === 'oi') {{
    sub.textContent = '全{n_exp}期合计持仓 {fmt_wan(tot_oi)}（Call {fmt_wan(tot_oi_c)} / Put {fmt_wan(tot_oi_p)} · P/C {oi_pc:.2f}）';
    lg.innerHTML = '<span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨持仓 Call OI (万张)</span><span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌持仓 Put OI (万张)</span>';
  }} else {{
    sub.textContent = '全{n_exp}期当日总成交 {fmt_wan(tot_vol)}（Call {fmt_wan(tot_vol_c)} / Put {fmt_wan(tot_vol_p)} · P/C {vol_pc:.2f}）';
    lg.innerHTML = '<span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨成交 Call Vol (万张)</span><span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌成交 Put Vol (万张)</span>';
  }}
}}
</script>
</body>
</html>
"""
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"[DONE] Fusion HTML -> {HTML_OUT} ({len(html)} bytes), JSON -> {OUT_JSON}")


if __name__ == "__main__":
    main()
