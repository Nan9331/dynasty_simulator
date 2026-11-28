"""
DeepSeek API 客户端封装

利用 OpenAI 兼容格式调用 DeepSeek API。
支持 JSON 模式输出、自动重试、健壮的 JSON 修复、成本追踪。

参考文档：https://api-docs.deepseek.com/guides/json_mode
JSON Output 三要素：
1. response_format = {"type": "json_object"}
2. prompt 中包含 "json" 一词并给出示例
3. max_tokens 设置足够大，防止 JSON 被截断

关键发现：frequency_penalty > 0 会导致 DeepSeek 在长 JSON 中
逐渐不愿输出引号（"），因为引号在 JSON 中大量重复被惩罚。
因此 JSON 模式下 frequency_penalty 必须设为 0。
"""

import json
import re
import time
import os
import logging

import httpx


_log = logging.getLogger(__name__)

# ═══════════════════════════════════════════
# 传输层超时 / SDK 重试（P0-1）
# ═══════════════════════════════════════════
# 背景：OpenAI SDK 默认 timeout 可挂到 600s，历史上出现过单次调用 31 分钟的极端尾部延迟。
# 应用层的内容重试（_call_api 内的 max_retries）只处理解析/内容问题，
# 传输层错误（连接、读超时、5xx）必须由 SDK 自己的 timeout + max_retries 兜住。
# 参考：044415c（引入）→ a4aa6c9（被日志迁移提交误删）→ Gate 2 恢复。
HTTP_TIMEOUT_CONNECT = 10.0   # TCP 连接建立
HTTP_TIMEOUT_READ = 120.0     # 等待/读取响应（正常主叙事 40-90s，留足余量）
HTTP_TIMEOUT_WRITE = 10.0     # 发送请求体
HTTP_TIMEOUT_POOL = 10.0      # 连接池取连接
SDK_MAX_RETRIES = 2           # SDK 传输层重试次数（指数退避）


def _cfg_number(value, default, cast):
    """从配置读取数值，缺失/类型错误时回退默认值。"""
    if value is None:
        return default
    try:
        return cast(value)
    except (TypeError, ValueError):
        return default


def build_client_kwargs(api_config: dict, provider: str, provider_config: dict,
                        api_key: str, debug: bool = False) -> dict:
    """从 config.yaml 的 api 段构造 DeepSeekClient 参数（CLI 与 Web 共用）。

    历史问题：这些生成参数与重试配置只在 CLI 传入，Web 端被忽略——
    线上改 config.yaml 实际不生效。统一走这里，避免两份配置逻辑漂移。
    """
    api_config = api_config or {}
    provider_config = provider_config or {}
    return {
        "api_key": api_key,
        "base_url": provider_config.get("base_url", "https://api.deepseek.com"),
        "model_chat": provider_config.get("model_chat", "deepseek-chat"),
        "model_reasoner": provider_config.get("model_reasoner", "deepseek-reasoner"),
        "debug": bool(debug),
        "provider": provider,
        "narrative_temperature": _cfg_number(api_config.get("narrative_temperature"), 0.85, float),
        "narrative_max_tokens": _cfg_number(api_config.get("narrative_max_tokens"), 12288, int),
        "npc_temperature": _cfg_number(api_config.get("npc_temperature"), 0.9, float),
        "npc_max_tokens": _cfg_number(api_config.get("npc_max_tokens"), 4096, int),
        "frequency_penalty": _cfg_number(api_config.get("frequency_penalty"), 0.0, float),
        "max_retries": _cfg_number(api_config.get("max_retries"), 3, int),
        "retry_delay": _cfg_number(api_config.get("retry_delay_seconds"), 1.0, float),
    }

from typing import Optional
from dataclasses import dataclass, field
from openai import OpenAI


# ═══════════════════════════════════════════
# Phase 3-B Week 5: 分类型成本追踪
# ═══════════════════════════════════════════

@dataclass
class CostRecord:
    """单次 API 调用的成本记录"""
    turn: int = 0
    call_type: str = "narrative"   # narrative/npc_action/reasoning/init/succession/npc_gen/correction
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    cost_rmb: float = 0.0
    model: str = "deepseek-chat"
    timestamp: float = 0.0


