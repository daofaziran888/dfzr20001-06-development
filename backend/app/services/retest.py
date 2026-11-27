"""复测服务命名兼容模块。"""
from app.services.temperature_control import TemperatureControlService, temperature_control


class RetestService(TemperatureControlService):
    """命名别名；数据仍写入统一的回温复测签表。"""


retest_service = temperature_control

__all__ = ["RetestService", "TemperatureControlService", "retest_service", "temperature_control"]
