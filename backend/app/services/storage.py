"""仓储养护领域服务：监控入库环境参数，跟踪陈化周期与翻仓计划，关联包装批次。"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store
from app.services.temperature_control import parse_temperature, temperature_control

class StorageService(BaseModuleService):
    MODULE = "storage"
    ENTITY = "养护记录"
    OPERATION_TERM = "记录养护"
    LIST_FIELDS = ["入库温度", "入库湿度", "回温阈值", "陈化周期", "翻仓日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["入库温度", "入库湿度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "记录养护": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "回温复测": "待确认",
        "温度复核": "待确认",
        "异常复核": "已确认",
    }
    NEGATIVE_ACTIONS = []

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        temp = parse_temperature(values.get("入库温度"))
        if temp is None:
            temp = store.parse_weight(values.get("入库温度", "0"))
        if temp < -5:
            errors.append("入库温度不宜低于-5℃")
        elif temp > 35:
            errors.append("入库温度不宜高于35℃（需冷藏保管的茶类请使用冷库）")
        humidity = store.parse_weight(values.get("入库湿度", "0"))
        if humidity <= 0 or humidity > 100:
            errors.append("入库湿度应在1-100%之间")
        # 校验关联的包装批次（兼容数字内部 ID 与包装批编号）。
        packing_id = values.get("packing_id")
        if packing_id is not None and str(packing_id).strip():
            packing = None
            try:
                packing = store.find("packing", int(packing_id))
            except (TypeError, ValueError):
                packing = next((p for p in store.rows("packing")
                                if str(p.get("登记编号")) == str(packing_id)
                                or str(p.get("批次号")) == str(packing_id)), None)
            if packing is None:
                errors.append(f"包装批 {packing_id} 不存在")
            elif packing.get("status") != "已确认":
                errors.append(f"包装批 {packing_id} 未确认")
        return errors

    def on_confirm(
        self,
        entry: dict[str, Any],
        action: str,
        context: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> tuple[bool, str | None]:
        context = {**(context or {}), **kwargs}
        if action == "记录养护":
            batch_no = entry.get("批次号", "")
            if batch_no:
                packing_id = entry.get("packing_id")
                if packing_id is not None:
                    packing = store.find("packing", int(packing_id))
                    if packing:
                        entry["packing_name"] = packing.get("登记编号", str(packing_id))
        if action == "回温复测":
            values = {**entry, **context}
            sign, errors = temperature_control.create_entry(values)
            if sign is None:
                return False, "；".join(errors) if errors else "回温复测签登记失败"
            entry["retest_sign_id"] = sign["id"]
            entry["回温复测签ID"] = sign["id"]
            entry["retest_sign_no"] = sign.get("签编号")
        if action in {"异常复核", "温度复核"}:
            case_id = context.get("case_id") or entry.get("case_id") or entry.get("异常编号")
            if case_id:
                case, message = temperature_control.review_exception(case_id, context)
                if case is None:
                    return False, message
                entry["case_status"] = case.get("status")
        return True, None

    def is_overdue_turning(self, entry: dict[str, Any]) -> bool:
        """判断是否超过翻仓期限。"""
        from datetime import datetime
        turning_date = entry.get("翻仓日期", "")
        if not turning_date:
            return False
        try:
            dt = datetime.strptime(str(turning_date)[:10], "%Y-%m-%d")
            return dt < datetime.now()
        except ValueError:
            return False

    def get_storage_status(self, batch_no: str) -> dict[str, Any] | None:
        """获取指定批次的最新仓储养护状态。"""
        rows = store.rows(self.MODULE)
        batch_rows = [r for r in rows if r.get("批次号") == batch_no]
        return batch_rows[-1] if batch_rows else None

    def get_storage_by_packing(self, packing_id: int) -> list[dict[str, Any]]:
        """获取关联到指定包装批的仓储养护记录。"""
        rows = store.rows(self.MODULE)
        return [r for r in rows if r.get("packing_id") == packing_id]

    # ── 回温复测/异常待办的仓储入口 ──

    def create_rewarm_retest(self, values: dict[str, Any]):
        """登记本包装批、本箱的回温复测签。"""
        return temperature_control.create_entry(values)

    create_retest_sign = create_rewarm_retest
    create_temperature_retest = create_rewarm_retest
    create_rewarming_check = create_rewarm_retest
    add_rewarm_retest = create_rewarm_retest

    def record_temperature_evidence(self, values: dict[str, Any]):
        return temperature_control.record_temperature(values)

    def review_temperature_exception(self, case_id: Any, review: Any = None, **kwargs: Any):
        return temperature_control.review_exception(case_id, review, **kwargs)

    def list_temperature_exceptions(self, location: str | None = None, **filters: Any):
        return temperature_control.list_open_exceptions(location=location, **filters)

    def list_exception_todos(self, location: str | None = None):
        """原仓异常待办：未复核的温度暴露不能因目的仓已签收而消失。"""
        return temperature_control.list_open_exceptions(location=location)

    def can_close_shift(self, location: str | None = None, shift: str | None = None) -> bool:
        return temperature_control.can_close_shift(location, shift)

    def close_shift(self, location: str | None = None, shift: str | None = None, reviewer: str | None = None):
        return temperature_control.close_shift(location, shift, reviewer)

    def set_rewarm_threshold(self, values: dict[str, Any]):
        """维护门开超时后的回温判定上限（可按产品/地点生效）。"""
        return temperature_control.set_threshold(values)

    configure_temperature_threshold = set_rewarm_threshold

    def evaluate_rewarm_retest(self, sign_id: Any):
        return temperature_control.evaluate_sign(sign_id)

    def can_box_ship(self, *args: Any, **kwargs: Any) -> bool:
        return temperature_control.can_ship(*args, **kwargs)

    def check_shipment_release(self, *args: Any, **kwargs: Any):
        return temperature_control.check_can_ship(*args, **kwargs)


storage_service = StorageService()