class CostTracker:
    """
    分类型成本追踪器。
    
    记录每次 API 调用的类型和 token 用量，
    支持按类型汇总、按回合汇总、趋势分析。
    支持多 API 提供商的不同定价。
    """
    
    # 各提供商定价（每百万 tokens，统一折算为人民币 ¥）
    PRICING = {
        "deepseek": {
            "cache_hit": 0.2,       # ¥0.2/M tokens
            "cache_miss": 2.0,      # ¥2/M tokens
            "output": 3.0,          # ¥3/M tokens
        },
        "fireworks": {
            # $0.28/1M cached, $0.56/1M input, $1.68/1M output × 汇率 7.2
            "cache_hit": 2.016,     # ¥2.016/M tokens
            "cache_miss": 4.032,    # ¥4.032/M tokens
            "output": 12.096,       # ¥12.096/M tokens
        },
    }
    
    def __init__(self, provider: str = "deepseek"):
        self.records: list[CostRecord] = []
        self._current_turn: int = 0
        self.provider = provider
        pricing = self.PRICING.get(provider, self.PRICING["deepseek"])
        self.PRICE_CACHE_HIT = pricing["cache_hit"]
        self.PRICE_CACHE_MISS = pricing["cache_miss"]
        self.PRICE_OUTPUT = pricing["output"]
    
    def set_turn(self, turn: int):
        """设置当前回合号（供记录使用）"""
        self._current_turn = turn
    
    def record(self, call_type: str, usage, model: str = "deepseek-chat"):
        """
        记录一次 API 调用。
        
        Args:
            call_type: 调用类型
            usage: API response.usage 对象
            model: 使用的模型
        """
        input_t = usage.prompt_tokens
        output_t = usage.completion_tokens
        cache_hit = getattr(usage, 'prompt_cache_hit_tokens', 0) or 0
        cache_miss = getattr(usage, 'prompt_cache_miss_tokens', 0) or 0
        
        # 计算成本（V3.2: chat 和 reasoner 定价相同）
        cost = (cache_hit * self.PRICE_CACHE_HIT / 1e6 +
                cache_miss * self.PRICE_CACHE_MISS / 1e6 +
                output_t * self.PRICE_OUTPUT / 1e6)
        
        record = CostRecord(
            turn=self._current_turn,
            call_type=call_type,
            input_tokens=input_t,
            output_tokens=output_t,
            cache_hit_tokens=cache_hit,
            cache_miss_tokens=cache_miss,
            cost_rmb=cost,
            model=model,
            timestamp=time.time(),
        )
        self.records.append(record)
        return record
    
    def get_turn_cost(self, turn: int) -> float:
        """获取某回合总成本（¥）"""
        return sum(r.cost_rmb for r in self.records if r.turn == turn)
    
    def get_session_summary(self) -> dict:
        """获取会话级成本汇总"""
        if not self.records:
            return {
                "total_cost": 0, "total_calls": 0,
                "avg_cost_per_turn": 0, "by_type": {},
                "cache_hit_rate": "0.0%",
                "total_input_tokens": 0, "total_output_tokens": 0,
            }
        
        total_cost = sum(r.cost_rmb for r in self.records)
        total_calls = len(self.records)
        total_input = sum(r.input_tokens for r in self.records)
        total_output = sum(r.output_tokens for r in self.records)
        total_cache_hit = sum(r.cache_hit_tokens for r in self.records)
        
        # 按类型汇总
        by_type = {}
        for r in self.records:
            if r.call_type not in by_type:
                by_type[r.call_type] = {"calls": 0, "cost": 0.0, "tokens": 0}
            by_type[r.call_type]["calls"] += 1
            by_type[r.call_type]["cost"] += r.cost_rmb
            by_type[r.call_type]["tokens"] += r.input_tokens + r.output_tokens
        
        # 回合数
        turns = set(r.turn for r in self.records if r.turn > 0)
        num_turns = max(1, len(turns))
        
        # 按回合成本趋势（最近10回合）
        turn_costs = {}
        for r in self.records:
            if r.turn > 0:
                turn_costs.setdefault(r.turn, 0.0)
                turn_costs[r.turn] += r.cost_rmb
        recent_turns = sorted(turn_costs.keys())[-10:]
        turn_trend = [(t, turn_costs[t]) for t in recent_turns]
        
        return {
            "total_cost": total_cost,
            "total_calls": total_calls,
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "avg_cost_per_turn": total_cost / num_turns,
            "by_type": by_type,
            "cache_hit_rate": f"{total_cache_hit / max(1, total_input) * 100:.1f}%",
            "num_turns": num_turns,
            "turn_trend": turn_trend,
        }


