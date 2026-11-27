#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tab Composer core engine (v1.3.0):
- Sentence-anchored JSON Fill-in-the-Middle completion engine (eliminates AI answering leaks)
- Full live-tunable inference & trigger parameters:
  temperature, topP, maxTokens, reasoningEffort, timeoutSec, debounceMs, minChars,
  contextTurns (0..16), style, customPromptHint, autoTriggerAfterAccept, enableAnimations
- Supports 4 first-class backends:
  1. OpenAI (GPT-5.4 / GPT-5 / GPT-4.1 / GPT-4o)
  2. Google Gemini API
  3. OpenAI-compatible APIs (DeepSeek, SiliconFlow, Aliyun Bailian, OpenRouter, Groq, Custom)
  4. Local Ollama
- Live official model list fetching (`GET /models`, `GET /v1beta/models`, `GET /api/tags`)
- Zero-dependency ready (`httpx` when installed, automatic stdlib `urllib.request` fallback)
"""

from __future__ import annotations

import collections
import glob
import json
import os
import pathlib
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

try:
    import httpx  # type: ignore
except ImportError:  # pragma: no cover - stdlib fallback
    httpx = None

VALID_PROVIDERS = ("openai", "gemini", "openai_compat", "ollama")
VALID_STYLES = ("concise", "balanced", "prompt_enhance")
VALID_REASONING_EFFORTS = ("auto", "none", "minimal", "low", "medium")
VALID_FLOATING_SEND_MODES = ("paste_only", "paste_and_send", "copy_only")

DEFAULT_SHORTCUTS: dict[str, str] = {
    "acceptAll": "Tab",
    "acceptWord": "Ctrl+ArrowRight",
    "refreshPredict": "Alt+Space",
    "cycleStyle": "Alt+M",
    "toggleStats": "Alt+S",
    "openSettings": "Ctrl+,",
    "globalFloat": "Ctrl+Alt+T",
}

DEFAULT_FLOATING: dict[str, Any] = {
    "alwaysOnTop": True,
    "opacity": 0.96,
    "width": 500,
    "height": 580,
    "sendMode": "paste_only",  # paste_only | paste_and_send | copy_only
    "hideOnEsc": True,
}

MODEL_CATALOG: dict[str, Any] = {
    "openai": {
        "label": "OpenAI (GPT)",
        "docsUrl": "https://platform.openai.com/docs/models",
        "defaultBaseUrl": "https://api.openai.com/v1",
        "defaultModel": "gpt-5.4-mini",
        "models": [
            {"id": "gpt-5.4-mini", "tag": "极速强推", "desc": "关闭推理延迟极低，中英文续写最自然"},
            {"id": "gpt-5.4-nano", "tag": "超低成本", "desc": "轻量极速，支持 reasoning_effort=none"},
            {"id": "gpt-5-nano", "tag": "轻量兼容", "desc": "GPT-5 轻量版"},
            {"id": "gpt-5-mini", "tag": "均衡", "desc": "GPT-5 均衡版"},
            {"id": "gpt-4.1-mini", "tag": "经典稳定", "desc": "非推理模型，稳定可靠"},
            {"id": "gpt-4o-mini", "tag": "经典兼容", "desc": "广泛兼容、成本低"},
            {"id": "gpt-5.4", "tag": "旗舰", "desc": "最强复杂上下文语义理解"},
        ],
    },
    "gemini": {
        "label": "Google Gemini API",
        "docsUrl": "https://ai.google.dev/gemini-api/docs/models",
        "defaultBaseUrl": "https://generativelanguage.googleapis.com/v1beta",
        "defaultModel": "gemini-2.5-flash-lite",
        "models": [
            {"id": "gemini-2.5-flash-lite", "tag": "极速推荐", "desc": "延迟极低，AI Studio 免费层可用"},
            {"id": "gemini-2.5-flash", "tag": "均衡推荐", "desc": "语义理解更强，自动关 thinking 提速"},
            {"id": "gemini-2.0-flash-lite", "tag": "轻量兼容", "desc": "稳定轻量版本"},
            {"id": "gemini-2.0-flash", "tag": "经典快速", "desc": "通用快速版本"},
        ],
    },
    "openai_compat": {
        "label": "OpenAI 兼容 API",
        "docsUrl": "https://platform.openai.com/docs/api-reference/models/list",
        "defaultBaseUrl": "https://api.deepseek.com/v1",
        "defaultModel": "deepseek-chat",
        "presets": {
            "deepseek": {
                "label": "DeepSeek",
                "baseUrl": "https://api.deepseek.com/v1",
                "docsUrl": "https://api-docs.deepseek.com/quick_start/pricing",
                "models": [
                    {"id": "deepseek-chat", "tag": "推荐", "desc": "DeepSeek-V3 快速对话/补全模型"},
                ],
            },
            "siliconflow": {
                "label": "硅基流动",
                "baseUrl": "https://api.siliconflow.cn/v1",
                "docsUrl": "https://cloud.siliconflow.cn/models",
                "models": [
                    {"id": "Qwen/Qwen2.5-7B-Instruct", "tag": "极速推荐", "desc": "响应快、免费/极低成本"},
                    {"id": "Qwen/Qwen3-8B", "tag": "新款轻量", "desc": "Qwen3 系列轻量高效模型"},
                    {"id": "THUDM/GLM-4-9B-0414", "tag": "中文流畅", "desc": "中文表达自然"},
                    {"id": "deepseek-ai/DeepSeek-V3", "tag": "强语义", "desc": "复杂上下文续写更准"},
                ],
            },
            "aliyun": {
                "label": "阿里云百炼",
                "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "docsUrl": "https://help.aliyun.com/zh/model-studio/models",
                "models": [
                    {"id": "qwen-turbo-latest", "tag": "极速推荐", "desc": "通义千问低延迟首选"},
                    {"id": "qwen-flash", "tag": "超快", "desc": "高频短补全高性价比"},
                    {"id": "qwen-plus-latest", "tag": "均衡", "desc": "语义更细腻"},
                    {"id": "qwen2.5-7b-instruct", "tag": "轻量开源", "desc": "标准开源尺寸"},
                ],
            },
            "openrouter": {
                "label": "OpenRouter",
                "baseUrl": "https://openrouter.ai/api/v1",
                "docsUrl": "https://openrouter.ai/models",
                "models": [
                    {"id": "openai/gpt-5.4-mini", "tag": "GPT 极速", "desc": "OpenAI GPT-5.4 Mini"},
                    {"id": "openai/gpt-4o-mini", "tag": "GPT 经典", "desc": "OpenAI GPT-4o Mini"},
                    {"id": "google/gemini-2.5-flash-lite", "tag": "Gemini 极速", "desc": "Gemini Flash-Lite"},
                    {"id": "deepseek/deepseek-chat-v3-0324", "tag": "DeepSeek", "desc": "DeepSeek V3"},
                ],
            },
            "groq": {
                "label": "Groq",
                "baseUrl": "https://api.groq.com/openai/v1",
                "docsUrl": "https://console.groq.com/docs/models",
                "models": [
                    {"id": "llama-3.1-8b-instant", "tag": "超快", "desc": "毫秒级推理速度"},
                    {"id": "llama-3.3-70b-versatile", "tag": "强语义", "desc": "高速大模型"},
                    {"id": "qwen/qwen3-32b", "tag": "中英均衡", "desc": "中文表现优秀"},
                ],
            },
            "custom": {
                "label": "自定义",
                "baseUrl": "",
                "docsUrl": "https://platform.openai.com/docs/models",
                "models": [
                    {"id": "gpt-5.4-mini", "tag": "GPT", "desc": "标准 OpenAI 模型名"},
                    {"id": "gpt-4o-mini", "tag": "GPT", "desc": "常见中转站通用模型名"},
                    {"id": "deepseek-chat", "tag": "DeepSeek", "desc": "DeepSeek 标准模型名"},
                ],
            },
        },
    },
    "ollama": {
        "label": "本地 Ollama",
        "docsUrl": "https://ollama.com/library",
        "defaultBaseUrl": "http://127.0.0.1:11434",
        "defaultModel": "qwen2.5:1.5b",
        "models": [
            {"id": "qwen2.5:1.5b", "tag": "极速推荐", "desc": "极低显存占用，实时响应"},
            {"id": "qwen2.5-coder:1.5b", "tag": "代码向", "desc": "适合开发技术词续写"},
            {"id": "qwen3:1.7b", "tag": "新款轻量", "desc": "Qwen3 小尺寸模型"},
            {"id": "gemma3:1b", "tag": "超轻量", "desc": "纯 CPU 也能流畅跑"},
            {"id": "llama3.2:3b", "tag": "英文向", "desc": "英文续写质量佳"},
        ],
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "provider": "openai",
    "enabled": True,
    "debounceMs": 260,
    "minChars": 2,
    "maxTokens": 96,
    "temperature": 0.25,
    "topP": 1.0,
    "reasoningEffort": "auto",  # auto | none | minimal | low | medium
    "timeoutSec": 8.5,
    "contextTurns": 6,
    "style": "balanced",  # concise | balanced | prompt_enhance
    "customPromptHint": "",
    "sendKey": "enter",  # enter | ctrl_enter
    "includeWorkspaceFiles": True,
    "autoTriggerAfterAccept": True,
    "enableAnimations": True,
    "proxyUrl": "",
    "shortcuts": dict(DEFAULT_SHORTCUTS),
    "floating": dict(DEFAULT_FLOATING),
    "providers": {
        "openai": {
            "apiKey": "",
            "baseUrl": "https://api.openai.com/v1",
            "model": "gpt-5.4-mini",
        },
        "gemini": {
            "apiKey": "",
            "baseUrl": "https://generativelanguage.googleapis.com/v1beta",
            "model": "gemini-2.5-flash-lite",
        },
        "openai_compat": {
            "preset": "deepseek",
            "apiKey": "",
            "baseUrl": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
        },
        "ollama": {
            "baseUrl": "http://127.0.0.1:11434",
            "model": "qwen2.5:1.5b",
        },
    },
}

IGNORED_DIRS = {
    ".git",
    ".svn",
    ".hg",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".cache",
    "target",
    "out",
    ".idea",
    ".vscode",
}

USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", re.IGNORECASE)
META_TAG_RE = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>[\s\S]*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>",
    re.IGNORECASE,
)
SECRET_REDACT_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,})\b")

NON_CHAT_MODEL_HINTS = (
    "embedding",
    "embed",
    "tts",
    "whisper",
    "dall-e",
    "gpt-image",
    "moderation",
    "transcribe",
    "realtime",
    "audio",
    "sora",
    "imagen",
    "veo",
    "aqa",
    "babbage",
    "davinci",
    "rerank",
    "flux",
    "stable-diffusion",
    "kolors",
    "speech",
    "omni-moderation",
    "search-api",
)

SYSTEM_PROMPTS = {
    "concise": (
        "你是聊天输入框里的行内灰字补全引擎（类似输入法联想 / Cursor Tab）。\n"
        "任务：把【用户未写完的当前句前缀】自然补完，只补充紧随其后的极短词组（约 3~12 字或 2~8 个英文词）。\n"
        "铁律：\n"
        "1. 严格输出 JSON：{\"sentence\": \"完整的当前句\"}\n"
        "2. sentence 必须以给定的【当前句前缀】一字不差开头，紧接着最后一个字顺滑续写，拼接后必须语法完全通顺。\n"
        "3. 你扮演的是正在打字的【用户】，严禁以 AI 助手身份回答、解释或反问用户。\n"
        "4. 保持与用户一致的语言（中文/英文/中英混排）和自然口语风格，紧密参考[最近对话]上下文。"
    ),
    "balanced": (
        "你是聊天输入框里的行内灰字补全引擎（类似输入法联想 / Gmail Smart Compose / Cursor Tab）。\n"
        "任务：把【用户尚未写完的当前句前缀】顺着最后一个字，自然补全成一句简洁、真实、口语顺滑的【用户消息】。\n"
        "铁律：\n"
        "1. 严格输出 JSON：{\"sentence\": \"完整的当前句\"}\n"
        "2. sentence 必须以给定的【当前句前缀】一字不差开头，直接紧贴最后一字续写（不要凭空在中文间插空格，不要在“这个”后生硬加逗号截断）。\n"
        "3. 续写长度精炼自然（约补充 6~22 个中文字或 4~15 个英文词），直奔主题、像真人打字，不要套话。\n"
        "4. 你扮演的是正在打字的【用户】，绝对禁止以 AI 助手身份回答、建议或反问用户。\n"
        "5. 紧密结合[最近对话]和[工作区文件]里的真实对象与上下文，但绝不把助手的回复改写成你的输出。"
    ),
    "prompt_enhance": (
        "你是面向 AI 编程助手的「专业提示词（Prompt）补全引擎」。\n"
        "任务：把【用户尚未写完的当前句前缀】自然续写成一条更清晰、具体、可执行的高质量用户指令（包含关键约束、范围或验收目标）。\n"
        "铁律：\n"
        "1. 严格输出 JSON：{\"sentence\": \"完整的用户指令\"}\n"
        "2. sentence 必须以给定的【当前句前缀】一字不差开头，顺着语法无缝补完（补充约 15~45 个中文字或 10~30 个英文词）。\n"
        "3. 你扮演的是正在向 AI 下达需求的【用户】，绝对禁止以 AI 助手口吻回答或反问。\n"
        "4. 充分利用[最近对话]和[工作区文件]里的具体文件名、技术栈和问题背景，让补全后的指令拿来就能直接发给 AI 执行。"
    ),
}

ASSISTANT_LEAK_PREFIXES = (
    "好的，我",
    "好的,我",
    "当然，我",
    "当然可以",
    "没问题，我",
    "Sure,",
    "Certainly,",
    "Of course,",
    "Here is",
    "Here's",
    "I can help",
    "I'll help",
)


def _fallback_data_dir() -> pathlib.Path:
    return pathlib.Path.home() / ".gemini" / "antigravity" / "plugin_data" / "tab-composer"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(base))
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "*" * len(k)
    return f"{k[:4]}...{k[-4:]}"


def _clean_user_text(raw: str) -> str:
    if not raw:
        return ""
    m = USER_REQ_RE.search(raw)
    text = m.group(1).strip() if m else META_TAG_RE.sub("", raw).strip()
    return SECRET_REDACT_RE.sub("[REDACTED_KEY]", text)


def _is_cjk(ch: str) -> bool:
    return bool(ch) and ("\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf")


def _extract_anchor_window(prefix: str, max_anchor: int = 90) -> tuple[str, str]:
    if len(prefix) <= max_anchor and "\n" not in prefix:
        return "", prefix
    last_nl = prefix.rfind("\n")
    seg_start = last_nl + 1 if last_nl != -1 else 0
    active_line = prefix[seg_start:]
    if len(active_line) > max_anchor:
        cut = -1
        for sep in ("。", "！", "？", ". ", "! ", "? ", "；", "; "):
            idx = active_line.rfind(sep, 0, len(active_line) - 2)
            if idx != -1:
                cut = max(cut, idx + len(sep))
        if cut != -1 and len(active_line) - cut <= max_anchor:
            seg_start += cut
        else:
            seg_start = len(prefix) - max_anchor
    return prefix[:seg_start], prefix[seg_start:]


def _strip_prefix_overlap(prefix: str, completion: str) -> str:
    if not prefix or not completion:
        return completion
    max_check = min(len(prefix), len(completion), 60)
    for overlap in range(max_check, 1, -1):
        if prefix[-overlap:] == completion[:overlap]:
            return completion[overlap:]
    return completion


def _strip_suffix_overlap(suffix: str, completion: str) -> str:
    if not suffix or not completion:
        return completion
    head = suffix.lstrip()[:40]
    if not head:
        return completion
    max_check = min(len(head), len(completion))
    for overlap in range(max_check, 1, -1):
        if completion[-overlap:] == head[:overlap]:
            return completion[:-overlap]
    return completion


def _parse_json_sentence(raw_text: str) -> str | None:
    text = (raw_text or "").strip()
    if not text:
        return ""
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2:
            text = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:]).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            for key in ("sentence", "full_sentence", "text", "completion"):
                if isinstance(obj.get(key), str):
                    return obj[key]
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and isinstance(obj.get("sentence"), str):
                return obj["sentence"]
        except Exception:
            pass
    return None


def _extract_completion_from_anchored(prefix: str, anchor: str, suffix: str, raw_text: str) -> str:
    parsed_sentence = _parse_json_sentence(raw_text)
    if parsed_sentence is not None:
        sent = parsed_sentence.replace("\r\n", "\n")
        if not sent:
            return ""
        if sent.startswith(anchor):
            comp = sent[len(anchor) :]
        elif sent.startswith(prefix):
            comp = sent[len(prefix) :]
        else:
            a_strip = anchor.strip()
            s_strip = sent.lstrip()
            if a_strip and s_strip.startswith(a_strip):
                comp = s_strip[len(a_strip) :]
            else:
                idx = sent.find(anchor)
                if 0 <= idx <= 12:
                    comp = sent[idx + len(anchor) :]
                else:
                    return ""
    else:
        comp = (raw_text or "").replace("\r\n", "\n").strip("\n")
        if comp.startswith(anchor):
            comp = comp[len(anchor) :]
        else:
            comp = _strip_prefix_overlap(anchor, comp)

    comp = _strip_suffix_overlap(suffix, comp)

    if len(comp) >= 2 and ((comp[0] == '"' and comp[-1] == '"') or (comp[0] == "'" and comp[-1] == "'")):
        if not prefix.endswith(comp[0]):
            comp = comp[1:-1]

    stripped = comp.lstrip()
    if stripped and any(stripped.startswith(p) for p in ASSISTANT_LEAK_PREFIXES):
        if not prefix.rstrip().endswith(("，", ",", "、")):
            return ""

    if prefix and comp.startswith(" "):
        if prefix[-1].isspace():
            comp = comp.lstrip(" ")
        elif _is_cjk(prefix[-1]) and len(comp) > 1 and _is_cjk(comp[1]):
            comp = comp.lstrip(" ")

    comp = re.sub(r"\n{3,}", "\n\n", comp)
    return comp


def _openai_model_family(model: str) -> str:
    name = (model or "").strip().lower()
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    if re.match(r"^gpt-5\.[1-9]", name):
        return "gpt5_none"
    if re.match(r"^gpt-5($|[-])", name):
        return "gpt5_minimal"
    if re.match(r"^(o1|o3|o4)($|[-.])", name):
        return "o_series"
    return "standard"


def _is_reasoning_openai_model(model: str) -> bool:
    return _openai_model_family(model) != "standard"


def _score_model_for_autocomplete(model_id: str) -> tuple[int, str]:
    ml = model_id.lower()
    fast_markers = [
        ("gpt-5.4-mini", 0),
        ("gpt-5.4-nano", 1),
        ("gemini-2.5-flash-lite", 2),
        ("gpt-5-nano", 3),
        ("gpt-5-mini", 4),
        ("gpt-4.1-mini", 5),
        ("gpt-4o-mini", 6),
        ("gemini-2.5-flash", 7),
        ("flash-lite", 8),
        ("deepseek-chat", 9),
        ("qwen-turbo", 10),
        ("qwen-flash", 11),
        ("nano", 13),
        ("mini", 15),
        ("flash", 16),
        ("instant", 17),
        ("turbo", 18),
        (":1b", 19),
        (":1.5b", 19),
        (":1.7b", 19),
        (":3b", 20),
        ("7b", 21),
        ("8b", 22),
        ("gpt-5.4", 25),
        ("gpt-4.1", 26),
        ("gpt-4o", 27),
        ("gpt-5", 28),
    ]
    for marker, score in fast_markers:
        if marker in ml:
            dated_penalty = 6 if re.search(r"-20\d{2}-\d{2}-\d{2}", ml) else 0
            return (score + dated_penalty, ml)
    dated_penalty = 6 if re.search(r"-20\d{2}-\d{2}-\d{2}", ml) else 0
    return (50 + dated_penalty, ml)


def _clamp_config_values(cfg: dict[str, Any]) -> None:
    cfg["debounceMs"] = max(100, min(1200, int(cfg.get("debounceMs", 260))))
    cfg["minChars"] = max(1, min(10, int(cfg.get("minChars", 2))))
    cfg["maxTokens"] = max(24, min(240, int(cfg.get("maxTokens", 96))))
    cfg["temperature"] = round(max(0.0, min(1.2, float(cfg.get("temperature", 0.25)))), 2)
    cfg["topP"] = round(max(0.1, min(1.0, float(cfg.get("topP", 1.0)))), 2)
    cfg["timeoutSec"] = round(max(3.0, min(20.0, float(cfg.get("timeoutSec", 8.5)))), 1)
    cfg["contextTurns"] = max(0, min(16, int(cfg.get("contextTurns", 6))))
    cfg["customPromptHint"] = str(cfg.get("customPromptHint") or "").strip()[:300]
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["includeWorkspaceFiles"] = bool(cfg.get("includeWorkspaceFiles", True))
    cfg["autoTriggerAfterAccept"] = bool(cfg.get("autoTriggerAfterAccept", True))
    cfg["enableAnimations"] = bool(cfg.get("enableAnimations", True))
    if cfg.get("provider") not in VALID_PROVIDERS:
        cfg["provider"] = "openai"
    if cfg.get("style") == "detailed":
        cfg["style"] = "prompt_enhance"
    if cfg.get("style") not in VALID_STYLES:
        cfg["style"] = "balanced"
    if cfg.get("reasoningEffort") not in VALID_REASONING_EFFORTS:
        cfg["reasoningEffort"] = "auto"
    if cfg.get("sendKey") not in ("enter", "ctrl_enter"):
        cfg["sendKey"] = "enter"

    # Shortcuts sanitization
    sc = cfg.get("shortcuts")
    if not isinstance(sc, dict):
        sc = {}
    merged_sc = dict(DEFAULT_SHORTCUTS)
    for k, default_v in DEFAULT_SHORTCUTS.items():
        val = sc.get(k)
        if isinstance(val, str) and 1 <= len(val.strip()) <= 40:
            merged_sc[k] = val.strip()
        else:
            merged_sc[k] = default_v
    cfg["shortcuts"] = merged_sc

    # Floating companion settings sanitization
    fl = cfg.get("floating")
    if not isinstance(fl, dict):
        fl = {}
    merged_fl = dict(DEFAULT_FLOATING)
    merged_fl["alwaysOnTop"] = bool(fl.get("alwaysOnTop", DEFAULT_FLOATING["alwaysOnTop"]))
    merged_fl["hideOnEsc"] = bool(fl.get("hideOnEsc", DEFAULT_FLOATING["hideOnEsc"]))
    try:
        merged_fl["opacity"] = round(max(0.7, min(1.0, float(fl.get("opacity", DEFAULT_FLOATING["opacity"])))), 2)
    except Exception:
        merged_fl["opacity"] = DEFAULT_FLOATING["opacity"]
    try:
        merged_fl["width"] = max(380, min(900, int(fl.get("width", DEFAULT_FLOATING["width"]))))
    except Exception:
        merged_fl["width"] = DEFAULT_FLOATING["width"]
    try:
        merged_fl["height"] = max(380, min(960, int(fl.get("height", DEFAULT_FLOATING["height"]))))
    except Exception:
        merged_fl["height"] = DEFAULT_FLOATING["height"]
    sm = fl.get("sendMode")
    merged_fl["sendMode"] = sm if sm in VALID_FLOATING_SEND_MODES else DEFAULT_FLOATING["sendMode"]
    cfg["floating"] = merged_fl


class TabComposerEngine:
    def __init__(self, data_dir: str | None = None) -> None:
        env_dir = (data_dir or os.environ.get("PLUGIN_DATA") or "").strip()
        if env_dir and "${PLUGIN_DATA}" not in env_dir:
            self.data_dir = pathlib.Path(env_dir)
        else:
            self.data_dir = _fallback_data_dir()
        self.fallback_dir = _fallback_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"
        self.stats_path = self.data_dir / "stats.json"

        self._lock = threading.RLock()
        self._config = self._load_config()
        self._stats = self._load_stats()
        self._cache: collections.OrderedDict[str, tuple[float, dict[str, Any]]] = collections.OrderedDict()
        self._cache_max = 96
        self._file_cache: dict[str, tuple[float, list[str]]] = {}
        self._http_client: Any = None
        self._http_proxy_sig: str = ""

    def _request_json(
        self,
        method: str,
        url: str,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        proxy_url: str = "",
        timeout: float = 8.5,
    ) -> tuple[int, str]:
        req_headers: dict[str, str] = {}
        if payload is not None:
            req_headers["Content-Type"] = "application/json"
        if headers:
            req_headers.update(headers)

        if httpx is not None:
            client = self._get_httpx_client(proxy_url)
            resp = client.request(method, url, headers=req_headers, json=payload, timeout=timeout)
            return resp.status_code, resp.text

        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
            if proxy_url.strip()
            else urllib.request.build_opener()
        )
        try:
            with opener.open(req, timeout=timeout) as resp:
                return int(resp.status), resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            return int(err.code), err.read().decode("utf-8", errors="replace")

    def _get_httpx_client(self, proxy_url: str = "") -> Any:
        with self._lock:
            sig = proxy_url.strip()
            if self._http_client is not None and self._http_proxy_sig == sig:
                return self._http_client
            if self._http_client is not None:
                try:
                    self._http_client.close()
                except Exception:
                    pass
            kwargs: dict[str, Any] = {
                "timeout": httpx.Timeout(8.5, connect=4.0),
                "follow_redirects": True,
            }
            if sig:
                kwargs["proxy"] = sig
            self._http_client = httpx.Client(**kwargs)
            self._http_proxy_sig = sig
            return self._http_client

    def _load_config(self) -> dict[str, Any]:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        for candidate in (self.config_path, self.fallback_dir / "config.json"):
            if candidate.exists():
                try:
                    raw = json.loads(candidate.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        cfg = _deep_merge(cfg, raw)
                        break
                except Exception:
                    pass
        if cfg["providers"]["openai"].get("model") == "gpt-4.1-nano":
            cfg["providers"]["openai"]["model"] = "gpt-5.4-mini"
        _clamp_config_values(cfg)

        if not cfg["providers"]["openai"].get("apiKey"):
            env_oa = (os.environ.get("OPENAI_API_KEY") or "").strip()
            if env_oa:
                cfg["providers"]["openai"]["apiKey"] = env_oa
        if not cfg["providers"]["gemini"].get("apiKey"):
            env_k = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
            if env_k:
                cfg["providers"]["gemini"]["apiKey"] = env_k
        if not cfg["providers"]["openai_compat"].get("apiKey"):
            env_o = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
            if env_o:
                cfg["providers"]["openai_compat"]["apiKey"] = env_o
        return cfg

    def _save_config_disk(self, cfg: dict[str, Any]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.config_path)

    # ------------------------------------------------------------------
    # Local Usage Statistics (never uploaded; stored in PLUGIN_DATA)
    # ------------------------------------------------------------------
    @staticmethod
    def _empty_stats() -> dict[str, Any]:
        return {
            "predictions": 0,
            "aiPredictions": 0,
            "cacheHits": 0,
            "accepts": 0,
            "partialAccepts": 0,
            "charsAccepted": 0,
            "messagesSent": 0,
            "totalLatencyMs": 0,
            "latencySamples": 0,
            "byProvider": {},
            "since": int(time.time()),
        }

    def _load_stats(self) -> dict[str, Any]:
        base = self._empty_stats()
        if self.stats_path.exists():
            try:
                raw = json.loads(self.stats_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    base.update(raw)
                    if not isinstance(base.get("byProvider"), dict):
                        base["byProvider"] = {}
            except Exception:
                pass
        return base

    def _save_stats_disk(self, stats: dict[str, Any]) -> None:
        try:
            self.stats_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.stats_path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.stats_path)
        except Exception:
            pass

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            s = json.loads(json.dumps(self._stats))
        preds = int(s.get("predictions", 0))
        total_accepts = int(s.get("accepts", 0)) + int(s.get("partialAccepts", 0))
        samples = int(s.get("latencySamples", 0))
        avg_lat = int(round(s.get("totalLatencyMs", 0) / samples)) if samples > 0 else 0
        accept_rate = round(min(100.0, (total_accepts / preds) * 100.0), 1) if preds > 0 else 0.0
        cache_rate = round(min(100.0, (int(s.get("cacheHits", 0)) / preds) * 100.0), 1) if preds > 0 else 0.0
        s["totalAccepts"] = total_accepts
        s["avgLatencyMs"] = avg_lat
        s["acceptRate"] = accept_rate
        s["cacheHitRate"] = cache_rate
        return s

    def record_event(self, event: str, chars: int = 0) -> dict[str, Any]:
        ev = (event or "").strip().lower()
        n_chars = max(0, min(10000, int(chars or 0)))
        with self._lock:
            if ev == "accept":
                self._stats["accepts"] = int(self._stats.get("accepts", 0)) + 1
                self._stats["charsAccepted"] = int(self._stats.get("charsAccepted", 0)) + n_chars
            elif ev == "partial_accept":
                self._stats["partialAccepts"] = int(self._stats.get("partialAccepts", 0)) + 1
                self._stats["charsAccepted"] = int(self._stats.get("charsAccepted", 0)) + n_chars
            elif ev == "send":
                self._stats["messagesSent"] = int(self._stats.get("messagesSent", 0)) + 1
            self._save_stats_disk(self._stats)
        return self.get_stats()

    def reset_stats(self) -> dict[str, Any]:
        with self._lock:
            self._stats = self._empty_stats()
            self._save_stats_disk(self._stats)
        return self.get_stats()

    def _record_prediction_stat(self, provider: str, latency_ms: int, from_cache: bool, is_ai: bool) -> None:
        with self._lock:
            self._stats["predictions"] = int(self._stats.get("predictions", 0)) + 1
            if from_cache:
                self._stats["cacheHits"] = int(self._stats.get("cacheHits", 0)) + 1
            elif is_ai:
                self._stats["aiPredictions"] = int(self._stats.get("aiPredictions", 0)) + 1
                self._stats["totalLatencyMs"] = int(self._stats.get("totalLatencyMs", 0)) + max(0, int(latency_ms))
                self._stats["latencySamples"] = int(self._stats.get("latencySamples", 0)) + 1
                by_p = self._stats.setdefault("byProvider", {})
                by_p[provider] = int(by_p.get(provider, 0)) + 1
            self._save_stats_disk(self._stats)

    def get_model_catalog(self) -> dict[str, Any]:
        return MODEL_CATALOG

    def get_sanitized_config(self) -> dict[str, Any]:
        with self._lock:
            cfg = json.loads(json.dumps(self._config))
        for pname in ("openai", "gemini", "openai_compat"):
            p = cfg["providers"].get(pname, {})
            key = str(p.get("apiKey") or "")
            p["hasApiKey"] = bool(key.strip())
            p["apiKeyMasked"] = _mask_key(key)
            p["apiKey"] = ""
        cfg["providers"]["ollama"]["hasApiKey"] = True
        return cfg

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cfg = json.loads(json.dumps(self._config))
            for top_key in (
                "provider",
                "enabled",
                "debounceMs",
                "minChars",
                "maxTokens",
                "temperature",
                "topP",
                "reasoningEffort",
                "timeoutSec",
                "contextTurns",
                "style",
                "customPromptHint",
                "sendKey",
                "includeWorkspaceFiles",
                "autoTriggerAfterAccept",
                "enableAnimations",
                "proxyUrl",
            ):
                if top_key in patch and patch[top_key] is not None:
                    cfg[top_key] = patch[top_key]

            if isinstance(patch.get("shortcuts"), dict):
                cfg.setdefault("shortcuts", dict(DEFAULT_SHORTCUTS))
                for k, v in patch["shortcuts"].items():
                    if k in DEFAULT_SHORTCUTS and isinstance(v, str) and v.strip():
                        cfg["shortcuts"][k] = v.strip()

            if isinstance(patch.get("floating"), dict):
                cfg.setdefault("floating", dict(DEFAULT_FLOATING))
                for k, v in patch["floating"].items():
                    if k in DEFAULT_FLOATING and v is not None:
                        cfg["floating"][k] = v

            _clamp_config_values(cfg)

            p_patch = patch.get("providers")
            if isinstance(p_patch, dict):
                for pname in VALID_PROVIDERS:
                    sub = p_patch.get(pname)
                    if not isinstance(sub, dict):
                        continue
                    target = cfg["providers"].setdefault(pname, {})
                    for field, val in sub.items():
                        if field == "clearApiKey" and val:
                            target["apiKey"] = ""
                        elif field == "apiKey":
                            if isinstance(val, str) and val.strip():
                                target["apiKey"] = val.strip()
                        elif field in ("baseUrl", "model", "preset") and isinstance(val, str):
                            target[field] = val.strip()

            self._config = cfg
            self._cache.clear()
            self._save_config_disk(cfg)
        return self.get_sanitized_config()

    def _merge_override_config(self, override: dict[str, Any] | None) -> dict[str, Any]:
        with self._lock:
            cfg = json.loads(json.dumps(self._config))
        if isinstance(override, dict):
            for k in (
                "provider",
                "proxyUrl",
                "style",
                "customPromptHint",
                "temperature",
                "topP",
                "maxTokens",
                "reasoningEffort",
                "timeoutSec",
                "contextTurns",
                "minChars",
            ):
                if k in override and override[k] is not None:
                    cfg[k] = override[k]
            p_over = override.get("providers")
            if isinstance(p_over, dict):
                for pname in VALID_PROVIDERS:
                    sub = p_over.get(pname)
                    if not isinstance(sub, dict):
                        continue
                    target = cfg["providers"].setdefault(pname, {})
                    for k, v in sub.items():
                        if k == "apiKey" and (not isinstance(v, str) or not v.strip()):
                            continue
                        if isinstance(v, str):
                            target[k] = v.strip()
            _clamp_config_values(cfg)
        return cfg

    # ------------------------------------------------------------------
    # Live Official Model List Discovery
    # ------------------------------------------------------------------
    def list_models(self, override: dict[str, Any] | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        cfg = self._merge_override_config(override)
        provider = cfg["provider"]
        p_cfg = cfg["providers"][provider]
        proxy_url = str(cfg.get("proxyUrl") or "")
        timeout = max(float(cfg.get("timeoutSec", 8.5)), 8.0)

        try:
            models: list[dict[str, str]] = []
            endpoint = ""

            if provider == "gemini":
                api_key = str(p_cfg.get("apiKey") or "").strip()
                if not api_key:
                    raise ValueError("请先填入 Gemini API Key，再从官方接口拉取可用模型列表")
                base_url = str(p_cfg.get("baseUrl") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
                endpoint = f"{base_url}/models?pageSize=200"
                status, body = self._request_json(
                    "GET", endpoint, headers={"x-goog-api-key": api_key}, proxy_url=proxy_url, timeout=timeout
                )
                if status >= 400:
                    raise RuntimeError(self._extract_http_error("Gemini", status, body))
                data = json.loads(body)
                seen: set[str] = set()
                for item in data.get("models") or []:
                    if not isinstance(item, dict):
                        continue
                    methods = item.get("supportedGenerationMethods") or []
                    if methods and "generateContent" not in methods:
                        continue
                    raw_name = str(item.get("name") or "")
                    mid = raw_name[7:] if raw_name.startswith("models/") else raw_name
                    if not mid or mid in seen:
                        continue
                    if any(h in mid.lower() for h in NON_CHAT_MODEL_HINTS):
                        continue
                    seen.add(mid)
                    models.append(
                        {
                            "id": mid,
                            "name": str(item.get("displayName") or mid),
                            "desc": str(item.get("description") or "")[:90],
                        }
                    )

            elif provider in ("openai", "openai_compat"):
                api_key = str(p_cfg.get("apiKey") or "").strip()
                if not api_key:
                    label = "OpenAI" if provider == "openai" else "当前接口"
                    raise ValueError(f"请先填入 {label} API Key，再从官方接口拉取可用模型列表")
                default_base = (
                    "https://api.openai.com/v1" if provider == "openai" else "https://api.deepseek.com/v1"
                )
                base_url = str(p_cfg.get("baseUrl") or default_base).rstrip("/")
                if base_url.endswith("/chat/completions"):
                    base_url = base_url[: -len("/chat/completions")]
                endpoint = f"{base_url}/models"
                status, body = self._request_json(
                    "GET", endpoint, headers={"Authorization": f"Bearer {api_key}"}, proxy_url=proxy_url, timeout=timeout
                )
                if status >= 400:
                    raise RuntimeError(self._extract_http_error("API", status, body))
                data = json.loads(body)
                raw_list = data.get("data") if isinstance(data, dict) else data
                if not isinstance(raw_list, list):
                    raw_list = []
                seen = set()
                for item in raw_list:
                    if not isinstance(item, dict):
                        continue
                    mid = str(item.get("id") or "").strip()
                    if not mid or mid in seen:
                        continue
                    ml = mid.lower()
                    if any(h in ml for h in NON_CHAT_MODEL_HINTS):
                        continue
                    seen.add(mid)
                    owner = str(item.get("owned_by") or "")
                    models.append({"id": mid, "name": str(item.get("name") or mid), "desc": owner})

            elif provider == "ollama":
                base_url = str(p_cfg.get("baseUrl") or "http://127.0.0.1:11434").rstrip("/")
                endpoint = f"{base_url}/api/tags"
                status, body = self._request_json("GET", endpoint, proxy_url="", timeout=6.0)
                if status >= 400:
                    raise RuntimeError(f"Ollama HTTP {status}: {body[:200]}")
                data = json.loads(body)
                for item in data.get("models") or []:
                    if not isinstance(item, dict):
                        continue
                    mid = str(item.get("name") or item.get("model") or "").strip()
                    if not mid:
                        continue
                    size_bytes = item.get("size") or 0
                    size_gb = f"{size_bytes / (1024**3):.1f} GB" if size_bytes else ""
                    param_size = str((item.get("details") or {}).get("parameter_size") or "")
                    desc = " · ".join(x for x in (param_size, size_gb) if x)
                    models.append({"id": mid, "name": mid, "desc": desc})

            models.sort(key=lambda m: _score_model_for_autocomplete(m["id"]))
            return {
                "ok": True,
                "provider": provider,
                "endpoint": endpoint,
                "count": len(models),
                "models": models[:200],
                "latencyMs": int((time.perf_counter() - started) * 1000),
                "error": "",
            }
        except Exception as exc:
            return {
                "ok": False,
                "provider": provider,
                "endpoint": "",
                "count": 0,
                "models": [],
                "latencyMs": int((time.perf_counter() - started) * 1000),
                "error": str(exc),
            }

    @staticmethod
    def _extract_http_error(prefix: str, status: int, body: str) -> str:
        detail = body[:260]
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                err = parsed.get("error")
                if isinstance(err, dict) and err.get("message"):
                    detail = str(err["message"])
                elif isinstance(err, str) and err:
                    detail = err
                elif parsed.get("message"):
                    detail = str(parsed["message"])
        except Exception:
            pass
        return f"{prefix} HTTP {status}: {detail}"

    # ------------------------------------------------------------------
    # Active session & transcript context reading
    # ------------------------------------------------------------------
    def _read_hook_session(self) -> dict[str, Any] | None:
        candidates: list[tuple[float, dict[str, Any]]] = []
        for d in {self.data_dir, self.fallback_dir}:
            p = d / "active_session.json"
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("conversationId"):
                        candidates.append((float(data.get("updatedAt") or p.stat().st_mtime), data))
                except Exception:
                    pass
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    def list_recent_conversations(self, limit: int = 12) -> list[dict[str, Any]]:
        brain_root = pathlib.Path.home() / ".gemini" / "antigravity" / "brain"
        if not brain_root.exists():
            return []
        pattern = str(brain_root / "*" / ".system_generated" / "logs" / "transcript.jsonl")
        paths = glob.glob(pattern)
        paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)

        hook_session = self._read_hook_session()
        hook_conv_id = hook_session.get("conversationId") if hook_session else None

        items: list[dict[str, Any]] = []
        for raw_path in paths[:limit]:
            p = pathlib.Path(raw_path)
            conv_id = p.parents[2].name
            title = self._extract_conversation_title(p) or f"会话 {conv_id[:8]}"
            mtime = os.path.getmtime(raw_path)
            items.append(
                {
                    "conversationId": conv_id,
                    "title": title,
                    "transcriptPath": str(p),
                    "updatedAt": mtime,
                    "isHookActive": conv_id == hook_conv_id,
                }
            )
        return items

    def _extract_conversation_title(self, transcript_path: pathlib.Path) -> str:
        try:
            with transcript_path.open("r", encoding="utf-8", errors="ignore") as f:
                for idx, line in enumerate(f):
                    if idx > 40:
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if obj.get("type") == "USER_INPUT":
                        text = _clean_user_text(str(obj.get("content") or ""))
                        if text:
                            first_line = text.splitlines()[0].strip()
                            return first_line[:48] + ("…" if len(first_line) > 48 else "")
        except Exception:
            pass
        return ""

    def resolve_active_context(self, conversation_id: str | None = None, max_turns_override: int | None = None) -> dict[str, Any]:
        hook_session = self._read_hook_session()
        conversations = self.list_recent_conversations(limit=12)

        selected_conv: dict[str, Any] | None = None
        if conversation_id:
            for c in conversations:
                if c["conversationId"] == conversation_id:
                    selected_conv = c
                    break
            if selected_conv is None:
                cand = (
                    pathlib.Path.home()
                    / ".gemini"
                    / "antigravity"
                    / "brain"
                    / conversation_id
                    / ".system_generated"
                    / "logs"
                    / "transcript.jsonl"
                )
                if cand.exists():
                    selected_conv = {
                        "conversationId": conversation_id,
                        "title": self._extract_conversation_title(cand) or conversation_id[:8],
                        "transcriptPath": str(cand),
                        "updatedAt": os.path.getmtime(cand),
                    }

        if selected_conv is None:
            newest_disk = conversations[0] if conversations else None
            if hook_session and hook_session.get("transcriptPath"):
                tp = pathlib.Path(hook_session["transcriptPath"])
                if tp.exists():
                    hook_mtime = os.path.getmtime(tp)
                    if newest_disk is None or hook_mtime >= newest_disk["updatedAt"] - 5:
                        selected_conv = {
                            "conversationId": hook_session["conversationId"],
                            "title": self._extract_conversation_title(tp) or hook_session["conversationId"][:8],
                            "transcriptPath": str(tp),
                            "updatedAt": hook_mtime,
                        }
            if selected_conv is None:
                selected_conv = newest_disk

        workspace_paths: list[str] = []
        if hook_session:
            for wp in hook_session.get("workspacePaths") or []:
                if wp and os.path.isdir(wp):
                    workspace_paths.append(wp)
            cwd = hook_session.get("cwd") or ""
            if cwd and os.path.isdir(cwd) and cwd not in workspace_paths:
                workspace_paths.append(cwd)

        turns: list[dict[str, str]] = []
        max_turns = int(self._config.get("contextTurns", 6)) if max_turns_override is None else int(max_turns_override)
        if max_turns > 0 and selected_conv and selected_conv.get("transcriptPath"):
            turns = self._read_recent_turns(pathlib.Path(selected_conv["transcriptPath"]), max_turns=max_turns)

        return {
            "conversation": selected_conv,
            "conversations": conversations,
            "workspacePaths": workspace_paths,
            "recentTurns": turns,
        }

    def _read_recent_turns(self, transcript_path: pathlib.Path, max_turns: int = 6) -> list[dict[str, str]]:
        if max_turns <= 0 or not transcript_path.exists():
            return []
        messages: list[dict[str, str]] = []
        try:
            size = transcript_path.stat().st_size
            with transcript_path.open("rb") as fb:
                if size > 262_144:
                    fb.seek(size - 262_144)
                    fb.readline()
                raw_lines = fb.read().decode("utf-8", errors="ignore").splitlines()
            for line in raw_lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                step_type = obj.get("type")
                if step_type == "USER_INPUT":
                    txt = _clean_user_text(str(obj.get("content") or ""))
                    if txt:
                        messages.append({"role": "user", "text": txt[:600]})
                elif step_type == "PLANNER_RESPONSE":
                    txt = SECRET_REDACT_RE.sub("[REDACTED_KEY]", str(obj.get("content") or "").strip())
                    if txt:
                        messages.append({"role": "assistant", "text": txt[:600]})
        except Exception:
            pass
        return messages[-max(2, max_turns * 2) :]

    def list_workspace_files(self, workspace_paths: list[str], limit: int = 250) -> list[str]:
        if not workspace_paths:
            return []
        root = workspace_paths[0]
        now = time.time()
        with self._lock:
            cached = self._file_cache.get(root)
            if cached and now - cached[0] < 30.0:
                return cached[1][:limit]

        results: list[str] = []
        root_path = pathlib.Path(root)
        try:
            for dirpath, dirnames, filenames in os.walk(root_path):
                rel_dir = pathlib.Path(dirpath).relative_to(root_path)
                depth = len(rel_dir.parts)
                dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")]
                if depth >= 4:
                    dirnames[:] = []
                for fname in filenames:
                    if fname.startswith("."):
                        continue
                    rel = (rel_dir / fname).as_posix() if depth > 0 else fname
                    results.append(rel)
                    if len(results) >= 600:
                        break
                if len(results) >= 600:
                    break
        except Exception:
            pass

        with self._lock:
            self._file_cache[root] = (now, results)
        return results[:limit]

    def search_workspace_files(self, query: str, conversation_id: str | None = None, limit: int = 15) -> list[str]:
        ctx = self.resolve_active_context(conversation_id)
        files = self.list_workspace_files(ctx.get("workspacePaths") or [], limit=600)
        q = (query or "").strip().lower()
        if not q:
            return files[:limit]
        scored: list[tuple[int, str]] = []
        for f in files:
            fl = f.lower()
            base = fl.rsplit("/", 1)[-1]
            if base.startswith(q):
                scored.append((0, f))
            elif q in base:
                scored.append((1, f))
            elif q in fl:
                scored.append((2, f))
            else:
                it = iter(fl)
                if all(ch in it for ch in q):
                    scored.append((3, f))
        scored.sort(key=lambda x: (x[0], len(x[1]), x[1]))
        return [f for _, f in scored[:limit]]

    # ------------------------------------------------------------------
    # Sentence-Anchored Completion Prompt & Provider Calls
    # ------------------------------------------------------------------
    def _build_anchored_prompt(
        self,
        prefix: str,
        suffix: str,
        turns: list[dict[str, str]],
        workspace_files: list[str],
        cfg: dict[str, Any],
    ) -> tuple[str, str, str]:
        style = str(cfg.get("style") or "balanced")
        system_prompt = SYSTEM_PROMPTS.get(style, SYSTEM_PROMPTS["balanced"])
        custom_hint = str(cfg.get("customPromptHint") or "").strip()
        if custom_hint:
            system_prompt += f"\n\n用户额外偏好：{custom_hint}"

        earlier, anchor = _extract_anchor_window(prefix)
        parts: list[str] = []
        if turns:
            conv_lines = []
            for t in turns[-10:]:
                label = "用户" if t["role"] == "user" else "助手"
                compact = t["text"].replace("\n", " ")[:240]
                conv_lines.append(f"{label}: {compact}")
            parts.append("[最近对话上下文]\n" + "\n".join(conv_lines))

        if workspace_files:
            parts.append("[工作区文件]\n" + ", ".join(workspace_files[:30]))

        if earlier.strip():
            parts.append("[草稿前文]\n" + earlier[-400:])

        parts.append(f"[当前句前缀]\n{anchor}")
        if suffix.strip():
            parts.append(f"[光标后已有文本（衔接但不要重复）]\n{suffix[:200]}")

        parts.append(f'请返回 JSON，其中 "sentence" 必须严格以 {json.dumps(anchor, ensure_ascii=False)} 开头并自然补完：')
        return system_prompt, "\n\n".join(parts), anchor

    def _call_gemini(
        self,
        p_cfg: dict[str, Any],
        cfg: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
    ) -> str:
        api_key = str(p_cfg.get("apiKey") or "").strip()
        if not api_key:
            raise ValueError("未配置 Gemini API Key")
        base_url = str(p_cfg.get("baseUrl") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        model = str(p_cfg.get("model") or "gemini-2.5-flash-lite").strip()
        url = f"{base_url}/models/{model}:generateContent"

        temperature = float(cfg.get("temperature", 0.25))
        top_p = float(cfg.get("topP", 1.0))
        effort = str(cfg.get("reasoningEffort") or "auto")
        proxy_url = str(cfg.get("proxyUrl") or "")
        timeout = float(cfg.get("timeoutSec", 8.5))

        gen_cfg: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max(max_tokens, 96),
            "responseMimeType": "application/json",
        }
        if top_p < 1.0:
            gen_cfg["topP"] = top_p

        use_thinking_cfg = "2.5" in model or "flash" in model
        if use_thinking_cfg:
            budget_map = {"auto": 0, "none": 0, "minimal": 256, "low": 1024, "medium": 2048}
            gen_cfg["thinkingConfig"] = {"thinkingBudget": budget_map.get(effort, 0)}

        headers = {"x-goog-api-key": api_key}
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }

        status, body = self._request_json(
            "POST", url, payload=payload, headers=headers, proxy_url=proxy_url, timeout=timeout
        )
        if status == 400:
            low = body.lower()
            retried = False
            if use_thinking_cfg and "thinking" in low:
                payload["generationConfig"].pop("thinkingConfig", None)
                retried = True
            if "responsemimetype" in low or "json" in low:
                payload["generationConfig"].pop("responseMimeType", None)
                retried = True
            if retried:
                status, body = self._request_json(
                    "POST", url, payload=payload, headers=headers, proxy_url=proxy_url, timeout=timeout
                )
        if status >= 400:
            raise RuntimeError(self._extract_http_error("Gemini", status, body))

        data = json.loads(body)
        candidates = data.get("candidates") or []
        if not candidates:
            return ""
        parts = candidates[0].get("content", {}).get("parts") or []
        chunks = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought")]
        return "".join(chunks)

    def _call_openai_style(
        self,
        p_cfg: dict[str, Any],
        cfg: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        default_base_url: str,
        default_model: str,
        label: str,
    ) -> str:
        api_key = str(p_cfg.get("apiKey") or "").strip()
        if not api_key:
            raise ValueError(f"未配置 {label} API Key")
        base_url = str(p_cfg.get("baseUrl") or default_base_url).rstrip("/")
        model = str(p_cfg.get("model") or default_model).strip()
        url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"

        temperature = float(cfg.get("temperature", 0.25))
        top_p = float(cfg.get("topP", 1.0))
        effort = str(cfg.get("reasoningEffort") or "auto")
        proxy_url = str(cfg.get("proxyUrl") or "")
        timeout = float(cfg.get("timeoutSec", 8.5))

        headers = {"Authorization": f"Bearer {api_key}"}
        family = _openai_model_family(model)
        token_budget = max(max_tokens, 96)

        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        if family == "gpt5_none":
            eff = "none" if effort == "auto" else effort
            payload["reasoning_effort"] = eff
            payload["max_completion_tokens"] = token_budget if eff == "none" else max(token_budget, 180)
            if eff == "none":
                payload["temperature"] = temperature
                if top_p < 1.0:
                    payload["top_p"] = top_p
        elif family == "gpt5_minimal":
            eff = "minimal" if effort in ("auto", "none") else effort
            payload["reasoning_effort"] = eff
            payload["max_completion_tokens"] = max(token_budget, 140)
        elif family == "o_series":
            if effort in ("low", "medium"):
                payload["reasoning_effort"] = effort
            payload["max_completion_tokens"] = max(token_budget, 160)
        else:
            payload["temperature"] = temperature
            if top_p < 1.0:
                payload["top_p"] = top_p
            payload["max_tokens"] = token_budget

        status, body = self._request_json(
            "POST", url, payload=payload, headers=headers, proxy_url=proxy_url, timeout=timeout
        )

        for _ in range(2):
            if status != 400:
                break
            low = body.lower()
            retried = False
            if "reasoning_effort" in low and "reasoning_effort" in payload:
                cur_eff = payload.get("reasoning_effort")
                if cur_eff == "minimal" and "'none'" in low:
                    payload["reasoning_effort"] = "none"
                elif cur_eff == "none" and "'minimal'" in low:
                    payload["reasoning_effort"] = "minimal"
                else:
                    payload.pop("reasoning_effort", None)
                retried = True
            if "response_format" in low and "response_format" in payload:
                payload.pop("response_format", None)
                retried = True
            if "max_completion_tokens" in low and "max_tokens" in payload:
                payload["max_completion_tokens"] = max(payload.pop("max_tokens"), 120)
                retried = True
            elif "max_tokens" in low and "max_completion_tokens" in payload:
                payload["max_tokens"] = payload.pop("max_completion_tokens")
                retried = True
            if "temperature" in low and "temperature" in payload:
                payload.pop("temperature", None)
                retried = True
            if "top_p" in low and "top_p" in payload:
                payload.pop("top_p", None)
                retried = True
            if not retried:
                break
            status, body = self._request_json(
                "POST", url, payload=payload, headers=headers, proxy_url=proxy_url, timeout=timeout
            )

        if status >= 400:
            raise RuntimeError(self._extract_http_error(label, status, body))

        data = json.loads(body)
        choices = data.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            return "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
        return str(content or "")

    def _call_ollama(
        self,
        p_cfg: dict[str, Any],
        cfg: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
    ) -> str:
        base_url = str(p_cfg.get("baseUrl") or "http://127.0.0.1:11434").rstrip("/")
        model = str(p_cfg.get("model") or "qwen2.5:1.5b").strip()
        timeout = float(cfg.get("timeoutSec", 8.5))
        url = f"{base_url}/api/chat"
        options: dict[str, Any] = {
            "temperature": float(cfg.get("temperature", 0.25)),
            "num_predict": max(max_tokens, 96),
        }
        top_p = float(cfg.get("topP", 1.0))
        if top_p < 1.0:
            options["top_p"] = top_p
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "format": "json",
            "stream": False,
            "options": options,
        }
        status, body = self._request_json("POST", url, payload=payload, headers=None, proxy_url="", timeout=timeout)
        if status >= 400:
            raise RuntimeError(f"Ollama HTTP {status}: {body[:200]}")
        data = json.loads(body)
        return str((data.get("message") or {}).get("content") or "")

    def _dispatch_provider(
        self,
        provider: str,
        p_cfg: dict[str, Any],
        cfg: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
    ) -> str:
        if provider == "openai":
            return self._call_openai_style(
                p_cfg,
                cfg,
                system_prompt,
                user_prompt,
                max_tokens,
                default_base_url="https://api.openai.com/v1",
                default_model="gpt-5.4-mini",
                label="OpenAI",
            )
        if provider == "gemini":
            return self._call_gemini(p_cfg, cfg, system_prompt, user_prompt, max_tokens)
        if provider == "openai_compat":
            return self._call_openai_style(
                p_cfg,
                cfg,
                system_prompt,
                user_prompt,
                max_tokens,
                default_base_url="https://api.deepseek.com/v1",
                default_model="deepseek-chat",
                label="OpenAI 兼容 API",
            )
        if provider == "ollama":
            return self._call_ollama(p_cfg, cfg, system_prompt, user_prompt, max_tokens)
        raise ValueError(f"Unsupported provider: {provider}")

    def _local_heuristic_predict(
        self,
        prefix: str,
        turns: list[dict[str, str]],
        workspace_files: list[str],
    ) -> str:
        if not prefix or len(prefix.strip()) < 2:
            return ""

        tok_m = re.search(r"([A-Za-z0-9_./\\-]{2,})$", prefix)
        if tok_m:
            token = tok_m.group(1)
            tl = token.lower()
            for f in workspace_files:
                base = f.rsplit("/", 1)[-1]
                if base.lower().startswith(tl) and len(base) > len(token):
                    return base[len(token) :]
                if f.lower().startswith(tl) and len(f) > len(token):
                    return f[len(token) :]
            corpus = "\n".join(t["text"] for t in turns[-6:])
            for ident in re.findall(r"[A-Za-z_][A-Za-z0-9_.-]{3,}", corpus):
                if ident.lower().startswith(tl) and len(ident) > len(token):
                    return ident[len(token) :]

        tail = prefix[-12:].strip()
        if len(tail) >= 2:
            corpus = "\n".join(t["text"] for t in reversed(turns[-6:]))
            for n in range(min(len(tail), 8), 1, -1):
                needle = tail[-n:]
                idx = corpus.find(needle)
                if idx != -1:
                    after = corpus[idx + len(needle) : idx + len(needle) + 28]
                    m_stop = re.search(r"[\n。！？!?；;]", after)
                    cand = after[: m_stop.start() + 1] if m_stop else after
                    cand = cand.strip("\r\n ")
                    if len(cand) >= 2:
                        return cand

        phrase_map = [
            ("帮我", "检查一下当前代码并给出优化建议"),
            ("请帮我", "分析这个问题的原因并直接修复"),
            ("把", "刚才修改的内容整理一下并跑一遍验证"),
            ("能不", "能顺便把相关的单元测试也补上"),
            ("顺便", "检查一下有没有边界情况或报错"),
            ("为什么", "这里会报错？请帮我定位根因"),
            ("总结", "一下刚才的改动和接下来的步骤"),
            ("帮我写", "一个清晰可运行的完整实现"),
            ("帮我改", "一下这个部分的交互和样式"),
            ("Please ", "review the recent changes and verify everything passes."),
            ("Can you ", "explain how this works and suggest improvements?"),
            ("Fix ", "the issue and add a quick verification check."),
        ]
        for k, v in phrase_map:
            if prefix.endswith(k):
                return v
        return ""

    def predict(
        self,
        prefix: str,
        suffix: str = "",
        conversation_id: str | None = None,
        force_fresh: bool = False,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        with self._lock:
            cfg = json.loads(json.dumps(self._config))

        if not cfg.get("enabled", True):
            return {
                "completion": "",
                "mode": "disabled",
                "provider": cfg.get("provider"),
                "model": "",
                "latencyMs": 0,
                "fromCache": False,
                "error": "",
            }

        min_chars = int(cfg.get("minChars", 2))
        if not prefix or (not force_fresh and len(prefix.strip()) < min_chars):
            return {
                "completion": "",
                "mode": "idle",
                "provider": cfg.get("provider"),
                "model": "",
                "latencyMs": 0,
                "fromCache": False,
                "error": "",
            }

        ctx = self.resolve_active_context(conversation_id, max_turns_override=int(cfg.get("contextTurns", 6)))
        turns = ctx.get("recentTurns") or []
        workspace_files = (
            self.list_workspace_files(ctx.get("workspacePaths") or [], limit=60)
            if cfg.get("includeWorkspaceFiles", True)
            else []
        )
        active_conv = ctx.get("conversation") or {}
        conv_sig = f"{active_conv.get('conversationId', '')}:{len(turns)}"

        provider = str(cfg.get("provider") or "openai")
        p_cfg = cfg["providers"].get(provider, {})
        model = str(p_cfg.get("model") or "")
        max_tokens = int(cfg.get("maxTokens", 96))
        style = str(cfg.get("style") or "balanced")
        if style == "prompt_enhance":
            max_tokens = max(max_tokens, 140)

        cache_key = (
            f"{provider}|{model}|{style}|{cfg.get('temperature')}|{cfg.get('topP')}|"
            f"{cfg.get('reasoningEffort')}|{max_tokens}|{cfg.get('customPromptHint', '')}|"
            f"{conv_sig}|{prefix[-240:]}|{suffix[:80]}"
        )
        if not force_fresh:
            with self._lock:
                hit = self._cache.get(cache_key)
                if hit and (time.time() - hit[0] < 45.0):
                    self._cache.move_to_end(cache_key)
                    res = dict(hit[1])
                    res["fromCache"] = True
                    res["latencyMs"] = int((time.perf_counter() - started) * 1000)
                    if res.get("completion"):
                        self._record_prediction_stat(provider, res["latencyMs"], from_cache=True, is_ai=True)
                    return res

        needs_key = provider in ("openai", "gemini", "openai_compat")
        if needs_key and not str(p_cfg.get("apiKey") or "").strip():
            comp = self._local_heuristic_predict(prefix, turns, workspace_files)
            lat = int((time.perf_counter() - started) * 1000)
            if comp:
                self._record_prediction_stat("local", lat, from_cache=False, is_ai=False)
            return {
                "completion": comp,
                "mode": "local_fallback",
                "provider": provider,
                "model": "local-heuristic",
                "latencyMs": lat,
                "fromCache": False,
                "contextTitle": active_conv.get("title") or "",
                "contextTurns": len(turns),
                "error": "",
            }

        system_prompt, user_prompt, anchor = self._build_anchored_prompt(prefix, suffix, turns, workspace_files, cfg)
        try:
            raw = self._dispatch_provider(provider, p_cfg, cfg, system_prompt, user_prompt, max_tokens)
            comp = _extract_completion_from_anchored(prefix, anchor, suffix, raw)
            lat = int((time.perf_counter() - started) * 1000)
            result = {
                "completion": comp,
                "mode": "ai",
                "provider": provider,
                "model": model,
                "latencyMs": lat,
                "fromCache": False,
                "contextTitle": active_conv.get("title") or "",
                "contextTurns": len(turns),
                "error": "",
            }
            if comp:
                self._record_prediction_stat(provider, lat, from_cache=False, is_ai=True)
            with self._lock:
                self._cache[cache_key] = (time.time(), result)
                while len(self._cache) > self._cache_max:
                    self._cache.popitem(last=False)
            return result
        except Exception as exc:
            return {
                "completion": "",
                "mode": "error",
                "provider": provider,
                "model": model,
                "latencyMs": int((time.perf_counter() - started) * 1000),
                "fromCache": False,
                "contextTitle": active_conv.get("title") or "",
                "contextTurns": len(turns),
                "error": str(exc),
            }

    def test_connection(self, override: dict[str, Any] | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        cfg = self._merge_override_config(override)
        provider = cfg["provider"]
        p_cfg = cfg["providers"][provider]
        sample_prefix = "帮我检查一下这个函数的"
        sys_p, usr_p, anchor = self._build_anchored_prompt(sample_prefix, "", [], [], cfg)
        try:
            raw = self._dispatch_provider(provider, p_cfg, cfg, sys_p, usr_p, int(cfg.get("maxTokens", 96)))
            sample = _extract_completion_from_anchored(sample_prefix, anchor, "", raw)
            return {
                "ok": True,
                "provider": provider,
                "model": p_cfg.get("model") or "",
                "latencyMs": int((time.perf_counter() - started) * 1000),
                "sample": sample or raw.strip()[:60],
                "error": "",
            }
        except Exception as exc:
            return {
                "ok": False,
                "provider": provider,
                "model": p_cfg.get("model") or "",
                "latencyMs": int((time.perf_counter() - started) * 1000),
                "sample": "",
                "error": str(exc),
            }
