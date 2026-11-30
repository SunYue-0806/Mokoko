# -*- coding: UTF-8 -*-
"""工具参数 JSON 解析与修复。"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional


def _json_start(text: str) -> int:
    positions = [pos for pos in (text.find("{"), text.find("[")) if pos >= 0]
    return min(positions) if positions else -1


def _repair_json_object(text: str) -> Optional[Dict[str, Any]]:
    """尝试从一段可能畸形/带尾随内容的文本里解析出 JSON 对象。"""
    start = _json_start(text)
    if start < 0:
        return None
    text = text[start:]

    try:
        value, _ = json.JSONDecoder().raw_decode(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass

    stack = []
    in_string = False
    escape = False
    repaired = []
    for char in text:
        if in_string:
            repaired.append(char)
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            repaired.append(char)
            continue
        if char in "{[":
            stack.append(char)
            repaired.append(char)
            continue
        if char in "}]":
            if not stack:
                return None
            opening = stack.pop()
            if (char == "}" and opening != "{") or (char == "]" and opening != "["):
                return None
            repaired.append(char)
            continue
        repaired.append(char)

    if in_string:
        return None
    while stack:
        repaired.append("}" if stack.pop() == "{" else "]")

    try:
        value = json.loads("".join(repaired))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def parse_arguments(arguments: Any) -> Dict[str, Any]:
    """把模型给的工具参数统一成 dict，支持 JSON 字符串和简单修复。"""
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        return dict(arguments)
    if not isinstance(arguments, str):
        raise ValueError(
            f"工具参数必须是 JSON 对象或 JSON 字符串，收到 {type(arguments).__name__}"
        )

    text = arguments.strip()
    if not text:
        return {}
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError:
        decoded = _repair_json_object(text)
        if decoded is None:
            raise ValueError("工具参数不是合法 JSON") from None

    if not isinstance(decoded, dict):
        raise ValueError("工具参数必须是 JSON 对象")
    return decoded


__all__ = ["parse_arguments"]
