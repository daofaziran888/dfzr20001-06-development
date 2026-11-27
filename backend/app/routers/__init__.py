"""业务路由汇总：具体语义路由必须先于通用 /api/{module}/{entry_id} 注册。"""
from __future__ import annotations

from app.routers import resource, pipeline_routes, temperature_routes

ROUTERS = [temperature_routes, pipeline_routes, resource]
