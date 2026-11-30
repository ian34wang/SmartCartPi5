"""AI 購物助理（Agent）：Gemini + 工具呼叫。

模型在一個迴圈裡自己決定要呼叫哪些工具、看結果再決定下一步，直到能回答為止：

    a_t = LLM(s_t)；a_t 是工具呼叫 → o_t = tool(a_t)，s_{t+1} = s_t ∪ {a_t, o_t}；a_t 是文字 → 結束

迴圈交給 google-genai 的自動函式呼叫（automatic function calling）：工具就是一般 Python 函式，
SDK 用型別註記和 docstring 產生工具說明，模型要呼叫時 SDK 直接執行、把結果送回去，最多 max_tool_calls 次。
同一次購物的對話記在 chat 裡（多輪），換下一位顧客就 reset()。

工具由呼叫端（ui/bridge.py）提供：搜商品、看購物狀態、看優惠、加進清單、開始導航。購物車與結帳不給 AI 碰。

API key：環境變數 GEMINI_API_KEY（不要寫進 config.json 或 git）。模型名稱：config.json 的 ai.model。
沒有 key、沒裝套件、連不上網路都丟 AgentError（附原因），不會假裝有回答。

伺服器忙（503）、額度暫時用完（429）、模型不能用（404）時：
  1. SDK 自己重試（HttpRetryOptions，最多 3 次、指數退避）；
  2. 還是不行就換 ai.fallback_models 裡的下一個模型（帶著原本的對話紀錄）重問；
     但這一題如果已經做過會改東西的工具（加清單、導航），就不重問，免得做兩次。
"""

from __future__ import annotations

import functools
import os
from typing import Callable, Iterable, List, Optional

# 12-01 在 Pi 上實測（免費金鑰）：2.5 系列 404（已停止提供）、3.x Flash 尖峰時段 503、3.5-flash-lite 正常
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-3.1-flash-lite")
DEFAULT_MAX_TOOL_CALLS = 8
_RETRY_STATUS = [429, 500, 503, 504]
_LIST_MODELS_CMD = ("python3 -c \"from google import genai; from google.genai import types; "
                    "c = genai.Client(http_options=types.HttpOptions(api_version='v1beta')); "
                    "[print(m.name) for m in c.models.list() if 'generateContent' in (m.supported_actions or [])]\"")

SYSTEM_PROMPT = """你是「智慧購物車」上的購物助理，顧客正推著購物車在店裡。用繁體中文回答，口語、簡短（大約 150 字內）。

你能做的事：
- 用 search_products 查店裡的商品（名稱、價格、貨架位置、健康護照警告、折扣）。只推薦查得到的商品，不要編造商品或價格。
- 用 get_shopping_status 看顧客的購物車、購物清單、預算、健康設定（過敏原、飲食、宗教），以及差一點就能用的優惠。
- 用 get_promotions 看店裡進行中的優惠活動。
- 顧客要你準備、加入或同意時，用 add_to_shopping_list 把商品加進購物清單；顧客要去拿某樣商品時，用 start_navigation 開始導航。
- 食譜、商品怎麼用、使用情境的解決方案、檢查購物內容（有沒有漏買、有沒有跟健康設定衝突、有沒有更划算的組合或滿額）。

規則：
- 推薦前先確認健康設定；有衝突的商品不要推薦，顧客自己問到時要明確提醒。
- 你不能修改購物車、不能結帳或付款；顧客要放進車就請他刷條碼。
- 價格用新台幣，寫成 $120。提到商品時用店裡的完整名稱。
- 畫面會顯示 Markdown：可以用 **粗體**、條列（每項一行）、簡單表格；不要用圖片和連結。"""


class AgentError(RuntimeError):
    pass


