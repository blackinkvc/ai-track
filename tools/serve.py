#!/usr/bin/env python3
"""本地中枢服务：一个链接，永远是「最新那份」，不用等 Pages 部署。

两种模式
--------
1) 镜像模式（默认，推荐）
   把仓库最新提交（远端 main / 本地仓库已提交的最新，取时间更新的那个）
   同步到 ./live/ 这份镜像里，然后只服务 live/。
   别的会话推上去几分钟内自动出现在页面上；不碰任何人的工作副本。

2) 直接模式
   `--root .` 直接服务当前目录，页面变没变由角标自己发现。

共同点
------
* 所有响应 `Cache-Control: no-store`，刷新拿到的就是磁盘上最新的；
* 注入右下角角标（只在响应里拼，不写盘）：显示页面生成时间，
  有新内容时变成「有新版本 · 刷新」，点一下就是新的；
* `/__info` 返回 HEAD / 同步时间 / 新鲜度，`/__sync` 立刻同步一次。

用法
----
    python3 tools/serve.py --mirror live --port 8810     # 镜像模式
    python3 tools/serve.py --root .  --port 8810         # 直接模式
    python3 tools/serve.py --mirror live --interval 180  # 3 分钟同步一次
"""
import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SERVE_ROOT = REPO
CFG = {"mirror": None, "repo": REPO, "interval": 90, "token": "", "label": "本地预览", "syncing": False}

STATE = {
    "head": "",
    "synced": 0.0,
    "syncing": False,
    "note": "服务启动",
    "error": "",
}
LOCK = threading.Lock()


# ---------------------------------------------------------------- git helpers
def _run(args, cwd=None, timeout=180):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def git(prefix, *args):
    """带 token / HTTP1.1 的 git 调用（本机代理对 HTTP2 不友好，502 很常见）。"""
    base = ["git"] + prefix
    return _run(base + list(args))


def auth_prefix(token):
    p = ["-c", "http.version=HTTP/1.1", "-c", "http.postBuffer=524288000"]
    if token:
        p += ["-c", "credential.helper=!f() { echo username=x-access-token; echo password=%s; }; f" % token]
    return p


def keychain_token():
    try:
        r = _run(["security", "find-generic-password", "-s", "pocket-llmcost-gh-token", "-w"], timeout=6)
        return r.stdout.strip()
    except Exception:
        return ""


def repo_remote(repo):
    try:
        return _run(["git", "-C", str(repo), "remote", "get-url", "origin"], timeout=8).stdout.strip()
    except Exception:
        return ""


def head_of(path):
    try:
        return _run(["git", "-C", str(path), "rev-parse", "HEAD"], timeout=8).stdout.strip()
    except Exception:
        return ""


def git_retry(pre, *args, tries=3, delay=1.5):
    """本机代理对 github 时好时坏（CONNECT 502），重试几次基本能过。"""
    last = None
    for i in range(tries):
        last = git(pre, *args)
        if last.returncode == 0:
            return last
        time.sleep(delay * (i + 1))
    return last


def mirror_sync(force=False):
    """把镜像切到「最新提交」。返回 (是否变化, 说明)。"""
    mirror = CFG["mirror"]
    if not mirror:
        return False, "未开镜像模式"
    mirror = Path(mirror)
    if CFG["syncing"]:
        return False, "正在同步"
    CFG["syncing"] = True
    try:
        pre = auth_prefix(CFG["token"])
        if not (mirror / ".git").exists():
            url = repo_remote(CFG["repo"])
            if not url:
                return False, "读不到仓库地址"
            mirror.parent.mkdir(parents=True, exist_ok=True)
            r = git_retry(pre, "clone", "--depth", "1", "--quiet", url, str(mirror))
            if r is None or r.returncode != 0:
                # 网络不通就先拿本地仓库当种子，之后每轮还会再试远端
                if mirror.exists():
                    shutil.rmtree(mirror, ignore_errors=True)
                r2 = git_retry([], "clone", "--depth", "1", "--quiet", str(CFG["repo"]), str(mirror), tries=1)
                if r2 is None or r2.returncode != 0:
                    msg = ((r.stderr or "").strip().splitlines() or ["clone 失败"])[-1]
                    return False, "clone 失败：%s" % msg
                msg = "网络不通，先用本地仓库做种子"
            else:
                msg = "初始化镜像"

        # 两个候选来源：远端 main、本地仓库已提交的最新
        best = None
        for src in ("origin", str(CFG["repo"])):
            r = git_retry(pre, "-C", str(mirror), "fetch", "--depth", "1", "--quiet", src, "main")
            if r is None or r.returncode != 0:
                continue
            t = _run(["git", "-C", str(mirror), "log", "-1", "--format=%ct", "FETCH_HEAD"], timeout=10).stdout.strip()
            sha = _run(["git", "-C", str(mirror), "rev-parse", "FETCH_HEAD"], timeout=10).stdout.strip()
            if sha:
                cand = (int(t or 0), sha)
                if best is None or cand > best:
                    best = cand
        if not best:
            return False, "拉取失败（网络？）"

        cur = head_of(mirror)
        if best[1] == cur and not force:
            return False, "已是最新"
        r = _run(["git", "-C", str(mirror), "reset", "--hard", "--quiet", best[1]], timeout=60)
        if r.returncode != 0:
            return False, "切换失败"
        if best[1] != cur:
            return True, "切到 %s" % best[1][:7]
        return False, "已是最新"
    except Exception as e:  # noqa: BLE001
        return False, "同步异常：%s" % e
    finally:
        CFG["syncing"] = False
        with LOCK:
            STATE["synced"] = time.time()


