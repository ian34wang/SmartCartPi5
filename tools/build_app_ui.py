"""tools/build_app_ui.py

組裝腳本：把 design-cart-ui/*.dc.html（畫布用的視覺稿，字級已經是使用者確認
過的版本）轉成 ui/templates/index.html——一個真的可以跟 CartStateMachine/
DBManager 互動的單頁應用（SPA），而不是靜態範例資料。

用法：
    python3 tools/build_app_ui.py

重要：`ui/templates/index.html` 是這支腳本「產生」出來的，不要直接手改那個
檔案——下次重跑就會被蓋掉。所有前端行為（JS）、共用樣式、開發面板的修改都要
改在這支腳本的 TEMPLATE 字串裡；各畫面的視覺樣式則改 design-cart-ui/*.dc.html
之後重跑本腳本。

做法：
  1. 每個畫面的 <style> 內容，選擇器全部加上 #screen-<id> 前綴（body 規則變
     成該畫面容器本身的樣式），避免 14 份原本各自獨立的 CSS 混在同一頁時互
     相污染 class 名稱。
  2. 每個畫面的內容，做少量針對性補丁：把原本示範用的假資料容器換成有 id
     的空容器（交給 JS render() 動態填）、把按鈕/選項加上 onclick 呼叫
     Python 後端（pywebview js_api）。
  3. 組合成一份 index.html，外加共用的頂部退出/開發工具列、底部導覽事件代
     理、render() 邏輯。

本檔案裡的「補丁」(PATCHERS) 是跟目前畫面結構綁定的，如果之後線框稿的 HTML
結構整個改了（不只是數值調整），補丁要跟著更新——補丁找不到目標字串時大多會
安靜地什麼都不做（`str.replace` 的特性），所以改完一定要實際跑一次、開畫面確
認，不要只看腳本沒報錯就當成功。
"""
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = _REPO_ROOT / "design-cart-ui"
OUT_PATH = _REPO_ROOT / "ui" / "templates" / "index.html"

SCREENS = [
    ("Main.dc.html", "main"),
    ("Login.dc.html", "login"),
    ("LoadingProfile.dc.html", "loading_profile"),
    ("Allergens.dc.html", "allergens"),
    ("Diet.dc.html", "diet"),
    ("Religion.dc.html", "religion"),
    ("Budget.dc.html", "budget"),
    ("Shopping.dc.html", "shopping"),
    # 2026-11-30：搜尋頁（全庫）沒有自己的設計稿，借用找貨頁的樣式（搜尋列、區塊標題、底部導覽）
    ("Navigation.dc.html", "search"),
    ("Navigation.dc.html", "navigation"),
    ("Promotions.dc.html", "promotions"),
    ("Profile.dc.html", "profile"),
    ("WeightAlert.dc.html", "weight_alert"),
    ("Checkout.dc.html", "checkout"),
    ("ExitConfirm.dc.html", "exit_confirm"),
]


def extract(fname):
    raw = (SRC_DIR / fname).read_text(encoding="utf-8")
    style = re.search(r"<style>(.*?)</style>", raw, re.S).group(1)
    body = re.search(r"</helmet>(.*?)</x-dc>", raw, re.S).group(1).strip()
    return style, body


def scope_css(css_text, screen_id):
    # 原本用「一行一條規則」的假設逐行掃描，但來源檔案裡 body{...} 是跨多行
    # 寫的（margin/width/height/... 各佔一行），逐行掃描下每一行都對不上
    # `selector { decls }` 這個單行 pattern，導致整條 body 規則（含
    # flex-direction:column、背景色、外框）被靜靜地丟掉——唯一的痕跡是排版
    # 變成預設的橫向 flex，画面看起來從左到右而不是由上到下。改成先用
    # DOTALL 抓出完整的 `selector { decls }` 區塊（decls 本身允許跨行），
    # 不再依賴「規則要在同一行」這個原本就不成立的假設。
    out = []
    css_text = re.sub(r"@import[^;]*;", "", css_text)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css_text, re.S):
        selectors, decls = m.group(1).strip(), m.group(2).strip()
        if not selectors:
            continue
        parts = [s.strip() for s in selectors.split(",")]
        if parts == ["body"]:
            decls2 = re.sub(r"display\s*:\s*flex\s*;?", "", decls)
            out.append(f"#screen-{screen_id} {{ {decls2} }}")
            continue
        if parts == ["*"]:
            continue
        scoped = ", ".join(f"#screen-{screen_id} {p}" for p in parts)
        out.append(f"{scoped} {{ {decls} }}")
    return "\n".join(out)


def patch_nth_open_tags(html, tag_pattern, injections):
    it = iter(injections)

    def repl(m):
        tag = m.group(0)
        try:
            inject = next(it)
        except StopIteration:
            return tag
        return tag[:-1] + " " + inject + ">"

    return re.sub(tag_pattern, repl, html)


def remove_balanced_div(html, start_marker, count=1):
    r"""移除從 `start_marker`（例如 '<div class="pending-box">'）開始、一路配
    對到它自己真正的結束 `</div>` 為止的整段內容（含頭尾標籤本身），用「數
    開合標籤層數」而不是固定寫死「後面跟著幾個 `</div>`」——原本
    `patch_shopping()` 是用 `r'...</div>\s*</div>\s*</div>'` 這種寫死三層
    的 regex 來抓 pending-box 的結尾，但 pending-box 裡面的巢狀 div 層數其
    實是四層（一個沒有 class 的 plain <div> 包在 warn-box 裡面），少算一層
    導致連 pending-box 外面那層 .section 的結束標籤都被一起吃掉、後面所有
    畫面的 DOM 巢狀從此全部錯位一層（視覺上的症狀是底部導覽列「消失」，
    其實是整個 flex 容器巢狀被打亂，不是真的不見）。這支函式改成真的照標
    籤配對算層數，不管裡面巢狀幾層都能抓對真正的結尾。
    """
    for _ in range(count):
        start = html.find(start_marker)
        if start == -1:
            raise ValueError(f"remove_balanced_div: 找不到起始標記 {start_marker!r}")
        pos = start + len(start_marker)
        depth = 1  # start_marker 本身就是一個還沒關閉的 <div ...>
        while depth > 0:
            next_open = html.find("<div", pos)
            next_close = html.find("</div>", pos)
            if next_close == -1:
                raise ValueError("remove_balanced_div: 標籤沒有配對完整，找不到足夠的 </div>")
            if next_open != -1 and next_open < next_close:
                depth += 1
                pos = next_open + len("<div")
            else:
                depth -= 1
                pos = next_close + len("</div>")
        html = html[:start] + html[pos:]
    return html


def must_replace(html, old, new, count=1):
    """跟 str.replace 一樣，但目標字串出現次數不對就直接報錯。

    舊的補丁用 str.replace，找不到目標時安靜地什麼都不做（見檔案開頭的說明）；
    2026-10-28 之後新增的補丁一律用這個，設計稿改了結構會在建置時就炸出來，
    不會等到實機上才發現按鈕沒接上。
    """
    n = html.count(old)
    if n != count:
        raise ValueError(f"must_replace: 預期找到 {count} 次，實際 {n} 次：{old[:60]!r}")
    return html.replace(old, new)


def replace_balanced_div(html, start_marker, new):
    """把從 start_marker 開始、配對到它自己結尾的整個 <div> 換成 new。"""
    start = html.find(start_marker)
    if start == -1:
        raise ValueError(f"replace_balanced_div: 找不到起始標記 {start_marker!r}")
    rest = remove_balanced_div(html[start:], start_marker)
    return html[:start] + new + rest


_NAV_TABS = ['data-tab="shopping"', 'data-tab="navigation"', 'data-tab="promotions"',
             'data-tab="profile"', 'data-tab="checkout"']


# ----------------------------------------------------------------------
# 每個畫面的針對性補丁
# ----------------------------------------------------------------------
def patch_main(body):
    body = body.replace(
        '<button class="btn-big">',
        '<button class="btn-big" onclick="APP.callApi(\'go_to_login\')">',
    )
    return body


def patch_login(body):
    body = body.replace(
        '<button class="btn-dashed">以訪客身份繼續（暫不登入）</button>',
        '<button class="btn-dashed" onclick="APP.callApi(\'continue_as_guest\')">以訪客身份繼續（暫不登入）</button>',
    )
    # 原本這裡有一個「手動輸入會員代碼」的開發測試輸入框。拿掉了：登入的唯一
    # 路徑就是刷實體會員條碼（evdev 直接收，見 drivers/barcode_scanner.py），
    # 沒有會員卡的人走下面既有的「以訪客身份繼續」。留一個打字入口等於又多一
    # 條旁路，而且它會在掃描器其實沒接上的時候讓畫面看起來一切正常。
    err_block = '<div id="f-login-error" style="color:#b00020;font-size:16px;min-height:22px;"></div>'
    body = body.replace('<div class="divider-text">或</div>', err_block + '<div class="divider-text">或</div>')
    return body


def patch_loading_profile(body):
    body = re.sub(r'\s*<span class="badge-new">.*?</span>', "", body, flags=re.S)
    body = body.replace(
        "歡迎回來，王小明",
        '歡迎回來，<span id="f-loading-member-name">會員</span>',
    )
    body = body.replace(
        '<div class="branch-cta">確認並開始購物 →</div>',
        '<div class="branch-cta" onclick="APP.callApi(\'loading_profile_choice\',\'A\')">確認並開始購物 →</div>',
    )
    body = body.replace(
        '<div class="branch-cta">開始設定 →</div>',
        '<div class="branch-cta" onclick="APP.callApi(\'loading_profile_choice\',\'B\')">開始設定 →</div>',
    )
    # 檢查清單改成依資料庫裡真的有沒有已儲存的設定動態產生（render() 填）
    body = replace_balanced_div(body, '<div class="checklist">',
                                '<div class="checklist" id="f-loading-checklist"></div>')
    # 常購清單還沒有做，標題不要宣稱找得到
    body = must_replace(body, "情況 A：找到已儲存的過敏原設定／常購清單", "情況 A：找到已儲存的偏好設定")
    body = must_replace(body, '<div class="branch">\n      <div class="branch-title">情況 A',
                        '<div class="branch" id="f-branch-a">\n      <div class="branch-title">情況 A')
    return body


def patch_allergens(body):
    names = ["堅果類", "甲殼類", "芒果", "花生", "牛奶／羊奶", "蛋", "芝麻", "含麩質穀物", "大豆", "魚類", "亞硫酸鹽", "都沒有"]
    injs = [f"data-name=\"{n}\" onclick=\"APP.wizardToggle('allergens','{n}')\"" for n in names]
    body = patch_nth_open_tags(body, r'<div class="chip( selected)?">', injs)
    body = body.replace(
        '<div class="skip-link">跳過此步驟</div>',
        '<div class="skip-link" onclick="APP.callApi(\'wizard_goto\',\'diet\')">跳過此步驟</div>',
    )
    body = body.replace(
        '<div class="btn">上一步</div>',
        '<div class="btn" onclick="APP.callApi(\'wizard_goto\',\'login\')">上一步</div>',
    )
    body = body.replace(
        '<div class="btn btn-primary">下一步：葷素習慣 →</div>',
        '<div class="btn btn-primary" onclick="APP.callApi(\'wizard_goto\',\'diet\')">下一步：葷素習慣 →</div>',
    )
    return body


def patch_diet(body):
    values = ["無特別素食習慣", "全素（純素）", "蛋奶素", "奶素", "蛋素", "五辛素（植物五辛素）", "鍋邊素（可接受海鮮／肉湯）"]
    injs = [f"data-value=\"{v}\" onclick=\"APP.wizardSetDiet('{v}')\"" for v in values]
    body = patch_nth_open_tags(body, r'<div class="radio-row( selected)?">', injs)
    body = body.replace(
        '<div class="skip-link">跳過此步驟</div>',
        '<div class="skip-link" onclick="APP.callApi(\'wizard_goto\',\'religion\')">跳過此步驟</div>',
    )
    body = body.replace(
        '<div class="btn">上一步</div>',
        '<div class="btn" onclick="APP.callApi(\'wizard_goto\',\'allergens\')">上一步</div>',
    )
    body = body.replace(
        '<div class="btn btn-primary">下一步：宗教飲食 →</div>',
        '<div class="btn btn-primary" onclick="APP.callApi(\'wizard_goto\',\'religion\')">下一步：宗教飲食 →</div>',
    )
    return body


def patch_religion(body):
    names = ["無特別宗教飲食規範", "伊斯蘭教（清真／Halal）", "印度教", "台灣民俗不食牛"]
    injs = [f"data-name=\"{n}\" onclick=\"APP.wizardToggle('religion','{n}')\"" for n in names]
    body = patch_nth_open_tags(body, r'<div class="chip-row( selected)?">', injs)
    body = body.replace(
        '<div class="skip-link">跳過此步驟</div>',
        '<div class="skip-link" onclick="APP.callApi(\'wizard_goto\',\'budget\')">跳過此步驟</div>',
    )
    body = body.replace(
        '<div class="btn">上一步</div>',
        '<div class="btn" onclick="APP.callApi(\'wizard_goto\',\'diet\')">上一步</div>',
    )
    body = body.replace(
        '<div class="btn btn-primary">完成，下一步：本次預算 →</div>',
        '<div class="btn btn-primary" onclick="APP.callApi(\'wizard_goto\',\'budget\')">完成，下一步：本次預算 →</div>',
    )
    return body


def patch_budget(body):
    values = ["500", "1000", "1500", "unlimited"]
    injs = [f"data-value=\"{v}\" onclick=\"APP.budgetPick('{v}')\"" for v in values]
    body = patch_nth_open_tags(body, r'<div class="opt( opt-selected)?">', injs)
    body = body.replace(
        '<div class="custom-input">$ ____</div>',
        '<input id="f-budget-custom" class="custom-input" type="number" placeholder="輸入金額" '
        'style="border:2px dashed #1a1a1a;background:#fff;font:inherit;text-align:center;color:#1a1a1a;" '
        "oninput=\"APP.budgetPick(this.value)\">",
    )
    body = body.replace(
        '<div class="btn">上一步</div>',
        '<div class="btn" onclick="APP.callApi(\'wizard_goto\',\'religion\')">上一步</div>',
    )
    body = body.replace(
        '<div class="btn btn-primary">開始購物 →</div>',
        '<div class="btn btn-primary" onclick="APP.confirmBudget()">開始購物 →</div>',
    )
    return body