class ShoppingAgent:
    def __init__(self, tools: List[Callable], model: str = DEFAULT_MODEL,
                 max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS, system_prompt: str = SYSTEM_PROMPT,
                 fallback_models: Iterable[str] = DEFAULT_FALLBACK_MODELS, mutating: Iterable[str] = ()):
        self._mutating = set(mutating)
        self._side_effect = False                # 這一題做過會改東西的工具了嗎
        self._tools = [self._watch(f) for f in tools]
        self.models = list(dict.fromkeys([model, *fallback_models]))
        self._model_idx = 0
        self._max_calls = max_tool_calls
        self._prompt = system_prompt
        self._chat = None
        self._client = None

    @property
    def model(self) -> str:
        return self.models[self._model_idx]

    def _watch(self, fn: Callable) -> Callable:
        """包一層記錄「改東西的工具被呼叫過」；functools.wraps 保留名稱、型別、docstring（SDK 靠這些產生工具說明）。"""
        if fn.__name__ not in self._mutating:
            return fn

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            self._side_effect = True
            return fn(*args, **kwargs)
        return wrapper

    def reset(self) -> None:
        """換下一位顧客：對話從頭開始（模型也回到第一順位）。"""
        self._chat = None
        self._model_idx = 0

    def _new_chat(self, history=None):
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise AgentError("沒有設定 GEMINI_API_KEY：啟動前先 export GEMINI_API_KEY=你的金鑰（Google AI Studio 申請）")
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            raise AgentError("沒裝 google-genai：pip install google-genai") from None
        # 要把 Client 存起來：genai.Client 被回收時（__del__）會關掉底下的連線，
        # 只留 chat 的話下一次送出就是「Cannot send a request, as the client has been closed」
        if self._client is None:
            # api_version 寫死 v1beta：models.list 列出來的模型是 v1beta 的；3.x 版 SDK 預設改成 v1，清單上的模型會 404
            self._client = genai.Client(api_key=key, http_options=types.HttpOptions(
                api_version="v1beta", retry_options=types.HttpRetryOptions(attempts=3, initial_delay=1.0, max_delay=8.0,
                                                     http_status_codes=_RETRY_STATUS)))
        return self._client.chats.create(model=self.model, history=history, config=types.GenerateContentConfig(
            system_instruction=self._prompt,
            tools=self._tools,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=self._max_calls),
        ))

    def ask(self, text: str) -> str:
        """問一句，回傳 AI 的回答（會花幾秒，不要在 UI 執行緒呼叫）。"""
        if self._chat is None:
            self._chat = self._new_chat()
        self._side_effect = False
        tried = []
        while True:
            try:
                resp = self._chat.send_message(text)
                break
            except AgentError:
                raise
            except Exception as exc:  # noqa: BLE001 — 網路、金鑰、額度……都轉成看得懂的訊息
                code = getattr(exc, "code", None)
                tried.append(self.model)
                # 忙碌（5xx、429）或這個模型不能用（404）→ 換下一個；404 時模型根本沒跑，一定沒改過東西
                switch = code in _RETRY_STATUS or code == 404
                if switch and not self._side_effect and self._model_idx + 1 < len(self.models):
                    history = self._chat.get_history()
                    self._model_idx += 1               # 換下一個模型，帶著對話紀錄重問
                    self._chat = self._new_chat(history=history)
                    continue
                raise AgentError(self._explain(exc, code, tried)) from exc
        answer: Optional[str] = (resp.text or "").strip() if resp is not None else ""
        if not answer:
            raise AgentError("AI 沒有回答（可能是工具呼叫次數用完或內容被擋），換個問法再試一次")
        return answer

    def _explain(self, exc: Exception, code, tried: List[str]) -> str:
        models = "、".join(tried)
        if code == 503 or code == 500 or code == 504:
            return f"Gemini 伺服器忙碌（{code}），試過 {models} 都一樣；通常過一下就好，稍等再問"
        if code == 429:
            return f"Gemini 額度暫時用完（429，{models}）；等一分鐘再問，或到 Google AI Studio 看用量"
        if code == 404:
            return (f"模型 {models} 都不能用（404：{str(exc)[:120]}）。列出可以用的：{_LIST_MODELS_CMD}，"
                    "再寫進 config.json 的 ai.model")
        if code in (400, 401, 403):
            return f"Gemini 拒絕請求（{code}）：金鑰錯了或沒有權限？{str(exc)[:120]}"
        return f"AI 服務出錯：{type(exc).__name__}: {str(exc)[:200]}"
