#!/usr/bin/env python3
"""把全站页面压成一份搜索索引：assets/search-index.json

为什么要扫生成好的 HTML，而不是扫 content/：
  * 站点里有一半页面不是 build_section 生成的（研究、天梯榜、实例、首页），
    从 content/ 出发永远漏它们；
  * HTML 里已经有标题、描述、正文，抽一次就够，不必为每类内容各写一套映射。

体积控制：每页只留 170 字的正文摘要 + 200 字的可检索文本，
380 页大约 250 KB，点开搜索才加载一次，不拖首屏。

用法：
    python3 tools/build_search.py            # 写 assets/search-index.json
    python3 tools/build_search.py --check    # 只统计，不写文件
"""

import argparse
import datetime as dt
import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
OUT = ROOT / "assets" / "search-index.json"

# 不扫的目录：构建中间产物、本地预览、依赖
SKIP_DIRS = {"build", ".git", ".preview", "node_modules", "assets", "kit"}
# 不扫的文件：源模板与实验页
SKIP_FILES = {"llmcost_ui.html"}

TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_RE = re.compile(r"<(script|style|svg)\b.*?</\1>", re.S | re.I)
WS_RE = re.compile(r"\s+")


def text_of(fragment):
    s = SCRIPT_RE.sub(" ", fragment)
    s = TAG_RE.sub(" ", s)
    s = html.unescape(s)
    return WS_RE.sub(" ", s).strip()


def first(pattern, s, flags=re.S | re.I):
    m = re.search(pattern, s, flags)
    return m.group(1).strip() if m else ""


def section_names():
    """content/<板块>/section.json 的 page → 中文名。"""
    out = {}
    if not CONTENT.exists():
        return out
    for d in CONTENT.iterdir():
        p = d / "section.json"
        if not p.exists():
            continue
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        page, name = cfg.get("page"), cfg.get("name")
        if page and name:
            out[page] = name
    out.update({
        "research/index.html": "研究",
        "llmcost/index.html": "天梯榜 · 价格",
        "cases.html": "实例索引",
        "lab/index.html": "实例",
    })
    return out


def kind_of(rel, title):
    """粗分类，只用来在结果里做小标签与排序权重。"""
    if "档案-" in rel or "/档案/" in rel:
        return "档案"
    if rel.startswith("lab/"):
        return "实例"
    if rel.startswith("research/"):
        return "研究"
    if rel.startswith("llmcost/"):
        return "天梯榜"
    if rel.count("/") == 0:
        return "板块"
    if rel.endswith("/index.html"):
        return "页面"
    # 板块目录下的单篇（agents/xxx.html、models/xxx.html）就是报告页
    if rel.count("/") == 1:
        return "报告"
    # 再深一层的是单条详情页（硬件的每张卡、公司的每家档案以外的条目）
    if "档案-" not in rel:
        return "卡片"
    return "页面"


def walk():
    for p in sorted(ROOT.rglob("*.html")):
        rel_parts = p.relative_to(ROOT).parts
        if any(x in SKIP_DIRS for x in rel_parts[:-1]):
            continue
        if p.name in SKIP_FILES:
            continue
        if p.name.startswith("."):
            continue
        yield p, str(pathlib.PurePath(*rel_parts))


def build():
    names = section_names()
    docs = []
    for path, rel in walk():
        try:
            raw = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        # 标题：优先 h1（页面自己认定的主标题），退回 <title> 的第一段
        h1 = text_of(first(r"<h1[^>]*>(.*?)</h1>", raw))
        title = h1 or text_of(first(r"<title[^>]*>(.*?)</title>", raw)).split(" · ")[0]
        if not title:
            continue

        desc = html.unescape(first(r'<meta name="description" content="([^"]*)"', raw))
        body = text_of(first(r"<article[^>]*>(.*?)</article>", raw)
                       or first(r"<main[^>]*>(.*?)</main>", raw)
                       or raw)
        # 摘要：有 description 用它，没有就切正文开头
        brief = WS_RE.sub(" ", desc).strip() or body[:170]
        brief = brief[:170]
        scan = (brief + " " + body)[:400]

        top = rel.split("/")[0]
        if "/" not in rel:
            sec = names.get(rel, "首页" if rel == "index.html" else "页面")
        else:
            sec = names.get(rel, names.get(top + "/index.html", top))

        # 「首页」这类泛标题在结果里没有区分度，用板块名兜底
        if title.strip() in ("AI.TRACK", "首页"):
            title = "首页 · AI 发展监控台"
            sec = "首页"

        docs.append({
            "u": rel, "t": title, "s": sec, "k": kind_of(rel, title), "x": scan,
        })

    # 同一标题只留一条（版本页、重复渲染页很常见）
    seen, uniq = set(), []
    for d in docs:
        key = (d["t"], d["k"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(d)
    return uniq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    docs = build()
    blob = {
        "built": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(docs),
        "docs": docs,
    }
    payload = json.dumps(blob, ensure_ascii=False, separators=(",", ":"))
    if args.check:
        print("索引 %d 条，约 %.0f KB" % (len(docs), len(payload.encode()) / 1024))
        from collections import Counter
        for k, n in Counter(d["k"] for d in docs).most_common():
            print("  %-4s %d" % (k, n))
        return
    OUT.write_text(payload, encoding="utf-8")
    print("→ %s（%d 条，%.0f KB）" % (OUT.relative_to(ROOT), len(docs),
                                    OUT.stat().st_size / 1024))


if __name__ == "__main__":
    sys.exit(main())
