"""
core/store/navigation.py

找貨的路徑規劃：店面平面圖（core/store/layout.py，單位 m）→ 佔用格點 → A* 最短路徑 → 拉直。

1. 格點：邊長 res（預設 0.05 m）的方格蓋住整張圖。格子中心在大廳或長廊裡面、而且離牆（大廳／長廊邊界，長廊
   入口的門除外）與貨架都至少 c = nav_clearance_m 才算「可走」——c 是推車中心到車身邊緣的距離，路徑是推車
   **中心**的軌跡，留 c 就不會擦到牆和貨架。
2. A*：8 方向，走直的代價 1、斜的 √2（單位：格），啟發函數用 octile 距離
       h(n) = Δ_max + (√2 − 1)·Δ_min，   Δ_max、Δ_min 是 n 到終點在 x、y 兩個方向格數差的大、小者，
   它不會高估真正的剩餘距離（admissible），所以找到的是格點上的最短路。斜走時兩個相鄰的直格都要可走（不切角）。
3. 拉直：格點路徑是鋸齒狀的，從起點開始，每次直接連到「看得到」（中間每一點都可走）的最遠那一格，
   剩下的轉折點就是要畫的路線。
4. 起點或終點不在可走區（例如推車貼著貨架、門口那一點在長廊邊上）：改用最近的可走格，原本的點仍放在路線
   頭尾。

推車位置每 0.5 秒更新一次（ui/workers.PosPusher），每次都從推車目前位置重新規劃，所以客人走偏了路線會跟著改。
格點 84 × 104 ≈ 8700 格，一次 A* 在 Pi 5 上約 10~30 ms。
"""

from __future__ import annotations

import heapq
import json
import math
from collections import deque
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

Point = Tuple[float, float]
_SQRT2 = math.sqrt(2.0)


