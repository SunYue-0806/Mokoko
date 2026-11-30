# -*- coding: UTF-8 -*-
"""权限相关的简单定义类。"""

from mokoko.harness.security.permission.models.approval_request import ApprovalRequest
from mokoko.harness.security.permission.models.approval_response import ApprovalResponse
from mokoko.harness.security.permission.models.permission_decision import PermissionDecision
from mokoko.harness.security.permission.models.permission_result import PermissionResult

__all__ = [
    "PermissionDecision",
    "PermissionResult",
    "ApprovalRequest",
    "ApprovalResponse",
]
