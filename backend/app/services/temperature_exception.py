"""温度异常复核资源命名模块。"""
from app.services.temperature_resources import TemperatureCaseService, temperature_case_service


class TemperatureExceptionService(TemperatureCaseService):
    MODULE = "temperature_exception"


temperature_exception_service = temperature_case_service

__all__ = [
    "TemperatureExceptionService",
    "TemperatureCaseService",
    "temperature_exception_service",
    "temperature_case_service",
]
