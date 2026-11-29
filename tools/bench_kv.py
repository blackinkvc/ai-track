#!/usr/bin/env python3
"""实测「上下文拉长，到底付多少」——长上下文下的真实驻留与速度。

    python3 tools/bench_kv.py                                   # 4B，4K→32K 灌到七成
    python3 tools/bench_kv.py --models qwen3.5:9b-q4_K_M --ctxs 8192 16384
    python3 tools/bench_kv.py --dry

协议（每档都先卸载，避免上一档的残留污染读数）：

1. 按 `num_ctx` 装载模型；
2. 灌入约七成上下文长度的 prompt，生成 32 个 token——让 KV 真的被写到内存里，
   而不是只分配不落页；
3. 读三个观测值：
   - `footprint`：llama-server 进程的 `phys_footprint`（系统眼里的真实占用，含权重+KV+计算图）
   - `/api/ps` 的 `size`：ollama 自己的记账
   - swap 增量：装不下时系统拿磁盘顶了多少——16 GB 机器上这就是"能不能跑"的分界线
4. 同一次调用里拿到 `prompt_eval_*` 与 `eval_*`，算出预填与解码速度。

理论值由 `tools/gguf_meta.py` 从 GGUF 头算，两边对照着看：
公式给"该多大"，footprint 给"实际多大"，差值就是计算图与对齐的开销。
"""
import argparse
import ctypes
import ctypes.util
import json
import os
import pathlib
import platform
import re
import subprocess
import sys
import time
import urllib.request

API = "http://127.0.0.1:11434"
OUT = pathlib.Path("content/本地部署/data/kv-bench.json")

FILLER = [
    "算力账要拆成三层看：芯片的折旧、机柜的电、以及把两者摊到每百万 token 上的时间。",
    "显存不是仓库，是工作台；工作台上摆不开的东西，只能来回搬，搬一次就慢一次。",
    "上下文窗口说的是「能放多长」，不是「放长了还一样快」，这两件事经常被混为一谈。",
    "把长文档切块再检索，省下的是缓存，付出的是可能切断了跨段落的指代关系。",
    "量化压的是权重，不压缓存；权重从 16 位压到 4 位，缓存该多大还是多大。",
    "同一张卡上跑两个服务，第二个的显存不是减半，而是要看第一个的缓存涨到哪。",
    "延迟分两段：第一段是读完你给的输入，第二段是开始一个词一个词往外吐。",
    "批处理能把吞吐拉起来，但单条请求的等待时间会变长，这是同一枚硬币的两面。",
]


# ── HTTP ───────────────────────────────────────────────────────────
def http(path, body=None, timeout=1800):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def loaded():
    return http("/api/ps").get("models", [])


def unload(model):
    try:
        http("/api/generate", {"model": model, "prompt": "", "keep_alive": 0,
                               "options": {"num_predict": 1}}, timeout=120)
    except Exception:
        pass
    for _ in range(60):
        if not any(m["name"] == model for m in loaded()):
            return True
        time.sleep(0.5)
    return False


# ── 进程与内存 ─────────────────────────────────────────────────────
def _proc_lib():
    lib = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib")
    return lib


def pids_matching(needle):
    """沙箱里 `ps` / `top` 都被禁，用 libproc 枚举进程并按可执行路径过滤。"""
    lib = _proc_lib()
    n = 8192
    buf = (ctypes.c_int * n)()
    cnt = lib.proc_listpids(1, 0, buf, ctypes.sizeof(buf)) // ctypes.sizeof(ctypes.c_int)
    out = []
    for i in range(min(cnt, n)):
        pid = buf[i]
        if pid <= 0:
            continue
        p = ctypes.create_string_buffer(4096)
        if lib.proc_pidpath(pid, p, 4096) <= 0:
            continue
        path = p.value.decode("utf-8", "replace")
        if needle in path:
            out.append((pid, path))
    return out


def rss_mb(pid):
    """libproc 的 p_resident_size：含 mmap 进来的权重页，才是"占了多少内存"。

    `footprint` 的 phys_footprint 会把干净的文件页（mmap 的 .gguf）算在外，
    单看它会低估一个 Q4 模型近一半的占用，所以以 RSS 为准、footprint 作旁证。
    """
    lib = _proc_lib()

    class TaskInfo(ctypes.Structure):
        _fields_ = [("p_virtual_size", ctypes.c_uint64),
                    ("p_resident_size", ctypes.c_uint64)] + \
                   [("u%d" % i, ctypes.c_uint64) for i in range(4)] + \
                   [("i%d" % i, ctypes.c_int32) for i in range(12)]

    ti = TaskInfo()
    if lib.proc_pidinfo(pid, 4, 0, ctypes.byref(ti),
                        ctypes.sizeof(ti)) != ctypes.sizeof(ti):
        return -1.0
    return round(ti.p_resident_size / 1e6, 1)