def patch_shopping(body):
    body = body.replace(
        '<span>王小明　總額 = $520 ／ 預算 = $1000</span>',
        '<span id="f-shop-header"></span>',
    )
    body = body.replace(
        '<div class="progress-fill"></div>',
        '<div class="progress-fill" id="f-progress-fill" style="width:0%;"></div>',
    )
    body = body.replace("<span>52% 已使用</span>", '<span id="f-progress-pct"></span>')
    body = body.replace("<span>購物車 = 3 件</span>", '<span id="f-cart-count-line"></span>')
    # 2026-11-30：購物頁 = 掃碼 + 購物清單 + 購物車內，右下角結帳鈕（確認後鎖定結帳）
    body = must_replace(body, '<div class="section" style="flex:1; min-height:0; overflow:hidden;">\n    <div class="section-title">已選商品清單</div>',
                        '<div class="section">\n'
                        '    <div class="section-title">購物清單<span class="title-sub" id="f-list-summary"></span></div>\n'
                        '    <div id="f-list-items"></div>\n'
                        '    <div class="list-actions">'
                        '<button class="act-btn" onclick="APP.callApi(\'list_clear_done\')">清掉已放齊的</button>'
                        '<button class="act-btn" onclick="APP.showTab(\'search\')">＋ 從搜尋加入</button></div>\n'
                        '  </div>\n'
                        '  <div class="section">\n    <div class="section-title">購物車內</div>')
    body = must_replace(body, '<div class="bottomnav">',
                        '<div class="checkout-bar"><span id="f-checkout-sum"></span>'
                        '<button class="checkout-btn" onclick="APP.askCheckout()">結帳 →</button></div>\n<div class="bottomnav">')

    # 感測器狀態文字改成有 id 的空容器，交給 render() 依真實 payload 填——設計
    # 稿裡是寫死的「感測器正常」，實機上不管有沒有秤重資料都顯示正常，會蓋掉
    # 「掃碼被拒絕是因為根本沒有秤重讀數」這個最關鍵的線索。
    body = body.replace(
        "      感測器正常\n",
        '      <span id="f-sensor-text">感測器正常</span>\n',
    )

    body = body.replace(
        '<div class="hint-line">系統自動判斷：先掃碼再放入＝加入；先拿出再掃碼＝移除；拿取後忘記掃碼會逾時警示</div>',
        '<div class="hint-line">系統自動判斷：先掃碼再放入＝加入；先拿出再掃碼＝移除；拿取後忘記掃碼會逾時警示</div>\n'
        '<div id="f-pending-box-wrap"></div>',
    )
    # 移除整段原本示範用的 pending-box（改由 JS 依真實 session 動態產生，含/不含都可能）——
    # 用配對層數的方式抓真正的結尾，不要用寫死幾層 </div> 的 regex（原因見
    # remove_balanced_div() 的說明）。
    body = remove_balanced_div(body, '<div class="pending-box">')

    body = re.sub(
        r'<div class="item-row">.*?</div>\s*<div class="item-row">.*?</div>\s*<div class="item-row">.*?</div>',
        '<div id="f-cart-items"></div><div id="f-cart-discounts"></div>',
        body,
        flags=re.S,
    )
    body = patch_nth_open_tags(
        body,
        r'<div class="navitem( active)?( nav-badge)?">',
        [
            'data-tab="shopping"',
            'data-tab="navigation"',
            'data-tab="promotions"',
            'data-tab="profile"',
            'data-tab="checkout"',
        ],
    )
    return body


def patch_navigation(body):
    # 2026-11-30：導航只從搜尋頁／清單的「導航」按鈕啟動；這一頁顯示「正在導航到 ○○」與取消鈕。
    # 店面平面圖（core/store/layout.py）、路線、說明文字由 render() 依 payload.nav 畫。
    body = replace_balanced_div(body, '<div class="searchbar">',
                                '<div class="searchbar">\n  <div class="nav-title" id="f-nav-title"></div>\n'
                                '  <button class="close-btn" id="f-nav-cancel" onclick="APP.cancelNav()">✕ 取消導航</button>\n</div>')
    body = replace_balanced_div(
        body, '<div class="section">',
        '<div class="section">\n  <div class="section-title">目前導航路徑指引</div>\n'
        '  <div id="f-nav-info"></div>\n'
        '  <div class="nav-pos"><span id="f-nav-pos"></span>'
        '<button class="nav-anchor-btn" onclick="APP.callApi(\'anchor_here\')">我在定位點</button></div>\n</div>')
    body = must_replace(body, "賣場平面圖（最短路徑）", "賣場平面圖")
    body = replace_balanced_div(body, '<div class="map-box">', '<div class="map-box" id="f-nav-map"></div>')
    body = patch_nth_open_tags(
        body,
        r'<div class="navitem( active)?( nav-badge)?">',
        [
            'data-tab="shopping"',
            'data-tab="navigation"',
            'data-tab="promotions"',
            'data-tab="profile"',
            'data-tab="checkout"',
        ],
    )
    return body


def patch_promotions(body):
    body = body.replace(
        '<button class="back-btn">← 返回購物車</button>',
        '<button class="back-btn" onclick="APP.showTab(\'shopping\')">← 返回購物車</button>',
    )
    # 2026-11-30：上方三個分頁 [ 個人推薦 ][ AI 助理 ][ 促銷活動 ]，內容由 render() 依 payload.promotions 產生
    body = must_replace(body, "即時專屬優惠與綠色惜食推薦", "優惠")
    body = body.replace('<button class="back-btn" onclick="APP.showTab(\'shopping\')">← 返回購物車</button>', '')
    body = replace_balanced_div(
        body, '<div class="cards">',
        '<div class="promo-tabs">'
        '<div class="promo-tab" data-ptab="personal" onclick="APP.promoTab(\'personal\')">個人推薦</div>'
        '<div class="promo-tab" data-ptab="ai" onclick="APP.promoTab(\'ai\')">AI 助理</div>'
        '<div class="promo-tab" data-ptab="events" onclick="APP.promoTab(\'events\')">促銷活動</div></div>\n'
        '<div class="cards" id="f-promo-cards" style="overflow:auto;"></div>\n'
        # AI 助理分頁是固定的版面（輸入框、注音鍵盤不能每次推送都重畫），只有對話區由 render() 更新
        '<div class="ai-panel" id="f-ai-panel" hidden>'
        '<div class="ai-msgs" id="f-ai-msgs"></div>'
        '<div class="ai-foot"><div class="ai-quick" id="f-ai-quick"></div>'
        '<div class="ai-input"><input id="f-ai-q" class="ai-field" type="text" inputmode="none" placeholder="問問 AI…" autocomplete="off">'
        '<button class="act-btn primary" onclick="APP.aiSend()">送出</button></div></div>'
        '<div class="kbd" id="f-ai-kbd" hidden></div></div>')
    body = patch_nth_open_tags(
        body,
        r'<div class="navitem( active)?( nav-badge)?">',
        [
            'data-tab="shopping"',
            'data-tab="navigation"',
            'data-tab="promotions"',
            'data-tab="profile"',
            'data-tab="checkout"',
        ],
    )
    return body


def patch_weight_alert(body):
    body = re.sub(
        r'<div class="facts">.*?</div>\s*(?=<div class="steps">)',
        '<div class="facts" id="f-wa-facts"></div>\n  ',
        body,
        flags=re.S,
    )
    body = body.replace(
        '<button class="btn">重新感應商品</button>',
        '<button class="btn" onclick="APP.callApi(\'retry_weight\')">重新感應商品</button>',
    )
    body = body.replace(
        '<button class="btn btn-primary">放棄此次動作</button>',
        '<button class="btn btn-primary" onclick="APP.callApi(\'void_pending\')">放棄此次動作</button>',
    )
    # 重新校準歸零＝接受目前重量為正確基準，只送出申請，店員刷工作證才生效
    body = must_replace(
        body,
        '<button class="btn btn-dashed">重新校準歸零</button>',
        '<button class="btn btn-dashed" onclick="APP.callApi(\'request_rezero\')">重新校準歸零</button>',
    )
    body = must_replace(
        body,
        '<button class="btn btn-dashed">呼叫店員協助</button>\n  </div>',
        '<button class="btn btn-dashed" onclick="APP.callApi(\'request_assistance\',\'weight_alert\')">呼叫店員協助</button>\n  </div>\n'
        '  <div id="f-wa-staff" style="font-size:18px;font-weight:700;margin-top:10px;"></div>',
    )
    return body


def patch_checkout(body):
    body = re.sub(
        r'<div class="item-row">.*?</div>\s*<div class="item-row">.*?</div>',
        '<div id="f-co-items"></div>',
        body,
        flags=re.S,
        count=1,
    )
    body = re.sub(
        r'<div class="totals">.*?</div>\s*(?=</div>\s*<div class="section")',
        '<div class="totals" id="f-co-totals"></div>\n',
        body,
        flags=re.S,
    )
    body = must_replace(
        body,
        '<button class="back-btn">✕ 返回繼續選購</button>',
        '<button class="back-btn" onclick="APP.callApi(\'unlock_checkout\')">✕ 返回繼續選購</button>',
    )
    body = body.replace(
        '<div class="pay-btn selected">LINE Pay</div>',
        '<div class="pay-btn selected" onclick="APP.selectPay(this)">LINE Pay</div>',
    )
    body = body.replace(
        '<div class="pay-btn">信用卡支付</div>',
        '<div class="pay-btn" onclick="APP.selectPay(this)">信用卡支付</div>',
    )
    body = must_replace(
        body,
        '<button class="btn-primary">確認付款，推車直接離場</button>',
        '<button class="btn-primary" onclick="APP.confirmPayment()">確認付款，推車直接離場</button>',
    )
    # 2026-11-30：結帳頁是鎖定狀態，不給導覽列（以前可以從這裡跳去別的分頁，購物車還鎖著，刷條碼一直被拒）。
    # 要回去只能按「返回繼續選購」（狀態機解除鎖定）。
    body = replace_balanced_div(body, '<div class="bottomnav">', '')
    body = patch_nth_open_tags(
        body,
        r'<div class="navitem( active)?( nav-badge)?">',
        [
            'data-tab="shopping"',
            'data-tab="navigation"',
            'data-tab="promotions"',
            'data-tab="profile"',
            'data-tab="checkout"',
        ],
    )
    return body


def patch_exit_confirm(body):
    body = re.sub(r'\s*<span class="badge-new">.*?</span>', "", body, flags=re.S)
    body = body.replace(
        "應付金額 $380 已成功扣款",
        '<span id="f-exit-amount">應付金額已成功扣款</span>',
    )
    body = body.replace('<div class="timer-count">02:57</div>', '<div class="timer-count" id="f-exit-timer">--:--</div>')
    body = must_replace(
        body,
        '<button class="btn-dashed">取消本次結帳／需要協助</button>',
        '<button class="btn-dashed" onclick="APP.callApi(\'request_assistance\',\'exit_confirm\')">取消本次結帳／需要協助</button>'
        # 2026-11-30：直接模式（--direct）沒有門口 BLE 判定離場，顧客自己按結束、開下一輪
        '\n    <button class="btn-dashed" id="f-direct-end" onclick="APP.callApi(\'end_direct_session\')">'
        '結束這次購物（直接模式沒有門口偵測）</button>',
    )
    return body


def patch_profile(body):
    body = must_replace(body, '<span class="member-tag">會員</span>', '<span class="member-tag" id="f-pf-tag"></span>')
    body = must_replace(body, '<div class="member-line">王小明　（MEMBER-0001）</div>',
                        '<div class="member-line" id="f-pf-member"></div>\n    <div class="guest-note" id="f-pf-guest"></div>')
    for label, value in (("$500", "500"), ("$1000", "1000"), ("$1500", "1500"), ("不限", "unlimited")):
        body = re.sub(
            r'<div class="opt( opt-selected)?">' + re.escape(label) + "</div>",
            f'<div class="opt" data-value="{value}" onclick="APP.callApi(\'set_session_budget\',\'{value}\')">{label}</div>',
            body, count=1,
        )
    if body.count('onclick="APP.callApi(\'set_session_budget\'') != 4:
        raise ValueError("patch_profile: 預算選項沒有全部接上")
    body = must_replace(
        body, '<div class="custom-input">$ ____</div>\n      <div class="btn-small">設定</div>',
        '<input id="f-pf-budget" class="custom-input" type="number" placeholder="輸入金額" '
        'style="font:inherit;background:#fff;color:#1a1a1a;">\n'
        '      <div class="btn-small" onclick="APP.profileCustomBudget()">設定</div>',
    )
    body = replace_balanced_div(body, '<div class="pref-list">', '<div class="pref-list" id="f-pf-prefs"></div>')
    body = must_replace(body, '<div class="btn-outline">重新設定偏好 →</div>',
                        '<div class="btn-outline" onclick="APP.callApi(\'edit_preferences\')">重新設定偏好 →</div>')
    body = replace_balanced_div(body, '<div class="tx-list">', '<div class="tx-list" id="f-pf-tx"></div>')
    body = patch_nth_open_tags(body, r'<div class="navitem( active)?( nav-badge)?">', _NAV_TABS)
    return body


