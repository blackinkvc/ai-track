#!/usr/bin/env python3
"""公司板块的读数层：天梯榜的结构化列，加一层「芯片从哪来」。

为两张图服务，不为了好看而另存一份数据：

    tools/companyblocks.py::block_layers   产业链四层 × 收入
    tools/companyblocks.py::block_silicon  自研 ASIC vs 外购 GPU

收入这一列原来只在「关键数字与口径」里当人名话，币种还不一样（美元、欧元、
韩元、人民币），跨层比不了。所以拆成三列：收入（原文）、收入亿美元（数值）、
报告期。汇率用报告期末近似值，只用于比量级——这一点全文里已经写明，
「币种不同不能机械相加」。

折算率写在这里，不散在代码里：

    1 欧元 = 1.16 美元
    1 美元 = 7.20 元
    1 美元 = 1,380 韩元

芯片那一侧的 MW 不重算：直接读硬件板块的四张算力中心表（sites.py），
按「代际」归成四类——英伟达代际算外购，昇腾 / Trainium / TPU 算自研，
混合与未披露各留一档。这不是估算，是把已经标好的代际做一次归类。
"""

import csv

import sites as S

LAYER_ORDER = ["上游", "中游", "基建", "下游"]

# 层 → 一句话。图上每个分组头后面跟这句，省得读者去猜「基建」算哪一层。
LAYER_NOTE = {
    "上游": "卖工具与产能",
    "中游": "卖芯片",
    "基建": "装机器",
    "下游": "买算力",
}

# 代际 → 芯片来源。只归类，不改任何一条原始记录。
SILICON = {
    "h100": "nvidia", "blackwell": "nvidia", "gb300": "nvidia", "rubin": "nvidia",
    "ascend": "self", "trainium": "self", "tpu": "self",
    "mix": "mix", "unknown": "unknown",
}

SILICON_NAME = {
    "nvidia": "外购 NVIDIA",
    "self": "自研 ASIC",
    "mix": "混合代际",
    "unknown": "未披露",
}

# 卖方：芯片是自己做的、还是做不了只能买。图上不画，卡片上标一句。
SUPPLY = ("供方 · GPU", "供方 · ASIC")


def _f(v):
    s = (v or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def rows(sec, entry):
    """天梯榜 → 结构化行。缺收入的照样留着，图里排除、表里显示。"""
    _, raw = sec.board(entry)
    out = []
    for r in raw:
        usd = _f(r.get("收入亿美元"))
        mw = _f(r.get("自持算力MW"))
        out.append({
            "rank": (r.get("排名") or "").strip(),
            "n": (r.get("公司") or "").strip(),
            "region": (r.get("区域") or "").strip(),
            "layer": (r.get("层") or "").strip(),
            "seg": (r.get("环节") or "").strip(),
            "rev": (r.get("收入") or "").strip(),
            "usd": usd,
            "scope": (r.get("口径") or "").strip(),
            "period": (r.get("报告期") or "").strip(),
            "mw": mw,
            "cards": (r.get("卡数") or "").strip(),
            "route": (r.get("芯片路线") or "").strip(),
            "note": (r.get("关键数字与口径") or "").strip(),
        })
    return out


def by_layer(rows_, only_ok=True):
    """按层分组，层内按收入降序；没收入的排在组尾，不丢。

    only_ok=True 只留有钱的（图里那些一条线都画不出来的行另有位置）；
    False 全留——站位表本身要 27 行齐全，图上也一样：哪一层缺数字，
    缺的那几家就该在那一层里露着，被挪走反而看不出缺口在哪。
    """
    out = []
    for lay in LAYER_ORDER:
        got = [r for r in rows_ if r["layer"] == lay]
        if not got:
            continue
        got.sort(key=lambda r: (-(r["usd"] or -1), r["rank"]))
        if only_ok:
            got = [r for r in got if r["usd"]]
        if got:
            out.append((lay, got))
    return out


def half_year(rows_):
    """只披露半年报的：图上用空心点，不跟全年数放同一个刻度上装傻。"""
    return [r for r in rows_ if r["period"].endswith("H1")]


def silicon(hw_dir):
    """终端客户 × 芯片来源的 MW 分布。

    数据来自硬件板块的四张算力中心表：一个站点标了「代际」，就等于标了
    这批电是烧在谁的芯片上。多客户站点按等分记，跟 by_cust 一个口径，
    免得同一份电在两个人头上各算一遍。

    返回 (customers, totals)：customers 已按容量降序排好。
    """
    sites = S.load_dir(hw_dir)
    d = {}
    for x in sites:
        if x["agg"] or not x["mw"]:
            continue
        kind = SILICON.get(x["gen"], "unknown")
        names = x["cust"] or ["未披露"]
        share = x["mw"] / len(names)
        for c in names:
            v = d.setdefault(c, {"n": c, "nvidia": 0.0, "self": 0.0, "mix": 0.0,
                                 "unknown": 0.0, "mw": 0.0, "n_site": 0,
                                 "gens": {}})
            v[kind] += share
            v["mw"] += share
            v["n_site"] += 1
            v["gens"][x["gen"]] = v["gens"].get(x["gen"], 0.0) + share
    out = sorted(d.values(), key=lambda v: -v["mw"])
    for v in out:
        v["self_pct"] = v["self"] / v["mw"] if v["mw"] else 0.0
    tot = {k: sum(v[k] for v in out) for k in ("nvidia", "self", "mix", "unknown", "mw")}
    return out, tot


def gw(mw):
    return S.gw(mw)
