"""温度/回温复测服务的函数式与单例导出。"""
from __future__ import annotations

from app.services.temperature_control import (
    TemperatureControlService,
    temperature_control,
)

temperature_service = temperature_control
service = temperature_control


def __getattr__(name: str):
    # 让 from app.services.temperature_service import evaluate_release 等直接可用。
    if hasattr(temperature_control, name):
        return getattr(temperature_control, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["TemperatureControlService", "temperature_control", "temperature_service", "service"]
