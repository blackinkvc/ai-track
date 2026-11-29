#!/usr/bin/env python3
"""公司页的两张图：产业链四层 × 收入、自研 ASIC vs 外购 GPU。

和 chartblocks / siteblocks 并列，各自一个文件：这里读的是天梯榜的
结构化列（company.py）和算力中心的代际归类，不碰分数口径，也不碰
算力折算。

    {"kind": "layers"}    四层分组 × 收入（对数点线图，27 行全在上面）
    {"kind": "silicon"}   终端客户 × 芯片来源（堆叠条，按 MW）

两张图都不做「合计」：不同层、不同币种的收入加在一起没有意义，图上
只比位置和比例。要总额的读者去看表里逐行的原文。
"""

import company as CO
from chartblocks import Axis, _empty, _head, esc
from chartblocks import GREEN, ORANGE, PURPLE, T1, T2, T3
import research as R

LAYER_COLOR = {"上游": T3, "中游": ORANGE, "基建": GREEN, "下游": PURPLE}

# 芯片来源的配色：外购是这条产业链的常态，用冷色；自研是少数派，用暖色。
SIL_COLOR = {"nvidia": PURPLE, "self": ORANGE, "mix": T2, "unknown": T3}

GEN_LABEL = {"h100": "H100", "blackwell": "Blackwell", "gb300": "GB300",
             "rubin": "Rubin", "ascend": "昇腾", "trainium": "Trainium",
             "tpu": "TPU", "mix": "混合代际", "unknown": "未披露"}


def _money(v):
    """收入的写法：千亿不带小数，百亿整数，十亿一位，个位两位。"""
    if v >= 1000:
        return "{:,.0f}".format(v)
    if v >= 100:
        return "%.0f" % v
    if v >= 10:
        return ("%.1f" % v).rstrip("0").rstrip(".")
    if v >= 1:
        return ("%.2f" % v).rstrip("0").rstrip(".")
    return "%.2f" % v


