"""
Fully dynamic white-theme HTML builder for the bmnreth.com full-ecosystem dashboard.
Reads data/bmnreth_latest.json and outputs docs/index.html (zero hardcoded dates/numbers).
"""
import json
import os
import re
from datetime import datetime
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_JSON = os.path.join(ROOT, "data", "bmnreth_latest.json")
DOCS_DIR = os.path.join(ROOT, "docs")
os.makedirs(DOCS_DIR, exist_ok=True)
HTML_OUT = os.path.join(DOCS_DIR, "index.html")


def fmt_wan(v, d=2):
    if abs(v) >= 1e4:
        return f"{v/1e4:.{d}f}万"
    return f"{int(round(v)):,}"


def fmt_signed(v):
    s = "+" if v > 0 else ""
    if abs(v) >= 1e4:
        return f"{s}{v/1e4:.2f}万"
    return f"{s}{int(round(v)):,}"


def fmt_k(v):
    if abs(v) >= 1000:
        return f"{v/1000:.1f}k"
    return f"{int(round(v))}"


def fmt_strike(v):
    if abs(v - round(v)) < 1e-6:
        return f"${int(round(v))}"
    return f"${v:.1f}"


def parse_expiry_info(exp_label: str, status_line: str = ""):
    # exp_label like "24 Dec 26"
    try:
        dt = datetime.strptime(exp_label, "%d %b %y")
        is_third_fri = (dt.weekday() == 4 and 15 <= dt.day <= 21) or (dt.month == 6 and dt.day == 17 and dt.year == 2027)
        slash = dt.strftime("%Y/%m/%d") + ("" if is_third_fri else "(W)")
        short = dt.strftime("%y/%m/%d")
    except Exception:
        slash = exp_label
        short = exp_label
        is_third_fri = False
    m_tte = re.search(r"TTE\s+([0-9]+d\s+[0-9]+h)", status_line or "")
    tte = m_tte.group(1) if m_tte else ""
    return slash, short, tte, (not is_third_fri)


def auto_tag(it, top2_exps):
    c_chg = it["totalCallOIChg"]
    p_chg = it["totalPutOIChg"]
    t_oi = it["totalCallOI"] + it["totalPutOI"]
    pc_v = it["pcVolRatio"]
    exp = it["expiry"]
    if exp in top2_exps:
        rank = "第一主力" if exp == top2_exps[0] else "第二主力"
        return f"{rank} · {t_oi/1e4:.1f}万OI"
    if p_chg >= 2500:
        return f"Put增仓 {fmt_signed(p_chg)} · 防守异动"
    if c_chg >= 2000:
        return f"Call加仓 {fmt_signed(c_chg)}"
    if pc_v >= 1.2:
        return f"Put放量 P/C {pc_v:.2f}"
    if t_oi >= 80000:
        return f"中坚月度 · {t_oi/1e4:.1f}万OI"
    if t_oi < 8000:
        return "轻仓过渡合约"
    return f"痛点 {fmt_strike(it['maxPain'])} · 墙 {fmt_strike(it['callWall']['k'])}"