# ═══════════════════════════════════════════
# JSON 修复工具
# ═══════════════════════════════════════════

def _remove_degenerated_content(text: str) -> str:
    """
    检测并移除 DeepSeek 退化输出（重复逗号、换行、制表符等垃圾）。
    """
    # 连续重复中文标点（3个以上）
    text = re.sub(r'([\uff0c\u3001\u3002\uff1b\uff01\uff1f])\1{2,}', r'\1', text)
    # 混合空白字符块（\n \r \t 空格 超过5个）
    text = re.sub(r'[\n\r\t ]{5,}', ' ', text)
    return text


def _remove_line_comments(text: str) -> str:
    """移除不在字符串内的 // 注释"""
    result = []
    in_string = False
    escape = False
    i = 0
    while i < len(text):
        ch = text[i]
        if escape:
            result.append(ch)
            escape = False
            i += 1
            continue
        if ch == '\\' and in_string:
            result.append(ch)
            escape = True
            i += 1
            continue
        if ch == '"' and not escape:
            in_string = not in_string
            result.append(ch)
            i += 1
            continue
        if not in_string and ch == '/' and i + 1 < len(text) and text[i + 1] == '/':
            while i < len(text) and text[i] != '\n':
                i += 1
            continue
        result.append(ch)
        i += 1
    return ''.join(result)


def _fix_quotes(text: str) -> str:
    """将单引号替换为双引号"""
    result = []
    in_string = False
    string_char = None
    i = 0
    while i < len(text):
        ch = text[i]
        if not in_string:
            if ch == '"':
                in_string = True
                string_char = '"'
                result.append('"')
            elif ch == "'":
                in_string = True
                string_char = "'"
                result.append('"')
            else:
                result.append(ch)
        else:
            if ch == '\\':
                result.append(ch)
                if i + 1 < len(text):
                    i += 1
                    result.append(text[i])
            elif ch == string_char:
                in_string = False
                result.append('"')
            elif ch == '"' and string_char == "'":
                result.append('\\"')
            else:
                result.append(ch)
        i += 1
    return ''.join(result)


def _fix_unquoted_strings(text: str) -> str:
    """
    修复未加引号的键名和字符串值。
    
    处理 DeepSeek 因 frequency_penalty 产生的裸字符串：
        "risk": 经商经验不足可能亏损,
        reward: 银两增加,
        category: 尝试经商
    """
    # Pass 1: 修复未加引号的键名
    text = re.sub(
        r'(?<=[\{,\n])\s*([a-zA-Z_][\w]*)\s*:',
        r' "\1":',
        text
    )

    # Pass 2: 修复未加引号的字符串值（逐行处理）
    lines = text.split('\n')
    fixed_lines = []
    for line in lines:
        line = re.sub(
            r'("[\w\u4e00-\u9fff]+")\s*:\s*'
            r'([^\s"{}\[\],][^,}\]]*?)'
            r'(\s*[,}\]])',
            lambda m: _requote_value(m.group(1), m.group(2).strip(), m.group(3)),
            line
        )
        fixed_lines.append(line)
    return '\n'.join(fixed_lines)


def _requote_value(key: str, value: str, suffix: str) -> str:
    """给裸值加引号，跳过数字/布尔/null"""
    if value in ('true', 'false', 'null'):
        return f'{key}: {value}{suffix}'
    try:
        float(value)
        return f'{key}: {value}{suffix}'
    except ValueError:
        pass
    value = value.replace('\\', '\\\\').replace('"', '\\"')
    return f'{key}: "{value}"{suffix}'


