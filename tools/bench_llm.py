#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 LLM 推理基准 · 实例 03

固定 prompt 长度、输出长度、采样参数，测四件事：
  TTFT（首 token 延迟）、prefill 速度、decode 速度、峰值内存与 swap 增量。

只用 ollama 的 HTTP 接口，不依赖任何第三方包（系统 python3.9 能直接跑）。

用法：
  python3 tools/bench_llm.py                      # 测本机所有已装模型
  python3 tools/bench_llm.py --models qwen3.5:9b-q4_K_M
  python3 tools/bench_llm.py --dry                # 只打印计划，不发请求
  python3 tools/bench_llm.py --rounds 3 --predict 192

输出：content/实例/实测/本地推理.csv（一行 = 一个模型 × 一档 prompt 的中位数）
"""

import argparse
import csv
import json
import os
import pathlib
import platform
import shlex
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

API = "http://127.0.0.1:11434"
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_CSV = ROOT / "content" / "实例" / "实测" / "本地推理.csv"

# ── 固定测试条件（改这里等于换了一套基准，必须写进页面）────────────────
NUM_CTX = 8192          # 上下文窗口：够放 2k prompt + 192 输出，又不会让 KV cache 失真
NUM_PREDICT = 192       # 输出长度：decode 阶段的主导项
TEMPERATURE = 0
SEED = 42
KEEP_ALIVE = "30m"      # 测完不立刻卸载，避免下一档重复加载
SAMPLE_MS = 400         # 内存/swap 采样间隔

# 三档 prompt：用同一段可复现的中文材料拼接，长度靠字符数控制
_LOREM = (
    "算力成本由芯片、内存带宽与电力三者共同决定，其中内存带宽往往是最容易被忽略的一项。"
    "在自回归解码阶段，每生成一个词元都要把全部权重与键值缓存读一遍，因此速度上限由显存带宽除以模型体积决定。"
    "量化把权重精度从十六位降到八位或四位，直接减少要搬运的字节数，代价是数值精度损失与部分任务上的质量下降。"
    "键值缓存随上下文长度线性增长，长文本推理的显存占用经常不是被权重吃掉，而是被这段缓存吃掉。"
    "预填充阶段是计算密集型，能力取决于矩阵乘的吞吐；解码阶段是访存密集型，能力取决于带宽。"
)
TIERS = [
    ("S", 60),      # ~40 token，短问答
    ("M", 900),     # ~600 token，中等材料
    ("L", 3000),    # ~2000 token，长材料（测 prefill）
]


def make_prompt(chars):
    """按目标字符数拼接固定材料，末尾附固定指令，保证可复现。"""
    body = (_LOREM * (chars // len(_LOREM) + 1))[:chars]
    return body + "\n\n请用三句话总结以上内容，只讲结论，不要复述原文。"


# subprocess 的 PATH 里没有 /usr/sbin 与 homebrew，一律走绝对路径
BIN = {
    "sysctl": "/usr/sbin/sysctl",
    "memory_pressure": "/usr/bin/memory_pressure",
    "ollama": "/opt/homebrew/bin/ollama",
}


def sh(cmd):
    """cmd 可以是字符串或列表；只做「换绝对路径 + 跑 + 取 stdout」这一件事。"""
    parts = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
    if not parts:
        return ""
    parts[0] = BIN.get(parts[0], parts[0])
    try:
        r = subprocess.run(parts, capture_output=True, text=True, timeout=15)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def env_snapshot():
    """环境：实例规范第一项，必须可复现。"""
    total = int(sh("sysctl -n hw.memsize") or 0) // (1024 ** 3)
    swap = sh("sysctl -n vm.swapusage")
    used_mb = 0
    if "used =" in swap:
        try:
            used_mb = int(float(swap.split("used =")[1].split("M")[0].strip()))
        except Exception:
            pass
    free_pct = ""
    mp = sh("memory_pressure")
    for line in mp.splitlines():
        if "free percentage" in line:
            free_pct = line.split(":")[-1].strip()
    return {
        "host": platform.node(),
        "chip": sh("sysctl -n machdep.cpu.brand_string") or sh("sysctl -n hw.model"),
        "mem_gb": total,
        "os": "%s %s" % (platform.system(), platform.release()),
        "ollama": (sh("ollama --version").split()[-1] if sh("ollama --version") else ""),
        "load1": (sh("sysctl -n vm.loadavg") or "").strip("{ }").split()[0] if sh("sysctl -n vm.loadavg") else "",
        "mem_free_pct": free_pct,
        "swap_used_mb_at_start": used_mb,
    }


def swap_used_mb():
    s = sh("sysctl -n vm.swapusage")
    try:
        return int(float(s.split("used =")[1].split("M")[0].strip()))
    except Exception:
        return 0


def api_ps():
    try:
        with urllib.request.urlopen(API + "/api/ps", timeout=5) as r:
            return json.loads(r.read().decode())
    except Exception:
        return {"models": []}


def model_loaded_gb(name):
    for m in api_ps().get("models", []):
        if m.get("name") == name or m.get("model") == name:
            return round((m.get("size_vram") or m.get("size") or 0) / (1024 ** 3), 2)
    return 0.0


class Sampler(threading.Thread):
    """生成期间轮询：模型驻留大小 + 系统 swap。"""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop_flag = False
        self.peak_model = 0.0
        self.peak_swap = swap_used_mb()

    def run(self):
        while not self.stop_flag:
            self.peak_model = max(self.peak_model, model_loaded_gb(CUR_MODEL))
            self.peak_swap = max(self.peak_swap, swap_used_mb())
            time.sleep(SAMPLE_MS / 1000.0)

    def stop(self):
        self.stop_flag = True


CUR_MODEL = ""


def gen_once(model, prompt, num_predict, think=False):
    """流式请求一次，量 TTFT；结束时的 JSON 带 ollama 自己统计的 token 数与耗时。"""
    body = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "think": think,
        "keep_alive": KEEP_ALIVE,
        "options": {
            "num_ctx": NUM_CTX,
            "num_predict": num_predict,
            "temperature": TEMPERATURE,
            "seed": SEED,
        },
    }
    req = urllib.request.Request(
        API + "/api/generate",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    ttft = None
    final = None
    chars = 0
    with urllib.request.urlopen(req, timeout=1800) as r:
        for line in r:
            if not line.strip():
                continue
            if ttft is None:
                ttft = (time.perf_counter() - t0) * 1000.0
            obj = json.loads(line.decode())
            if obj.get("error"):
                raise RuntimeError(obj["error"])
            chars += len(obj.get("response") or "")
            if obj.get("done"):
                final = obj
    if final is None:
        raise RuntimeError("流式未返回 done")
    ev = final.get("eval_count") or 0
    evd = (final.get("eval_duration") or 1) / 1e9
    pe = final.get("prompt_eval_count") or 0
    ped = (final.get("prompt_eval_duration") or 1) / 1e9
    return {
        "ttft_ms": ttft,
        "gen_tokens": ev,
        "prompt_tokens": pe,
        "decode_tps": ev / evd if evd > 0 else 0.0,
        "prefill_tps": pe / ped if pe and ped > 0 else 0.0,
        "load_s": (final.get("load_duration") or 0) / 1e9,
        "total_s": (final.get("total_duration") or 0) / 1e9,
        "resp_chars": chars,
        "done_reason": final.get("done_reason", ""),
    }


def api_show(name):
    try:
        req = urllib.request.Request(
            API + "/api/show",
            data=json.dumps({"model": name}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())
    except Exception:
        return {}


def can_generate(name):
    """只留能生成文本的模型；纯 embedding 模型没有 eval_count，测了也是脏数据。"""
    caps = api_show(name).get("capabilities") or []
    return "completion" in caps


def list_models():
    try:
        with urllib.request.urlopen(API + "/api/tags", timeout=5) as r:
            return json.loads(r.read().decode()).get("models", [])
    except Exception as e:
        print("读不到 ollama 模型列表：%s" % e, file=sys.stderr)
        return []


def describe(m):
    d = m.get("details") or {}
    return {
        "model": m.get("name"),
        "params": d.get("parameter_size", ""),
        "quant": d.get("quantization_level", ""),
        "digest8": (m.get("digest") or "")[:8],
        "size_gb": round((m.get("size") or 0) / (1024 ** 3), 2),
    }


def param_num(m):
    """按参数量排序，小的先测（4B 先出结果，14B 最后卡边界）。"""
    s = ((m.get("details") or {}).get("parameter_size") or "").upper().replace("B", "")
    try:
        return float(s)
    except Exception:
        return 999.0


def bench_one(info, tier, chars, rounds, predict, think):
    global CUR_MODEL
    CUR_MODEL = info["model"]
    prompt = make_prompt(chars)
    # warmup：把模型加载进内存，并让首次分配开销落在丢弃项里
    gen_once(info["model"], make_prompt(60), 16, think)
    runs = []
    for i in range(rounds):
        s = Sampler()
        s.start()
        try:
            r = gen_once(info["model"], prompt, predict, think)
        finally:
            s.stop()
        r["peak_model_gb"] = s.peak_model
        r["peak_swap_mb"] = s.peak_swap
        runs.append(r)
    med = lambda k: statistics.median([r[k] for r in runs])
    return {
        "prompt_tier": tier,
        "prompt_chars": chars,
        "prompt_tokens": int(med("prompt_tokens")),
        "gen_tokens": int(med("gen_tokens")),
        "ttft_ms": round(med("ttft_ms")),
        "prefill_tps": round(med("prefill_tps"), 1),
        "decode_tps": round(med("decode_tps"), 2),
        "total_s": round(med("total_s"), 2),
        "load_s": round(med("load_s"), 2),
        "peak_model_gb": round(max(r["peak_model_gb"] for r in runs), 2),
        "peak_swap_mb": int(max(r["peak_swap_mb"] for r in runs)),
        "done_reason": runs[0]["done_reason"],
    }


FIELDS = [
    "日期", "机器", "芯片", "内存GB", "系统", "ollama", "起始load", "起始空闲内存",
    "起始swapMB", "模型", "参数量", "量化", "digest", "文件GB", "num_ctx", "num_predict",
    "temperature", "seed", "think", "prompt档", "prompt字符", "输入token", "输出token",
    "TTFTms", "prefill tok/s", "decode tok/s", "总耗时s", "加载s",
    "峰值驻留GB", "峰值swapMB", "swap增量MB", "收尾原因",
]


def row_of(env, info, res, predict, think):
    return [
        time.strftime("%Y-%m-%d %H:%M"),
        env["host"], env["chip"], env["mem_gb"], env["os"], env["ollama"],
        env["load1"], env["mem_free_pct"], env["swap_used_mb_at_start"],
        info["model"], info["params"], info["quant"], info["digest8"], info["size_gb"],
        NUM_CTX, predict, TEMPERATURE, SEED, "关闭" if not think else "开启",
        res["prompt_tier"], res["prompt_chars"], res["prompt_tokens"], res["gen_tokens"],
        res["ttft_ms"], res["prefill_tps"], res["decode_tps"], res["total_s"], res["load_s"],
        res["peak_model_gb"], res["peak_swap_mb"],
        res["peak_swap_mb"] - env["swap_used_mb_at_start"], res["done_reason"],
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", help="不填=所有已装模型")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--predict", type=int, default=NUM_PREDICT)
    ap.add_argument("--tiers", default="S,M,L")
    ap.add_argument("--think", action="store_true", help="保留思考过程（默认关闭）")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--out", default=str(OUT_CSV))
    args = ap.parse_args()

    all_models = list_models()
    if not all_models:
        print("ollama 没在跑？", file=sys.stderr)
        return 2
    if args.models:
        picked = [m for m in all_models if m.get("name") in args.models]
        missing = set(args.models) - {m.get("name") for m in picked}
        if missing:
            print("未安装：%s" % ", ".join(sorted(missing)), file=sys.stderr)
    else:
        # 同 digest 只测一次（同一份权重的别名不算两个模型）；纯 embedding 模型剔除
        uniq, skipped = {}, []
        for m in all_models:
            d8 = (m.get("digest") or "")[:8]
            if d8 in uniq:
                skipped.append("%s（同 %s）" % (m.get("name"), uniq[d8].get("name")))
                continue
            if not can_generate(m.get("name")):
                skipped.append("%s（无生成能力）" % m.get("name"))
                continue
            uniq[d8] = m
        picked = list(uniq.values())
        if skipped:
            print("跳过：%s" % "；".join(skipped))
    if not picked:
        print("没有可测模型", file=sys.stderr)
        return 2
    picked.sort(key=param_num)

    want = [t.strip() for t in args.tiers.split(",") if t.strip()]
    tier_map = {k: v for k, v in TIERS}
    env = env_snapshot()
    print("环境：%s · %s · %sGB · %s · ollama %s · load %s · 空闲 %s · swap %sMB"
          % (env["host"], env["chip"], env["mem_gb"], env["os"], env["ollama"],
             env["load1"], env["mem_free_pct"], env["swap_used_mb_at_start"]))

    plan = []
    for m in picked:
        info = describe(m)
        for t in want:
            plan.append((info, t, tier_map[t]))
    print("计划：%d 个模型 × %d 档 × (1 warmup + %d 轮)，共 %d 次生成"
          % (len(picked), len(want), args.rounds, len(plan) * (1 + args.rounds)))
    if args.dry:
        for info, t, c in plan:
            print("  %-26s %s %s" % (info["model"], t, c))
        return 0

    rows = []
    for info, tier, chars in plan:
        print("▸ %s · %s 档" % (info["model"], tier), end="", flush=True)
        try:
            res = bench_one(info, tier, chars, args.rounds, args.predict, args.think)
        except Exception as e:
            print("  失败：%s" % e)
            continue
        print("  %s tok/s · TTFT %sms · 驻留 %sGB · swap +%sMB"
              % (res["decode_tps"], res["ttft_ms"], res["peak_model_gb"],
                 res["peak_swap_mb"] - env["swap_used_mb_at_start"]))
        rows.append(row_of(env, info, res, args.predict, args.think))

    if not rows:
        print("没有结果", file=sys.stderr)
        return 1
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    new = not out.exists()
    with out.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(FIELDS)
        w.writerows(rows)
    print("写入 %s（%d 行）" % (out, len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
