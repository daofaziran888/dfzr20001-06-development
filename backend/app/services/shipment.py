"""发运交接领域服务：确认发运信息，校验收货方与物流信息完整性，关联溯源码段。

冷链场景下，确认发运还必须关联本包装批/本箱有效的回温复测签。温度规则和
证据快照统一放在 temperature_control 服务，本类只负责把发运动作接入门禁。
"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store
from app.services.temperature_control import temperature_control

class ShipmentService(BaseModuleService):
    MODULE = "shipment"
    ENTITY = "发运单"
    OPERATION_TERM = "确认发运"
    LIST_FIELDS = ["收货方", "物流单号", "发运日期", "承运单位", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["收货方", "物流单号", "发运日期", "承运单位"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认发运": "已确认",
        "提交确认发运": "已确认",
        "确认装车发运": "已确认",
        "装车确认发运": "已确认",
        "装车发运": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = []

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        tracking_no = str(values.get("物流单号", "")).strip()
        if tracking_no:
            existing = [r for r in store.rows(self.MODULE)
                        if r.get("物流单号") == tracking_no and r.get("status") == "已确认"]
            if existing:
                errors.append(f"物流单号 {tracking_no} 已有已确认发运记录")
        return errors

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        context = {**(context or {}), **kwargs}
        confirm_actions = {
            "确认发运", "提交确认发运", "确认装车发运", "装车确认发运", "装车发运",
        }
        entry, message = super().run_action(entry_id, action, context)
        if entry is None:
            return None, message

        # 重复点击已确认发运单时，不重复发资格；若历史单据缺快照则补固化当前可查信息。
        if action in confirm_actions and entry.get("status") == "已确认":
            if not entry.get("temperature_snapshot") and self._requires_temperature_gate(entry, context):
                temperature_control.complete_shipment(entry, context)
            else:
                entry.setdefault("outbound", True)
                entry.setdefault("actual_outbound", True)
                entry.setdefault("出仓状态", "已出仓")
            store.log_event(self.MODULE, int(entry["id"]), "确认发运完成",
                            {"duplicate_or_retry": "无需重复操作" in message})
        return entry, message

    def _requires_temperature_gate(self, entry: dict[str, Any], context: dict[str, Any]) -> bool:
        """有包装/箱/复测签上下文，或调用方明确要求冷链校验时启用新门禁。"""
        if context.get("skip_temperature_gate"):
            return False
        keys = (
            "retest_sign_id", "retest_id", "recheck_id", "sign_id",
            "回温复测签ID", "复测签ID", "回温复测ID",
            "box_id", "boxId", "箱号", "packing_id", "packingId",
            "包装批ID", "packing_batch_id",
        )
        if any(context.get(k) not in (None, "") for k in keys):
            return True
        if any(entry.get(k) not in (None, "") for k in keys):
            return True
        # 能从批次血缘找到包装批时，也必须走回温证据门禁。
        batch_no = entry.get("批次号")
        if batch_no:
            nodes = store.get_batch_lineage_nodes(str(batch_no))
            if any(n.get("module") == "packing" for n in nodes):
                return True
            if store.rows("rewarm_retest"):
                return True
        return False

    def on_confirm(
        self,
        entry: dict[str, Any],
        action: str,
        context: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> tuple[bool, str | None]:
        """发运确认前必须经过冷链证据、资料和批次门禁。"""
        context = {**(context or {}), **kwargs}
        confirm_actions = {
            "确认发运", "提交确认发运", "确认装车发运", "装车确认发运", "装车发运",
        }
        if action not in confirm_actions:
            return True, None

        # 新冷链门禁优先，避免调用方只看到无关的资料缺失提示。
        if self._requires_temperature_gate(entry, context):
            ok, temp_message = temperature_control.gate_shipment_entry(entry, context)
            if not ok:
                return False, temp_message

        batch_no = entry.get("批次号", "")
        if batch_no:
            # 检测报告门禁
            all_testing = [r for r in store.rows("testing") if r.get("status") == "已确认"]
            if not all_testing:
                return False, "缺少已签收的检测报告，不允许确认发运"

            # 认证资质门禁（有效期检查）
            from datetime import datetime
            all_cert = [r for r in store.rows("certification") if r.get("status") == "已确认"]
            valid_cert = False
            for c in all_cert:
                try:
                    expiry = str(c.get("有效期至", ""))[:10]
                    if datetime.strptime(expiry, "%Y-%m-%d") >= datetime.now():
                        valid_cert = True
                        break
                except ValueError:
                    continue
            if not valid_cert:
                return False, "缺少有效期内的认证资质证书，不允许确认发运"

            # 溯源码段已激活
            trace_codes = [r for r in store.rows("trace_code") if r.get("status") == "已确认"]
            if not trace_codes:
                return False, "缺少已激活的溯源码段，不允许确认发运"

            # 包装已确认
            lineage = store.get_batch_lineage_nodes(batch_no)
            for n in lineage:
                if n["module"] == "packing":
                    pack_entry = store.find("packing", n["entry_id"])
                    if pack_entry and pack_entry.get("status") != "已确认":
                        return False, "该批次的包装规格尚未确认，请先确认包装后再发运"

            # 冻结检查
            for n in lineage:
                if store.is_frozen(n["module"], n["entry_id"]):
                    reason = store.get_frozen_reason(n["module"], n["entry_id"])
                    return False, f"批次中存在冻结记录（{reason}），不允许发运"

        # 所有门禁均通过后，由 run_action 在状态流转成功时固化证据，避免资料门禁
        # 随后失败却提前写出“已出仓”快照。
        return True, None

    def confirm_shipment(
        self,
        entry_id: int | str | dict[str, Any] | None = None,
        retest_sign_id: Any = None,
        context: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        """便于测试/脚本直接调用的确认发运方法。

        支持 confirm_shipment(id, sign_id=...)、confirm_shipment(id, {"..."})
        和 confirm_shipment({"id": ..., "retest_sign_id": ...})。
        """
        if isinstance(entry_id, dict):
            values = dict(entry_id)
            entry_id = values.pop("id", values.pop("shipment_id", None))
            context = {**values, **(context or {})}
        elif isinstance(retest_sign_id, dict):
            context = {**retest_sign_id, **(context or {})}
            retest_sign_id = None
        context = dict(context or {})
        if retest_sign_id is not None:
            context["retest_sign_id"] = retest_sign_id
        context.update(kwargs)
        if entry_id is None:
            return None, "缺少发运单 ID"
        return self.run_action(int(entry_id), "确认发运", context)

    def submit_loading(
        self,
        shipment_id: int | str | None = None,
        retest_sign_id: Any = None,
        request_id: str | None = None,
        **values: Any,
    ) -> dict[str, Any]:
        """装车员提交确认发运/装车请求的语义化入口。"""
        if retest_sign_id is not None:
            values["retest_sign_id"] = retest_sign_id
        return temperature_control.submit_loading(
            values, shipment_id=shipment_id, request_id=request_id)

    submit_shipment = confirm_shipment
    confirm_loading = confirm_shipment
    submit_confirmation = confirm_shipment
    confirm = confirm_shipment
    approve = confirm_shipment

    def get_shipped_batches(self) -> list[dict[str, Any]]:
        """获取已发运的批次清单。"""
        return [r for r in store.rows(self.MODULE) if r.get("status") == "已确认"]

    def get_trace_codes_for_shipment(self, shipment_entry_id: int) -> list[dict[str, Any]]:
        """获取关联到发运单的溯源码段。"""
        return [r for r in store.rows("trace_code") if r.get("shipment_id") == shipment_entry_id]

    def get_temperature_evidence(self, shipment_entry_id: int) -> dict[str, Any] | None:
        """回查本发运单成功时实际采用的温度凭证。"""
        return temperature_control.get_shipment_temperature(shipment_entry_id)

    get_used_temperature = get_temperature_evidence
    get_temperature_snapshot = get_temperature_evidence

    def get_shipment_lineage(self, shipment_entry_id: int) -> list[dict[str, Any]]:
        """获取发运单关联的完整批次追溯链。"""
        entry = store.find(self.MODULE, shipment_entry_id)
        if entry is None:
            return []
        batch_no = entry.get("批次号", "")
        if not batch_no:
            return []
        lineage = store.get_lineage(batch_no)
        result = []
        for node in lineage:
            row = store.find(node["module"], node["entry_id"])
            if row:
                result.append({
                    "module": node["module"],
                    "entry_id": node["entry_id"],
                    "status": row.get("status", ""),
                    "data": dict(row),
                })
        return result


shipment_service = ShipmentService()
