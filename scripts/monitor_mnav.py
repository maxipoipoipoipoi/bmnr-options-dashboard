"""
Real-time BMNR mNAV monitor referencing https://www.bmnrmnavtracker.com/
(Public pages /desk and /dat-board — NO login required!).

Features:
  1. Scrapes live mNAV, discount %, EV/crypto, BMNR price, NAV/share, ETH/BTC prices,
     ETH held & staked, staking run-rate, shares outstanding, cash/moonshots, Fear & Greed,
     and the 7-name DAT mNAV leaderboard.
  2. Appends every reading to data/mnav_history.jsonl (keeps last 500 points) and updates
     a crisp mobile-friendly GitHub Pages dashboard at docs/mnav.html.
  3. Smart Telegram Alerting (zero spam):
     - Deep discount alert: mNAV <= MNAV_LOW_ALERT (default 0.78)
     - Par/Premium alert:   mNAV >= MNAV_HIGH_ALERT (default 1.00)
     - Step move alert:     |mNAV - last_alerted_mnav| >= MNAV_STEP_ALERT (default 0.02)
     - Treasury filing alert: ETH held or Share count changed!
     - Periodic heartbeat:  every HEARTBEAT_HOURS (default 4h; set 0 to disable) or FORCE_NOTIFY=1
"""
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from html import escape
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
DOCS_DIR = os.path.join(ROOT, "docs")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(DOCS_DIR, exist_ok=True)

STATE_FILE = os.path.join(DATA_DIR, "mnav_state.json")
HIST_FILE = os.path.join(DATA_DIR, "mnav_history.jsonl")
MNAV_HTML = os.path.join(DOCS_DIR, "mnav.html")

BJT = timezone(timedelta(hours=8))

sys.path.insert(0, os.path.join(ROOT, "scripts"))
from send_telegram import send_text


def parse_desk_text(txt: str) -> dict:
    def grab(pat, default=None):
        m = re.search(pat, txt, re.IGNORECASE | re.MULTILINE)
        return m.group(1).strip() if m else default

    def grab_num(pat, default=None):
        s = grab(pat)
        if not s:
            return default
        s = s.replace(",", "").replace("$", "").replace("%", "").replace("×", "").replace("x", "").strip()
        try:
            return float(s)
        except ValueError:
            return default

    mnav = grab_num(r"(?:^|\n)mNAV\s*\n\s*([\d.]+)[×x]?")
    discount_pct = grab(r"([+-]?\d+(?:\.\d+)?%)\s+vs the ETH in the company")
    value_per_share = grab_num(r"Value\s*/\s*share\s*\n\s*\$([\d.]+)")
    stock_price = grab_num(r"(?:^|\n)Stock\s*\n\s*\$([\d.]+)")
    eth_price = grab_num(r"(?:^|\n)ETH\s*\n\s*\$([\d,]+(?:\.\d+)?)")
    btc_price = grab_num(r"(?:^|\n)BTC\s*\n\s*\$([\d,]+(?:\.\d+)?)")
    company_val = grab(r"Company value\s*\n\s*(\$[\d.]+[BM])") or "—"
    eth_btc_val = grab(r"ETH \+ BTC\s*\n\s*(\$[\d.]+[BM])") or "—"
    stock_val = grab(r"Stock value\s*\n\s*(\$[\d.]+[BM])") or "—"
    ev_crypto = grab(r"EV\s*/\s*crypto\s*\n\s*([\d.]+[×x]?)") or "—"
    eth_held = grab(r"ETH in company\s*\n\s*([\d.]+M\s*ETH)") or grab(r"ETH held\s*\n\s*([\d.]+M)") or "—"
    staked = grab(r"Staked\s*\n\s*([^\n]+)") or "—"
    staking_yr = grab(r"Staking\s*/\s*year\s*\n\s*(\$[\d.]+[BM])") or "—"
    yield_per_share = grab(r"Yield\s*/\s*share\s*\n\s*(\$[\d.]+)") or "—"
    eth_per_share = grab(r"ETH\s*/\s*share\s*\n\s*([\d.]+)") or "—"
    cash = grab(r"(?:^|\n)Cash\s*\n\s*(\$[\d.]+[BM])") or "—"
    other_holdings = grab(r"Other holdings\s*\n\s*(\$[\d.]+[BM])") or "—"
    shares = grab(r"(?:^|\n)Shares\s*\n\s*([\d.]+[BM])") or "—"
    fng_val = grab(r"CMC Crypto Fear & Greed\s*\n\s*(\d+)") or "—"
    fng_lbl = grab(r"CMC Crypto Fear & Greed\s*\n\s*\d+\s*\n\s*([^\n]+)") or ""
    updated_et = grab(r"Prices updated\s+([^\n]+?)(?:Treasury filing|$)") or ""
    filing_date = grab(r"Treasury filing\s+([A-Za-z]+\s+\d+)") or ""
    eth_sensitivity = grab(r"(1%\s*ETH move[^\n]+)") or ""

    # Compute higher-precision mNAV from Stock / Value_per_share if available
    if stock_price and value_per_share and value_per_share > 0:
        mnav_precise = round(stock_price / value_per_share, 4)
        if mnav is None:
            mnav = round(mnav_precise, 3)
        else:
            # Prefer precise 3-decimal value when consistent with displayed 2-decimal mNAV
            if abs(mnav_precise - mnav) <= 0.015:
                mnav = round(mnav_precise, 3)
        if not discount_pct:
            discount_pct = f"{(mnav_precise - 1.0) * 100:+.1f}%"

    return {
        "mnav": mnav,
        "discount_pct": discount_pct or "—",
        "value_per_share": value_per_share,
        "stock_price": stock_price,
        "eth_price": eth_price,
        "btc_price": btc_price,
        "company_val": company_val,
        "eth_btc_val": eth_btc_val,
        "stock_val": stock_val,
        "ev_crypto": ev_crypto,
        "eth_held": eth_held,
        "staked": staked,
        "staking_yr": staking_yr,
        "yield_per_share": yield_per_share,
        "eth_per_share": eth_per_share,
        "cash": cash,
        "other_holdings": other_holdings,
        "shares": shares,
        "fng": f"{fng_val} ({fng_lbl})".strip(),
        "updated_et": updated_et,
        "filing_date": filing_date,
        "eth_sensitivity": eth_sensitivity,
    }


