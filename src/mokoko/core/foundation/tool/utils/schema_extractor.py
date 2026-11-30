# -*- coding: UTF-8 -*-
"""从普通函数的签名中自动提取工具入参 Schema。

核心思路：把函数参数"翻译"成一个 Pydantic 模型，再复用 Pydantic 生成
JSON Schema 的能力，省掉手写类型映射表的重复劳动。

支持：基本类型、Optional/Union、Literal、List/Dict/Tuple/Set、
Enum、Pydantic 模型以及 Annotated[..., Field(description=...)]。
"""

from __future__ import annotations

import inspect
import re
from typing import Any, Callable, Dict, Optional, Type, get_args, get_type_hints

from pydantic import BaseModel, Field, create_model
from pydantic.fields import FieldInfo

# 参数说明列表的标题行，例如 "Args:" / "Parameters:"。
_SECTION_PATTERN = re.compile(r"^(args|arguments|parameters)\s*:?\s*$", re.IGNORECASE)
# 段落标题，遇到它们说明参数区已结束。
_BLOCK_PATTERN = re.compile(r"^(returns|raises|yields|examples|notes)\s*:", re.IGNORECASE)
# 单行参数说明，例如 "    query: 搜索关键词"。
_ARG_PATTERN = re.compile(r"^\s+(\w+)\s*:\s*(.+)$")


def humanize_name(name: str) -> str:
    """把变量名转成可读短语，例如 ``user_id`` -> ``user id``。"""
    return name.replace("_", " ").strip()


def extract_description(func: Callable) -> str:
    """提取函数的第一段 docstring 作为工具描述。"""
    doc = inspect.getdoc(func) or ""
    lines = []
    for line in doc.splitlines():
        text = line.strip()
        if not text:
            if lines:  # 第一段结束
                break
            continue
        if _SECTION_PATTERN.match(text) or _BLOCK_PATTERN.match(text):
            break
        lines.append(text)
    return " ".join(lines)


def extract_param_descriptions(func: Callable) -> Dict[str, str]:
    """提取 docstring 里 Google 风格 Args 段的参数说明。

    只做最朴素的解析：``参数名: 说明``，支持缩进续行。
    """
    doc = inspect.getdoc(func) or ""
    descriptions: Dict[str, str] = {}
    inside = False
    current: Optional[str] = None

    for raw in doc.splitlines():
        text = raw.strip()
        if _SECTION_PATTERN.match(text):
            inside = True
            continue
        if not inside:
            continue
        if _BLOCK_PATTERN.match(text):
            break
        if not text:
            continue

        match = _ARG_PATTERN.match(raw)
        if match:
            current = match.group(1)
            descriptions[current] = match.group(2).strip()
        elif current is not None and raw[:1].isspace():
            # 缩进比参数名更深，视为上一行说明的续行。
            descriptions[current] = f"{descriptions[current]} {text}"

    return descriptions


def _annotation_description(annotation: Any) -> Optional[str]:
    """读取 ``Annotated[T, Field(description=...)]`` 上已有的说明。"""
    for meta in get_args(annotation):
        if isinstance(meta, FieldInfo) and meta.description:
            return meta.description
    return None


def build_input_model(func: Callable) -> Type[BaseModel]:
    """根据函数签名构造一个用于校验入参的 Pydantic 模型。"""
    signature = inspect.signature(func)
    try:
        hints = get_type_hints(func, include_extras=True)
    except Exception:
        # 存在无法解析的前向引用时，退回原始注解，保证工具仍可用。
        hints = dict(getattr(func, "__annotations__", {}))
    descriptions = extract_param_descriptions(func)

    fields: Dict[str, Any] = {}
    for name, param in signature.parameters.items():
        # self / cls 以及 *args / **kwargs 不进入工具入参。
        if name in ("self", "cls"):
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue

        annotation = hints.get(name, Any)
        # 说明的优先级：Annotated 上的 Field > docstring 参数说明 > 变量名。
        description = (
                _annotation_description(annotation)
                or descriptions.get(name)
                or humanize_name(name)
        )
        if param.default is inspect.Parameter.empty:
            fields[name] = (annotation, Field(..., description=description))
        else:
            fields[name] = (annotation, Field(default=param.default, description=description))

    return create_model(f"{func.__name__}_Input", **fields)


def _inline_refs(node: Any, defs: Dict[str, Any]) -> Any:
    """把 ``$ref`` 内联展开，并去掉 ``$defs``。

    大模型对 ``$ref`` 的支持并不统一，展开成自包含的 Schema 更稳妥。
    """
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            target = defs.get(name)
            if target is not None:
                merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
                return _inline_refs(merged, defs)
        return {k: _inline_refs(v, defs) for k, v in node.items() if k != "$defs"}
    if isinstance(node, list):
        return [_inline_refs(item, defs) for item in node]
    return node


def _fill_descriptions(node: Any) -> None:
    """给没有说明的属性补一句"变量名可读化"的说明。

    函数参数一般都有说明，但嵌套 Pydantic 模型的字段未必有；补上以后
    模型更容易理解每个字段的含义。
    """
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict):
            for name, prop in properties.items():
                if isinstance(prop, dict) and not prop.get("description"):
                    prop["description"] = humanize_name(name)
        for value in node.values():
            _fill_descriptions(value)
    elif isinstance(node, list):
        for item in node:
            _fill_descriptions(item)


def schema_from_model(model: Type[BaseModel]) -> Dict[str, Any]:
    """把 Pydantic 模型转成自包含的 JSON Schema。"""
    schema = model.model_json_schema()
    inlined = _inline_refs(schema, schema.get("$defs", {}))
    _fill_descriptions(inlined)
    return inlined


def extract_input_schema(func: Callable) -> Dict[str, Any]:
    """提取函数的入参 JSON Schema（自包含、可直接交给模型）。"""
    return schema_from_model(build_input_model(func))


__all__ = [
    "humanize_name",
    "extract_description",
    "extract_param_descriptions",
    "build_input_model",
    "schema_from_model",
    "extract_input_schema",
]
