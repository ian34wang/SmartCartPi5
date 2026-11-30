"""
tools/check_ai_models.py

逐一試打這把 Gemini 金鑰能用的「聊天模型」：現在能不能用、能不能做工具呼叫（購物助理 Agent 必要）、
各花幾秒。只讀不寫：不改 config.json，最後印出建議的 ai.model／ai.fallback_models 與設定指令。

用法（在專案根目錄）：
    python3 -m tools.check_ai_models                   # 全部聊天模型各試一輪
    python3 -m tools.check_ai_models --filter flash    # 只試名稱含 flash 的
    python3 -m tools.check_ai_models --rounds 3        # 每個模型試 3 輪（看尖峰時段 503 的機率）

金鑰讀環境變數 GEMINI_API_KEY（跟 app 一樣）。每個模型每輪兩題：
    文字：「用一個詞回答：晴天的天空是什麼顏色？」有回文字就算過
    工具：給一個 get_price(name) 工具問「綠茶多少錢？」，模型真的呼叫了工具、回答裡有 300 才算過
SDK 的自動重試關掉、每題逾時 40 秒，看到的就是當下的真實狀況。
語音（tts）、圖片、音樂、轉錄、機器人、電腦操作、深度研究這些不是聊天模型，名單上有也直接跳過。
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from typing import Dict, List, Optional, Tuple

from core import config
from tools._common import pad

# 名稱含這些字的不是聊天用（或一題要跑好幾分鐘）：不試
# antigravity、omni：12-01 實測（付費方案、額度足夠時）一般聊天請求一律 400（不是給這種用法的）
SKIP_KEYWORDS = ("tts", "image", "banana", "lyria", "transcribe", "robotics", "computer-use",
                 "deep-research", "embedding", "imagen", "veo", "aqa", "antigravity", "omni")
TIMEOUT_MS = 40_000
TEXT_PROMPT = "用一個詞回答：晴天的天空是什麼顏色？"
TOOL_PROMPT = "綠茶多少錢？請用工具查，回答金額。"


def is_chat_model(name: str) -> bool:
    n = name.lower()
    return not any(k in n for k in SKIP_KEYWORDS)


def short(name: str) -> str:
    return name.split("/", 1)[-1]


def classify(exc: BaseException) -> str:
    """錯誤 → 簡短代號：404／503／429…（HTTP 狀態碼）、逾時、或例外類別名稱。"""
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return str(code)
    if "timeout" in type(exc).__name__.lower():
        return "逾時"
    return type(exc).__name__


def is_preview(name: str) -> bool:
    """預覽版（名稱有 preview）：可能隨時下架或改行為，展示用的機台不優先挑。"""
    return "preview" in name.lower()


def recommend(results: Dict[str, dict]) -> List[str]:
    """工具題有成功過的模型，依（成功率高 → 正式版優先 → 中位秒數短）排序。"""
    ok = [(m, r) for m, r in results.items() if r["tool_ok"] > 0]
    ok.sort(key=lambda mr: (-mr[1]["tool_ok"] / mr[1]["rounds"], is_preview(mr[0]), mr[1]["tool_sec"]))
    return [m for m, _ in ok]


def try_text(client, types, model: str) -> Tuple[str, float]:
    t0 = time.monotonic()
    try:
        resp = client.models.generate_content(model=model, contents=TEXT_PROMPT)
        return ("OK" if (resp.text or "").strip() else "空回答"), time.monotonic() - t0
    except Exception as exc:  # noqa: BLE001
        return classify(exc), time.monotonic() - t0


def try_tool(client, types, model: str) -> Tuple[str, float]:
    called: List[str] = []

    def get_price(name: str) -> dict:
        """查商品售價。name 是商品名稱，回傳新台幣售價。"""
        called.append(name)
        return {"name": name, "price": 300}

    cfg = types.GenerateContentConfig(
        tools=[get_price],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=3))
    t0 = time.monotonic()
    try:
        # 跟購物助理（ai/agent.py）一樣走對話 + 自動函式呼叫
        resp = client.chats.create(model=model, config=cfg).send_message(TOOL_PROMPT)
    except Exception as exc:  # noqa: BLE001
        return classify(exc), time.monotonic() - t0
    dt = time.monotonic() - t0
    if not called:
        return "沒呼叫工具", dt
    return ("OK" if "300" in (resp.text or "") else "答錯"), dt


def main() -> int:
    ap = argparse.ArgumentParser(description="逐一試打 Gemini 聊天模型（文字＋工具呼叫）")
    ap.add_argument("--filter", default="", help="只試名稱含這段文字的模型")
    ap.add_argument("--rounds", type=int, default=1, help="每個模型試幾輪（預設 1）")
    args = ap.parse_args()
    if args.rounds < 1:
        print("[錯誤] --rounds 至少 1", file=sys.stderr)
        return 1
    if not os.environ.get("GEMINI_API_KEY"):
        print("[錯誤] 沒有設定環境變數 GEMINI_API_KEY（寫在 ~/.bashrc 的話，開新終端機或 source ~/.bashrc）", file=sys.stderr)
        return 1
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        print("[錯誤] 沒裝 google-genai：pip install -U google-genai", file=sys.stderr)
        return 1

    client = genai.Client(http_options=types.HttpOptions(
        api_version="v1beta", timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))
    try:
        listed = [m.name for m in client.models.list() if "generateContent" in (m.supported_actions or [])]
    except Exception as exc:  # noqa: BLE001
        print(f"[錯誤] 讀不到模型清單（{classify(exc)}）：{str(exc)[:200]}", file=sys.stderr)
        return 1
    chat = [short(n) for n in listed if is_chat_model(n) and args.filter.lower() in n.lower()]
    skipped = [short(n) for n in listed if not is_chat_model(n)]
    ai_cfg = config.load().get("ai", {})
    current = ai_cfg.get("model")
    print(f"金鑰 {os.environ['GEMINI_API_KEY'][:6]}…：generateContent 模型 {len(listed)} 個，"
          f"聊天模型 {len(chat)} 個要試、{len(skipped)} 個跳過（語音／圖片／音樂…）。每個 {args.rounds} 輪。")
    print(f"目前 config.json：ai.model = {current or '（沒設）'}，fallback = {ai_cfg.get('fallback_models') or '（沒設）'}\n")

    w = max([len(m) for m in chat] + [10]) + 2
    print(pad("模型", w) + pad("文字", 14) + pad("工具呼叫", 14) + "工具秒數")
    results: Dict[str, dict] = {}
    try:
        for m in chat:
            texts, tools, secs = [], [], []
            for _ in range(args.rounds):
                t, _dt = try_text(client, types, m)
                k, dt = try_tool(client, types, m)
                texts.append(t)
                tools.append(k)
                if k == "OK":
                    secs.append(dt)
            r = {"rounds": args.rounds, "text_ok": texts.count("OK"), "tool_ok": tools.count("OK"),
                 "tool_sec": statistics.median(secs) if secs else 0.0, "texts": texts, "tools": tools}
            results[m] = r

            def cell(xs):
                return xs[0] if len(xs) == 1 else f"{xs.count('OK')}/{len(xs)} " + ",".join(sorted(set(xs) - {"OK"}))
            mark = "  ← 目前設定" if m == current else ""
            print(pad(m, w) + pad(cell(texts), 14) + pad(cell(tools), 14)
                  + (f"{r['tool_sec']:.1f} s" if secs else "-") + mark, flush=True)
    except KeyboardInterrupt:
        print("\n（中斷，下面用已經試完的結果）")

    best = recommend(results)
    print()
    if not best:
        print("沒有任何模型通過工具呼叫：購物助理現在用不了。錯誤多是 503 就晚點再跑；都是 404／403 要檢查金鑰。")
        return 1
    print("能當購物助理的（工具呼叫通過；依成功率 → 正式版優先 → 速度排序）：")
    for i, m in enumerate(best, 1):
        r = results[m]
        print(f"  {i}. {m}（工具 {r['tool_ok']}/{r['rounds']}，{r['tool_sec']:.1f} s）" + ("  預覽版" if is_preview(m) else ""))
    pick, fallback = best[0], best[1:3]
    if args.rounds == 1:
        print("（只試 1 輪：秒數差 1～2 秒多半是當下的網路與負載，尖峰時段用 --rounds 3 比較準）")
    print("\n建議設定（主模型 + 兩個備用；備用在主模型 503／404 時依序接手）：")
    print(f"python3 -c \"from core import config; config.update_section('ai', "
          f"{{'model': '{pick}', 'fallback_models': {fallback!r}}})\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
