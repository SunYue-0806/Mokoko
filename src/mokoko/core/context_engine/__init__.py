# -*- coding: UTF-8 -*-
"""上下文引擎：窗口、处理器、压缩、offload、用量和状态。"""

from mokoko.core.context_engine.compression import (
    build_compressed_messages,
    compress_messages,
    is_context_overflow_error,
)
from mokoko.core.context_engine.config import ContextEngineConfig
from mokoko.core.context_engine.content import (
    sanitize_content,
    sanitize_message,
    sanitize_text,
)
from mokoko.core.context_engine.context import SessionModelContext
from mokoko.core.context_engine.context_engine import ContextEngine
from mokoko.core.context_engine.offload import OffloadStore
from mokoko.core.context_engine.processor import (
    ContextProcessor,
    ContextProcessorContext,
    CurrentRoundCompressor,
    DialogueCompressor,
    FullCompactProcessor,
    MessageOffloader,
    MessageSummaryOffloader,
    MicroCompactProcessor,
    RoundLevelCompressor,
    ToolResultBudgetProcessor,
    ToolResultWindowProcessor,
    create_processor,
    default_summarizer,
    register_processor,
)
from mokoko.core.context_engine.token import (
    CharTokenCounter,
    StringLengthCounter,
    TiktokenCounter,
    TokenCounter,
    select_token_counter,
)
from mokoko.core.context_engine.models import (
    ContextStats,
    ContextUsageReport,
    ContextWindow,
    ContextWindowChange,
)

__all__ = [
    "ContextEngine",
    "ContextEngineConfig",
    "ContextWindow",
    "ContextWindowChange",
    "ContextStats",
    "ContextUsageReport",
    "SessionModelContext",
    # token
    "TokenCounter",
    "CharTokenCounter",
    "StringLengthCounter",
    "TiktokenCounter",
    "select_token_counter",
    # 处理器
    "ContextProcessor",
    "ContextProcessorContext",
    "ToolResultBudgetProcessor",
    "ToolResultWindowProcessor",
    "MicroCompactProcessor",
    "MessageOffloader",
    "MessageSummaryOffloader",
    "DialogueCompressor",
    "CurrentRoundCompressor",
    "RoundLevelCompressor",
    "FullCompactProcessor",
    "register_processor",
    "create_processor",
    "default_summarizer",
    # 压缩
    "is_context_overflow_error",
    "compress_messages",
    "build_compressed_messages",
    # offload / 内容
    "OffloadStore",
    "sanitize_text",
    "sanitize_content",
    "sanitize_message",
]
