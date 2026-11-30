"""優惠規則引擎：滿額折扣、組合優惠、單品多件（單品打折照舊是商品的 discount_pct，不在這裡）。

純邏輯，沒有 I/O；資料表 promotions 的讀寫在 database/db_manager.py，畫面組裝在 ui/bridge.py。

種類（Promotion.kind）與參數（Promotion.params）：

    ad          活動廣告，不影響價格           {"items": [條碼, ...]}（相關商品，可空）
    threshold   滿額折扣：小計 ≥ T 折 D 元     {"min_total": T, "off": D}
    bundle      組合優惠：整組都有算 P_b 元    {"items": [條碼, ...], "price": P_b}（同一條碼可重複 = 要幾件）
    multibuy    單品多件：同品項 n 件算 P_n 元 {"barcode": 條碼, "qty": n, "price": P_n}

算法（evaluate）。記號：購物車第 i 項單價 p_i（已套用單品打折）、件數 q_i，小計 S = Σ p_i q_i。

  1. 組合與多件：每套用一次省 s = Σ（組內各件 p_i）− P （多件是 s = n·p − P_n），s ≤ 0 的不套用。
     從「一次省最多」的開始套，套一次就把用掉的件數扣掉，再重算，直到沒有能套的。
     同一件商品只會被一個組合或多件優惠用掉；組合價取代單品打折（s 以打折後單價計，所以不會疊加）。
  2. 滿額：S' = S − Σ s。所有門檻 T ≤ S' 的滿額優惠裡，只取折最多的那一個（折扣不超過 S'）。
  3. 應付 = S' − D。

「差一點就能用」（near）用同一套算出來：
    滿額   還差 T − S' 元
    組合   還缺哪些商品（購物車裡沒被別的優惠用掉的件數也算進去）
    多件   還差幾件
  依 效益 = 省下的錢 ÷ 還要多花的錢 由大到小排。購物清單上已打算買的（planned）會標出來。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional

KINDS = ("ad", "threshold", "bundle", "multibuy")
KIND_NAMES = {"ad": "活動", "threshold": "滿額折扣", "bundle": "組合優惠", "multibuy": "單品多件"}


@dataclass
class Promotion:
    kind: str
    title: str
    params: dict = field(default_factory=dict)
    body: str = ""
    tag: str = ""
    start_at: Optional[float] = None
    end_at: Optional[float] = None
    active: bool = True
    id: Optional[int] = None

    def is_live(self, now: float) -> bool:
        return (self.active and (self.start_at is None or now >= self.start_at)
                and (self.end_at is None or now <= self.end_at))

    def items(self) -> List[str]:
        """這個優惠牽涉的商品條碼（不重複，照原順序）。"""
        if self.kind == "multibuy":
            return [self.params["barcode"]]
        return list(dict.fromkeys(self.params.get("items", [])))


def validate(p: Promotion) -> None:
    """參數不對就丟 ValueError（product_admin 新增時、資料庫讀出來時都檢查）。"""
    if p.kind not in KINDS:
        raise ValueError(f"優惠種類要是 {'/'.join(KINDS)}：{p.kind!r}")
    if not p.title.strip():
        raise ValueError("優惠標題不能空白")
    q = p.params
    try:
        if p.kind == "threshold":
            if not (float(q["min_total"]) > 0 and 0 < float(q["off"]) < float(q["min_total"])):
                raise ValueError("滿額折扣要 0 < 折抵 off < 門檻 min_total")
        elif p.kind == "bundle":
            if len(q["items"]) < 2 or not float(q["price"]) > 0:
                raise ValueError("組合優惠至少 2 件商品，組合價 price > 0")
        elif p.kind == "multibuy":
            if not q["barcode"] or int(q["qty"]) < 2 or not float(q["price"]) > 0:
                raise ValueError("單品多件要有條碼、件數 qty ≥ 2、價格 price > 0")
        elif p.kind == "ad" and not isinstance(q.get("items", []), list):
            raise ValueError("活動的 items 要是條碼清單")
    except (KeyError, TypeError) as exc:
        raise ValueError(f"「{p.title}」參數不完整：{exc}") from None
    if p.start_at is not None and p.end_at is not None and p.end_at < p.start_at:
        raise ValueError(f"「{p.title}」結束時間早於開始時間")


@dataclass
class Applied:
    promo: Promotion
    saved: float
    times: int = 1


@dataclass
class Near:
    promo: Promotion
    saved: float              # 達成後可省
    extra_cost: float         # 還要多花多少（滿額 = 差額；組合／多件 = 缺的商品價格合計）
    progress: float           # 0～1
    missing: Dict[str, int] = field(default_factory=dict)   # 組合／多件：還缺的 條碼 → 件數
    gap: float = 0.0          # 滿額：還差多少元
    planned: bool = False     # 缺的都在購物清單上（或清單拿齊就達門檻）

    @property
    def value(self) -> float:
        return self.saved / self.extra_cost if self.extra_cost > 0 else float("inf")


@dataclass
class Result:
    subtotal: float           # S
    applied: List[Applied]
    discount: float           # Σ s + 滿額 D
    near: List[Near]

    @property
    def total(self) -> float:
        return round(self.subtotal - self.discount, 2)


def _need(p: Promotion) -> Counter:
    if p.kind == "bundle":
        return Counter(p.params["items"])
    return Counter({p.params["barcode"]: int(p.params["qty"])})


def _unit_saving(p: Promotion, need: Counter, prices: Mapping[str, float]) -> float:
    if any(bc not in prices for bc in need):
        return 0.0
    return round(sum(prices[bc] * n for bc, n in need.items()) - float(p.params["price"]), 2)


def evaluate(cart: Mapping[str, int], prices: Mapping[str, float], promos: List[Promotion],
             now: float, planned: Optional[Mapping[str, int]] = None) -> Result:
    """cart：條碼 → 件數；prices：條碼 → 單價（已套用單品打折，要包含 near 會提到的商品）；
    planned：購物清單上還差的 條碼 → 件數。"""
    planned = planned or {}
    live = [p for p in promos if p.is_live(now)]
    subtotal = round(sum(prices[bc] * q for bc, q in cart.items() if q > 0), 2)
    avail = Counter({bc: q for bc, q in cart.items() if q > 0})

    # 1) 組合與多件：貪婪，一次省最多的先套
    combos = [(p, _need(p)) for p in live if p.kind in ("bundle", "multibuy")]
    applied: Dict[int, Applied] = {}
    while True:
        best = None
        for idx, (p, need) in enumerate(combos):
            if all(avail[bc] >= n for bc, n in need.items()):
                s = _unit_saving(p, need, prices)
                if s > 0 and (best is None or s > best[0]):
                    best = (s, idx)
        if best is None:
            break
        s, idx = best
        p, need = combos[idx]
        avail.subtract(need)
        if idx in applied:
            applied[idx].saved = round(applied[idx].saved + s, 2)
            applied[idx].times += 1
        else:
            applied[idx] = Applied(p, s)
    combo_saved = round(sum(a.saved for a in applied.values()), 2)
    after = round(subtotal - combo_saved, 2)

    # 2) 滿額：取符合門檻裡折最多的
    out = list(applied.values())
    thresholds = [p for p in live if p.kind == "threshold"]
    met = [p for p in thresholds if after >= float(p.params["min_total"])]
    off = 0.0
    if met:
        best_t = max(met, key=lambda p: float(p.params["off"]))
        off = min(float(best_t.params["off"]), after)
        out.append(Applied(best_t, off))

    # 差一點
    near: List[Near] = []
    planned_cost = sum(prices.get(bc, 0.0) * n for bc, n in planned.items())
    for p in thresholds:
        T, D = float(p.params["min_total"]), float(p.params["off"])
        if after >= T or D <= off:
            continue                                 # 已達成，或不比已套用的滿額划算
        gap = round(T - after, 2)
        near.append(Near(p, saved=round(D - off, 2), extra_cost=gap, progress=max(0.0, after / T), gap=gap,
                         planned=planned_cost >= gap > 0))
    for idx, (p, need) in enumerate(combos):
        have = sum(min(avail[bc], n) for bc, n in need.items())    # 扣掉已套用用掉的，剩下的件數
        if have == 0 and (idx in applied or not any(bc in planned for bc in need)):
            continue                                 # 一件都沒剩、清單上也沒有：不算「差一點」（已套用的可以再套一次才算）
        missing = {bc: n - min(avail[bc], n) for bc, n in need.items() if avail[bc] < n}
        if any(bc not in prices for bc in missing):
            continue
        s = _unit_saving(p, need, prices)
        if s <= 0:
            continue
        extra = round(sum(prices[bc] * n for bc, n in missing.items()), 2)
        near.append(Near(p, saved=s, extra_cost=extra, progress=have / sum(need.values()), missing=missing,
                         planned=all(planned.get(bc, 0) >= n for bc, n in missing.items())))
    near.sort(key=lambda n: (-n.value, -n.saved))
    return Result(subtotal=subtotal, applied=out, discount=round(combo_saved + off, 2), near=near)


def describe(p: Promotion, names: Mapping[str, str]) -> str:
    """一句話說明規則（促銷活動頁、AI 用）。names：條碼 → 商品名稱。"""
    q = p.params
    if p.kind == "threshold":
        return f"單筆滿 ${float(q['min_total']):g} 折 ${float(q['off']):g}"
    if p.kind == "bundle":
        cnt = Counter(q["items"])
        parts = [names.get(bc, bc) + (f"×{n}" if n > 1 else "") for bc, n in cnt.items()]
        return "、".join(parts) + f" 一起買 ${float(q['price']):g}"
    if p.kind == "multibuy":
        return f"{names.get(q['barcode'], q['barcode'])} {int(q['qty'])} 件 ${float(q['price']):g}"
    return p.body