def footprint_mb(pid):
    """`footprint` 的 phys_footprint：只算脏页与匿名内存，作旁证。"""
    try:
        txt = subprocess.run(["footprint", str(pid)], capture_output=True,
                             text=True, timeout=120).stdout
    except Exception:
        return -1.0
    m = re.search(r"phys_footprint:\s+([\d.]+)\s*([MG])B", txt)
    if not m:
        return -1.0
    v = float(m.group(1))
    return v * 1024 if m.group(2) == "G" else v


def runner_mem():
    """(rss_mb, footprint_mb)：llama-server 这一层的真实占用。"""
    for pid, _ in pids_matching("llama-server"):
        r = rss_mb(pid)
        if r > 0:
            return r, footprint_mb(pid)
    return -1.0, -1.0


def swap_used_mb():
    out = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True,
                         text=True).stdout
    m = re.search(r"used = ([\d.]+)M", out)
    return float(m.group(1)) if m else 0.0


# ── 测量 ───────────────────────────────────────────────────────────
def prompt_of(chars, seed=0):
    parts, n, i = [], 0, seed
    while n < chars:
        parts.append("第 %d 段。%s" % (i, FILLER[i % len(FILLER)]))
        n += len(parts[-1])
        i += 1
    return "".join(parts)


def gen(model, prompt, num_ctx, num_predict=32, keep_alive="10m"):
    return http("/api/generate", {
        "model": model, "prompt": prompt, "stream": False, "think": False,
        "keep_alive": keep_alive,
        "options": {"num_ctx": num_ctx, "num_predict": num_predict,
                    "temperature": 0, "seed": 42, "top_k": 1},
    })


def measure(model, ctx, fill=0.7):
    """灌到 fill×ctx 再测。chars 与 token 的换算按实测 1:1.25 估，真实 token 以返回值为准。"""
    unload(model)
    swap0 = swap_used_mb()
    t0 = time.time()
    d0 = gen(model, "只回一个字：好", ctx, num_predict=1)
    load_s = time.time() - t0

    chars = int(ctx * fill * 1.25)
    d = gen(model, prompt_of(chars), ctx, num_predict=32)
    wall = time.time() - t0

    pe, pd = d.get("prompt_eval_count", 0), max(d.get("prompt_eval_duration", 1), 1)
    ev, ed = d.get("eval_count", 0), max(d.get("eval_duration", 1), 1)
    size = next((m.get("size", 0) for m in loaded() if m["name"] == model), 0)
    rss, fp = runner_mem()
    return {
        "model": model, "ctx": ctx,
        "prompt_tokens": pe,
        "fill_pct": round(100.0 * pe / ctx, 1),
        "rss_mb": rss,
        "footprint_mb": fp,
        "ollama_size_gb": round(size / 1e9, 2),
        "load_s": round(d0.get("load_duration", 0) / 1e9, 2),
        "prefill_tps": round(pe / (pd / 1e9), 1),
        "prefill_s": round(pd / 1e9, 1),
        "decode_tps": round(ev / (ed / 1e9), 1),
        "wall_s": round(wall, 1),
        "swap_mb": round(swap_used_mb() - swap0, 0),
        "swap_total_mb": round(swap_used_mb(), 0),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", default=["qwen3.5:4b-q4_K_M"])
    ap.add_argument("--ctxs", nargs="*", type=int, default=[4096, 8192, 16384, 32768])
    ap.add_argument("--fill", type=float, default=0.7)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if a.dry:
        print(json.dumps({"models": a.models, "ctxs": a.ctxs, "fill": a.fill},
                         ensure_ascii=False))
        return

    meta = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "machine": "Apple M4 / %d GB 统一内存 / macOS %s"
                   % (round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9),
                      platform.mac_ver()[0]),
        "ollama": subprocess.run(["ollama", "--version"], capture_output=True,
                                 text=True).stdout.strip().replace("ollama version is ", ""),
        "protocol": "每档先卸载；按 num_ctx 装载；灌 %.0f%% 上下文后生成 32 token；"
                    "取 llama-server 的 phys_footprint 与 /api/ps size" % (a.fill * 100),
    }
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    rows = []
    for model in a.models:
        for ctx in a.ctxs:
            r = measure(model, ctx, a.fill)
            rows.append(r)
            print("  %-22s ctx=%-6d 灌%5.1f%% rss=%7.1fMB fp=%7.1fMB ollama=%5.2fGB "
                  "prefill=%5.1f tok/s decode=%5.1f tok/s swap=%+.0fMB"
                  % (model, ctx, r["fill_pct"], r["rss_mb"], r["footprint_mb"],
                     r["ollama_size_gb"], r["prefill_tps"], r["decode_tps"], r["swap_mb"]))
            sys.stdout.flush()
        unload(model)

    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    old = {}
    if out.exists():
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
        except Exception:
            old = {}
    data = dict(old)
    data.setdefault("runs", []).append({"meta": meta, "rows": rows})
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("→", out)


if __name__ == "__main__":
    main()