# ----------------------------------------------------------------------
# 2026-11-30：底部導覽 5 格（搜尋、導航、購物、優惠、我的），所有分頁共用同一份。
# 購物清單跟掃碼、購物車放在「購物」裡；結帳是購物頁右下角的按鈕（確認後鎖定，結帳頁沒有導覽列）。
# ----------------------------------------------------------------------
_ICON = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{}</svg>'
TABS = [
    ("search", "搜尋", '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.5" y2="16.5"/>'),
    ("navigation", "導航", '<path d="M12 22s7-7.58 7-12a7 7 0 1 0-14 0c0 4.42 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>'),
    ("shopping", "購物", '<circle cx="9" cy="20" r="1"/><circle cx="18" cy="20" r="1"/>'
                        '<path d="M3 4h2l2.2 11.2a2 2 0 0 0 2 1.6h7.6a2 2 0 0 0 2-1.6L21 8H6"/>'),
    ("promotions", "優惠", '<path d="M20.59 13.41 12 22 2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82Z"/>'
                          '<circle cx="7" cy="7" r="1.4" fill="currentColor" stroke="none"/>'),
    ("profile", "我的", '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/>'),
]
BOTTOMNAV = ('<div class="bottomnav">\n' + "".join(
    f'  <div class="navitem" data-tab="{tid}">{_ICON.format(icon)}{label}</div>\n' for tid, label, icon in TABS)
    + '</div>')


def standard_bottomnav(body):
    if '<div class="bottomnav">' not in body:
        return body
    return replace_balanced_div(body, '<div class="bottomnav">', BOTTOMNAV)


# 2026-12-01：每頁設計稿右上角原本寫死「10:25 AM」「🔋 100%／90%」（各頁還不一樣）。
# 時間改成前端每秒讀系統時鐘（Pi OS 的 systemd-timesyncd 連網自動對時），格式 2026年12月1日(二) 01:12；
# 推車接電源、沒有電池，電量改成「已上電」。emoji 在 Pi 上會變豆腐方框，插頭用 SVG。
SYSBAR_RIGHT = (
    '<div class="row sys-right"><span class="sys-clock"></span>'
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#555" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round"><path d="M9 3v5"/><path d="M15 3v5"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/></svg>'
    '<span class="sys-power">已上電</span></div>')


def standard_sysbar(body):
    """把狀態列右半邊（時間、電量）換成共用的 SYSBAR_RIGHT；左半邊（Wi-Fi）保留設計稿。"""
    if '<div class="sysbar">' not in body:
        return body
    bar = take_balanced_div(body, '<div class="sysbar">')
    inner = bar[len('<div class="sysbar">'):]
    left = take_balanced_div(inner, '<div class="row')
    new_bar = '<div class="sysbar">\n  ' + left + '\n  ' + SYSBAR_RIGHT + '\n</div>'
    return body.replace(bar, new_bar, 1)


def take_balanced_div(html, start_marker):
    start = html.find(start_marker)
    if start == -1:
        raise ValueError(f"take_balanced_div: 找不到起始標記 {start_marker!r}")
    rest = remove_balanced_div(html[start:], start_marker)
    return html[start:len(html) - len(rest)]


def patch_search(body):
    """搜尋頁：全庫搜尋（名稱、條碼、貨架、成分標籤），結果可以加入清單、看詳情、導航。"""
    inner = (
        '<div class="searchbar">\n'
        '  <div class="search-input"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#777" '
        'stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
        '<input id="f-search-q" type="text" inputmode="none" placeholder="商品名稱、條碼、成分" autocomplete="off"></div>\n'
        '  <button class="close-btn" onclick="APP.toggleKbd(undefined, \'search\')">注音</button>\n'
        '  <button class="close-btn" onclick="APP.searchClear()">清除</button>\n'
        '</div>\n'
        '<div class="scope-row" id="f-search-scopes"></div>\n'
        '<div class="result-meta" id="f-search-meta"></div>\n'
        '<div class="result-list" id="f-search-results"></div>\n'
        # 2026-11-30：注音鍵盤（大千排列）＋第三方 JSZhuyin 選字（ui/templates/vendor/jszhuyin，MIT，離線）。
        # Pi 系統的螢幕鍵盤（Squeekboard）沒有注音。
        '<div class="kbd" id="f-kbd" hidden></div>\n')
    return take_balanced_div(body, '<div class="sysbar">') + "\n" + inner + BOTTOMNAV


PATCHERS = {
    "main": patch_main,
    "login": patch_login,
    "loading_profile": patch_loading_profile,
    "allergens": patch_allergens,
    "diet": patch_diet,
    "religion": patch_religion,
    "budget": patch_budget,
    "shopping": patch_shopping,
    "search": patch_search,
    "navigation": patch_navigation,
    "promotions": patch_promotions,
    "profile": patch_profile,
    "weight_alert": patch_weight_alert,
    "checkout": patch_checkout,
    "exit_confirm": patch_exit_confirm,
}


def main():
    all_css = []
    all_html = []
    for fname, sid in SCREENS:
        style, body = extract(fname)
        body = standard_sysbar(standard_bottomnav(PATCHERS[sid](body)))
        all_css.append(scope_css(style, sid))
        all_html.append(f'<div class="screen" id="screen-{sid}">\n{body}\n</div>')

    css = "\n".join(all_css)
    html_screens = "\n".join(all_html)

    page = TEMPLATE.replace("/*__SCREEN_CSS__*/", css).replace("<!--__SCREENS__-->", html_screens)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(page, encoding="utf-8")
    print(f"wrote {OUT_PATH} ({len(page)} bytes)")


