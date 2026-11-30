"""
core/shopping/weight.py

HX711 原始讀數 → 公克：
    w = (r − a) / b
r 原始 ADC 讀數（count）、a = weight.hx711_offset（空秤讀數）、b = weight.hx711_scale（count/g）。
a、b 由 tools/calibrate_weight.py 多點擬合寫回 config.json。

商品的容許誤差（建檔時自動給的，tools/product_admin.py）：
    Δ = max(ρ·w, Δ_min)
w 商品標準重量（g）、ρ = weight.auto_tolerance_ratio、Δ_min = weight.min_tolerance_g。
比例照顧重的商品（包裝本身的落差），下限照顧輕的商品（秤的雜訊與非線性跟重量無關，輕商品光用比例會太緊）。
"""

from __future__ import annotations

AUTO_TOLERANCE_RATIO = 0.10      # config.json 沒寫時的預設
MIN_TOLERANCE_G = 0.0


def raw_to_grams(raw_mean: float, offset: float, scale: float) -> float:
    """把 HX711 原始 ADC 讀數（或多筆讀數的平均值）換算成公克。

    scale 是「每公克對應多少 ADC count 差值」，等於 0 代表還沒校正過
    （config.json 的 weight.hx711_scale 預設佔位值就是 1.0，不會觸發這個錯
    誤，但如果有人手動改成 0 或校正流程算出 0，這裡要擋下來避免除以 0）。
    """
    if scale == 0:
        raise ValueError("scale 不能是 0（config.json 的 weight.hx711_scale 還沒校正過嗎？）")
    return (raw_mean - offset) / scale


def auto_tolerance_g(weight_g: float, weight_cfg: dict | None = None) -> float:
    """建檔時自動給的容許誤差 Δ = max(ρ·w, Δ_min)（g，取到小數 1 位）。"""
    cfg = weight_cfg or {}
    ratio = float(cfg.get("auto_tolerance_ratio", AUTO_TOLERANCE_RATIO))
    floor = float(cfg.get("min_tolerance_g", MIN_TOLERANCE_G))
    return round(max(abs(weight_g) * ratio, floor), 1)
