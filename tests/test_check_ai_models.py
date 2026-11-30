"""tools/check_ai_models.py 的離線測試：把 genai.Client 換成假的，模擬各種模型狀況（不連網、不用金鑰）。

    python3 tests/test_check_ai_models.py
"""
import contextlib
import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google import genai  # noqa: E402

from tools import check_ai_models as cam  # noqa: E402

FAILURES = []


def check(cond, label, extra=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}" + ("" if cond else f"  {extra}"))
    if not cond:
        FAILURES.append(label)


class _Err(Exception):
    def __init__(self, code):
        super().__init__(f"{code} error")
        self.code = code


class ReadTimeout(Exception):
    pass


# 每個模型的行為：text / tool 各是 "ok"、HTTP 碼、"timeout"、"no_call"（不叫工具）、"wrong"（叫了但答錯）
PLAN = {
    "gemini-a-flash": ("ok", "ok"),
    "gemini-b-lite": ("ok", "ok"),
    "gemini-c-busy": (503, 503),
    "gemini-d-gone": (404, 404),
    "gemma-e": ("ok", "no_call"),
    "gemini-f-wrong": ("ok", "wrong"),
    "gemini-g-slow": ("timeout", "timeout"),
    "gemini-h-preview": ("ok", "ok"),
}
SEC = {"gemini-a-flash": 2.3, "gemini-b-lite": 1.8, "gemini-h-preview": 0.5}   # 工具題花的秒數
LISTED = [f"models/{m}" for m in PLAN] + ["models/gemini-x-flash-tts", "models/gemini-x-flash-image",
                                         "models/lyria-3.5", "models/deep-research-preview-04-2026",
                                         "models/antigravity-preview-latest", "models/gemini-omni-1.2-flash"]
CALLS = []
CLOCK = [0.0]


class _Models:
    def list(self):
        return [SimpleNamespace(name=n, supported_actions=["generateContent"]) for n in LISTED] + \
               [SimpleNamespace(name="models/text-embedding-9", supported_actions=["embedContent"])]

    def generate_content(self, model, contents, config=None):
        CALLS.append(model)
        text_act, tool_act = PLAN[model]
        act = tool_act if config is not None else text_act
        if isinstance(act, int):
            raise _Err(act)
        if act == "timeout":
            raise ReadTimeout()
        if config is None:
            return SimpleNamespace(text="藍色")
        if act == "no_call":
            return SimpleNamespace(text="大概 300 元吧")
        CLOCK[0] += SEC.get(model, 1.0)
        out = config.tools[0]("綠茶")          # 模擬 SDK 自動函式呼叫：真的執行工具
        return SimpleNamespace(text=f"綠茶 ${out['price'] if act == 'ok' else 99}")


class _FakeClient:
    def __init__(self, http_options=None, **_):
        self.http_options = http_options
        self.models = _Models()
        models = self.models
        self.chats = SimpleNamespace(create=lambda model, config=None: SimpleNamespace(
            send_message=lambda text: models.generate_content(model=model, contents=text, config=config)))


def run(argv, cfg_ai):
    genai.Client = _FakeClient
    cam.time.monotonic = lambda: CLOCK[0]
    cam.config.load = lambda: {"ai": cfg_ai}
    sys.argv = ["check_ai_models"] + argv
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cam.main()
    return code, buf.getvalue()


os.environ["GEMINI_API_KEY"] = "AIzaTEST-not-real"
print("\n[1] 篩選與分類")
check(cam.is_chat_model("models/gemini-3.5-flash") and not cam.is_chat_model("models/gemini-3.8-flash-tts")
      and not cam.is_chat_model("models/nano-banana-pro-preview") and not cam.is_chat_model("models/deep-research-preview-04-2026"),
      "聊天模型保留；語音、圖片、深度研究跳過")
check(cam.classify(_Err(503)) == "503" and cam.classify(ReadTimeout()) == "逾時" and cam.classify(ValueError()) == "ValueError",
      "錯誤分類：HTTP 碼、逾時、其他例外名稱")

print("\n[2] 整批試打")
code, out = run([], {"model": "gemini-b-lite", "fallback_models": ["gemini-c-busy"]})
rows = {line.split()[0]: line for line in out.splitlines() if line.startswith("gemini") or line.startswith("gemma")}
check(code == 0 and set(rows) == set(PLAN), "8 個聊天模型都試了、6 個非聊天的沒試", (code, list(rows)))
check(not any(k in "".join(CALLS) for k in ("tts", "deep-research", "antigravity", "omni")), "跳過的模型一次都沒打", CALLS)
check(" OK " in rows["gemini-a-flash"] and "503" in rows["gemini-c-busy"] and "404" in rows["gemini-d-gone"]
      and "沒呼叫工具" in rows["gemma-e"] and "答錯" in rows["gemini-f-wrong"] and "逾時" in rows["gemini-g-slow"],
      "每個模型的結果欄對", "\n".join(rows.values()))
check("← 目前設定" in rows["gemini-b-lite"], "標出目前 config 的模型")
check("AIzaTE…" in out and "AIzaTEST-not-real" not in out, "金鑰只印前 6 碼")
order = [line.split(". ", 1)[1].split("（")[0] for line in out.splitlines() if line.startswith("  ") and ". " in line]
check(order == ["gemini-b-lite", "gemini-a-flash", "gemini-h-preview"],
      "排序：正式版優先，再比原始秒數（1.8 s 排在 2.3 s 前面，不四捨五入）；預覽版最快也排後面", order)
check("gemini-h-preview（工具 1/1，0.5 s）  預覽版" in out, "預覽版有標示", out)
check("'model': 'gemini-b-lite', 'fallback_models': ['gemini-a-flash', 'gemini-h-preview']" in out,
      "建議指令照排序：主模型 + 兩個備用", out[-400:])

print("\n[3] 多輪與篩選")
CALLS.clear()
code, out = run(["--filter", "flash", "--rounds", "2"], {})
check(code == 0 and set(CALLS) == {"gemini-a-flash"} and len(CALLS) == 4 and "只試 1 輪" not in out, "--filter flash 只試名稱含 flash 的、2 輪 × 2 題", CALLS)
check("2/2" in out, "多輪顯示成功次數", out)

print("\n[4] 全部不能用、沒有金鑰")
PLAN_OK = dict(PLAN)
for k in PLAN:
    PLAN[k] = (503, 503)
code, out = run([], {})
check(code == 1 and "沒有任何模型通過工具呼叫" in out, "全部 503：講清楚、回傳 1", out[-200:])
PLAN.update(PLAN_OK)
del os.environ["GEMINI_API_KEY"]
code, out = run([], {})
check(code == 1 and "GEMINI_API_KEY" in out, "沒有金鑰：直接報錯", out)

print("\n" + "=" * 50)
print("全部通過" if not FAILURES else f"{len(FAILURES)} 項失敗：" + "、".join(FAILURES))
sys.exit(1 if FAILURES else 0)
