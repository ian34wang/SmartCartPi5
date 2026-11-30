"""
tools/make_anchor_marker.py

產生定位標記的 ArUco 圖（DICT_4X4_50），印出來平貼在地上。每張標記要不同編號。

**方向有意義**：圖的上方有一個箭頭和「ID n  TOP」，箭頭那一邊是標記的「上緣」。貼的時候讓上緣朝一個你量得出來
的方向（例如朝店內、朝右牆），寫進 config.json：
    主定位點（長廊裡那張）  "store": { "anchor": { "id": 0, "x": 0.0, "y": 2.09, "up_deg": 90 } }
    其他轉角的標記          "store": { "markers": [ { "id": 1, "name": "左架前", "x": -0.81, "y": 2.75, "up_deg": 90 } ] }
up_deg 是上緣在平面圖上指的方向：+x（往右）0°、+y（往店內）90°、−x（往左）180°、往門口 270°。
看到標記時程式由它的位置與上緣方向同時算出推車的位置與航向（core/store/layout.pose_from_marker），
推車從哪個方向看到都對。上緣方向貼歪 1°，推車航向就歪 1°，所以貼正、量準。

印的時候要保持正方形（取消「符合框架」、縮放 100%），推車會壓過去的話建議護貝。量「黑色方框」的實際邊長
（不含白邊），填 vision.anchor_marker_size_m（每張都要同樣大小）。

用法：
    python3 -m tools.make_anchor_marker                    # 編號 0，存成 data/anchor_marker_0.png
    python3 -m tools.make_anchor_marker --id 1 2 3 4       # 一次產生好幾張
    python3 -m tools.make_anchor_marker --id 3 --out marker.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from core import config  # noqa: E402
from core.store.vision import make_marker  # noqa: E402


def printable(marker_id: int, pixels: int) -> np.ndarray:
    """標記圖上方加一條說明：往上的箭頭 + 「ID n  TOP」，標出上緣在哪一邊。"""
    mk = make_marker(marker_id, pixels)
    w = mk.shape[1]
    band_h = max(120, pixels // 4)
    band = np.full((band_h, w), 255, np.uint8)
    cx = w // 2
    cv2.arrowedLine(band, (cx, band_h - 15), (cx, 15), 0, max(4, pixels // 120), tipLength=0.35)
    scale = pixels / 600
    cv2.putText(band, f"ID {marker_id}", (int(w * 0.06), int(band_h * 0.65)), cv2.FONT_HERSHEY_SIMPLEX,
                scale, 0, max(2, pixels // 300), cv2.LINE_AA)
    cv2.putText(band, "TOP", (int(w * 0.70), int(band_h * 0.65)), cv2.FONT_HERSHEY_SIMPLEX,
                scale, 0, max(2, pixels // 300), cv2.LINE_AA)
    return np.vstack([band, mk])


def main() -> int:
    ap = argparse.ArgumentParser(description="產生定位標記 ArUco 圖（上方有箭頭標出上緣）")
    ap.add_argument("--id", type=int, nargs="+", default=[0], help="標記編號（0~49），可以一次給好幾個")
    ap.add_argument("--out", default=None, help="輸出檔名（只有一個編號時），預設 data/anchor_marker_<id>.png")
    ap.add_argument("--pixels", type=int, default=1200, help="黑框邊長的像素數（越大印起來越清楚）")
    args = ap.parse_args()
    if args.out and len(args.id) > 1:
        print("[錯誤] --out 只能配一個編號")
        return 1
    for mid in args.id:
        if not 0 <= mid < 50:
            print(f"[錯誤] 編號 {mid} 不在 0~49")
            return 1
        out = Path(args.out) if args.out else config.DATA_DIR / f"anchor_marker_{mid}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), printable(mid, args.pixels))
        print(f"已存成 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
