"""回温复测签服务的命名兼容模块。"""
from __future__ import annotations

from app.services.temperature_control import (
    TemperatureControlService,
    temperature_control,
)


class RewarmRetestService(TemperatureControlService):
    MODULE = "rewarm_retest"


rewarm_retest_service = temperature_control

__all__ = ["RewarmRetestService", "TemperatureControlService", "rewarm_retest_service", "temperature_control"]
