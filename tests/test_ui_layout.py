"""15 頁版面與前端互動（Playwright 版面/互動測試，選用）

這支不需要任何硬體，但需要安裝 playwright 與一份 chromium：
    pip install playwright && playwright install chromium

跑法（在專案根目錄）：
    python3 tests/test_ui_layout.py

如果環境裡沒有 playwright，跳過這支即可——tests/test_app_gui_bridge.py
（純 Python、不需要瀏覽器）才是必跑的那支。
"""
import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.store import layout as store_layout  # noqa: E402

HTML = (Path(__file__).resolve().parent.parent / "ui" / "templates" / "index.html").as_uri()
OUT = Path(__file__).resolve().parent
SCREENS = ["main", "login", "loading_profile", "allergens", "diet", "religion", "budget",
           "search", "shopping", "navigation", "promotions", "profile", "weight_alert", "checkout", "exit_confirm"]

_LAY = store_layout.load()


def _nav(code):
    """跟 ui/bridge.Bridge._nav_item 一樣的位置欄位。"""
    return json.dumps({"shelf": code, "shelf_text": store_layout.describe(_LAY, code),
                       "instruction": store_layout.instruction(_LAY, code),
                       "route": [list(q) for q in store_layout.route(_LAY, code)],
                       "spot": list(store_layout.slot_point(_LAY, code))}, ensure_ascii=False)


# 假的 pywebview api：記錄前端呼叫了什麼，並回一個合理的 payload 讓 render() 跑得動
STUB = ("var STORE = " + json.dumps(store_layout.to_client(_LAY), ensure_ascii=False) + ";\n"
        + "var NAV_L4 = " + _nav("L4") + ";\nvar NAV_R2 = " + _nav("R2") + ";\n") + """
window.__calls = [];
window.__nav = null;
var NAV_ITEM = Object.assign({barcode:"PEANUT", name:"花生醬", price:80, list_price:80, discount_pct:0, cart_qty:0,
                              health:"含花生（過敏原：花生）"}, NAV_R2);
var SEARCH = {query:"", scope:"", total:2, scopes:[{id:"",name:"全部"},{id:"L",name:"左架"},{id:"R",name:"右架"},{id:"sale",name:"特價"}],
  results:[
    Object.assign({barcode:"4710018001234", name:"統一陽光豆漿 300ml", price:25, list_price:25, discount_pct:0, cart_qty:1,
                   health:"", in_list:1}, NAV_L4),
    Object.assign({barcode:"PEANUT", name:"花生醬", price:64, list_price:80, discount_pct:20, cart_qty:0,
                   health:"含花生（過敏原：花生）", in_list:0}, NAV_R2)]};
function payload(over) {
  return Object.assign({
    screen: "shopping", last_error: null, member_id: "MEMBER-0001", member_name: "測試會員 A",
    wizard_profile: {allergens: [], diet: null, religion: []}, budget: 1000,
    cart_items: [{name:"統一陽光豆漿 300ml", quantity:1, subtotal:25}],
    cart_count: 1, cart_total: 25, pending_item_barcode: null, pending_item_mode: null,
    unscanned_baseline_g: null, current_weight_g: 320.0, sensor_connected: true,
    sm_state: "shopping", exit_countdown: null,
    has_weight_reading: true, last_scan: null, gate_events: 0, awaiting_gate_entry: false,
    notice: null, staff_pending: null, assist_open: null, is_guest: false,
    saved_profile: {exists: false}, recent_transactions: [],
    cart_list_total: 25, budget_remaining: 975, pending_item: null,
    shopping_list: {items: [
      Object.assign({barcode:"4710018001234", name:"統一陽光豆漿 300ml", price:25, list_price:25, discount_pct:0, cart_qty:1,
                     health:"", wanted:2, fulfilled:1, remaining:1, done:false, can_nav:true}, NAV_L4),
      Object.assign({barcode:"PEANUT", name:"花生醬", price:80, list_price:80, discount_pct:0, cart_qty:1,
                     health:"含花生（過敏原：花生）", wanted:1, fulfilled:1, remaining:0, done:true, can_nav:false}, NAV_R2)
    ], remaining_qty: 1, remaining_cost: 25, done_count: 1},
    nav: window.__nav,
    cart_subtotal: 25, cart_discounts: [],
    promotions: {
      personal: {saved: 30, applied: [{kind:"threshold", kind_name:"滿額折扣", title:"滿 $300 折 $30", detail:"已達門檻", saved:30, products:[]}],
        near: [{kind:"multibuy", kind_name:"單品多件", title:"花生醬 2 件 $128", detail:"再拿 1 件", saved:32, progress:0.5,
                products:[{barcode:"PEANUT", name:"花生醬", price:80, shelf_text:"右架・右側・後段", can_nav:true, health:""}]}],
        },
      ai: {quick:["用購物車做菜"], busy:false, error:null,
           messages:[{role:"user", text:"可以做什麼？"},
                     {role:"ai", text:"可以做花生醬吐司", products:[{barcode:"PEANUT", name:"花生醬", price:80, shelf_text:"右架", can_nav:true, health:""}]}]},
      events: [{tag:"限時", title:"週末飲料節", period:"12/5–12/7", body:"第二件 6 折",
                products:[{barcode:"SALAD", name:"即期沙拉", price:30, shelf_text:"", can_nav:false, health:""}]}]},
    store: STORE, cart_pos: {status: "none"}
  }, over || {});
}
window.pywebview = { api: new Proxy({}, { get: function (t, name) {
  return function () {
    var args = Array.prototype.slice.call(arguments);
    window.__calls.push({name: String(name), args: args});
    var over = {};
    if (name === "on_scan_input") over = {last_scan: args[0]};
    if (name === "search_products") return Promise.resolve(Object.assign({}, SEARCH, {query: args[0] || "", scope: args[1] || ""}));
    if (name === "product_detail") return Promise.resolve(Object.assign({}, NAV_ITEM, {tags:["花生"], weight_g:340, pairs:[],
                                                                          list:null}));
    if (name === "set_nav_target") window.__nav = args[0] ? NAV_ITEM : null;
    over.nav = window.__nav;
    return Promise.resolve(payload(over));
  };
}})};
"""