# ───────────────────── 一、产业链四层 × 收入 ─────────────────────
def block_layers(sec, entry, idx, total, num_):
    """点线图：横轴收入（对数），纵轴按四层分组，一层一组，27 行全在。

    为什么是点线不是柱：横轴是对数。对数轴上柱子的长度等于
    log(v) - log(vmin)，画出来长三倍的柱只代表大三十倍，柱子在骗人。
    所以只留一个点表示位置，左边一根细线只是把点连到轴根上。

    为什么不按层分开画：这一张要回答的正是「哪一层把钱赚走了」，
    分开画就没法比。层与层之间不求和，只比位置——币种和会计准则
    都不一样，相加出来的数没有意义。

    没有收入的那 7 家照样占一行，只留一个破折号：它们在哪儿缺数字，
    比「总共缺几家」有用得多。
    """
    rows = CO.rows(sec, entry)
    groups = CO.by_layer(rows, only_ok=False)
    if not groups:
        return _empty(entry, idx, num_, "天梯榜里还没有「层」与「收入亿美元」两列。")

    half = {r["n"] for r in CO.half_year(rows)}
    paid = [r for _, g in groups for r in g if r["usd"]]
    if not paid:
        return _empty(entry, idx, num_, "天梯榜里「收入亿美元」这一列还是空的。")

    SW = 900
    NX, SX, BX0, BX1, VX = 10, 96, 232, 800, 892
    TOP, BAND, RH = 44, 25, 21
    n_row = sum(len(g) for _, g in groups)
    h = TOP + len(groups) * BAND + n_row * RH + 30

    hi = max(r["usd"] for r in paid)
    lo = min(r["usd"] for r in paid)
    xa = Axis(BX0, BX1, lo * 0.55, hi * 1.25, log=True)

    ticks = [t for t in (0.1, 0.3, 1, 3, 10, 30, 100, 300, 1000, 3000)
             if lo * 0.55 <= t <= hi * 1.25]
    body, y = [], TOP
    grid = "".join('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d"/>'
                   % (xa(t), TOP - 10, xa(t), h - 26) for t in ticks)

    for lay, got in groups:
        col = LAYER_COLOR.get(lay, T1)
        n_ok = sum(1 for r in got if r["usd"])
        # 组头：层名 + 一句人话 + 这一层几家、几家有数
        body.append('<text class="co-band" x="%d" y="%d" style="fill:%s">%s</text>'
                    '<text class="co-band-s" x="%d" y="%d">%s</text>'
                    '<text class="co-band-n" x="%d" y="%d" text-anchor="end">%s</text>'
                    % (NX, y + 12, col, esc(lay), NX + 46, y + 12,
                       esc(CO.LAYER_NOTE.get(lay, "")), VX, y + 12,
                       "%d 家" % len(got) if n_ok == len(got)
                       else "%d 家 · %d 家有数" % (len(got), n_ok)))
        y += BAND
        for r in got:
            mark = "†" if r["scope"] == "仅分部" else ""
            nm = esc(r["n"]) + mark
            if not r["usd"]:
                body.append('<text class="co-n is-none" x="%d" y="%d">%s</text>'
                            '<text class="co-s" x="%d" y="%d">%s</text>'
                            '<text class="co-v is-none" x="%d" y="%d" '
                            'text-anchor="end">—</text>'
                            % (NX, y + 14, nm, SX, y + 14, esc(r["seg"]),
                               VX, y + 14))
                y += RH
                continue
            cx = xa(r["usd"])
            tip = "%s · %s · %s %s（%s%s）" % (
                r["n"], r["seg"], r["rev"], "", r["period"],
                "，只算分部" if r["scope"] == "仅分部" else "")
            body.append(
                '<g><title>%s</title>'
                '<line class="co-stem" x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" '
                'style="stroke:%s"/>'
                '<text class="co-n" x="%d" y="%d">%s</text>'
                '<text class="co-s" x="%d" y="%d">%s</text>'
                % (esc(tip), BX0, y + 11, cx, y + 11, col,
                   NX, y + 14, nm, SX, y + 14, esc(r["seg"])))
            if r["n"] in half:
                body.append('<circle cx="%.1f" cy="%.1f" r="3.6" fill="none" '
                            'stroke-width="1.5" style="stroke:%s"/>' % (cx, y + 11, col))
            else:
                body.append('<circle cx="%.1f" cy="%.1f" r="4" style="fill:%s"/>'
                            % (cx, y + 11, col))
            body.append('<text class="co-v" x="%d" y="%d" text-anchor="end">%s</text></g>'
                        % (VX, y + 14, _money(r["usd"])))
            y += RH

    xlab = "".join('<text class="ch-tk" x="%.1f" y="%d" text-anchor="middle">%s</text>'
                   % (xa(t), h - 12, ("%g" % t)) for t in ticks)

    svg = ('      <svg class="ch-svg co-svg" viewBox="0 0 %d %d" role="img" '
           'aria-label="产业链四层的公司收入对比">\n'
           '        <g class="ch-grid">%s</g>\n'
           '        <text class="ch-ax-t" x="%d" y="18">公司 · 环节</text>\n'
           '        <text class="ch-ax-t" x="%d" y="18" text-anchor="end">'
           '收入 · 亿美元（对数）→</text>\n'
           '        %s\n        %s\n      </svg>'
           % (SW, h, grid, NX, VX, "\n        ".join(body), xlab))

    up = sum(r["usd"] for r in paid if r["layer"] == "上游")
    big3 = sum(r["usd"] for r in paid if r["layer"] == "中游" and r["usd"] >= 100)
    seg_only = [r["n"] for r in paid if r["scope"] == "仅分部"]
    flag = "%s 亿最大 · %s 亿最小，差 %s 倍" % (
        _money(hi), _money(lo), "{:,.0f}".format(hi / lo if lo else 0))
    if up and big3:
        flag += " · 中游三家 ≈ 上游七家 × %.1f" % (big3 / up)

    lis = "".join("""        <li>
          <i class="ch-lo" style="background:%s"></i><b>%s</b>
          <span class="ch-l-v">%s</span>
          <span class="ch-l-r">%s · %s</span>
        </li>""" % (LAYER_COLOR.get(lay, T1), esc(r["n"]),
                     esc(r["rev"]) or "—", esc(lay), esc(r["seg"]))
        for lay, got in groups for r in got)

    miss = [r["n"] for r in rows if not r["usd"]]
    foot = entry.get("foot") or (
        "横轴对数：%s 亿到 %s 亿差 %s 倍，线性轴上钱少的那十几家会挤成一根线。"
        "空心点＝只披露了 2026 上半年（%s），半年数没年化，不能跟全年数直接比。"
        "†＝只算一个分部（%s），不是整家公司——拿它跟整家公司的收入比会高估差距。"
        "四层之间不求和：美元、欧元、韩元、人民币按报告期末近似汇率折成美元，只够比量级。"
        "%d 家没有可比的年度收入，留一行破折号：%s。"
        % (_money(lo), _money(hi), "{:,.0f}".format(hi / lo if lo else 0),
           "、".join(r["n"] for r in CO.half_year(rows)) or "无",
           "、".join(seg_only) or "无",
           len(miss), "、".join(miss)))

    return ("%s"
            '    <div class="ch-wrap">\n'
            '      <div class="ch-top">\n'
            '        <span class="ch-flag">%s</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>上游</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>中游</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>基建</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>下游</span>\n'
            '        <span class="ch-key"><i class="ch-k-ring"></i>只披露半年</span>\n'
            '        <span class="ch-asof">%d 家里 %d 家有数 · 折算成亿美元</span>\n'
            '      </div>\n'
            '%s\n'
            '    </div>\n'
            '    <ul class="ch-list">\n%s\n    </ul>\n'
            '    <p class="ch-foot">%s</p>\n'
            '  </section>\n'
            % (_head(entry, idx, num_, "产业链分层 × 营收"), esc(flag),
               LAYER_COLOR["上游"], LAYER_COLOR["中游"], LAYER_COLOR["基建"],
               LAYER_COLOR["下游"], n_row, len(paid), svg, lis, R.inline(foot)))