def scrape_tracker() -> tuple[dict, list[dict]]:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})

        print("[1/2] Fetching https://www.bmnrmnavtracker.com/desk ...")
        page.goto("https://www.bmnrmnavtracker.com/desk", wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(1200)
        desk_text = page.locator("body").inner_text()
        metrics = parse_desk_text(desk_text)

        print("[2/2] Fetching https://www.bmnrmnavtracker.com/dat-board ...")
        dat_rows = []
        try:
            page.goto("https://www.bmnrmnavtracker.com/dat-board", wait_until="networkidle", timeout=45000)
            page.wait_for_timeout(1000)
            dat_rows = page.evaluate(r"""
            () => {
              const tbls = Array.from(document.querySelectorAll('table'));
              const tbl = tbls[tbls.length - 1];
              if (!tbl) return [];
              return Array.from(tbl.querySelectorAll('tbody tr')).map(tr => {
                const cells = Array.from(tr.querySelectorAll('td')).map(td => td.innerText.replace(/\n+/g, ' ').trim());
                return {
                  company: cells[0] || '',
                  ticker: cells[1] || '',
                  asset: cells[2] || '',
                  held: cells[3] || '',
                  crypto_val: cells[4] || '',
                  mcap: cells[5] || '',
                  mnav: cells[6] || '',
                  per_sh: cells[7] || '',
                  updated: cells[8] || ''
                };
              });
            }
            """)
        except Exception as e:
            print(f"WARN: dat-board scrape skipped: {e}")

        browser.close()
    return metrics, dat_rows


def load_history() -> list[dict]:
    if not os.path.exists(HIST_FILE):
        return []
    out = []
    with open(HIST_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    return out[-500:]


def build_trend_svg(history: list[dict]) -> str:
    W, H = 960, 220
    pad_l, pad_r, pad_t, pad_b = 54, 24, 20, 38
    plot_w, plot_h = W - pad_l - pad_r, H - pad_t - pad_b
    pts = [h for h in history[-96:] if h.get("mnav") is not None]
    if len(pts) < 2:
        return '<div style="padding:32px;text-align:center;color:#64748b;font-size:13px;">正在积累实时 mNAV 监控曲线（至少 2 次巡检后自动绘出折线图）...</div>'

    vals = [float(p["mnav"]) for p in pts]
    v_min = min(min(vals) - 0.03, 0.72)
    v_max = max(max(vals) + 0.03, 1.02)

    def xp(i): return pad_l + (i / (len(pts) - 1)) * plot_w
    def yp(v): return pad_t + plot_h * (1.0 - (v - v_min) / max(0.01, (v_max - v_min)))

    svg = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" xmlns="http://www.w3.org/2000/svg">']
    for frac in [0.0, 0.25, 0.5, 0.75, 1.0]:
        v = v_min + frac * (v_max - v_min)
        yy = yp(v)
        svg.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{W-pad_r}" y2="{yy:.1f}" stroke="#e9eef5" stroke-width="1"/>')
        svg.append(f'<text x="{pad_l-8}" y="{yy+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="Consolas,monospace">{v:.2f}x</text>')

    # Par 1.00x reference line
    if v_min <= 1.0 <= v_max:
        y1 = yp(1.0)
        svg.append(f'<line x1="{pad_l}" y1="{y1:.1f}" x2="{W-pad_r}" y2="{y1:.1f}" stroke="#e11d48" stroke-width="1.3" stroke-dasharray="5,4"/>')
        svg.append(f'<text x="{W-pad_r-4}" y="{y1-5:.1f}" text-anchor="end" font-size="10.5" font-weight="700" fill="#e11d48" font-family="Consolas,monospace">1.00x NAV 平价线</text>')

    coords = " ".join(f"{xp(i):.1f},{yp(vals[i]):.1f}" for i in range(len(pts)))
    svg.append(f'<polyline fill="none" stroke="#0d9488" stroke-width="2.5" stroke-linejoin="round" points="{coords}"/>')
    # Latest dot
    svg.append(f'<circle cx="{xp(len(pts)-1):.1f}" cy="{yp(vals[-1]):.1f}" r="4.5" fill="#0d9488" stroke="#fff" stroke-width="2"/>')
    # X labels (start, mid, end)
    for idx in sorted(set([0, len(pts)//2, len(pts)-1])):
        lbl = pts[idx].get("ts_bjt", "")[5:16]
        svg.append(f'<text x="{xp(idx):.1f}" y="{H-10}" text-anchor="middle" font-size="10.5" fill="#64748b" font-family="Consolas,monospace">{lbl}</text>')
    svg.append("</svg>")
    return "\n".join(svg)


def render_mnav_page(metrics: dict, dat_rows: list[dict], history: list[dict], ts_bjt: str):
    mnav = metrics.get("mnav") or 0.0
    pin_pct = max(6.0, min(94.0, (mnav - 0.60) / (1.15 - 0.60) * 100.0))
    trend_svg = build_trend_svg(history)

    dat_html = []
    for r in dat_rows:
        hl = ' style="background:#f0fdfa;font-weight:700;"' if "BMNR" in r.get("ticker", "") or "BitMine" in r.get("company", "") else ""
        dat_html.append(
            f"<tr{hl}><td>{escape(r['company'])}</td><td>{escape(r['ticker'])}</td><td>{escape(r['asset'])}</td>"
            f"<td class='num'>{escape(r['held'])}</td><td class='num'>{escape(r['crypto_val'])}</td>"
            f"<td class='num'>{escape(r['mcap'])}</td><td class='num' style='color:#0f766e;font-weight:800'>{escape(r['mnav'])}</td>"
            f"<td class='num'>{escape(r['per_sh'])}</td><td>{escape(r['updated'])}</td></tr>"
        )
    dat_table = "\n".join(dat_html)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>BMNR 实时 mNAV 监控看板（参考 bmnrmnavtracker.com）</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: #f2f5f9; color: #0f172a;
    font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", -apple-system, sans-serif;
    padding: 18px 16px 32px;
  }}
  .wrap {{ max-width: 1080px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 18px 20px; box-shadow: 0 2px 8px rgba(15,23,42,0.03); }}
  .top-row {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }}
  .pill {{ display: inline-block; font-size: 11.5px; font-weight: 700; padding: 3px 10px; border-radius: 999px; }}
  .p-dark {{ background: #0f172a; color: #fff; }}
  .p-teal {{ background: #ccfbf1; color: #0f766e; }}
  .nav-btn {{ background: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; padding: 5px 12px; border-radius: 999px; text-decoration: none; }}
  h1 {{ font-size: 22px; font-weight: 800; margin-top: 8px; }}
  .sub {{ font-size: 12.5px; color: #64748b; margin-top: 4px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .hero-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-top: 14px; }}
  .kpi {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 13px 15px; }}
  .kpi.primary {{ background: linear-gradient(135deg, #0d1629, #172542); color: #fff; border: none; }}
  .kpi .lbl {{ font-size: 11.5px; color: #64748b; font-weight: 700; }}
  .kpi.primary .lbl {{ color: #94a3b8; }}
  .kpi .val {{ font-size: 26px; font-weight: 800; font-family: Consolas,monospace; margin-top: 4px; }}
  .kpi .meta {{ font-size: 11.5px; color: #475569; margin-top: 3px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .kpi.primary .meta {{ color: #cbd5e1; }}
  .gauge {{ position: relative; height: 26px; background: linear-gradient(90deg, #dcfce7 0%, #fef9c3 65%, #fee2e2 100%); border-radius: 9px; border: 1px solid #cbd5e1; margin-top: 14px; }}
  .kv-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px 16px; margin-top: 12px; font-size: 12.5px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .kv {{ display: flex; justify-content: space-between; border-bottom: 1px dashed #e2e8f0; padding: 5px 0; }}
  .kv span:first-child {{ color: #64748b; }} .kv span:last-child {{ font-weight: 800; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 10px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  th {{ background: #f8fafc; color: #475569; padding: 8px 8px; text-align: left; border-bottom: 1px solid #cbd5e1; }}
  td {{ padding: 8px 8px; border-bottom: 1px solid #eef2f6; }}
  th.num, td.num {{ text-align: right; }}
  .tbl-scroll {{ overflow-x: auto; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <div class="top-row">
      <div>
        <span class="pill p-dark">📡 BMNR 实时 mNAV 监控</span>
        <span class="pill p-teal">参考 bmnrmnavtracker.com · 每15分钟云端巡检</span>
      </div>
      <div style="display:flex;gap:8px;">
        <a class="nav-btn" href="./index.html">📊 返回期权全生态总看板</a>
        <a class="nav-btn" href="./latest.png" target="_blank">⬇ 最新期权长图</a>
      </div>
    </div>
    <h1>BMNR (BitMine) 实时 mNAV 折溢价与 ETH 国库监控</h1>
    <div class="sub">巡检时间：{escape(ts_bjt)} ｜ 源站报价：{escape(metrics.get('updated_et','—'))} ｜ 国库公告：{escape(metrics.get('filing_date','—'))}</div>

    <div class="hero-grid">
      <div class="kpi primary">
        <div class="lbl">实时 mNAV</div>
        <div class="val" style="color:#34d399">{mnav:.3f}×</div>
        <div class="meta">较 NAV 折溢价 {escape(metrics['discount_pct'])} · EV/Crypto {escape(metrics['ev_crypto'])}</div>
      </div>
      <div class="kpi">
        <div class="lbl">BMNR 股价 / 每股 NAV</div>
        <div class="val">${metrics.get('stock_price') or 0:.2f}</div>
        <div class="meta">NAV/股 ${metrics.get('value_per_share') or 0:.2f} · 市值 {escape(metrics['stock_val'])}</div>
      </div>
      <div class="kpi">
        <div class="lbl">ETH / BTC 现货</div>
        <div class="val" style="color:#0f766e">${metrics.get('eth_price') or 0:,.0f}</div>
        <div class="meta">BTC ${metrics.get('btc_price') or 0:,.0f} · 恐慌指数 {escape(metrics['fng'])}</div>
      </div>
      <div class="kpi">
        <div class="lbl">ETH 国库与质押收益</div>
        <div class="val" style="font-size:21px">{escape(metrics['eth_held'])}</div>
        <div class="meta">质押 {escape(metrics['staked'])} · 年化 {escape(metrics['staking_yr'])}</div>
      </div>
    </div>

    <div class="gauge">
      <div style="position:absolute;left:{pin_pct:.1f}%;top:3px;transform:translateX(-50%);background:#0f172a;color:#fff;font-size:11px;font-weight:800;padding:1.5px 8px;border-radius:5px;font-family:Consolas,monospace;">当前 {mnav:.3f}× ({escape(metrics['discount_pct'])})</div>
      <div style="position:absolute;right:10px;top:4px;font-size:10.5px;font-weight:800;color:#991b1b;font-family:Consolas,monospace;">1.00× 平价</div>
    </div>

    <div class="kv-grid">
      <div class="kv"><span>总公司价值 (NAV)</span><span>{escape(metrics['company_val'])}</span></div>
      <div class="kv"><span>ETH + BTC 价值</span><span>{escape(metrics['eth_btc_val'])}</span></div>
      <div class="kv"><span>总股本 (Shares)</span><span>{escape(metrics['shares'])}</span></div>
      <div class="kv"><span>每股含 ETH</span><span>{escape(metrics['eth_per_share'])} ETH</span></div>
      <div class="kv"><span>现金 (Cash)</span><span>{escape(metrics['cash'])}</span></div>
      <div class="kv"><span>其他资产 (Moonshots)</span><span>{escape(metrics['other_holdings'])}</span></div>
      <div class="kv"><span>每股年化质押收益</span><span>{escape(metrics['yield_per_share'])}</span></div>
      <div class="kv"><span>ETH 弹性</span><span>{escape(metrics['eth_sensitivity'] or '1% ETH ≈ $93M')}</span></div>
    </div>
  </div>

  <div class="card">
    <h2 style="font-size:16px;font-weight:800;">实时记录的 mNAV 走势曲线（最近 {len(history[-96:])} 次巡检）</h2>
    <div style="margin-top:8px;">{trend_svg}</div>
  </div>

  <div class="card">
    <h2 style="font-size:16px;font-weight:800;">DAT 财库同行 mNAV 横向对比（bmnrmnavtracker /dat-board）</h2>
    <div class="tbl-scroll">
      <table>
        <thead><tr><th>公司</th><th>代码</th><th>资产</th><th class="num">持仓量</th><th class="num">币值</th><th class="num">市值</th><th class="num">mNAV</th><th class="num">每股含币</th><th>更新时间</th></tr></thead>
        <tbody>{dat_table}</tbody>
      </table>
    </div>
  </div>
</div>
</body>
</html>
"""
    with open(MNAV_HTML, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Updated real-time mNAV page -> {MNAV_HTML}")


def main():
    now_bjt = datetime.now(BJT)
    ts_bjt = now_bjt.strftime("%Y-%m-%d %H:%M BJT")
    now_epoch = int(now_bjt.timestamp())

    # Alert thresholds configurable via GitHub Repository Variables
    low_alert = float(os.environ.get("MNAV_LOW_ALERT", "0.78") or "0.78")
    high_alert = float(os.environ.get("MNAV_HIGH_ALERT", "1.00") or "1.00")
    step_alert = float(os.environ.get("MNAV_STEP_ALERT", "0.02") or "0.02")
    heartbeat_hours = float(os.environ.get("HEARTBEAT_HOURS", "4") or "4")
    force_notify = os.environ.get("FORCE_NOTIFY", "0") == "1"
    pages_url = os.environ.get("PAGES_URL", "").strip()

    metrics, dat_rows = scrape_tracker()
    mnav = metrics.get("mnav")
    print(f"Live mNAV={mnav} ({metrics.get('discount_pct')}), BMNR=${metrics.get('stock_price')}, ETH=${metrics.get('eth_price')}, NAV/sh=${metrics.get('value_per_share')}")

    # Load previous state
    prev = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:
            prev = {}

    # Append to history
    history = load_history()
    if mnav is not None:
        rec = {
            "ts_bjt": ts_bjt,
            "epoch": now_epoch,
            "mnav": mnav,
            "stock_price": metrics.get("stock_price"),
            "eth_price": metrics.get("eth_price"),
            "value_per_share": metrics.get("value_per_share"),
            "discount_pct": metrics.get("discount_pct"),
        }
        history.append(rec)
        history = history[-500:]
        with open(HIST_FILE, "w", encoding="utf-8") as f:
            for h in history:
                f.write(json.dumps(h, ensure_ascii=False) + "\n")

    render_mnav_page(metrics, dat_rows, history, ts_bjt)

    # Evaluate alert triggers
    reasons = []
    last_alert_mnav = prev.get("last_alert_mnav")
    last_alert_epoch = prev.get("last_alert_epoch", 0)
    prev_eth_held = prev.get("eth_held")
    prev_shares = prev.get("shares")

    if force_notify:
        reasons.append("手动触发立即巡检")
    if mnav is not None:
        if mnav <= low_alert and (last_alert_mnav is None or last_alert_mnav > low_alert or abs(mnav - last_alert_mnav) >= step_alert):
            reasons.append(f"🔴 深度折价跌破 {low_alert:.2f}× 阈值！")
        if mnav >= high_alert and (last_alert_mnav is None or last_alert_mnav < high_alert or abs(mnav - last_alert_mnav) >= step_alert):
            reasons.append(f"🟢 突破 {high_alert:.2f}× NAV 平价/溢价线！")
        if last_alert_mnav is not None and abs(mnav - last_alert_mnav) >= step_alert:
            direction = "拉升" if mnav > last_alert_mnav else "回落"
            reasons.append(f"⚡ mNAV {direction} {mnav - last_alert_mnav:+.3f}×（上次播报 {last_alert_mnav:.3f}×）")
    if prev_eth_held and metrics.get("eth_held") and metrics["eth_held"] != prev_eth_held:
        reasons.append(f"🏦 BitMine ETH 国库更新：{prev_eth_held} → {metrics['eth_held']}")
    if prev_shares and metrics.get("shares") and metrics["shares"] != prev_shares:
        reasons.append(f"📄 BMNR 总股本变动：{prev_shares} → {metrics['shares']}")
    if not reasons and heartbeat_hours > 0 and (now_epoch - last_alert_epoch) >= heartbeat_hours * 3600:
        reasons.append(f"⏱ 定时播报（每 {heartbeat_hours:g} 小时）")

    should_notify = len(reasons) > 0
    if should_notify and mnav is not None:
        header = " | ".join(reasons)
        msg_lines = [
            f"<b>📡 BMNR 实时 mNAV 监控提醒</b>",
            f"<i>{escape(header)}</i>",
            "",
            f"• <b>mNAV</b>: <b>{mnav:.3f}×</b>（折溢价 <b>{escape(metrics['discount_pct'])}</b> · EV/Crypto {escape(metrics['ev_crypto'])}）",
            f"• <b>BMNR</b>: ${metrics.get('stock_price') or 0:.2f} ｜ <b>NAV/股</b>: ${metrics.get('value_per_share') or 0:.2f}",
            f"• <b>ETH</b>: ${metrics.get('eth_price') or 0:,.0f} ｜ <b>BTC</b>: ${metrics.get('btc_price') or 0:,.0f}",
            f"• <b>国库</b>: {escape(metrics['eth_held'])}（质押 {escape(metrics['staked'])}，年化 {escape(metrics['staking_yr'])}）",
            f"• <b>情绪</b>: 恐慌贪婪指数 {escape(metrics['fng'])}",
            f"• <b>时间</b>: {ts_bjt}",
        ]
        if pages_url:
            msg_lines.append(f"🌐 <a href=\"{pages_url.rstrip('/')}/mnav.html\">实时 mNAV 看板</a> ｜ <a href=\"{pages_url}\">期权全生态总看板</a>")
        sent = send_text("\n".join(msg_lines))
        if sent:
            prev["last_alert_mnav"] = mnav
            prev["last_alert_epoch"] = now_epoch
    else:
        print(f"No alert triggered (mNAV={mnav}, last_alert={last_alert_mnav}, thresholds={low_alert}..{high_alert}, step={step_alert}).")

    # Save updated state
    prev.update({
        "last_check_bjt": ts_bjt,
        "last_check_epoch": now_epoch,
        "mnav": mnav,
        "eth_held": metrics.get("eth_held"),
        "shares": metrics.get("shares"),
        "metrics": metrics,
    })
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(prev, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
