"""冷链放行命名兼容模块。"""
from app.services.temperature_control import TemperatureControlService, temperature_control


class ColdChainService(TemperatureControlService):
    """命名别名；数据仍写入统一的回温复测签表。"""


cold_chain = temperature_control

__all__ = ["ColdChainService", "TemperatureControlService", "cold_chain", "temperature_control"]
