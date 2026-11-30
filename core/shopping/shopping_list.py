"""購物清單：顧客打算買什麼、各幾件（像電商平台的購物車），跟實體購物車裡的商品對帳。

三層商品：
    全庫（資料庫 products）──搜尋、加入──▶ 購物清單（這個模組）──刷條碼放進車──▶ 購物車（core/shopping/cart.py）

對帳規則（有先後順序）：
    清單上的一項只會被「加進清單之後」才放進購物車的商品消掉。先放進購物車、之後才加進清單的，
    清單那一項是新的需求，不會因為車裡本來就有而被消掉。

做法是看購物車的「變化」，不看購物車的「內容」。每一項記

    w = wanted       想買幾件（顧客在清單上設的數量）
    f = fulfilled    其中已經放進購物車的件數，0 ≤ f ≤ w
    r = w − f        還差幾件（畫面顯示的數量）

購物車裡條碼 b 的件數從 q 變成 q'（Δ = q' − q）時：

    Δ > 0（放進去）：f ← min(w, f + Δ)          加進清單之後才放進車的，才會走到這裡
    Δ < 0（拿出來）：f ← min(f, q')             車裡剩的件數不夠抵了，清單那項恢復

加進清單的當下不看購物車，所以車裡原本就有的不會抵掉新的需求。拿出來時先扣「本來就在車裡的」
（f 只在 q' < f 時才減少），因為顧客把東西拿出來，車裡還有的那幾件照樣算數。

純邏輯，沒有 I/O；ui/bridge.py 每次狀態有變就把購物車件數丟進 on_cart_change()。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping


@dataclass
class ListEntry:
    barcode: str
    wanted: int
    fulfilled: int = 0
    added_at: float = 0.0

    @property
    def remaining(self) -> int:
        return max(0, self.wanted - self.fulfilled)

    @property
    def done(self) -> bool:
        return self.remaining == 0


class ShoppingList:
    MAX_QTY = 99

    def __init__(self) -> None:
        self._entries: Dict[str, ListEntry] = {}      # 插入順序 = 加進清單的順序

    # ------------------------------------------------------------------
    def add(self, barcode: str, qty: int = 1, now: float = 0.0) -> ListEntry:
        """加進清單 qty 件。已經在清單上就把想買的件數加上去（已放進車的件數不變 → 還差的變多）。"""
        if qty < 1:
            raise ValueError(f"加進清單的件數要 ≥ 1：{qty}")
        e = self._entries.get(barcode)
        if e is None:
            e = self._entries[barcode] = ListEntry(barcode, 0, 0, now)
        e.wanted = min(self.MAX_QTY, e.wanted + qty)
        return e

    def set_wanted(self, barcode: str, wanted: int) -> None:
        """把想買的件數改成 wanted；0 = 從清單刪掉。改得比已放進車的還少，已放進車的件數跟著降。"""
        e = self._entries.get(barcode)
        if e is None:
            raise KeyError(barcode)
        if wanted <= 0:
            del self._entries[barcode]
            return
        e.wanted = min(self.MAX_QTY, wanted)
        e.fulfilled = min(e.fulfilled, e.wanted)

    def remove(self, barcode: str) -> None:
        self._entries.pop(barcode, None)

    def clear_done(self) -> int:
        done = [b for b, e in self._entries.items() if e.done]
        for b in done:
            del self._entries[b]
        return len(done)

    def clear(self) -> None:
        self._entries.clear()

    # ------------------------------------------------------------------
    def on_cart_change(self, before: Mapping[str, int], after: Mapping[str, int]) -> List[str]:
        """購物車件數從 before 變成 after（條碼 → 件數，沒有的就是 0）。回傳這次被補齊的條碼。"""
        completed = []
        for barcode, e in self._entries.items():
            q0, q1 = int(before.get(barcode, 0)), int(after.get(barcode, 0))
            if q1 > q0:
                was_done = e.done
                e.fulfilled = min(e.wanted, e.fulfilled + (q1 - q0))
                if e.done and not was_done:
                    completed.append(barcode)
            elif q1 < q0:
                e.fulfilled = min(e.fulfilled, q1)
        return completed

    # ------------------------------------------------------------------
    def get(self, barcode: str):
        return self._entries.get(barcode)

    def entries(self) -> List[ListEntry]:
        """還差的在前（照加進清單的順序），已補齊的排最後。"""
        items = list(self._entries.values())
        return [e for e in items if not e.done] + [e for e in items if e.done]

    def __len__(self) -> int:
        return len(self._entries)
