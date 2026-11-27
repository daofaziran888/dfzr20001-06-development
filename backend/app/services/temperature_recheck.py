"""温度复核命名兼容模块。"""
from app.services.temperature_control import TemperatureControlService, temperature_control


class TemperatureRecheckService(TemperatureControlService):
    """命名别名；数据仍写入统一的回温复测签表。"""


service = temperature_control

__all__ = ["TemperatureRecheckService", "TemperatureControlService", "service", "temperature_control"]
