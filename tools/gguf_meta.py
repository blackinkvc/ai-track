#!/usr/bin/env python3
"""从 GGUF 文件头读架构参数，用来算 KV 缓存的理论大小。

    python3 tools/gguf_meta.py qwen3.5:4b-q4_K_M
    python3 tools/gguf_meta.py ~/.ollama/models/blobs/sha256-xxxx

为什么不用 `ollama show`：它只给参数量、上下文上限、量化档，不给
层数与 KV 头数——而这两项才是算 KV 缓存的唯一入口。

GGUF 的类型表见 spec：0 u8 / 1 i8 / 2 u16 / 3 i16 / 4 u32 / 5 i32 /
6 f32 / 7 bool / 8 string / 9 array / 10 u64 / 11 i64 / 12 f64。
"""
import json
import pathlib
import struct
import sys

FIX = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i",
       6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
# 顺序有意义：长后缀先匹配，"head_count_kv" 要排在 "head_count" 前面
KEYS = ("block_count", "head_count_kv", "head_count", "key_length",
        "value_length", "embedding_length", "context_length",
        "full_attention_interval", "recurrent_layers",
        "ssm.state_size", "ssm.inner_size", "ssm.conv_kernel")


class R:
    def __init__(self, f):
        self.f = f

    def raw(self, n):
        return self.f.read(n)

    def num(self, fmt):
        return struct.unpack(fmt, self.f.read(struct.calcsize(fmt)))[0]

    def string(self):
        return self.raw(self.num("<Q")).decode("utf-8", "replace")

    def skip(self, t):
        if t in FIX:
            self.raw(struct.calcsize(FIX[t]))
        elif t == 8:
            self.raw(self.num("<Q"))
        elif t == 9:
            et, n = self.num("<I"), self.num("<Q")
            for _ in range(n):
                self.skip(et)
        else:
            raise ValueError("unknown gguf value type %d" % t)

    def value(self, t):
        if t in FIX:
            return self.num(FIX[t])
        if t == 8:
            return self.string()
        if t == 9:
            et, n = self.num("<I"), self.num("<Q")
            return [self.value(et) for _ in range(n)]
        raise ValueError("unknown gguf value type %d" % t)


def blob_for(tag):
    """把 ollama 的模型名换成 blob 路径。"""
    p = pathlib.Path(tag).expanduser()
    if p.exists():
        return p
    if ":" not in tag:
        tag += ":latest"
    name, ver = tag.split(":", 1)
    base = pathlib.Path.home() / ".ollama/models"
    for man in base.glob("manifests/**/%s/%s" % (name, ver)):
        d = json.loads(man.read_text(encoding="utf-8"))
        for layer in d.get("layers", []):
            if layer.get("mediaType", "").endswith(".model"):
                return base / "blobs" / ("sha256-" + layer["digest"].split(":")[1])
    raise SystemExit("找不到 %s 的模型 blob，先 ollama pull" % tag)


def read(path):
    with open(path, "rb") as f:
        r = R(f)
        magic = r.raw(4)
        if magic != b"GGUF":
            raise SystemExit("不是 GGUF：%s" % path)
        ver = r.num("<I")
        n_tensor, n_kv = r.num("<Q"), r.num("<Q")
        out = {"_version": ver, "_tensors": n_tensor}
        for _ in range(n_kv):
            k = r.string()
            t = r.num("<I")
            hit = next((x for x in KEYS if k.endswith(x)), None)
            if hit:
                v = r.value(t)
                out[hit] = v
            else:
                r.skip(t)
        return out


def kv_layers(m):
    """真正会留 KV 的层数。

    混合架构（线性/循环层 + 每隔 N 层一次全注意力）只有全注意力层存 KV，
    其余层只留一个固定大小的循环状态。按 block_count 硬算会把 KV 高估好几倍——
    qwen3.5 就是 32 层里每 4 层才有 1 层全注意力，朴素算法正好差 4 倍。
    """
    rec = m.get("recurrent_layers")
    if isinstance(rec, list) and rec:
        return sum(1 for x in rec if not x)
    iv = m.get("full_attention_interval") or 1
    return -(-m["block_count"] // iv)


def kv_bytes(m, ctx, bytes_per=2):
    """KV 缓存 = 全注意力层数 × KV 头数 × (K 头维 + V 头维) × 每元素字节 × token 数。"""
    layers = kv_layers(m)
    kh = m.get("head_count_kv") or m["head_count"]
    kd = m.get("key_length") or (m["embedding_length"] // m["head_count"])
    vd = m.get("value_length") or kd
    return layers * kh * (kd + vd) * ctx * bytes_per


def state_bytes(m):
    """循环层的固定状态（不随 ctx 增长）：state_size × inner_size × 层数 × f32。"""
    ss, inner = m.get("ssm.state_size"), m.get("ssm.inner_size")
    if not ss or not inner:
        return 0
    return (m["block_count"] - kv_layers(m)) * ss * inner * 4


def main():
    for tag in sys.argv[1:]:
        path = blob_for(tag)
        m = read(path)
        per_tok = kv_bytes(m, 1)
        naive = m["block_count"] * (m.get("head_count_kv") or m["head_count"]) \
            * ((m.get("key_length") or 0) + (m.get("value_length") or 0)) * 2
        kvl = kv_layers(m)
        print("%s  (%s, %.2f GB)" % (tag, path.name[:20], path.stat().st_size / 1e9))
        print("  层=%s（存 KV 的 %s 层）  Q头=%s  KV头=%s  头维=%s/%s  嵌入=%s  上限ctx=%s"
              % (m["block_count"], kvl, m["head_count"], m.get("head_count_kv"),
                 m.get("key_length"), m.get("value_length"),
                 m["embedding_length"], m.get("context_length")))
        print("  KV/token = %.0f KiB（按 block_count 硬算会得 %.0f KiB，差 %.1f 倍）"
              % (per_tok / 1024, naive / 1024, naive / per_tok if per_tok else 0))
        print("  → 8K=%.2f GB  32K=%.2f GB  128K=%.2f GB  循环层固定状态=%s MB"
              % (per_tok * 8192 / 1e9, per_tok * 32768 / 1e9, per_tok * 131072 / 1e9,
                 round(state_bytes(m) / 1e6, 1)))


if __name__ == "__main__":
    main()