async def main():
    failures = []
    async with async_playwright() as pw:
        # 開發沙盒裡的 chromium 放在固定路徑；一般環境用 playwright 自己裝的那份。
        import os
        _exe = "/opt/pw-browsers/chromium"
        _launch = {"executable_path": _exe} if os.path.exists(_exe) else {}
        browser = await pw.chromium.launch(**_launch)
        # 故意用比設計稿 1280 矮的視窗，重現實機上底部導覽列被裁掉的情境
        page = await browser.new_page(viewport={"width": 720, "height": 1180})
        await page.add_init_script(STUB)
        await page.goto(HTML)
        await page.wait_for_timeout(800)

        for sid in SCREENS:
            await page.evaluate(
                "sid => { document.querySelectorAll('.screen').forEach(e => "
                "e.classList.toggle('active', e.id === 'screen-' + sid)); }", sid)
            await page.wait_for_timeout(120)
            m = await page.evaluate("""sid => {
                const el = document.getElementById('screen-' + sid);
                const cs = getComputedStyle(el);
                return {dir: cs.flexDirection, h: el.clientHeight, sh: el.scrollHeight,
                        bodyOverflow: document.body.scrollWidth > document.body.clientWidth};
            }""", sid)
            ok_dir = m["dir"] == "column"
            ok_fit = m["sh"] <= m["h"] + 1
            if not ok_dir:
                failures.append(f"{sid}: flex-direction={m['dir']}（應為 column）")
            if not ok_fit:
                failures.append(f"{sid}: 內容溢出 scrollHeight={m['sh']} > clientHeight={m['h']}")
            if m["bodyOverflow"]:
                failures.append(f"{sid}: 水平溢出")
            print(f"  {sid:<16} dir={m['dir']:<8} {m['sh']}/{m['h']}  {'OK' if ok_dir and ok_fit else 'FAIL'}")

        # 底部導覽列要真的在可視範圍內
        await page.evaluate("document.querySelectorAll('.screen').forEach(e => "
                            "e.classList.toggle('active', e.id === 'screen-shopping'))")
        nav = await page.evaluate("""() => {
            const el = document.querySelector('#screen-shopping .bottomnav');
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return {top: r.top, bottom: r.bottom, vh: window.innerHeight};
        }""")
        if nav is None:
            failures.append("找不到購物畫面的底部導覽列")
        else:
            print(f"  bottomnav bottom={nav['bottom']:.0f} viewport={nav['vh']}")
            if nav["bottom"] > nav["vh"] + 1:
                failures.append(f"底部導覽列被裁掉（bottom={nav['bottom']:.0f} > {nav['vh']}）")
        await page.screenshot(path=str(OUT / "shot_shopping.png"))

        # 感測器燈號要跟著 payload 變
        await page.evaluate("""() => window.APP.render({
            screen:'shopping', last_error:null, member_id:'X', member_name:'X',
            wizard_profile:{allergens:[],diet:null,religion:[]}, budget:null,
            cart_items:[], cart_count:0, cart_total:0, pending_item_barcode:null,
            pending_item_mode:null, unscanned_baseline_g:null, current_weight_g:null,
            sensor_connected:true, sm_state:'shopping', exit_countdown:null,
            has_weight_reading:false, last_scan:null, gate_events:0, awaiting_gate_entry:false })""")
        txt = await page.text_content("#f-sensor-text")
        if txt.strip() == "無秤重資料":
            print("  感測器燈號跟著 payload 變  OK")
        else:
            failures.append(f"感測器燈號錯誤：text={txt!r}")

        # ------------------------------------------------------------------
        # 2026-10-28 新增的按鈕都要真的呼叫到 Python（不是跳「尚未實作」）
        async def calls_after(js):
            await page.evaluate("window.__calls = []")
            await page.evaluate(js)
            await page.wait_for_timeout(150)
            return await page.evaluate("window.__calls")

        def has(calls, name, *args):
            return any(c["name"] == name and list(c["args"][:len(args)]) == list(args) for c in calls)

        await page.evaluate("window.pywebview.api.get_state().then(window.APP.render)")
        await page.wait_for_timeout(150)
        await page.click("#screen-shopping .navitem[data-tab='profile']")
        await page.wait_for_timeout(150)
        active = await page.evaluate("document.querySelector('.screen.active').id")
        if active != "screen-profile":
            failures.append(f"點「我的」沒有切到我的分頁：{active}")
        else:
            print("  「我的」分頁可以切換  OK")
        await page.screenshot(path=str(OUT / "shot_profile.png"))
        # 狀態列：每頁都有系統時鐘（24 小時制、年月日星期）與「已上電」；不被右上角 DEV／✕ 蓋住
        clk = await page.evaluate("""() => {
            const f = window.APP.clockText, cs = Array.from(document.querySelectorAll('.sys-clock'));
            const bar = document.querySelector('.screen.active .sys-right').getBoundingClientRect();
            const tb = document.getElementById('app-toolbar').getBoundingClientRect();
            return [f(new Date(2026, 11, 1, 1, 2)), f(new Date(2026, 11, 6, 13, 5)), f(new Date(2027, 0, 3, 0, 0)),
                    cs.length, document.querySelectorAll('.sysbar').length, new Set(cs.map(e => e.textContent)).size,
                    /^\\d{4}年\\d{1,2}月\\d{1,2}日\\([日一二三四五六]\\) \\d{2}:\\d{2}$/.test(cs[0].textContent),
                    Array.from(document.querySelectorAll('.sys-power')).every(e => e.textContent === '已上電'),
                    document.body.innerHTML.includes('10:25 AM') || document.body.innerHTML.includes('🔋'),
                    bar.right <= tb.left]; }""")
        if (clk[:3] == ["2026年12月1日(二) 01:02", "2026年12月6日(日) 13:05", "2027年1月3日(日) 00:00"]
                and clk[3] == clk[4] == 14 and clk[5] == 1 and clk[6] and clk[7] and not clk[8] and clk[9]):
            print("  狀態列：14 頁（離場頁本來就只有「付款完成」）都是系統時鐘（2026年12月1日(二) 01:02，24 小時制）＋「已上電」，不被 DEV／✕ 蓋住  OK")
        else:
            failures.append(f"狀態列時鐘不對：{clk}")
        # 離場倒數：狀態沒變、後端不推送時，前端照截止時間每秒自己倒數（2026-12-02 現場 bug：停在第一次的數字）
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.screen = 'exit_confirm';
            p.sm_state = 'awaiting_exit'; p.exit_countdown = '01:05'; p.exit_deadline_ms = Date.now() + 65500; window.APP.render(p); })""")
        await page.wait_for_timeout(150)
        t0 = await page.text_content("#f-exit-timer")
        await page.wait_for_timeout(2100)
        t1 = await page.text_content("#f-exit-timer")
        if t0 == "01:05" and t1 in ("01:03", "01:02"):
            print(f"  離場倒數：沒有新推送也每秒往下數（{t0} → 2 秒後 {t1}）  OK")
        else:
            failures.append(f"離場倒數沒在動：{t0!r} → {t1!r}")
        checks = [
            ("document.querySelector(\"#screen-profile .opt[data-value='1500']\").click()",
             ("set_session_budget", "1500"), "我的：預算選項"),
            ("document.querySelector('#screen-profile .btn-outline').click()", ("edit_preferences",), "我的：重新設定偏好"),
            ("document.querySelector('#screen-checkout .back-btn').click()", ("unlock_checkout",), "結帳：返回繼續選購"),
            ("document.querySelector('#screen-checkout .btn-primary').click()", ("confirm_payment", "LINE Pay"),
             "結帳：確認付款帶付款方式"),
            ("document.querySelectorAll('#screen-weight_alert .btn-dashed')[0].click()", ("request_rezero",),
             "秤重異常：重新校準歸零"),
            ("document.querySelectorAll('#screen-weight_alert .btn-dashed')[1].click()",
             ("request_assistance", "weight_alert"), "秤重異常：呼叫店員"),
            ("document.querySelector('#screen-exit_confirm .btn-dashed').click()",
             ("request_assistance", "exit_confirm"), "離場確認：需要協助"),
        ]
        for js, want, label in checks:
            calls = await calls_after(js)
            if has(calls, *want):
                print(f"  {label}  OK")
            else:
                failures.append(f"{label} 沒有呼叫 {want}：{calls}")

        # 載入畫面依已儲存的設定顯示；協助橫幅；預算預選
        await page.evaluate("""() => window.APP.render(Object.assign({}, {
            screen:'loading_profile', last_error:null, member_id:'MEMBER-0001', member_name:'測試會員 A',
            wizard_profile:{allergens:[],diet:null,religion:[]}, budget:null, cart_items:[], cart_count:0,
            cart_total:0, pending_item_barcode:null, pending_item_mode:null, unscanned_baseline_g:null,
            current_weight_g:null, sensor_connected:true, sm_state:'logged_in_outside_zone', exit_countdown:null,
            has_weight_reading:false, last_scan:null, gate_events:0, awaiting_gate_entry:false, notice:null,
            staff_pending:null, is_guest:false, recent_transactions:[],
            assist_open:{reason:'呼叫店員協助', time:'10/28 21:00'},
            saved_profile:{exists:true, allergens:['花生'], diet:'蛋奶素', religion:[], budget_text:'$500',
                           updated:'10/28 20:00'} }))""")
        cl = await page.text_content("#f-loading-checklist")
        banner_hidden = await page.evaluate("document.getElementById('f-assist-banner').hidden")
        if "花生" in cl and "蛋奶素" in cl and "$500" in cl:
            print("  載入畫面顯示已儲存的設定  OK")
        else:
            failures.append(f"載入畫面清單錯誤：{cl!r}")
        if not banner_hidden:
            print("  待處理的協助請求顯示橫幅  OK")
        else:
            failures.append("有待處理的協助請求，但橫幅沒有顯示")
        await page.screenshot(path=str(OUT / "shot_loading_profile.png"))
        await page.evaluate("""() => window.APP.render(Object.assign({}, {
            screen:'budget', last_error:null, member_id:'MEMBER-0001', member_name:'A',
            wizard_profile:{allergens:[],diet:null,religion:[]}, budget:500, cart_items:[], cart_count:0,
            cart_total:0, sensor_connected:true, has_weight_reading:false, gate_events:0, sm_state:'x',
            saved_profile:{exists:false}, recent_transactions:[] }))""")
        sel = await page.evaluate("Array.from(document.querySelectorAll('#screen-budget .opt-selected'))"
                                  ".map(e => e.dataset.value)")
        if sel == ["500"]:
            print("  預算畫面預先選好已儲存的預算  OK")
        else:
            failures.append(f"預算預選錯誤：{sel}")

        # ------------------------------------------------------------------
        # 2026-11-30：搜尋（全庫）→ 清單 → 購物車；導航只從「導航」按鈕啟動，在導航頁取消
        await page.evaluate("window.pywebview.api.get_state().then(window.APP.render)")
        await page.wait_for_timeout(150)
        n_tabs = await page.evaluate("Array.from(document.querySelectorAll('#screen-shopping .navitem')).map(e => e.dataset.tab)")
        co_nav = await page.evaluate("!!document.querySelector('#screen-checkout .bottomnav')")
        if n_tabs == ["search", "navigation", "shopping", "promotions", "profile"] and not co_nav:
            print("  底部導覽：搜尋、導航、購物、優惠、我的；結帳頁沒有導覽列（鎖定中跳不出去）  OK")
        else:
            failures.append(f"底部導覽不對：{n_tabs} 結帳頁有導覽列={co_nav}")
        calls = await calls_after("document.querySelector(\"#screen-shopping .navitem[data-tab='search']\").click()")
        await page.wait_for_timeout(150)
        rows = await page.evaluate("document.querySelectorAll('#f-search-results .prod-row').length")
        scopes = await page.evaluate("Array.from(document.querySelectorAll('#f-search-scopes .scope-chip')).map(e => e.textContent)")
        if has(calls, "search_products") and rows == 2 and scopes == ["全部", "左架", "右架", "特價"]:
            print("  搜尋：進搜尋頁就列出全庫、範圍篩選（全部／左架／右架／特價）  OK")
        else:
            failures.append(f"搜尋頁不對：rows={rows} scopes={scopes} calls={calls}")
        await page.evaluate("window.__calls = []")
        await page.fill("#f-search-q", "豆漿")
        await page.wait_for_timeout(400)
        calls = await page.evaluate("window.__calls")
        if has(calls, "search_products", "豆漿", ""):
            print("  搜尋：打字後自動搜尋（帶關鍵字）  OK")
        else:
            failures.append(f"打字沒有搜尋：{calls}")
        await page.screenshot(path=str(OUT / "shot_search.png"))
        calls = await calls_after("document.querySelector('#f-search-results .prod-row .act-btn.primary').click()")
        if has(calls, "list_add", "4710018001234", 1):
            print("  搜尋：＋清單 呼叫 list_add(條碼, 1)  OK")
        else:
            failures.append(f"＋清單沒有呼叫 list_add：{calls}")
        await page.click("#f-search-results .prod-row:nth-child(2) .prod-main")
        await page.wait_for_timeout(150)
        det = await page.evaluate("[document.getElementById('f-detail').hidden, document.getElementById('f-detail-card').textContent]")
        if not det[0] and "花生醬" in det[1] and "右架・右側・後段" in det[1] and "健康護照" in det[1]:
            print("  搜尋：點商品 → 詳情（價格、位置、健康護照）  OK")
        else:
            failures.append(f"商品詳情不對：{det}")
        await page.screenshot(path=str(OUT / "shot_detail.png"))
        await page.click("#f-detail .qty-btn:nth-child(3)")
        calls = await calls_after("document.querySelector('#f-detail .act-btn.primary').click()")
        hidden = await page.evaluate("document.getElementById('f-detail').hidden")
        if has(calls, "list_add", "PEANUT", 2) and hidden:
            print("  詳情：件數 ＋ 後加入清單 list_add(條碼, 2)、關閉詳情  OK")
        else:
            failures.append(f"詳情加入清單不對：{calls} hidden={hidden}")
        calls = await calls_after("document.querySelector('#f-search-results .prod-row:nth-child(2) .act-btn:not(.primary)').click()")
        await page.wait_for_timeout(150)
        active = await page.evaluate("document.querySelector('.screen.active').id")
        title = await page.text_content("#f-nav-title")
        route = await page.evaluate("(document.querySelector('#f-nav-map polyline')||{getAttribute:()=>''}).getAttribute('points')")
        info = await page.text_content("#f-nav-info")
        cancel_hidden = await page.evaluate("document.getElementById('f-nav-cancel').hidden")
        if (has(calls, "set_nav_target", "PEANUT") and active == "screen-navigation" and title == "正在導航到 花生醬"
                and route and len(route.split()) >= 3 and "在貨架右側" in info and "健康護照" in info and not cancel_hidden):
            print("  導航鍵 → 跳到導航頁：「正在導航到 花生醬」、路線、說明、取消鈕  OK")
        else:
            failures.append(f"導航跳轉不對：{active} {title!r} {route!r} {info!r} cancel_hidden={cancel_hidden}")
        shelves = await page.evaluate("""() => [document.querySelectorAll('#f-nav-map svg rect').length,
            Array.from(document.querySelectorAll('#f-nav-map svg text')).filter(t => /writing-mode/.test(t.getAttribute('style') || ''))
                 .map(t => t.textContent)]""")
        if shelves == [6, ["左牆", "右牆"]]:      # 2 座貨架 + 3 面靠牆 + 定位點的菱形；左右牆直書（後牆是橫的）
            print("  導航：平面圖畫出 2 座貨架、ㄇ形 3 面靠牆（左右牆直書）與定位點  OK")
        else:
            failures.append(f"平面圖不對：{shelves}")
        await page.evaluate("window.APP.setPos({x: 0, y: 2.2, status: 'anchored', heading: 90})")
        dot = await page.evaluate("""() => { const d = document.getElementById('f-cart-dot');
            const m = /translate\\(([-\\d.]+),([-\\d.]+)\\)/.exec(d.getAttribute('transform') || '');
            return [d.getAttribute('visibility'), m && m[1], m && m[2], d.getAttribute('transform'),
                    document.getElementById('f-cart-arrow').getAttribute('visibility')]; }""")
        anchor = await page.evaluate("""() => { const t = Array.from(document.querySelectorAll('#f-nav-map text'))
            .find(e => e.textContent === '#0 定位點'); return t ? [+t.getAttribute('x'), +t.getAttribute('y')] : null; }""")
        pos_txt = await page.text_content("#f-nav-pos")
        if dot[0] == "visible" and anchor and abs(float(dot[1]) + 16 - anchor[0]) < 1 and "(0.00, 2.20)" in pos_txt and "航向 90°" in pos_txt:
            print("  導航：APP.setPos 把推車點移到定位點  OK")
        else:
            failures.append(f"推車點不對：{dot} {anchor} {pos_txt!r}")
        if dot[3] and "rotate(-90)" in dot[3] and dot[4] == "visible":
            print("  導航：推車圖示有朝向箭頭（朝店內 = 畫面往上）  OK")
        else:
            failures.append(f"推車朝向不對：{dot}")
        await page.evaluate("window.APP.setPos({x: 0.5, y: 2.8, status: 'anchored', heading: 0, route: [[0.5, 2.8], [1.47, 2.8], [1.47, 3.98]]})")
        live = await page.evaluate("""() => [document.getElementById('f-route').getAttribute('points').split(' ').length,
            document.getElementById('f-cart-dot').getAttribute('transform')]""")
        if live[0] == 3 and "rotate(0)" in live[1]:
            print("  導航：有推車位置時路線改成從推車出發、箭頭跟著轉  OK")
        else:
            failures.append(f"即時路線不對：{live}")
        await page.evaluate("window.APP.setPos({x: 0.6, y: 2.75, status: 'anchored', heading: 30, route: [[0.6, 2.75], [1.415, 2.825], [1.47, 3.98]]})")
        await page.screenshot(path=str(OUT / "shot_navigation_cart.png"))
        await page.evaluate("window.APP.setPos({x: 0, y: 2.2, status: 'anchored', heading: 90})")
        calls = await calls_after("document.querySelector('#screen-navigation .nav-anchor-btn').click()")
        if has(calls, "anchor_here"):
            print("  導航：「我在定位點」呼叫 anchor_here  OK")
        else:
            failures.append("「我在定位點」沒有呼叫 anchor_here")
        await page.screenshot(path=str(OUT / "shot_navigation.png"))
        calls = await calls_after("document.getElementById('f-nav-cancel').click()")
        await page.wait_for_timeout(100)
        st = await page.evaluate("[document.getElementById('f-nav-title').textContent, document.getElementById('f-nav-cancel').hidden, "
                                 "!!document.querySelector('#f-nav-map polyline')]")
        if has(calls, "set_nav_target", "") and st[0] == "目前沒有導航" and st[1] and not st[2]:
            print("  導航頁：取消導航 → 「目前沒有導航」、路線消失、取消鈕隱藏  OK")
        else:
            failures.append(f"取消導航不對：{calls} {st}")
        await page.click("#screen-navigation .navitem[data-tab='shopping']")
        await page.wait_for_timeout(150)
        active = await page.evaluate("document.querySelector('.screen.active').id")
        if active != "screen-shopping":
            failures.append(f"點「購物」沒有切到購物頁：{active}")
        lst = await page.evaluate("""() => [document.querySelectorAll('#f-list-items .prod-row').length,
            document.querySelectorAll('#f-list-items .prod-row.done').length,
            document.getElementById('f-list-summary').textContent,
            document.querySelectorAll('#f-list-items .prod-row:not(.done) .act-btn').length,
            document.querySelectorAll('#f-list-items .prod-row.done .act-btn').length,
            document.getElementById('f-list-items').textContent]""")
        if (lst[0] == 2 and lst[1] == 1 and "還差 1 件" in lst[2] and lst[3] == 1 and lst[4] == 0
                and "已放進車 1 件，還差 1 件" in lst[5] and "已放齊" in lst[5]):
            print("  購物頁的清單：想買／已放進車／還差、放齊的變淡且沒有導航鍵  OK")
        else:
            failures.append(f"清單畫面不對：{lst}")
        await page.screenshot(path=str(OUT / "shot_list.png"))
        calls = await calls_after("document.querySelectorAll('#f-list-items .prod-row')[0].querySelectorAll('.qty-btn')[1].click()")
        if has(calls, "list_set_qty", "4710018001234", 3):
            print("  清單：＋ 呼叫 list_set_qty(條碼, 3)  OK")
        else:
            failures.append(f"清單 ＋ 沒有呼叫 list_set_qty：{calls}")
        calls = await calls_after("document.querySelector('#f-list-items .prod-row:not(.done) .act-btn').click()")
        await page.wait_for_timeout(100)
        active = await page.evaluate("document.querySelector('.screen.active').id")
        if has(calls, "set_nav_target", "4710018001234") and active == "screen-navigation":
            print("  清單：導航鍵 → 跳到導航頁  OK")
        else:
            failures.append(f"清單導航鍵不對：{calls} {active}")
        await page.evaluate("window.pywebview.api.set_nav_target('').then(window.APP.render)")
        # 結帳：購物頁右下角 → 確認視窗 → 確定才呼叫 lock_checkout；取消不呼叫
        await page.click("#screen-navigation .navitem[data-tab='shopping']")
        await page.wait_for_timeout(100)
        await page.click("#screen-shopping .checkout-btn")
        await page.wait_for_timeout(100)
        cf = await page.evaluate("[document.getElementById('f-confirm').hidden, document.getElementById('f-confirm-text').textContent]")
        await page.screenshot(path=str(OUT / "shot_checkout_confirm.png"))
        calls = await calls_after("document.querySelector('#f-confirm .confirm-actions .act-btn:not(.primary)').click()")
        cancelled = not has(calls, "lock_checkout") and await page.evaluate("document.getElementById('f-confirm').hidden")
        await page.click("#screen-shopping .checkout-btn")
        calls = await calls_after("document.getElementById('f-confirm-ok').click()")
        if not cf[0] and "$25" in cf[1] and "鎖定" in cf[1] and "還有 1 件沒拿" in cf[1] and cancelled and has(calls, "lock_checkout"):
            print("  結帳：購物頁右下角 → 確認視窗（金額、清單沒拿的、會鎖定）→ 確定才鎖定  OK")
        else:
            failures.append(f"結帳確認不對：{cf} cancelled={cancelled} {calls}")
        # 注音鍵盤（大千排列）＋第三方 JSZhuyin 選字：ㄌㄩˋㄔㄚˊ → 候選「綠茶」→ 點了才放進搜尋框並搜尋
        await page.click(".screen.active .navitem[data-tab='search']")
        await page.wait_for_timeout(150)
        await page.evaluate("document.getElementById('f-search-q').value = ''")
        await page.click("#f-search-q")
        await page.wait_for_timeout(300)
        kb = await page.evaluate("[document.getElementById('f-kbd').hidden, document.querySelectorAll('#f-kbd .kbd-key').length]")
        for ch in ("ㄌ", "ㄩ", "ˋ", "ㄔ", "ㄚ", "ˊ"):
            await page.click(f"#f-kbd .kbd-key:text-is('{ch}')")
        await page.wait_for_timeout(100)
        cand = await page.evaluate("""() => [document.querySelector('#f-kbd .kbd-comp') && document.querySelector('#f-kbd .kbd-comp').textContent,
            Array.from(document.querySelectorAll('#f-kbd .kbd-cand')).slice(0, 3).map(e => e.textContent),
            document.getElementById('f-search-q').value]""")
        await page.screenshot(path=str(OUT / "shot_search_zhuyin.png"))
        await page.evaluate("window.__calls = []")
        await page.click("#f-kbd .kbd-cand:text-is('綠茶')")
        await page.wait_for_timeout(400)
        q1 = await page.input_value("#f-search-q")
        calls = await page.evaluate("window.__calls")
        await page.click("#f-kbd .kbd-key:text-is('⌫')")
        q2 = await page.input_value("#f-search-q")
        await page.click("#f-kbd .kbd-key:text-is('⌫')")
        for ch in ("ㄒ", "ㄧ", "ㄢ"):
            await page.click(f"#f-kbd .kbd-key:text-is('{ch}')")
        await page.click("#f-kbd .kbd-key:has-text('空白')")
        tone1 = await page.evaluate("""() => [document.querySelector('#f-kbd .kbd-comp').textContent,
            Array.from(document.querySelectorAll('#f-kbd .kbd-cand')).slice(0, 4).map(e => e.textContent)]""")
        await page.click("#f-kbd .kbd-key:has-text('空白')")            # 已打聲調再按空白 = 送出第一個候選字
        q_tone1 = await page.input_value("#f-search-q")
        await page.click("#f-kbd .kbd-key:text-is('⌫')")
        if tone1[0] == "ㄒㄧㄢˉ" and "鮮" in tone1[1] and "現" not in tone1[1] and q_tone1 == "先":
            print("  注音鍵盤：空白鍵 = 一聲（ㄒㄧㄢ＋空白 → 先 鮮 仙…），打了聲調再按空白送出  OK")
        else:
            failures.append(f"空白鍵不是一聲：{tone1} {q_tone1!r}")
        await page.click("#f-kbd .kbd-key:text-is('123')")
        await page.click("#f-kbd .kbd-key:text-is('4')")
        q3 = await page.input_value("#f-search-q")
        await page.click("#f-kbd .kbd-key:text-is('注音')")
        await page.click("#f-kbd .kbd-key:text-is('完成')")
        closed = await page.evaluate("document.getElementById('f-kbd').hidden")
        if (not kb[0] and kb[1] == 41 + 4 and cand[0] == "ㄌㄩˋㄔㄚˊ" and cand[1][0] == "綠茶" and cand[2] == ""
                and q1 == "綠茶" and has(calls, "search_products", "綠茶", "") and q2 == "綠" and q3 == "4" and closed):
            print("  搜尋：注音鍵盤＋JSZhuyin 選字（ㄌㄩˋㄔㄚˊ → 綠茶 → 搜尋）、⌫、123  OK")
        else:
            failures.append(f"注音鍵盤不對：kb={kb} cand={cand} q1={q1!r} q2={q2!r} q3={q3!r} closed={closed} {calls}")
        await page.click(".screen.active .navitem[data-tab='promotions']")
        await page.wait_for_timeout(150)
        pr = await page.evaluate("""() => [Array.from(document.querySelectorAll('#screen-promotions .promo-tab')).map(e => e.textContent + (e.classList.contains('active') ? '*' : '')).join(','),
            document.querySelectorAll('#f-promo-cards .pcard.applied').length, document.querySelectorAll('#f-promo-cards .pcard:not(.applied)').length,
            document.getElementById('f-ai-panel').hidden, !!document.querySelector('#f-promo-cards .promo-sample')]""")
        await page.click("#screen-promotions .promo-tab[data-ptab='ai']")
        await page.wait_for_timeout(100)
        ai = await page.evaluate("""() => [document.getElementById('f-promo-cards').hidden, document.getElementById('f-ai-panel').hidden,
            document.querySelectorAll('#f-ai-msgs .ai-msg').length, document.querySelectorAll('#f-ai-msgs .pp-row').length,
            document.querySelectorAll('#f-ai-quick .scope-chip').length]""")
        calls = await calls_after("document.querySelector('#f-ai-quick .scope-chip').click()")
        quick_ok = has(calls, "ai_ask", "用購物車做菜")
        # 問題框用同一組注音鍵盤：打 ㄏㄨㄚ ㄕㄥ 選「花生」→ 送出
        await page.click("#f-ai-q")
        await page.wait_for_timeout(200)
        kb = await page.evaluate("[document.getElementById('f-ai-kbd').hidden, document.getElementById('f-kbd').hidden]")
        for ch in ("ㄏ", "ㄨ", "ㄚ"):
            await page.click(f"#f-ai-kbd .kbd-key:text-is('{ch}')")
        await page.click("#f-ai-kbd .kbd-key:has-text('空白')")
        for ch in ("ㄕ", "ㄥ"):
            await page.click(f"#f-ai-kbd .kbd-key:text-is('{ch}')")
        await page.click("#f-ai-kbd .kbd-key:has-text('空白')")
        await page.wait_for_timeout(100)
        cands = await page.evaluate("Array.from(document.querySelectorAll('#f-ai-kbd .kbd-cand')).slice(0, 5).map(e => e.textContent)")
        await page.screenshot(path=str(OUT / "shot_promotions_ai.png"))
        await page.click("#f-ai-kbd .kbd-key:has-text('空白')")       # 送出第一個候選字
        typed = await page.input_value("#f-ai-q")
        calls = await calls_after("document.querySelector('#f-ai-panel .ai-input .act-btn').click()")
        after = await page.evaluate("[document.getElementById('f-ai-q').value, document.getElementById('f-ai-kbd').hidden]")
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.promotions.ai.busy = true;
            p.promotions.ai.error = '沒有設定 GEMINI_API_KEY'; window.APP.render(p); })""")
        busy = await page.evaluate("[!!document.querySelector('#f-ai-msgs .thinking'), (document.querySelector('#f-ai-msgs .ai-err')||{}).textContent]")
        # AI 回覆用 Markdown 顯示（marked＋DOMPurify），使用者訊息維持純文字
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.promotions.ai.busy = false;
            p.promotions.ai.error = ''; p.promotions.ai.messages = [
              {role: 'user', text: '<b>有什麼</b>'},
              {role: 'ai', text: '店裡有：\\n- **綠茶**（$300）\\n- **優酪乳**（$450）\\n\\n| 商品 | 價格 |\\n|---|---|\\n| 瓶裝水 | $50 |\\n\\n[官網](https://example.com) <img src=x onerror=\"window.__xss=1\">'}];
            window.APP.render(p); })""")
        await page.wait_for_timeout(100)
        md = await page.evaluate("""() => { const a = document.querySelector('#f-ai-msgs .ai-msg.ai.md'), u = document.querySelector('#f-ai-msgs .ai-msg.user');
            return [!!(window.marked && window.DOMPurify), a ? a.querySelectorAll('strong').length : -1, a ? a.querySelectorAll('li').length : -1,
                    a ? a.querySelectorAll('td').length : -1, a ? (a.innerHTML.includes('onerror') || a.querySelectorAll('img, a').length > 0 || !a.textContent.includes('官網')) : null, !!window.__xss,
                    u ? u.textContent : null, u ? u.querySelectorAll('b').length : -1, a ? a.textContent.includes('**') : null]; }""")
        await page.screenshot(path=str(OUT / "shot_promotions_ai_md.png"))
        if md == [True, 2, 2, 2, False, False, "<b>有什麼</b>", 0, False]:
            print("  AI 回覆：Markdown 粗體／條列／表格有渲染、<img>／連結拿掉只留文字、使用者訊息不轉 HTML  OK")
        else:
            failures.append(f"AI Markdown 顯示不對：{md}")
        await page.click("#screen-promotions .promo-tab[data-ptab='events']")
        ev = await page.evaluate("""() => [document.querySelectorAll('#f-promo-cards .pcard').length,
            document.querySelectorAll('#f-promo-cards .pp-row .act-btn:not(.primary)').length, document.getElementById('f-ai-panel').hidden]""")
        await page.screenshot(path=str(OUT / "shot_promotions_events.png"))
        await page.click("#screen-promotions .promo-tab[data-ptab='personal']")
        if pr == ["個人推薦*,AI 助理,促銷活動", 1, 1, True, False] and ev == [1, 0, True]:
            print("  優惠：[ 個人推薦 ][ AI 助理 ][ 促銷活動 ] 三個分頁（已套用／差一點、活動卡片）  OK")
        else:
            failures.append(f"優惠頁不對：{pr} {ev}")
        if ai == [True, False, 2, 1, 1] and quick_ok:
            print("  AI 助理：對話（回答附商品按鈕）、快捷問題呼叫 ai_ask  OK")
        else:
            failures.append(f"AI 助理分頁不對：{ai} quick={quick_ok}")
        if (kb == [False, True] and cands and cands[0] == "花生" and typed.startswith("花生") and has(calls, "ai_ask", typed)
                and after == ["", True] and busy == [True, "沒有設定 GEMINI_API_KEY"]):
            print("  AI 助理：問題框用同一組注音鍵盤（ㄏㄨㄚ ㄕㄥ → 花生）、送出、思考中、錯誤訊息  OK")
        else:
            failures.append(f"AI 輸入不對：kb={kb} cands={cands} typed={typed!r} after={after} busy={busy} {calls}")
        await page.screenshot(path=str(OUT / "shot_promotions.png"))
        await page.click("#f-promo-cards .pp-row .act-btn:not(.primary)")
        await page.wait_for_timeout(150)
        active = await page.evaluate("document.querySelector('.screen.active').id")
        if active == "screen-navigation":
            print("  優惠：導航去貨架 → 切到導航頁  OK")
        else:
            failures.append(f"導航按鈕沒切到導航頁：{active}")
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.screen = 'shopping';
            p.pending_item_barcode = 'PEANUT'; p.pending_item_mode = 'add';
            p.pending_item = {barcode:'PEANUT', name:'花生醬', price:40, list_price:80, total_after:1065,
                              remaining_after:-65, health:'含花生（過敏原：花生）'};
            p.budget = 1000; p.cart_total = 1025; window.APP.showTab('shopping'); window.APP.render(p); })""")
        await page.wait_for_timeout(200)
        box = await page.text_content("#f-pending-box-wrap")
        pct = await page.text_content("#f-progress-pct")
        if "花生醬" in box and "超出預算" in box and "健康護照" in box and "超出預算" in pct:
            print("  購物：比對中顯示名稱、價格、預算與健康護照；進度條顯示超出  OK")
        else:
            failures.append(f"比對中區塊不對：{box!r} / {pct!r}")
        await page.screenshot(path=str(OUT / "shot_shopping_pending.png"))

        # 直接模式（app_gui --direct）：全功能（5 個分頁都在），離場畫面多一顆「結束這次購物」
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.screen = 'shopping';
            p.pending_item_barcode = null; p.direct = true; window.APP.showTab('shopping'); window.APP.render(p); })""")
        await page.wait_for_timeout(150)
        tabs = await page.evaluate("""() => Array.from(document.querySelectorAll('#screen-shopping .navitem'))
            .filter(e => getComputedStyle(e).display !== 'none').map(e => e.dataset.tab).join(',')""")
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.screen = 'exit_confirm'; p.direct = true;
            window.APP.render(p); })""")
        await page.wait_for_timeout(100)
        shown = await page.evaluate("getComputedStyle(document.getElementById('f-direct-end')).display !== 'none'")
        await page.screenshot(path=str(OUT / "shot_direct_exit.png"))
        calls = await calls_after("document.getElementById('f-direct-end').click()")
        await page.evaluate("""() => window.pywebview.api.get_state().then(p => { p.screen = 'exit_confirm'; p.direct = false;
            window.APP.render(p); })""")
        hidden = await page.evaluate("getComputedStyle(document.getElementById('f-direct-end')).display === 'none'")
        if tabs == "search,navigation,shopping,promotions,profile" and shown and hidden and has(calls, "end_direct_session"):
            print("  直接模式：5 個分頁都在；離場畫面有「結束這次購物」（平常模式沒有）  OK")
        else:
            failures.append(f"直接模式不對：tabs={tabs} shown={shown} hidden={hidden} {calls}")
        await browser.close()

    print("\n" + "=" * 50)
    if failures:
        for f in failures:
            print("FAIL:", f)
        sys.exit(1)
    print("版面與前端互動全部通過")


asyncio.run(main())
