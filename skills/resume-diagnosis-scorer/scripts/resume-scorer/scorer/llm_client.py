"""LLM 客户端：双协议（Anthropic /v1/messages + OpenAI /v1/chat/completions）适配层。

为什么需要这一层而不是直接 urllib：
1. 网关协议不统一 —— 实测 llmgateway 上 claude-* 只走 /v1/messages，
   gpt-*/glm-* 只走 /v1/chat/completions，走错端点直接 400
   （"模型未声明可承接的上游端点：declared=/v1/messages；caller_entry=/v1/chat/completions"）。
2. 温度不可控 —— claude-opus-5 只接受 temperature=1，传 0 直接 400
   （"Only temperature=1 is supported"）。所以"温度 0 保证确定性"这条老规矩
   在新模型上不成立，确定性必须靠**磁盘缓存**而不是靠采样参数。
3. 密钥不能泄漏 —— 所有异常信息在抛出前要抹掉 api_key。

配置优先级（后覆盖前）：
    ~/.resume_llm.env（RESUME_LLM_ENV_FILE 可改路径）  →  环境变量 RESUME_LLM_*  →  旧变量 LLM_API_BASE/LLM_API_KEY/LLM_MODEL

未配置任何密钥时 is_enabled() == False，调用方走离线启发式，链路不中断。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_FILE = Path(os.environ.get(
    "RESUME_LLM_ENV_FILE", Path.home() / ".resume_llm.env")).expanduser()
CACHE_DIR = Path(os.environ.get(
    "RESUME_LLM_CACHE_DIR", Path.home() / ".cache" / "resume-scorer" / "llm")).expanduser()
PROMPT_VERSION = "p2"          # prompt 改动必须改这个值，否则缓存会拿旧判定冒充新判定
DEFAULT_TIMEOUT = 90
MAX_CALLS_PER_RUN = int(os.environ.get("RESUME_LLM_MAX_CALLS", "24"))
# 回复为空/截断时加倍 max_tokens 重试的上限（思考 token 计入额度，见 chat 注释）
MAX_TOKENS_CEIL = 32000
_CALL_LOCK = threading.Lock()


# ---------------------------------------------------------------- 配置
@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    protocol: str = "auto"          # auto | anthropic | openai
    timeout: int = DEFAULT_TIMEOUT
    temperature: float | None = None  # None = 不传，交给模型默认
    thinking: str = "disabled"        # disabled | default（opus-5 默认开思考会把 max_tokens 吃光，返回空串）
    fallbacks: list[str] = field(default_factory=list)   # 主模型无可用上游时依次换用
    max_retries: int = 5            # 网关 503 常在 5–20 秒内自愈，重试次数给足
    retry_budget: float = 90.0      # 单次调用总等待上限（秒），防止网关全挂时无限重试
    protocol_cfg: str = ""          # 用户显式配置的协议；切换兜底模型时恢复它，而不是重置成 auto
    calls: int = 0                  # 本次进程内已发起次数（成本闸门）
    errors: list[str] = field(default_factory=list)

    @property
    def masked_key(self) -> str:
        k = self.api_key or ""
        return f"{k[:6]}…{k[-4:]}" if len(k) > 12 else "***"

    def resolved_protocol(self) -> str:
        """claude-* 走 messages，其余走 chat/completions（可用显式配置覆盖）。"""
        if self.protocol in ("anthropic", "openai"):
            return self.protocol
        m = self.model.lower()
        if m.startswith(("claude", "anthropic")):
            return "anthropic"
        return "openai"


def _config_file() -> Path:
    """配置路径每次现读环境变量——测试里会改 RESUME_LLM_ENV_FILE 来模拟「未配置」。"""
    return Path(os.environ.get("RESUME_LLM_ENV_FILE", str(CONFIG_FILE)))


def _read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            # shell 风格的引号：SKILL.md 示例写 KEY="..."，照抄曾报 unknown url type: "https
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[k.strip()] = v
    except OSError:
        pass
    return out


def load_config(require: bool = False) -> LLMConfig | None:
    """读取配置；缺关键项返回 None（require=True 时抛错，供 CLI --strict 用）。"""
    src = _read_env_file(_config_file())
    base = (os.environ.get("RESUME_LLM_BASE_URL") or src.get("RESUME_LLM_BASE_URL")
            or os.environ.get("LLM_API_BASE") or src.get("LLM_API_BASE") or "")
    key = (os.environ.get("RESUME_LLM_API_KEY") or src.get("RESUME_LLM_API_KEY")
           or os.environ.get("LLM_API_KEY") or src.get("LLM_API_KEY") or "")
    model = (os.environ.get("RESUME_LLM_MODEL") or src.get("RESUME_LLM_MODEL")
             or os.environ.get("LLM_MODEL") or src.get("LLM_MODEL") or "")
    if not (base and key and model):
        if require:
            raise RuntimeError("未配置 LLM：需要 RESUME_LLM_BASE_URL / RESUME_LLM_API_KEY / RESUME_LLM_MODEL")
        return None
    proto = os.environ.get("RESUME_LLM_PROTOCOL") or src.get("RESUME_LLM_PROTOCOL") or "auto"
    temp_raw = os.environ.get("RESUME_LLM_TEMPERATURE") or src.get("RESUME_LLM_TEMPERATURE")
    temp = float(temp_raw) if temp_raw not in (None, "", "auto") else None
    thinking = os.environ.get("RESUME_LLM_THINKING") or src.get("RESUME_LLM_THINKING") or "disabled"
    fb_raw = os.environ.get("RESUME_LLM_FALLBACKS") or src.get("RESUME_LLM_FALLBACKS") or ""
    fallbacks = [x.strip() for x in fb_raw.split(",") if x.strip()]
    retries_raw = os.environ.get("RESUME_LLM_RETRIES") or src.get("RESUME_LLM_RETRIES") or ""
    budget_raw = os.environ.get("RESUME_LLM_RETRY_BUDGET") or src.get("RESUME_LLM_RETRY_BUDGET") or ""
    return LLMConfig(base_url=base, api_key=key, model=model, protocol=proto, protocol_cfg=proto,
                     temperature=temp, thinking=thinking, fallbacks=fallbacks,
                     max_retries=int(retries_raw) if retries_raw.strip().isdigit() else 5,
                     retry_budget=float(budget_raw) if budget_raw.strip() else 90.0)


_CFG: LLMConfig | None = None
_CFG_LOADED = False


def get_config() -> LLMConfig | None:
    global _CFG, _CFG_LOADED
    if not _CFG_LOADED:
        _CFG = load_config()
        _CFG_LOADED = True
    return _CFG


def is_enabled() -> bool:
    return get_config() is not None


def reset_config() -> None:
    """测试用：强制下次重新读盘。"""
    global _CFG, _CFG_LOADED
    _CFG, _CFG_LOADED = None, False


# ---------------------------------------------------------------- 缓存
def _cache_key(cfg: LLMConfig, system: str, user: str, max_tokens: int) -> str:
    h = hashlib.sha256()
    for part in (PROMPT_VERSION, cfg.model, cfg.resolved_protocol(), system, user, str(max_tokens)):
        h.update(part.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:32]


def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def cache_read(key: str) -> str | None:
    p = _cache_path(key)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("content")
    except (OSError, ValueError):
        return None


def cache_write(key: str, content: str, meta: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_path(key).write_text(
            json.dumps({"content": content, "meta": meta}, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass


# ---------------------------------------------------------------- 传输
class LLMError(RuntimeError):
    pass


def _scrub(text: str, cfg: LLMConfig) -> str:
    """异常信息里抹掉密钥，并压成一句人话（报告会展示这段，不能塞原始 JSON）。"""
    if cfg.api_key:
        text = text.replace(cfg.api_key, "sk-***")
    text = text.replace("\n", " ")
    if "no_available_providers" in text:
        return "网关暂无可用上游（503）"
    if "rate" in text.lower() and "limit" in text.lower():
        return "触发限流（429）"
    if "temperature" in text.lower():
        return "模型不接受该温度参数"
    m = re.match(r"(HTTP \d{3})", text)
    if m:
        return m.group(1)
    return text[:80]


def _backoff(attempt: int) -> float:
    """指数退避：2/4/8/16/20/20…秒。网关 503 多为秒级抖动，等一等往往就通了。"""
    return min(2.0 * (2 ** attempt), 20.0)


def _post(cfg: LLMConfig, system: str, user: str, max_tokens: int) -> tuple[str, dict]:
    import urllib.error
    import urllib.parse
    import urllib.request

    proto = cfg.resolved_protocol()
    base = cfg.base_url.rstrip("/")
    base = base.removesuffix("/v1")

    if proto == "anthropic":
        url = base + "/v1/messages"
        body: dict = {"model": cfg.model, "max_tokens": max_tokens,
                      "system": system, "messages": [{"role": "user", "content": user}]}
        # opus-5 默认开扩展思考：思考 token 计入 max_tokens，输出 3000 上限时正文会是空串。
        # 抽取类任务不需要思考链，关掉可省 90% token 并避免空回复。
        if cfg.thinking == "disabled":
            body["thinking"] = {"type": "disabled"}
        headers = {"Content-Type": "application/json", "x-api-key": cfg.api_key,
                   "anthropic-version": "2023-06-01"}
    else:
        url = base + "/v1/chat/completions"
        body = {"model": cfg.model, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}]}
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {cfg.api_key}"}
    if cfg.temperature is not None:
        body["temperature"] = cfg.temperature

    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ValueError(f"unsupported LLM endpoint scheme: {url!r}")
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:  # nosemgrep: dynamic-urllib-use-detected — 上方已强制 http/https scheme
        raw = json.loads(resp.read())

    if proto == "anthropic":
        content = "".join(b.get("text", "") for b in raw.get("content", []) if b.get("type") == "text")
        usage = raw.get("usage", {})
    else:
        content = raw["choices"][0]["message"]["content"]
        usage = raw.get("usage", {})
    return content, usage


def chat(system: str, user: str, max_tokens: int = 900, use_cache: bool = True,
         validate=None) -> str:
    """发一次对话请求；带缓存、重试、协议回退。失败抛 LLMError。

    ``validate``：可选的完整性检查（如「能解析成 JSON」）。不通过的回复不写缓存、
    不返回，按「额度被思考挤占」加倍 max_tokens 重试。2026-11-16 实测：llmgateway
    忽略 ``thinking: disabled``，思考 token 计入 max_tokens，正文在中途被截断，
    stop_reason 却报 end_turn；截断稿一旦进缓存，之后每次重跑都读到同一份坏稿。
    """
    import urllib.error

    cfg = get_config()
    if cfg is None:
        raise LLMError("未配置 LLM")
    if cfg.calls >= MAX_CALLS_PER_RUN:
        raise LLMError(f"本次运行 LLM 调用次数已达上限 {MAX_CALLS_PER_RUN}")

    key = _cache_key(cfg, system, user, max_tokens)
    if use_cache:
        hit = cache_read(key)
        if hit is not None and (validate is None or validate(hit)):
            return hit

    last_err = ""
    tokens = max_tokens
    t0 = time.time()
    for attempt in range(cfg.max_retries + 1):
        with _CALL_LOCK:
            cfg.calls += 1
        try:
            content, usage = _post(cfg, system, user, tokens)
            if not (content or "").strip():
                # 空正文：多半是思考 token 吃满了额度。加倍额度重试，绝不缓存空结果。
                last_err = f"空回复（max_tokens={tokens}，usage={usage}）"
                if tokens < MAX_TOKENS_CEIL and attempt < cfg.max_retries:
                    tokens = min(tokens * 2, MAX_TOKENS_CEIL)
                    continue
                break
            if validate is not None and not validate(content):
                # 正文不完整（截断）：同上，多半是思考挤占额度。加倍重试，绝不缓存坏稿。
                last_err = f"回复不完整（max_tokens={tokens}，正文 {len(content)} 字）"
                if tokens < MAX_TOKENS_CEIL and attempt < cfg.max_retries:
                    tokens = min(tokens * 2, MAX_TOKENS_CEIL)
                    continue
                break
            if use_cache:
                cache_write(key, content, {"model": cfg.model, "usage": usage, "proto": cfg.resolved_protocol()})
            return content
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")
            except Exception:  # noqa: BLE001, S110
                pass
            last_err = f"HTTP {e.code}: {detail[:400]}"
            # 温度参数不被支持 → 去掉温度重试（claude-opus-5 只收 temperature=1）
            if e.code == 400 and "temperature" in detail.lower() and cfg.temperature is not None:
                cfg.temperature = None
                continue
            # 网关无可用上游 / nginx 503 / 上游推理超时 504 → 先等，再轮换模型。
            # 教训：这里曾经是「立刻 pop 兜底模型」，三个模型在 1 秒内被烧光，
            # 而 nginx 503 通常 5–20 秒自愈——必须退避等待，否则瞬时抖动=整层失败。
            # 504 是确定性超时（同一 payload 重试必然再超时），必须换更快的兜底模型，
            # 只 sleep 重试在 2026-11-11 回归中连续烧光 4 分半仍全败。
            # 403 额度不足（2026-11-29 实测 claude-opus-5-5 烧光额度返回 403 permission_error）：
            # 确定性故障，退避重试只烧时间——跳过 sleep 直接轮换兜底模型。
            _deterministic = e.code in (403, 504) or "no_available_providers" in detail
            if e.code in (502, 503, 504) or "no_available_providers" in detail:
                if not _deterministic and time.time() - t0 + _backoff(attempt) > cfg.retry_budget:
                    break
                if not _deterministic:
                    time.sleep(_backoff(attempt))
                if attempt >= 1 and cfg.fallbacks:
                    cfg.fallbacks.append(cfg.model)      # 轮转：不永久丢主模型
                    cfg.model = cfg.fallbacks.pop(0)
                    # 恢复用户显式配置的协议（v3.6.8）：旧实现重置成 auto，按模型名前缀猜，
                    # glm-5.3-claude 在 llmgateway 只登记 /v1/messages，被猜成 chat/completions 先吃一次 400
                    cfg.protocol = cfg.protocol_cfg or "auto"
                continue
            # 端点走错 → 自动翻转协议重试
            if e.code == 400 and "未声明可承接的上游端点" in detail:
                cfg.protocol = "openai" if cfg.resolved_protocol() == "anthropic" else "anthropic"
                continue
            if e.code in (429, 500) and attempt < cfg.max_retries:
                time.sleep(_backoff(attempt))
                continue
            break
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            if attempt < cfg.max_retries and time.time() - t0 < cfg.retry_budget:
                time.sleep(_backoff(attempt))
                continue
            break

    msg = _scrub(last_err, cfg)
    cfg.errors.append(msg)
    raise LLMError(msg)


# ---------------------------------------------------------------- JSON 提取
_FENCE_RE = re.compile(r"```(?:json)?\s*(.+?)\s*```", re.DOTALL)


def extract_json(text: str) -> dict:
    """从模型回复里抠出 JSON 对象；容忍 ```json 围栏与前后废话。"""
    if not text:
        raise LLMError("空回复")
    m = _FENCE_RE.search(text)
    cand = m.group(1) if m else text
    try:
        obj = json.loads(cand)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    # 退化为「第一个平衡花括号」
    depth, start = 0, -1
    for i, ch in enumerate(cand):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    obj = json.loads(cand[start:i + 1])
                    if isinstance(obj, dict):
                        return obj
                except ValueError:
                    start = -1
    raise LLMError(f"无法解析 JSON：{text[:160]}")


def _json_ok(text: str) -> bool:
    try:
        extract_json(text)
        return True
    except LLMError:
        return False


def chat_json(system: str, user: str, max_tokens: int = 900, use_cache: bool = True,
              check=None) -> dict:
    """``check``（v3.7.5）：可选的结构校验 ``dict -> bool``。

    只验「能解析」挡不住截断在字段边界的回复（`lines` 只剩前几行、缺 `summary`），
    这类回复与截断同样处理：不写缓存、加倍额度重试。
    """
    def _ok(text: str) -> bool:
        try:
            obj = extract_json(text)
        except LLMError:
            return False
        return check is None or bool(check(obj))

    return extract_json(chat(system, user, max_tokens=max_tokens, use_cache=use_cache,
                             validate=_ok))


def stats() -> dict:
    cfg = get_config()
    if cfg is None:
        return {"enabled": False}
    return {"enabled": True, "model": cfg.model, "protocol": cfg.resolved_protocol(),
            "calls": cfg.calls, "errors": list(cfg.errors), "prompt_version": PROMPT_VERSION}


if __name__ == "__main__":   # 自检：python -m scorer.llm_client
    c = load_config()
    if c is None:
        print("✗ 未配置")
        raise SystemExit(1)
    print(f"✓ 配置：{c.model} @ {c.base_url}  协议={c.resolved_protocol()}  key={c.masked_key}")
    out = chat_json("只输出 JSON。", '输出 {"ok": true, "echo": "ping"}', max_tokens=60)
    print("✓ 调用：", out)
    print("✓ 状态：", stats())
