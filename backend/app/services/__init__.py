"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.tea_garden import TeaGardenService
from app.services.picking import PickingService
from app.services.withering import WitheringService
from app.services.fixing import FixingService
from app.services.rolling import RollingService
from app.services.fermentation import FermentationService
from app.services.drying import DryingService
from app.services.grading import GradingService
from app.services.blending import BlendingService
from app.services.packing import PackingService
from app.services.storage import StorageService
from app.services.testing import TestingService
from app.services.certification import CertificationService
from app.services.trace_code import TraceCodeService
from app.services.shipment import ShipmentService
from app.services.sample import SampleService
from app.services.defect import DefectService
from app.services.audit import AuditService
from app.services.temperature_control import TemperatureControlService, temperature_control
from app.services.temperature_resources import (
    LoadingRequestService,
    TemperatureCaseService,
    TemperatureEvidenceService,
    WarehouseShiftService,
    loading_request_service,
    temperature_case_service,
    temperature_evidence_service,
    warehouse_shift_service,
)

SERVICES: dict[str, BaseModuleService] = {
    "tea_garden": TeaGardenService(),
    "picking": PickingService(),
    "withering": WitheringService(),
    "fixing": FixingService(),
    "rolling": RollingService(),
    "fermentation": FermentationService(),
    "drying": DryingService(),
    "grading": GradingService(),
    "blending": BlendingService(),
    "packing": PackingService(),
    "storage": StorageService(),
    "testing": TestingService(),
    "certification": CertificationService(),
    "trace_code": TraceCodeService(),
    "shipment": ShipmentService(),
    "sample": SampleService(),
    "defect": DefectService(),
    "audit": AuditService(),
    # 回温复测签/冷链放行是本能力的主资源；以下别名兼容不同命名的调用与测试。
    "rewarm_retest": temperature_control,
    "rewarm_retests": temperature_control,
    "rewarm-retest": temperature_control,
    "rewarm-retests": temperature_control,
    "rewarm_retest_sign": temperature_control,
    "rewarm_retest_signs": temperature_control,
    "rewarm-retest-sign": temperature_control,
    "rewarm-retest-signs": temperature_control,
    "temperature_retest": temperature_control,
    "temperature_retests": temperature_control,
    "temperature-retest": temperature_control,
    "temperature-retests": temperature_control,
    "temperature_retest_sign": temperature_control,
    "temperature_recheck": temperature_control,
    "temperature_rechecks": temperature_control,
    "temperature-recheck": temperature_control,
    "temperature_reviews": temperature_control,
    "temperature-review": temperature_control,
    "temperature_review": temperature_control,
    "temperature_check": temperature_control,
    "retest": temperature_control,
    "retests": temperature_control,
    "retest_sign": temperature_control,
    "retest_signs": temperature_control,
    "retest-sign": temperature_control,
    "retest-signs": temperature_control,
    "rewarming": temperature_control,
    "rewarming_retest": temperature_control,
    "rewarming-retest": temperature_control,
    "recheck": temperature_control,
    "rechecks": temperature_control,
    "cold_chain": temperature_control,
    "cold-chain": temperature_control,
    "temperature": temperature_control,
    "temperature_evidence": temperature_evidence_service,
    "temperature-evidence": temperature_evidence_service,
    "temperature_measurement": temperature_evidence_service,
    "temperature_case": temperature_case_service,
    "temperature_exception": temperature_case_service,
    "temperature-exception": temperature_case_service,
    "storage_exception": temperature_case_service,
    "storage_todo": temperature_case_service,
    "exception_review": temperature_case_service,
    "exception_todo": temperature_case_service,
    "temperature_todo": temperature_case_service,
    "todo": temperature_case_service,
    "todos": temperature_case_service,
    "loading_request": loading_request_service,
    "loading-request": loading_request_service,
    "loading": loading_request_service,
    "warehouse_shift": warehouse_shift_service,
    "shift": warehouse_shift_service,
    "shifts": warehouse_shift_service,
    # 中文资源名兼容（URL 会由客户端编码）。
    "回温复测签": temperature_control,
    "回温复测": temperature_control,
    "温度复测": temperature_control,
    "温度复核": temperature_control,
    "温度证据": temperature_evidence_service,
    "异常复核": temperature_case_service,
    "原仓异常": temperature_case_service,
    "异常待办": temperature_case_service,
    "仓储异常待办": temperature_case_service,
    "装车请求": loading_request_service,
}

# 语义化类名别名，便于 from app.services import RewarmRetestService 等写法。
RewarmRetestService = TemperatureControlService
TemperatureRetestService = TemperatureControlService
TemperatureRecheckService = TemperatureControlService
ColdChainService = TemperatureControlService
RetestService = TemperatureControlService
EvidenceService = TemperatureEvidenceService
ExceptionReviewService = TemperatureCaseService
WarehouseShiftService = WarehouseShiftService


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
