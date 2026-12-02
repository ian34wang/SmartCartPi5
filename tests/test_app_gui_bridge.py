"""ui/bridge.py 的 Bridge 端對端測試——不需要 pywebview/GTK，也不需要任何硬體。

這支測的是「硬體事件進來之後，狀態機與畫面狀態的反應對不對」。硬體本身的
存在與否不在測試範圍內（那是 app_gui.py 啟動時的硬性檢查），所以這裡直接呼叫
Bridge 上那三個硬體入口方法：

    bridge.on_hardware_barcode(code)   <- 正式運作時由 evdev 掃描器執行緒呼叫
    bridge.on_weight_sample(grams)     <- 正式運作時由 UART 執行緒呼叫
    bridge.on_gate_crossing(crossing)  <- 正式運作時由 BLE 執行緒呼叫

——用的是跟正式運作完全一樣的入口，不是另外開一條測試專用的旁路。

跑法（在專案根目錄）：
    python3 tests/test_app_gui_bridge.py
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.shopping.cart import CartManager
from core.shopping.state_machine import (
    CartStateMachine, load_state_machine_config,
    STATE_SHOPPING, STATE_LOGGED_IN_OUTSIDE_ZONE, STATE_WEIGHT_MISMATCH_ERROR,
    STATE_LOCKED_FOR_CHECKOUT, STATE_AWAITING_EXIT, STATE_UNAUTHENTICATED,
)
from database.db_manager import DBManager
from ui.bridge import Bridge

FAILURES = []


def check(cond, label, extra=""):
    if cond:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}  {extra}")
        FAILURES.append(label)


def logic_config():
    """config.json 的狀態機參數，但關掉秤重穩定窗（settle_window_sec = 0）。

    這支測的是流程邏輯，每次只餵一筆讀數；正式的 config.json 在 11-16 校正後
    設了 settle_window_sec > 0（讀數要穩定 W_s 秒才拿來比對），單筆讀數永遠
    湊不出穩定值。穩定窗本身由 tests/test_calibrate_weight.py 用真實錄音重播驗證。
    """
    cfg = load_state_machine_config()
    cfg["settle_window_sec"] = 0.0
    return cfg


# 測試用平面圖：core/store/layout.DEFAULT_LAYOUT（2026-11-26 實際場地，單位 m），不套 config.json
TEST_STORE: dict = {}


def new_bridge():
    db = DBManager(tempfile.mktemp(suffix=".db"))
    db.init_db(seed=True)   # 測試需要那 5 筆測試商品
    sm = CartStateMachine(db=db, cart=CartManager(), config=logic_config())
    return Bridge(db=db, sm=sm, window_holder={"window": None}, store=TEST_STORE)


def to_shopping(bridge, budget="1000"):
    """走完精靈，再讓 BLE 判定進場，進入真正的購物狀態。"""
    bridge.continue_as_guest()
    bridge.loading_profile_choice("B")
    for stage in ("diet", "religion", "budget"):
        bridge.wizard_goto(stage)
    bridge.set_budget(budget)
    bridge.on_gate_crossing("entering")
    bridge.on_weight_sample(0.0)   # 秤持續送值，建立基準
    return bridge.get_state()


# ======================================================================
print("\n[1] 精靈走完之後，還沒通過閘門前不算開始購物")
b = new_bridge()
b.continue_as_guest()
b.loading_profile_choice("B")
for stage in ("diet", "religion", "budget"):
    b.wizard_goto(stage)
p = b.set_budget("1000")
check(p["screen"] == "shopping", "畫面切到購物主畫面", p["screen"])
check(p["sm_state"] == STATE_LOGGED_IN_OUTSIDE_ZONE, "狀態機仍是「已登入未進管制區」", p["sm_state"])
check(p["awaiting_gate_entry"] is True, "畫面會顯示等待進入管制區")
b.on_weight_sample(0.0)
p = b.get_state()
b.on_hardware_barcode("4710018001234")
p = b.get_state()
check(bool(p["last_error"]), "進場前掃碼會被拒絕且有錯誤訊息", repr(p["last_error"]))
check(p["cart_count"] == 0, "沒有偷偷加進購物車")

print("\n[2] BLE 判定進場後才真的開始購物")
b.on_gate_crossing("entering")
p = b.get_state()
check(p["sm_state"] == STATE_SHOPPING, "狀態轉成購物中", p["sm_state"])
check(p["awaiting_gate_entry"] is False, "等待提示消失")
check(p["gate_events"] == 1, "門口判定次數有累計", p["gate_events"])

print("\n[3] 掃碼 + 秤重比對成功（先掃碼再放入＝加入）")
b.on_hardware_barcode("4710018001234")   # 統一陽光豆漿 300ml, 320g ±15g
p = b.get_state()
check(not p["last_error"], "掃碼被接受", repr(p["last_error"]))
check(p["pending_item_barcode"] == "4710018001234", "進入等待秤重比對")
check(p["pending_item_mode"] == "add", "判定為加入", p["pending_item_mode"])
b.on_weight_sample(320.0)
p = b.get_state()
check(p["cart_count"] == 1, "商品進購物車", p["cart_count"])
check(abs(p["cart_total"] - 25.0) < 0.01, "金額正確", p["cart_total"])
check(p["sm_state"] == STATE_SHOPPING, "回到購物中", p["sm_state"])

print("\n[4] 沒有秤重讀數時掃碼會被拒絕，而且錯誤要看得見")
b2 = new_bridge()
b2.continue_as_guest()
b2.loading_profile_choice("B")
for stage in ("diet", "religion", "budget"):
    b2.wizard_goto(stage)
b2.set_budget("unlimited")
b2.on_gate_crossing("entering")     # 進場了，但 UART 一筆讀數都還沒送來
p = b2.get_state()
check(p["has_weight_reading"] is False, "目前確實沒有秤重讀數")
b2.on_hardware_barcode("4710018001234")
p = b2.get_state()
check(bool(p["last_error"]), "掃碼被拒絕時有錯誤訊息（不能靜悄悄沒反應）", repr(p["last_error"]))
check("秤重" in (p["last_error"] or ""), "錯誤訊息講的是秤重沒資料", repr(p["last_error"]))

print("\n[5] 未建檔的條碼：要明確說查無商品")
b3 = new_bridge()
to_shopping(b3)
b3.on_hardware_barcode("9999999999999")
p = b3.get_state()
check(bool(p["last_error"]), "有錯誤訊息", repr(p["last_error"]))
check("查無" in (p["last_error"] or ""), "訊息內容是查無商品", repr(p["last_error"]))
check(p["last_scan"] == "9999999999999", "條碼有被記錄下來（診斷用）", p["last_scan"])

print("\n[6] 條碼分類：會員碼要走登入，不是當商品掃")
b4 = new_bridge()
b4.go_to_login()
b4.on_hardware_barcode("MEMBER-0001")
p = b4.get_state()
check(p["screen"] == "loading_profile", "會員條碼觸發登入流程", p["screen"])
check(p["member_name"] == "測試會員 A", "登入到正確的會員", p["member_name"])
b4.on_hardware_barcode("MEMBER-NOPE")
p = b4.get_state()
check(bool(p["last_error"]), "不存在的會員碼要報錯", repr(p["last_error"]))

print("\n[7] 先變重量再掃碼＝移除")
b5 = new_bridge()
to_shopping(b5)
b5.on_hardware_barcode("4710428061234")   # 多力多滋 74g
b5.on_weight_sample(74.0)
p = b5.get_state()
check(p["cart_count"] == 1, "先加入一件", p["cart_count"])
b5.on_weight_sample(0.0)                  # 拿出來，重量掉回去
b5.on_hardware_barcode("4710428061234")
p = b5.get_state()
check(not p["last_error"], "拿出後掃碼沒有被拒絕", repr(p["last_error"]))
b5.on_weight_sample(0.0)
p = b5.get_state()
check(p["cart_count"] == 0, "商品已從購物車移除", p["cart_count"])

print("\n[8] 秤重不符進入異常畫面，放棄後回到購物")
b6 = new_bridge()
to_shopping(b6)
b6.on_hardware_barcode("4710428061234")   # 74g ±5g
b6.on_weight_sample(400.0)                # 差太多
p = b6.get_state()
check(p["sm_state"] == STATE_WEIGHT_MISMATCH_ERROR, "進入秤重異常", p["sm_state"])
check(p["screen"] == "weight_alert", "切到秤重異常畫面", p["screen"])
check(bool(p["last_error"]), "異常有訊息", repr(p["last_error"]))
p = b6.void_pending()
check(p["sm_state"] == STATE_SHOPPING, "放棄這筆後回到購物中", p["sm_state"])

print("\n[9] 鎖定結帳 -> 付款 -> BLE 判定出場 -> 自動登出")
b7 = new_bridge()
to_shopping(b7)
b7.on_hardware_barcode("4711080012345")   # 泰山礦泉水 605g
b7.on_weight_sample(605.0)
p = b7.get_state()
check(p["cart_count"] == 1, "商品已加入", p["cart_count"])
p = b7.lock_checkout()
check(p["sm_state"] == STATE_LOCKED_FOR_CHECKOUT and p["screen"] == "checkout", "鎖定結帳", p["sm_state"])
p = b7.confirm_payment()
check(p["sm_state"] == STATE_AWAITING_EXIT and p["screen"] == "exit_confirm", "付款完成", p["sm_state"])
check(p["exit_countdown"] is not None, "有出場倒數")
_dl = p["exit_deadline_ms"]
check(isinstance(_dl, int) and abs(_dl / 1000 - (time.time() + b7._exit_timeout_sec)) < 2,
      "給前端離場截止時間（ms）：前端每秒自己倒數，狀態沒變也會動", _dl)
b7.on_gate_crossing("exiting")
p = b7.get_state()
check(p["sm_state"] == STATE_UNAUTHENTICATED and p["screen"] == "main", "出場後自動登出回歡迎頁", p["sm_state"])
check(p["cart_count"] == 0, "購物車已清空")

print("\n[10] 感測器斷線 / 恢復")
b8 = new_bridge()
to_shopping(b8)
b8.on_sensor_connection_changed(False)
p = b8.get_state()
check(p["sensor_connected"] is False, "畫面知道感測器斷了")
b8.on_hardware_barcode("4710018001234")
p = b8.get_state()
check(bool(p["last_error"]), "斷線時掃碼要報錯", repr(p["last_error"]))
b8.on_sensor_connection_changed(True)
p = b8.get_state()
check(p["sensor_connected"] is True, "恢復後燈號回復")

print("\n[11] 精靈流程與偏好選取")
b9 = new_bridge()
b9.go_to_login()
b9.on_hardware_barcode("MEMBER-0002")
p = b9.loading_profile_choice("A")
check(p["screen"] == "allergens", "沒有已儲存的設定時，選 A 走精靈", p["screen"])
check("還沒有儲存過設定" in (p["last_error"] or ""), "有說明這個會員還沒有已儲存的設定", repr(p["last_error"]))
p = b9.wizard_toggle_allergen("花生")
check("花生" in p["wizard_profile"]["allergens"], "過敏原可勾選")
p = b9.wizard_toggle_allergen("花生")
check("花生" not in p["wizard_profile"]["allergens"], "過敏原可取消勾選")
b9.wizard_goto("diet")
p = b9.wizard_set_diet("蛋奶素")
check(p["wizard_profile"]["diet"] == "蛋奶素", "飲食習慣可設定")
b9.wizard_goto("religion")
p = b9.wizard_toggle_religion("伊斯蘭教（清真／Halal）")
check("伊斯蘭教（清真／Halal）" in p["wizard_profile"]["religion"], "宗教飲食可勾選")
b9.wizard_goto("budget")
p = b9.set_budget("500")
check(p["budget"] == 500.0, "預算設定完成", p["budget"])
p = b9.wizard_goto("不存在的步驟")
check(bool(p["last_error"]), "不合法的精靈步驟要擋下來")

print("\n[12] 警告歷史塞滿之後，錯誤訊息仍然要浮得上來（回歸測試）")
# CartStateMachine 的警告清單有上限（預設 200 筆），滿了之後每新增一筆就砍掉
# 最舊的一筆，總長度不變。Bridge 以前是用「筆數有沒有變多」判斷有沒有新警告，
# 所以跑滿 200 筆之後就再也偵測不到新錯誤，畫面又會退回「掃了沒反應也沒錯誤」。
b10 = new_bridge()
to_shopping(b10)
for _ in range(210):
    b10.on_hardware_barcode("9999999999999")
check(len(b10.sm.get_alerts()) == 200, "警告清單確實已達上限", len(b10.sm.get_alerts()))
b10.on_hardware_barcode("9999999999999")
p = b10.get_state()
check(bool(p["last_error"]), "清單塞滿後新的錯誤仍然顯示得出來", repr(p["last_error"]))

print("\n[13] 會員偏好：精靈走完存起來，下次選 A 直接沿用")
db13 = b9.db
prefs = db13.get_preferences("MEMBER-0002")
check(prefs is not None and prefs.diet == "蛋奶素" and prefs.budget == 500.0
      and prefs.religion == ["伊斯蘭教（清真／Halal）"], "精靈結果已寫進資料庫", prefs)
b9.force_logout("測試換人")
b9.go_to_login()
b9.on_hardware_barcode("MEMBER-0002")
p = b9.get_state()
check(p["saved_profile"]["exists"] is True and p["saved_profile"]["diet"] == "蛋奶素",
      "登入後載入畫面看得到已儲存的設定", p["saved_profile"])
p = b9.loading_profile_choice("A")
check(p["screen"] == "budget", "選 A 直接跳到預算確認", p["screen"])
check(p["wizard_profile"]["diet"] == "蛋奶素" and p["budget"] == 500.0, "讀回已儲存的偏好與預算",
      (p["wizard_profile"], p["budget"]))
check(not p["last_error"], "沒有錯誤訊息", repr(p["last_error"]))
bg = new_bridge()
bg.continue_as_guest()
p = bg.loading_profile_choice("A")
check(p["screen"] == "allergens" and "訪客" in (p["last_error"] or ""), "訪客選 A：說明訪客沒有已儲存的設定")
for stage in ("diet", "religion", "budget"):
    bg.wizard_goto(stage)
bg.set_budget("1000")
check(bg.db.get_preferences(bg._guest_member_id) is None, "訪客的設定不會存進資料庫")

print("\n[14] 結帳返回：解除鎖定，鎖定期間的重量變化在解鎖後被抓到")
b14 = new_bridge()
to_shopping(b14)
p = b14.lock_checkout()
check(p["screen"] == "checkout", "鎖定結帳", p["screen"])
b14.on_weight_sample(300.0)                # 鎖定期間偷放東西
p = b14.unlock_checkout()
check(p["sm_state"] == STATE_SHOPPING and p["screen"] == "shopping", "解鎖回到購物中", p["sm_state"])
b14.on_weight_sample(300.0)
p = b14.get_state()
check(p["sm_state"] == "awaiting_item_scan", "解鎖後立刻偵測到未掃碼的重量變化", p["sm_state"])
p = b14.unlock_checkout()
check(p["sm_state"] == "awaiting_item_scan", "沒有鎖定時解鎖不會改變狀態", p["sm_state"])

print("\n[15] 交易紀錄：付款寫一筆，出場補出場時間，「我的」看得到")
b15 = new_bridge()
b15.go_to_login()
b15.on_hardware_barcode("MEMBER-0001")
b15.loading_profile_choice("B")
for stage in ("diet", "religion", "budget"):
    b15.wizard_goto(stage)
b15.set_budget("1000")
b15.on_gate_crossing("entering")
b15.on_weight_sample(0.0)
b15.on_hardware_barcode("4710018001234")   # 25 元，320g
b15.on_weight_sample(320.0)
b15.on_hardware_barcode("4711080012345")   # 15 元，605g
b15.on_weight_sample(925.0)
b15.lock_checkout()
p = b15.confirm_payment("LINE Pay")
check(p["sm_state"] == STATE_AWAITING_EXIT and not p["last_error"], "付款完成", (p["sm_state"], p["last_error"]))
txs = b15.db.list_transactions(member_id="MEMBER-0001")
check(len(txs) == 1 and abs(txs[0].total - 40.0) < 1e-9 and txs[0].item_count == 2
      and txs[0].payment_method == "LINE Pay" and txs[0].exited_at is None, "寫進一筆交易（金額、件數、付款方式）",
      txs)
check([i.barcode for i in txs[0].items] == ["4710018001234", "4711080012345"], "交易明細正確", txs[0].items)
check(txs[0].zone_entered_at is not None and txs[0].budget == 1000.0, "記下進場時間與預算")
check(len(p["recent_transactions"]) == 1, "「我的」最近消費紀錄看得到", p["recent_transactions"])
b15.on_gate_crossing("exiting")
p = b15.get_state()
check(p["screen"] == "main", "出場後回歡迎頁")
check(b15.db.list_transactions(member_id="MEMBER-0001")[0].exited_at is not None, "出場時間已補上")
b15b = new_bridge()
to_shopping(b15b)
p = b15b.confirm_payment("LINE Pay")      # 沒有鎖定就付款：狀態機拒絕
check(b15b.db.list_transactions() == [], "狀態機拒絕付款時不會寫交易")

print("\n[16] 呼叫店員協助：寫一筆待處理，店員刷工作證處理掉")
b16 = new_bridge()
to_shopping(b16)
p = b16.request_assistance("general")
check(p["assist_open"] is not None and p["notice"], "畫面顯示已通知店員", (p["assist_open"], p["notice"]))
p = b16.request_assistance("general")
check(len(b16.db.list_assistance_requests(status="open")) == 1, "同一個原因不會重複寫")
p = b16.request_assistance("亂寫")
check(bool(p["last_error"]), "不認得的協助類型要擋下來")
b16.on_hardware_barcode("STAFF-9999")
p = b16.get_state()
check("不在店員名單" in (p["last_error"] or "") and p["assist_open"] is not None, "不認得的工作證不能處理請求",
      repr(p["last_error"]))
check(p["cart_count"] == 0 and p["sm_state"] == STATE_SHOPPING, "工作證不會被當成商品條碼")
b16.on_hardware_barcode("STAFF-0001")
p = b16.get_state()
check(p["assist_open"] is None and "測試店員" in (p["notice"] or ""), "店員刷工作證後請求標成已處理",
      (p["assist_open"], p["notice"]))
r = b16.db.list_assistance_requests()[0]
check(r.status == "resolved" and r.resolved_by == "STAFF-0001" and r.sm_state == STATE_SHOPPING,
      "資料庫記下誰處理、當時狀態", r)

print("\n[17] 重新校準歸零：要店員刷工作證才生效")
b17 = new_bridge()
to_shopping(b17)
b17.on_hardware_barcode("4710428061234")   # 74g ±5g
b17.on_weight_sample(74.0)
check(b17.get_state()["cart_count"] == 1, "先放一件")
b17.on_hardware_barcode("4710018001234")   # 320g
b17.on_weight_sample(500.0)                # 不符
p = b17.get_state()
check(p["screen"] == "weight_alert", "進入秤重異常")
p = b17.request_rezero()
check(p["staff_pending"] == "rezero" and p["sm_state"] == STATE_WEIGHT_MISMATCH_ERROR,
      "使用者按下只送出申請，狀態不變", (p["staff_pending"], p["sm_state"]))
check(p["assist_open"] is not None, "同時寫一筆協助請求")
b17.on_hardware_barcode("STAFF-9999")
p = b17.get_state()
check(p["sm_state"] == STATE_WEIGHT_MISMATCH_ERROR, "不認得的工作證不能歸零")
b17.on_hardware_barcode("STAFF-0001")
p = b17.get_state()
check(p["sm_state"] == STATE_SHOPPING and p["screen"] == "shopping", "店員刷工作證後回到購物中", p["sm_state"])
check(p["cart_count"] == 1, "待比對的那件沒有被加入", p["cart_count"])
check(abs(b17.sm.get_session().stable_weight_g - 500.0) < 1e-9, "目前重量成為新的基準")
check(any(a.code == "staff_rezero_authorized" and "STAFF-0001" in a.message for a in b17.sm.get_alerts()),
      "警告歷史記下是哪位店員確認的")
check(p["assist_open"] is None and p["staff_pending"] is None, "協助請求一併處理掉")
b17.on_weight_sample(500.0)
check(b17.get_state()["sm_state"] == STATE_SHOPPING, "之後同樣重量不會再觸發異常")
b17b = new_bridge()
to_shopping(b17b)
p = b17b.request_rezero()
check(bool(p["last_error"]) and p["staff_pending"] is None, "不是秤重異常時不能申請歸零")
b17c = new_bridge()
to_shopping(b17c)
b17c.on_hardware_barcode("4710428061234")
b17c.on_weight_sample(400.0)
b17c.request_rezero()
p = b17c.void_pending()                    # 使用者自己放棄了
check(p["staff_pending"] is None, "異常自己解除後，歸零申請跟著取消")
b17c.on_hardware_barcode("STAFF-0001")
check(not any(a.code == "staff_rezero_authorized" for a in b17c.sm.get_alerts()), "之後刷工作證不會歸零")

print("\n[18] 「我的」：改預算、重新設定偏好、秤重異常優先")
b18 = new_bridge()
b18.go_to_login()
b18.on_hardware_barcode("MEMBER-0001")
b18.loading_profile_choice("B")
b18.wizard_toggle_allergen("花生")
for stage in ("diet", "religion", "budget"):
    b18.wizard_goto(stage)
b18.set_budget("1000")
b18.on_gate_crossing("entering")
b18.on_weight_sample(0.0)
p = b18.set_session_budget("1500")
check(p["budget"] == 1500.0 and b18.db.get_preferences("MEMBER-0001").budget == 1500.0, "改預算，也存成下次的預設")
p = b18.set_session_budget("abc")
check(bool(p["last_error"]) and p["budget"] == 1500.0, "看不懂的金額要擋下來")
p = b18.edit_preferences()
check(p["screen"] == "allergens", "重新設定偏好走精靈", p["screen"])
b18.wizard_toggle_allergen("芝麻")
p = b18.wizard_goto("login")               # 第一步按上一步＝取消
check(p["screen"] == "shopping" and p["wizard_profile"]["allergens"] == ["花生"], "取消會還原原本的設定",
      (p["screen"], p["wizard_profile"]))
b18.edit_preferences()
b18.wizard_toggle_allergen("芝麻")
b18.on_hardware_barcode("4710428061234")
b18.on_weight_sample(400.0)                # 精靈進行中發生秤重異常
p = b18.get_state()
check(p["screen"] == "weight_alert", "秤重異常蓋過精靈畫面", p["screen"])
p = b18.void_pending()
check(p["screen"] == "allergens", "異常處理完回到精靈原本那一步", p["screen"])
for stage in ("diet", "religion", "budget"):
    b18.wizard_goto(stage)
p = b18.set_budget("1500")
check(p["screen"] == "shopping" and p["notice"] == "偏好設定已更新", "完成後回購物畫面", (p["screen"], p["notice"]))
check(b18.db.get_preferences("MEMBER-0001").allergens == ["花生", "芝麻"], "新的偏好已存檔")
b18.lock_checkout()
p = b18.edit_preferences()
check(bool(p["last_error"]) and p["screen"] == "checkout", "結帳鎖定中不能改偏好", p["screen"])

print("\n[19] 繪圖設定固定：終端機殘留的測試變數不會影響 app")
import ui.app_gui as app_mod  # noqa: E402
dirty = {"WEBKIT_DISABLE_COMPOSITING_MODE": "1", "WEBKIT_DISABLE_DMABUF_RENDERER": "0",
         "GDK_BACKEND": "x11", "LIBGL_ALWAYS_SOFTWARE": "1", "WEBKIT_SKIA_ENABLE_CPU_RENDERING": "1",
         "HOME": "/home/x", "WAYLAND_DISPLAY": "wayland-0"}
changed = app_mod.apply_render_env(dirty)
check(dirty == {"WEBKIT_DISABLE_DMABUF_RENDERER": "1", "HOME": "/home/x", "WAYLAND_DISPLAY": "wayland-0"},
      "只留下固定的那一組，其他繪圖變數全部清掉，無關的變數不動", dirty)
check(len(changed) == 5, "每一個被清掉或改掉的都回報出來", changed)
clean = {"WEBKIT_DISABLE_DMABUF_RENDERER": "1"}
check(app_mod.apply_render_env(clean) == [] and clean == {"WEBKIT_DISABLE_DMABUF_RENDERER": "1"},
      "已經是正確設定時什麼都不報")
import os  # noqa: E402
check(os.environ.get("WEBKIT_DISABLE_DMABUF_RENDERER") == "1" and "WEBKIT_DISABLE_COMPOSITING_MODE" not in os.environ,
      "載入 ui.app_gui 時已經套用（GPU 繪製、關 DMA-BUF）")

print("\n[20] 硬體事件主動推給畫面的腳本必須全是 ASCII（pywebview GTK 會用字元數當位元組數截斷）")


class _FakeWindow:
    def __init__(self):
        self.scripts = []

    def evaluate_js(self, script):
        self.scripts.append(script)


import json as _json  # noqa: E402
fw = _FakeWindow()
b20 = new_bridge()
b20._window_holder["window"] = fw
b20.go_to_login()
b20.on_hardware_barcode("MEMBER-0001")          # 會員名稱「測試會員 A」是中文
b20.on_gate_crossing("entering")
check(b20.wait_push_request(0), "硬體事件會要求推送（由 StatePusher 執行緒推）")
b20.push_now()
check(fw.scripts and all(sc.isascii() for sc in fw.scripts), "推送的腳本沒有任何非 ASCII 字元",
      [sc for sc in fw.scripts if not sc.isascii()][:1])
last = fw.scripts[-1]
pl = _json.loads(last[len("window.APP && window.APP.render("):-1])
check(pl["member_name"] == "測試會員 A", "\\uXXXX 解回來的中文跟原本一樣", pl["member_name"])

print("\n[21] 健康護照：規則、掃碼提醒、購物清單標記")
from core.shopping import health_passport as hp  # noqa: E402
check([c.reason for c in hp.conflicts(["花生"], allergens=["花生"])] == ["過敏原：花生"], "過敏原直接比對")
check(len(hp.conflicts(["蛋", "牛奶／羊奶"], diet="蛋奶素")) == 0, "蛋奶素可以吃蛋、奶")
check({c.tag for c in hp.conflicts(["蛋", "牛奶／羊奶", "五辛"], diet="全素（純素）")} == {"蛋", "牛奶／羊奶", "五辛"},
      "全素：蛋、奶、五辛都衝突")
check({c.tag for c in hp.conflicts(["魚類"], diet="蛋奶素")} == {"魚類"}, "魚類算海鮮，素食會提醒")
check({c.tag for c in hp.conflicts(["豬肉", "酒精", "牛肉"], religion=["伊斯蘭教（清真／Halal）"])} == {"豬肉", "酒精"},
      "清真：豬肉、酒精")
check(not hp.conflicts(["花生"], allergens=["都沒有"]), "「都沒有」不會衝突")
from database.db_manager import Product  # noqa: E402
b21 = new_bridge()
b21.db.upsert_product(Product("PEANUT", "花生醬", 80.0, 340.0, 20.0, tags=["花生", "大豆"], shelf="L4"))
b21.continue_as_guest()
b21.loading_profile_choice("B")
b21.wizard_toggle_allergen("花生")
for stage in ("diet", "religion", "budget"):
    b21.wizard_goto(stage)
b21.set_budget("1000")
b21.on_gate_crossing("entering")
b21.on_weight_sample(0.0)
b21.on_hardware_barcode("PEANUT")
p = b21.get_state()
check(p["pending_item"]["health"] == "含花生（過敏原：花生）", "比對中的商品標出衝突", p["pending_item"])
b21.on_hardware_barcode("PEANUT")       # 已經在比對中：不重複提醒（被狀態機忽略）
b21.on_weight_sample(340.0)
p = b21.get_state()
check(p["cart_count"] == 1 and "花生" in p["cart_items"][0]["health"], "只提醒不阻擋：照樣加入，清單上標出來",
      p["cart_items"])

print("\n[22] 特價：結帳金額套用折扣")
b22 = new_bridge()
b22.db.upsert_product(Product("SALE", "即期沙拉", 60.0, 250.0, 25.0, discount_pct=50, shelf="L3"))
to_shopping(b22)
b22.on_hardware_barcode("SALE")
p = b22.get_state()
check(p["pending_item"]["price"] == 30.0 and p["pending_item"]["list_price"] == 60.0, "比對中顯示特價與原價",
      p["pending_item"])
b22.on_weight_sample(250.0)
p = b22.get_state()
check(p["cart_total"] == 30.0 and p["cart_list_total"] == 60.0, "總額用特價，原價合計另外給", (p["cart_total"], p["cart_list_total"]))
b22.lock_checkout()
b22.confirm_payment("LINE Pay")
tx = b22.db.list_transactions()[0]
check(tx.total == 30.0 and tx.items[0].unit_price == 30.0, "交易紀錄記的是實收金額", tx)

print("\n[23] 錢包管家：超過 80%、100% 各提醒一次")
b23 = new_bridge()
to_shopping(b23, budget="40")
b23.on_hardware_barcode("4710018001234")   # 25 元
b23.on_weight_sample(320.0)
p = b23.get_state()
check(p["notice"] is None and p["budget_remaining"] == 15.0, "62%：不提醒", (p["notice"], p["budget_remaining"]))
b23.on_hardware_barcode("4711080012345")   # 15 元 → 40 = 100%
b23.on_weight_sample(925.0)
p = b23.get_state()
check(p["notice"] and "100%" in p["notice"], "到 80% 以上提醒一次", p["notice"])
b23.on_hardware_barcode("4710036122345")   # 30 元 → 70 > 40
b23.on_weight_sample(970.0)
p = b23.get_state()
check(p["notice"] and "超過本次預算" in p["notice"] and p["budget_remaining"] == -30.0, "超過預算再提醒", p["notice"])
p = b23.set_session_budget("200")
p = b23.set_session_budget("50")
check("超過本次預算" in (p["notice"] or ""), "改預算後重新判斷", p["notice"])

print("\n[24] 優惠頁：特價、搭配、依偏好與預算推薦，全部從資料庫算")
b24 = new_bridge()
db24 = b24.db
db24.upsert_product(Product("MILK", "鮮奶", 90.0, 950.0, 50.0, shelf="L2", pairs_with=["CEREAL"]))
db24.upsert_product(Product("CEREAL", "穀片", 120.0, 300.0, 30.0, shelf="R3"))
db24.upsert_product(Product("SALAD", "即期沙拉", 60.0, 250.0, 25.0, discount_pct=50, shelf="L3"))
db24.upsert_product(Product("NUTS", "綜合堅果", 150.0, 200.0, 20.0, tags=["堅果類"], shelf="R1"))
db24.upsert_product(Product("WINE", "紅酒", 900.0, 1200.0, 60.0, tags=["酒精"], shelf="L1"))
b24.continue_as_guest()
b24.loading_profile_choice("B")
b24.wizard_toggle_allergen("堅果類")
for stage in ("diet", "religion", "budget"):
    b24.wizard_goto(stage)
b24.set_budget("500")
b24.on_gate_crossing("entering")
b24.on_weight_sample(0.0)
b24.on_hardware_barcode("MILK")
b24.on_weight_sample(950.0)
from core.shopping.promotions import Promotion  # noqa: E402
# 2026-11-30：優惠規則（滿額、組合、多件）存在 promotions 表，結帳真的扣錢
db24.add_promotion(Promotion("bundle", "早餐組合", {"items": ["MILK", "CEREAL"], "price": 180}))
db24.add_promotion(Promotion("threshold", "滿 300 折 30", {"min_total": 300, "off": 30}))
db24.add_promotion(Promotion("multibuy", "沙拉 2 盒 $50", {"barcode": "SALAD", "qty": 2, "price": 50}))
db24.add_promotion(Promotion("ad", "週末飲料節", {"items": ["MILK"]}, body="第二件 6 折", tag="限時"))
db24.add_promotion(Promotion("threshold", "過期的", {"min_total": 10, "off": 5}, start_at=0, end_at=1))
p = b24.get_state()
promos = p["promotions"]
near = {c["kind"]: c for c in promos["personal"]["near"]}
check(p["cart_total"] == 90.0 and not p["cart_discounts"], "只有鮮奶：還沒達成任何優惠（過期的不算）", p["cart_discounts"])
check("bundle" in near and [r["barcode"] for r in near["bundle"]["products"]] == ["CEREAL"] and near["bundle"]["saved"] == 30,
      "差一點：早餐組合還差穀片（省 $30），卡片附穀片的導航／＋清單", near.get("bundle"))
check("threshold" in near and "再買 $210" in near["threshold"]["detail"], "差一點：滿 300 還差 $210", near.get("threshold"))
check(near.get("bundle", {}).get("detail", "").startswith("還差 穀片×1"), "差一點：只差 1 件也寫出 ×1", near.get("bundle"))
check("multibuy" not in near, "多件：一件都沒有、清單上也沒有 → 不算差一點")
ev = [e["title"] for e in promos["events"]]
check(ev[0] == "週末飲料節" and "過期的" not in ev and len(ev) == 4, "促銷活動：活動廣告在前，過期的不列", ev)
b24.on_hardware_barcode("CEREAL")
pend = b24.get_state()["pending_item"]
check(pend and pend["total_after"] == 180.0, "比對中：加入後總額已經算進組合價（90+120 → 180）", pend)
b24.on_weight_sample(1250.0)
p = b24.get_state()
check(p["cart_subtotal"] == 210.0 and p["cart_total"] == 180.0
      and [d["title"] for d in p["cart_discounts"]] == ["早餐組合"], "放進穀片：組合價套用，應付 $180", p["cart_discounts"])
b24.on_hardware_barcode("SALAD")
b24.on_weight_sample(1500.0)
b24.on_hardware_barcode("SALAD")
b24.on_weight_sample(1750.0)
p = b24.get_state()
check(p["cart_subtotal"] == 270.0 and p["cart_total"] == 230.0, "兩盒沙拉：小計 270（含單品 5 折）、多件 2 盒 $50 再省 $10 → 230",
      (p["cart_subtotal"], p["cart_total"], p["cart_discounts"]))
names = [d["title"] for d in p["cart_discounts"]]
check(names == ["早餐組合", "沙拉 2 盒 $50"], "滿 300 用組合、多件折完的金額算（240 < 300）→ 不套", names)
promos = p["promotions"]
check(promos["personal"]["saved"] == round(p["cart_list_total"] - p["cart_total"], 2)
      and promos["personal"]["applied"][0]["kind"] == "discount", "本次已省 = 原價合計 − 應付；單品特價列在已套用", promos["personal"])
check(p["budget_remaining"] == 500 - 230.0, "預算用折後應付計算", p["budget_remaining"])
cat = {c["barcode"]: c for c in b24.search_products("")["results"]}
check(cat["MILK"]["cart_qty"] == 1 and cat["NUTS"]["health"] and cat["SALAD"]["shelf"] == "L3", "搜尋結果的商品資料齊全",
      cat["NUTS"])

print("\n[24b] AI 購物助理（Agent）：工具真的會動到清單與導航；回答在背景執行緒，換顧客就丟掉")
import time as _t24  # noqa: E402


class _FakeAgent:
    """代替 Gemini：照劇本呼叫工具（真的 Agent 由模型決定），回傳一段文字。"""
    def __init__(self, tools, script):
        self.tools = {f.__name__: f for f in tools}
        self.script, self.calls, self.resets = script, [], 0

    def ask(self, text):
        self.calls.append(text)
        return self.script(self.tools, text)

    def reset(self):
        self.resets += 1


def _ai_wait(b, timeout=3.0):
    """等 AI 回答完，回傳「看到回答完」的那一份狀態（提示只出現在一份 payload 裡，再拿一次就沒了）。"""
    t0 = _t24.time()
    p = b.get_state()
    while p["promotions"]["ai"]["busy"] and _t24.time() - t0 < timeout:
        _t24.sleep(0.02)
        p = b.get_state()
    return p


def _script(tools, text):
    found = tools["search_products"]("穀片")
    status = tools["get_shopping_status"]()
    promos = tools["get_promotions"]()
    assert found["items"][0]["barcode"] == "CEREAL" and status["payable"] == 230.0 and len(promos) == 4, (found, status)
    assert status["health_settings"]["allergens"] == ["堅果類"], status["health_settings"]
    r = tools["add_to_shopping_list"]("CEREAL", 2)
    n = tools["start_navigation"]("CEREAL")
    bad = tools["add_to_shopping_list"]("NOPE", 1)
    assert r["ok"] and r["remaining_in_list"] == 2 and n["ok"] and not bad["ok"], (r, n, bad)
    return "已把穀片 2 包加進清單並開始導航；也可以搭配鮮奶。"


fake = _FakeAgent(b24._ai_tools(), _script)
b24._ai_agent = fake
p = b24.ai_ask("幫我準備早餐")
check(p["promotions"]["ai"]["busy"] and p["promotions"]["ai"]["messages"][-1] == {"role": "user", "text": "幫我準備早餐", "products": []},
      "送出：問題先出現在對話、顯示思考中", p["promotions"]["ai"])
check(b24.ai_ask("再問一次")["last_error"], "還在回答時不能再問")
p = _ai_wait(b24)
msg = p["promotions"]["ai"]["messages"][-1]
check(msg["role"] == "ai" and "穀片" in msg["text"] and [x["barcode"] for x in msg["products"]] == ["CEREAL", "MILK"],
      "回答出現；下面附 AI 動過的穀片＋回答提到的鮮奶", msg)
check(p["nav_target"] == "CEREAL" and [i["barcode"] for i in p["shopping_list"]["items"]] == ["CEREAL"]
      and p["shopping_list"]["items"][0]["wanted"] == 2, "工具真的加進清單、開始導航", (p["nav_target"], p["shopping_list"]))
check((p["notice"] or "") == "AI 已加入清單：穀片×2（還差 2 件）；AI 已開始導航到「穀片」，到「導航」頁看路線",
      "AI 加清單／導航：回答完跳提示（list_add 自己的提示被工具回傳吃掉，要另外補）", p["notice"])


def _boom(tools, text):
    from ai.agent import AgentError
    raise AgentError("沒有設定 GEMINI_API_KEY（測試）")


fake.script = _boom
b24.ai_ask("壞掉")
p = _ai_wait(b24)
check(p["promotions"]["ai"]["error"] == "沒有設定 GEMINI_API_KEY（測試）" and not p["promotions"]["ai"]["busy"],
      "AI 出錯：顯示原因，不假裝有回答", p["promotions"]["ai"])
check(p["notice"] is None, "沒做任何動作就出錯：不跳 AI 動作提示", p["notice"])


def _add_then_boom(tools, text):
    from ai.agent import AgentError
    tools["add_to_shopping_list"]("MILK", 1)
    raise AgentError("伺服器忙碌（測試）")


fake.script = _add_then_boom
b24.ai_ask("加鮮奶")
p = _ai_wait(b24)
check(p["promotions"]["ai"]["error"] == "伺服器忙碌（測試）" and (p["notice"] or "").startswith("AI 已加入清單：鮮奶×1"),
      "加了清單才出錯：錯誤照樣顯示，已經加進清單的也要提示", (p["promotions"]["ai"]["error"], p["notice"]))
p = b24.ai_clear()
check(p["promotions"]["ai"]["messages"] == [] and fake.resets == 1, "清除對話：對話與 AI 記憶都重來")
import os as _os  # noqa: E402
from ai.agent import AgentError as _AE, ShoppingAgent as _SA  # noqa: E402
_old = _os.environ.pop("GEMINI_API_KEY", None)
try:
    _SA([]).ask("hi")
    check(False, "沒有 GEMINI_API_KEY 要報錯")
except _AE as exc:
    check("GEMINI_API_KEY" in str(exc), "真的 Agent：沒有金鑰直接報錯（講怎麼設）", str(exc))
finally:
    if _old is not None:
        _os.environ["GEMINI_API_KEY"] = _old
import gc as _gc  # noqa: E402
_os.environ["GEMINI_API_KEY"] = "dummy-for-test"
try:
    _ag = _SA([])
    _ag._chat = _ag._new_chat()                     # 不連網：只建立連線物件
    _gc.collect()
    _h = getattr(getattr(_ag._client, "_api_client", None), "_httpx_client", None)
    check(_h is not None and not _h.is_closed,
          "建立對話後 genai.Client 要留著（被回收會關連線 → Cannot send a request, as the client has been closed）")
    # 自動函式呼叫走一輪（不連網：把 SDK 送請求的那一層換成假的回應）：模型要求呼叫工具 → SDK 執行 → 再回文字
    from google.genai import types as _gt
    _afc_calls, _afc_seen = [], []

    def add_to_shopping_list(barcode: str, quantity: int) -> dict:
        """把商品加進清單"""
        _afc_calls.append((barcode, quantity))
        return {"ok": True}

    _ag3 = _SA([add_to_shopping_list], model="m", fallback_models=[], mutating=["add_to_shopping_list"])
    _ag3._chat = _ag3._new_chat()

    def _fake_gen(*, model, contents, config):
        _afc_seen.append(model)
        part = (_gt.Part(function_call=_gt.FunctionCall(name="add_to_shopping_list", args={"barcode": "TEA", "quantity": 2}))
                if len(_afc_seen) == 1 else _gt.Part(text="已加入"))
        return _gt.GenerateContentResponse(candidates=[_gt.Candidate(content=_gt.Content(role="model", parts=[part]))])

    _ag3._client.models._generate_content = _fake_gen
    check(_ag3.ask("加兩瓶綠茶") == "已加入" and _afc_calls == [("TEA", 2)] and len(_afc_seen) == 2
          and _ag3._client._api_client._http_options.api_version == "v1beta",
          "SDK 自動函式呼叫：模型要工具 → 執行 add_to_shopping_list(TEA, 2) → 回文字；API 版本 v1beta", (_afc_calls, _afc_seen))
except _AE:
    print("  （沒裝 google-genai，略過連線物件檢查）")
finally:
    if _old is not None:
        _os.environ["GEMINI_API_KEY"] = _old
    else:
        _os.environ.pop("GEMINI_API_KEY", None)

# 伺服器忙（503）：換下一個模型、帶著對話紀錄重問；這一題已經改過東西就不重問；錯誤訊息講人話
class _Busy(Exception):
    def __init__(self, code):
        super().__init__(f"{code} UNAVAILABLE")
        self.code = code


class _FakeChat:
    def __init__(self, model, plan, history):
        self.model, self.plan, self.history = model, plan, history

    def send_message(self, text):
        act = self.plan[self.model]
        if callable(act):
            return act(text)
        raise _Busy(act)

    def get_history(self):
        return ["舊對話"]


class _Resp:
    def __init__(self, text):
        self.text = text


def _agent_with(plan, tools=(), mutating=()):
    ag = _SA(list(tools), model="m1", fallback_models=["m2"], mutating=mutating)
    made = []

    def _nc(history=None):
        made.append((ag.model, history))
        return _FakeChat(ag.model, plan, history)
    ag._new_chat = _nc
    return ag, made


_ag, _made = _agent_with({"m1": 503, "m2": lambda t: _Resp("m2 回答")})
check(_ag.ask("hi") == "m2 回答" and _made == [("m1", None), ("m2", ["舊對話"])],
      "m1 忙（503）→ 換 m2、帶著對話紀錄重問", _made)
_ag, _made = _agent_with({"m1": 503, "m2": 503})
try:
    _ag.ask("hi")
    check(False, "兩個都忙要報錯")
except _AE as exc:
    check("伺服器忙碌（503）" in str(exc) and "m1、m2" in str(exc), "全部都忙：講清楚試過哪些模型", str(exc))


def add_to_shopping_list(barcode: str, quantity: int) -> dict:
    """測試用"""
    return {"ok": True}


def _added_then_busy(text):
    _ag2._tools[0]("X", 1)                        # 模型已經呼叫過加清單
    raise _Busy(503)


_ag2, _made2 = _agent_with({"m1": _added_then_busy, "m2": lambda t: _Resp("不該到這")},
                            tools=[add_to_shopping_list], mutating=["add_to_shopping_list"])
try:
    _ag2.ask("加牛奶")
    check(False, "改過東西後忙碌不能重問")
except _AE:
    check(len(_made2) == 1 and _ag2._tools[0].__name__ == "add_to_shopping_list"
          and _ag2._tools[0].__doc__ == "測試用", "已經加過清單才忙碌：不換模型重問（免得加兩次）；包裝後名稱、說明不變")
_ag, _made = _agent_with({"m1": 404, "m2": lambda t: _Resp("m2 回答")})
check(_ag.ask("hi") == "m2 回答" and [m for m, _ in _made] == ["m1", "m2"], "m1 不能用（404）→ 換 m2", _made)
_ag, _ = _agent_with({"m1": 404, "m2": 404})
try:
    _ag.ask("hi")
    check(False, "全部 404 要報錯")
except _AE as exc:
    check("404" in str(exc) and "ai.model" in str(exc) and "m1、m2" in str(exc), "全部 404：附原始訊息與怎麼列出能用的模型", str(exc))
check(_SA([], model="gemini-3.1-flash-lite").models == ["gemini-3.1-flash-lite", "gemini-flash-lite-latest"], "備用模型去重")

# 結帳：交易紀錄記下折扣
b24.lock_checkout()
b24.confirm_payment("cash")
_tx = db24.list_transactions()[0]
check(_tx.total == 230.0 and _tx.discount == 40.0 and [d["title"] for d in _tx.discounts] == ["早餐組合", "沙拉 2 盒 $50"],
      "交易紀錄：應付 230、折 40、各項優惠", (_tx.total, _tx.discount, _tx.discounts))

print("\n[25] 沒掃碼的重量變化要放棄：要店員刷工作證")
from core.shopping.state_machine import TimeoutTick  # noqa: E402
import time as _time  # noqa: E402
b25 = new_bridge()
to_shopping(b25)
b25.on_weight_sample(300.0)                         # 放了東西沒掃碼
b25.sm.process_event(TimeoutTick(now=_time.time() + 30))
p = b25.get_state()
check(p["sm_state"] == STATE_WEIGHT_MISMATCH_ERROR and p["pending_item_barcode"] is None, "逾時進入秤重異常")
p = b25.void_pending()
check(p["sm_state"] == STATE_WEIGHT_MISMATCH_ERROR and p["staff_pending"] == "void" and p["assist_open"],
      "使用者按放棄只送出申請，狀態不變", (p["sm_state"], p["staff_pending"]))
b25.on_hardware_barcode("STAFF-0001")
p = b25.get_state()
check(p["sm_state"] == STATE_SHOPPING and p["assist_open"] is None and "放棄" in (p["notice"] or ""),
      "店員刷工作證後才放棄", (p["sm_state"], p["notice"]))
b25b = new_bridge()
to_shopping(b25b)
b25b.on_hardware_barcode("4710428061234")
b25b.on_weight_sample(400.0)                        # 掃過碼、重量不符
p = b25b.void_pending()
check(p["sm_state"] == STATE_SHOPPING and p["staff_pending"] is None, "掃過碼的那一筆不用店員就能放棄", p["sm_state"])

print("\n[26] 登入時推車已經在門內：直接算進場")
side = {"v": "a"}
db26 = DBManager(tempfile.mktemp(suffix=".db"))
db26.init_db(seed=True)
b26 = Bridge(db=db26, sm=CartStateMachine(db=db26, cart=CartManager(), config=logic_config()),
             window_holder={"window": None}, gate_side=lambda: side["v"])
p = b26.continue_as_guest()
check(p["sm_state"] == STATE_SHOPPING, "BLE 已確認在門內 → 登入就進場", p["sm_state"])
b26.force_logout("換人")
side["v"] = "b"
p = b26.continue_as_guest()
check(p["sm_state"] == STATE_LOGGED_IN_OUTSIDE_ZONE, "在門外 → 照常等穿越門口", p["sm_state"])

print("\n[27] 舊資料庫自動補欄位；product_admin 的標籤／貨架／折扣")
import sqlite3 as _sq  # noqa: E402
old = tempfile.mktemp(suffix=".db")
c = _sq.connect(old)
c.execute("CREATE TABLE products (barcode TEXT PRIMARY KEY, name TEXT NOT NULL, unit_price REAL NOT NULL, "
          "standard_weight_g REAL NOT NULL, weight_tolerance_g REAL NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
c.execute("INSERT INTO products VALUES ('/3R8T2CX','手機',1.0,195.0,19.5,'x')")
c.commit()
c.close()
dbo = DBManager(old)
dbo.init_db(seed=False)
po = dbo.get_product("/3R8T2CX")
check(po is not None and po.tags == [] and po.shelf == "" and po.discount_pct == 0, "舊資料庫補上欄位、原資料還在", po)
import tools.product_admin as pa  # noqa: E402
meta = pa.parse_meta({"tags": "花生;大豆", "shelf": "l4", "discount_pct": "30"}, "/3R8T2CX", po)
check(meta == {"tags": ["花生", "大豆"], "shelf": "L4", "discount_pct": 30.0, "pairs_with": []}, "解析標籤、貨架、折扣", meta)
for bad in ({"tags": "鹽"}, {"shelf": "B2"}, {"shelf": "M3"}, {"shelf": "L6"}, {"shelf": "WL4"}, {"discount_pct": "120"}):
    try:
        pa.parse_meta(bad, "X", None)
        check(False, f"錯誤的值要擋下來：{bad}")
    except ValueError:
        check(True, f"錯誤的值要擋下來：{bad}")
dbo.upsert_product(pa.with_meta(po, meta))
kept = pa.parse_meta({}, "/3R8T2CX", dbo.get_product("/3R8T2CX"))
check(kept["tags"] == ["花生", "大豆"], "沒給的欄位沿用原本的（重秤商品不會清掉標籤）", kept)
csvp = tempfile.mktemp(suffix=".csv")
pa.export_csv(dbo, csvp)
db2 = DBManager(tempfile.mktemp(suffix=".db"))
db2.init_db(seed=False)
ok, errs = pa.import_csv(db2, csvp)
p2 = db2.get_product("/3R8T2CX")
check(ok == 1 and not errs and p2.tags == ["花生", "大豆"] and p2.shelf == "L4" and p2.discount_pct == 30,
      "CSV 匯出再匯入，標籤等都在", (ok, errs, p2))

print("\n[28] 店面平面圖：貨架代碼、路線、推車位置在定位點對齊")
import math as _m  # noqa: E402
from core.store import layout as sl  # noqa: E402
lay = sl.load(TEST_STORE)
sl.validate(lay)
check(True, "實際場地平面圖通過檢查")
check(sl.codes(lay) == ["L1", "L2", "L3", "L4", "L5", "R1", "R2", "R3", "R4", "R5", "WL1", "WL2", "WL3", "WB1", "WB2", "WB3", "WR1", "WR2", "WR3"],
      "兩座貨架各 5 個位置（含端架）＋ㄇ形 3 面靠牆各 3 個（只有朝店內那面）", sl.codes(lay))
check(sl.describe(lay, "WL1") == "左牆・前段" and sl.slot_point(lay, "WB2") == (0.015, 4.875) and sl.describe(lay, "L5") == "左架・前端（端架）"
      and sl.instruction(lay, "WR3").endswith("往右走到右牆 → 後段") and not sl.is_valid(lay, "WL5"),
      "靠牆位置：代碼、停車點（商品嵌在牆裡：牆面往內 0.02 + 0.3 m）、說明；靠牆的用自己的位置、不套共用的 1~5", (sl.slot_point(lay, "WB2"), sl.instruction(lay, "WR3")))
check(all(sl.route(lay, c) for c in sl.codes(lay)), "19 個位置都規劃得出路線")
check(sl.describe(lay, "l3") == "左架・左側・前段", "代碼 → 中文位置", sl.describe(lay, "l3"))
check(sl.slot_point(lay, "L1") == (-1.43, 3.98) and sl.slot_point(lay, "R4") == (1.47, 3.37),
      "停車點：貨架那一面往外 0.3 m、沿長邊 3/4 與 1/4", (sl.slot_point(lay, "L1"), sl.slot_point(lay, "R4")))
from core.store import navigation as nv  # noqa: E402


def route_clear(lay_, pts, margin=0.15):
    """路線每一段每隔 1 cm 取一點：在大廳或長廊裡，離每座貨架至少 margin。"""
    hall, cor = lay_["hall"], lay_["corridor"]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        n = max(1, int(_m.hypot(bx - ax, by - ay) / 0.01))
        for k in range(n + 1):
            x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
            in_hall = hall[0] <= x <= hall[1] and hall[2] <= y <= hall[3]
            in_cor = cor[0] <= x <= cor[1] and cor[2] - 1e-9 <= y <= cor[3]
            if not (in_hall or in_cor):
                return False, (x, y, "出界")
            for sh in lay_["shelves"]:
                x0, x1, y0, y1 = sh["rect"]
                dx, dy = max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)
                if _m.hypot(dx, dy) < margin:
                    return False, (x, y, sh["name"])
    return True, None


for code in sl.codes(lay):
    r = sl.route(lay, code)
    ok_, why = route_clear(lay, r)
    check(r[0] == (0.0, 0.0) and r[-1] == sl.slot_point(lay, code) and ok_,
          f"A* 路線 {code}：門口 → 停車點，全程在店裡、離貨架 ≥ 0.15 m", (r, why))
r = sl.route(lay, "L1")
straight = _m.dist((0.0, 0.0), sl.slot_point(lay, "L1"))
check(nv.path_length(r) < straight * 1.35, "路線不繞遠路（不超過直線距離的 1.35 倍）", (nv.path_length(r), straight))
pl = nv.planner_for(lay)
r = pl.plan((-0.8, 2.8), (1.47, 3.98))           # 從左架前面到右架右側：要從貨架前面繞，不能穿過貨架
ok_, why = route_clear(lay, r)
check(ok_ and r[0] == (-0.8, 2.8) and r[-1] == (1.47, 3.98), "從推車目前位置出發，繞過貨架", (r, why))
r = pl.plan((-1.13, 3.5), (0.23, 3.98))          # 起點貼在左架邊上（不在可走區）：先找最近的可走格
ok_, why = route_clear(lay, r[1:])
check(r[0] == (-1.13, 3.5) and ok_, "起點貼著貨架：從最近的可走格開始", (r, why))
check(pl.plan((0.0, 0.0), (0.0, 0.0)) != [] and nv.planner_for(lay) is pl, "同一張圖只建一次格點")
ins = sl.instruction(lay, "R4")
check("往右走到右架" in ins and "右側" in ins and "靠門" in ins, "說明文字", ins)
custom = sl.load({"slots": {"F": {"name": "前面", "face": "前"}, "B": {"name": "後面", "face": "後"}}, "_comment": "x"})
sl.validate(custom)
check(sl.codes(custom)[:2] == ["LF", "LB"] and "_comment" not in custom, "config 可以改分法", sl.codes(custom))
rb = sl.route(custom, "LB")
ok_, why = route_clear(custom, rb)
check(rb[-1] == (-0.81, 4.585) and ok_, "貨架後面：繞過貨架到後側", (rb, why))
for bad, why in (({"anchor": {"name": "x", "x": 0, "y": 6.0}}, "不在店裡"),
                 ({"slot_margin_m": 1.2}, "大廳外"),
                 ({"corridor": [-0.3, 0.3, 0, 2.0]}, "大廳前緣"),
                 ({"slots": {"1": "左上"}}, "slots.1"),
                 ({"shelves": [{"id": "X", "name": "外架", "rect": [3, 4, 3, 4]}]}, "超出大廳")):
    try:
        sl.validate(sl.load(bad))
        check(False, f"不合理的平面圖要擋下來：{bad}")
    except ValueError as exc:
        check(why in str(exc), f"不合理的平面圖要擋下來（{why}）", str(exc))

fr = sl.StoreFrame(lay)
fr.enter(1000.0, 1000.0, 30.0)                      # 進場：里程計航向 30° = 店內方向
check(fr.status == fr.ROUGH, "進場：暫時對齊")
fx_, fy_ = fr.feed(1000.0 + 500 * _m.cos(_m.radians(40)), 1000.0 + 500 * _m.sin(_m.radians(40)))
check(fx_ == 0.0 and 1.25 < fy_ < 1.35, "長廊鎖住方向：還沒到定位點前 x 固定在中線", (fx_, fy_))
fr.anchor(3000.0, 2000.0, 30.0)
check(fr.status == fr.ANCHORED and fr.feed(3000.0, 2000.0) == (0.0, 2.2), "看到定位點：對齊到定位點", fr.last)
check(abs(fr.heading(30.0) - 90.0) < 1e-9, "航向固定成正向（朝店內 = 90°）", fr.heading(30.0))
px, py = fr.to_store(3000.0 + 1000 * _m.cos(_m.radians(30)), 2000.0 + 1000 * _m.sin(_m.radians(30)))
check(abs(px) < 1e-6 and abs(py - 3.2) < 1e-6, "沿航向直走 1 m = 往店內 1 m", (px, py))
px, py = fr.to_store(3000.0 + 1000 * _m.cos(_m.radians(120)), 2000.0 + 1000 * _m.sin(_m.radians(120)))
check(abs(px + 1) < 1e-6 and abs(py - 2.2) < 1e-6, "左轉 90° 走 1 m → 往左 1 m", (px, py))
# IMU 漂了 5°：車子其實還是朝店內（90°），IMU 卻說 35°（估計 95°）。消失點量到 90°。
before = fr.to_store(3000.0, 2000.0)
e = fr.correct_heading(3000.0, 2000.0, 35.0, 90.0, weight=1.0)
check(abs(e - (-5.0)) < 1e-9 and abs(fr.heading(35.0) - 90.0) < 1e-9, "消失點修航向：誤差 −5°，修完 = 90°", (e, fr.heading(35.0)))
check(fr.to_store(3000.0, 2000.0) == before, "修航向時推車目前位置不跳")
check(fr.correct_heading(3000.0, 2000.0, 35.0, 120.0, weight=1.0) is None, "誤差超過 15° 不採用（多半是線找錯）")
check(sl.StoreFrame(lay).correct_heading(0, 0, 0, 90, 1.0) is None, "還沒對齊不修航向")

print("\n[29] 機器視覺：地上的定位點標記、貨架消失點（相機 50 cm 高、往下俯）")
import numpy as _np  # noqa: E402
import cv2 as _cv2  # noqa: E402
from core.store import vision as sv  # noqa: E402
W_, H_ = 640, 360
K_ = _np.array([[450.0, 0, 320], [0, 450.0, 180], [0, 0, 1]])


def render_scene(beta_deg, cam_h=0.5, gamma_deg=None, marker=None, marker_id=0, size_m=0.15):
    """測試用合成影像。世界座標 X 右、Y 前（車頭）、Z 上；相機在 (0, 0, cam_h) 往下俯 beta。
    gamma：畫一組跟車頭夾 gamma 度（往右為正）的水平線（地磚縫、貨架層板），加幾條垂直邊。
    marker：(前方, 右方, 旋轉角) 把 ArUco 標記貼在地上。"""
    b = _m.radians(beta_deg)
    R = _np.stack([[1, 0, 0], [0, -_m.sin(b), -_m.cos(b)], [0, _m.cos(b), -_m.sin(b)]])
    C = _np.array([0, 0, cam_h])

    def proj(P):
        pc = R @ (_np.asarray(P, dtype=float) - C)
        return (K_[0, 0] * pc[0] / pc[2] + K_[0, 2], K_[1, 1] * pc[1] / pc[2] + K_[1, 2]), pc[2]

    out = _np.full((H_, W_), 150, _np.uint8)
    if gamma_deg is not None:
        g = _m.radians(gamma_deg)
        d, nrm = _np.array([_m.sin(g), _m.cos(g), 0]), _np.array([_m.cos(g), -_m.sin(g), 0])
        for off in (-1.4, -0.9, 0.9, 1.4):
            for z in (0.0, 0.25, 0.8):
                (p1, z1), (p2, z2) = proj(off * nrm + 1.2 * d + [0, 0, z]), proj(off * nrm + 6 * d + [0, 0, z])
                if z1 > 0 and z2 > 0:
                    _cv2.line(out, tuple(map(int, p1)), tuple(map(int, p2)), 30, 2)
            for k in (1.5, 2.5):
                (p1, _), (p2, _) = proj(off * nrm + k * d), proj(off * nrm + k * d + [0, 0, 0.8])
                _cv2.line(out, tuple(map(int, p1)), tuple(map(int, p2)), 30, 2)
    if marker is not None:
        fwd, right, rot = marker
        mk = sv.make_marker(marker_id, 300)
        hf = size_m * mk.shape[0] / 300 / 2                 # 含白邊的半邊長
        c_, s_ = _m.cos(_m.radians(rot)), _m.sin(_m.radians(rot))
        dst = [proj([right + c_ * ox - s_ * oy, fwd + s_ * ox + c_ * oy, 0])[0]
               for ox, oy in ((-hf, hf), (hf, hf), (hf, -hf), (-hf, -hf))]
        src = _np.float32([[0, 0], [mk.shape[1], 0], [mk.shape[1], mk.shape[0]], [0, mk.shape[0]]])
        Hm = _cv2.getPerspectiveTransform(src, _np.float32(dst))
        warped = _cv2.warpPerspective(mk, Hm, (W_, H_))
        mask = _cv2.warpPerspective(_np.full_like(mk, 255), Hm, (W_, H_))
        out[mask > 0] = warped[mask > 0]
    return out


det = sv.AnchorDetector(0, 0.15, K_)
for beta, fwd, right, rot in ((30, 1.0, 0.1, 0), (35, 0.8, -0.2, 20), (25, 1.4, 0.0, -10)):
    sg = det.detect(render_scene(beta, marker=(fwd, right, rot)))
    check(sg is not None and abs(sg.forward_m - fwd) < 0.05 and abs(sg.lateral_m - right) < 0.03
          and abs(sg.height_m - 0.5) < 0.03,
          f"地上標記（俯角 {beta}°、轉 {rot}°）：前方 {fwd} m、右方 {right} m、相機高 0.5 m", sg)
check(sv.AnchorDetector(1, 0.15, K_).detect(render_scene(30, marker=(1.0, 0.1, 0))) is None, "編號不對的標記不算")
# 標記的方向：render_scene 的 rot 是標記逆時針轉幾度（上緣往左），所以上緣在車頭右邊 φ = −rot
det3 = sv.AnchorDetector([0, 1, 2], 0.15, K_)
for rot in (0, 20, -30, 90, 170):
    sg = det3.detect(render_scene(30, marker=(1.0, 0.1, rot)))
    check(sg is not None and sg.marker_id == 0 and abs(sl.wrap_deg(sg.marker_dir_deg + rot)) < 1.5,
          f"標記上緣方向：轉 {rot}° → φ ≈ {-rot}°", sg)
sc2 = render_scene(30, marker=(1.3, -0.2, 0), marker_id=2)
sc1 = render_scene(30, marker=(0.8, 0.2, 45), marker_id=1)
both = _np.where(sc1 != 150, sc1, sc2)
found = det3.detect_all(both)
check([f[0].marker_id for f in found] == [1, 2] and det3.detect(both).marker_id == 1,
      "同時看到兩張：都認得、detect() 取最近的那張", [(f[0].marker_id, round(f[0].ground_m, 2)) for f in found])
check(abs(sv.vp_offset_deg(320 + 450 * _m.tan(_m.radians(8)) / _m.cos(_m.radians(30)),
                           180 - 450 * _m.tan(_m.radians(30)), K_) - 8.0) < 1e-9,
      "δ 公式：俯角 30°、水平夾角 8° 的消失點 → δ = 8°")
for beta, gamma in ((30, 6.0), (25, -10.0), (35, 0.0)):
    sc = render_scene(beta, gamma_deg=gamma)
    vp = sv.vanishing_point(sv.detect_lines(sc), W_, H_)
    dlt = None if vp is None else sv.vp_offset_deg(vp.u, vp.v, K_)
    check(dlt is not None and abs(dlt - gamma) < 1.0, f"合成貨架（俯角 {beta}°）：消失點量到 δ ≈ {gamma}°", dlt)
check(sv.vanishing_point(sv.detect_lines(_np.full((H_, W_), 150, _np.uint8)), W_, H_) is None, "空白影像沒有消失點")
check(abs(sv.heading_from_vp(5.0, 97.0) - 95.0) < 1e-9, "θ = φ + δ，φ 取最近的座標軸（90°）")
check(abs(sv.heading_from_vp(-3.0, 182.0) - 177.0) < 1e-9, "朝 −x 方向時 φ = 180°")

print("\n[29b] 現場驗證工具（tools/verify_store_vision.py）的量測與彙整")
from tools import verify_store_vision as vsv  # noqa: E402
from core.config import VISION_DEFAULTS as _VISION_DEFAULTS  # noqa: E402
vc_ = dict(_VISION_DEFAULTS)
sc = render_scene(30, gamma_deg=4.0, marker=(1.0, 0.1, 0))
r_ = vsv.measure(sc, det, K_, vc_)
check(r_["anchor"] is not None and r_["anchor"]["accepted"] and abs(r_["anchor"]["forward_m"] - 1.0) < 0.05,
      "標記：前方 1 m、app 會採用", r_["anchor"])
check(r_["vp"] is not None and abs(r_["vp"]["delta_deg"] - 4.0) < 1.0 and abs(r_["vp"]["beta_deg"] - 30.0) < 1.5,
      "消失點：δ ≈ 4°、俯角 β ≈ 30°", r_["vp"])
r_far = vsv.measure(render_scene(25, marker=(1.4, 0.0, 0), cam_h=0.5), det, K_, dict(vc_, anchor_trigger_m=1.2))
check(r_far["anchor"] is not None and not r_far["anchor"]["accepted"], "超過 anchor_trigger_m：看到但不採用", r_far["anchor"])
r_h = vsv.measure(sc, det, K_, dict(vc_, camera_height_m=0.8))
check(not r_h["anchor"]["accepted"], "算出的相機高跟 config 差太多：不採用", r_h["anchor"])
blank = vsv.measure(_np.full((H_, W_), 150, _np.uint8), det, K_, vc_)
s_ = vsv.summarize([r_, r_, blank])
check(s_["frames"] == 3 and s_["anchor_frames"] == 2 and s_["vp_frames"] == 2
      and abs(s_["forward_m"] - r_["anchor"]["forward_m"]) < 1e-12, "彙整：偵測張數與中位數", s_)
check(vsv.summarize([blank])["forward_m"] is None, "都沒看到：中位數是 None（不補值）")

print("\n[30] 推車位置接進 app：進場、定位點、消失點、出場作廢")


def _xy(cp):
    return {k: cp[k] for k in ("x", "y", "status") if k in cp}


b28 = new_bridge()
b28.db.upsert_product(Product("TEA", "綠茶", 20.0, 600.0, 30.0, shelf="R2"))
b28.db.upsert_product(Product("OLD", "舊代碼", 20.0, 600.0, 30.0, shelf="B2"))   # 舊九宮格代碼直接寫進 DB
cat = {c: b28.product_detail(c) for c in ("TEA", "OLD")}
check(cat["TEA"]["shelf_text"] == "右架・右側・後段" and cat["TEA"]["route"][-1] == [1.47, 3.98] and cat["TEA"]["instruction"],
      "商品詳情拿到中文位置、路線、說明", cat["TEA"])
check(cat["OLD"]["shelf"] == "" and cat["OLD"]["route"] == [], "不在平面圖上的代碼不顯示（不亂畫）", cat["OLD"])
st = b28.get_state()
check(set(st["store"]) == {"hall", "corridor", "anchor", "shelves", "slots", "markers"}, "payload 帶平面圖", list(st["store"]))
b28.on_pose(0.0, 0.0, 90.0, 0.0)
check(b28.get_state()["cart_pos"] == {"status": "none"}, "還沒登入：沒有推車位置")
p = b28.anchor_here()
check(p["last_error"] and "管制區" in p["last_error"], "沒進管制區不能對齊", p["last_error"])
to_shopping(b28)
b28.on_pose(5000.0, 5000.0, 90.0, 1.0)
b28.on_gate_crossing("entering")
b28.on_pose(5000.0, 5000.0, 90.0, 1.1)
check(b28.get_state()["cart_pos"]["status"] == "rough", "進場後：約略位置")
b28.on_pose(5000.0, 6650.0, 90.0, 4.0)
b28.on_anchor_seen(sv.AnchorSighting(forward_m=1.0, lateral_m=0.0, height_m=0.5))
p = b28.get_state()
check(_xy(p["cart_pos"]) == {"x": 0.0, "y": 1.2, "status": "anchored"} and "定位點" in (p["notice"] or ""),
      "看到前方 1 m 的地上標記 → 推車在定位點後 1 m，對齊並提示", (p["cart_pos"], p["notice"]))
b28.on_pose(5000.0, 7150.0, 90.0, 4.5)              # 往前推 0.5 m，標記剩前方 0.5 m、偏右 0.1 m
b28.on_anchor_seen(sv.AnchorSighting(forward_m=0.5, lateral_m=0.1, height_m=0.5))
check(_xy(b28.get_state()["cart_pos"]) == {"x": -0.1, "y": 1.7, "status": "anchored"},
      "越近越準：每次看到都重新對齊（標記偏右 = 推車偏左）", b28.get_state()["cart_pos"])
b28.on_pose(5000.0, 7650.0, 90.0, 5.0)
check(_xy(b28.get_state()["cart_pos"]) == {"x": -0.1, "y": 2.2, "status": "anchored"}, "再往前 0.5 m 正好到定位點",
      b28.get_state()["cart_pos"])
check(b28.get_state()["notice"] is None, "已經對齊了，再看到不重複提示")
b28.on_pose(5000.0 - 1000.0, 7650.0, 90.0, 6.0)
check(_xy(b28.get_state()["cart_pos"]) == {"x": -1.1, "y": 2.2, "status": "anchored"}, "往左 1 m（平面圖單位就是公尺）",
      b28.get_state()["cart_pos"])
b28.on_pose(4000.0, 7650.0, 93.0, 6.1)              # IMU 漂了 3°
b28.on_vp_heading(0.0)                              # 消失點在正中間：其實正對座標軸
check(abs(b28._frame.heading(93.0) - 90.0) < 3 * 0.8 + 1e-6 and b28._frame.heading(93.0) < 93.0,
      "消失點把航向往 90° 拉（w = 0.2）", b28._frame.heading(93.0))
b28.on_gate_crossing("exiting")
check(b28.get_state()["cart_pos"] == {"status": "none"}, "走出門口：位置作廢")
b28.on_gate_crossing("entering")
b28.on_pose(4000.0, 6650.0, 90.0, 7.0)
p = b28.anchor_here()
check(p["cart_pos"]["status"] == "anchored" and p["cart_pos"]["x"] == 0.0, "按「我在定位點」手動對齊", p["cart_pos"])
check(p["cart_pos"]["heading"] == 90 and "route" not in p["cart_pos"], "朝向：對齊時朝店內 = 90°；沒有導航目標就沒有路線",
      p["cart_pos"])
b28.on_pose(4000.0, 6650.0, 180.0, 7.1)             # 原地左轉 90°（里程計航向 90° → 180°）
check(b28.get_state()["cart_pos"]["heading"] == 180, "左轉 90° → 平面圖朝向 180°（朝左）", b28.get_state()["cart_pos"])
b28.on_pose(4000.0, 6650.0, 90.0, 7.2)
p = b28.set_nav_target("TEA")                        # 綠茶在 R2（右架右側後段）
cp = p["cart_pos"]
ok_, why = route_clear(lay, cp["route"][1:])
check(p["nav_target"] == "TEA" and cp["route"][0] == [cp["x"], cp["y"]] and cp["route"][-1] == [1.47, 3.98] and ok_,
      "導航目標：路線從推車目前位置出發、到停車點、不穿過貨架", (cp, why))
b28.on_pose(4000.0, 6650.0 + 800.0, 90.0, 7.3)       # 往前推 0.8 m：路線跟著重算
cp2 = b28.get_state()["cart_pos"]
check(cp2["route"][0] == [cp2["x"], cp2["y"]] and cp2["y"] > cp["y"] + 0.7, "推車移動後路線從新的位置重算", cp2)
p = b28.set_nav_target("OLD")                        # 代碼不在平面圖上
check(p["last_error"] and "貨架位置" in p["last_error"] and b28.get_state()["nav_target"] == "TEA",
      "沒有貨架位置的商品不能導航（原本的目標不變）", p["last_error"])
p = b28.set_nav_target(None)
check(p["nav_target"] is None and "route" not in p["cart_pos"], "關閉導航", p["cart_pos"])
# 從任何方向看到標記都定得出推車的位置與航向（不再假設車頭朝店內）
_m0 = {"id": 0, "x": 0.0, "y": 2.2, "up_deg": 90.0}
check(all(abs(a_ - b_) < 1e-9 for a_, b_ in zip(sl.pose_from_marker(_m0, 1.0, 0.0, 0.0), (0.0, 1.2, 90.0))),
      "車頭朝店內、標記在正前方 1 m：推車在標記後 1 m、航向 90°")
xy_th = sl.pose_from_marker(_m0, 1.0, 0.6, -90.0)    # 推車在大廳 (−1.0, 2.8) 朝右（0°）：標記在前方 1 m、右方 0.6 m
check(all(abs(a_ - b_) < 1e-9 for a_, b_ in zip(xy_th, (-1.0, 2.8, 0.0))),
      "推車在大廳朝右看到長廊的標記：算回 (−1.0, 2.8)、航向 0°（不會被拉回長廊）", xy_th)
xy_th = sl.pose_from_marker(_m0, 1.0, 0.6, -90.0, cam_forward_m=0.35)
check(all(abs(a_ - b_) < 1e-9 for a_, b_ in zip(xy_th, (-1.35, 2.8, 0.0))), "相機在感測器前方 0.35 m：推車點再往後 0.35 m", xy_th)
for bad, why in (({"markers": [{"id": 0, "x": 0, "y": 3}]}, "重複"), ({"markers": [{"id": 7, "x": 5, "y": 3}]}, "不在店裡"),
                 ({"markers": [{"id": 60, "x": 0, "y": 3}]}, "0~49")):
    try:
        sl.validate(sl.load(bad))
        check(False, f"標記設定不合理要擋下來：{bad}")
    except ValueError as exc:
        check(why in str(exc), f"標記設定不合理要擋下來（{why}）", str(exc))
_db31 = DBManager(tempfile.mktemp(suffix=".db"))
_db31.init_db(seed=True)
b31 = Bridge(db=_db31, sm=CartStateMachine(db=_db31, cart=CartManager(), config=logic_config()),
             window_holder={"window": None},
             store={"markers": [{"id": 3, "name": "右架前", "x": 0.85, "y": 2.75, "up_deg": 0.0}]})
to_shopping(b31)
b31.on_pose(0.0, 0.0, 37.0, 1.0)                     # 里程計航向隨便（開機為 0），推車其實在大廳朝右
b31.on_gate_crossing("entering")
b31.on_anchor_seen(sv.AnchorSighting(forward_m=1.0, lateral_m=0.6, height_m=0.5, marker_id=0, marker_dir_deg=-90.0))
cp31 = b31.get_state()["cart_pos"]
check(_xy(cp31) == {"x": -1.0, "y": 2.8, "status": "anchored"} and cp31["heading"] == 0,
      "Bridge：在大廳朝右看到主定位點 → 推車 (−1.0, 2.8)、朝向 0°", cp31)
b31.on_pose(1000.0 * _m.cos(_m.radians(37)), 1000.0 * _m.sin(_m.radians(37)), 37.0, 1.1)   # 沿車頭方向推 1 m
cp31 = b31.get_state()["cart_pos"]
check(_xy(cp31) == {"x": 0.0, "y": 2.8, "status": "anchored"}, "之後的位移照新的航向走（往右 1 m）", cp31)
b31.on_anchor_seen(sv.AnchorSighting(forward_m=0.9, lateral_m=0.05, height_m=0.5, marker_id=3, marker_dir_deg=0.0))
cp31 = b31.get_state()["cart_pos"]
check(_xy(cp31) == {"x": -0.05, "y": 2.8, "status": "anchored"} and cp31["heading"] == 0,
      "看到第二張標記（#3，上緣朝右）：用它重新定位", cp31)
b31.on_anchor_seen(sv.AnchorSighting(forward_m=0.9, lateral_m=0.0, height_m=0.5, marker_id=9, marker_dir_deg=0.0))
check(_xy(b31.get_state()["cart_pos"]) == _xy(cp31), "沒寫在 config 的標記編號不理會", b31.get_state()["cart_pos"])

# 直接模式（app_gui --direct）：不用登入、不用門口，直接在管制區；不做進場的暫時對齊，看到標記才對齊
_db32 = DBManager(tempfile.mktemp(suffix=".db"))
_db32.init_db(seed=True)
b32 = Bridge(db=_db32, sm=CartStateMachine(db=_db32, cart=CartManager(), config=logic_config()),
             window_holder={"window": None},
             store={"markers": [{"id": 4, "name": "後走道交叉口", "x": 0.02, "y": 4.74, "up_deg": 90.0}]})
p32 = b32.start_direct()
check(p32["screen"] == "shopping" and p32["direct"] is True and p32["cart_pos"] == {"status": "none"} and not p32["last_error"],
      "直接模式：直接進購物畫面，還沒對齊", p32["cart_pos"])
b32.on_pose(0.0, 0.0, 10.0, 1.0)
check(b32.get_state()["cart_pos"] == {"status": "none"}, "直接模式：有里程計但還沒看到標記 → 不顯示位置（不從門口猜）")
b32.on_anchor_seen(sv.AnchorSighting(forward_m=1.0, lateral_m=0.0, height_m=0.52, marker_id=4, marker_dir_deg=0.0))
cp32 = b32.get_state()["cart_pos"]
check(_xy(cp32) == {"x": 0.02, "y": 3.74, "status": "anchored"} and cp32["heading"] == 90 and cp32["marker"]["id"] == 4,
      "直接模式：看到 #4 → 位置、航向、最近一次用的標記", cp32)
# 到達判定：推車離停車點 ≤ store.arrive_radius_m（0.3 m）→ 自動結束導航、跳出提示
_db32.upsert_product(Product("TEA", "綠茶", 20.0, 600.0, 30.0, shelf="R2"))
b32.set_nav_target("TEA")                            # 綠茶在 R2，停車點 (1.47, 3.98)
b32.push_pos()
check(b32.get_state()["nav_target"] == "TEA", "還離停車點很遠：導航繼續")
b32.on_anchor_seen(sv.AnchorSighting(forward_m=0.76, lateral_m=-1.25, height_m=0.52, marker_id=4, marker_dir_deg=0.0))
b32.push_pos()                                       # 推車 (1.27, 3.98)：差 0.20 m
st32 = b32.get_state()
check(st32["nav_target"] is None and "route" not in st32["cart_pos"], "到停車點 0.3 m 內：導航自動結束、路線清掉", st32["cart_pos"])
check((st32["notice"] or "").startswith("已到達：綠茶"), "到達提示：商品名稱與位置", st32["notice"])
check(b32.get_state()["notice"] is None, "到達提示只跳一次")
_lay_r = sl.load({"arrive_radius_m": 0})
try:
    sl.validate(_lay_r)
    check(False, "arrive_radius_m = 0 要擋下來")
except ValueError as exc:
    check("arrive_radius_m" in str(exc), "arrive_radius_m 要是正數", str(exc))

# 直接模式全功能：刷條碼＋秤重放進車 → 結帳 → 付款 → 沒有門口偵測，按「結束這次購物」開下一輪
b32.set_nav_target(None)
b32.on_weight_sample(0.0)
b32.on_hardware_barcode("TEA")
p = b32.on_weight_sample(600.0)
check(b32.get_state()["cart_count"] == 1, "直接模式：掃描器、秤重照常（綠茶放進車）", b32.get_state()["cart_count"])
b32.lock_checkout()
p = b32.confirm_payment("cash")
check(p["screen"] == "exit_confirm" and p["direct"], "直接模式：付款後到離場畫面", p["screen"])
_tx = _db32.list_transactions()
check(len(_tx) == 1 and abs(_tx[0].total - 20.0) < 1e-6, "直接模式：交易紀錄照常寫入", _tx)
p = b32.end_direct_session()
check(p["screen"] == "shopping" and p["cart_count"] == 0 and p["direct"] and p["is_guest"] and not p["last_error"],
      "直接模式：按「結束這次購物」→ 開新的一輪（訪客、購物車清空、直接在管制區）", {k: p.get(k) for k in ("screen", "cart_count", "last_error")})
check(new_bridge().end_direct_session()["last_error"], "不是直接模式不能手動結束（平常由門口偵測判定離場）")

b28.set_nav_target("TEA")
b28.force_logout()
check(b28.get_state()["nav_target"] is None, "登出：導航目標清掉")
b28.set_nav_target(None)
# 相機在光流感測器前方 0.35 m、右方 0.05 m：看到標記時換算成感測器（推車位置參考點）的位置
_db30 = DBManager(tempfile.mktemp(suffix=".db"))
_db30.init_db(seed=True)
b30 = Bridge(db=_db30, sm=CartStateMachine(db=_db30, cart=CartManager(), config=logic_config()),
             window_holder={"window": None}, store=TEST_STORE, vision={"camera_forward_m": 0.35, "camera_right_m": 0.05})
to_shopping(b30)
b30.on_pose(0.0, 0.0, 90.0, 1.0)
b30.on_gate_crossing("entering")
b30.on_anchor_seen(sv.AnchorSighting(forward_m=1.0, lateral_m=0.0, height_m=0.5))
check(_xy(b30.get_state()["cart_pos"]) == {"x": -0.05, "y": 0.85, "status": "anchored"},
      "相機在感測器前方 0.35 m：推車位置 = 定位點 − 1.0 m − 0.35 m（右方 0.05 m → x −0.05）",
      b30.get_state()["cart_pos"])
b30.on_pose(0.0, 0.0, 180.0, 1.1)                    # 原地左轉 90°：感測器沒動，地圖上的點也不能動
check(_xy(b30.get_state()["cart_pos"]) == {"x": -0.05, "y": 0.85, "status": "anchored"},
      "原地轉向時推車點不動（參考點是里程計量的那一點）", b30.get_state()["cart_pos"])
check(b28.get_state()["cart_pos"] == {"status": "none"}, "強制登出：位置作廢")

print("\n[31] 相機執行緒：一張影像 → 定位點與消失點交給 Bridge")
import threading as _th  # noqa: E402
from core.config import VISION_DEFAULTS as _VISION_DEFAULTS  # noqa: E402
from ui.workers import VisionConsumer as _VisionConsumer  # noqa: E402
scene = render_scene(30, gamma_deg=6.0, marker=(1.0, 0.1, 0))   # 貨架 + 地上的定位點標記


class _FakeCam:                                           # 測試用：固定回傳同一張影像
    K = K_

    def read_gray(self):
        return scene


class _Rec:
    def __init__(self):
        self.anchor, self.vp = [], []
        self.done = _th.Event()

    def on_anchor_seen(self, d):
        self.anchor.append(d)

    def on_vp_heading(self, delta):
        self.vp.append(delta)
        self.done.set()


rec, stop = _Rec(), _th.Event()
vc = _VisionConsumer(rec, _FakeCam(), sv.AnchorDetector(0, 0.15, K_), dict(_VISION_DEFAULTS, fps=20), stop)
vc.start()
rec.done.wait(5)
stop.set()
vc.join(2)
check(rec.anchor and abs(rec.anchor[0].forward_m - 1.0) < 0.05, "看到地上標記（前方 1 m）→ on_anchor_seen", rec.anchor[:1])
check(rec.vp and abs(rec.vp[0] - 6.0) < 1.0, "貨架消失點 → on_vp_heading(δ ≈ 6°)", rec.vp[:1])

print("\n[32] 重量變了還沒掃碼就推出門：也算沒結帳出場（CRITICAL）")
b32 = new_bridge()
to_shopping(b32)
b32.on_weight_sample(0.0)
b32.on_weight_sample(320.0)                       # 放進東西、沒掃碼
check(b32.sm.get_session().state == "awaiting_item_scan", "進入等掃碼", b32.sm.get_session().state)
b32.on_gate_crossing("exiting")
last = b32.sm.get_alerts()[-1]
check(last.code == "exit_without_checkout" and last.severity == "critical", "發出沒結帳出場的 CRITICAL 警告",
      (last.code, last.severity))

print("\n[32b] 等補掃時掃到沒建檔的條碼：不能卡死（2026-12-02 現場 bug）")
b32b = new_bridge()
to_shopping(b32b)
b32b.on_weight_sample(0.0)
b32b.on_weight_sample(250.0)                      # 放進沒建檔的東西 → 等補掃
s32 = b32b.sm.get_session()
check(s32.state == "awaiting_item_scan" and s32.unscanned_baseline_g == 0.0, "放進去沒掃碼 → 等補掃", (s32.state, s32.unscanned_baseline_g))
b32b.on_hardware_barcode("4710000000000")         # 補掃：查無資料
p = b32b.get_state()
s32 = b32b.sm.get_session()
check(s32.state == "awaiting_item_scan" and s32.unscanned_baseline_g == 0.0 and s32.unscanned_change_started_at is not None,
      "查無資料：還在等補掃，基準重量與計時都保留（以前會被清掉）", (s32.state, s32.unscanned_baseline_g, s32.unscanned_change_started_at))
check("沒有建檔" in (p["last_error"] or "") and "拿出來" in p["last_error"], "提示：沒有建檔、請拿出來", p["last_error"])
b32b.on_weight_sample(0.0)                        # 拿出來
check(b32b.sm.get_session().state == "shopping", "拿出來 → 自動解除回購物（以前卡在等補掃）", b32b.sm.get_session().state)
p = b32b.get_state()
check(p["last_error"] is None and "恢復" in (p["notice"] or ""), "解除後清掉紅字、提示可以繼續購物（不然看起來像還卡著）", (p["last_error"], p["notice"]))
try:
    b32b.on_hardware_barcode("4710018001234")     # 再掃一件正常商品（測試資料庫的豆漿）
    ok_scan = b32b.sm.get_session().state == "awaiting_weight_increase"
except Exception as exc:  # noqa: BLE001
    ok_scan = exc
check(ok_scan is True, "之後掃正常商品照常（以前每掃一次都丟例外 → 畫面沒反應）", ok_scan)
b32c = new_bridge()
to_shopping(b32c)
b32c.on_weight_sample(0.0)
b32c.on_weight_sample(250.0)
b32c.on_hardware_barcode("4710000000000")
b32c.sm.process_event(TimeoutTick(now=time.time() + 60))
check(b32c.sm.get_session().state == "weight_mismatch_error", "沒拿出來：照樣逾時進秤重異常、找店員（以前永遠不逾時）",
      b32c.sm.get_session().state)

print("\n[33] 前端看得到的 API 只有 JsApi 列出的方法（db、sm 不會被 pywebview 展開）")
from ui.bridge import JsApi  # noqa: E402
api_names = {n for n in dir(JsApi(new_bridge())) if not n.startswith("_")}
check("db" not in api_names and "sm" not in api_names and "on_hardware_barcode" not in api_names,
      "沒有資料庫、狀態機、硬體入口", sorted(api_names))
import re as _re  # noqa: E402
html_calls = set(_re.findall(r"(?:callApi|apiData)\(\s*['\"]([a-z_]+)['\"]",
                             (Path(__file__).resolve().parent.parent / "ui" / "templates" / "index.html").read_text("utf-8")))
check(html_calls <= api_names and "get_state" in api_names, "畫面呼叫的每一個方法都有", sorted(html_calls - api_names))

print("\n[34] 多條執行緒同時操作 Bridge：狀態機一次只處理一個事件")
import threading as _th2  # noqa: E402
b34 = new_bridge()
to_shopping(b34)
errors = []


def _hammer(fn, n):
    try:
        for i in range(n):
            fn(i)
    except Exception as exc:  # noqa: BLE001
        errors.append(repr(exc))


inside = {"n": 0, "max": 0}
_orig = b34.sm.process_event


def _counting(ev):
    inside["n"] += 1
    inside["max"] = max(inside["max"], inside["n"])
    try:
        return _orig(ev)
    finally:
        inside["n"] -= 1


b34.sm.process_event = _counting
ths = [_th2.Thread(target=_hammer, args=(lambda i: b34.on_weight_sample(320.0 * (i % 2)), 400)),
       _th2.Thread(target=_hammer, args=(lambda i: b34.on_hardware_barcode("4710018001234"), 100)),
       _th2.Thread(target=_hammer, args=(lambda i: b34.on_tick(), 200)),
       _th2.Thread(target=_hammer, args=(lambda i: b34.get_state(), 200))]
import logging as _lg  # noqa: E402
_lg.disable(_lg.WARNING)                        # 這段會產生上百筆預期中的警告，不印
for t in ths:
    t.start()
for t in ths:
    t.join(30)
_lg.disable(_lg.NOTSET)
check(not errors, "沒有例外", errors[:2])
check(inside["max"] == 1, "同一時間最多只有一個事件在狀態機裡", inside["max"])

print("\n[35] config.json 的 landmarks 整個傳給門口判定（新參數不會漏）")
from core.gate.detector import load_landmark_config  # noqa: E402
from core.gate.model import GateParams  # noqa: E402
raw = {"landmarks": {"gate_beacon_pair": {"inside_id": "I", "outside_id": "O"}, "gate_min_confirm_sec": 0.6,
                     "points": [{"beacon_id": "I", "rssi_offset_db": 1.5}, {"beacon_id": "O"}], "_comment": "x"}}
lc = load_landmark_config(raw)
gp = GateParams.from_landmark_config(lc)
check(gp.min_confirm_sec == 0.6 and gp.offsets == {"I": 1.5, "O": 0.0} and "_comment" not in lc,
      "確認時間 T_c 與偏移都讀得到", (gp.min_confirm_sec, gp.offsets))

print("\n[36] 購物清單：只有「加進清單之後」才放進車的會消掉（core/shopping/shopping_list.py）")
from core.shopping.shopping_list import ShoppingList  # noqa: E402
L = ShoppingList()
L.add("A", 2)
done = L.on_cart_change({}, {"A": 1})
check(L.get("A").remaining == 1 and done == [], "清單 A×2，放進 1 件 → 還差 1")
done = L.on_cart_change({"A": 1}, {"A": 3})
check(L.get("A").fulfilled == 2 and L.get("A").done and done == ["A"], "再放 2 件：補齊（多的不會超過想買的）", L.get("A"))
L.add("A", 1)
check(L.get("A").remaining == 1, "車裡已經有 3 件，之後再加 1 件進清單 → 新的需求，不會被抵掉", L.get("A"))
L.on_cart_change({"A": 3}, {"A": 2})
check(L.get("A").fulfilled == 2, "拿出 1 件（車裡還有 2 件 ≥ 已抵的 2 件）→ 已抵的不變", L.get("A"))
L.on_cart_change({"A": 2}, {"A": 1})
check(L.get("A").fulfilled == 1 and L.get("A").remaining == 2, "再拿出 1 件（車裡只剩 1 件）→ 清單恢復", L.get("A"))
L.set_wanted("A", 1)
check(L.get("A").done, "想買的改成 1 件 → 已抵的 1 件就夠了")
L.add("B", 1)
check([e.barcode for e in L.entries()] == ["B", "A"], "還差的排前面、放齊的排最後")
check(L.clear_done() == 1 and len(L) == 1, "清掉放齊的")
L.set_wanted("B", 0)
check(len(L) == 0, "件數改成 0 = 刪掉")

b36 = new_bridge()
b36.db.upsert_product(Product("MILK", "鮮奶", 90.0, 950.0, 50.0, shelf="L2"))
b36.db.upsert_product(Product("TEA", "綠茶", 20.0, 600.0, 30.0, shelf="R2", tags=["咖啡因"]))
to_shopping(b36)
b36.on_weight_sample(0.0)
b36.on_hardware_barcode("MILK")
b36.on_weight_sample(950.0)                          # 先放進車 1 瓶鮮奶
p = b36.list_add("MILK")                             # 之後才加進清單
it = p["shopping_list"]["items"][0]
check(it["wanted"] == 1 and it["fulfilled"] == 0 and it["remaining"] == 1 and it["cart_qty"] == 1,
      "Bridge：車裡本來就有的不會抵掉剛加進清單的", it)
check(p["notice"] and "已加入清單" in p["notice"], "加入清單有提示", p["notice"])
b36.on_hardware_barcode("MILK")
b36.on_weight_sample(1900.0)                         # 加進清單之後再放 1 瓶
p = b36.get_state()
it = p["shopping_list"]["items"][0]
check(it["done"] and it["fulfilled"] == 1 and p["shopping_list"]["remaining_qty"] == 0, "Bridge：之後放進車的才消掉", it)
check(p["notice"] and "全部放進購物車" in p["notice"], "清單那項放齊有提示", p["notice"])
b36.on_weight_sample(950.0)
b36.on_hardware_barcode("MILK")                      # 拿出 1 瓶（車裡還有 1 瓶）
b36.on_weight_sample(950.0)
it = b36.get_state()["shopping_list"]["items"][0]
check(it["done"] and it["cart_qty"] == 1, "拿出 1 瓶但車裡還有 1 瓶：清單那項還是放齊", it)
b36.on_weight_sample(0.0)
b36.on_hardware_barcode("MILK")                      # 再拿出 1 瓶（車空了）
b36.on_weight_sample(0.0)
it = b36.get_state()["shopping_list"]["items"][0]
check(not it["done"] and it["remaining"] == 1 and it["cart_qty"] == 0, "車空了：清單那項恢復成還差 1 瓶", it)
p = b36.list_add("TEA", 3)
p = b36.list_set_qty("TEA", 2)
sl = p["shopping_list"]
check([i["barcode"] for i in sl["items"]] == ["MILK", "TEA"] and sl["remaining_qty"] == 3
      and abs(sl["remaining_cost"] - (90 + 2 * 20)) < 1e-6, "清單：件數、還差幾件、還要多少錢", sl)
check(sl["items"][1]["spot"] == [1.47, 3.98] and sl["items"][1]["can_nav"], "清單項目帶停車點（地圖上畫白點）", sl["items"][1])
check(b36.list_add("NOPE")["last_error"], "查無商品不能加進清單")
check(b36.list_set_qty("NOPE", 2)["last_error"], "不在清單上的不能改件數")
r = b36.search_products("綠")
check([x["barcode"] for x in r["results"]] == ["TEA"] and r["results"][0]["in_list"] == 2, "搜尋：名稱關鍵字、帶清單還差幾件", r)
check([x["barcode"] for x in b36.search_products("咖啡因")["results"]] == ["TEA"], "搜尋：成分標籤也搜得到")
check([x["barcode"] for x in b36.search_products("綠茶 咖啡因")["results"]] == ["TEA"], "搜尋：多個關鍵字要全部符合")
check(b36.search_products("綠茶 牛奶")["results"] == [], "搜尋：有一個關鍵字對不上就不列")
check([x["barcode"] for x in b36.search_products("", "L")["results"]] == ["MILK"], "搜尋：只看左架")
check([x["id"] for x in r["scopes"]] == ["", "L", "R", "WL", "WB", "WR", "sale"], "搜尋範圍：全部／左架／右架／左牆／後牆／右牆／特價", r["scopes"])
check("4710018001234" in [x["barcode"] for x in b36.search_products("4710018")["results"]], "搜尋：條碼也搜得到")
d = b36.product_detail("TEA")
check(d["list"] == {"wanted": 2, "fulfilled": 0, "remaining": 2} and d["tags"] == ["咖啡因"] and d["weight_g"] == 600,
      "商品詳情：清單件數、標籤、重量", d)
check("error" in b36.product_detail("NOPE"), "查無商品的詳情回錯誤")
p = b36.set_nav_target("TEA")
check(p["nav"]["name"] == "綠茶" and p["nav"]["route"] and p["nav"]["instruction"], "導航中：payload.nav 帶名稱、路線、說明", p["nav"])
p = b36.list_remove("TEA")
check(p["nav"] is None and [i["barcode"] for i in p["shopping_list"]["items"]] == ["MILK"], "從清單刪掉正在導航的商品：導航跟著結束")
b36.force_logout()
check(b36.get_state()["shopping_list"]["items"] == [], "登出：清單清空")

# ======================================================================
print("\n" + "=" * 60)
if FAILURES:
    print(f"{len(FAILURES)} 項失敗：")
    for f in FAILURES:
        print("  -", f)
    sys.exit(1)
print("全部通過")
