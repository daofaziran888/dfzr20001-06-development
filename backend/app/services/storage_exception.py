"""仓储异常待办服务命名模块。"""
from app.services.temperature_resources import TemperatureCaseService, temperature_case_service


class StorageExceptionService(TemperatureCaseService):
    MODULE = "storage_exception"


storage_exception_service = temperature_case_service

__all__ = ["StorageExceptionService", "TemperatureCaseService", "storage_exception_service"]
