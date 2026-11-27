"""温度证据、异常复核和装车请求的通用资源适配器。

核心规则都在 temperature_control；这些薄服务让 /api/temperature_evidence、
/api/temperature_case 等资源名也能直接使用统一 CRUD/动作协议。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.temperature_control import (
    CASE_MODULE,
    EVIDENCE_MODULE,
    LOADING_MODULE,
    SHIFT_MODULE,
    temperature_control,
)


class TemperatureEvidenceService(BaseModuleService):
    MODULE = EVIDENCE_MODULE
    ENTITY = "温度实测证据"
    OPERATION_TERM = "记录实测"
    LIST_FIELDS = [
        "登记编号", "box_id", "箱号", "packing_id", "包装批ID", "cabinet_id",
        "冷柜编号", "location", "地点", "source", "证据来源", "temperature_c",
        "实测温度", "upper_limit_c", "温度上限", "result", "结果",
        "measured_at", "测量时间", "received_at", "接收时间",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待核", "合格", "超标"]
    ACTION_RULES = {"受理证据": "已受理", "提交确认": "待核"}

    def create_entry(self, values: dict[str, Any]):
        row, error = temperature_control.record_temperature(values)
        if row is None:
            return None, [error or "温度证据登记失败"]
        return row, []

    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None):
        if action in {"受理证据", "受理实测", "确认证据"}:
            return temperature_control.accept_measurement(entry_id, context or {})
        return super().run_action(entry_id, action, context)


class TemperatureCaseService(BaseModuleService):
    MODULE = CASE_MODULE
    ENTITY = "原仓温度异常复核"
    OPERATION_TERM = "异常复核"
    LIST_FIELDS = [
        "异常编号", "box_id", "箱号", "packing_id", "包装批ID", "cabinet_id",
        "冷柜编号", "origin_location", "原仓地点", "reason", "异常原因",
        "reviewer", "复核人", "review_conclusion", "复核结论", "status",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待复核", "待核", "已结案"]
    ACTION_RULES = {
        "异常复核": "已结案",
        "复核异常": "已结案",
        "结案": "已结案",
        "原仓复核": "已结案",
    }

    def create_entry(self, values: dict[str, Any]):
        return temperature_control.open_exception(values), []

    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None):
        if action in self.ACTION_RULES:
            context = context or {}
            return temperature_control.review_exception(entry_id, context)
        return super().run_action(entry_id, action, context)


class LoadingRequestService(BaseModuleService):
    MODULE = LOADING_MODULE
    ENTITY = "装车请求"
    OPERATION_TERM = "提交装车"
    LIST_FIELDS = [
        "登记编号", "request_id", "shipment_id", "box_id", "箱号",
        "packing_id", "包装批ID", "retest_sign_id", "outbound", "出仓状态",
        "message", "submitted_at",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["未出仓", "已出仓"]
    ACTION_RULES = {"确认发运": "已出仓", "重新提交": "已出仓"}

    def create_entry(self, values: dict[str, Any]):
        result = temperature_control.submit_loading(values)
        return result.get("loading_request"), [] if result.get("ok") else [result.get("message", "装车请求被拦截")]

    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None):
        row = self.get_entry(entry_id)
        if row is None:
            return None, f"装车请求 {entry_id} 不存在"
        result = temperature_control.submit_loading(
            shipment_id=row.get("shipment_id"),
            request_id=row.get("request_id"),
            **(context or {}),
        )
        return result.get("loading_request"), result.get("message", "")


class WarehouseShiftService(BaseModuleService):
    MODULE = SHIFT_MODULE
    ENTITY = "仓库班次"
    OPERATION_TERM = "班次结案"
    LIST_FIELDS = ["登记编号", "shift_key", "location", "地点", "shift", "班次", "status", "reviewer", "closed_at"]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["当班中", "已结案"]
    ACTION_RULES = {"结案": "已结案", "当班结案": "已结案"}

    def create_entry(self, values: dict[str, Any]):
        row, message = temperature_control.close_shift(
            values.get("location") or values.get("地点"),
            values.get("shift") or values.get("班次"),
            values.get("reviewer") or values.get("负责人"),
        )
        return row, [] if row is not None else [message]

    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None):
        row = self.get_entry(entry_id)
        if row is None:
            return None, f"班次 {entry_id} 不存在"
        context = context or {}
        result, message = temperature_control.close_shift(
            context.get("location") or row.get("location"),
            context.get("shift") or row.get("shift"),
            context.get("reviewer") or row.get("reviewer"),
        )
        return result, message


temperature_evidence_service = TemperatureEvidenceService()
temperature_case_service = TemperatureCaseService()
loading_request_service = LoadingRequestService()
warehouse_shift_service = WarehouseShiftService()