def repair_json(raw: str) -> dict:
    """健壮的 JSON 解析器，处理 LLM 常见的格式问题。"""
    text = raw.strip()
    if not text:
        raise json.JSONDecodeError("empty", raw, 0)

    text = _remove_degenerated_content(text)

    # 提取 markdown 代码块
    md = re.search(r'```(?:json)?\s*\n?(.*?)```', text, re.DOTALL)
    if md:
        text = md.group(1).strip()

    # 找到 JSON 主体
    if not text.startswith('{') and not text.startswith('['):
        s = text.find('{')
        if s == -1:
            s = text.find('[')
        e = max(text.rfind('}'), text.rfind(']'))
        if s != -1 and e != -1 and e > s:
            text = text[s:e + 1]

    # 清理
    text = _remove_line_comments(text)
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
    text = re.sub(r',\s*([}\]])', r'\1', text)
    text = re.sub(r'\bTrue\b', 'true', text)
    text = re.sub(r'\bFalse\b', 'false', text)
    text = re.sub(r'\bNone\b', 'null', text)
    text = re.sub(r'\bNaN\b', 'null', text)

    # 尝试标准解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 修复裸字符串
    try:
        fixed = _fix_unquoted_strings(text)
        fixed = re.sub(r',\s*([}\]])', r'\1', fixed)
        return json.loads(fixed)
    except json.JSONDecodeError:
        pass

    # 修复单引号
    try:
        fixed = _fix_quotes(text)
        fixed = re.sub(r',\s*([}\]])', r'\1', fixed)
        return json.loads(fixed)
    except (json.JSONDecodeError, Exception):
        pass

    # 组合修复
    try:
        fixed = _fix_unquoted_strings(text)
        fixed = _fix_quotes(fixed)
        fixed = re.sub(r',\s*([}\]])', r'\1', fixed)
        return json.loads(fixed)
    except (json.JSONDecodeError, Exception):
        pass

    raise json.JSONDecodeError("JSON repair failed", raw[:200], 0)


def repair_truncated_json(raw: str) -> Optional[dict]:
    """修复被截断或退化的 JSON。"""
    text = raw.strip()
    if not text:
        return None

    text = _remove_degenerated_content(text)
    text = _remove_line_comments(text)
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
    text = re.sub(r',\s*([}\]])', r'\1', text)

    start = text.find('{')
    if start == -1:
        return None
    text = text[start:]

    try:
        return repair_json(text)
    except json.JSONDecodeError:
        pass

    # 截断清理
    for p in [
        r',\s*"[^"]*"\s*:\s*"[^"]*$',
        r',\s*"[^"]*"\s*:\s*[^,}\]"]*$',
        r',\s*"[^"]*"\s*:\s*\{[^}]*$',
        r',\s*"[^"]*"\s*:\s*\[[^\]]*$',
        r',\s*"[^"]*"\s*:?\s*$',
        r',\s*\{[^}]*$',
        r',\s*"[^"]*$',
        r',\s*$',
    ]:
        text = re.sub(p, '', text)

    ob = text.count('{') - text.count('}')
    ol = text.count('[') - text.count(']')
    if ob > 0 or ol > 0:
        text += ']' * max(0, ol) + '}' * max(0, ob)
    text = re.sub(r',\s*([}\]])', r'\1', text)

    try:
        return repair_json(text)
    except json.JSONDecodeError:
        pass

    return None


# ═══════════════════════════════════════════
# API 客户端
# ═══════════════════════════════════════════

