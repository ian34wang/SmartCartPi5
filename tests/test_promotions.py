"""core/shopping/promotions.py（優惠規則引擎）的測試——純邏輯，不需要硬體。

跑法（在專案根目錄）：
    python3 tests/test_promotions.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.shopping.promotions import Promotion, describe, evaluate, validate  # noqa: E402

FAILURES = []


def check(cond, label, extra=""):
    if cond:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}  {extra}")
        FAILURES.append(label)


P = {"A": 60.0, "B": 70.0, "C": 90.0, "D": 500.0}
T300 = Promotion("threshold", "滿300折30", {"min_total": 300, "off": 30}, id=1)
T1000 = Promotion("threshold", "滿1000折100", {"min_total": 1000, "off": 100}, id=2)
AB = Promotion("bundle", "A+B", {"items": ["A", "B"], "price": 100}, id=3)
C2 = Promotion("multibuy", "C 2件150", {"barcode": "C", "qty": 2, "price": 150}, id=4)
AC = Promotion("bundle", "A+C", {"items": ["A", "C"], "price": 110}, id=5)

print("[1] 基本：組合、多件、滿額依序套用")
r = evaluate({"A": 1, "B": 1, "C": 2, "D": 1}, P, [T300, T1000, AB, C2], now=0)
# S = 60+70+180+500 = 810；A+B 省 30、C×2 省 30 → 750；滿 300 折 30 → 720
check(r.subtotal == 810 and r.discount == 90 and r.total == 720, "小計 810 − 組合 30 − 多件 30 − 滿額 30 = 720", (r.subtotal, r.discount))
check([a.promo.id for a in r.applied] == [3, 4, 1], "套用順序：組合／多件（省多的先）→ 滿額", [a.promo.title for a in r.applied])
check([n.promo.id for n in r.near] == [2] and r.near[0].gap == 250 and r.near[0].saved == 70,
      "差一點：滿 1000 還差 250，比已套用的滿 300 多省 70", [(n.promo.title, n.gap, n.saved) for n in r.near])

print("[2] 同一件商品只能被一個組合用掉：省多的先")
r = evaluate({"A": 1, "B": 1, "C": 1}, P, [AB, AC], now=0)
# A+B 省 30，A+C 省 40 → 用 A+C；B 剩下，A+B 變成「差一點」（還差 A）
check([a.promo.id for a in r.applied] == [5] and r.discount == 40, "A 只用在省比較多的 A+C", [a.promo.title for a in r.applied])
check([(n.promo.id, n.missing) for n in r.near] == [(3, {"A": 1})], "A+B 變成差一點：還差 A", [(n.promo.title, n.missing) for n in r.near])

print("[3] 多件可以套好幾次；組合價不比原本便宜就不套")
r = evaluate({"C": 5}, P, [C2], now=0)
check(r.applied[0].times == 2 and r.discount == 60, "C×5：多件套 2 次（省 60），剩 1 件", (r.applied[0].times, r.discount))
check(r.near and r.near[0].missing == {"C": 1}, "剩 1 件：差一點（再 1 件）", r.near)
r = evaluate({"A": 1, "B": 1}, {"A": 40.0, "B": 50.0}, [AB], now=0)
check(not r.applied and not r.near, "A、B 都特價到 40+50 < 組合價 100：不套也不推（組合價取代特價，不疊加）")

print("[4] 期間、停用；滿額只取一個、折扣不超過金額")
old = Promotion("threshold", "過期", {"min_total": 10, "off": 5}, start_at=0, end_at=100)
off = Promotion("threshold", "停用", {"min_total": 10, "off": 8}, active=False)
r = evaluate({"A": 1}, P, [old, off, T300], now=1000)
check(not r.applied and r.near[0].promo.id == 1, "過期、停用的不算", [a.promo.title for a in r.applied])
r = evaluate({"D": 3}, P, [T300, T1000], now=0)
check([a.promo.id for a in r.applied] == [2] and r.total == 1400 and not r.near, "1500 同時達到兩個門檻：只取折最多的滿 1000 折 100")

print("[5] 購物清單（planned）")
r = evaluate({"A": 1}, P, [AB, T300], now=0, planned={"B": 1, "D": 1})
by = {n.promo.id: n for n in r.near}
check(by[3].planned and by[3].missing == {"B": 1}, "組合缺的 B 在清單上：標 planned")
check(by[1].planned and by[1].gap == 240, "滿 300 差 240，清單上的 D（500）拿了就夠：標 planned")
r = evaluate({}, P, [AB], now=0, planned={"A": 1})
check(r.near and r.near[0].missing == {"A": 1, "B": 1}, "車裡沒有、清單上有 A：組合還是算差一點（缺 A、B）")
r = evaluate({}, P, [AB, C2], now=0)
check(not r.near, "車裡、清單上都沒有：不算差一點")

print("[6] 參數檢查與說明")
for bad, why in ((Promotion("threshold", "x", {"min_total": 100, "off": 100}), "折抵不能 ≥ 門檻"),
                 (Promotion("bundle", "x", {"items": ["A"], "price": 10}), "組合至少 2 件"),
                 (Promotion("multibuy", "x", {"barcode": "A", "qty": 1, "price": 10}), "多件至少 2 件"),
                 (Promotion("coupon", "x", {}), "不認識的種類"),
                 (Promotion("threshold", "x", {"min_total": 100}), "缺參數")):
    try:
        validate(bad)
        check(False, why)
    except ValueError:
        check(True, f"擋下：{why}")
names = {"A": "鮮奶", "B": "穀片", "C": "水"}
check(describe(Promotion("bundle", "x", {"items": ["A", "B", "B"], "price": 99}), names) == "鮮奶、穀片×2 一起買 $99"
      and describe(C2, names) == "水 2 件 $150" and describe(T300, names) == "單筆滿 $300 折 $30", "規則說明文字")

print("\n" + ("全部通過" if not FAILURES else f"{len(FAILURES)} 項失敗"))
sys.exit(1 if FAILURES else 0)