def sync_loop(interval):
    while True:
        changed, note = mirror_sync()
        with LOCK:
            STATE["note"] = note
            STATE["head"] = head_of(CFG["mirror"])[:7] if CFG["mirror"] else STATE["head"]
            if changed:
                print("[sync] %s · %s" % (time.strftime("%H:%M:%S"), note), flush=True)
        time.sleep(max(20, interval))


# ------------------------------------------------------------------- freshness
def stamp():
    """页面文件的新鲜度：任何一方重建了页面，这个值都会变大。"""
    newest = 0.0
    for p in Path(SERVE_ROOT).rglob("*.html"):
        parts = p.parts
        if ".git" in parts or ".preview" in parts or "node_modules" in parts:
            continue
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if m > newest:
            newest = m
    return newest


BADGE = """<script id="__local_serve_badge" data-built="__BUILT__" data-stamp="__STAMP__" data-head="__HEAD__" data-label="__LABEL__">(function(){
var s=document.currentScript;if(!s)return;
var built=parseFloat(s.dataset.built||'0'),stamp=parseFloat(s.dataset.stamp||'0'),
    head=s.dataset.head||'',label=s.dataset.label||'本地预览';
var host=document.createElement('div');host.id='__lsb_host';
host.style.cssText='position:fixed;right:16px;bottom:16px;z-index:2147483000;font:0/0 a';
var sh=host.attachShadow({mode:'open'});
sh.innerHTML='<style>'+
'*{box-sizing:border-box}'+
'.p{display:flex;align-items:center;gap:7px;padding:7px 12px;border-radius:999px;'+
'background:rgba(255,255,255,.94);border:1px solid rgba(15,23,42,.12);'+
'box-shadow:0 6px 20px -8px rgba(15,23,42,.35);backdrop-filter:blur(8px);'+
'font:500 12px/1.2 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;'+
'color:#475569;cursor:default;transition:.18s ease;opacity:.55}'+
'.p:hover{opacity:1}'+
'.d{width:6px;height:6px;border-radius:50%;background:#22c55e;flex:none}'+
'.s-new{opacity:1;cursor:pointer;border-color:#bfdbfe;background:#eff6ff;color:#1d4ed8}'+
'.s-new .d{background:#2563eb;animation:bt 1.2s infinite}'+
'.s-build .d{background:#f59e0b;animation:bt .8s infinite}'+
'.s-err{border-color:#fecaca;background:#fef2f2;color:#b91c1c}.s-err .d{background:#ef4444}'+
'@keyframes bt{0%,100%{opacity:1}50%{opacity:.25}}'+
'</style><div class="p"><i class="d"></i><span></span></div>';
var btn=sh.querySelector('.p'),txt=sh.querySelector('span');
function hhmm(t){var d=new Date(t*1000);return('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2);}
function idle(){btn.className='p';btn.dataset.k='';txt.textContent=label+' '+hhmm(built);}
idle();
btn.title='本地服务 · 页面生成于 '+new Date(built*1000).toLocaleString('zh-CN',{hour12:false})+(head?' · '+head:'');
btn.addEventListener('click',function(){if(btn.dataset.k==='new'){location.reload();}});
function tick(){
  fetch('/__info',{cache:'no-store'}).then(function(r){return r.json();}).then(function(d){
    if(d.syncing){btn.className='p s-build';txt.textContent='正在同步…';return;}
    if(d.error){btn.className='p s-err';txt.textContent='同步出错';btn.title=d.error;return;}
    if(parseFloat(d.stamp||'0')>stamp+0.5){btn.className='p s-new';btn.dataset.k='new';txt.textContent='有新版本 · 刷新';return;}
    if(btn.dataset.k!=='new'&&btn.className.indexOf('s-')<0)idle();
  }).catch(function(){});
}
setInterval(tick,3000);
if(document.body)document.body.appendChild(host);
else document.addEventListener('DOMContentLoaded',function(){document.body.appendChild(host);});
})();</script>"""


