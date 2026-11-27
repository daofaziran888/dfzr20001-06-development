"""回温/回温复测命名兼容模块。"""
from app.services.temperature_control import TemperatureControlService, temperature_control


class RewarmingService(TemperatureControlService):
    """命名别名；数据仍写入统一的回温复测签表。"""


class RewarmingRetestService(TemperatureControlService):
    """命名别名；数据仍写入统一的回温复测签表。"""


rewarming_service = temperature_control

__all__ = [
    "RewarmingService",
    "RewarmingRetestService",
    "TemperatureControlService",
    "rewarming_service",
    "temperature_control",
]