TEMPLATE = r"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>SmartCart</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Kalam:wght@400;700&display=swap');
  * { box-sizing: border-box; }
  html, body { margin:0; padding:0; background:#111; }
  body { width:720px; height:1280px; margin:0 auto; font-family:'Kalam','Comic Sans MS',cursive; position:relative; overflow:hidden; }
  .screen { display:none; position:absolute; inset:0; }
  .screen.active { display:flex; }

  /* 通用 checkbox/radio 視覺勾選（不依賴各畫面原本手畫的 SVG，統一用 CSS 畫） */
  .chip.selected .box::after, .chip-row.selected .box::after { content:"✓"; color:#fff; font-weight:700; font-size:14px; }
  .radio-row.selected .radio-dot::after { content:""; display:block; width:10px; height:10px; border-radius:50%; background:#fff; }
  .opt-selected { background:#1a1a1a !important; color:#fff !important; }
  .pay-btn.selected { background:#1a1a1a !important; color:#fff !important; }

  /* 全域工具列：退出 / 開發測試面板開關，疊在所有畫面最上層 */
  #app-toolbar { position:absolute; top:0; right:0; z-index:100000; display:flex; gap:6px; padding:6px; }
  .screen .sysbar { padding-right:112px !important; }   /* 右上角的 DEV／✕ 不要蓋到時間 */
  .sys-right { white-space:nowrap; font-variant-numeric:tabular-nums; }
  #app-toolbar button {
    min-width:34px; height:34px; border-radius:17px; border:2px solid rgba(26,26,26,0.4);
    background:rgba(253,252,249,0.6); font-size:14px; font-family:sans-serif; line-height:1;
    padding:0 9px; font-weight:700;
  }
  #app-toolbar button:active { background:rgba(26,26,26,0.15); }

  #f-global-error {
    position:absolute; top:44px; left:12px; right:12px; z-index:99998;
    background:#fff3f3; border:2px solid #b00020; color:#b00020; border-radius:8px;
    padding:10px 14px; font-size:16px;
  }
  #f-global-error[hidden] { display:none; }

  #f-toast {
    position:absolute; left:50%; bottom:40px; transform:translateX(-50%); z-index:99999;
    background:#1a1a1a; color:#fff; padding:12px 20px; border-radius:20px; font-size:16px;
    max-width:80%; text-align:center; opacity:0; transition:opacity .2s;
    /* 透明時也蓋在底部導覽列上，會吃掉觸控（2026-11-23 測試發現）：提示本來就不用點 */
    pointer-events:none;
  }
  #f-toast.show { opacity:1; }

  /* 健康護照、錢包管家、找貨、優惠（2026-11-23） */
  .health-warn { margin-top:6px; padding:6px 10px; border:2px solid #1a1a1a; border-radius:6px; background:#fff3cd;
                 font-size:17px; font-weight:700; }
  .item-sub { font-size:15px; color:#777; margin-top:2px; }
  .item-sub.warn { color:#a15c00; font-weight:700; }
  .price-old { text-decoration:line-through; color:#999; margin-right:6px; font-size:15px; }
  .over-budget { background:#1a1a1a !important; }
  #screen-navigation .nav-title { flex:1; font-size:24px; font-weight:700; }
  #screen-navigation .nav-title.idle { font-weight:400; color:#777; font-size:20px; }
  #screen-navigation .close-btn[hidden] { display:none; }

  /* 搜尋頁、購物清單、商品詳情（2026-11-30） */
  #f-search-q { flex:1; min-width:0; border:none; outline:none; background:transparent; font:inherit; font-size:20px; color:#1a1a1a; }
  .scope-row { display:flex; gap:8px; padding:12px 22px 4px; flex-wrap:wrap; }
  .scope-chip { border:2px solid #1a1a1a; border-radius:18px; padding:6px 16px; font-size:18px; background:#fff; }
  .scope-chip.selected { background:#1a1a1a; color:#fff; }
  .result-meta { padding:6px 22px; font-size:16px; color:#777; }
  .result-list { flex:1; min-height:0; overflow-y:auto; padding:0 22px 12px; }
  .prod-row { display:flex; align-items:center; gap:10px; padding:12px 0; border-bottom:1px dashed #bbb; }
  .prod-row.done { opacity:0.55; }
  .prod-main { flex:1; min-width:0; }
  .prod-name { font-size:22px; font-weight:700; }
  .prod-sub { font-size:16px; color:#555; margin-top:3px; }
  .prod-tag { display:inline-block; font-size:14px; border:1.5px solid #1a1a1a; border-radius:10px; padding:0 8px; margin-left:6px;
              font-weight:400; vertical-align:middle; }
  .prod-actions { display:flex; gap:8px; align-items:center; }
  .act-btn { border:2px solid #1a1a1a; border-radius:8px; background:#fff; font-family:inherit; font-size:18px;
             padding:8px 12px; white-space:nowrap; }
  .act-btn.primary { background:#1a1a1a; color:#fff; }
  .act-btn:active { opacity:0.7; }
  .qty-box { display:flex; align-items:center; gap:6px; }
  .qty-box .qty-btn { width:40px; height:40px; border:2px solid #1a1a1a; border-radius:20px; background:#fff;
                      font-size:22px; line-height:1; font-family:inherit; }
  .qty-box .qty-num { min-width:30px; text-align:center; font-size:22px; font-weight:700; }
  #screen-shopping .scroll-body { overflow-y:auto !important; }

  /* 優惠頁（2026-11-30）：[ 個人推薦 ][ AI 助理 ][ 促銷活動 ] */
  .promo-tabs { display:flex; border-bottom:2px dashed #1a1a1a; }
  .promo-tab { flex:1; text-align:center; padding:14px 0 12px; font-size:22px; color:#777; border-bottom:4px solid transparent; }
  .promo-tab.active { color:#1a1a1a; font-weight:700; border-bottom-color:#1a1a1a; }
  #f-promo-cards { gap:12px !important; }
  .promo-sample { font-size:15px; color:#a15c00; border:1.5px dashed #a15c00; border-radius:8px; padding:6px 10px; }
  .promo-sum { font-size:20px; padding:4px 2px; }
  .promo-sum b { font-size:26px; }
  .promo-sec { font-size:20px; font-weight:700; margin-top:8px; display:flex; align-items:center; gap:8px; }
  .promo-sec .sub { font-size:15px; font-weight:400; color:#777; }
  .pcard { border:2.5px solid #1a1a1a; border-radius:10px; padding:14px 16px; }
  .pcard.applied { border-style:solid; background:#f4f2ec; }
  .pcard-head { display:flex; justify-content:space-between; align-items:flex-start; gap:10px; }
  .pcard-kind { display:inline-block; font-size:14px; border:1.5px solid #1a1a1a; border-radius:10px; padding:0 8px; margin-bottom:4px; }
  .pcard-title { font-size:22px; font-weight:700; }
  .pcard-detail { font-size:17px; color:#444; margin-top:4px; line-height:1.5; }
  .pcard-saved { font-size:24px; font-weight:700; white-space:nowrap; }
  .pcard-period { font-size:15px; color:#777; white-space:nowrap; }
  .pbar { height:10px; border:2px solid #1a1a1a; border-radius:6px; margin-top:8px; overflow:hidden; }
  .pbar > div { height:100%; background:#1a1a1a; }
  .pp-row { display:flex; align-items:center; gap:8px; margin-top:8px; padding-top:8px; border-top:1px dashed #bbb; }
  .pp-row .pp-name { flex:1; min-width:0; font-size:17px; }
  .pp-row .act-btn { font-size:16px; padding:6px 10px; }
  .ai-panel { flex:1; min-height:0; display:flex; flex-direction:column; }
  .ai-panel[hidden], #f-promo-cards[hidden] { display:none !important; }
  .ai-intro { font-size:17px; color:#555; line-height:1.6; }
  .ai-msgs { flex:1; min-height:0; overflow-y:auto; display:flex; flex-direction:column; gap:12px; padding:16px 22px; }
  .ai-foot { display:flex; flex-direction:column; gap:10px; border-top:2px dashed #1a1a1a; padding:12px 22px; }
  .ai-msg.thinking { color:#777; font-style:italic; }
  .ai-err { color:#b00020; font-size:17px; border:1.5px solid #b00020; border-radius:8px; padding:8px 10px; }
  .ai-quick .scope-chip:active { background:#1a1a1a; color:#fff; }
  .ai-msg { max-width:85%; font-size:18px; line-height:1.5; padding:10px 12px; border-radius:12px; }
  .ai-msg.user { align-self:flex-end; background:#1a1a1a; color:#fff; border-bottom-right-radius:3px; }
  .ai-msg.ai { align-self:flex-start; background:#f1efe9; border:1.5px solid #1a1a1a; border-bottom-left-radius:3px; }
  .ai-msg.user, .ai-msg .plain { white-space:pre-wrap; }
  .ai-msg.md > :first-child { margin-top:0; }
  .ai-msg.md > :last-child { margin-bottom:0; }
  .ai-msg.md p { margin:0 0 8px; }
  .ai-msg.md ul, .ai-msg.md ol { margin:4px 0 8px; padding-left:24px; }
  .ai-msg.md li { margin:2px 0; }
  .ai-msg.md h1, .ai-msg.md h2, .ai-msg.md h3, .ai-msg.md h4 { font-size:19px; margin:10px 0 6px; }
  .ai-msg.md strong { font-weight:700; }
  .ai-msg.md code { font-family:monospace; font-size:16px; background:#e4e1d9; padding:0 4px; border-radius:4px; }
  .ai-msg.md table { border-collapse:collapse; margin:6px 0; font-size:16px; }
  .ai-msg.md th, .ai-msg.md td { border:1.5px solid #1a1a1a; padding:3px 8px; text-align:left; }
  .ai-msg.md th { background:#e4e1d9; }
  .ai-msg.md hr { border:none; border-top:1.5px dashed #1a1a1a; margin:8px 0; }
  .ai-quick { display:flex; gap:8px; flex-wrap:wrap; }
  .ai-quick .scope-chip { font-size:16px; padding:5px 12px; }
  .ai-input { display:flex; gap:8px; }
  .ai-input .ai-field { flex:1; min-width:0; border:2px solid #1a1a1a; border-radius:20px; padding:8px 14px; font-size:18px;
                        color:#1a1a1a; background:#fff; font-family:inherit; outline:none; }
  .kbd { display:grid; grid-template-columns:repeat(11, 1fr); gap:5px; padding:8px 10px 10px; border-top:2px dashed #1a1a1a;
         background:#f1efe9; }
  .kbd-cands { grid-column:1 / -1; display:flex; gap:6px; align-items:center; overflow-x:auto; min-height:52px; white-space:nowrap; }
  .kbd-comp { font-size:22px; color:#777; padding:0 6px; border-bottom:2px solid #777; }
  .kbd-cand { border:none; background:transparent; font-family:inherit; font-size:26px; padding:4px 10px; color:#1a1a1a; }
  .kbd-cand:first-of-type { font-weight:700; }
  .kbd-cand:active { background:#1a1a1a; color:#fff; }
  .kbd[hidden] { display:none; }
  .kbd-key { height:58px; border:2px solid #1a1a1a; border-radius:8px; background:#fff; font-family:inherit; font-size:26px;
             padding:0; color:#1a1a1a; }
  .kbd-key:active { background:#1a1a1a; color:#fff; }
  .kbd-key.fn { font-size:20px; background:#e4e1d9; }
  .kbd-key.ok { background:#1a1a1a; color:#fff; font-size:20px; }
  .kbd-key.span2 { grid-column:span 2; } .kbd-key.span3 { grid-column:span 3; } .kbd-key.span4 { grid-column:span 4; }
  .title-sub { font-size:17px; font-weight:400; color:#777; margin-left:10px; }
  #f-cart-discounts .disc-line { display:flex; justify-content:flex-end; font-size:18px; padding:4px 0; color:#1a1a1a; }
  .list-actions { display:flex; gap:10px; justify-content:flex-end; margin-top:10px; }
  .checkout-bar { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:10px 22px;
                  border-top:2px dashed #1a1a1a; font-size:20px; background:#fdfcf9; }
  .checkout-btn { border:none; border-radius:10px; background:#1a1a1a; color:#fff; font-family:inherit; font-size:24px;
                  font-weight:700; padding:12px 30px; }
  .checkout-btn:active { opacity:0.7; }
  #f-confirm { position:absolute; inset:0; z-index:99991; background:rgba(0,0,0,0.45); display:flex; align-items:center;
               justify-content:center; }
  #f-confirm[hidden] { display:none; }
  #f-confirm .confirm-card { width:84%; background:#fdfcf9; border:3px solid #1a1a1a; border-radius:14px; padding:24px;
                             font-family:inherit; }
  #f-confirm .confirm-title { font-size:28px; font-weight:700; margin-bottom:12px; }
  #f-confirm .confirm-text { font-size:19px; line-height:1.6; }
  #f-confirm .confirm-actions { display:flex; gap:12px; justify-content:flex-end; margin-top:20px; }
  #f-confirm .act-btn { font-size:22px; padding:10px 22px; }
  .empty-hint { color:#999; padding:24px 0; font-size:18px; text-align:center; line-height:1.6; }
  #f-detail { position:absolute; inset:0; z-index:99990; background:rgba(0,0,0,0.45); display:flex; align-items:flex-end; }
  #f-detail[hidden] { display:none; }
  #f-detail .detail-card { width:100%; max-height:80%; overflow-y:auto; background:#fdfcf9; border-top:3px solid #1a1a1a;
                           border-radius:16px 16px 0 0; padding:20px 24px 28px; font-family:inherit; }
  #f-detail .detail-head { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }
  #f-detail .detail-title { font-size:28px; font-weight:700; }
  #f-detail .detail-line { font-size:19px; margin:8px 0; }
  #f-detail .detail-actions { display:flex; gap:12px; align-items:center; margin-top:18px; flex-wrap:wrap; }
  #screen-navigation .map-box { display:block !important; padding:4px; min-height:0; }
  #screen-navigation .map-box svg { width:100%; height:100%; display:block; }
  #screen-navigation .nav-instruction { font-size:24px !important; }
  #screen-navigation .nav-pos { display:flex; align-items:center; justify-content:space-between; gap:10px;
                                margin-top:10px; font-size:17px; color:#555; }
  #screen-navigation .nav-anchor-btn { border:2px solid #1a1a1a; border-radius:8px; background:#fff; font-family:inherit;
                                       font-size:18px; padding:8px 14px; white-space:nowrap; }
  #screen-promotions .card-health { margin-top:6px; font-size:16px; color:#a15c00; font-weight:700; }

  /* 有待處理的協助請求時一直顯示，直到店員刷工作證處理掉 */
  #f-assist-banner {
    position:absolute; left:12px; right:12px; bottom:96px; z-index:99996;
    background:#fff8dc; border:2px solid #1a1a1a; border-radius:8px;
    padding:10px 14px; font-size:17px; text-align:center;
  }
  #f-assist-banner[hidden] { display:none; }

  /* 開發測試面板：真實硬體（掃描器/UART/閘門）還沒做好之前，用這裡模擬事件 */
  #dev-panel {
    position:absolute; top:0; left:0; right:0; bottom:0; z-index:99997;
    background:rgba(20,20,20,0.94); color:#fff; padding:50px 20px 20px; overflow:auto;
    font-family:'Kalam','Comic Sans MS',cursive;
  }
  #dev-panel[hidden] { display:none; }
  #dev-panel h2 { font-size:20px; margin:18px 0 8px; border-bottom:1px dashed #666; padding-bottom:4px; }
  #dev-panel h2:first-of-type { margin-top:0; }
  #dev-panel .row { display:flex; gap:8px; margin-bottom:8px; align-items:center; flex-wrap:wrap; }
  #dev-panel input { flex:1; min-width:120px; border:2px solid #666; border-radius:6px; padding:8px; font:inherit; background:#222; color:#fff; }
  #dev-panel button { border:2px solid #888; border-radius:6px; padding:8px 12px; font:inherit; background:#333; color:#fff; }
  #dev-panel button:active { background:#555; }
  #dev-panel .state-dump { font-size:13px; color:#aaa; white-space:pre-wrap; word-break:break-all; margin-top:12px; }
  #dev-panel .note { font-size:14px; color:#f4c542; margin:-2px 0 10px; line-height:1.5; }

/*__SCREEN_CSS__*/

  /* ------------------------------------------------------------------
     這一段必須放在所有 #screen-* 規則「之後」，才蓋得過它們（id 選擇器優先
     度比 class 高，所以這裡要用 !important）。

     原因：每個畫面的 CSS 是從設計稿的 `body { width:720px; height:1280px }`
     換算來的，寫死 1280px。但實際視窗的可視高度常常小於 1280（pywebview 的
     視窗標題列/工作列會吃掉幾十 px），固定高度加上 overflow:hidden 的結果就
     是最底下的導覽列被裁掉看不到。改成填滿實際可視高度，flex 排版會自動把
     底部導覽列推到真正的畫面底部。全螢幕 720x1280 時兩者一樣，不影響。
     ------------------------------------------------------------------ */
  html, body { width:100%; height:100%; max-width:720px; }
  .screen { width:100% !important; height:100% !important; }
  /* 直接模式（app_gui --direct）：沒有門口偵測，離場畫面多一顆「結束這次購物」 */
  body:not(.direct-mode) #f-direct-end { display: none !important; }
  #f-direct-end { margin-top: 14px; }
</style>
</head>
<body>

<div id="f-global-error" hidden></div>
<div id="f-toast"></div>
<div id="f-assist-banner" hidden></div>
<div id="f-confirm" hidden onclick="if (event.target === this) APP.closeConfirm()"><div class="confirm-card">
  <div class="confirm-title" id="f-confirm-title"></div><div class="confirm-text" id="f-confirm-text"></div>
  <div class="confirm-actions"><button class="act-btn" onclick="APP.closeConfirm()">取消</button>
  <button class="act-btn primary" id="f-confirm-ok"></button></div></div></div>
<div id="f-detail" hidden onclick="if (event.target === this) APP.closeDetail()"><div class="detail-card" id="f-detail-card"></div></div>
<div id="app-toolbar">
  <!-- 原本這兩顆用的是 emoji（🛠）。Pi OS 預設沒有裝彩色 emoji 字型，實機上
       會變成一個看不懂的豆腐方框，找不到開發面板在哪——改用純文字標籤。 -->
  <button title="開發測試面板" onclick="APP.toggleDevPanel()">DEV</button>
  <button title="退出" onclick="APP.callApi('quit')">✕</button>
</div>

<!--__SCREENS__-->

<div id="dev-panel" hidden>
  <!-- 唯讀診斷面板。刻意沒有任何「製造事件」的按鈕：這支程式只走真實硬體，
       如果這裡能按一下就生出一筆掃碼或秤重，那就等於又多了一條旁路，
       出問題時又要先搞清楚自己走在哪條路上。 -->
  <h2>硬體狀態（唯讀）</h2>
  <div class="note" id="dev-scan-status">最近收到的條碼：（尚未收到任何條碼）</div>
  <div class="note" id="dev-weight-status">秤重：（尚未收到讀數）</div>
  <div class="note" id="dev-gate-status">門口 BLE 判定次數：0</div>

  <h2>刷了條碼卻沒反應時，照這個順序看</h2>
  <div class="note">
    (1)「最近收到的條碼」有跟著變嗎？<br>
    &nbsp;&nbsp;&nbsp;沒變 → 條碼根本沒進到程式。掃描器沒接好，或 evdev 抓錯裝置。
    另開終端機跑 <code>sudo python3 -m drivers.barcode_scanner --list</code> 確認裝置名稱，
    對照 config.json 的 barcode_scanner.device_name_hint。<br>
    &nbsp;&nbsp;&nbsp;有變 → 條碼進來了，往下看。<br>
    (2) 畫面上方有紅色錯誤條嗎？那就是狀態機拒絕的原因，照著處理即可
    （最常見是「查無商品」＝這個條碼還沒建檔，用 tools/product_admin.py 建）。<br>
    (3)「秤重」那行有數字而且會跳動嗎？沒有的話 UART 斷了——掃碼會被狀態機
    擋下來，因為沒有重量就無法驗證掃了什麼。<br>
    (4) 還在「等待進入管制區」嗎？那時候掃碼本來就會被拒絕，要先推車通過門口
    讓 BLE 判定進場。
  </div>

  <h2>目前完整狀態</h2>
  <div class="state-dump" id="dev-state-dump"></div>
</div>

<!-- 第三方：JSZhuyin 注音選字引擎（MIT，ui/templates/vendor/jszhuyin/README.md） -->
<script src="vendor/jszhuyin/jszhuyin_data_pack.js"></script>
<script src="vendor/jszhuyin/bopomofo_encoder.js"></script>
<script src="vendor/jszhuyin/storage.js"></script>
<script src="vendor/jszhuyin/jszhuyin.js"></script>
<script src="vendor/jszhuyin/jszhuyin_data.js"></script>
<!-- 第三方：AI 回覆的 Markdown 轉 HTML（marked，MIT）＋過濾危險標籤（DOMPurify，Apache-2.0／MPL-2.0） -->
<script src="vendor/marked/marked.umd.js"></script>
<script src="vendor/dompurify/purify.min.js"></script>
<script>
(function () {
  "use strict";

  var SHOPPING_FAMILY = ["search", "navigation", "shopping", "promotions", "profile"];
  var currentTab = "shopping";
  var lastState = null;
  var toastTimer = null;

  // 狀態列時鐘：讀系統時間（系統連網自動對時），24 小時制，例：2026年12月1日(二) 01:12
  var WEEKDAY = "日一二三四五六";
  function clockText(d) {
    function p2(n) { return (n < 10 ? "0" : "") + n; }
    return d.getFullYear() + "年" + (d.getMonth() + 1) + "月" + d.getDate() + "日(" + WEEKDAY.charAt(d.getDay()) + ") " +
      p2(d.getHours()) + ":" + p2(d.getMinutes());
  }
  var clockLast = "", exitDeadline = null;
  // 離場倒數：後端只在狀態變化時推送，所以前端照 exit_deadline_ms 每秒自己算（2026-12-02 修：以前停在第一次的數字）
  function exitText(ms) {
    var left = Math.max(0, Math.floor((ms - Date.now()) / 1000));
    return (left < 600 ? "0" : "") + Math.floor(left / 60) + ":" + (left % 60 < 10 ? "0" : "") + (left % 60);
  }
  function tickExit() {
    var el = document.getElementById("f-exit-timer");
    if (el && exitDeadline) el.textContent = exitText(exitDeadline);
  }
  function tickClock() {
    tickExit();
    var t = clockText(new Date());
    if (t === clockLast) return;
    clockLast = t;
    var els = document.getElementsByClassName("sys-clock");
    for (var i = 0; i < els.length; i++) els[i].textContent = t;
  }
  tickClock();
  setInterval(tickClock, 1000);
  function esc(s) {
    return (s == null ? "" : String(s)).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  function showScreen(id) {
    document.querySelectorAll(".screen").forEach(function (el) {
      el.classList.toggle("active", el.id === "screen-" + id);
    });
    document.querySelectorAll(".navitem[data-tab]").forEach(function (el) {
      el.classList.toggle("active", el.dataset.tab === id);
    });
  }

  function showTab(id) {
    currentTab = id;
    showScreen(id);
    if (id === "search") runSearch();      // 每次進搜尋頁都重查（車內、清單件數可能變了）
  }

  function toast(msg) {
    var el = document.getElementById("f-toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("show"); }, 2600);
  }

  function toggleDevPanel() {
    var el = document.getElementById("dev-panel");
    el.hidden = !el.hidden;
  }

  function callApi(name) {
    var args = Array.prototype.slice.call(arguments, 1);
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api[name]) {
      console.warn("pywebview api not ready:", name, args);
      return Promise.resolve(null);
    }
    return window.pywebview.api[name].apply(null, args).then(render).catch(function (err) {
      console.error(err);
      toast("發生錯誤：" + err);
    });
  }

  function wizardToggle(kind, name) {
    if (kind === "allergens") callApi("wizard_toggle_allergen", name);
    else if (kind === "religion") callApi("wizard_toggle_religion", name);
  }

  function wizardSetDiet(value) {
    callApi("wizard_set_diet", value);
  }

  var pendingBudgetValue = null;
  function budgetPick(value) {
    pendingBudgetValue = value;
    document.querySelectorAll("#screen-budget .opt").forEach(function (el) {
      el.classList.toggle("opt-selected", el.dataset.value === value);
    });
  }

  function confirmBudget() {
    var v = pendingBudgetValue;
    if (v == null) {
      var custom = document.getElementById("f-budget-custom");
      v = custom && custom.value ? custom.value : "unlimited";
    }
    callApi("set_budget", v);
  }

  function confirmPayment() {
    var sel = document.querySelector("#screen-checkout .pay-btn.selected");
    callApi("confirm_payment", sel ? sel.textContent.trim() : "");
  }

  function profileCustomBudget() {
    var el = document.getElementById("f-pf-budget");
    if (!el || !el.value) { toast("請先輸入金額"); return; }
    callApi("set_session_budget", el.value);
    el.value = "";
  }

  var CHECK_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#1a1a1a" stroke-width="3" ' +
    'stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
  function checkRow(ok, text) {
    return '<div class="check-row"><div class="check-circle">' + (ok ? CHECK_SVG : "") + '</div>' + esc(text) + '</div>';
  }
  function listText(arr) { return arr && arr.length ? arr.join("、") : "未設定"; }

  function selectPay(el) {
    var parent = el.parentElement;
    Array.prototype.forEach.call(parent.children, function (c) { c.classList.remove("selected"); });
    el.classList.add("selected");
  }

  // ------------------------------------------------------------------
  function money(v) { return "$" + Math.round(v); }

  function renderCartItems(containerId, items, withIndex) {
    var el = document.getElementById(containerId);
    if (!el) return;
    if (!items.length) {
      el.innerHTML = '<div style="color:#999;padding:8px 0;">（購物車目前是空的）</div>';
      return;
    }
    el.innerHTML = items.map(function (it, i) {
      var label = (withIndex ? (i + 1) + ". " : "") + esc(it.name) + (it.quantity > 1 ? " ×" + it.quantity : "");
      var price = (it.list_subtotal > it.subtotal + 0.005 ? '<span class="price-old">' + money(it.list_subtotal) + '</span>' : "") +
        money(it.subtotal);
      var sub = it.health ? '<div class="item-sub warn">⚠ 健康護照：' + esc(it.health) + '</div>' : "";
      return '<div class="item-row" style="flex-wrap:wrap;"><span style="flex:1;">' + label + sub + '</span><span>' + price + '</span></div>';
    }).join("");
  }

  // 找貨：店面平面圖（payload.store，core/store/layout.py）。座標單位是公尺，原點在門的正中間，
  // y 往店裡；畫面上門在下面。路線、說明文字、停車點都是 Python 算好的（catalog[].route/instruction/spot）。
  var navTarget = null;
  var MAP_S = 110, MAP_PAD = 0.3;   // 每公尺幾個 SVG 單位、地圖四周留白（m）
  function mapBox(st) {
    return { x0: Math.min(st.hall[0], st.corridor[0]) - MAP_PAD, x1: Math.max(st.hall[1], st.corridor[1]) + MAP_PAD,
             y0: Math.min(st.hall[2], st.corridor[2]) - MAP_PAD - 0.2, y1: Math.max(st.hall[3], st.corridor[3]) + MAP_PAD };
  }
  function mapPt(b, x, y) { return [((x - b.x0) * MAP_S).toFixed(1), ((b.y1 - y) * MAP_S).toFixed(1)]; }
  function posText(cp) {
    var st = (cp && cp.status) || "none";
    if (st === "anchored" && cp.x !== undefined) {
      var t = "● 推車 (" + cp.x.toFixed(2) + ", " + cp.y.toFixed(2) + ") m";
      if (cp.heading !== undefined && cp.heading !== null) t += "　航向 " + cp.heading + "°";
      if (cp.marker) t += "　｜標記 #" + cp.marker.id + "（" + cp.marker.age_s.toFixed(0) + " 秒前）";
      return t;
    }
    if (st === "anchored") return "● 推車位置：已在定位點對齊";
    if (st === "rough") return "◌ 推車位置：約略（推到定位點，相機看到標記就會對齊）";
    return "推車位置：還沒對齊（推到定位點讓相機看到標記，或按右邊按鈕）";
  }
  // 推車圖示：圓點 + 朝向箭頭。heading 是平面圖上的角度（+x 為 0°、逆時針為正，朝店內 = 90°）；
  // SVG 的 y 軸朝下、旋轉以順時針為正，所以畫面上要轉 −heading。
  function setPos(cp) {
    if (lastState) lastState.cart_pos = cp;
    var label = document.getElementById("f-nav-pos");
    if (label) label.textContent = posText(cp);
    var dot = document.getElementById("f-cart-dot");
    var st = lastState && lastState.store;
    if (!dot || !st) return;
    if (!cp || cp.x === undefined) { dot.setAttribute("visibility", "hidden"); return; }
    var b = mapBox(st), q = mapPt(b, cp.x, cp.y);
    var hasH = cp.heading !== undefined && cp.heading !== null;
    dot.setAttribute("transform", "translate(" + q[0] + "," + q[1] + ")" + (hasH ? " rotate(" + (-cp.heading) + ")" : ""));
    dot.setAttribute("data-heading", hasH ? String(cp.heading) : "");
    var body = document.getElementById("f-cart-body"), arrow = document.getElementById("f-cart-arrow");
    if (body) body.setAttribute("fill", cp.status === "anchored" ? "#1a1a1a" : "#fff");
    if (arrow) arrow.setAttribute("visibility", hasH ? "visible" : "hidden");
    dot.setAttribute("visibility", "visible");
    // 有導航目標：路線改成從推車目前位置出發（後端 A* 每次推送都重算）
    var line = document.getElementById("f-route");
    if (line && navTarget && cp.route && cp.route.length > 1) {
      line.setAttribute("points", cp.route.map(function (r) { return mapPt(b, r[0], r[1]).join(","); }).join(" "));
    }
  }
  function mapSvg(st, located, target) {
    var b = mapBox(st), W = (b.x1 - b.x0) * MAP_S, H = (b.y1 - b.y0) * MAP_S;
    var P = function (x, y) { return mapPt(b, x, y).join(","); };
    var h = st.hall, c = st.corridor, out = [];
    out.push('<svg viewBox="0 0 ' + W.toFixed(0) + ' ' + H.toFixed(0) + '" preserveAspectRatio="xMidYMid meet">');
    out.push('<polygon points="' + [P(h[0], h[2]), P(c[0], h[2]), P(c[0], c[2]), P(c[1], c[2]), P(c[1], h[2]),
      P(h[1], h[2]), P(h[1], h[3]), P(h[0], h[3])].join(" ") + '" fill="#fff" stroke="#1a1a1a" stroke-width="3"/>');
    var d0 = mapPt(b, c[0], c[2]), d1 = mapPt(b, c[1], c[2]);
    out.push('<line x1="' + d0[0] + '" y1="' + d0[1] + '" x2="' + d1[0] + '" y2="' + d1[1] + '" stroke="#1a1a1a" stroke-width="9"/>');
    var dl = mapPt(b, (c[0] + c[1]) / 2, c[2] - 0.22);
    out.push('<text x="' + dl[0] + '" y="' + dl[1] + '" font-size="19" text-anchor="middle" fill="#1a1a1a">門（閘門）</text>');
    var cl = mapPt(b, (c[0] + c[1]) / 2, (c[2] + c[3]) / 2);
    out.push('<text x="' + cl[0] + '" y="' + cl[1] + '" font-size="18" text-anchor="middle" fill="#777">長廊</text>');
    st.shelves.forEach(function (sh) {
      var r = sh.rect, tl = mapPt(b, r[0], r[3]);
      var wall = sh.kind === "wall", tall = (r[3] - r[2]) > 2 * (r[1] - r[0]);   // 靠牆的長條：淡色、直書
      out.push('<rect x="' + tl[0] + '" y="' + tl[1] + '" width="' + ((r[1] - r[0]) * MAP_S).toFixed(1) + '" height="' +
        ((r[3] - r[2]) * MAP_S).toFixed(1) + '" fill="' + (wall ? "#f3efe4" : "#e8e8e8") + '" stroke="#1a1a1a" stroke-width="' + (wall ? 1.5 : 2) + '"/>');
      var mx = (r[0] + r[1]) / 2, my = (r[2] + r[3]) / 2;
      if (wall) {           // 嵌牆的細線太窄放不下字：字往店內挪 0.15 m
        if (tall) mx += (mx < 0 ? 0.15 : -0.15); else my += (my > (b.y0 + b.y1) / 2 ? -0.15 : 0.15);
      }
      var mid = mapPt(b, mx, my);
      out.push('<text x="' + mid[0] + '" y="' + mid[1] + '" font-size="' + (wall ? 16 : 20) + '" font-weight="700" text-anchor="middle" dominant-baseline="middle"' +
        (wall && tall ? ' style="writing-mode:vertical-rl"' : '') + '>' + esc(sh.name) + '</text>');
    });
    if (target && target.route && target.route.length > 1) {
      out.push('<polyline id="f-route" points="' + target.route.map(function (q) { return P(q[0], q[1]); }).join(" ") +
        '" fill="none" stroke="#1a1a1a" stroke-width="3" stroke-dasharray="9 7"/>');
    }
    var counts = {};
    located.forEach(function (p) { counts[p.shelf] = (counts[p.shelf] || 0) + 1; });
    located.forEach(function (p) {
      if (counts[p.shelf] < 0 || !p.spot) return;
      var isT = target && target.shelf === p.shelf, q = mapPt(b, p.spot[0], p.spot[1]);
      out.push('<circle cx="' + q[0] + '" cy="' + q[1] + '" r="' + (isT ? 15 : 10) + '" fill="' + (isT ? "#1a1a1a" : "#fff") +
        '" stroke="#1a1a1a" stroke-width="2"/>');
      out.push('<text x="' + q[0] + '" y="' + q[1] + '" font-size="' + (isT ? 15 : 12) + '" text-anchor="middle" dominant-baseline="central" fill="' +
        (isT ? "#fff" : "#1a1a1a") + '">' + (isT ? "★" : counts[p.shelf]) + '</text>');
      counts[p.shelf] = -1;
    });
    // 其他定位標記：小菱形 + 編號
    (st.markers || []).forEach(function (mk) {
      var mq = mapPt(b, mk.x, mk.y);
      out.push('<rect x="' + (mq[0] - 7) + '" y="' + (mq[1] - 7) + '" width="14" height="14" fill="#fff" stroke="#1a1a1a" stroke-width="2.5" transform="rotate(45 ' + mq[0] + ' ' + mq[1] + ')"/>');
      out.push('<text class="f-marker-label" x="' + (+mq[0] + 13) + '" y="' + (+mq[1] + 6) + '" font-size="16" font-weight="700" fill="#1a1a1a">#' + mk.id + '</text>');
    });
    var an = st.anchor, aq = mapPt(b, an.x, an.y);
    out.push('<rect x="' + (aq[0] - 9) + '" y="' + (aq[1] - 9) + '" width="18" height="18" fill="#fff" stroke="#1a1a1a" stroke-width="3" transform="rotate(45 ' + aq[0] + ' ' + aq[1] + ')"/>');
    out.push('<text class="f-marker-label" x="' + (+aq[0] + 16) + '" y="' + (+aq[1] + 6) + '" font-size="17" font-weight="700" fill="#1a1a1a">#' + (an.id === undefined ? 0 : an.id) + ' ' + esc(an.name) + '</text>');
    out.push('<g id="f-cart-dot" visibility="hidden">' +
      '<polygon id="f-cart-arrow" points="48,0 14,-10 21,0 14,10" fill="#1a1a1a" stroke="#fff" stroke-width="2"/>' +
      '<circle id="f-cart-body" r="12" stroke="#1a1a1a" stroke-width="3" fill="#1a1a1a"/></g>');
    out.push('</svg>');
    return out.join("");
  }
  function renderNav(payload) {
    var nav = payload.nav || null;               // 後端是準（到達、取消、登出都會清掉）
    navTarget = nav ? nav.barcode : null;
    var title = document.getElementById("f-nav-title");
    var cancel = document.getElementById("f-nav-cancel");
    var info = document.getElementById("f-nav-info");
    var map = document.getElementById("f-nav-map");
    if (title) {
      title.textContent = nav ? "正在導航到 " + nav.name : "目前沒有導航";
      title.classList.toggle("idle", !nav);
    }
    if (cancel) cancel.hidden = !nav;
    if (!info || !map || !payload.store) return;
    if (nav) {
      info.innerHTML =
        '<div class="nav-line">商品位置 → ' + esc(nav.shelf_text) + "（" + esc(nav.shelf) + "）　" + money(nav.price) +
        (nav.cart_qty ? "（車內已有 " + nav.cart_qty + " 件）" : "") + '</div>' +
        '<div class="nav-instruction">' + esc(nav.instruction) + '</div>' +
        (nav.health ? '<div class="health-warn">⚠ 健康護照：' + esc(nav.health) + '</div>' : "") +
        '<div class="muted">推到停車點附近會自動結束導航；要換商品就回搜尋或清單按「導航」</div>';
    } else {
      info.innerHTML = '<div class="muted">在「搜尋」或「清單」的商品按「導航」，這裡會畫出從推車到貨架的路線。' +
        '地圖上的白點是清單上還沒拿的商品。</div>';
    }
    // 地圖上標出清單上還沒拿齊的商品（白點，數字 = 同一個位置幾項）與導航目標（★）
    var located = ((payload.shopping_list || {}).items || []).filter(function (p) { return !p.done && p.spot; });
    if (nav && nav.spot && !located.some(function (p) { return p.shelf === nav.shelf; })) located.push(nav);
    map.innerHTML = mapSvg(payload.store, located, nav);
    setPos(payload.cart_pos);
  }
  function navTo(barcode) {
    // 搜尋頁／清單／優惠卡片的「導航」按鈕：跳到導航頁並開始導航（取消在導航頁）
    closeDetail();
    showTab("navigation");
    callApi("set_nav_target", barcode);
  }
  function cancelNav() { callApi("set_nav_target", ""); }

  // ------------------------------------------------------------------
  // 搜尋頁（全庫）：search_products 回傳的是搜尋結果，不是畫面狀態，所以用 apiData 不走 render()
  function apiData(name) {
    var args = Array.prototype.slice.call(arguments, 1);
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api[name]) return Promise.resolve(null);
    return window.pywebview.api[name].apply(null, args).catch(function (err) {
      console.error(err);
      toast("發生錯誤：" + err);
      return null;
    });
  }
  var searchScope = "", searchTimer = null, searchSeq = 0;
  // 折扣明細：單品特價（原價合計 − 小計）＋ 每個優惠規則（組合、多件、滿額）
  function discountLines(p, withSingle) {
    var out = "";
    var single = (p.cart_list_total || 0) - (p.cart_subtotal || 0);
    if (withSingle && single > 0.005) out += '<div>特價折抵 = −' + money(single) + '</div>';
    (p.cart_discounts || []).forEach(function (d) {
      out += '<div class="disc-line">' + esc(d.kind_name) + "：" + esc(d.title) + (d.times > 1 ? " ×" + d.times : "") +
        ' = −' + money(d.saved) + '</div>';
    });
    return out;
  }
  function zhe(pct) {                // 折扣百分比 → 臺灣說法：20 → 8 折、15 → 8.5 折
    var z = Math.round((100 - pct) / 10 * 10) / 10;
    return (z % 1 === 0 ? z.toFixed(0) : z.toFixed(1).replace(/0$/, "")) + " 折";
  }
  function priceHtml(p) {
    return (p.list_price > p.price + 0.005 ? '<span class="price-old">' + money(p.list_price) + '</span>' : "") + money(p.price);
  }
  function runSearch() {
    var q = document.getElementById("f-search-q");
    var seq = ++searchSeq;
    apiData("search_products", q ? q.value : "", searchScope).then(function (res) {
      if (res && seq === searchSeq) renderSearch(res);     // 打字很快時只畫最後一次的結果
    });
  }
  function scheduleSearch() { clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 250); }
  function searchClear() {
    var q = document.getElementById("f-search-q");
    if (jz && jzComp) jz.handleKey("Escape");      // 拼到一半的注音也清掉
    if (q) q.value = "";
    searchScope = "";
    runSearch();
  }
  function setScope(id) { searchScope = id; runSearch(); }
  function renderSearch(res) {
    var scopes = document.getElementById("f-search-scopes");
    if (scopes) scopes.innerHTML = (res.scopes || []).map(function (sc) {
      return '<div class="scope-chip' + (sc.id === searchScope ? " selected" : "") + '" onclick="APP.setScope(\'' +
        esc(sc.id) + '\')">' + esc(sc.name) + '</div>';
    }).join("");
    var meta = document.getElementById("f-search-meta");
    if (meta) meta.textContent = res.error ? res.error : (res.total ? "共 " + res.total + " 項" +
      (res.total > res.results.length ? "，先列前 " + res.results.length + " 項（再打幾個字縮小範圍）" : "") : "");
    var el = document.getElementById("f-search-results");
    if (!el) return;
    if (!res.results.length) {
      el.innerHTML = '<div class="empty-hint">' + (res.query || searchScope ? "找不到符合的商品" : "商品資料庫是空的") + '</div>';
      return;
    }
    el.innerHTML = res.results.map(function (p) {
      var bc = esc(p.barcode).replace(/'/g, "\\'");
      var sub = [priceHtml(p), p.shelf_text ? esc(p.shelf_text) : "沒有貨架位置"];
      if (p.cart_qty) sub.push("車內 " + p.cart_qty);
      if (p.in_list) sub.push("清單還差 " + p.in_list);
      return '<div class="prod-row">' +
        '<div class="prod-main" onclick="APP.openDetail(\'' + bc + '\')">' +
        '<div class="prod-name">' + esc(p.name) + (p.discount_pct ? '<span class="prod-tag">特價</span>' : "") + '</div>' +
        '<div class="prod-sub">' + sub.join("　·　") + '</div>' +
        (p.health ? '<div class="item-sub warn">⚠ 健康護照：' + esc(p.health) + '</div>' : "") + '</div>' +
        '<div class="prod-actions">' +
        (p.shelf ? '<button class="act-btn" onclick="APP.navTo(\'' + bc + '\')">導航</button>' : "") +
        '<button class="act-btn primary" onclick="APP.listAdd(\'' + bc + '\')">＋清單</button></div></div>';
    }).join("");
  }
  function listAdd(barcode, qty) {
    return callApi("list_add", barcode, qty || 1).then(function () { if (currentTab === "search") runSearch(); });
  }
  function listQty(barcode, qty) { callApi("list_set_qty", barcode, qty); }
  // 注音鍵盤（搜尋頁下方，大千排列）：按鍵送進第三方 JSZhuyin（自動選字注音，離線），
  // 上排顯示正在拼的注音與候選字，點候選字（或按完成）才把字放進搜尋框。「123」切數字（搜條碼）。
  var DACHEN_ROWS = ["ㄅㄉˇˋㄓˊ˙ㄚㄞㄢㄦ", "ㄆㄊㄍㄐㄔㄗㄧㄛㄟㄣ", "ㄇㄋㄎㄑㄕㄘㄨㄜㄠㄤ", "ㄈㄌㄏㄒㄖㄙㄩㄝㄡㄥ"];
  var kbdMode = "zy", jz = null, jzComp = "", jzCands = [];
  // 同一組鍵盤給兩個輸入框用：搜尋框（打字就搜）、AI 助理的問題框（按送出才問）
  var KBD = {
    search: {input: "f-search-q", box: "f-kbd", onChange: function () { scheduleSearch(); }},
    ai: {input: "f-ai-q", box: "f-ai-kbd", onChange: function () {}},
  };
  var kbdT = KBD.search;
  function zhuyinEngine() {
    if (jz) return jz;
    if (!window.JSZhuyin || !window.JSZHUYIN_DATA_B64) {
      toast("注音輸入法沒載入（ui/templates/vendor/jszhuyin）");
      return null;
    }
    var bin = atob(window.JSZHUYIN_DATA_B64), u8 = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    jz = new window.JSZhuyin();
    jz.oncandidateschange = function (c) { jzCands = c || []; renderCands(); };
    jz.oncompositionupdate = function (t) { jzComp = t || ""; renderCands(); };
    jz.oncompositionend = function (t) {
      jzComp = "";
      if (t) { document.getElementById(kbdT.input).value += t; kbdT.onChange(); }
      renderCands();
    };
    jz.load(u8.buffer);
    return jz;
  }
  function kbdKey(label, onclick, cls) {
    return '<button class="kbd-key' + (cls ? " " + cls : "") + '" onclick="' + onclick + '">' + label + '</button>';
  }
  function renderCands() {
    var el = document.getElementById("f-kbd-cands");
    if (!el) return;
    el.innerHTML = (jzComp ? '<span class="kbd-comp">' + esc(jzComp) + '</span>' : "") +
      (jzComp ? jzCands.slice(0, 30).map(function (c, i) {
        return '<button class="kbd-cand" onclick="APP.kbdPick(' + i + ')">' + esc(c[0]) + '</button>';
      }).join("") : "");
  }
  function renderKbd() {
    var el = document.getElementById(kbdT.box);
    if (!el) return;
    var html = '<div class="kbd-cands" id="f-kbd-cands"></div>';
    if (kbdMode === "zy") {
      DACHEN_ROWS.forEach(function (row) {
        Array.from(row).forEach(function (ch) { html += kbdKey(ch, "APP.kbdType('" + ch + "')"); });
        if (row.length === 10) html += '<span></span>';
      });
      html += kbdKey("123", "APP.kbdMode()", "fn span2") + kbdKey("空白（一聲）", "APP.kbdType(' ')", "fn span3") +
        kbdKey("⌫", "APP.kbdBack()", "fn span2") + kbdKey("完成", "APP.toggleKbd(false)", "ok span4");
    } else {
      Array.from("1234567890").forEach(function (ch) { html += kbdKey(ch, "APP.kbdType('" + ch + "')"); });
      html += '<span></span>' + kbdKey("注音", "APP.kbdMode()", "fn span2") + kbdKey("空白", "APP.kbdType(' ')", "fn span3") +
        kbdKey("⌫", "APP.kbdBack()", "fn span2") + kbdKey("完成", "APP.toggleKbd(false)", "ok span4");
    }
    el.innerHTML = html;
    renderCands();
  }
  function commitComposition() { if (jz && jzComp) jz.handleKey("Enter"); }
  function toggleKbd(show, which) {
    if (which && KBD[which] !== kbdT) {          // 換輸入框：先把另一組收起來
      commitComposition();
      var old = document.getElementById(kbdT.box);
      if (old) { old.hidden = true; old.innerHTML = ""; }
      kbdT = KBD[which];
    }
    var el = document.getElementById(kbdT.box);
    if (!el) return;
    if (show === undefined) show = el.hidden;
    if (show) { zhuyinEngine(); renderKbd(); } else { commitComposition(); }
    el.hidden = !show;
  }
  var TONE_MARKS = "ˉˊˇˋ˙";
  function kbdType(ch) {
    var q = document.getElementById(kbdT.input);
    if (kbdMode === "zy" && ch === " " && jzComp) {
      // 空白鍵跟新酷音／微軟注音一樣：拼到一半 = 一聲（JSZhuyin 的一聲是「ˉ」，它把空白當成送出）；
      // 已經打了聲調 = 送出第一個候選字
      if (TONE_MARKS.indexOf(jzComp.slice(-1)) >= 0) commitComposition(); else jz.handleKey("ˉ");
      return;
    }
    if (kbdMode === "zy" && ch !== " ") {
      var e = zhuyinEngine();
      if (e) e.handleKey(ch);
      return;
    }
    commitComposition();
    q.value += ch;
    kbdT.onChange();
  }
  function kbdPick(i) { if (jz && jzCands[i]) jz.selectCandidate(jzCands[i]); }
  function kbdBack() {
    if (jz && jzComp) { jz.handleKey("Backspace"); return; }
    var q = document.getElementById(kbdT.input);
    q.value = Array.from(q.value).slice(0, -1).join("");
    kbdT.onChange();
  }
  function kbdSwitch() { commitComposition(); kbdMode = kbdMode === "zy" ? "num" : "zy"; renderKbd(); }

  // 結帳：購物頁右下角的按鈕 → 確認視窗 → 鎖定結帳（狀態機 LOCKED_FOR_CHECKOUT，結帳頁沒有導覽列）
  var confirmAction = null;
  function showConfirm(title, text, okLabel, action) {
    document.getElementById("f-confirm-title").textContent = title;
    document.getElementById("f-confirm-text").innerHTML = text;
    document.getElementById("f-confirm-ok").textContent = okLabel;
    confirmAction = action;
    document.getElementById("f-confirm").hidden = false;
  }
  function closeConfirm() { document.getElementById("f-confirm").hidden = true; confirmAction = null; }
  function askCheckout() {
    var p = lastState || {};
    if (!p.cart_count) { toast("購物車還是空的，先刷商品條碼放進車裡"); return; }
    var sl = p.shopping_list || {};
    showConfirm("確定要結帳嗎？",
      "購物車共 " + p.cart_count + " 件，應付 <b>" + money(p.cart_total) + "</b>。<br>" +
      (sl.remaining_qty ? "購物清單上還有 " + sl.remaining_qty + " 件沒拿。<br>" : "") +
      "結帳後購物車鎖定，不能再放進或拿出商品；要改只能在結帳頁按「返回繼續選購」。",
      "確定結帳", function () { callApi("lock_checkout"); });
  }

  // 購物清單：想買幾件、已放進車幾件、還差幾件（對帳規則見 core/shopping/shopping_list.py）
  function renderList(payload) {
    var sl = payload.shopping_list || {items: []};
    var sum = document.getElementById("f-list-summary");
    if (sum) sum.textContent = sl.items.length ?
      "共 " + sl.items.length + " 項，還差 " + sl.remaining_qty + " 件（約 " + money(sl.remaining_cost) + "）" +
      (sl.done_count ? "，已放齊 " + sl.done_count + " 項" : "") : "";
    var el = document.getElementById("f-list-items");
    if (!el) return;
    if (!sl.items.length) {
      el.innerHTML = '<div class="empty-hint">清單是空的<br>到「搜尋」找商品，按「＋清單」加進來</div>';
      return;
    }
    el.innerHTML = sl.items.map(function (p) {
      var bc = esc(p.barcode).replace(/'/g, "\\'");
      var status = p.done ? "✓ 已放齊（放進車 " + p.fulfilled + " 件）" :
        "已放進車 " + p.fulfilled + " 件，還差 " + p.remaining + " 件";
      return '<div class="prod-row' + (p.done ? " done" : "") + '">' +
        '<div class="prod-main" onclick="APP.openDetail(\'' + bc + '\')">' +
        '<div class="prod-name">' + esc(p.name) + '</div>' +
        '<div class="prod-sub">' + priceHtml(p) + "　·　" + (p.shelf_text ? esc(p.shelf_text) : "沒有貨架位置") + '</div>' +
        '<div class="prod-sub">' + status + '</div>' +
        (p.health ? '<div class="item-sub warn">⚠ 健康護照：' + esc(p.health) + '</div>' : "") + '</div>' +
        '<div class="prod-actions">' +
        (p.can_nav ? '<button class="act-btn" onclick="APP.navTo(\'' + bc + '\')">導航</button>' : "") +
        '<div class="qty-box"><button class="qty-btn" onclick="APP.listQty(\'' + bc + '\',' + (p.wanted - 1) + ')">−</button>' +
        '<span class="qty-num">' + p.wanted + '</span>' +
        '<button class="qty-btn" onclick="APP.listQty(\'' + bc + '\',' + (p.wanted + 1) + ')">＋</button></div></div></div>';
    }).join("");
  }

  // 商品詳情（搜尋結果或清單點開）
  var detailQty = 1, detailData = null;
  function openDetail(barcode) {
    apiData("product_detail", barcode).then(function (d) {
      if (!d) return;
      if (d.error) { toast(d.error); return; }
      detailData = d;
      detailQty = 1;
      renderDetail();
      document.getElementById("f-detail").hidden = false;
    });
  }
  function closeDetail() {
    var el = document.getElementById("f-detail");
    if (el) el.hidden = true;
    detailData = null;
  }
  function detailStep(d) { detailQty = Math.max(1, Math.min(99, detailQty + d)); renderDetail(); }
  function detailAdd() {
    if (!detailData) return;
    var bc = detailData.barcode, n = detailQty;
    closeDetail();
    listAdd(bc, n);
  }
  function renderDetail() {
    var d = detailData, el = document.getElementById("f-detail-card");
    if (!d || !el) return;
    var bc = esc(d.barcode).replace(/'/g, "\\'");
    var lines = [
      "價格：" + priceHtml(d) + (d.discount_pct ? "（" + zhe(d.discount_pct) + "）" : ""),
      "位置：" + (d.shelf_text ? esc(d.shelf_text) + "（" + esc(d.shelf) + "）" : "沒有設定貨架位置，沒辦法導航"),
      "條碼：" + esc(d.barcode) + "　·　約 " + d.weight_g + " g",
    ];
    if (d.tags && d.tags.length) lines.push("成分標籤：" + d.tags.map(esc).join("、"));
    if (d.pairs && d.pairs.length) lines.push("搭配推薦：" + d.pairs.map(function (q) { return esc(q.name); }).join("、"));
    lines.push("購物車內：" + (d.cart_qty || 0) + " 件　·　清單上：" +
      (d.list ? "想買 " + d.list.wanted + " 件、還差 " + d.list.remaining + " 件" : "沒有"));
    el.innerHTML =
      '<div class="detail-head"><div class="detail-title">' + esc(d.name) + '</div>' +
      '<button class="act-btn" onclick="APP.closeDetail()">✕</button></div>' +
      lines.map(function (l) { return '<div class="detail-line">' + l + '</div>'; }).join("") +
      (d.health ? '<div class="health-warn">⚠ 健康護照：' + esc(d.health) + '</div>' : "") +
      '<div class="detail-actions">' +
      '<div class="qty-box"><button class="qty-btn" onclick="APP.detailStep(-1)">−</button><span class="qty-num">' + detailQty +
      '</span><button class="qty-btn" onclick="APP.detailStep(1)">＋</button></div>' +
      '<button class="act-btn primary" onclick="APP.detailAdd()">加入清單 ' + detailQty + ' 件</button>' +
      (d.shelf ? '<button class="act-btn" onclick="APP.navTo(\'' + bc + '\')">導航</button>' : "") + '</div>';
  }

  // 優惠頁：[ 個人推薦 ][ 促銷活動 ]
  var promoTabId = "personal";
  function promoTab(id) { promoTabId = id; if (lastState) renderPromos(lastState); }
  function promoProducts(list) {
    return (list || []).map(function (p) {
      var bc = esc(p.barcode).replace(/'/g, "\\'");
      return '<div class="pp-row"><span class="pp-name">' + esc(p.name) + "　" + money(p.price) +
        (p.shelf_text ? '<span class="muted">　' + esc(p.shelf_text) + '</span>' : "") +
        (p.health ? '<br><span class="item-sub warn">⚠ ' + esc(p.health) + '</span>' : "") + '</span>' +
        (p.can_nav ? '<button class="act-btn" onclick="APP.navTo(\'' + bc + '\')">導航</button>' : "") +
        '<button class="act-btn primary" onclick="APP.listAdd(\'' + bc + '\')">＋清單</button></div>';
    }).join("");
  }
  // AI 助理：對話區（有變才重畫，捲到最下面）、快捷問題
  var aiSig = "";
  // AI 回覆是 Markdown：marked 轉 HTML，DOMPurify 濾掉 script／事件屬性；第三方沒載入就退回純文字
  // 連結點了會讓 webview 跳離 app、圖片在離線機台也載不到 → 拿掉標籤（DOMPurify 會保留裡面的文字）
  var MD_PURIFY = {FORBID_TAGS: ["a", "img", "style", "form", "input", "button", "iframe", "video", "audio"]};
  function mdHtml(text) {
    text = text || "";
    if (window.marked && window.DOMPurify) {
      try { return DOMPurify.sanitize(marked.parse(text, {gfm: true, breaks: true}), MD_PURIFY); } catch (e) {}
    }
    return '<span class="plain">' + esc(text) + '</span>';
  }
  function renderAi(ai) {
    var msgs = ai.messages || [];
    var sig = msgs.length + "|" + (ai.busy ? 1 : 0) + "|" + (ai.error || "");
    var quick = document.getElementById("f-ai-quick");
    if (quick && !quick.childElementCount) quick.innerHTML = (ai.quick || []).map(function (q) {
      return '<div class="scope-chip" onclick="APP.aiAsk(this.textContent)">' + esc(q) + '</div>';
    }).join("");
    if (sig === aiSig) return;
    aiSig = sig;
    var el = document.getElementById("f-ai-msgs");
    if (!el) return;
    el.innerHTML = '<div class="ai-intro">問我食譜、商品怎麼用，或請我檢查購物車和清單有沒有漏買、有沒有更划算的優惠。' +
      '我會查店裡的商品，你同意的話也能幫你加進清單、開始導航。</div>' +
      msgs.map(function (m) {
        return (m.role === "user" ? '<div class="ai-msg user">' + esc(m.text) + '</div>'
                                  : '<div class="ai-msg ai md">' + mdHtml(m.text) + '</div>') +
          (m.products && m.products.length ? '<div>' + promoProducts(m.products) + '</div>' : "");
      }).join("") +
      (ai.busy ? '<div class="ai-msg ai thinking">思考中…（會查商品、看你的購物車）</div>' : "") +
      (ai.error ? '<div class="ai-err">' + esc(ai.error) + '</div>' : "");
    el.scrollTop = el.scrollHeight;
  }
  function aiAsk(text) {
    text = (text || "").trim();
    if (!text) return;
    callApi("ai_ask", text);
  }
  function aiSend() {
    commitComposition();
    var q = document.getElementById("f-ai-q");
    var text = q.value;
    q.value = "";
    toggleKbd(false);
    aiAsk(text);
  }
  function promoCard(c, applied) {
    return '<div class="pcard' + (applied ? " applied" : "") + '"><div class="pcard-head"><div>' +
      '<div class="pcard-kind">' + esc(c.kind_name) + '</div><div class="pcard-title">' + (applied ? "✓ " : "") + esc(c.title) + '</div>' +
      '<div class="pcard-detail">' + esc(c.detail) + '</div></div>' +
      '<div class="pcard-saved">' + (applied ? "−" : "省 ") + money(c.saved) + '</div></div>' +
      (c.progress !== undefined ? '<div class="pbar"><div style="width:' + Math.round(c.progress * 100) + '%"></div></div>' : "") +
      promoProducts(c.products) + '</div>';
  }
  function renderPromos(payload) {
    var el = document.getElementById("f-promo-cards");
    if (!el) return;
    document.querySelectorAll("#screen-promotions .promo-tab").forEach(function (t) {
      t.classList.toggle("active", t.dataset.ptab === promoTabId);
    });
    var pr = payload.promotions || {};
    var aiPanel = document.getElementById("f-ai-panel");
    el.hidden = promoTabId === "ai";
    if (aiPanel) aiPanel.hidden = promoTabId !== "ai";
    if (promoTabId === "ai") { renderAi(pr.ai || {}); return; }
    if (kbdT === KBD.ai) toggleKbd(false);
    var html = "";
    if (promoTabId === "personal") {
      var me = pr.personal;
      if (!me) { el.innerHTML = '<div class="empty-hint">商品資料庫是空的</div>'; return; }
      if (!me.applied.length && !me.near.length) {
        el.innerHTML = '<div class="empty-hint">還沒有可以用的優惠<br>店家用 python3 -m tools.product_admin promo-add 新增滿額、組合、多件優惠</div>';
        return;
      }
      html += '<div class="promo-sum">本次已省 <b>' + money(me.saved) + '</b>　·　還有 ' + me.near.length + ' 個優惠差一點</div>';
      if (me.applied.length) html += '<div class="promo-sec">已套用</div>' + me.applied.map(function (c) { return promoCard(c, true); }).join("");
      if (me.near.length) html += '<div class="promo-sec">差一點就能用<span class="sub">依「省下的錢 ÷ 還要多花的錢」排序</span></div>' +
        me.near.map(function (c) { return promoCard(c, false); }).join("");
    } else {
      var ev = pr.events || [];
      html += ev.length ? ev.map(function (c) {
        return '<div class="pcard"><div class="pcard-head"><div><div class="pcard-kind">' + esc(c.tag) + '</div>' +
          '<div class="pcard-title">' + esc(c.title) + '</div></div><div class="pcard-period">' + esc(c.period) + '</div></div>' +
          '<div class="pcard-detail">' + esc(c.body) + '</div>' + promoProducts(c.products) + '</div>';
      }).join("") : '<div class="empty-hint">目前沒有促銷活動</div>';
    }
    el.innerHTML = html;
  }

  var lastScreen = null;
  function render(payload) {
    if (!payload) return;
    var prevScreen = lastScreen;
    lastScreen = payload.screen;
    lastState = payload;
    if (payload.notice) toast(payload.notice);

    var assistEl = document.getElementById("f-assist-banner");
    if (payload.assist_open) {
      assistEl.textContent = "已通知店員（" + payload.assist_open.time + "）：" + payload.assist_open.reason +
        "——請在原地稍候，店員刷工作證即完成處理";
      assistEl.hidden = false;
    } else {
      assistEl.hidden = true;
    }

    var errEl = document.getElementById("f-global-error");
    if (payload.last_error) { errEl.textContent = payload.last_error; errEl.hidden = false; }
    else { errEl.hidden = true; }
    var loginErrEl = document.getElementById("f-login-error");
    if (loginErrEl) loginErrEl.textContent = payload.screen === "login" ? (payload.last_error || "") : "";

    document.body.classList.toggle("direct-mode", !!payload.direct);
    if (SHOPPING_FAMILY.indexOf(payload.screen) !== -1 || SHOPPING_FAMILY.indexOf(currentTab) !== -1 && payload.screen === "shopping") {
      if (SHOPPING_FAMILY.indexOf(currentTab) === -1) currentTab = "shopping";
      showScreen(currentTab);
    } else {
      currentTab = "shopping";
      showScreen(payload.screen);
    }

    // 載入會員資料：依資料庫裡真的有沒有已儲存的設定
    var nameEl = document.getElementById("f-loading-member-name");
    if (nameEl) nameEl.textContent = payload.member_name || payload.member_id || "會員";
    var sp = payload.saved_profile || {exists: false};
    var checklist = document.getElementById("f-loading-checklist");
    if (checklist) {
      if (sp.exists) {
        checklist.innerHTML =
          checkRow(true, "過敏原：" + listText(sp.allergens)) +
          checkRow(true, "葷素：" + (sp.diet || "未設定") + "　宗教飲食：" + listText(sp.religion)) +
          checkRow(true, "上次預算：" + sp.budget_text + "（" + sp.updated + " 儲存）");
      } else {
        checklist.innerHTML = checkRow(false, payload.is_guest ?
          "訪客身份：設定只用在這次購物，不會儲存" : "還沒有儲存過偏好設定");
      }
    }
    var branchA = document.getElementById("f-branch-a");
    if (branchA) branchA.style.opacity = sp.exists ? "1" : "0.45";

    // 預算：剛進到預算這一步時，依目前的值（情境 A 讀回來的、或從「我的」改過的）預先選好
    if (payload.screen === "budget" && prevScreen !== "budget") {
      var b = payload.budget;
      var preset = b == null ? "unlimited" : String(b);
      var custom = document.getElementById("f-budget-custom");
      var isPreset = ["500", "1000", "1500", "unlimited"].indexOf(preset) !== -1;
      if (custom) custom.value = isPreset ? "" : preset;
      budgetPick(preset);
    }

    // 偏好精靈：反映目前已選項目
    document.querySelectorAll("#screen-allergens .chip[data-name]").forEach(function (el) {
      el.classList.toggle("selected", payload.wizard_profile.allergens.indexOf(el.dataset.name) !== -1);
    });
    document.querySelectorAll("#screen-diet .radio-row[data-value]").forEach(function (el) {
      el.classList.toggle("selected", payload.wizard_profile.diet === el.dataset.value);
    });
    document.querySelectorAll("#screen-religion .chip-row[data-name]").forEach(function (el) {
      el.classList.toggle("selected", payload.wizard_profile.religion.indexOf(el.dataset.name) !== -1);
    });

    // 購物主畫面
    var header = document.getElementById("f-shop-header");
    if (header) {
      var budgetText = payload.budget != null ? ("$" + payload.budget.toFixed(0)) : "不限";
      header.textContent = (payload.member_name || payload.member_id || "訪客") +
        "　總額 = $" + payload.cart_total.toFixed(0) + " ／ 預算 = " + budgetText;
    }
    var fillEl = document.getElementById("f-progress-fill");
    if (fillEl) {
      var rawPct = payload.budget ? (payload.cart_total / payload.budget) * 100 : 0;
      var pct = Math.min(100, rawPct);
      fillEl.style.width = pct.toFixed(0) + "%";
      fillEl.classList.toggle("over-budget", rawPct > 100);
      var pctEl = document.getElementById("f-progress-pct");
      if (pctEl) {
        if (!payload.budget) pctEl.textContent = "無預算上限";
        else if (rawPct > 100) pctEl.textContent = "超出預算 " + money(payload.cart_total - payload.budget);
        else pctEl.textContent = rawPct.toFixed(0) + "% 已使用，剩 " + money(payload.budget - payload.cart_total);
      }
    }
    var countEl = document.getElementById("f-cart-count-line");
    if (countEl) countEl.textContent = "購物車 = " + payload.cart_count + " 件";
    var coSum = document.getElementById("f-checkout-sum");
    var savedAll = (payload.cart_list_total || 0) - (payload.cart_total || 0);
    if (coSum) coSum.textContent = "購物車 " + payload.cart_count + " 件　應付 " + money(payload.cart_total || 0) +
      (savedAll > 0.005 ? "（省 " + money(savedAll) + "）" : "");
    var cd = document.getElementById("f-cart-discounts");
    if (cd) cd.innerHTML = discountLines(payload, false);

    renderCartItems("f-cart-items", payload.cart_items, true);
    renderCartItems("f-co-items", payload.cart_items, true);

    var coTotals = document.getElementById("f-co-totals");
    if (coTotals) {
      var saved = (payload.cart_list_total || payload.cart_total) - payload.cart_total;
      coTotals.innerHTML =
        (saved > 0.005 ? '<div>商品原價 = ' + money(payload.cart_list_total) + '</div>' + discountLines(payload, true) : "") +
        '<div class="final">應付金額 = ' + money(payload.cart_total) + (saved > 0.005 ? "（已為您省 " + money(saved) + "）" : "") + '</div>' +
        (payload.budget ? '<div>' + (payload.budget_remaining >= 0 ? "預算剩 " + money(payload.budget_remaining) :
          "超出預算 " + money(-payload.budget_remaining)) + '</div>' : "");
    }

    var pendingWrap = document.getElementById("f-pending-box-wrap");
    if (pendingWrap) {
      if (payload.awaiting_gate_entry) {
        // 精靈走完了，但 BLE 還沒判定推車通過門口。這時候狀態機還在
        // 「已登入、未進管制區」，掃碼會被拒絕——所以要明講在等什麼，
        // 不要讓畫面看起來已經可以開始購物了。
        pendingWrap.innerHTML =
          '<div class="pending-box"><div class="mode-badge">等待進入管制區</div>' +
          '<div class="pending-line">請推車通過管制區入口，系統會自動偵測進場</div>' +
          '<div class="pulse-row"><div class="pulse-dot"></div>偵測中 ... 進場前掃碼不會被受理</div></div>';
      } else if (payload.pending_item_barcode) {
        var modeText = payload.pending_item_mode === "remove" ? "移除購物車" : "加入購物車";
        var pi = payload.pending_item || {name: payload.pending_item_barcode};
        var priceLine = "";
        if (pi.price != null) {
          priceLine = '<div class="pending-line">' +
            (pi.list_price > pi.price + 0.005 ? '<span class="price-old">' + money(pi.list_price) + '</span>' : "") +
            money(pi.price) + '　→ ' + (payload.pending_item_mode === "remove" ? "移除" : "加入") + '後總額 ' + money(pi.total_after) +
            (pi.remaining_after != null ? (pi.remaining_after >= 0 ? "（預算剩 " + money(pi.remaining_after) + "）" :
              "（超出預算 " + money(-pi.remaining_after) + "）") : "") + '</div>';
        }
        pendingWrap.innerHTML =
          '<div class="pending-box">' +
          '<div class="mode-badge">系統判定：' + modeText + '</div>' +
          '<div class="pending-line">' + esc(pi.name) + '</div>' + priceLine +
          (pi.health ? '<div class="health-warn">⚠ 健康護照：' + esc(pi.health) + '</div>' : "") +
          '<div class="pulse-row"><div class="pulse-dot"></div>核對中 ...　目前重量 ' +
          (payload.current_weight_g != null ? payload.current_weight_g.toFixed(1) + 'g' : '（無讀數）') + '</div>' +
          '</div>';
      } else if (payload.unscanned_baseline_g != null) {
        pendingWrap.innerHTML =
          '<div class="pending-box"><div class="mode-badge">偵測到重量變化，尚未掃碼</div>' +
          '<div class="pending-line">變化前基準值：' + payload.unscanned_baseline_g.toFixed(1) + 'g　目前：' +
          (payload.current_weight_g != null ? payload.current_weight_g.toFixed(1) + 'g' : '（無讀數）') + '</div>' +
          '<div class="pulse-row"><div class="pulse-dot"></div>請掃描剛才拿取／放入的商品</div></div>';
      } else {
        pendingWrap.innerHTML = "";
      }
    }

    renderNav(payload);
    renderList(payload);
    renderPromos(payload);

    // 重量異常
    var waFacts = document.getElementById("f-wa-facts");
    if (waFacts) {
      var lines = [];
      if (payload.pending_item_barcode) {
        lines.push("比對中商品：條碼 " + esc(payload.pending_item_barcode) + "　自動判定方向：" +
          (payload.pending_item_mode === "remove" ? "移除" : "加入"));
      } else {
        lines.push("這筆是「拿取／放入後忘記掃碼」逾時觸發的異常，沒有對應的條碼可核對");
      }
      lines.push("目前秤重讀數 = " + (payload.current_weight_g != null ? payload.current_weight_g.toFixed(1) + "g" : "（無讀數）"));
      lines.push("感測器狀態 = " + (payload.sensor_connected ? "正常" : "已斷線"));
      waFacts.innerHTML = lines.map(function (l) { return "<div>" + l + "</div>"; }).join("");
    }

    var waStaff = document.getElementById("f-wa-staff");
    if (waStaff) {
      waStaff.textContent = payload.staff_pending === "rezero" ?
        "已送出歸零申請：等待店員刷工作證確認（確認後以目前重量為新基準）" :
        payload.staff_pending === "void" ?
        "已送出放棄申請：這次是沒掃碼的重量變化，等待店員刷工作證確認" : "";
    }

    // 我的
    var pfTag = document.getElementById("f-pf-tag");
    if (pfTag) pfTag.textContent = payload.is_guest ? "訪客" : "會員";
    var pfMember = document.getElementById("f-pf-member");
    if (pfMember) pfMember.textContent = (payload.member_name || "—") + "　（" + (payload.member_id || "未登入") + "）";
    var pfGuest = document.getElementById("f-pf-guest");
    if (pfGuest) pfGuest.textContent = payload.is_guest ?
      "訪客身份：偏好只用在這次購物、不會儲存，也沒有消費紀錄" : "";
    document.querySelectorAll("#screen-profile .opt[data-value]").forEach(function (el) {
      var v = payload.budget == null ? "unlimited" : String(payload.budget);
      el.classList.toggle("opt-selected", el.dataset.value === v);
    });
    var pfPrefs = document.getElementById("f-pf-prefs");
    if (pfPrefs) {
      var wp = payload.wizard_profile;
      pfPrefs.innerHTML = [["過敏原", listText(wp.allergens)], ["葷素習慣", wp.diet || "未設定"],
                           ["宗教飲食", listText(wp.religion)]].map(function (r) {
        return '<div class="pref-row"><span class="pref-key">' + r[0] + '</span><span class="pref-val">' +
          esc(r[1]) + '</span></div>';
      }).join("");
    }
    var pfTx = document.getElementById("f-pf-tx");
    if (pfTx) {
      var txs = payload.recent_transactions || [];
      pfTx.innerHTML = txs.length ? txs.map(function (t) {
        return '<div class="tx-row"><span>' + esc(t.paid_at) + '　<span class="tx-meta">' + t.item_count + ' 件' +
          (t.method ? "・" + esc(t.method) : "") + '</span></span><span>$' + t.total.toFixed(0) + '</span></div>';
      }).join("") : '<div style="color:#999;padding:8px 0;">' +
        (payload.is_guest ? "訪客沒有消費紀錄" : "還沒有消費紀錄") + '</div>';
    }

    var exitAmount = document.getElementById("f-exit-amount");
    if (exitAmount) exitAmount.textContent = "應付金額 $" + payload.cart_total.toFixed(0) + " 已成功扣款";
    var exitTimer = document.getElementById("f-exit-timer");
    exitDeadline = payload.exit_deadline_ms || null;
    if (exitTimer) exitTimer.textContent = exitDeadline ? exitText(exitDeadline) : (payload.exit_countdown || "--:--");

    // 感測器狀態燈號：這一格原本是設計稿裡寫死的「✓ 感測器正常」，不管實際
    // 上有沒有秤重資料都長一樣——而「完全沒有秤重讀數」正是掃碼會被狀態機
    // 拒絕的主因（見 CartStateMachine._on_item_scanned 開頭的檢查），畫面卻
    // 顯示一切正常，等於在誤導人。改成反映真實狀態。
    var sensorText = document.getElementById("f-sensor-text");
    if (sensorText) {
      if (!payload.sensor_connected) sensorText.textContent = "感測器斷線";
      else if (!payload.has_weight_reading) sensorText.textContent = "無秤重資料";
      else sensorText.textContent = "感測器正常";
    }

    // 唯讀診斷面板
    var scanStatus = document.getElementById("dev-scan-status");
    if (scanStatus) {
      scanStatus.textContent = "最近收到的條碼：" + (payload.last_scan || "（尚未收到任何條碼）");
    }
    var weightStatus = document.getElementById("dev-weight-status");
    if (weightStatus) {
      weightStatus.textContent =
        "秤重：" + (payload.current_weight_g != null ? payload.current_weight_g.toFixed(1) + " g" : "（尚未收到讀數）") +
        "　感測器連線 = " + (payload.sensor_connected ? "正常" : "斷線");
    }
    var gateStatus = document.getElementById("dev-gate-status");
    if (gateStatus) {
      gateStatus.textContent = "門口 BLE 判定次數：" + payload.gate_events +
        (payload.awaiting_gate_entry ? "　（目前狀態：等待進入管制區）" : "");
    }

    var dump = document.getElementById("dev-state-dump");
    if (dump) dump.textContent = JSON.stringify(payload, null, 1);
  }

  document.body.addEventListener("click", function (e) {
    var nav = e.target.closest(".navitem[data-tab]");
    if (nav) showTab(nav.dataset.tab);
  });

  // 條碼由 evdev 直接從 /dev/input/event* 讀取（drivers/barcode_scanner.py），
  // 完全不經過前端——掃描器的按鍵事件被 grab() 獨佔，這個頁面收不到、也不需要
  // 收到。所以這裡沒有任何「把按鍵拼成條碼」的邏輯，只留下 Esc 退出。
  document.getElementById("f-confirm-ok").addEventListener("click", function () {
    var act = confirmAction;
    closeConfirm();
    if (act) act();
  });
  // 搜尋框裡按 Esc 只是離開搜尋框，不會關掉程式。
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    var a = document.activeElement;
    if (a && a.tagName === "INPUT") { a.blur(); return; }
    if (!document.getElementById("f-detail").hidden) { closeDetail(); return; }
    if (!document.getElementById("f-confirm").hidden) { closeConfirm(); return; }
    callApi("quit");
  });
  var aiBox = document.getElementById("f-ai-q");
  if (aiBox) {
    aiBox.addEventListener("click", function () { toggleKbd(true, "ai"); });
    aiBox.addEventListener("keydown", function (e) { if (e.key === "Enter") APP.aiSend(); });
  }
  var searchBox = document.getElementById("f-search-q");
  if (searchBox) {
    searchBox.addEventListener("input", scheduleSearch);
    // 點搜尋框就打開注音鍵盤（inputmode="none"：不叫系統的螢幕鍵盤；接實體鍵盤也照樣能打）
    searchBox.addEventListener("click", function () { toggleKbd(true, "search"); });
    searchBox.addEventListener("keydown", function (e) { if (e.key === "Enter") { clearTimeout(searchTimer); runSearch(); searchBox.blur(); } });
  }

  function boot() {
    if (window.pywebview && window.pywebview.api) {
      window.pywebview.api.get_state().then(render);
    } else {
      setTimeout(boot, 200);
    }
  }

  window.addEventListener("pywebviewready", boot);
  setTimeout(boot, 500); // 保險：萬一 pywebviewready 事件沒發生也能啟動

  window.APP = {
    callApi: callApi, showTab: showTab, clockText: clockText, exitText: exitText, toast: toast, toggleDevPanel: toggleDevPanel,
    wizardToggle: wizardToggle, wizardSetDiet: wizardSetDiet,
    budgetPick: budgetPick, confirmBudget: confirmBudget, selectPay: selectPay,
    confirmPayment: confirmPayment, profileCustomBudget: profileCustomBudget, navTo: navTo, cancelNav: cancelNav,
    render: render, setPos: setPos,
    searchClear: searchClear, setScope: setScope, listAdd: listAdd, listQty: listQty,
    toggleKbd: toggleKbd, kbdType: kbdType, kbdBack: kbdBack, kbdMode: kbdSwitch, kbdPick: kbdPick,
    askCheckout: askCheckout, closeConfirm: closeConfirm,
    promoTab: promoTab, aiAsk: aiAsk, aiSend: aiSend, openDetail: openDetail, closeDetail: closeDetail, detailStep: detailStep, detailAdd: detailAdd,
  };
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
