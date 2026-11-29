#!/usr/bin/env python3
"""核对「榜上的名字」和「介绍表里的名字」是否一一对得上。

榜是抓的、介绍是手写的，两边分开维护就会漏：榜上多了一张新面孔，
介绍表没跟上，读者看到的是一个查不到意思的名字。构建时不会报错，
所以单独留一个检查。

    python3 tools/check_agent_intro.py        # 只检查，有漏返回 1
"""
import csv
import pathlib
import sys

SEC = pathlib.Path(__file__).resolve().parent.parent / "content" / "agent"
# 榜文件 → 介绍.csv 里对应的分组
PAIRS = [
    ("榜/技能-star.csv", "技能"),
    ("榜/专家-star.csv", "专家"),
    ("榜/mcp服务器.csv", "MCP"),
    ("榜/mcp-star.csv", "MCP"),
]


def rows(path, group=None):
    with path.open(encoding="utf-8-sig", newline="") as f:
        out = list(csv.DictReader(f))
    if group:
        out = [r for r in out if (r.get("分组") or "").strip() == group]
    return out


def main():
    intro = rows(SEC / "介绍.csv")
    if not intro:
        print("! 没有 content/agent/介绍.csv")
        return 1
    by_group = {}
    for r in intro:
        by_group.setdefault((r.get("分组") or "").strip(), set()).add((r.get("名称") or "").strip())

    bad = 0
    for fname, group in PAIRS:
        p = SEC / fname
        if not p.exists():
            print("! 缺 %s" % fname)
            bad += 1
            continue
        names = [(r.get("名称") or "").strip() for r in rows(p)]
        missing = [n for n in names if n not in by_group.get(group, set())]
        if missing:
            bad += 1
            print("✗ %s：%d 条没写介绍 —— %s" % (fname, len(missing), "、".join(missing)))
        else:
            print("✓ %s：%d 条都有介绍" % (fname, len(names)))

    # 反查：表里有、榜上没有的多半是榜筛掉了，留着无害，但要让人知道
    on_board = set()
    for fname, group in PAIRS:
        p = SEC / fname
        if p.exists():
            on_board |= {(r.get("名称") or "").strip() for r in rows(p)}
    orphan = sorted({r["名称"] for r in intro if (r.get("名称") or "").strip() not in on_board})
    if orphan:
        print("· 表里有、当前榜上没有（榜会换人，留着无妨）：%s" % "、".join(orphan))

    print("介绍 %d 条 / %d 组" % (len(intro), len(by_group)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