class Planner:
    def __init__(self, lay: Dict, resolution: float = 0.05):
        self.res = float(resolution)
        self.clearance = float(lay.get("nav_clearance_m", 0.2))
        hall, cor = [float(v) for v in lay["hall"]], [float(v) for v in lay["corridor"]]
        self.x0 = min(hall[0], cor[0]) - self.res
        self.y0 = min(hall[2], cor[2]) - self.res
        x1 = max(hall[1], cor[1]) + self.res
        y1 = max(hall[3], cor[3]) + self.res
        self.nx = int(math.ceil((x1 - self.x0) / self.res))
        self.ny = int(math.ceil((y1 - self.y0) / self.res))
        xs = self.x0 + (np.arange(self.nx) + 0.5) * self.res
        ys = self.y0 + (np.arange(self.ny) + 0.5) * self.res
        X, Y = np.meshgrid(xs, ys)                      # [iy, ix]
        c = self.clearance

        def inside(r, mx0=c, mx1=c, my0=c, my1=c):
            return (X >= r[0] + mx0) & (X <= r[1] - mx1) & (Y >= r[2] + my0) & (Y <= r[3] - my1)

        # 大廳往內縮 c；它的前緣接長廊的那一段要打通（長廊的可走帶一路延伸進大廳）
        free = inside(hall) | inside(cor, my0=0.0, my1=-c)
        # 長廊入口是門：門外那一側不是牆，起點常落在 y ≈ 0
        free |= inside(cor, my0=-c, my1=c)
        for s in lay.get("shelves") or []:
            r = [float(v) for v in s["rect"]]
            free &= ~((X > r[0] - c) & (X < r[1] + c) & (Y > r[2] - c) & (Y < r[3] + c))
        self.free = free

    # ------------------------------------------------------------------
    def cell(self, p: Point) -> Tuple[int, int]:
        return (int(math.floor((p[1] - self.y0) / self.res)), int(math.floor((p[0] - self.x0) / self.res)))

    def center(self, c: Tuple[int, int]) -> Point:
        return (round(self.x0 + (c[1] + 0.5) * self.res, 3), round(self.y0 + (c[0] + 0.5) * self.res, 3))

    def is_free(self, c: Tuple[int, int]) -> bool:
        return 0 <= c[0] < self.ny and 0 <= c[1] < self.nx and bool(self.free[c])

    def nearest_free(self, c: Tuple[int, int]) -> Optional[Tuple[int, int]]:
        """廣度優先往外找最近的可走格；整張圖都沒有回 None。"""
        c = (min(max(c[0], 0), self.ny - 1), min(max(c[1], 0), self.nx - 1))
        if self.free[c]:
            return c
        seen = {c}
        q = deque([c])
        while q:
            cy, cx = q.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (cy + dy, cx + dx)
                if 0 <= n[0] < self.ny and 0 <= n[1] < self.nx and n not in seen:
                    if self.free[n]:
                        return n
                    seen.add(n)
                    q.append(n)
        return None

    def astar(self, a: Tuple[int, int], b: Tuple[int, int]) -> List[Tuple[int, int]]:
        def h(n):
            dy, dx = abs(n[0] - b[0]), abs(n[1] - b[1])
            return max(dy, dx) + (_SQRT2 - 1.0) * min(dy, dx)

        g = {a: 0.0}
        came: Dict[Tuple[int, int], Tuple[int, int]] = {}
        heap = [(h(a), 0.0, a)]
        closed = set()
        while heap:
            _f, gc, cur = heapq.heappop(heap)
            if cur in closed:
                continue
            if cur == b:
                path = [cur]
                while cur in came:
                    cur = came[cur]
                    path.append(cur)
                return path[::-1]
            closed.add(cur)
            cy, cx = cur
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    n = (cy + dy, cx + dx)
                    if not self.is_free(n) or n in closed:
                        continue
                    if dy and dx and not (self.is_free((cy + dy, cx)) and self.is_free((cy, cx + dx))):
                        continue                         # 不切角
                    ng = gc + (_SQRT2 if dy and dx else 1.0)
                    if ng < g.get(n, math.inf):
                        g[n] = ng
                        came[n] = cur
                        heapq.heappush(heap, (ng + h(n), ng, n))
        return []

    def visible(self, a: Tuple[int, int], b: Tuple[int, int]) -> bool:
        """a、b 兩格中心的連線上，每隔半格取一點都在可走格裡。"""
        pa, pb = self.center(a), self.center(b)
        n = max(1, int(math.ceil(math.hypot(pb[0] - pa[0], pb[1] - pa[1]) / (0.5 * self.res))))
        for k in range(n + 1):
            t = k / n
            if not self.is_free(self.cell((pa[0] + t * (pb[0] - pa[0]), pa[1] + t * (pb[1] - pa[1])))):
                return False
        return True

    def smooth(self, cells: Sequence[Tuple[int, int]]) -> List[Tuple[int, int]]:
        if len(cells) <= 2:
            return list(cells)
        out = [cells[0]]
        i = 0
        while i < len(cells) - 1:
            j = len(cells) - 1
            while j > i + 1 and not self.visible(cells[i], cells[j]):
                j -= 1
            out.append(cells[j])
            i = j
        return out

    def plan(self, start: Point, goal: Point) -> List[Point]:
        """推車中心從 start 走到 goal 的路線（m），頭尾是原本的兩點。走不到回 []。"""
        a, b = self.nearest_free(self.cell(start)), self.nearest_free(self.cell(goal))
        if a is None or b is None:
            return []
        cells = self.astar(a, b)
        if not cells:
            return []
        pts = [self.center(c) for c in self.smooth(cells)]
        s, g = (round(float(start[0]), 3), round(float(start[1]), 3)), (round(float(goal[0]), 3), round(float(goal[1]), 3))
        if math.dist(pts[0], s) > 1e-6:
            pts.insert(0, s)
        if math.dist(pts[-1], g) > 1e-6:
            pts.append(g)
        # 頭尾接上原本的點之後，緊鄰的格中心多半是多餘的轉折，能直接看到就拿掉
        if len(pts) >= 3 and self._seg_free(pts[0], pts[2]):
            pts.pop(1)
        if len(pts) >= 3 and self._seg_free(pts[-3], pts[-1]):
            pts.pop(-2)
        return pts

    def _seg_free(self, p: Point, q: Point) -> bool:
        n = max(1, int(math.ceil(math.dist(p, q) / (0.5 * self.res))))
        return all(self.is_free(self.cell((p[0] + k / n * (q[0] - p[0]), p[1] + k / n * (q[1] - p[1]))))
                   for k in range(n + 1))


_CACHE: Dict[str, Planner] = {}


def planner_for(lay: Dict) -> Planner:
    """同一張平面圖只建一次格點。"""
    key = json.dumps({k: lay.get(k) for k in ("hall", "corridor", "shelves", "nav_clearance_m")}, sort_keys=True)
    p = _CACHE.get(key)
    if p is None:
        p = _CACHE[key] = Planner(lay)
    return p


def path_length(pts: Sequence[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
