"""站点外壳的公共件：页面工具条 + 静态资源指纹。

三个生成器（build_section / research / build_pages）都往页面上挂同一条工具条，
所以它只能有一份实现 —— 否则改一次漏一处，下一版就出现两条长得不一样的栏。

约定：
  * 工具条的配色在 assets/css/pagebar.css 里（--pb-*），与皮肤无关；
  * 皮肤令牌在 assets/css/skin.css 里，排在页面自己的样式之后；
  * skinboot.js 必须在 <head> 里同步执行（先挂 data-skin，避免闪一下默认皮）；
  * pagebar.js 的 defer 版放页尾。
"""

from __future__ import annotations

import hashlib
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def asset(name: str) -> str:
    """给静态资源带上内容指纹。

    GitHub Pages 按路径缓存，改了 CSS / JS 不加参数，回访的人会继续用旧的，
    看到的就是「DOM 更新了、样式没更新」的错位。
    """
    try:
        h = hashlib.md5((ROOT / "assets" / name).read_bytes()).hexdigest()[:8]
    except OSError:
        return "assets/" + name
    return "assets/%s?v=%s" % (name, h)


PB_ICON = {
    "theme": '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4.4"/>'
             '<path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4'
             'M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"/></svg>',
    "reload": '<svg viewBox="0 0 24 24"><path d="M20 12a8 8 0 1 1-2.6-5.9"/>'
              '<path d="M20 4.5V10h-5.5"/></svg>',
    "setup": '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/>'
             '<path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1'
             'a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1'
             'a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1'
             'a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1'
             'a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1'
             'a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1'
             'a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1'
             'a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1'
             'a1.6 1.6 0 0 0-1.5 1z"/></svg>',
    "search": '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.4"/>'
              '<path d="M15.8 15.8 20 20"/></svg>',
}


def pbar_html(title: str, sum_html: str = "", title_en: str = "") -> str:
    """标题 · 摘要 —— 右侧 搜索 / 中英 / 深浅 / 刷新 / 外观设置。

    标题用 <span> 不用 <h1>：板块页自己已经有 <h1>，这里再放一个就有两个主标题。

    搜索与语言这两颗按钮不带「当前状态」的语义，只开面板：面板由
    assets/js/search.js 与 i18n.js 自己建，按钮上只需要一个入口。
    """
    return ('<div class="pbar"><div class="pb-in">\n'
            '  <span class="pb-t"%s>%s</span>\n'
            '  <div class="pb-sum">%s</div>\n'
            '  <div class="pb-sp"></div>\n'
            '  <button class="pb-i" data-pb="search" type="button" title="搜索全站（⌘K）" '
            'aria-label="搜索全站" data-en-title="Search the site (⌘K)" '
            'data-en-aria="Search the site">%s</button>\n'
            '  <button class="pb-i pb-lang" data-pb="lang" type="button" title="Switch to English" '
            'aria-label="切换语言" aria-pressed="false">中</button>\n'
            '  <button class="pb-i" data-pb="theme" type="button" title="切换深浅色" '
            'aria-label="切换深浅色" data-en-title="Toggle light / dark" '
            'data-en-aria="Toggle light and dark">%s</button>\n'
            '  <button class="pb-i" data-pb="reload" type="button" title="刷新这一页" '
            'aria-label="刷新这一页" data-en-title="Reload this page" '
            'data-en-aria="Reload this page">%s</button>\n'
            '  <button class="pb-i" data-pb="setup" type="button" title="外观设置" '
            'aria-label="外观设置" data-en-title="Appearance" data-en-aria="Appearance settings" '
            'aria-haspopup="dialog" aria-expanded="false">%s</button>\n'
            '</div></div>'
            % (' data-en="%s"' % title_en if title_en else "", title, sum_html,
               PB_ICON["search"], PB_ICON["theme"], PB_ICON["reload"], PB_ICON["setup"]))


def head_assets(prefix: str = "") -> str:
    """<head> 里的几行：先挂皮肤，再叠皮肤令牌与工具条样式。

    顺序不能反：skinboot 要在首帧前跑完，skin.css 要排在页面自己的样式之后
    （属性选择器压变量），pagebar.css 最后；搜索与语言是工具条的延伸，
    排在它们之后，保证能盖住 --pb-* 的默认值。
    """
    return "\n".join([
        '<script src="%s%s"></script>' % (prefix, asset("js/skinboot.js")),
        '<link rel="stylesheet" href="%s%s">' % (prefix, asset("css/skin.css")),
        '<link rel="stylesheet" href="%s%s">' % (prefix, asset("css/pagebar.css")),
        '<link rel="stylesheet" href="%s%s">' % (prefix, asset("css/search.css")),
        '<link rel="stylesheet" href="%s%s">' % (prefix, asset("css/i18n.css")),
    ])


def foot_assets(prefix: str = "") -> str:
    """页尾三段：工具条行为 → 全站搜索 → 中英切换。

    后两个各自完全独立（自己的 CSS、自己的 DOM），任何一个加载失败都不影响
    页面本身，所以不打进 pagebar.js —— 那个文件所有页面都依赖，不该为两个
    可选功能变重。
    """
    return "\n".join([
        '<script src="%s%s" defer></script>' % (prefix, asset("js/pagebar.js")),
        '<script src="%s%s" defer></script>' % (prefix, asset("js/search.js")),
        '<script src="%s%s" defer></script>' % (prefix, asset("js/i18n.js")),
    ])
