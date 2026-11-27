"""回温复测签服务单例导出。"""
from app.services.rewarm_retest import RewarmRetestService
from app.services.temperature_control import temperature_control

rewarm_retest_service = temperature_control

__all__ = ["RewarmRetestService", "rewarm_retest_service", "temperature_control"]
