"""业务路由汇总：跨模块路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from app.routers import resource, cross_module, rescue

ROUTERS = [cross_module, rescue, resource]