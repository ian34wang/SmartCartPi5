"""
tools/product_admin.py

資料庫後台（終端機）：商品、會員、店員、協助請求、交易紀錄。共用 database/db_manager.py。
沒建檔的條碼刷了就是「查無此商品」，展示要用的商品都要先在這裡建好。

條碼欄位：USB 掃描器本身就是鍵盤輸入，游標停在條碼提示上直接刷就會填進去並送出。

標準重量：add／edit 會請你把商品放上推車的秤、按 Enter 現場量（同一顆 HX711、同一份 config.json
校正值），量到的公克數當 standard_weight_g；容許誤差預設取 max(重量 × weight.auto_tolerance_ratio, weight.min_tolerance_g)。秤連不上就報錯結束，沒有手動
輸入的退路：手打的數字跟這台秤量出來的差多少沒人知道，用它建檔，購物時的比對就注定會偏。
不需要重量的指令（list、delete、import、export、meta、member-*、staff-*…）沒接秤照樣能用。

用法：
    python3 -m tools.product_admin                        # 互動選單（不熟指令的話用這個）
    python3 -m tools.product_admin list                    # 列出所有商品
    python3 -m tools.product_admin add                     # 互動輸入新增一筆（條碼可直接用掃描器刷）
    python3 -m tools.product_admin add --barcode 471... --name "..." --price 39
        # 命令列參數模式：條碼/名稱/單價用參數給，重量一樣要現場量（沒有 --weight）
    python3 -m tools.product_admin edit 4710018001234       # 互動修改一筆（Enter 保留原值）
    python3 -m tools.product_admin delete 4710018001234
    python3 -m tools.product_admin import products.csv       # 從 CSV 批次匯入/更新
    python3 -m tools.product_admin export products_backup.csv
    python3 -m tools.product_admin meta 4710018001234       # 成分標籤、貨架位置、折扣、搭配（不用秤）
    python3 -m tools.product_admin staff-list               # 店員工作證
    python3 -m tools.product_admin staff-add                # 新增／修改店員（工作證可直接刷）
    python3 -m tools.product_admin staff-delete STAFF-0002
    python3 -m tools.product_admin assist-list               # 待處理的協助請求（--all 含已處理）
    python3 -m tools.product_admin assist-resolve 3 --by STAFF-0001   # 手動標成已處理（all = 全部）
    python3 -m tools.product_admin tx-list                   # 最近的交易紀錄（--member 篩選、--limit 筆數）
    python3 -m tools.product_admin promo-list                # 優惠活動（滿額、組合、多件、活動廣告）
    python3 -m tools.product_admin promo-add --kind threshold --title "滿 500 折 50" --min-total 500 --off 50
    python3 -m tools.product_admin promo-add --kind bundle --title "早餐組合" --items "471...;471..." --price 99
    python3 -m tools.product_admin promo-add --kind multibuy --title "水 2 瓶 $80" --barcode 471... --qty 2 --price 80
    python3 -m tools.product_admin promo-add --kind ad --title "週末飲料節" --body "..." --tag 限時 \
        --start 2026-12-05 --end 2026-12-07 --items "471...;471..."
    python3 -m tools.product_admin promo-import promos.csv   # CSV 批次新增（欄位見下）
    python3 -m tools.product_admin promo-off 3               # 停用（promo-on 恢復，promo-delete 刪除）

    全部指令都可以加 --db /path/to/inventory.db 指定資料庫路徑（預設跟
    database/db_manager.py 一樣，是 database/inventory.db）；`add`/`edit`
    另外可以加 --port/--baud 指定秤重感測器的 UART 連接埠（預設讀
    config.json 的 serial 設定，跟購物車正式運作時同一份）。

優惠 CSV（promo-import）欄位：kind,title,body,tag,start,end,min_total,off,items,barcode,qty,price
    kind 是 threshold／bundle／multibuy／ad；start、end 寫 2026-12-05（結束日整天有效，空白 = 不限）；
    items 用分號隔開（組合裡同一條碼寫兩次 = 要兩件）；用不到的欄位留空。規則見 core/shopping/promotions.py。

CSV 格式（匯入/匯出都用這個欄位順序，第一行是標題列）：
    barcode,name,unit_price,standard_weight_g,weight_tolerance_g,tags,shelf,discount_pct,pairs_with

    後四欄可以沒有（舊格式的 CSV 照樣能匯入，已經設好的標籤等不會被清掉）：
    - tags：成分標籤，用分號隔開，例如「花生;大豆」（可用的標籤見 core/shopping/health_passport.TAG_OPTIONS）
    - shelf：貨架位置，貨架代號 + 位置編號，例如 L3 = 左架左側靠門那段。預設平面圖（core/store/layout.py，
      可用 config.json 的 store 區塊改）：L 左架、R 右架；1 左側後段、2 右側後段、3 左側前段、4 右側前段
      （「前」靠門、「後」靠後牆）→ L1~L4、R1~R4
    - discount_pct：折扣百分比，50 = 5 折，0 或空白 = 沒有
    - pairs_with：搭配推薦的條碼，用分號隔開

    - barcode：商品條碼（文字，保留前導 0）
    - unit_price：單價（元）
    - standard_weight_g：這個商品的標準重量（公克）——秤重比對就是拿實際
      量到的重量變化去跟這個值比對，量錯的話「明明拿對商品」也會被判定成
      秤重異常，所以這欄要盡量量準（互動輸入時建議直接放上秤現場量，不要
      手動打字猜）
    - weight_tolerance_g：容許誤差（公克）——同一項商品不同顆/包裝本身的
      重量落差、秤本身的雜訊，都要算在這裡面，太小的話正常操作也會一直誤
      報異常，太大的話會抓不到真的偷竊/放錯商品。CSV 匯入沒有自動容差
      這件事——這欄位是必填的，要自動算的話用互動輸入（`add`/`edit`）
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config  # noqa: E402
from core.store import layout as store_layout  # noqa: E402
from core.shopping.health_passport import TAG_OPTIONS  # noqa: E402
from core.shopping.weight import auto_tolerance_g  # noqa: E402
from core.shopping.promotions import KIND_NAMES, Promotion, describe as describe_promo, validate as validate_promo  # noqa: E402
from database.db_manager import DBManager, Member, Product, Staff  # noqa: E402

logger = logging.getLogger(__name__)

_CSV_FIELDS = ["barcode", "name", "unit_price", "standard_weight_g", "weight_tolerance_g"]
_CSV_META_FIELDS = ["tags", "shelf", "discount_pct", "pairs_with"]
# 自動容差 = max(重量 × weight.auto_tolerance_ratio, weight.min_tolerance_g)，見 core/shopping/weight.py


class WeightGaugeUnavailable(RuntimeError):
    """秤重感測器連不上／量不到讀數。`add`/`edit` 會直接讓這個例外浮上來，
    不會退回手動輸入公克數（理由見 WeightGauge 的說明）。"""


# ----------------------------------------------------------------------
# 純邏輯部分（不碰輸入輸出，方便之後如果要補單元測試）
# ----------------------------------------------------------------------
def parse_product_row(row: dict) -> Product:
    """把一行 dict（不管是來自 CSV 還是互動輸入湊出來的）轉成 Product，數值
    欄位轉型失敗或缺欄位時丟 ValueError，訊息裡帶著是哪一筆、哪個欄位有問題
    （匯入大檔案時，只知道『第幾行壞掉』但不知道『壞在哪個欄位』很難排查）。
    """
    barcode = str(row.get("barcode", "")).strip()
    name = str(row.get("name", "")).strip()
    if not barcode:
        raise ValueError("barcode 不能是空的")
    if not name:
        raise ValueError(f"條碼 {barcode}：name 不能是空的")
    try:
        unit_price = float(row["unit_price"])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"條碼 {barcode}：unit_price 看不懂（{row.get('unit_price')!r}），要填數字")
    try:
        standard_weight_g = float(row["standard_weight_g"])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"條碼 {barcode}：standard_weight_g 看不懂（{row.get('standard_weight_g')!r}），要填數字")
    try:
        weight_tolerance_g = float(row["weight_tolerance_g"])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"條碼 {barcode}：weight_tolerance_g 看不懂（{row.get('weight_tolerance_g')!r}），要填數字")
    if unit_price < 0:
        raise ValueError(f"條碼 {barcode}：unit_price 不能是負數")
    if standard_weight_g <= 0:
        raise ValueError(f"條碼 {barcode}：standard_weight_g 必須大於 0（這是拿來做秤重比對的基準）")
    if weight_tolerance_g < 0:
        raise ValueError(f"條碼 {barcode}：weight_tolerance_g 不能是負數")
    return Product(
        barcode=barcode,
        name=name,
        unit_price=unit_price,
        standard_weight_g=standard_weight_g,
        weight_tolerance_g=weight_tolerance_g,
    )


def _split(v) -> list:
    return [x.strip() for x in str(v or "").replace("；", ";").split(";") if x.strip()]


def load_store_layout() -> dict:
    """店面平面圖：預設值套上 config.json 的 store 區塊（跟購物車 app 同一份）。"""
    try:
        return store_layout.load(config.load().get("store"))
    except FileNotFoundError:
        return store_layout.load()


def _shelf_help(lay: dict) -> str:
    shared = [s for s in lay["shelves"] if not s.get("slots")]
    parts = []
    if shared:
        parts.append("、".join(f"{s['id']} {s['name']}" for s in shared) + "：" +
                     "、".join(f"{k} {v['name']}" for k, v in lay["slots"].items()))
    for s in lay["shelves"]:
        if s.get("slots"):
            parts.append(f"{s['id']} {s['name']}：" + "、".join(f"{k} {v['name']}" for k, v in s["slots"].items()))
    return f"貨架代號 + 位置編號（{'；'.join(parts)}），例如 {store_layout.codes(lay)[0]}"


def parse_meta(row: dict, barcode: str, existing: Optional[Product], lay: Optional[dict] = None) -> dict:
    """標籤、貨架、折扣、搭配。row 裡沒有的欄位沿用 existing（沒有就是空的）。錯了丟 ValueError。"""
    out = {
        "tags": list(existing.tags) if existing else [],
        "shelf": existing.shelf if existing else "",
        "discount_pct": existing.discount_pct if existing else 0.0,
        "pairs_with": list(existing.pairs_with) if existing else [],
    }
    if row.get("tags") not in (None,):
        tags = _split(row["tags"])
        bad = [t for t in tags if t not in TAG_OPTIONS]
        if bad:
            raise ValueError(f"條碼 {barcode}：不認得的標籤 {bad}（可用：{'、'.join(TAG_OPTIONS)}）")
        out["tags"] = tags
    if row.get("shelf") not in (None,):
        lay = lay or load_store_layout()
        shelf = store_layout.normalize(str(row["shelf"]))
        if shelf and not store_layout.is_valid(lay, shelf):
            raise ValueError(f"條碼 {barcode}：貨架位置 {shelf!r} 不在平面圖上，要填{_shelf_help(lay)}")
        out["shelf"] = shelf
    if row.get("discount_pct") not in (None,):
        raw = str(row["discount_pct"]).strip()
        try:
            pct = float(raw) if raw else 0.0
        except ValueError:
            raise ValueError(f"條碼 {barcode}：discount_pct 看不懂（{raw!r}），要填 0~100")
        if not 0 <= pct < 100:
            raise ValueError(f"條碼 {barcode}：discount_pct 要在 0~100 之間（50 = 5 折）")
        out["discount_pct"] = pct
    if row.get("pairs_with") not in (None,):
        out["pairs_with"] = [b for b in _split(row["pairs_with"]) if b != barcode]
    return out


def with_meta(product: Product, meta: dict) -> Product:
    return Product(product.barcode, product.name, product.unit_price, product.standard_weight_g,
                   product.weight_tolerance_g, **meta)


def import_csv(db: DBManager, csv_path: str) -> tuple[int, list[str]]:
    """回傳 (成功筆數, 失敗訊息列表)——就算某幾行有問題，其他正常的行還是
    會照樣匯入，不會因為第 30 行打錯字就讓前面 29 行全部匯入失敗。
    """
    ok = 0
    errors: list[str] = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in _CSV_FIELDS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"CSV 標題列缺少欄位：{missing}，需要的欄位是 {_CSV_FIELDS}")
        for i, row in enumerate(reader, start=2):  # 第 1 行是標題，資料從第 2 行開始
            try:
                product = parse_product_row(row)
                meta = parse_meta(row, product.barcode, db.get_product(product.barcode))
            except ValueError as exc:
                errors.append(f"第 {i} 行：{exc}")
                continue
            db.upsert_product(with_meta(product, meta))
            ok += 1
    return ok, errors


def export_csv(db: DBManager, csv_path: str) -> int:
    products = db.list_products()
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_FIELDS + _CSV_META_FIELDS)
        writer.writeheader()
        for p in products:
            d = p.to_dict()
            d["tags"] = ";".join(p.tags)
            d["pairs_with"] = ";".join(p.pairs_with)
            writer.writerow(d)
    return len(products)


# ----------------------------------------------------------------------
# 秤重感測器：讓「標準重量」用現場量的，不是手動打字猜
# ----------------------------------------------------------------------
class WeightGauge:
    """包一層 `drivers.uart_receiver.UartReceiver`，讓互動輸入流程可以「把
    商品放上秤重感應區、按 Enter 量現在的重量」。換算公式（`raw_to_grams`）
    跟購物車正式運作時秤重比對用的是同一份，校正值（config.json 的
    `weight.hx711_offset`/`hx711_scale`）改了兩邊會一起生效，不會有「這支
    工具量出來的數字」跟「購物車實際判定用的數字」兜不起來的問題。

    連線是懶惰的（第一次真的呼叫 `measure()` 才會去嘗試連 UART），這樣執行
    `list`/`delete`/`import`/`export`/`member-*` 這種不需要秤重的指令時，
    不會平白多等好幾秒的連線逾時，也不會因為沒接秤就用不了。

    但 `add`/`edit` 需要量重量時連不上，就直接拋 `WeightGaugeUnavailable`
    ——**沒有手動輸入公克數的退路**。重量是秤重比對的基準，手打的數字跟秤
    出來的數字之間差多少沒人知道，用手打的值建檔，之後購物時的比對就注定
    會偏；寧可當下講清楚秤沒接，也不要讓一筆不可信的重量混進商品資料庫。
    """

    def __init__(self, port: str, baudrate: int, offset: float, scale: float,
                 num_samples: int = 20, sample_timeout_sec: float = 3.0,
                 connect_timeout_sec: float = 3.0):
        self.port = port
        self.baudrate = baudrate
        self.offset = offset
        self.scale = scale
        self.num_samples = num_samples
        self.sample_timeout_sec = sample_timeout_sec
        self.connect_timeout_sec = connect_timeout_sec
        self._receiver = None
        self._tried = False
        self._error: Optional[str] = None

    def _ensure_connected(self) -> None:
        if self._tried:
            return
        self._tried = True
        try:
            from drivers.uart_receiver import UartReceiver
            receiver = UartReceiver.from_config(config.load(), port=self.port, baudrate=self.baudrate)
            receiver.start()
            deadline = time.time() + self.connect_timeout_sec
            got_packet = False
            while time.time() < deadline:
                if not receiver.out_queue.empty():
                    got_packet = True
                    break
                time.sleep(0.1)
            if not got_packet:
                receiver.stop()
                self._error = (
                    f"{self.connect_timeout_sec:.0f} 秒內沒有從 {self.port} 收到任何合法封包"
                    "（序列埠打不開、下位機沒在送、或封包格式不是 v2；上面幾行 ERROR 會講實際原因）"
                )
                return
            self._receiver = receiver
        except Exception as exc:  # noqa: BLE001 — 錯誤訊息留到真的要量重量時才丟出來
            self._error = str(exc)

    def require(self) -> None:
        """確認秤真的可用，不可用就拋 WeightGaugeUnavailable。"""
        self._ensure_connected()
        if self._receiver is None:
            raise WeightGaugeUnavailable(
                f"秤重感測器連不上：{self._error or '未知原因'}\n"
                f"  1) 確認下位機有在送 UART 封包，且 {self.port} 存在、目前使用者有權限"
                "（通常要在 dialout 群組）\n"
                "  2) 單獨測一次：python3 -m drivers.uart_receiver --port " + str(self.port) + "\n"
                "  3) 換一個序列埠：--port /dev/ttyXXX"
            )

    def measure(self) -> float:
        """量一次重量，回傳公克數。量不到就拋 WeightGaugeUnavailable。"""
        self.require()
        from core.shopping.weight import raw_to_grams
        from tools.calibrate_weight import collect_hx711_samples

        # 清掉連線期間累積的舊封包，避免上一次量測（或上一個商品）殘留的
        # 樣本混進這一次的平均值。
        while True:
            try:
                self._receiver.out_queue.get_nowait()
            except Exception:
                break
        samples: List[int] = collect_hx711_samples(self._receiver.out_queue, self.num_samples, self.sample_timeout_sec)
        if not samples:
            raise WeightGaugeUnavailable(
                f"{self.sample_timeout_sec:.0f} 秒內沒有收到足夠的秤重樣本，UART 可能中途斷了"
            )
        raw_mean = sum(samples) / len(samples)
        return raw_to_grams(raw_mean, self.offset, self.scale)

    def close(self) -> None:
        if self._receiver is not None:
            self._receiver.stop()
            self._receiver = None


# ----------------------------------------------------------------------
# 互動輸入小工具
# ----------------------------------------------------------------------
def _prompt(label: str, default: Optional[str] = None) -> str:
    suffix = f"（目前：{default}，直接按 Enter 保留）" if default is not None else ""
    raw = input(f"{label}{suffix}：").strip()
    if not raw and default is not None:
        return default
    return raw


def _prompt_weight_and_tolerance(gauge: WeightGauge, existing: Optional[Product]) -> Optional[tuple[float, float]]:
    """回傳 (標準重量, 容許誤差)；輸入 q 取消回傳 None。

    重量**只能**從秤現場量。沒有手動輸入公克數這個選項——手打的數字跟這台秤
    在這份校正值下量出來的數字之間差多少沒人知道，用手打的值建檔，購物時的
    秤重比對就注定會偏掉，而且偏在哪裡完全看不出來。秤連不上就直接報錯。
    """
    gauge.require()  # 連不上就在這裡拋出來，不要問完一堆欄位才發現量不到

    default_w = existing.standard_weight_g if existing else None
    weight: Optional[float] = None
    while weight is None:
        hint = f"（Enter 量測，k 保留原值 {default_w}g，q 取消）" if default_w is not None else "（Enter 量測，q 取消）"
        raw = input(f"把商品放上秤重感應區，穩定後按 Enter 量測重量{hint}：").strip().lower()
        if raw == "q":
            return None
        if raw == "k" and default_w is not None:
            weight = default_w
        else:
            print("量測中...")
            weight = gauge.measure()
            print(f"量到的重量 = {weight:.1f} g")
        if weight is not None and weight <= 0:
            print("[錯誤] 量到的重量不大於 0。確認商品真的放在感應區上、秤有歸零過"
                  "（tools/calibrate_weight.py），然後重試。")
            weight = None

    wcfg = config.section("weight")
    auto_tolerance = auto_tolerance_g(weight, wcfg)
    ratio = float(wcfg.get("auto_tolerance_ratio", 0.10))
    floor = float(wcfg.get("min_tolerance_g", 0.0))
    tol_raw = input(
        f"容許誤差（公克，直接按 Enter 用自動值 = max(重量的 {ratio*100:.0f}%, {floor:g} g) "
        f"= {auto_tolerance}g；輸入 q 取消）："
    ).strip()
    if tol_raw.lower() == "q":
        return None
    if not tol_raw:
        return weight, auto_tolerance
    try:
        tolerance = float(tol_raw)
    except ValueError:
        print("[錯誤] 不是有效數字，改用自動值")
        return weight, auto_tolerance
    if tolerance < 0:
        print("[錯誤] 容許誤差不能是負數，改用自動值")
        return weight, auto_tolerance
    return weight, tolerance


def _prompt_product(gauge: WeightGauge, existing: Optional[Product] = None) -> Optional[Product]:
    """互動輸入一筆商品資料；existing 有給的話是「編輯模式」，直接 Enter 就
    保留原值。任何一步輸入 'q' 直接放棄這筆，回傳 None（避免使用者手滑輸入
    到一半想取消，卻只能硬著頭皮亂填完）。條碼欄位是普通的文字輸入——用實
    體掃描器刷，條碼字串會跟手動打字一樣直接進來，不需要另外處理。
    """
    print("（任何欄位輸入 q 可以取消這筆）")
    barcode = existing.barcode if existing else _prompt("條碼（可直接用掃描器刷）")
    if barcode.lower() == "q":
        return None
    name = _prompt("商品名稱", existing.name if existing else None)
    if name.lower() == "q":
        return None
    price_s = _prompt("單價（元）", str(existing.unit_price) if existing else None)
    if price_s.lower() == "q":
        return None

    weight_result = _prompt_weight_and_tolerance(gauge, existing)
    if weight_result is None:
        return None
    weight, tolerance = weight_result

    try:
        return parse_product_row({
            "barcode": barcode, "name": name, "unit_price": price_s,
            "standard_weight_g": weight, "weight_tolerance_g": tolerance,
        })
    except ValueError as exc:
        print(f"[錯誤] {exc}")
        return None


def _print_products(products: list[Product]) -> None:
    if not products:
        print("（目前資料庫裡沒有商品）")
        return
    print(f"{'條碼':<16} {'名稱':<24} {'單價':>8} {'標準重量(g)':>12} {'容差(±g)':>10}  貨架 折扣  標籤／搭配")
    print("-" * 100)
    for p in products:
        disc = f"{(100 - p.discount_pct) / 10:g} 折" if p.discount_pct else "—"
        extra = "、".join(p.tags) + (f"｜搭配 {','.join(p.pairs_with)}" if p.pairs_with else "")
        print(f"{p.barcode:<16} {p.name:<24} {p.unit_price:>8.0f} {p.standard_weight_g:>12.1f} {p.weight_tolerance_g:>10.1f}"
              f"  {p.shelf or '—':<4} {disc:<5} {extra}")
    print(f"共 {len(products)} 筆")


# ----------------------------------------------------------------------
# 各指令
# ----------------------------------------------------------------------
def cmd_list(db: DBManager, _args, _gauge: Optional[WeightGauge] = None) -> None:
    _print_products(db.list_products())


def cmd_add(db: DBManager, args, gauge: WeightGauge) -> None:
    if args.barcode:
        # 命令列參數模式：條碼/名稱/單價可以先用參數給完，但**重量還是要現場
        # 量**（沒有 --weight 這個參數）。容差一律用自動值（core/shopping/weight.auto_tolerance_g）。
        missing = [n for n in ("name", "price") if getattr(args, n) is None]
        if missing:
            print(f"[錯誤] --barcode 有給的話，{missing} 也都要一起給（或乾脆不加 --barcode 走互動輸入）")
            return
        result = _prompt_weight_and_tolerance(gauge, None)
        if result is None:
            print("已取消，沒有新增。")
            return
        weight, tolerance = result
        try:
            product = parse_product_row({
                "barcode": args.barcode, "name": args.name, "unit_price": args.price,
                "standard_weight_g": weight, "weight_tolerance_g": tolerance,
            })
        except ValueError as exc:
            print(f"[錯誤] {exc}")
            return
    else:
        product = _prompt_product(gauge)
        if product is None:
            print("已取消，沒有新增。")
            return

    old = db.get_product(product.barcode)
    existed = old is not None
    product = with_meta(product, parse_meta({}, product.barcode, old))
    db.upsert_product(product)
    print(f"{'已更新' if existed else '已新增'}：{product.barcode}　{product.name}　${product.unit_price:.0f}　{product.standard_weight_g:.1f}±{product.weight_tolerance_g:.1f}g")


def cmd_edit(db: DBManager, args, gauge: WeightGauge) -> None:
    existing = db.get_product(args.barcode)
    if existing is None:
        print(f"[錯誤] 條碼 {args.barcode} 不在資料庫裡，用 `add` 新增，不是 `edit`")
        return
    product = _prompt_product(gauge, existing=existing)
    if product is None:
        print("已取消，沒有異動。")
        return
    product = with_meta(product, parse_meta({}, product.barcode, existing))   # 標籤等沿用原本的
    db.upsert_product(product)
    print(f"已更新：{product.barcode}　{product.name}　${product.unit_price:.0f}　{product.standard_weight_g:.1f}±{product.weight_tolerance_g:.1f}g")


def cmd_meta(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    """成分標籤、貨架、折扣、搭配。不用秤；每一項直接 Enter 保留原值。"""
    existing = db.get_product(args.barcode)
    if existing is None:
        print(f"[錯誤] 條碼 {args.barcode} 不在資料庫裡，沒有異動")
        return
    print(f"{existing.name}（{existing.barcode}）——每一項直接 Enter 保留原值，輸入 - 清空")
    print("成分標籤：" + "  ".join(f"{i}) {t}" for i, t in enumerate(TAG_OPTIONS, 1)))
    cur = ",".join(str(TAG_OPTIONS.index(t) + 1) for t in existing.tags if t in TAG_OPTIONS)
    row = {}
    ans = input(f"  輸入編號，用逗號隔開（目前：{'、'.join(existing.tags) or '無'}）[{cur}]：").strip()
    if ans == "-":
        row["tags"] = ""
    elif ans:
        try:
            row["tags"] = ";".join(TAG_OPTIONS[int(x) - 1] for x in ans.replace("，", ",").split(",") if x.strip())
        except (ValueError, IndexError):
            print("[錯誤] 編號看不懂，沒有異動。")
            return
    for key, label, cur in (("shelf", "貨架位置：" + _shelf_help(load_store_layout()), existing.shelf),
                            ("discount_pct", "折扣百分比（50 = 5 折，0 = 沒有）", f"{existing.discount_pct:g}"),
                            ("pairs_with", "搭配推薦的條碼（可直接刷，多個用分號隔開）", ";".join(existing.pairs_with))):
        ans = input(f"  {label} [{cur}]：").strip()
        if ans == "-":
            row[key] = ""
        elif ans:
            row[key] = ans
    try:
        meta = parse_meta(row, existing.barcode, existing)
    except ValueError as exc:
        print(f"[錯誤] {exc}，沒有異動。")
        return
    unknown = [b for b in meta["pairs_with"] if db.get_product(b) is None]
    if unknown:
        print(f"[警告] 搭配的條碼 {unknown} 還沒建檔，建好之後才會出現在優惠頁")
    db.upsert_product(with_meta(existing, meta))
    print(f"已更新：標籤 {'、'.join(meta['tags']) or '無'}｜貨架 {meta['shelf'] or '—'}｜"
          f"折扣 {meta['discount_pct']:g}%｜搭配 {','.join(meta['pairs_with']) or '無'}")


def cmd_delete(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    existing = db.get_product(args.barcode)
    if existing is None:
        print(f"[錯誤] 條碼 {args.barcode} 不在資料庫裡，沒有東西可以刪")
        return
    if not args.yes:
        confirm = input(f"確定要刪除「{existing.name}」（條碼 {existing.barcode}）？輸入 y 確認：").strip().lower()
        if confirm != "y":
            print("已取消。")
            return
    db.delete_product(args.barcode)
    print(f"已刪除：{args.barcode}　{existing.name}")


def cmd_import(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    try:
        ok, errors = import_csv(db, args.csv_path)
    except (ValueError, FileNotFoundError) as exc:
        print(f"[錯誤] {exc}")
        return
    print(f"匯入完成：成功 {ok} 筆，失敗 {len(errors)} 筆")
    for e in errors:
        print(f"  - {e}")


def cmd_export(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    n = export_csv(db, args.csv_path)
    print(f"已匯出 {n} 筆商品到 {args.csv_path}")


# ----------------------------------------------------------------------
# 會員
# ----------------------------------------------------------------------
# `DBManager` 早就寫好 get_member/list_members/upsert_member/delete_member，
# 但兩支 CLI（本檔跟 database/db_manager.py）以前都沒有任何指令呼叫得到它們
# ——結果資料庫裡能存在的會員只有 db_manager.py 裡寫死的兩筆測試會員，要登錄
# 一張真的會員卡只能改原始碼重建資料庫，或自己開 sqlite3 下 SQL。這一組指令
# 就是補這個洞。
def cmd_member_list(db: DBManager, _args, _gauge: Optional[WeightGauge] = None) -> None:
    members = db.list_members()
    if not members:
        print("（資料庫裡目前沒有任何會員）")
        return
    print(f"{'會員代碼':<20} 姓名")
    print("-" * 40)
    for m in members:
        print(f"{m.member_id:<20} {m.name}")
    print(f"\n共 {len(members)} 位會員")


def cmd_member_add(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    member_id = args.member_id or input(
        f"會員代碼（可直接刷會員條碼；要能登入的話必須以 {_login_prefix()!r} 開頭）："
    ).strip()
    if not member_id:
        print("已取消（沒有輸入會員代碼）。")
        return
    prefix = _login_prefix()
    if prefix and not member_id.startswith(prefix):
        print(
            f"[警告] 這個代碼沒有 {prefix!r} 前綴，登入時會被狀態機判定成"
            "「不是會員碼格式」而拒絕（見 core/shopping/state_machine.py 的 _on_login）。"
            "要改的話是改 config.json 的 state_machine.login_barcode_prefix。"
        )
    existing = db.get_member(member_id)
    default_name = existing.name if existing else None
    name = args.name or _prompt("姓名", default_name)
    if not name:
        print("已取消（沒有輸入姓名）。")
        return
    db.upsert_member(Member(member_id=member_id, name=name))
    print(f"{'已更新' if existing else '已新增'}會員：{member_id}　{name}")


def cmd_member_delete(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    existing = db.get_member(args.member_id)
    if existing is None:
        print(f"[錯誤] 會員代碼 {args.member_id} 不在資料庫裡，沒有東西可以刪")
        return
    if not args.yes:
        confirm = input(f"確定要刪除會員「{existing.name}」（{existing.member_id}）？輸入 y 確認：").strip().lower()
        if confirm != "y":
            print("已取消。")
            return
    db.delete_member(args.member_id)
    print(f"已刪除會員：{args.member_id}　{existing.name}")


# ----------------------------------------------------------------------
# 店員工作證、協助請求、交易紀錄
# ----------------------------------------------------------------------
# 購物車畫面上的「呼叫店員協助」「取消本次結帳／需要協助」「重新校準歸零」
# 都會寫一筆協助請求（沒有另外的店員通知系統），這裡就是店員看的地方。
# 店員到購物車旁邊刷工作證，那台車的待處理請求會自動標成已處理；這裡的
# assist-resolve 是給「不用到場就處理掉」的情況。
def _fmt_t(t) -> str:
    return "—" if t is None else time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def cmd_staff_list(db: DBManager, _args, _gauge: Optional[WeightGauge] = None) -> None:
    staff = db.list_staff()
    if not staff:
        print("（目前沒有任何店員工作證）")
        return
    print(f"{'工作證代碼':<20} 姓名")
    print("-" * 40)
    for st in staff:
        print(f"{st.staff_id:<20} {st.name}")


def cmd_staff_add(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    prefix = _staff_prefix()
    staff_id = args.staff_id or input(f"工作證代碼（可直接刷；必須以 {prefix!r} 開頭）：").strip()
    if not staff_id:
        print("已取消（沒有輸入代碼）。")
        return
    if prefix and not staff_id.startswith(prefix):
        print(f"[錯誤] 工作證代碼要以 {prefix!r} 開頭，購物車才認得出這是工作證"
              "（config.json 的 state_machine.staff_barcode_prefix）。")
        return
    existing = db.get_staff(staff_id)
    name = args.name or _prompt("姓名", existing.name if existing else None)
    if not name:
        print("已取消（沒有輸入姓名）。")
        return
    db.upsert_staff(Staff(staff_id=staff_id, name=name))
    print(f"{'已更新' if existing else '已新增'}店員：{staff_id}　{name}")


def cmd_staff_delete(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    existing = db.get_staff(args.staff_id)
    if existing is None:
        print(f"[錯誤] 工作證 {args.staff_id} 不在資料庫裡")
        return
    if not args.yes and input(f"確定要刪除店員「{existing.name}」（{existing.staff_id}）？輸入 y 確認：").strip().lower() != "y":
        print("已取消。")
        return
    db.delete_staff(args.staff_id)
    print(f"已刪除店員：{args.staff_id}　{existing.name}")


def cmd_assist_list(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    reqs = db.list_assistance_requests(status=None if getattr(args, "all", False) else "open")
    if not reqs:
        print("（沒有待處理的協助請求）" if not getattr(args, "all", False) else "（沒有任何協助請求）")
        return
    for r in reqs:
        status = "待處理" if r.status == "open" else f"已處理（{r.resolved_by}，{_fmt_t(r.resolved_at)}）"
        cart = "、".join(f"{c['name']}×{c['quantity']}" for c in r.cart) or "（空）"
        print(f"#{r.id}  {_fmt_t(r.created_at)}  {status}")
        print(f"    原因：{r.reason}")
        print(f"    會員：{r.member_id or '（未登入）'}　狀態：{r.sm_state}　畫面：{r.screen}")
        print(f"    當時購物車：{cart}")


def cmd_assist_resolve(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    by = args.by or input("處理人（工作證代碼或姓名）：").strip()
    if not by:
        print("已取消（沒有輸入處理人）。")
        return
    ids = None if args.request_id == "all" else [int(args.request_id)]
    n = db.resolve_assistance_requests(by, time.time(), ids)
    print(f"已標記 {n} 筆為已處理。" if n else "沒有符合的待處理請求。")


def cmd_tx_list(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    txs = db.list_transactions(member_id=getattr(args, "member", None) or None,
                               limit=getattr(args, "limit", None) or 20)
    if not txs:
        print("（沒有交易紀錄）")
        return
    for t in txs:
        who = "訪客" if t.is_guest else t.member_id
        print(f"#{t.id}  付款 {_fmt_t(t.paid_at)}　出場 {_fmt_t(t.exited_at)}　{who}　"
              f"{t.item_count} 件　${t.total:.0f}" + (f"（折 ${t.discount:.0f}）" if t.discount else "")
              + f"　{t.payment_method or ''}")
        for d in t.discounts:
            print(f"    優惠：{d.get('title', '')}　−${float(d.get('saved', 0)):.0f}")
        for it in t.items:
            print(f"    {it.name}（{it.barcode}）×{it.quantity}　${it.subtotal:.0f}")


def _parse_day(text: str, end: bool = False) -> Optional[float]:
    """2026-12-05 → 當天 00:00（end=True 則 23:59:59）的時間戳；空白 → None（不限）。"""
    text = (text or "").strip()
    if not text:
        return None
    try:
        t = time.mktime(time.strptime(text, "%Y-%m-%d"))
    except ValueError:
        raise ValueError(f"日期要寫成 2026-12-05：{text!r}") from None
    return t + 86399 if end else t


def _promo_from_fields(f: dict) -> Promotion:
    kind = (f.get("kind") or "").strip()
    params: dict = {}
    try:
        if kind == "threshold":
            params = {"min_total": float(f["min_total"]), "off": float(f["off"])}
        elif kind == "bundle":
            params = {"items": _split(f.get("items") or ""), "price": float(f["price"])}
        elif kind == "multibuy":
            params = {"barcode": (f.get("barcode") or "").strip(), "qty": int(f["qty"]), "price": float(f["price"])}
        elif kind == "ad":
            params = {"items": _split(f.get("items") or "")}
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"「{f.get('title', '')}」參數看不懂：{exc}") from None
    p = Promotion(kind=kind, title=(f.get("title") or "").strip(), body=(f.get("body") or "").strip(),
                  tag=(f.get("tag") or "").strip(), params=params,
                  start_at=_parse_day(f.get("start") or ""), end_at=_parse_day(f.get("end") or "", end=True))
    validate_promo(p)
    return p


def _check_promo_items(db: DBManager, p: Promotion) -> None:
    for bc in p.items():
        if db.get_product(bc) is None:
            raise ValueError(f"「{p.title}」用到的條碼 {bc} 不在商品資料庫")


def cmd_promo_list(db: DBManager, _args, _gauge: Optional[WeightGauge] = None) -> None:
    promos = db.list_promotions()
    if not promos:
        print("（沒有優惠活動）用 promo-add 或 promo-import 新增")
        return
    names = {p.barcode: p.name for p in db.list_products()}
    now = time.time()
    for p in promos:
        state = "進行中" if p.is_live(now) else ("停用" if not p.active else "不在期間")
        period = f"{_fmt_t(p.start_at)} ~ {_fmt_t(p.end_at)}" if (p.start_at or p.end_at) else "不限期間"
        print(f"#{p.id}  [{KIND_NAMES[p.kind]}] {p.title}　{state}　{period}" + (f"　標籤 {p.tag}" if p.tag else ""))
        print(f"    {describe_promo(p, names)}")


def cmd_promo_add(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    p = _promo_from_fields({k: getattr(args, k, None) for k in
                            ("kind", "title", "body", "tag", "start", "end", "min_total", "off", "items",
                             "barcode", "qty", "price")})
    _check_promo_items(db, p)
    print(f"已新增優惠 #{db.add_promotion(p)}：{p.title}")


def cmd_promo_import(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    with open(args.csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    promos = [_promo_from_fields(r) for r in rows]
    for p in promos:                          # 先全部檢查過，再一起寫，不會只寫一半
        _check_promo_items(db, p)
    for p in promos:
        db.add_promotion(p)
    print(f"已新增 {len(promos)} 筆優惠")


def cmd_promo_onoff(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    on = args.command == "promo-on"
    if not db.set_promotion_active(int(args.promo_id), on):
        raise ValueError(f"沒有優惠 #{args.promo_id}")
    print(f"優惠 #{args.promo_id} 已{'啟用' if on else '停用'}")


def cmd_promo_delete(db: DBManager, args, _gauge: Optional[WeightGauge] = None) -> None:
    if not db.delete_promotion(int(args.promo_id)):
        raise ValueError(f"沒有優惠 #{args.promo_id}")
    print(f"優惠 #{args.promo_id} 已刪除")


def _staff_prefix() -> str:
    try:
        return config.section("state_machine").get("staff_barcode_prefix", "STAFF-")
    except Exception:  # noqa: BLE001
        return "STAFF-"


def _login_prefix() -> str:
    """會員條碼前綴，讀 config.json 的 state_machine.login_barcode_prefix。"""
    try:
        return config.section("state_machine").get("login_barcode_prefix", "MEMBER-")
    except Exception:  # noqa: BLE001 — 讀不到設定不該讓整支工具掛掉
        return "MEMBER-"


# ----------------------------------------------------------------------
def _run_menu(db: DBManager, gauge: WeightGauge) -> None:
    while True:
        print(
            "\n=== SmartCart 商品資料庫管理 ===\n"
            "1) 列出所有商品\n"
            "2) 新增商品（條碼可直接刷，重量可直接秤）\n"
            "3) 修改商品\n"
            "4) 刪除商品\n"
            "5) 從 CSV 匯入\n"
            "6) 匯出成 CSV\n"
            "15) 成分標籤／貨架／折扣／搭配（不用秤）\n"
            "--- 會員 ---\n"
            "7) 列出所有會員\n"
            "8) 新增／修改會員（會員條碼可直接刷）\n"
            "9) 刪除會員\n"
            "--- 店員／協助／交易 ---\n"
            "10) 列出店員工作證\n"
            "11) 新增／修改店員（工作證可直接刷）\n"
            "12) 待處理的協助請求\n"
            "13) 把協助請求標成已處理\n"
            "14) 最近的交易紀錄\n"
            "0) 離開"
        )
        choice = input("請選擇：").strip()
        if choice == "0":
            return
        elif choice == "1":
            cmd_list(db, None)
        elif choice == "2":
            try:
                cmd_add(db, argparse.Namespace(barcode=None, name=None, price=None, weight=None, tolerance=None), gauge)
            except WeightGaugeUnavailable as exc:
                print(f"\n[錯誤] {exc}\n（其他不需要量重量的選項還是可以用）")
        elif choice == "3":
            barcode = input("要修改哪個條碼：").strip()
            try:
                cmd_edit(db, argparse.Namespace(barcode=barcode), gauge)
            except WeightGaugeUnavailable as exc:
                print(f"\n[錯誤] {exc}\n（其他不需要量重量的選項還是可以用）")
        elif choice == "4":
            barcode = input("要刪除哪個條碼：").strip()
            cmd_delete(db, argparse.Namespace(barcode=barcode, yes=False))
        elif choice == "5":
            path = input("CSV 檔案路徑：").strip()
            cmd_import(db, argparse.Namespace(csv_path=path))
        elif choice == "6":
            path = input("要匯出到哪個檔案路徑：").strip()
            cmd_export(db, argparse.Namespace(csv_path=path))
        elif choice == "7":
            cmd_member_list(db, None)
        elif choice == "8":
            cmd_member_add(db, argparse.Namespace(member_id=None, name=None))
        elif choice == "9":
            member_id = input("要刪除哪個會員代碼：").strip()
            cmd_member_delete(db, argparse.Namespace(member_id=member_id, yes=False))
        elif choice == "15":
            barcode = input("哪個條碼（可直接刷）：").strip()
            if barcode:
                cmd_meta(db, argparse.Namespace(barcode=barcode))
        elif choice == "10":
            cmd_staff_list(db, None)
        elif choice == "11":
            cmd_staff_add(db, argparse.Namespace(staff_id=None, name=None))
        elif choice == "12":
            cmd_assist_list(db, argparse.Namespace(all=False))
        elif choice == "13":
            rid = input("請求編號（全部輸入 all）：").strip()
            if rid:
                cmd_assist_resolve(db, argparse.Namespace(request_id=rid, by=None))
        elif choice == "14":
            cmd_tx_list(db, argparse.Namespace(member=None, limit=20))
        else:
            print("看不懂這個選項，請輸入選單裡列出的數字。")


def _load_serial_weight_config() -> dict:
    try:
        cfg = config.load()
    except FileNotFoundError:
        cfg = {}
    return {
        "port": cfg.get("serial", {}).get("port", "/dev/ttyAMA0"),
        "baudrate": cfg.get("serial", {}).get("baudrate", 115200),
        "offset": cfg.get("weight", {}).get("hx711_offset", 0),
        "scale": cfg.get("weight", {}).get("hx711_scale", 1.0),
    }


def _main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s [%(levelname)s] %(message)s")

    serial_cfg = _load_serial_weight_config()

    parser = argparse.ArgumentParser(description="SmartCart 商品資料庫後台管理工具（不加指令會進互動選單）")
    parser.add_argument("--db", default=None, help="資料庫路徑，預設 database/inventory.db")
    parser.add_argument("--port", default=serial_cfg["port"], help=f"秤重感測器 UART 連接埠（預設讀 config.json，目前是 {serial_cfg['port']!r}）")
    parser.add_argument("--baud", type=int, default=serial_cfg["baudrate"], help="UART 鮑率")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("list", help="列出所有商品")

    p_add = sub.add_parser("add", help="新增一筆商品（不加參數走互動輸入）")
    p_add.add_argument("--barcode")
    p_add.add_argument("--name")
    p_add.add_argument("--price", type=float)

    p_edit = sub.add_parser("edit", help="修改一筆商品（互動輸入，Enter 保留原值）")
    p_edit.add_argument("barcode")

    p_del = sub.add_parser("delete", help="刪除一筆商品")
    p_del.add_argument("barcode")
    p_del.add_argument("-y", "--yes", action="store_true", help="不詢問直接刪除")

    p_import = sub.add_parser("import", help="從 CSV 批次匯入/更新")
    p_import.add_argument("csv_path")

    p_export = sub.add_parser("export", help="匯出成 CSV")
    p_export.add_argument("csv_path")

    sub.add_parser("member-list", help="列出所有會員")

    p_madd = sub.add_parser("member-add", help="新增／修改會員（不加參數走互動輸入，會員條碼可直接刷）")
    p_madd.add_argument("--member-id")
    p_madd.add_argument("--name")

    p_mdel = sub.add_parser("member-delete", help="刪除會員")
    p_mdel.add_argument("member_id")
    p_mdel.add_argument("-y", "--yes", action="store_true", help="不詢問直接刪除")

    p_meta = sub.add_parser("meta", help="成分標籤、貨架位置、折扣、搭配（不用秤）")
    p_meta.add_argument("barcode")

    sub.add_parser("staff-list", help="列出店員工作證")
    p_sadd = sub.add_parser("staff-add", help="新增／修改店員（不加參數走互動輸入，工作證可直接刷）")
    p_sadd.add_argument("--staff-id")
    p_sadd.add_argument("--name")
    p_sdel = sub.add_parser("staff-delete", help="刪除店員")
    p_sdel.add_argument("staff_id")
    p_sdel.add_argument("-y", "--yes", action="store_true", help="不詢問直接刪除")

    p_alist = sub.add_parser("assist-list", help="待處理的協助請求")
    p_alist.add_argument("--all", action="store_true", help="含已處理的")
    p_ares = sub.add_parser("assist-resolve", help="把協助請求標成已處理")
    p_ares.add_argument("request_id", help="請求編號，或 all")
    p_ares.add_argument("--by", help="處理人")

    p_tx = sub.add_parser("tx-list", help="最近的交易紀錄")
    p_tx.add_argument("--member", help="只列這個會員代碼")
    p_tx.add_argument("--limit", type=int, default=20)

    sub.add_parser("promo-list", help="列出優惠活動")
    p_pa = sub.add_parser("promo-add", help="新增優惠（滿額 threshold／組合 bundle／多件 multibuy／活動 ad）")
    p_pa.add_argument("--kind", required=True, choices=["threshold", "bundle", "multibuy", "ad"])
    p_pa.add_argument("--title", required=True)
    for opt in ("--body", "--tag", "--start", "--end", "--min-total", "--off", "--items", "--barcode", "--qty", "--price"):
        p_pa.add_argument(opt, default=None)
    p_pi = sub.add_parser("promo-import", help="從 CSV 批次新增優惠")
    p_pi.add_argument("csv_path")
    for name, h in (("promo-on", "啟用優惠"), ("promo-off", "停用優惠"), ("promo-delete", "刪除優惠")):
        sub.add_parser(name, help=h).add_argument("promo_id")

    args = parser.parse_args()
    db = DBManager(args.db)
    # seed=False：只建表，不要灌測試資料。這支是「建立正式商品目錄」的後台，
    # 之前寫 seed=True，結果每次對一個全新的資料庫開這支工具，就會先被塞進
    # db_manager.py 裡那 5 筆假的測試商品（統一陽光豆漿、多力多滋…），自己加
    # 的第一筆真商品變成第 6 筆，正式資料跟測試資料混在一起。
    # 要測試資料的話，明確執行 `python3 -m database.db_manager --init`。
    db.init_db(seed=False)

    gauge = WeightGauge(
        port=args.port, baudrate=args.baud,
        offset=serial_cfg["offset"], scale=serial_cfg["scale"],
    )

    handlers = {
        "list": cmd_list, "add": cmd_add, "edit": cmd_edit, "delete": cmd_delete,
        "import": cmd_import, "export": cmd_export,
        "member-list": cmd_member_list, "member-add": cmd_member_add,
        "member-delete": cmd_member_delete,
        "meta": cmd_meta,
        "staff-list": cmd_staff_list, "staff-add": cmd_staff_add, "staff-delete": cmd_staff_delete,
        "assist-list": cmd_assist_list, "assist-resolve": cmd_assist_resolve, "tx-list": cmd_tx_list,
        "promo-list": cmd_promo_list, "promo-add": cmd_promo_add, "promo-import": cmd_promo_import,
        "promo-on": cmd_promo_onoff, "promo-off": cmd_promo_onoff, "promo-delete": cmd_promo_delete,
    }
    try:
        if args.command is None:
            _run_menu(db, gauge)
        else:
            handlers[args.command](db, args, gauge)
    except ValueError as exc:
        print(f"\n[錯誤] {exc}\n")
        return 1
    except WeightGaugeUnavailable as exc:
        # 秤連不上是「這次操作做不成」，不是程式壞掉——印乾淨的原因就好，
        # 不要吐一整串 traceback 讓人以為是 bug。
        print(f"\n[錯誤] {exc}\n")
        return 1
    finally:
        gauge.close()
    return 0


if __name__ == "__main__":
    sys.exit(_main())
