# Agent

页面 `agents.html` 由本文件夹生成，**榜单数据每天自动抓**。

## 结构

```
content/agent/
  section.json        板块元信息 + 各块顺序与列映射（榜 / 档案 / 介绍表混排）
  简介.md             ① 简介：说明 + 三条结论 + 档案与表怎么读 + 榜的口径
  榜/                 ② 榜单数据（脚本写，别手改）
    使用量-cli.csv      npm 上周下载量 + 许可 / 地址 / 功能 / 特点
    使用量-ide.csv      VS Code 市场安装量 + 评分 / 地址 / 功能 / 特点
    mcp服务器.csv       Smithery 调用量 + 托管形态 / 认证 / 上架月份
    mcp-star.csv        GitHub star（开源热度）+ 语言 / 许可 / 地址
    生态-mcp仓库.csv    GitHub topic 下的仓库数（按语言拆）
    生态-mcp平台.csv    MCP 平台的上架量
    生态-ide市场.csv    IDE 扩展市场存量
  data/stats.json     抓取时间、来源、样本量（页面上的「更新于」就是它）
  档案.json           办公 Agent 档案：一款一条，手写（选型用，不是抓来的）
  介绍.csv            技能 / 专家 / MCP 的中文说明：54 条，手写
  报告/*.md           ③ 报告：能力栈、协议、评测、风险
```

## 档案与介绍表（手写，和榜分开）

榜是**抓来的数**，档案和介绍表是**编辑判断**，两者不混：

- **`档案.json`**：`items[]` 一款一条，字段 `name / vendor / form / mau / url / what / caps[] / ext / ctx / fit / edge`。
  `edge`（边界）必填——只讲优点的档案没法用来做减法。`mau` 抄自 `榜/办公agent-mau.csv`，
  月活刷新时这里也要跟着改；**其余字段都是判断，不抄抓取数据**。
- **`介绍.csv`**：列 `分组,名称,归属,形式,说明,入口,榜`。`分组` 取 `技能 / 专家 / MCP`，
  页面上的三个 `kind: "table"` 块各用 `where` 筛一组。
  **表里不写星标和调用量**——同一份数字在两处维护，迟早对不上，还对不出是谁抄错了。数字看榜，意思看表。

榜换了人、表没跟上，构建不会报错，但读者会看到「榜上有名字、表里查不到」。所以另外有一个检查：

```bash
python3 tools/check_agent_intro.py     # 有漏返回 1，CI 可以挂在这一步
```

它同时会列出「表里有、榜上没有」的条目——榜会换人，那些留着无害。

## 数据怎么更新

```bash
python3 tools/fetch_agent_stats.py       # 抓一遍，写 榜/ 和 data/stats.json
python3 tools/build_section.py --only agents
```

GitHub Actions 每天 09:23（北京时间）跑同样两条命令，有变化就自己提交。
抓取失败的那一个榜会保留上一次的 CSV，只在 `stats.json` 里记一笔，页面不会空。

## 七个榜的口径（重要）

> 每张卡上，**作者地址**（仓库或上架页）、**许可 / 评分 / 语言 / 托管方式** 都来自接口，
> **功能 / 特点** 两行是手写的（`tools/fetch_agent_stats.py` 顶部的 `CLI_PROFILE` / `VSIX_PROFILE`）。
> 接口给的字段不要写进字典，写进去就会跟数据打架。

| 榜 | 来源 | 口径 | 不能用来做什么 |
| --- | --- | --- | --- |
| 使用量 · CLI | api.npmjs.org | 上周下载次数 | 不代表活跃用户，版本发布与 CI 会重复拉包放大 |
| 使用量 · IDE | VS Code Marketplace | 累计安装量 | 卸载不扣减，老插件天然占优 |
| MCP 服务器 · 调用量 | api.smithery.ai | 平台记录的 `useCount`，取默认排序前 50 位的前 15 | 不是全网排名，跨平台不可比 |
| MCP 服务器 · 开源热度 | GitHub Search API | star 数，只取名字带 mcp 且非教程/清单/框架的仓库 | 收藏不是使用；标签被泛 AI 项目滥用，会漏个别服务器 |
| MCP 仓库 · 按语言 | GitHub Search API | `topic:mcp-server` 下的公开仓库数，按主语言拆 | 话题靠作者自贴，不是所有 MCP 项目 |
| MCP 平台 · 上架量 | api.smithery.ai | 平台登记的服务器条数 | 不是全网数量，不能和仓库数相减 |
| IDE 市场 · 存量 | Marketplace / open-vsx.org | 各市场自己报的扩展总数 | 不是使用量，两边可能重复上架 |

**生态的三张表是刻意拆开的**：仓库数、上架数、扩展数是三种口径，
加在一起没有任何含义。谁想把它们塞回一张表，就是在造一个不存在的总量。

## 累计值榜的门槛

安装量 / 星标 / 调用量是累计值，页面想做的是「谁在涨」。但差值的信噪比取决于历史长度：
只有一两天快照时，差值等于「两次抓取之间涨了多少」，排序会被抖动带跑（74 M 装的
Copilot 会掉到第四）。所以 `assets/js/board.js` 里设了 `STOCK_MIN_DAYS = 7`：
历史不够 7 天就按累计值排、并在说明行写明原因；攒够之后自动切成「日均新增」。
这段逻辑在抓取脚本之外，改判据只改那一个常量。

## 加人或删人

改 `tools/fetch_agent_stats.py` 顶部的 `CLI` / `VSIX` 列表，**同时在
`CLI_PROFILE` / `VSIX_PROFILE` 里给一行「功能 / 特点」**——没有这一行，卡片上就是空的。
然后重新抓一次，名字按数值自动排位，不用手工改 CSV。

地址优先取 npm 的 `repository`、VS Code 市场的 `Links.Source`；两者都没有时，
npm 包回落到 `CLI_HOME` 里手工补的地址，插件回落到自己的上架页。
