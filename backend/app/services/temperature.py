"""温度领域服务命名模块。"""
from app.services.temperature_control import TemperatureControlService, temperature_control


class TemperatureService(TemperatureControlService):
    """命名别名；数据仍写入统一的回温复测签表。"""


temperature_service = temperature_control

__all__ = ["TemperatureService", "TemperatureControlService", "temperature_service", "temperature_control"]