class DeepSeekClient:
    """DeepSeek API 封装（支持 DeepSeek 官方 / Fireworks 等 OpenAI 兼容提供商）"""

    def __init__(self, api_key=None, base_url="https://api.deepseek.com",
                 model_chat="deepseek-v4-flash", model_reasoner="deepseek-v4-flash",
                 debug=False,
                 narrative_temperature=0.85, narrative_max_tokens=12288,
                 npc_temperature=0.9, npc_max_tokens=4096,
                 frequency_penalty=0.0,
                 max_retries=3, retry_delay=1.0,
                 provider="deepseek"):
        self.provider = provider
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        if not self.api_key:
            raise ValueError(
                "未设置 API Key。请通过以下方式之一设置：\n"
                "1. 环境变量：export DEEPSEEK_API_KEY=your-key（或 FIREWORKS_API_KEY）\n"
                "2. config.yaml 中的 api.provider 及对应配置\n"
                "3. 实例化时传入 api_key 参数"
            )
        # Fireworks: x-session-affinity 确保同一 session 路由到同一副本，
        # 最大化 prompt prefix cache 命中率（TTFT 可降低 50-80%）
        extra_headers = {}
        if provider == "fireworks":
            import uuid as _uuid
            self._session_id = f"dynasty-{_uuid.uuid4().hex[:12]}"
            extra_headers["x-session-affinity"] = self._session_id
            _log.info(f"  🔗 Fireworks session affinity: {self._session_id}")
        self.client = OpenAI(
            api_key=self.api_key, base_url=base_url,
            default_headers=extra_headers if extra_headers else None,
            timeout=httpx.Timeout(
                connect=HTTP_TIMEOUT_CONNECT,
                read=HTTP_TIMEOUT_READ,
                write=HTTP_TIMEOUT_WRITE,
                pool=HTTP_TIMEOUT_POOL,
            ),
            max_retries=SDK_MAX_RETRIES,
        )
        self.model_chat = model_chat
        self.model_reasoner = model_reasoner
        # Fireworks 等第三方可能不支持 reasoner，自动降级
        self._reasoner_available = bool(model_reasoner)
        self.debug = debug
        # 生成参数（来自 config.yaml）
        self.narrative_temperature = narrative_temperature
        self.narrative_max_tokens = narrative_max_tokens
        self.npc_temperature = npc_temperature
        self.npc_max_tokens = npc_max_tokens
        self.frequency_penalty = frequency_penalty
        # 应用层内容重试（传输层重试由 SDK_MAX_RETRIES 控制，二者独立）
        self.max_retries = max(1, _cfg_number(max_retries, 3, int))
        self.retry_delay = max(0.0, _cfg_number(retry_delay, 1.0, float))
        if self.frequency_penalty != 0.0:
            _log.warning(f"  ⚠️ frequency_penalty={self.frequency_penalty}，"
                  f"JSON 模式下建议为 0.0（已自动覆盖）")
            self.frequency_penalty = 0.0
        # 分类型成本追踪（按提供商定价）
        self.cost_tracker = CostTracker(provider=provider)
        self._current_call_type = "narrative"  # 默认调用类型
        self._progress_callback = None  # SSE进度回调
        # 启动日志
        _log.info(f"  🔌 API 提供商: {provider} | 模型: {model_chat} | base_url: {base_url}")

    # Fireworks 限制：非流式请求 max_tokens 不能超过 4096
    _FIREWORKS_NON_STREAM_MAX = 4096

    def _call_api(self, msgs, temperature, max_tokens, **kwargs):
        """
        底层 API 调用。自动处理 Fireworks 的 max_tokens 限制：
        当 provider=fireworks 且 max_tokens>4096 时，内部用流式收集完整响应。
        对调用者完全透明，返回格式与非流式一致。
        """
        need_stream = (self.provider == "fireworks"
                       and max_tokens > self._FIREWORKS_NON_STREAM_MAX)
        
        if not need_stream:
            return self.client.chat.completions.create(
                model=self.model_chat,
                messages=msgs,
                response_format={"type": "json_object"},
                temperature=temperature,
                max_tokens=max_tokens,
                frequency_penalty=self.frequency_penalty,
                presence_penalty=0.0,
            )
        
        # 流式收集：Fireworks max_tokens>4096 时强制 stream=true
        chunks = []
        finish_reason = None
        role = "assistant"
        usage_data = None
        
        stream = self.client.chat.completions.create(
            model=self.model_chat,
            messages=msgs,
            response_format={"type": "json_object"},
            temperature=temperature,
            max_tokens=max_tokens,
            frequency_penalty=self.frequency_penalty,
            presence_penalty=0.0,
            stream=True,
            stream_options={"include_usage": True},
        )
        
        for chunk in stream:
            if chunk.usage:
                usage_data = chunk.usage
            if chunk.choices:
                delta = chunk.choices[0].delta
                if delta and delta.content:
                    chunks.append(delta.content)
                if chunk.choices[0].finish_reason:
                    finish_reason = chunk.choices[0].finish_reason
        
        # 组装成与非流式一致的 response 对象
        full_content = "".join(chunks)
        
        # 构造兼容对象
        class _Choice:
            def __init__(self, content, finish):
                self.message = type('M', (), {'content': content, 'role': role})()
                self.finish_reason = finish
        
        class _Usage:
            def __init__(self, usage_obj):
                if usage_obj:
                    self.prompt_tokens = getattr(usage_obj, 'prompt_tokens', 0) or 0
                    self.completion_tokens = getattr(usage_obj, 'completion_tokens', 0) or 0
                    self.prompt_cache_hit_tokens = getattr(usage_obj, 'prompt_cache_hit_tokens', 0) or 0
                    self.prompt_cache_miss_tokens = getattr(usage_obj, 'prompt_cache_miss_tokens', 0) or 0
                else:
                    # 估算 tokens（无法获取精确值时）
                    self.prompt_tokens = sum(len(m.get('content', '')) // 2 for m in msgs)
                    self.completion_tokens = len(full_content) // 2
                    self.prompt_cache_hit_tokens = 0
                    self.prompt_cache_miss_tokens = self.prompt_tokens
        
        class _Response:
            def __init__(self):
                self.choices = [_Choice(full_content, finish_reason)]
                self.usage = _Usage(usage_data)
        
        return _Response()

    def generate_narrative(self, messages, temperature=None,
                          max_tokens=None, max_retries=None,
                          call_type="narrative"):
        """
        调用 deepseek-chat 生成叙事内容（JSON 模式）

        关键：frequency_penalty=0 避免引号被惩罚导致裸字符串
        """
        self._current_call_type = call_type
        if self._progress_callback:
            self._progress_callback(call_type)
        temperature = temperature if temperature is not None else self.narrative_temperature
        max_tokens = max_tokens if max_tokens is not None else self.narrative_max_tokens
        if max_retries is None:
            max_retries = self.max_retries
        else:
            max_retries = max(1, _cfg_number(max_retries, self.max_retries, int))
        last_error = None
        last_raw = None
        cur_max = max_tokens

        for attempt in range(max_retries):
            try:
                cur_temp = max(0.3, temperature - attempt * 0.15)

                if attempt == 0:
                    msgs = list(messages)
                else:
                    msgs = list(messages) + [
                        {"role": "assistant", "content": last_raw or ""},
                        {"role": "user", "content": (
                            "你的JSON有误，请重新输出。规则：\n"
                            "1. 所有键名和字符串值必须用英文双引号\n"
                            "2. 不要尾随逗号\n"
                            "3. 数值用阿拉伯数字\n"
                            "4. 内容精简\n"
                            "直接输出合法JSON。"
                        )}
                    ]

                response = self._call_api(
                    msgs, cur_temp, cur_max,
                )

                raw = response.choices[0].message.content
                finish = response.choices[0].finish_reason
                last_raw = raw
                self._track_usage(response)

                # 截断
                if finish == "length":
                    _log.warning(f"  ⚠️ JSON 被截断（max_tokens={cur_max}）")
                    r = repair_truncated_json(raw)
                    if r:
                        _log.info(f"  🔧 截断修复成功")
                        return r
                    cur_max = min(cur_max + 2048, 16384)
                    _log.info(f"  ⏳ 增大 max_tokens={cur_max} 重试...")
                    if attempt < max_retries - 1:
                        time.sleep(1)
                    continue

                # 空内容
                if not raw or not raw.strip():
                    _log.warning(f"  ⚠️ 空内容（第{attempt+1}次），重试...")
                    if attempt < max_retries - 1:
                        time.sleep(1)
                    continue

                # 解析
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    pass

                _log.info(f"  🔧 标准解析失败，修复中...")
                try:
                    r = repair_json(raw)
                    _log.info(f"  ✅ 修复成功")
                    return r
                except json.JSONDecodeError:
                    pass

                _log.info(f"  🔧 尝试截断修复...")
                r = repair_truncated_json(raw)
                if r:
                    _log.info(f"  ✅ 截断修复成功")
                    return r

                last_error = json.JSONDecodeError("all repairs failed", raw[:200], 0)
                _log.warning(f"  ⚠️ 修复失败（第{attempt+1}/{max_retries}次）")
                if attempt < max_retries - 1:
                    _log.info(f"  ⏳ {1+attempt}秒后重试...")
                    time.sleep(1 + attempt)

            except Exception as e:
                last_error = e
                _log.warning(f"  ⚠️ API 失败（第{attempt+1}/{max_retries}次）：{str(e)[:120]}")
                if attempt < max_retries - 1 and self.retry_delay > 0:
                    time.sleep(self.retry_delay * (2 ** attempt))

        raise RuntimeError(
            f"API 调用 {max_retries} 次均失败。\n"
            f"最后错误：{last_error}\n"
            f"最后原始输出前500字符：\n{(last_raw or '(无)')[:500]}"
        )

    def generate_init(self, messages, max_retries=5, max_tokens=12288):
        # init JSON 较长，预算不足会在截断修复后只剩部分字段；
        # 完整性校验与加大预算重试由 engine.turn_executor._generate_init_payload 负责。
        return self.generate_narrative(
            messages, temperature=0.7, max_tokens=max_tokens,
            max_retries=max_retries, call_type="init"
        )

    def generate_narrative_stream(self, messages, temperature=None,
                                   max_tokens=None, event_callback=None,
                                   call_type="narrative"):
        """
        流式生成叙事内容 — 逐条推送解析到的事件。
        
        在 API 流式输出过程中，增量解析 JSON，一旦检测到
        national_events 或 family_events 中的完整事件对象，
        立即通过 event_callback 推送给调用方。
        
        最终返回完整的 JSON dict（与 generate_narrative 返回格式一致）。
        
        如果流式过程出错，自动降级到非流式 generate_narrative。
        
        Args:
            messages: 消息列表
            temperature: 温度
            max_tokens: 最大输出 tokens
            event_callback: 回调函数 (field: str, event: dict) -> None
                field: "national_events" | "family_events"
                event: 解析后的事件字典
            call_type: 调用类型标记
            
        Returns:
            dict: 完整的 JSON 响应
        """
        from api.stream_parser import StreamingEventParser
        
        self._current_call_type = call_type
        if self._progress_callback:
            self._progress_callback(call_type)
        temperature = temperature if temperature is not None else self.narrative_temperature
        max_tokens = max_tokens if max_tokens is not None else self.narrative_max_tokens
        
        try:
            parser = StreamingEventParser()
            usage_data = None
            finish_reason = None
            
            stream = self.client.chat.completions.create(
                model=self.model_chat,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=temperature,
                max_tokens=max_tokens,
                frequency_penalty=self.frequency_penalty,
                presence_penalty=0.0,
                stream=True,
                stream_options={"include_usage": True},
            )
            
            for chunk in stream:
                # 提取 usage（通常在最后一个 chunk）
                if chunk.usage:
                    usage_data = chunk.usage
                
                if not chunk.choices:
                    continue
                    
                delta = chunk.choices[0].delta
                if chunk.choices[0].finish_reason:
                    finish_reason = chunk.choices[0].finish_reason
                
                if delta and delta.content:
                    # 喂给增量解析器
                    events = parser.feed(delta.content)
                    
                    # 推送检测到的完整事件
                    if event_callback and events:
                        for field, evt in events:
                            try:
                                event_callback(field, evt)
                            except Exception as cb_err:
                                _log.warning(f"  ⚠️ 流式事件回调异常：{cb_err}")
            
            # 记录用量
            if usage_data:
                self._track_usage_from_obj(usage_data)
            else:
                # 无 usage 数据时估算
                full_text = parser.get_full_text()
                _log.warning(f"  ⚠️ 流式响应未返回 usage，已生成 ~{len(full_text)//2} tokens（估算）")
            
            _log.info(f"  📡 流式完成：推送了 {parser.event_count} 个叙事事件")
            
            # 检查截断
            full_text = parser.get_full_text()
            if finish_reason == "length":
                _log.warning(f"  ⚠️ 流式响应被截断（max_tokens={max_tokens}）")
                r = repair_truncated_json(full_text)
                if r:
                    _log.info(f"  🔧 截断修复成功")
                    return r
                # P2-fix: 截断修复失败时，增大 max_tokens 用非流式重试
                retry_max = min(max_tokens + 2048, 16384)
                _log.info(f"  ⏳ 截断修复失败，增大 max_tokens={retry_max} 非流式重试...")
                return self.generate_narrative(
                    messages, temperature=temperature, max_tokens=retry_max,
                    call_type=call_type,
                )
            
            # 解析完整 JSON
            if not full_text or not full_text.strip():
                raise RuntimeError("流式响应为空")
            
            try:
                return json.loads(full_text)
            except json.JSONDecodeError:
                _log.info(f"  🔧 流式完整JSON解析失败，尝试修复...")
                try:
                    return repair_json(full_text)
                except json.JSONDecodeError:
                    r = repair_truncated_json(full_text)
                    if r:
                        return r
                    raise
        
        except Exception as e:
            _log.warning(f"  ⚠️ 流式生成失败（{e}），降级到非流式...")
            return self.generate_narrative(
                messages, temperature=temperature, max_tokens=max_tokens,
                call_type=call_type,
            )

    def _track_usage_from_obj(self, usage_obj):
        """从流式 usage 对象记录用量（兼容不同提供商的字段名）"""
        cache_hit = getattr(usage_obj, 'prompt_cache_hit_tokens', 0) or 0
        cache_miss = getattr(usage_obj, 'prompt_cache_miss_tokens', 0) or 0
        total_in = getattr(usage_obj, 'prompt_tokens', 0) or 0
        total_out = getattr(usage_obj, 'completion_tokens', 0) or 0
        # Fireworks serverless 不在 usage 中返回缓存统计（仅 dedicated 通过 header 返回）
        if self.provider == "fireworks" and cache_hit == 0 and cache_miss == 0:
            cache_info = "cache: via header only (serverless不可观测)"
        else:
            cache_pct = f"{cache_hit / max(1, total_in) * 100:.0f}%" if total_in else "N/A"
            cache_info = f"cache: hit={cache_hit:,} miss={cache_miss:,} ({cache_pct})"
        _log.info(f"  📊 tokens: in={total_in:,} out={total_out:,} | {cache_info}")
        self.cost_tracker.record(
            call_type=self._current_call_type,
            usage=usage_obj,
            model=self.model_chat,
        )

    def generate_npc(self, messages, call_type="npc_gen"):
        return self.generate_narrative(
            messages, temperature=self.npc_temperature, max_tokens=self.npc_max_tokens,
            call_type=call_type,
        )

    def generate_complex_plot(self, messages):
        # Fireworks 等不支持 reasoner 时，直接用 chat 模型
        if not self._reasoner_available:
            return self.generate_narrative(
                messages, temperature=0.7, max_tokens=4096,
                call_type="reasoning_fallback"
            )
        self._current_call_type = "reasoning"
        if self._progress_callback:
            self._progress_callback("reasoning")
        try:
            response = self.client.chat.completions.create(
                model=self.model_reasoner, messages=messages, max_tokens=8192,
            )
            content = response.choices[0].message.content
            self._track_usage(response, model=self.model_reasoner)
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                return repair_json(content)
        except Exception as e:
            _log.warning(f"  ⚠️ Reasoner 失败，降级：{e}")
            return self.generate_narrative(
                messages, temperature=0.7, max_tokens=4096,
                call_type="reasoning_fallback"
            )

    def _track_usage(self, response, model=None):
        u = response.usage
        used_model = model or self.model_chat
        # 方案②：每次 API 调用打印缓存命中详情
        cache_hit = getattr(u, 'prompt_cache_hit_tokens', 0) or 0
        cache_miss = getattr(u, 'prompt_cache_miss_tokens', 0) or 0
        total_in = u.prompt_tokens
        total_out = u.completion_tokens
        # Fireworks serverless 不在 usage 中返回缓存统计（仅 dedicated 通过 header 返回）
        if self.provider == "fireworks" and cache_hit == 0 and cache_miss == 0:
            cache_info = "cache: via header only (serverless不可观测)"
        else:
            cache_pct = f"{cache_hit / max(1, total_in) * 100:.0f}%" if total_in else "N/A"
            cache_info = f"cache: hit={cache_hit:,} miss={cache_miss:,} ({cache_pct})"
        _log.info(f"  📊 tokens: in={total_in:,} out={total_out:,} | {cache_info}")
        self.cost_tracker.record(
            call_type=self._current_call_type,
            usage=u,
            model=used_model,
        )

    def get_cost_summary(self):
        """简单成本汇总（人民币），从 CostTracker 汇总"""
        summary = self.cost_tracker.get_session_summary()
        return {
            "total_calls": summary["total_calls"],
            "total_input_tokens": summary["total_input_tokens"],
            "total_output_tokens": summary["total_output_tokens"],
            "cache_hit_rate": summary["cache_hit_rate"],
            "estimated_cost_rmb": f"¥{summary['total_cost']:.4f}",
        }

    def get_detailed_cost_summary(self) -> dict:
        """详细分类成本汇总"""
        return self.cost_tracker.get_session_summary()

    def print_cost_summary(self):
        s = self.get_cost_summary()
        provider_label = self.provider.upper()
        _log.info(f"\n📊 API 用量统计 ({provider_label}):")
        _log.info(f"  总调用次数: {s['total_calls']}")
        _log.info(f"  总输入 tokens: {s['total_input_tokens']:,}")
        _log.info(f"  总输出 tokens: {s['total_output_tokens']:,}")
        _log.info(f"  缓存命中率: {s['cache_hit_rate']}")
        _log.info(f"  估算累计成本: {s['estimated_cost_rmb']}")

    def set_current_turn(self, turn: int):
        """设置当前回合号供成本追踪使用"""
        self.cost_tracker.set_turn(turn)