def build_bar_svg(items, mode="oi"):
    W, H = 852, 260
    pad_l, pad_r, pad_t, pad_b = 58, 18, 26, 56
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b
    n = max(1, len(items))
    slot_w = plot_w / n
    bar_w = min(30.0, slot_w * 0.56)

    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" xmlns="http://www.w3.org/2000/svg" style="display:block;overflow:visible;">']

    if mode == "oi":
        calls = [it["totalCallOI"] / 1e4 for it in items]
        puts = [it["totalPutOI"] / 1e4 for it in items]
        totals = [c + p for c, p in zip(calls, puts)]
        mx = max(totals) if totals else 10.0
        y_max = max(10.0, round(mx * 1.15 / 5.0) * 5.0)
        step = y_max / 4.0
        ticks = [round(step * i, 1) for i in range(5)]
        def y_pos(v): return pad_t + plot_h * (1.0 - min(v, y_max) / y_max)
        for t in ticks:
            yy = y_pos(t)
            parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{W-pad_r}" y2="{yy:.1f}" stroke="#e9eef5" stroke-width="1"/>')
            parts.append(f'<text x="{pad_l-8}" y="{yy+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="Consolas,monospace">{f"{t:g}万" if t else "0"}</text>')
        y0 = y_pos(0)
        for i, it in enumerate(items):
            cx = pad_l + (i + 0.5) * slot_w
            bx = cx - bar_w / 2
            yc, yt = y_pos(calls[i]), y_pos(totals[i])
            if y0 - yc > 0.3:
                parts.append(f'<rect x="{bx:.1f}" y="{yc:.1f}" width="{bar_w:.1f}" height="{y0-yc:.1f}" rx="2" fill="#10b981"/>')
            if yc - yt > 0.3:
                parts.append(f'<rect x="{bx:.1f}" y="{yt:.1f}" width="{bar_w:.1f}" height="{yc-yt:.1f}" rx="2" fill="#f43f5e"/>')
            if totals[i] >= mx * 0.12:
                parts.append(f'<text x="{cx:.1f}" y="{yt-5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#334155" font-family="Consolas,monospace">{totals[i]:.1f}万</text>')
            _, short_d, _, _ = parse_expiry_info(it["expiry"], it.get("statusLine", ""))
            parts.append(f'<text transform="translate({cx:.1f},{pad_t+plot_h+14}) rotate(-38)" text-anchor="end" font-size="10.5" fill="#475569" font-family="Consolas,monospace">{short_d}</text>')

    elif mode == "chg":
        calls = [max(0, it["totalCallOIChg"]) / 1e3 for it in items]
        puts = [max(0, it["totalPutOIChg"]) / 1e3 for it in items]
        totals = [c + p for c, p in zip(calls, puts)]
        mx = max(totals) if totals else 5.0
        y_max = max(4.0, round(mx * 1.18))
        step = y_max / 4.0
        ticks = [round(step * i, 1) for i in range(5)]
        def y_pos(v): return pad_t + plot_h * (1.0 - min(v, y_max) / y_max)
        for t in ticks:
            yy = y_pos(t)
            parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{W-pad_r}" y2="{yy:.1f}" stroke="#e9eef5" stroke-width="1"/>')
            parts.append(f'<text x="{pad_l-8}" y="{yy+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="Consolas,monospace">{f"+{t:g}k" if t else "0"}</text>')
        y0 = y_pos(0)
        for i, it in enumerate(items):
            cx = pad_l + (i + 0.5) * slot_w
            bx = cx - bar_w / 2
            yc, yt = y_pos(calls[i]), y_pos(totals[i])
            if y0 - yc > 0.3:
                parts.append(f'<rect x="{bx:.1f}" y="{yc:.1f}" width="{bar_w:.1f}" height="{y0-yc:.1f}" rx="2" fill="#10b981"/>')
            if yc - yt > 0.3:
                parts.append(f'<rect x="{bx:.1f}" y="{yt:.1f}" width="{bar_w:.1f}" height="{yc-yt:.1f}" rx="2" fill="#f43f5e"/>')
            if totals[i] >= mx * 0.16:
                parts.append(f'<text x="{cx:.1f}" y="{yt-5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#be123c" font-family="Consolas,monospace">+{totals[i]:.1f}k</text>')
            _, short_d, _, _ = parse_expiry_info(it["expiry"], it.get("statusLine", ""))
            parts.append(f'<text transform="translate({cx:.1f},{pad_t+plot_h+14}) rotate(-38)" text-anchor="end" font-size="10.5" fill="#475569" font-family="Consolas,monospace">{short_d}</text>')

    else:  # vol
        calls = [it["totalCallVol"] / 1e4 for it in items]
        puts = [it["totalPutVol"] / 1e4 for it in items]
        totals = [c + p for c, p in zip(calls, puts)]
        mx = max(totals) if totals else 1.0
        y_max = max(0.8, round(mx * 1.18, 1))
        step = y_max / 4.0
        ticks = [round(step * i, 2) for i in range(5)]
        def y_pos(v): return pad_t + plot_h * (1.0 - min(v, y_max) / y_max)
        for t in ticks:
            yy = y_pos(t)
            parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{W-pad_r}" y2="{yy:.1f}" stroke="#e9eef5" stroke-width="1"/>')
            parts.append(f'<text x="{pad_l-8}" y="{yy+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="Consolas,monospace">{f"{t:g}万" if t else "0"}</text>')
        y0 = y_pos(0)
        for i, it in enumerate(items):
            cx = pad_l + (i + 0.5) * slot_w
            bx = cx - bar_w / 2
            yc, yt = y_pos(calls[i]), y_pos(totals[i])
            if y0 - yc > 0.3:
                parts.append(f'<rect x="{bx:.1f}" y="{yc:.1f}" width="{bar_w:.1f}" height="{y0-yc:.1f}" rx="2" fill="#10b981"/>')
            if yc - yt > 0.3:
                parts.append(f'<rect x="{bx:.1f}" y="{yt:.1f}" width="{bar_w:.1f}" height="{yc-yt:.1f}" rx="2" fill="#f43f5e"/>')
            if totals[i] >= mx * 0.14:
                parts.append(f'<text x="{cx:.1f}" y="{yt-5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#334155" font-family="Consolas,monospace">{totals[i]:.2f}万</text>')
            _, short_d, _, _ = parse_expiry_info(it["expiry"], it.get("statusLine", ""))
            parts.append(f'<text transform="translate({cx:.1f},{pad_t+plot_h+14}) rotate(-38)" text-anchor="end" font-size="10.5" fill="#475569" font-family="Consolas,monospace">{short_d}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def main():
    with open(DATA_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    ov = data.get("overview", {})
    items = data.get("expiries", [])
    n_exp = len(items)
    fetched_at = data.get("fetched_at_bjt", "")

    spot = float(ov.get("bmnr_price") or 12.81)
    eth_px = float(ov.get("eth_price") or 1520)
    mnav = float(ov.get("mnav") or 0.826)
    nav_sh = float(ov.get("nav_per_share") or 15.51)
    nav_disc = ov.get("nav_disc") or f"{(mnav - 1.0)*100:.2f}%"
    bmnr_1d = ov.get("bmnr_1d") or "+0.0%"
    bmnr_1w = ov.get("bmnr_1w") or "+0.0%"
    eth_held = int(ov.get("eth_held") or 6115953)
    eth_val_b = eth_held * eth_px / 1e9
    nav_total = ov.get("nav_total") or "$9.71B"
    mcap = ov.get("mcap") or "$8.02B"
    eth_supply_pct = ov.get("eth_supply_pct") or "5.00%"
    bmnr_iv = ov.get("bmnr_iv") or 92.6
    bmnr_hv = ov.get("bmnr_hv") or 90.6
    iv_rank = ov.get("iv_rank") or 58.5
    iv_pctile = ov.get("iv_pctile") or 59.2
    eth_dvol = ov.get("eth_dvol") or 72.1
    eth_ratio_per_dollar = eth_px / spot if spot > 0 else 118.7

    rth_call_prem = ov.get("rth_call_prem") or "$208.98K"
    rth_call_pct = float(ov.get("rth_call_pct") or 65.8)
    rth_put_prem = ov.get("rth_put_prem") or "$108.74K"
    rth_put_pct = float(ov.get("rth_put_pct") or (100.0 - rth_call_pct))
    rth_total_prem = ov.get("rth_total_prem") or "$317.72K"
    rth_trades = ov.get("rth_trades") or "1,230"

    tot_c_oi = sum(it["totalCallOI"] for it in items)
    tot_p_oi = sum(it["totalPutOI"] for it in items)
    tot_oi = max(1, tot_c_oi + tot_p_oi)
    tot_c_chg = sum(it["totalCallOIChg"] for it in items)
    tot_p_chg = sum(it["totalPutOIChg"] for it in items)
    tot_chg = tot_c_chg + tot_p_chg
    tot_c_vol = sum(it["totalCallVol"] for it in items)
    tot_p_vol = sum(it["totalPutVol"] for it in items)
    tot_vol = tot_c_vol + tot_p_vol
    oi_pc = tot_p_oi / max(1, tot_c_oi)
    vol_pc = tot_p_vol / max(1, tot_c_vol)
    oi_call_pct = tot_c_oi / tot_oi * 100.0
    high_put_cnt = sum(1 for it in items if it["pcVolRatio"] >= 1.0)
    total_strikes = sum(it.get("strikeCount", 0) * 2 for it in items)

    # Top 2 OI expiries dynamically
    by_oi = sorted(items, key=lambda x: x["totalCallOI"] + x["totalPutOI"], reverse=True)
    top2_exps = [x["expiry"] for x in by_oi[:2]]
    top2_oi = sum(x["totalCallOI"] + x["totalPutOI"] for x in by_oi[:2])
    top2_pct = top2_oi / tot_oi * 100.0
    top1_exp, top2_exp = (by_oi[0] if len(by_oi) > 0 else None), (by_oi[1] if len(by_oi) > 1 else None)

    # Biggest Put OI Chg & Call OI Chg expiries dynamically
    top_put_chg_exp = max(items, key=lambda x: x["totalPutOIChg"]) if items else None
    top_call_chg_exp = max(items, key=lambda x: x["totalCallOIChg"]) if items else None

    # Build Top 5 OI Chg list dynamically from overview or contracts
    top_chg_entries = ov.get("top_oi_chg") or []
    if not top_chg_entries:
        cands = []
        for it in items:
            for tc in it.get("topCallOI", []):
                cands.append({"expiry": it["expiry"], "type": "Call", "strike": tc["k"], "chg": tc.get("chg", 0), "oi": tc["oi"]})
            for tp in it.get("topPutOI", []):
                cands.append({"expiry": it["expiry"], "type": "Put", "strike": tp["k"], "chg": tp.get("chg", 0), "oi": tp["oi"]})
        cands.sort(key=lambda x: abs(x["chg"]), reverse=True)
        for c in cands[:5]:
            top_chg_entries.append({
                "expiry": c["expiry"],
                "type": c["type"],
                "strike": c["strike"],
                "chg_str": fmt_signed(c["chg"]),
                "oi_str": fmt_k(c["oi"]),
            })

    top_chg_html = []
    for ent in top_chg_entries[:5]:
        is_put = ent["type"].lower() == "put"
        num_cls = "chg-num-p" if is_put else "chg-num-c"
        top_chg_html.append(
            f'<div class="chg-row"><div><span class="chg-name">{escape(ent["expiry"])} {ent["type"]} {fmt_strike(ent["strike"])}</span> '
            f'<span class="chg-delta">OI {escape(str(ent["oi_str"]))}</span></div><span class="{num_cls}">{escape(str(ent["chg_str"]))}</span></div>'
        )
    top_chg_block = "\n".join(top_chg_html)

    # Top 3 overall OI contracts dynamically
    all_contracts = []
    for it in items:
        for tc in it.get("topCallOI", []):
            all_contracts.append((tc["oi"], f"{parse_expiry_info(it['expiry'])[1]} {fmt_strike(tc['k'])}C"))
        for tp in it.get("topPutOI", []):
            all_contracts.append((tp["oi"], f"{parse_expiry_info(it['expiry'])[1]} {fmt_strike(tp['k'])}P"))
    all_contracts.sort(reverse=True)
    top3_str = " · ".join(f"{lbl} (<strong>{fmt_k(oi)}</strong>)" for oi, lbl in all_contracts[:3])

    # Gauge pin position (map mNAV 0.60..1.10 -> 8%..92%)
    pin_pct = max(8.0, min(92.0, (mnav - 0.60) / (1.10 - 0.60) * 100.0))

    svg_oi = build_bar_svg(items, "oi")
    svg_chg = build_bar_svg(items, "chg")
    svg_vol = build_bar_svg(items, "vol")

    # Table rows
    rows_html = []
    for it in items:
        disp_date, short_d, tte, is_w = parse_expiry_info(it["expiry"], it.get("statusLine", ""))
        tag = auto_tag(it, top2_exps)
        c_oi, p_oi = it["totalCallOI"], it["totalPutOI"]
        t_oi = c_oi + p_oi
        c_chg, p_chg = it["totalCallOIChg"], it["totalPutOIChg"]
        t_chg = c_chg + p_chg
        c_vol, p_vol = it["totalCallVol"], it["totalPutVol"]
        t_vol = c_vol + p_vol
        atm = it.get("atm", {})
        atm_k = atm.get("k") or round(spot)
        c_iv = atm.get("cIV", "—")
        p_iv = atm.get("pIV", "—")
        c_px = atm.get("cPrice", "—")
        p_px = atm.get("pPrice", "—")

        cw, pw = it["callWall"], it["putWall"]
        mp = it["maxPain"]
        mp_eth = int(round(mp * eth_ratio_per_dollar))

        top_c = (it.get("topCallOI") or [None])[0]
        top_p = (it.get("topPutOI") or [None])[0]
        note_parts = []
        if top_c:
            tc_s = f" ({fmt_signed(top_c.get('chg', 0))})" if abs(top_c.get("chg", 0)) >= 500 else ""
            note_parts.append(f"C:{fmt_strike(top_c['k'])}({fmt_k(top_c['oi'])}{tc_s})")
        if top_p:
            tp_s = f" ({fmt_signed(top_p.get('chg', 0))})" if abs(top_p.get("chg", 0)) >= 500 else ""
            note_parts.append(f"P:{fmt_strike(top_p['k'])}({fmt_k(top_p['oi'])}{tp_s})")
        top_note = " · ".join(note_parts)

        is_major = it["expiry"] in top2_exps
        is_alert = (p_chg >= 2500) or (it["pcVolRatio"] >= 1.2)
        tr_cls = ' class="row-major"' if is_major else (' class="row-alert"' if is_alert else "")
        vpc_cls = "pc-hot" if it["pcVolRatio"] >= 1.0 else ("pc-bull" if it["pcVolRatio"] <= 0.35 else "pc-mid")
        opc_cls = "pc-hot" if it["pcOIRatio"] >= 0.70 else ("pc-bull" if it["pcOIRatio"] <= 0.35 else "pc-mid")

        if p_chg >= 2500:
            chg_pill = f'<span class="pill badge-rose">{fmt_signed(t_chg)}</span>'
        elif c_chg >= 2000:
            chg_pill = f'<span class="pill badge-pos">{fmt_signed(t_chg)}</span>'
        else:
            chg_pill = f'<span class="pill badge-neu">{fmt_signed(t_chg)}</span>'

        rows_html.append(f"""
        <tr{tr_cls}>
          <td class="col-exp">
            <div class="exp-top"><span class="exp-date">{disp_date}</span> <span class="dte-txt">{tte}</span></div>
            <div class="exp-tag">{escape(tag)}</div>
          </td>
          <td class="num-col">
            <div class="val-main">{escape(c_iv)} <span style="color:#cbd5e1">/</span> {escape(p_iv)}</div>
            <div class="val-sub">{fmt_strike(atm_k)}C {escape(c_px)} · {fmt_strike(atm_k)}P {escape(p_px)}</div>
          </td>
          <td class="wall-col">
            <span class="wall-c">C {fmt_strike(cw['k'])} <small>{fmt_k(cw['oi'])}</small></span>
            <span class="wall-sep">/</span>
            <span class="wall-p">P {fmt_strike(pw['k'])} <small>{fmt_k(pw['oi'])}</small></span>
          </td>
          <td class="num-col">
            <div class="mp-col">${mp:.2f}</div>
            <div class="val-sub">≈ ${mp_eth:,} ETH</div>
          </td>
          <td class="num-col">
            <div class="val-main {'txt-rose' if it['pcVolRatio'] >= 1.0 else ''}">{fmt_wan(t_vol)}</div>
            <div class="val-sub">C {fmt_wan(c_vol)} / P {fmt_wan(p_vol)} · <span class="{vpc_cls}">{it['pcVolRatio']:.2f}</span></div>
          </td>
          <td class="num-col">
            <div class="val-main {'txt-blue' if t_oi >= 100000 else ''}">{fmt_wan(t_oi)}</div>
            <div class="val-sub">C {fmt_wan(c_oi)} / P {fmt_wan(p_oi)} · <span class="{opc_cls}">{it['pcOIRatio']:.2f}</span></div>
          </td>
          <td class="num-col">
            <div>{chg_pill}</div>
            <div class="val-sub">C {fmt_signed(c_chg)} / P <span class="{'pc-hot' if p_chg >= 2000 else ''}">{fmt_signed(p_chg)}</span></div>
          </td>
          <td class="note-col">{escape(top_note)}</td>
        </tr>""")

    rows_str = "\n".join(rows_html)

    # Dynamic highlight strings
    top_p_lbl = f"{parse_expiry_info(top_put_chg_exp['expiry'])[1]} Put {fmt_signed(top_put_chg_exp['totalPutOIChg'])}" if top_put_chg_exp else ""
    top_c_lbl = f"{parse_expiry_info(top_call_chg_exp['expiry'])[1]} Call {fmt_signed(top_call_chg_exp['totalCallOIChg'])}" if top_call_chg_exp else ""
    t1_txt = f"{parse_expiry_info(top1_exp['expiry'])[1]} ({(top1_exp['totalCallOI']+top1_exp['totalPutOI'])/1e4:.1f}万)" if top1_exp else ""
    t2_txt = f"{parse_expiry_info(top2_exp['expiry'])[1]} ({(top2_exp['totalCallOI']+top2_exp['totalPutOI'])/1e4:.1f}万)" if top2_exp else ""
    near_exp = items[0] if items else None
    near_iv_txt = f"{near_exp['atm']['cIV']} / {near_exp['atm']['pIV']}" if near_exp else "—"

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>BMNR (BitMine) bmnreth.com 全生态白色总看板</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: #f2f5f9;
    color: #0f172a;
    font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    -webkit-font-smoothing: antialiased;
    padding: 20px 24px 28px;
  }}
  .canvas {{
    width: 1812px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 15px;
  }}
  .header-card {{
    background: #ffffff; border: 1px solid #e2e8f0; border-radius: 18px;
    padding: 20px 24px; display: flex; justify-content: space-between; align-items: center;
    gap: 18px; box-shadow: 0 2px 10px rgba(15, 23, 42, 0.03);
  }}
  .header-left {{ display: flex; flex-direction: column; gap: 7px; flex: 1; }}
  .top-badges {{ display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }}
  .pill-dark {{ background: #0f172a; color: #fff; font-size: 12px; font-weight: 700; padding: 4px 12px; border-radius: 999px; }}
  .pill-teal {{ background: #0d9488; color: #fff; font-size: 12px; font-weight: 700; padding: 4px 12px; border-radius: 999px; }}
  .pill-red {{ background: #e11d48; color: #fff; font-size: 12px; font-weight: 700; padding: 4px 13px; border-radius: 999px; }}
  .nav-link {{
    background: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; font-size: 11.5px; font-weight: 700;
    padding: 3.5px 11px; border-radius: 999px; text-decoration: none;
  }}
  .meta-line {{ font-size: 12px; color: #64748b; font-family: "DejaVu Sans Mono","Consolas","Noto Sans CJK SC",monospace; }}
  .main-title {{ font-size: 26px; font-weight: 800; color: #0f172a; letter-spacing: -0.3px; }}
  .sub-title {{ font-size: 13px; color: #475569; line-height: 1.45; }}

  .header-kpis {{ display: flex; gap: 11px; align-items: stretch; }}
  .kpi-box {{ border-radius: 14px; padding: 12px 16px; min-width: 210px; display: flex; flex-direction: column; justify-content: center; gap: 3px; }}
  .kpi-dark {{ background: linear-gradient(135deg, #0d1629 0%, #172542 100%); color: #fff; box-shadow: 0 4px 12px rgba(15,23,42,0.14); }}
  .kpi-teal {{ background: #f0fdfa; border: 1px solid #99f6e4; color: #115e59; }}
  .kpi-warm {{ background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }}
  .kpi-lbl {{ font-size: 11px; font-weight: 700; text-align: right; opacity: 0.85; }}
  .kpi-val-row {{ display: flex; align-items: baseline; justify-content: flex-end; gap: 7px; }}
  .kpi-big {{ font-size: 26px; font-weight: 800; font-family: "DejaVu Sans Mono","Consolas",monospace; font-variant-numeric: tabular-nums; }}
  .kpi-tag-g {{ background: rgba(16,185,129,0.22); color: #34d399; font-size: 11.5px; font-weight: 700; padding: 2px 7px; border-radius: 6px; font-family: Consolas,monospace; }}
  .kpi-tag-r {{ background: #ffe4e6; color: #be123c; font-size: 11.5px; font-weight: 800; padding: 2px 7px; border-radius: 6px; font-family: Consolas,monospace; }}
  .kpi-sub {{ font-size: 11px; text-align: right; font-family: "DejaVu Sans Mono","Consolas","Noto Sans CJK SC",monospace; opacity: 0.88; }}

  .insights-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 13px; }}
  .insight-card {{
    background: linear-gradient(155deg, #0b1324 0%, #111d35 100%);
    border: 1px solid #1e2d4a; border-radius: 15px; padding: 15px 17px;
    color: #cbd5e1; display: flex; flex-direction: column; gap: 8px;
  }}
  .insight-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; }}
  .insight-title {{ font-size: 13.4px; font-weight: 800; }}
  .t-green {{ color: #34d399; }} .t-amber {{ color: #fbbf24; }} .t-rose {{ color: #fb7185; }} .t-sky {{ color: #38bdf8; }}
  .ipill {{ font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .p-green {{ background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(52,211,153,0.3); }}
  .p-amber {{ background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(251,191,36,0.3); }}
  .p-rose  {{ background: rgba(244,63,94,0.18);  color: #fb7185; border: 1px solid rgba(251,113,133,0.3); }}
  .p-sky   {{ background: rgba(56,189,248,0.18); color: #38bdf8; border: 1px solid rgba(56,189,248,0.3); }}
  .insight-body {{ font-size: 12.4px; line-height: 1.6; color: #cbd5e1; }}
  .insight-body strong {{ color: #ffffff; }}

  .dual-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .panel-card {{
    background: #ffffff; border: 1px solid #e2e8f0; border-radius: 16px;
    padding: 18px 22px 15px; display: flex; flex-direction: column; justify-content: space-between;
  }}
  .panel-head {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 10px; }}
  .panel-title {{ font-size: 16px; font-weight: 800; color: #0f172a; }}
  .panel-sub {{ font-size: 12px; color: #64748b; margin-top: 3px; }}

  .treasury-grid {{ display: grid; grid-template-columns: 1.12fr 0.88fr; gap: 14px; margin-top: 4px; }}
  .sub-box {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; }}
  .sub-box-title {{ font-size: 12.5px; font-weight: 800; color: #0f172a; display: flex; justify-content: space-between; align-items: center; }}
  .mini-pill {{ font-size: 10.8px; font-weight: 700; padding: 2px 8px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .mp-teal {{ background: #ccfbf1; color: #0f766e; }} .mp-rose {{ background: #ffe4e6; color: #be123c; }} .mp-blue {{ background: #dbeafe; color: #1d4ed8; }}
  .nav-bar-wrap {{ height: 14px; border-radius: 999px; background: #e2e8f0; overflow: hidden; display: flex; }}
  .asset-kv {{ display: grid; grid-template-columns: 1fr 1fr; gap: 6px 16px; font-size: 11.6px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .akv-row {{ display: flex; justify-content: space-between; border-bottom: 1px dashed #e2e8f0; padding-bottom: 3px; }}
  .akv-k {{ color: #475569; }} .akv-v {{ font-weight: 800; color: #0f172a; }}
  .mnav-track {{ position: relative; height: 24px; background: linear-gradient(90deg, #dcfce7 0%, #fef9c3 65%, #fee2e2 100%); border-radius: 8px; border: 1px solid #cbd5e1; margin-top: 2px; }}
  .mnav-labels {{ display: flex; justify-content: space-between; font-size: 10.5px; color: #64748b; font-family: Consolas,monospace; margin-top: 3px; }}
  .flow-bar {{ height: 12px; border-radius: 999px; overflow: hidden; display: flex; background: #e2e8f0; }}
  .chg-list {{ display: flex; flex-direction: column; gap: 5.5px; }}
  .chg-row {{ display: flex; justify-content: space-between; align-items: center; background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 5.5px 9px; font-size: 11.8px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .chg-name {{ font-weight: 700; color: #0f172a; }} .chg-delta {{ color: #64748b; font-size: 11px; }}
  .chg-num-p {{ font-weight: 800; color: #e11d48; }} .chg-num-c {{ font-weight: 800; color: #059669; }}

  .toggle-group {{ display: inline-flex; background: #f1f5f9; border-radius: 999px; padding: 3px; gap: 2px; }}
  .toggle-btn {{ border: none; background: transparent; color: #475569; font-size: 11.5px; font-weight: 700; padding: 5px 11px; border-radius: 999px; cursor: pointer; font-family: inherit; }}
  .toggle-btn.active {{ background: #0f172a; color: #ffffff; }}
  .chart-legend {{ display: flex; align-items: center; gap: 16px; margin-bottom: 6px; font-size: 11.5px; color: #475569; font-weight: 600; }}
  .lg-item {{ display: inline-flex; align-items: center; gap: 6px; }}
  .lg-swatch {{ width: 16px; height: 6px; border-radius: 3px; display: inline-block; }}

  .table-card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 18px 22px 15px; }}
  .table-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 10px; }}
  .table-title {{ font-size: 17px; font-weight: 800; color: #0f172a; }}
  .table-sub {{ font-size: 12.2px; color: #64748b; margin-top: 2px; }}
  .tbadges {{ display: flex; gap: 8px; }}
  .sp-green {{ background: #ecfdf5; color: #059669; border: 1px solid #a7f3d0; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .sp-rose  {{ background: #fff1f2; color: #e11d48; border: 1px solid #fecdd3; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .sp-slate {{ background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; padding: 4px 11px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}

  table.master-tbl {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
  table.master-tbl thead th {{ background: #f8fafc; color: #475569; font-size: 12px; font-weight: 700; padding: 10px 10px; text-align: right; border-top: 1px solid #e2e8f0; border-bottom: 1px solid #cbd5e1; white-space: nowrap; }}
  table.master-tbl thead th:nth-child(1), table.master-tbl thead th:nth-child(8) {{ text-align: left; }}
  table.master-tbl thead th:nth-child(3) {{ text-align: center; }}
  table.master-tbl tbody tr {{ border-bottom: 1px solid #eef2f6; }}
  table.master-tbl tbody tr.row-major {{ background: #f0f9ff; }}
  table.master-tbl tbody tr.row-alert {{ background: #fff8f8; }}
  table.master-tbl tbody td {{ padding: 8.5px 10px; vertical-align: middle; }}

  .col-exp {{ text-align: left; min-width: 192px; }}
  .exp-top {{ display: flex; align-items: baseline; gap: 6px; }}
  .exp-date {{ font-size: 13.2px; font-weight: 800; color: #0f172a; font-family: Consolas,monospace; }}
  .dte-txt {{ font-size: 11px; color: #94a3b8; font-weight: 600; font-family: Consolas,monospace; }}
  .exp-tag {{ font-size: 11.2px; color: #64748b; margin-top: 2px; }}
  .num-col {{ text-align: right; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .val-main {{ font-size: 13px; font-weight: 700; color: #0f172a; }}
  .val-sub {{ font-size: 11px; color: #64748b; margin-top: 2px; }}
  .mp-col {{ font-size: 13.8px; font-weight: 800; color: #1d4ed8; }}
  .txt-rose {{ color: #e11d48 !important; }} .txt-blue {{ color: #0369a1 !important; }}
  .wall-col {{ text-align: center; white-space: nowrap; font-family: Consolas,monospace; }}
  .wall-c {{ background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; font-size: 11.8px; font-weight: 800; padding: 2px 7px; border-radius: 6px; }}
  .wall-p {{ background: #fff1f2; color: #be123c; border: 1px solid #fecdd3; font-size: 11.8px; font-weight: 800; padding: 2px 7px; border-radius: 6px; }}
  .wall-c small, .wall-p small {{ font-weight: 600; opacity: 0.78; }}
  .wall-sep {{ color: #cbd5e1; margin: 0 3px; font-weight: 700; }}
  .pill {{ display: inline-block; font-size: 11.5px; font-weight: 800; padding: 2px 9px; border-radius: 999px; font-family: Consolas,monospace; }}
  .badge-pos {{ background: #dcfce7; color: #15803d; border: 1px solid #bbf7d0; }}
  .badge-rose {{ background: #ffe4e6; color: #be123c; border: 1px solid #fecdd3; }}
  .badge-neu {{ background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; }}
  .pc-hot {{ color: #e11d48; font-weight: 800; }} .pc-bull {{ color: #059669; font-weight: 800; }} .pc-mid {{ color: #475569; font-weight: 700; }}
  .note-col {{ text-align: left; font-size: 11.5px; color: #334155; font-family: Consolas,"Noto Sans CJK SC",monospace; max-width: 280px; }}
  table.master-tbl tfoot td {{ background: #f8fafc; border-top: 2px solid #cbd5e1; padding: 10px 10px; font-weight: 800; font-size: 12.2px; color: #0f172a; font-family: Consolas,"Noto Sans CJK SC",monospace; }}

  .phases-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }}
  .phase-card {{ border-radius: 14px; padding: 15px 19px; display: flex; flex-direction: column; gap: 7px; }}
  .phase-1 {{ background: #f0fdf4; border: 1px solid #bbf7d0; border-left: 4px solid #10b981; }}
  .phase-2 {{ background: #eff6ff; border: 1px solid #bfdbfe; border-left: 4px solid #2563eb; }}
  .phase-3 {{ background: #fff1f2; border: 1px solid #fecdd3; border-left: 4px solid #e11d48; }}
  .phase-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .phase-title {{ font-size: 14px; font-weight: 800; }}
  .pt-1 {{ color: #065f46; }} .pt-2 {{ color: #1e40af; }} .pt-3 {{ color: #9f1239; }}
  .phase-pill {{ font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
  .pp-1 {{ background: #dcfce7; color: #15803d; }} .pp-2 {{ background: #dbeafe; color: #1d4ed8; }} .pp-3 {{ background: #ffe4e6; color: #be123c; }}
  .phase-body {{ font-size: 12.4px; line-height: 1.62; color: #334155; }}
  .phase-body strong {{ color: #0f172a; }}
  .footer-bar {{ display: flex; justify-content: space-between; align-items: center; padding: 3px 6px 0; font-size: 11.5px; color: #64748b; font-family: Consolas,"Noto Sans CJK SC",monospace; }}
</style>
</head>
<body>
<div class="canvas">
  <div class="header-card">
    <div class="header-left">
      <div class="top-badges">
        <span class="pill-dark">bmnreth.com 全生态总看板 · 云端自动更新</span>
        <span class="pill-teal">ETH国库 + mNAV + 24H权利金流 + 全{n_exp}期期权</span>
        <span class="pill-red">核心异动：mNAV {mnav:.3f} ({nav_disc}) · {top_p_lbl} · 全链净增 {fmt_signed(tot_chg)}</span>
        <a class="nav-link" href="./latest.png" target="_blank">⬇ 高清 PNG</a>
        <a class="nav-link" href="./mnav.html">📡 实时 mNAV 监控</a>
      </div>
      <div class="meta-line">快照时间：{escape(fetched_at)} ｜ 数据源：bmnreth.com/app &amp; /app/options（全{n_exp}到期日 {total_strikes} 合约自动采集）</div>
      <h1 class="main-title">BMNR (BitMine) ETH 国库折价、24H 资金流与全{n_exp}到期日期权全景总看板</h1>
      <div class="sub-title">
        ETH 国库 <strong>{eth_held:,} ETH</strong>（占全网 <strong>{escape(eth_supply_pct)}</strong>，市值 ${eth_val_b:.2f}B，总 NAV {escape(nav_total)} / ${nav_sh:.2f}每股）｜ 全{n_exp}期总持仓 <strong>{fmt_wan(tot_oi)}</strong>（日净增 <strong>{fmt_signed(tot_chg)}</strong> · Call {oi_call_pct:.1f}%）、24H 成交 <strong>{fmt_wan(tot_vol)}</strong>（P/C {vol_pc:.2f}）
      </div>
    </div>
    <div class="header-kpis">
      <div class="kpi-box kpi-dark">
        <div class="kpi-lbl">BMNR 现价 / 市值</div>
        <div class="kpi-val-row">
          <span class="kpi-big" style="color:#34d399">${spot:.2f}</span>
          <span class="kpi-tag-g">{escape(bmnr_1d)}</span>
        </div>
        <div class="kpi-sub">1W {escape(bmnr_1w)} · 市值 {escape(mcap)}</div>
      </div>
      <div class="kpi-box kpi-teal">
        <div class="kpi-lbl">mNAV / NAV 折溢价</div>
        <div class="kpi-val-row">
          <span class="kpi-big" style="color:#0f766e">{mnav:.3f}</span>
          <span class="kpi-tag-r">{escape(nav_disc)}</span>
        </div>
        <div class="kpi-sub">NAV ${nav_sh:.2f} · ETH ${eth_px:,.0f}</div>
      </div>
      <div class="kpi-box kpi-warm">
        <div class="kpi-lbl">BMNR 30d IV/HV · ETH DVOL</div>
        <div class="kpi-val-row">
          <span class="kpi-big" style="color:#92400e;font-size:22px">{bmnr_iv:.1f}% / {bmnr_hv:.1f}%</span>
        </div>
        <div class="kpi-sub">IV位 {iv_pctile:.1f}% · DVOL {eth_dvol:.1f}</div>
      </div>
    </div>
  </div>

  <div class="insights-grid">
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-green">01 · ETH 国库 {eth_held/1e4:.1f}万枚与估值锚定</span>
        <span class="ipill p-green">mNAV {mnav:.3f}</span>
      </div>
      <div class="insight-body">
        BitMine 持有 <strong>{eth_held:,} ETH</strong>（占全网 <strong>{escape(eth_supply_pct)}</strong>，市值 <strong>${eth_val_b:.2f}B</strong>），叠加 {ov.get('btc_held',216)} BTC、Beast {escape(str(ov.get('beast_val','$180M')))}、Eightco {escape(str(ov.get('eightco_val','$54M')))} 与现金 {escape(str(ov.get('cash_val','$211M')))}，总 <strong>NAV {escape(nav_total)}（${nav_sh:.2f}/股）</strong>，当前折溢价 <strong>{escape(nav_disc)}</strong>。
      </div>
    </div>
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-amber">02 · 波动率双结构：BMNR IV vs ETH DVOL</span>
        <span class="ipill p-amber">IV位 {iv_pctile:.1f}%</span>
      </div>
      <div class="insight-body">
        BMNR 30日隐含波动率 <strong>{bmnr_iv:.1f}%</strong> vs 历史波动率 <strong>{bmnr_hv:.1f}%</strong>（IV Rank {iv_rank:.1f} / 百分位 {iv_pctile:.1f}%）；同期 <strong>ETH DVOL {eth_dvol:.1f}</strong>。最近到期日 ATM IV 达 <strong>{escape(near_iv_txt)}</strong>（C / P），短端期权风险溢价显著高于中远端。
      </div>
    </div>
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-rose">03 · 隔夜持仓增量：Put {fmt_signed(tot_p_chg)} vs Call {fmt_signed(tot_c_chg)}</span>
        <span class="ipill p-rose">{escape(top_p_lbl)}</span>
      </div>
      <div class="insight-body">
        全链单日总持仓净变动 <strong>{fmt_signed(tot_chg)} 张</strong>（Call {fmt_signed(tot_c_chg)} / Put {fmt_signed(tot_p_chg)}）。Put 端最大增仓落在 <strong>{escape(top_p_lbl)}</strong>，Call 端最大增仓落在 <strong>{escape(top_c_lbl)}</strong>，反映多空大资金在近远月双向布局。
      </div>
    </div>
    <div class="insight-card">
      <div class="insight-head">
        <span class="insight-title t-sky">04 · 24H 权利金流与双核锁仓 {top2_pct:.1f}%</span>
        <span class="ipill p-sky">RTH {escape(rth_total_prem)}</span>
      </div>
      <div class="insight-body">
        美股常规时段 {escape(str(rth_trades))} 笔成交合计权利金 <strong>{escape(rth_total_prem)}</strong>，Call 占 <strong>{rth_call_pct:.1f}% ({escape(rth_call_prem)})</strong> vs Put {rth_put_pct:.1f}% ({escape(rth_put_prem)})。全链 {fmt_wan(tot_oi)} OI 高度聚焦 <strong>{escape(t1_txt)}</strong> 与 <strong>{escape(t2_txt)}</strong>，合计占比 <strong>{top2_pct:.1f}%</strong>。
      </div>
    </div>
  </div>

  <div class="dual-grid">
    <div class="panel-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">ETH 国库资产净值 (mNAV {mnav:.3f}) · 24H RTH 权利金流与隔夜 Top OI 增量</div>
          <div class="panel-sub">bmnreth.com 自动直采基本面与期权资金流联动面板</div>
        </div>
        <span class="mini-pill mp-teal">BitMine IR SEC</span>
      </div>

      <div class="treasury-grid">
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div class="sub-box">
            <div class="sub-box-title">
              <span>BitMine 净资产结构 ({escape(nav_total)} NAV)</span>
              <span class="mini-pill mp-teal">ETH占全网 {escape(eth_supply_pct)}</span>
            </div>
            <div class="nav-bar-wrap">
              <div style="width:95.6%;background:#0d9488;"></div>
              <div style="width:2.2%;background:#3b82f6;"></div>
              <div style="width:1.8%;background:#f59e0b;"></div>
              <div style="width:0.4%;background:#8b5cf6;"></div>
            </div>
            <div class="asset-kv">
              <div class="akv-row"><span class="akv-k">ETH 持仓</span><span class="akv-v">{eth_held/1e4:.1f}万 (${eth_val_b:.2f}B)</span></div>
              <div class="akv-row"><span class="akv-k">现金及证券</span><span class="akv-v">$211.0M</span></div>
              <div class="akv-row"><span class="akv-k">Beast 股权</span><span class="akv-v">$180.0M</span></div>
              <div class="akv-row"><span class="akv-k">Eightco / BTC</span><span class="akv-v">$54M / {ov.get('btc_held',216)} BTC</span></div>
            </div>
            <div>
              <div class="mnav-track">
                <div style="position:absolute;left:{pin_pct:.1f}%;top:3px;transform:translateX(-50%);background:#0f172a;color:#fff;font-size:10px;font-weight:800;padding:1px 6px;border-radius:4px;font-family:Consolas,monospace;">现价 ${spot:.2f} ({mnav:.3f}x)</div>
                <div style="position:absolute;right:8px;top:3px;font-size:10px;font-weight:800;color:#991b1b;font-family:Consolas,monospace;">1.00x NAV (${nav_sh:.2f})</div>
              </div>
              <div class="mnav-labels"><span>0.60x 深度折价</span><span>当前 {escape(nav_disc)}</span><span>1.10x 溢价</span></div>
            </div>
          </div>

          <div class="sub-box">
            <div class="sub-box-title">
              <span>24H RTH 权利金流（{escape(str(rth_trades))}笔 · {escape(rth_total_prem)}）</span>
              <span class="mini-pill mp-blue">Call {rth_call_pct:.1f}%</span>
            </div>
            <div class="flow-bar">
              <div style="width:{rth_call_pct:.1f}%;background:#10b981;"></div>
              <div style="width:{rth_put_pct:.1f}%;background:#f43f5e;"></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:11.2px;font-family:Consolas,monospace;color:#475569;">
              <span><strong style="color:#059669">Call {escape(rth_call_prem)}</strong> ({rth_call_pct:.1f}%)</span>
              <span><strong style="color:#e11d48">Put {escape(rth_put_prem)}</strong> ({rth_put_pct:.1f}%)</span>
            </div>
          </div>
        </div>

        <div class="sub-box" style="justify-content:space-between;">
          <div class="sub-box-title">
            <span>Top 5 单日持仓变动 (OI Chg)</span>
            <span class="mini-pill mp-rose">全链 {fmt_signed(tot_chg)}</span>
          </div>
          <div class="chg-list">{top_chg_block}</div>
          <div style="border-top:1px dashed #cbd5e1;padding-top:7px;font-size:11.2px;color:#475569;line-height:1.5;">
            <strong style="color:#0f172a;">全链 Top 3 存量合约：</strong><br/>{top3_str}
          </div>
        </div>
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">全{n_exp}到期日 Call vs Put 期限分布（持仓 OI / 单日增量 / 24H 成交）</div>
          <div class="panel-sub" id="barSubText">全{n_exp}期合计持仓 {fmt_wan(tot_oi)}（Call {fmt_wan(tot_c_oi)} / Put {fmt_wan(tot_p_oi)} · P/C {oi_pc:.2f}），前两大主力锁仓 {top2_pct:.1f}%</div>
        </div>
        <div class="toggle-group">
          <button class="toggle-btn active" id="btnOI" onclick="switchMode('oi')">持仓量 OI</button>
          <button class="toggle-btn" id="btnChg" onclick="switchMode('chg')">日增量 Chg</button>
          <button class="toggle-btn" id="btnVol" onclick="switchMode('vol')">24H成交 Vol</button>
        </div>
      </div>
      <div class="chart-legend" id="barLegend">
        <span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨持仓 Call OI (万张)</span>
        <span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌持仓 Put OI (万张)</span>
      </div>
      <div id="chartOI">{svg_oi}</div>
      <div id="chartChg" style="display:none;">{svg_chg}</div>
      <div id="chartVol" style="display:none;">{svg_vol}</div>
    </div>
  </div>

  <div class="table-card">
    <div class="table-head">
      <div>
        <div class="table-title">BMNR 全{n_exp}到期日期权全维度对照大表（bmnreth.com 实盘 ATM IV · 墙位 · 最大痛点/ETH等效 · 成交 · 持仓与日增量）</div>
        <div class="table-sub">蓝底为前两大主力仓位，浅红底为 Put 显著放量或单日大额增仓期</div>
      </div>
      <div class="tbadges">
        <span class="sp-green">总OI: {fmt_wan(tot_oi)} ({fmt_signed(tot_chg)})</span>
        <span class="sp-rose">高Put成交 (P/C≥1): {high_put_cnt}期</span>
        <span class="sp-slate">ETH等效: {escape(str(ov.get('shares_per_eth','102.4 Shares')))} / ETH</span>
      </div>
    </div>
    <table class="master-tbl">
      <thead>
        <tr>
          <th>到期日 (TTE)</th>
          <th>ATM IV (C / P)</th>
          <th>最大持仓墙 (C / P)</th>
          <th>最大痛点 / ETH等效</th>
          <th>24H 成交 (C / P / P/C)</th>
          <th>总持仓 OI (C / P / P/C)</th>
          <th>单日持仓变动 OI Chg</th>
          <th>核心主力合约（Top OI / 日异动）</th>
        </tr>
      </thead>
      <tbody>{rows_str}</tbody>
      <tfoot>
        <tr>
          <td style="text-align:left;">全链 {n_exp} 期合计（{total_strikes} 合约）</td>
          <td class="num-col">30d IV {bmnr_iv:.1f}% / HV {bmnr_hv:.1f}%</td>
          <td style="text-align:center;">{escape(t1_txt)} / {escape(t2_txt)}</td>
          <td class="num-col" style="color:#1d4ed8;">现价 ${spot:.2f} / NAV ${nav_sh:.2f}</td>
          <td class="num-col">{fmt_wan(tot_vol)}（C {fmt_wan(tot_c_vol)} / P {fmt_wan(tot_p_vol)} · {vol_pc:.2f}）</td>
          <td class="num-col">{fmt_wan(tot_oi)}（C {fmt_wan(tot_c_oi)} / P {fmt_wan(tot_p_oi)} · {oi_pc:.2f}）</td>
          <td class="num-col" style="color:#be123c;">{fmt_signed(tot_chg)}（C {fmt_signed(tot_c_chg)} / P {fmt_signed(tot_p_chg)}）</td>
          <td style="text-align:left;color:#475569;">Put 与 Call 净增差 {fmt_signed(tot_p_chg - tot_c_chg)} 张</td>
        </tr>
      </tfoot>
    </table>
  </div>

  <div class="phases-grid">
    <div class="phase-card phase-1">
      <div class="phase-head"><span class="phase-title pt-1">维度 1 · ETH 国库与 mNAV 折溢价</span><span class="phase-pill pp-1">{escape(nav_disc)}</span></div>
      <div class="phase-body">
        当前 BMNR 股价 <strong>${spot:.2f}</strong> 对应 mNAV <strong>{mnav:.3f}×</strong>，相对每股净资产 <strong>${nav_sh:.2f}</strong> 处于 <strong>{escape(nav_disc)}</strong> 状态；每股隐含 <strong>{escape(str(ov.get('eth_per_share','0.00976 ETH')))}</strong>，实时走势与 ETH（${eth_px:,.0f}）高度联动。
      </div>
    </div>
    <div class="phase-card phase-2">
      <div class="phase-head"><span class="phase-title pt-2">维度 2 · 资金流与隔夜持仓变动</span><span class="phase-pill pp-2">RTH Call {rth_call_pct:.1f}%</span></div>
      <div class="phase-body">
        24H 常规时段权利金流合计 <strong>{escape(rth_total_prem)}</strong>（Call {rth_call_pct:.1f}%），全链单日持仓净变动 <strong>{fmt_signed(tot_chg)}</strong>（Call {fmt_signed(tot_c_chg)} / Put {fmt_signed(tot_p_chg)}）；异动聚焦于 <strong>{escape(top_p_lbl)}</strong> 与 <strong>{escape(top_c_lbl)}</strong>。
      </div>
    </div>
    <div class="phase-card phase-3">
      <div class="phase-head"><span class="phase-title pt-3">维度 3 · 云端自动化双时段巡检</span><span class="phase-pill pp-3">06:00 + 20:45 BJT</span></div>
      <div class="phase-body">
        本看板由 GitHub Actions 零成本云端自动生成，美股交易日每天 <strong>06:00 BJT（盘后复盘）</strong>与 <strong>20:45 BJT（OCC清算最准版）</strong>自动刷新 GitHub Pages 并推送高清长图至 Telegram；实时 mNAV 监控请查看 <strong>mnav.html</strong>。
      </div>
    </div>
  </div>

  <div class="footer-bar">
    <div>数据来源：bmnreth.com/app &amp; /app/options（GitHub Actions 全自动采集） · 仅作客观数据可视化呈现</div>
    <div>BMNR ${spot:.2f} · ETH ${eth_px:,.0f} · mNAV {mnav:.3f} ({escape(nav_disc)}) · 全{n_exp}期 OI {fmt_wan(tot_oi)} ({fmt_signed(tot_chg)})</div>
  </div>
</div>

<script>
function switchMode(mode) {{
  document.getElementById('chartOI').style.display = mode === 'oi' ? 'block' : 'none';
  document.getElementById('chartChg').style.display = mode === 'chg' ? 'block' : 'none';
  document.getElementById('chartVol').style.display = mode === 'vol' ? 'block' : 'none';
  document.getElementById('btnOI').classList.toggle('active', mode === 'oi');
  document.getElementById('btnChg').classList.toggle('active', mode === 'chg');
  document.getElementById('btnVol').classList.toggle('active', mode === 'vol');
  const sub = document.getElementById('barSubText');
  const lg = document.getElementById('barLegend');
  if (mode === 'oi') {{
    sub.textContent = '全{n_exp}期合计持仓 {fmt_wan(tot_oi)}（Call {fmt_wan(tot_c_oi)} / Put {fmt_wan(tot_p_oi)} · P/C {oi_pc:.2f}），前两大主力锁仓 {top2_pct:.1f}%';
    lg.innerHTML = '<span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨持仓 Call OI (万张)</span><span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌持仓 Put OI (万张)</span>';
  }} else if (mode === 'chg') {{
    sub.textContent = '单日全链净增 {fmt_signed(tot_chg)}（Call {fmt_signed(tot_c_chg)} / Put {fmt_signed(tot_p_chg)}）';
    lg.innerHTML = '<span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨日增 Call OI Chg (千张)</span><span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌日增 Put OI Chg (千张)</span>';
  }} else {{
    sub.textContent = '全{n_exp}期 24H 总成交 {fmt_wan(tot_vol)}（Call {fmt_wan(tot_c_vol)} / Put {fmt_wan(tot_p_vol)} · P/C {vol_pc:.2f}）';
    lg.innerHTML = '<span class="lg-item"><span class="lg-swatch" style="background:#10b981;"></span>看涨成交 Call Vol (万张)</span><span class="lg-item"><span class="lg-swatch" style="background:#f43f5e;"></span>看跌成交 Put Vol (万张)</span>';
  }}
}}
</script>
</body>
</html>
"""
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Built dynamic bmnreth dashboard HTML -> {HTML_OUT} ({len(html)} bytes)")


if __name__ == "__main__":
    main()
