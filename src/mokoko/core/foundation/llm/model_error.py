# -*- coding: UTF-8 -*-
"""模型请求失败异常。"""

from __future__ import annotations

from typing import Optional


class ModelError(Exception):
    """模型请求失败（网络、HTTP、返回格式等）。"""

    def __init__(
            self,
            message: str,
            *,
            status: Optional[int] = None,
            body: Optional[str] = None,
    ):
        super().__init__(message)
        self.status = status
        self.body = body


__all__ = ["ModelError"]
