#!/usr/bin/env bash
# 本地中枢：一个链接，永远是最新的那份（每 90 秒同步一次，不用等 Pages 部署）
#
#   ./tools/serve.sh            # 起中枢并打开首页（默认 8810，镜像目录 ../live-mirror）
#   ./tools/serve.sh agents.html# 起中枢，直接开某一页
#   ./tools/serve.sh --sync     # 立刻同步一次（不等下一轮）
#   ./tools/serve.sh --local    # 不镜像，直接服务当前工作副本
#   ./tools/serve.sh --install  # 装成常驻（LaunchAgent，重启后仍在）
#   ./tools/serve.sh --stop     # 停（并卸载常驻）
#   ./tools/serve.sh --status   # 看状态
#   ./tools/serve.sh --log      # 跟着看同步日志
#
# 常驻方式：macOS LaunchAgent（KeepAlive，崩了自动拉起，重启后仍在）。
# 从终端里跑一次就会装上；沙箱里 launchctl 会被拒，那时退回后台进程。
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
PORT="${PORT:-8810}"
LABEL_ID="com.pocket.localpreview"
PLIST="${HOME}/Library/LaunchAgents/${LABEL_ID}.plist"
PY="/usr/bin/python3"
LOG="/tmp/pocket-serve-${PORT}.log"
PIDFILE="/tmp/pocket-serve-${PORT}.pid"
URL="http://127.0.0.1:${PORT}"
UID_NUM="$(id -u)"
MIRROR="$(cd .. && pwd)/live-mirror"

stop_server() {
  launchctl bootout "gui/${UID_NUM}/${LABEL_ID}" 2>/dev/null || true
  rm -f "${PLIST}"
  P="$(lsof -ti tcp:${PORT} 2>/dev/null || true)"
  [ -n "${P}" ] && kill ${P} 2>/dev/null || true
  sleep 0.4
  P="$(lsof -ti tcp:${PORT} 2>/dev/null || true)"
  [ -n "${P}" ] && kill -9 ${P} 2>/dev/null || true
  rm -f "${PIDFILE}"
  echo "已停止本地中枢"
}

case "${1:-}" in
  --stop) stop_server; exit 0 ;;
  --sync)
    curl -fs --max-time 120 "${URL}/__sync" && echo || { echo "服务没在跑，先 ./tools/serve.sh"; exit 1; }
    exit 0 ;;
  --status)
    launchctl print "gui/${UID_NUM}/${LABEL_ID}" 2>/dev/null | sed -n '1,4p' || echo "未安装常驻（LaunchAgent 不存在）"
    curl -fs --max-time 3 "${URL}/__info" 2>/dev/null && echo || echo "端口 ${PORT} 没有响应"
    exit 0 ;;
  --log) tail -f "${LOG}" ;;
  -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

FORCE=0
[ "${1:-}" = "--install" ] && FORCE=1

MODE_ARGS=(--mirror "${MIRROR}" --label "本地预览")
PATH_ARG="index.html"
case "${1:-}" in
  --local) MODE_ARGS=(--root "${ROOT}" --label "本地工作副本") ;;
  --install) : ;;
  "") : ;;
  *) PATH_ARG="$1" ;;
esac

if [ "${FORCE}" = "1" ]; then
  stop_server >/dev/null
fi

if curl -fs -o /dev/null --max-time 1 "${URL}/__info" 2>/dev/null; then
  echo "中枢已在跑（${URL}），直接复用"
else
  P="$(lsof -ti tcp:${PORT} 2>/dev/null || true)"
  if [ -n "${P}" ]; then
    echo "端口 ${PORT} 被 ${P} 占着，先清掉"
    kill ${P} 2>/dev/null || true; sleep 0.6
  fi

  mkdir -p "${HOME}/Library/LaunchAgents"
  cat >"${PLIST}" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${LABEL_ID}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PY}</string>
    <string>${ROOT}/tools/serve.py</string>
    <string>--port</string><string>${PORT}</string>
    <string>${MODE_ARGS[0]}</string><string>${MODE_ARGS[1]}</string>
    <string>--label</string><string>${MODE_ARGS[3]}</string>
  </array>
  <key>WorkingDirectory</key><string>${ROOT}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>${LOG}</string>
  <key>StandardErrorPath</key><string>${LOG}</string>
</dict>
</plist>
PLIST_EOF

  : >"${LOG}"
  launchctl bootout "gui/${UID_NUM}/${LABEL_ID}" 2>/dev/null || true
  if launchctl bootstrap "gui/${UID_NUM}" "${PLIST}" 2>/dev/null; then
    echo "已装成常驻服务（LaunchAgent，崩了自动拉起）"
  else
    echo "launchctl 在沙箱里被拒，先用后台进程顶着（想重启后还在，自己在终端跑一次本脚本）"
    nohup "${PY}" "${ROOT}/tools/serve.py" --port "${PORT}" "${MODE_ARGS[@]}" >>"${LOG}" 2>&1 &
    echo $! >"${PIDFILE}"
  fi

  for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
    sleep 0.5
    curl -fs -o /dev/null "${URL}/__info" 2>/dev/null && break
  done
  if ! curl -fs -o /dev/null "${URL}/__info" 2>/dev/null; then
    echo "启动失败，日志："; tail -20 "${LOG}"; exit 1
  fi
fi

echo "▸ ${URL}/${PATH_ARG}"
echo "  全站入口 ${URL}/index.html"
echo "  镜像 ${MIRROR}（每 90 秒同步最新提交；别的会话推上去几分钟内出现）"
echo "  立刻同步 ./tools/serve.sh --sync　停服务 ./tools/serve.sh --stop"
command -v open >/dev/null && open "${URL}/${PATH_ARG}" || true