class Handler(SimpleHTTPRequestHandler):
    server_version = "pocket-hub/2.0"

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):
        try:
            text = fmt % args
        except Exception:
            text = " ".join(str(a) for a in args)
        if "/__info" in text or "/__sync" in text:
            return
        sys.stderr.write("%s - %s\n" % (self.address_string(), text))

    def _json(self, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _html_target(self):
        p = Path(self.translate_path(self.path))
        if p.is_dir():
            p = p / "index.html"
        if p.is_file() and p.suffix.lower() in (".html", ".htm"):
            return p
        return None

    def _send_html(self, p):
        raw = p.read_bytes()
        try:
            page_mtime = p.stat().st_mtime
        except OSError:
            page_mtime = time.time()
        badge = (BADGE
                 .replace("__BUILT__", "%.3f" % page_mtime)
                 .replace("__STAMP__", "%.3f" % stamp())
                 .replace("__HEAD__", STATE["head"])
                 .replace("__LABEL__", CFG["label"])).encode()
        i = raw.rfind(b"</body>")
        raw = (raw[:i] + badge + raw[i:]) if i != -1 else (raw + badge)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/__info", "/__info/"):
            info = dict(STATE)
            info["stamp"] = stamp()
            info["root"] = str(SERVE_ROOT)
            info["interval"] = CFG["interval"]
            return self._json(info)
        if path in ("/__sync", "/__sync/"):
            changed, note = mirror_sync(force=True)
            with LOCK:
                STATE["note"] = note
                if CFG["mirror"]:
                    STATE["head"] = head_of(CFG["mirror"])[:7]
            return self._json({"changed": changed, "note": note, "head": STATE["head"]})
        if path == "/favicon.ico":
            f = Path(self.translate_path(self.path))
            if not f.is_file():
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
        p = self._html_target()
        if p is not None and p.exists():
            return self._send_html(p)
        return super().do_GET()

    def do_HEAD(self):
        p = self._html_target()
        if p is not None and p.exists():
            return self._send_html(p)
        return super().do_HEAD()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8810)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--mirror", help="镜像目录（默认模式）：同步最新提交到这里再服务")
    ap.add_argument("--root", help="直接模式：服务指定目录")
    ap.add_argument("--interval", type=int, default=90, help="镜像同步间隔（秒）")
    ap.add_argument("--label", default="本地预览")
    ap.add_argument("--no-badge", action="store_true")
    ap.add_argument("--open", action="store_true")
    args = ap.parse_args()

    global SERVE_ROOT, BADGE
    if args.no_badge:
        BADGE = ""
    CFG["interval"] = args.interval
    CFG["label"] = args.label

    if args.mirror:
        CFG["mirror"] = (REPO / args.mirror).resolve() if not Path(args.mirror).is_absolute() else Path(args.mirror)
        CFG["token"] = keychain_token()
        SERVE_ROOT = CFG["mirror"]
        changed, note = mirror_sync()
        with LOCK:
            STATE["note"] = note
            STATE["head"] = head_of(CFG["mirror"])[:7]
        threading.Thread(target=sync_loop, args=(args.interval,), daemon=True).start()
        mode = "镜像 %s（每 %ds 同步）" % (CFG["mirror"], args.interval)
    else:
        SERVE_ROOT = Path(args.root).resolve() if args.root else REPO
        STATE["head"] = head_of(SERVE_ROOT)[:7]
        mode = "直接服务 %s" % SERVE_ROOT

    url = "http://%s:%d/index.html" % (args.host, args.port)
    print("▸ %s" % url, flush=True)
    print("  %s" % mode, flush=True)
    print("  HEAD %s · %s" % (STATE["head"] or "—", STATE["note"]), flush=True)
    if args.open:
        subprocess.run(["open", url], check=False)
    httpd = ThreadingHTTPServer((args.host, args.port), partial(Handler, directory=str(SERVE_ROOT)))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止", flush=True)


if __name__ == "__main__":
    main()