# ───────────────────── 二、自研 ASIC vs 外购 GPU ─────────────────────
def block_silicon(sec, entry, idx, total, num_):
    """按终端客户切堆叠条：这些电是烧在英伟达的卡上，还是非英伟达的 ASIC 上。

    横轴是 MW（线性），所以条越长容量越大、条内比例就是芯片构成，
    一张图同时回答「谁大」和「谁的算力不是买英伟达的」。

    口径来自硬件板块的四张算力中心表：每个站点标了「代际」，代际就
    等于芯片来源。多客户站点按等分记，不做「谁占大头」的假设。
    """
    hw = sec.dir.parent / "硬件"
    cust, tot = CO.silicon(hw)
    if not cust or not tot["mw"]:
        return _empty(entry, idx, num_, "硬件板块的算力中心表里还没有可归类的代际。")

    SW = 900
    NX, BX0, BX1, VX, PX = 10, 190, 748, 812, 890
    TOP, RH = 48, 27
    top_n = int(entry.get("top", 12))
    # 前 12 家之外，把「自研过半且不小」的也拉进来：华为云、AWS 这种
    # 100% 昇腾 / Trainium 的正是这一张要讲的事，按容量排会把它们挤出榜尾，
    # 结果图上全是 0%，只剩一句「都是英伟达」。
    rows = cust[:top_n]
    rows += [r for r in cust[top_n:]
             if r["self_pct"] >= 0.5 and r["mw"] >= 300]
    rows.sort(key=lambda r: -r["mw"])
    rest = [r for r in cust if r not in rows]
    vmax = max(r["mw"] for r in rows)
    h = TOP + len(rows) * RH + 36
    xa = Axis(BX0, BX1, 0, vmax)

    step = 4000 if vmax > 8000 else (2000 if vmax > 3000 else 1000)
    ticks = [t for t in range(0, int(vmax) + step, step) if t <= vmax]
    if len(ticks) > 6:
        ticks = ticks[::2]
    grid = "".join('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d"/>'
                   % (xa(t), TOP - 12, xa(t), TOP + len(rows) * RH) for t in ticks)
    tick_t = "".join('<text class="ch-tk" x="%.1f" y="%d" text-anchor="middle">%s</text>'
                     % (xa(t), TOP - 18, CO.gw(t) if t else "0") for t in ticks)

    body = []
    for i, r in enumerate(rows):
        y = TOP + i * RH
        # 主代际：这一行容量最大的那一种，写在名字下面。「未披露」不写，
        # 名字那一行已经是「未披露」了，再写一遍是同义反复。
        gen = max(r["gens"].items(), key=lambda kv: kv[1])[0] if r["gens"] else ""
        gl = "" if gen in ("unknown", "") else GEN_LABEL.get(gen, gen)
        seg, x = "", BX0
        for k in ("nvidia", "self", "mix", "unknown"):
            v = r[k]
            if v <= 0:
                continue
            w = xa(x + v) - xa(x)
            if w < 0.9:
                w = 0.9
            seg += ('<rect x="%.1f" y="%d" width="%.1f" height="11" style="fill:%s"/>'
                    % (x, y + 3, w, SIL_COLOR[k]))
            x += w
        # 百分比按「已披露的容量」算，跟条内橙色段的比例是同一个数——
        # 灰段（未披露）越长，这个数能说明的越少，脚注里说清。
        pct = "%.0f%%" % (r["self_pct"] * 100)
        body.append(
            '<g><title>%s · %s · 非英伟达 %.0f%% · %s</title>'
            '<text class="sc-n" x="%d" y="%d">%s</text>'
            '<text class="sc-c" x="%d" y="%d">%s</text>'
            '<rect class="sc-bg" x="%d" y="%d" width="%.1f" height="11" rx="2"/>'
            '%s'
            '<text class="sc-v" x="%d" y="%d" text-anchor="end">%s</text>'
            '<text class="co-p" x="%d" y="%d" text-anchor="end">%s</text></g>'
            % (esc(r["n"]), esc(gl or "—"), r["self_pct"] * 100,
               " · ".join("%s %.0f MW" % (GEN_LABEL.get(k, k), v) for k, v in
                          sorted(r["gens"].items(), key=lambda kv: -kv[1])),
               NX, y + 13, esc(r["n"]), NX, y + 24, esc(gl),
               BX0, y + 3, max(xa(r["mw"]) - BX0, 1.5), seg,
               VX, y + 14, CO.gw(r["mw"]), PX, y + 14, pct))

    svg = ('      <svg class="ch-svg co-svg" viewBox="0 0 %d %d" role="img" '
           'aria-label="按终端客户看芯片来源：自研 ASIC 与外购 GPU 的构成">\n'
           '        <g class="ch-grid">%s</g>\n'
           '        <text class="ch-ax-t" x="%d" y="16">客户 · 主代际</text>\n'
           '        <text class="ch-ax-t" x="%d" y="16" text-anchor="end">容量</text>\n'
           '        <text class="ch-ax-t" x="%d" y="16" text-anchor="end">自研 ASIC</text>\n'
           '        %s\n        <g class="sc-rows">%s</g>\n      </svg>'
           % (SW, h, grid, NX, VX, PX, tick_t, "\n        ".join(body)))

    # 合计条：四类各占多少，一句话说完
    comp = [(k, tot[k]) for k in ("nvidia", "self", "mix", "unknown")]
    bar = "".join('<i style="width:%.1f%%;background:%s"></i>'
                  % (v / tot["mw"] * 100, SIL_COLOR[k]) for k, v in comp if v)
    comp_txt = "、".join("%s %.0f%%" % (CO.SILICON_NAME[k], v / tot["mw"] * 100)
                        for k, v in comp if v)
    flag = "%s 里外购 %.0f%% · 自研 %.0f%%" % (
        CO.gw(tot["mw"]), tot["nvidia"] / tot["mw"] * 100, tot["self"] / tot["mw"] * 100)

    selfs = [r for r in cust if r["self_pct"] >= 0.5]
    lis = "".join("""        <li>
          <i class="ch-lo" style="background:%s"></i><b>%s</b>
          <span class="ch-l-v">%s</span>
          <span class="ch-l-d">%s</span>
        </li>""" % (ORANGE if r["self_pct"] >= 0.05 else PURPLE, esc(r["n"]),
                     CO.gw(r["mw"]),
                     ("自研 %.0f%%" % (r["self_pct"] * 100)) if r["self"] else "全外购")
        for r in cust)

    rest_txt = ""
    if rest:
        rest_txt = ('<p class="sc-rest">另有 %d 家合计 %s：%s</p>'
                    % (len(rest), CO.gw(sum(r["mw"] for r in rest)),
                       "、".join("%s %s" % (esc(r["n"]), CO.gw(r["mw"])) for r in rest[:6])
                       + ("…" if len(rest) > 6 else "")))

    return ("%s"
            '    <div class="sc-wrap">\n'
            '      <div class="ch-top">\n'
            '        <span class="ch-flag">%s</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>外购 NVIDIA</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>自研 ASIC</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>混合代际</span>\n'
            '        <span class="ch-key"><i style="background:%s"></i>未披露</span>\n'
            '        <span class="ch-asof">%d 家 · 按站点代际归类 · 组合口径已排除</span>\n'
            '      </div>\n'
            '%s\n'
            '      <div class="sc-comp"><b>全部 %s 的构成</b>'
            '<span class="sc-comp-bar">%s</span><span class="sc-comp-t">%s</span></div>\n'
            '      %s\n'
            '    </div>\n'
            '    <ul class="ch-list">\n%s\n    </ul>\n'
            '    <p class="ch-foot">%s</p>\n'
            '  </section>\n'
            % (_head(entry, idx, num_, "自研 ASIC vs 外购 GPU"), esc(flag),
               SIL_COLOR["nvidia"], SIL_COLOR["self"], SIL_COLOR["mix"],
               SIL_COLOR["unknown"], len(rows), svg, CO.gw(tot["mw"]),
               bar, comp_txt, rest_txt, lis,
               R.inline(entry.get("foot") or
                        ("条的长度是站点容量（MW，线性），条内是这批电烧在谁家的芯片上，"
                         "右列是这家非英伟达芯片的占比。口径只认「代际」这一列："
                         "Rubin / Blackwell / GB300 / H100 算外购，昇腾 / Trainium / TPU 算自研，"
                         "「混合代际」不再拆、也不猜。这条线对买方不完全等于「自己设计」——"
                         "中国移动、阿里平头哥买的昇腾是华为的 ASIC；真正自己设计芯片的是 "
                         "AWS 的 Trainium、Google 的 TPU，以及用 Trainium 的 Anthropic。"
                         "右列的分母是全部容量，灰条（未披露）越长，这个比例能说明的越少。"
                         "按公开口径全表只有 %s 非英伟达占一半以上，其余都以英伟达为主；"
                         "表外的自建小站和未公开项目不算在内。"
                         % ("、".join(r["n"] for r in selfs) or "没有一家")))))
