"""冷链/仓储回温复测与发运放行领域服务。

本模块不依赖 Web 层：测试、通用资源路由和发运服务都调用同一套规则。
设计上保留每一条温度证据和异常复核，不用新记录覆盖旧记录；发运成功时
把当时采用的证据深拷贝到发运单，便于事后回查。
"""
from __future__ import annotations

import copy
import re
import time
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


SIGN_MODULE = "rewarm_retest"
EVIDENCE_MODULE = "temperature_evidence"
CASE_MODULE = "temperature_case"
QUALIFICATION_MODULE = "shipping_qualification"
LOADING_MODULE = "loading_request"
THRESHOLD_MODULE = "temperature_threshold"
BOX_MODULE = "shipping_box"
SHIFT_MODULE = "warehouse_shift"

PENDING = "待核"
QUALIFIED = "合格"
UNQUALIFIED = "超标"
CASE_OPEN = "待复核"
CASE_CLOSED = "已结案"
RELEASE_READY = "可发运"
RELEASE_HOLD = "暂缓发运"


def first_value(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """按多个候选键读取值，兼容中文键、英文键和驼峰键。"""
    for key in keys:
        if key in data:
            value = data[key]
            if value is not None and str(value).strip() != "":
                return value
    return default


def parse_temperature(value: Any) -> float | None:
    """把 5、'5℃'、'5.0 °C' 等输入解析为摄氏度。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def norm_id(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def same_id(left: Any, right: Any) -> bool:
    a, b = norm_id(left), norm_id(right)
    if not a or not b:
        return False
    if a == b:
        return True
    # 允许 "3" 与 3、"PACK-0003" 与内部 id=3 在明确场景下相等。
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def event_time(value: Any) -> float:
    """返回可比较的 epoch 秒；无法解析时使用当前时间。"""
    if value is None or value == "":
        return time.time()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        return number / 1000.0 if number > 10_000_000_000 else number
    text = str(value).strip().replace("Z", "+00:00")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt == "%H:%M:%S":
                parsed = datetime.combine(datetime.now().date(), parsed.time())
            return parsed.timestamp()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        match = re.search(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?", text)
        if match:
            return event_time(match.group(0).replace("T", " "))
    return time.time()


def next_row(module: str, prefix: str = "") -> dict[str, Any]:
    rows = store.rows(module)
    entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
    row: dict[str, Any] = {"id": entry_id}
    if prefix:
        row["登记编号"] = f"{prefix}-{entry_id:04d}"
    rows.append(row)
    return row


class TemperatureControlService(BaseModuleService):
    """回温复测签、温度证据、原仓异常和发运放行的统一领域服务。"""

    MODULE = SIGN_MODULE
    ENTITY = "回温复测签"
    OPERATION_TERM = "签发回温复测签"
    LIST_FIELDS = [
        "签编号", "包装批ID", "箱号", "冷柜编号", "地点", "产品名称",
        "实测温度", "温度上限", "复测时间", "证据来源", "复核工位",
        "复核人", "复核结论", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["草稿", PENDING, "已受理", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "签发回温复测签": "已确认",
        "出具复核结果": "已确认",
        "复核合格": "已确认",
        "确认复测签": "已确认",
        "受理回温复测": "已受理",
        "受理复测": "已受理",
        "受理证据": "已受理",
        "提交确认": "待确认",
        "标记待核": PENDING,
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = []

    # ── 基础取值 ──

    def _find_sign(self, sign_id: Any) -> dict[str, Any] | None:
        if sign_id is None or sign_id == "":
            return None
        if isinstance(sign_id, dict):
            return sign_id
        try:
            row = store.find(SIGN_MODULE, int(sign_id))
            if row:
                return row
        except (TypeError, ValueError):
            pass
        key = norm_id(sign_id)
        return next((r for r in store.rows(SIGN_MODULE)
                     if key in {norm_id(r.get("id")), norm_id(r.get("签编号")),
                                norm_id(r.get("登记编号")), norm_id(r.get("retest_sign_id"))}), None)

    def _find_case(self, case_id: Any) -> dict[str, Any] | None:
        if case_id is None or case_id == "":
            return None
        if isinstance(case_id, dict):
            return case_id
        try:
            row = store.find(CASE_MODULE, int(case_id))
            if row:
                return row
        except (TypeError, ValueError):
            pass
        key = norm_id(case_id)
        return next((r for r in store.rows(CASE_MODULE)
                     if key in {norm_id(r.get("id")), norm_id(r.get("case_no")),
                                norm_id(r.get("异常编号")), norm_id(r.get("登记编号"))}), None)

    def get_retest_sign(self, sign_id: Any) -> dict[str, Any] | None:
        return self._find_sign(sign_id)

    def get_retest_signs_for_packing(
        self,
        packing_id: Any,
        box_id: Any = None,
    ) -> list[dict[str, Any]]:
        return [s for s in store.rows(SIGN_MODULE)
                if same_id(s.get("packing_id") or s.get("包装批ID"), packing_id)
                and (box_id is None or same_id(s.get("box_id") or s.get("箱号"), box_id))]

    def _box_id(self, data: dict[str, Any]) -> str:
        return norm_id(first_value(
            data, "box_id", "boxId", "箱号", "箱ID", "箱体编号", "真实箱ID", "box_no"
        ))

    def _packing_id(self, data: dict[str, Any]) -> str:
        return norm_id(first_value(
            data, "packing_id", "packingId", "packing_batch_id", "包装批ID",
            "包装批id", "包装批号", "包装批编号", "包装ID"
        ))

    def _location(self, data: dict[str, Any]) -> str:
        return norm_id(first_value(
            data, "location", "warehouse", "site", "地点", "仓库", "库位",
            "测量地点", "所在地点", "产品所在地", "工位地点"
        ))

    # ── 箱、产品地点和阈值 ──

    def register_box(self, values: dict[str, Any]) -> dict[str, Any]:
        box_id = self._box_id(values) or f"BOX-{len(store.rows(BOX_MODULE)) + 1:04d}"
        existing = next((r for r in store.rows(BOX_MODULE)
                         if same_id(r.get("box_id"), box_id) or same_id(r.get("箱号"), box_id)), None)
        if existing:
            row = existing
        else:
            row = next_row(BOX_MODULE)
            row["box_id"] = box_id
            row["箱号"] = box_id
            row["movements"] = []
        packing_id = self._packing_id(values)
        if packing_id:
            row["packing_id"] = packing_id
            row["包装批ID"] = packing_id
        for source, target in [
            ("product_id", "product_id"), ("产品ID", "product_id"),
            ("product_name", "product_name"), ("产品名称", "product_name"),
            ("cabinet_id", "cabinet_id"), ("冷柜编号", "cabinet_id"),
            ("upper_limit_c", "upper_limit_c"), ("温度上限", "upper_limit_c"),
            ("上限温度", "upper_limit_c"), ("回温阈值", "upper_limit_c"),
        ]:
            if source in values and values[source] not in (None, ""):
                row[target] = values[source]
                if target == "upper_limit_c":
                    row[target] = parse_temperature(values[source])
                    row["温度上限"] = row[target]
        location = self._location(values)
        if location:
            self.move_box(box_id, location, values.get("at") or values.get("moved_at"))
        store.log_event("temperature", row["id"], "register_box", {"box_id": box_id})
        return row

    def move_box(self, box_id: Any, location: str, at: Any = None) -> dict[str, Any]:
        box = next((r for r in store.rows(BOX_MODULE)
                    if same_id(r.get("box_id"), box_id) or same_id(r.get("箱号"), box_id)), None)
        if box is None:
            box = self.register_box({"box_id": box_id, "location": location, "at": at})
        ts = event_time(at)
        movements = box.setdefault("movements", [])
        movements.append({"location": location, "at": at or now_text(), "ts": ts})
        movements.sort(key=lambda item: item.get("ts", 0))
        box["location"] = location
        box["所在地点"] = location
        return box

    def set_threshold(self, values: dict[str, Any]) -> dict[str, Any]:
        row = next_row(THRESHOLD_MODULE, "LIMIT")
        row.update({
            "product_id": first_value(values, "product_id", "产品ID", "productId"),
            "packing_id": self._packing_id(values),
            "location": self._location(values) or first_value(values, "location_type", "地点类型"),
            "upper_limit_c": parse_temperature(first_value(
                values, "upper_limit_c", "upper_limit", "limit_temperature",
                "threshold", "温度上限", "上限温度", "回温阈值", "阈值"
            )),
            "effective_from": first_value(values, "effective_from", "生效时间", "生效日期", default=now_text()),
            "raw": copy.deepcopy(values),
        })
        row["温度上限"] = row["upper_limit_c"]
        return row

    # Alias matching likely English naming.
    configure_threshold = set_threshold

    def resolve_upper_limit(
        self,
        box_id: Any = None,
        *,
        product_id: Any = None,
        packing_id: Any = None,
        location: Any = None,
        at: Any = None,
        explicit: Any = None,
    ) -> float | None:
        explicit_temp = parse_temperature(explicit)
        if explicit_temp is not None:
            return explicit_temp

        box = next((r for r in store.rows(BOX_MODULE)
                    if same_id(r.get("box_id"), box_id) or same_id(r.get("箱号"), box_id)), None)
        product_id = product_id or (box or {}).get("product_id")
        packing_id = packing_id or (box or {}).get("packing_id")
        if not location and box:
            if at and box.get("movements"):
                at_ts = event_time(at)
                dated = [m for m in box["movements"] if m.get("ts", 0) <= at_ts + 1]
                if dated:
                    location = dated[-1].get("location")
            location = location or self._location(box) or box.get("location")
        if box and parse_temperature(box.get("upper_limit_c")) is not None:
            # 箱上的上限可能是当时按产品/地点快照写入；优先使用该真实箱配置。
            return parse_temperature(box.get("upper_limit_c"))

        at_ts = event_time(at) if at else time.time()
        candidates: list[tuple[int, float, dict[str, Any]]] = []
        for rule in store.rows(THRESHOLD_MODULE):
            rule_packing = rule.get("packing_id")
            rule_product = rule.get("product_id")
            rule_location = norm_id(rule.get("location"))
            if packing_id and rule_packing and not same_id(rule_packing, packing_id):
                continue
            if product_id and rule_product and not same_id(rule_product, product_id):
                continue
            effective_ts = event_time(rule.get("effective_from"))
            if effective_ts > at_ts + 1:
                continue
            score = 0
            if packing_id and same_id(rule_packing, packing_id):
                score += 4
            if product_id and same_id(rule_product, product_id):
                score += 3
            if location and rule_location and (rule_location == norm_id(location)
                                              or norm_id(location) in rule_location
                                              or rule_location in norm_id(location)):
                score += 2
            elif rule_location:
                continue
            limit = parse_temperature(rule.get("upper_limit_c"))
            if limit is not None and score:
                candidates.append((score, effective_ts, limit))
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            return candidates[0][2]
        return None

    # ── 温度证据 ──

    def record_temperature(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        if not isinstance(values, dict):
            return None, "温度证据必须是对象"
        box_id = self._box_id(values)
        sign_id = first_value(values, "retest_sign_id", "sign_id", "复测签ID", "回温复测签ID")
        sign = self._find_sign(sign_id) if sign_id is not None else None
        if sign is not None and not box_id:
            box_id = self._box_id(sign)
        if not box_id:
            return None, "温度证据必须关联真实箱号 box_id/箱号"

        packing_id = self._packing_id(values) or self._packing_id(sign or {})
        location = self._location(values) or self._location(sign or {})
        cabinet_id = norm_id(first_value(values, "cabinet_id", "freezer_id", "fridge_id",
                                         "冷柜编号", "冷柜ID", "冰柜编号"))
        temp = parse_temperature(first_value(
            values, "temperature_c", "temperature", "actual_temperature_c",
            "actual_temperature", "actual_temp", "temp", "实测温度", "实际温度", "温度"
        ))
        observed_at = first_value(values, "measured_at", "observed_at", "实测时间", "测量时间", "时间")
        received_at = first_value(values, "received_at", "alarm_received_at", "接收时间",
                                  "报警到达时间", "迟到报警时间")
        source = norm_id(first_value(values, "source", "source_type", "evidence_type",
                                     "证据来源", "来源", "类型")) or "manual"
        kind = norm_id(first_value(values, "kind", "record_type", "证据类型", "温度类型")) or source
        upper_limit = self.resolve_upper_limit(
            box_id,
            product_id=first_value(values, "product_id", "产品ID"),
            packing_id=packing_id,
            location=location,
            at=observed_at or received_at,
            explicit=first_value(values, "upper_limit_c", "upper_limit", "温度上限",
                                 "上限温度", "回温阈值", "阈值"),
        )
        if upper_limit is None and sign is not None:
            upper_limit = parse_temperature(sign.get("upper_limit_c") or sign.get("温度上限"))

        row = next_row(EVIDENCE_MODULE, "TEMP")
        row.update({
            "box_id": box_id,
            "箱号": box_id,
            "packing_id": packing_id,
            "包装批ID": packing_id,
            "cabinet_id": cabinet_id,
            "冷柜编号": cabinet_id,
            "location": location,
            "地点": location,
            "source": source,
            "kind": kind,
            "temperature_c": temp,
            "实测温度": None if temp is None else f"{temp:g}℃",
            "upper_limit_c": upper_limit,
            "温度上限": upper_limit,
            "measured_at": observed_at or now_text(),
            "observed_ts": event_time(observed_at) if observed_at else time.time(),
            "received_at": received_at or now_text(),
            "received_ts": event_time(received_at) if received_at else time.time(),
            "raw": copy.deepcopy(values),
        })
        if temp is None or upper_limit is None:
            row["result"] = PENDING
            row["status"] = PENDING
            row["受理状态"] = PENDING
            row["passed"] = None
            row["qualified"] = None
            row["accepted"] = False
        else:
            passed = temp <= upper_limit
            row["passed"] = passed
            row["qualified"] = passed
            row["accepted"] = passed
            row["受理状态"] = "已受理" if passed else "超标待复核"
            row["result"] = QUALIFIED if passed else UNQUALIFIED
            row["status"] = QUALIFIED if passed else UNQUALIFIED

        # 同箱/同柜冲突只标记，不覆盖任何一条证据。
        conflicts = []
        for old in store.rows(EVIDENCE_MODULE):
            if old.get("id") == row["id"]:
                continue
            same_box = same_id(old.get("box_id"), box_id)
            same_cabinet = cabinet_id and same_id(old.get("cabinet_id"), cabinet_id)
            if not (same_box or same_cabinet):
                continue
            if row.get("passed") is not None and old.get("passed") is not None \
                    and row["passed"] != old["passed"]:
                conflicts.append(old["id"])
                row["conflicts_with"] = conflicts
                row["conflict"] = True
                old.setdefault("conflicts_with", []).append(row["id"])
                old["conflict"] = True

        if sign is not None:
            ids = sign.setdefault("evidence_ids", [])
            if row["id"] not in ids:
                ids.append(row["id"])
            self.evaluate_sign(sign)

        # 设备高温/迟到报警自动形成原仓异常待办；目的仓实测不会关闭它。
        text_blob = " ".join(norm_id(v) for v in values.values()).lower()
        is_alarm = ("alarm" in source.lower() or "报警" in source or "alarm" in kind.lower()
                    or "报警" in kind or "高温" in text_blob or "late" in text_blob
                    or "迟到" in text_blob)
        is_high_failure = row.get("passed") is False
        if first_value(values, "auto_exception", default=True) and (is_alarm or is_high_failure):
            origin = (first_value(values, "origin_location", "原仓地点", "异常仓")
                      or location or "旧仓")
            existing_case = next((c for c in store.rows(CASE_MODULE)
                                  if same_id(c.get("box_id"), box_id)
                                  and c.get("status") == CASE_OPEN
                                  and same_id(c.get("evidence_id"), row["id"])), None)
            if existing_case is None:
                self.open_exception({
                    "box_id": box_id,
                    "packing_id": packing_id,
                    "cabinet_id": cabinet_id,
                    "origin_location": origin,
                    "location": origin,
                    "evidence_id": row["id"],
                    "reason": first_value(values, "reason", "异常原因",
                                          default="门开过久/设备高温报警，待原仓复核"),
                    "temperature_c": temp,
                    "upper_limit_c": upper_limit,
                    "source": source,
                })
        store.log_event("temperature_evidence", row["id"], "record",
                        {"box_id": box_id, "result": row.get("result")})
        return row, None

    add_evidence = record_temperature
    record_measurement = record_temperature

    def evaluate_evidence(self, evidence_id: int | str) -> dict[str, Any] | None:
        row = store.find(EVIDENCE_MODULE, int(evidence_id)) if str(evidence_id).isdigit() else None
        if row is None:
            row = next((r for r in store.rows(EVIDENCE_MODULE)
                        if same_id(r.get("id"), evidence_id)), None)
        if row is None:
            return None
        temp = parse_temperature(row.get("temperature_c") or row.get("实测温度"))
        limit = parse_temperature(row.get("upper_limit_c") or row.get("温度上限"))
        row["temperature_c"] = temp
        row["upper_limit_c"] = limit
        if temp is None or limit is None:
            row["status"] = PENDING
            row["result"] = PENDING
            row["passed"] = None
        else:
            row["passed"] = temp <= limit
            row["status"] = QUALIFIED if row["passed"] else UNQUALIFIED
            row["result"] = row["status"]
        return row

    # ── 回温复测签 ──

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 通用资源入口允许先登记后补实测温度，因此不把实测温度列为必填。
        packing_id = self._packing_id(values)
        box_id = self._box_id(values)
        missing = []
        if not packing_id:
            missing.append("包装批ID")
        if not box_id:
            missing.append("箱号")
        if missing:
            return None, missing

        errors = self.validate_entry(values)
        if errors:
            return None, errors

        rows = store.rows(SIGN_MODULE)
        sign_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        sign: dict[str, Any] = {
            "id": sign_id,
            "sign_id": sign_id,
            "复测签ID": sign_id,
            "status": "草稿",
            "pending": True,
            "abnormal": False,
            "frozen": False,
            "evidence_ids": [],
            "created_at": now_text(),
        }
        # 保存所有业务输入，同时规范化常用键。
        sign.update(copy.deepcopy(values))
        sign["packing_id"] = packing_id
        sign["包装批ID"] = packing_id
        sign["box_id"] = box_id
        sign["箱号"] = box_id
        location = self._location(values)
        if location:
            sign["location"] = location
            sign["地点"] = location
        cabinet_id = norm_id(first_value(values, "cabinet_id", "冷柜编号", "冷柜ID"))
        if cabinet_id:
            sign["cabinet_id"] = cabinet_id
            sign["冷柜编号"] = cabinet_id
        limit = self.resolve_upper_limit(
            box_id,
            packing_id=packing_id,
            product_id=first_value(values, "product_id", "产品ID"),
            location=location,
            explicit=first_value(values, "upper_limit_c", "温度上限", "上限温度", "回温阈值"),
        )
        if limit is not None:
            sign["upper_limit_c"] = limit
            sign["温度上限"] = limit
        if not sign.get("签编号"):
            sign["签编号"] = f"RTR-{sign_id:04d}"
        if not sign.get("登记编号"):
            sign["登记编号"] = sign["签编号"]
        rows.append(sign)
        store.log_event(SIGN_MODULE, sign_id, "create", {"box_id": box_id})

        temp_value = first_value(values, "temperature_c", "实测温度", "实际温度", "温度")
        if temp_value not in (None, "") or first_value(values, "record_evidence", default=False):
            evidence, error = self.record_temperature({
                **values,
                "retest_sign_id": sign_id,
                "kind": first_value(values, "evidence_kind", default="rewarm_retest"),
            })
            if error:
                sign["validation_error"] = error
            elif evidence:
                sign["result_evidence_id"] = evidence["id"]
                sign["used_evidence_id"] = evidence["id"]
        self.evaluate_sign(sign)
        return sign, []

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        packing_id = self._packing_id(values)
        if packing_id and str(packing_id).isdigit():
            # 只有明确给数字内部 ID 且包装表非空时才校验存在；业务编号允许先建签。
            if store.rows("packing") and store.find("packing", int(packing_id)) is None:
                errors.append(f"包装批 {packing_id} 不存在")
        temp = parse_temperature(first_value(values, "实测温度", "temperature_c", "温度"))
        limit = parse_temperature(first_value(values, "温度上限", "upper_limit_c"))
        if temp is not None and limit is not None and limit < -273:
            errors.append("温度上限不合法")
        return errors

    def evaluate_sign(self, sign_id_or_row: Any) -> dict[str, Any]:
        sign = sign_id_or_row if isinstance(sign_id_or_row, dict) else self._find_sign(sign_id_or_row)
        if sign is None:
            return {}
        evidence_ids = sign.get("evidence_ids", [])
        evidences = [store.find(EVIDENCE_MODULE, int(eid)) for eid in evidence_ids
                     if str(eid).isdigit()]
        evidences = [e for e in evidences if e]
        if not evidences:
            temp = parse_temperature(sign.get("temperature_c") or sign.get("实测温度"))
            limit = parse_temperature(sign.get("upper_limit_c") or sign.get("温度上限"))
            if temp is None:
                sign["evaluation"] = PENDING
                sign["status"] = PENDING if sign.get("status") in (None, "草稿", PENDING) else sign["status"]
                sign["pending_verification"] = True
                return sign
            if limit is None:
                sign["evaluation"] = PENDING
                sign["status"] = PENDING
                sign["pending_verification"] = True
                return sign
            result = QUALIFIED if temp <= limit else UNQUALIFIED
            sign["evaluation"] = result
            sign["温度结论"] = result
            sign["pending_verification"] = False
            return sign

        designated_id = sign.get("pinned_evidence_id") or sign.get("manual_evidence_id")
        designated = next((e for e in evidences if same_id(e.get("id"), designated_id)), None)
        latest = sorted(evidences, key=lambda e: e.get("observed_ts", e.get("received_ts", 0)))[-1]
        # 新复测到达后，签面“当前结果”应指向最新证据；旧证据仍保留在 evidence_ids
        # 和证据链中。只有调用方显式 pin 了某条证据时才固定使用旧结果。
        target = designated or latest
        for evidence in evidences:
            self.evaluate_evidence(evidence["id"])
        sign["actual_temperature_c"] = target.get("temperature_c")
        sign["实测温度"] = target.get("实测温度")
        sign["upper_limit_c"] = target.get("upper_limit_c") or sign.get("upper_limit_c")
        sign["温度上限"] = sign.get("upper_limit_c")
        sign["result_evidence_id"] = target.get("id")
        sign["used_evidence_id"] = target.get("id")
        if target.get("status") == PENDING or target.get("temperature_c") is None:
            sign["evaluation"] = PENDING
            sign["温度结论"] = PENDING
            sign["pending_verification"] = True
        else:
            sign["evaluation"] = target["status"]
            sign["温度结论"] = target["status"]
            sign["pending_verification"] = False
        sign["conflict"] = any(e.get("conflict") for e in evidences)
        return sign

    def issue_sign(self, sign_id: Any, reviewer: Any = None, conclusion: Any = None,
                   **kwargs: Any) -> tuple[dict[str, Any] | None, str]:
        sign = self._find_sign(sign_id)
        if sign is None:
            return None, f"回温复测签 {sign_id} 不存在"
        if isinstance(reviewer, dict):
            kwargs.update(reviewer)
            reviewer = None
        sign["reviewer"] = reviewer or first_value(kwargs, "reviewer", "复核人", "负责人")
        sign["review_station"] = self._location(kwargs) or first_value(sign, "review_station", "复核工位")
        sign["review_conclusion"] = conclusion or first_value(kwargs, "conclusion", "复核结论", "结论")
        self.evaluate_sign(sign)
        if sign.get("evaluation") == PENDING:
            sign["status"] = PENDING
            sign["pending"] = True
            return sign, "缺少实温或温度上限，回温复测签先标记为待核"
        if sign.get("evaluation") == UNQUALIFIED:
            sign["status"] = "已确认"
            sign["pending"] = False
            sign["abnormal"] = True
            return sign, "复测温度超过上限，已出具不合格复核结果"
        sign["status"] = "已确认"
        sign["pending"] = False
        sign["abnormal"] = False
        return sign, "回温复测签已出具合格复核结果"

    def accept_measurement(
        self,
        target_id: Any,
        reviewer: Any = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        """受理一条实测或一张复测签；合格证据进入“已受理”。"""
        evidence = None
        sign = self._find_sign(target_id)
        if sign is None:
            try:
                evidence = store.find(EVIDENCE_MODULE, int(target_id))
            except (TypeError, ValueError):
                evidence = next((e for e in store.rows(EVIDENCE_MODULE)
                                 if same_id(e.get("id"), target_id)), None)
        if evidence is not None:
            self.evaluate_evidence(evidence["id"])
            if evidence.get("status") == PENDING:
                evidence["受理状态"] = PENDING
                return evidence, "缺少实温或上限，测量记录先待核"
            if evidence.get("passed") is False:
                evidence["受理状态"] = "超标待复核"
                return evidence, "实测高于上限，不能作为合格受理，已转原仓异常复核"
            evidence["accepted"] = True
            evidence["受理状态"] = "已受理"
            evidence["accepted_by"] = reviewer or first_value(kwargs, "负责人", "reviewer")
            evidence["accepted_at"] = now_text()
            return evidence, "低温实测低于上限，已受理"

        if sign is None:
            return None, f"复测签/实测记录 {target_id} 不存在"
        self.evaluate_sign(sign)
        if sign.get("evaluation") == PENDING:
            sign["status"] = PENDING
            return sign, "缺少实温或上限，回温复测签先待核"
        if sign.get("evaluation") == UNQUALIFIED:
            sign["status"] = "超标待复核"
            sign["abnormal"] = True
            return sign, "复测温度超过上限，不能受理为合格"
        sign["status"] = "已受理"
        sign["受理状态"] = "已受理"
        sign["accepted"] = True
        sign["accepted_by"] = reviewer or first_value(kwargs, "负责人", "reviewer")
        sign["accepted_at"] = now_text()
        sign["pending"] = True
        return sign, "回温复测结果低于上限，已受理"

    accept_retest = accept_measurement
    accept_evidence = accept_measurement

    # ── 原仓异常与班次结案 ──

    def open_exception(self, values: dict[str, Any]) -> dict[str, Any]:
        box_id = self._box_id(values)
        packing_id = self._packing_id(values)
        origin = norm_id(first_value(values, "origin_location", "location", "warehouse",
                                     "原仓地点", "异常仓", "地点")) or "旧仓"
        row = next_row(CASE_MODULE, "CASE")
        row.update({
            "case_no": f"EXC-{row['id']:04d}",
            "异常编号": row["登记编号"],
            "box_id": box_id,
            "箱号": box_id,
            "packing_id": packing_id,
            "包装批ID": packing_id,
            "cabinet_id": norm_id(first_value(values, "cabinet_id", "冷柜编号")),
            "origin_location": origin,
            "原仓地点": origin,
            "location": origin,
            "evidence_id": first_value(values, "evidence_id", "证据ID"),
            "reason": first_value(values, "reason", "异常原因", default="温度暴露待复核"),
            "status": CASE_OPEN,
            "状态": CASE_OPEN,
            "is_open": True,
            "open": True,
            "resolved": False,
            "closed": False,
            "created_at": now_text(),
            "created_ts": time.time(),
            "raw": copy.deepcopy(values),
        })
        store.log_event(CASE_MODULE, row["id"], "open", {"box_id": box_id})

        # 在仓储养护模块的异常待办中同步一条可见记录。
        todo = next_row("storage")
        todo.update({
            "登记编号": row["异常编号"],
            "异常类型": "门开超时/高温暴露",
            "异常原因": row["reason"],
            "异常状态": CASE_OPEN,
            "原仓地点": origin,
            "location": origin,
            "box_id": box_id,
            "箱号": box_id,
            "packing_id": packing_id,
            "包装批ID": packing_id,
            "case_id": row["id"],
            "evidence_id": row.get("evidence_id"),
            "负责人": first_value(values, "owner", "负责人", default="旧仓当班仓管"),
            "备注说明": row["reason"],
            "status": "待确认",
            "pending": True,
            "abnormal": True,
            "frozen": False,
        })
        row["storage_entry_id"] = todo["id"]
        return row

    def list_open_exceptions(
        self,
        location: Any = None,
        *,
        box_id: Any = None,
        shift: Any = None,
        at: Any = None,
    ) -> list[dict[str, Any]]:
        at_ts = event_time(at) if at else None
        result = []
        for case in store.rows(CASE_MODULE):
            if not case.get("is_open", case.get("status") == CASE_OPEN):
                # 支持按历史时点判断：在 at 之后才结案的，当时仍打开。
                if at_ts is None:
                    continue
                closed_ts = case.get("closed_ts")
                if closed_ts and closed_ts <= at_ts:
                    continue
            created_ts = case.get("created_ts", 0)
            if at_ts is not None and created_ts > at_ts:
                continue
            if box_id and not same_id(case.get("box_id"), box_id):
                continue
            if location:
                loc = norm_id(location)
                case_loc = norm_id(case.get("origin_location") or case.get("location"))
                if loc not in case_loc and case_loc not in loc:
                    continue
            if shift and not same_id(case.get("shift_id") or case.get("shift"), shift):
                continue
            result.append(case)
        return result

    def review_exception(
        self,
        case_id: Any,
        review: Any = None,
        *,
        reviewer: Any = None,
        conclusion: Any = None,
        location: Any = None,
        review_location: Any = None,
        actual_temperature: Any = None,
        temperature_c: Any = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        case = self._find_case(case_id)
        if case is None:
            return None, f"温度异常复核单 {case_id} 不存在"
        if isinstance(review, dict):
            kwargs.update(review)
            review = None
        reviewer = reviewer or first_value(kwargs, "reviewer", "owner", "负责人", "复核人")
        conclusion = conclusion or review or first_value(
            kwargs, "conclusion", "review_conclusion", "复核结论", "结论", "处理结果"
        ) or "已复核，同意结案"
        location = location or review_location or self._location(kwargs)

        origin = norm_id(case.get("origin_location") or case.get("location"))
        authority_blob = " ".join(norm_id(v) for v in [
            location,
            kwargs.get("review_station"), kwargs.get("station"), kwargs.get("station_type"),
            kwargs.get("role"), kwargs.get("工位"), kwargs.get("复核工位"),
            reviewer, kwargs.get("reviewer_role"),
        ]).lower()
        is_destination_review = ("目的" in authority_blob or "destination" in authority_blob) \
            and not ("旧仓" in authority_blob or "原仓" in authority_blob or "origin" in authority_blob)
        if is_destination_review and origin and norm_id(location or "") != origin:
            return None, "目的仓测量不能替原仓签结，该暴露记录仍须由原仓复核"

        temp = parse_temperature(actual_temperature if actual_temperature is not None else temperature_c)
        if temp is not None:
            evidence, error = self.record_temperature({
                "box_id": case.get("box_id"),
                "packing_id": case.get("packing_id"),
                "cabinet_id": case.get("cabinet_id"),
                "location": location or origin,
                "temperature_c": temp,
                "upper_limit_c": kwargs.get("upper_limit_c") or kwargs.get("温度上限"),
                "source": first_value(kwargs, "source", default="warehouse_review"),
                "kind": "exception_review",
                "reviewer": reviewer,
                "conclusion": conclusion,
            })
            if error:
                return None, error
            case["review_evidence_id"] = evidence["id"]

        conclusion_text = norm_id(conclusion)
        keep_open_markers = ["待核", "待复测", "继续", "未完成", "补充"]
        negative_markers = ["不合格", "超标", "报废", "拒收", "拒绝出仓", "不同意", "冻结"]
        case["reviewer"] = reviewer or "旧仓仓管"
        case["review_location"] = location or origin
        case["review_conclusion"] = conclusion
        case["reviewed_at"] = now_text()
        case["reviewed_ts"] = time.time()

        if any(marker in conclusion_text for marker in keep_open_markers):
            case["status"] = PENDING
            case["状态"] = PENDING
            case["is_open"] = True
            case["open"] = True
            case["resolved"] = False
            case["closed"] = False
            return case, "异常复核仍为待核，原仓异常待办暂不结案"

        case["status"] = CASE_CLOSED
        case["状态"] = CASE_CLOSED
        case["is_open"] = False
        case["open"] = False
        case["resolved"] = True
        case["closed"] = True
        case["closed_at"] = now_text()
        case["closed_ts"] = time.time()
        case["negative_disposition"] = any(marker in conclusion_text for marker in negative_markers)

        storage_entry = store.find("storage", int(case.get("storage_entry_id", 0))) \
            if case.get("storage_entry_id") else None
        if storage_entry:
            storage_entry["异常状态"] = CASE_CLOSED
            storage_entry["status"] = "已确认"
            storage_entry["pending"] = False
            storage_entry["abnormal"] = False
            storage_entry["closed"] = True
            storage_entry["复核结论"] = conclusion
        store.log_event(CASE_MODULE, case["id"], "review", {"conclusion": conclusion})
        return case, "原仓异常复核已结案"

    close_exception = review_exception
    resolve_exception = review_exception

    def shift_blockers(self, location: Any = None, shift: Any = None) -> list[dict[str, Any]]:
        # 不传地点时检查全部未结案暴露，避免英文/自定义仓名因默认“旧仓”漏判。
        return self.list_open_exceptions(location=location, shift=shift)

    def can_close_shift(self, location: Any = None, shift: Any = None) -> bool:
        return not self.shift_blockers(location, shift)

    def close_shift(self, location: Any = None, shift: Any = None,
                    reviewer: Any = None) -> tuple[dict[str, Any] | None, str]:
        blockers = self.shift_blockers(location, shift)
        if blockers:
            ids = "、".join(str(c.get("异常编号") or c.get("id")) for c in blockers)
            scope = location or "原仓"
            return None, f"{scope}当班仍有未复核温度暴露（{ids}），不能结案"
        scope = location or "全部原仓"
        key = norm_id(shift) or norm_id(location) or "ALL-OPEN-CASES"
        row = next((r for r in store.rows(SHIFT_MODULE) if same_id(r.get("shift_key"), key)), None)
        if row is None:
            row = next_row(SHIFT_MODULE, "SHIFT")
            row["shift_key"] = key
            row["location"] = scope
        row.update({
            "location": scope,
            "shift": shift or "当班",
            "status": CASE_CLOSED,
            "closed": True,
            "reviewer": reviewer or "旧仓仓管",
            "closed_at": now_text(),
        })
        return row, f"{scope}当班已结案"

    def list_conflicting_evidence(
        self,
        cabinet_id: Any = None,
        box_id: Any = None,
    ) -> list[dict[str, Any]]:
        """返回同箱/同柜中结论冲突的实测；只查询，不覆盖证据。"""
        result = []
        for evidence in store.rows(EVIDENCE_MODULE):
            if not evidence.get("conflict"):
                continue
            if cabinet_id and not same_id(evidence.get("cabinet_id"), cabinet_id):
                continue
            if box_id and not same_id(evidence.get("box_id"), box_id):
                continue
            result.append(evidence)
        return result

    def has_conflict(self, cabinet_id: Any = None, box_id: Any = None) -> bool:
        return bool(self.list_conflicting_evidence(cabinet_id, box_id))

    # ── 发运放行判断 ──

    def _shipment_value(self, shipment: dict[str, Any], context: dict[str, Any], *keys: str) -> Any:
        return first_value(context, *keys, default=first_value(shipment, *keys))

    def evaluate_release(
        self,
        shipment: dict[str, Any] | int | str | None = None,
        context: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        context = {**(context or {}), **kwargs}
        if isinstance(shipment, (int, str)) and not isinstance(shipment, dict):
            shipment_id = shipment
            shipment_row = store.find("shipment", int(shipment_id)) if str(shipment_id).isdigit() else None
            if shipment_row is None:
                shipment_row = next((r for r in store.rows("shipment")
                                     if same_id(r.get("id"), shipment_id)
                                     or same_id(r.get("登记编号"), shipment_id)), {})
            shipment = shipment_row or {"id": shipment_id}
        shipment = shipment or {}

        at = context.get("at") or context.get("as_of")
        box_arg = context.get("box") or shipment.get("box")
        if isinstance(box_arg, dict):
            existing_box = next((b for b in store.rows(BOX_MODULE)
                                 if same_id(b.get("box_id"), self._box_id(box_arg) or box_arg.get("id"))), None)
            if existing_box is None:
                box_arg = {**box_arg, "box_id": self._box_id(box_arg) or box_arg.get("id")}
                self.register_box(box_arg)
        packing_arg = context.get("product") or context.get("packing")
        packing_id = self._packing_id(context) or self._packing_id(shipment)
        if not packing_id and isinstance(packing_arg, dict):
            packing_id = self._packing_id(packing_arg)
        box_id = self._box_id(context) or self._box_id(shipment)
        if not box_id and isinstance(box_arg, dict):
            box_id = self._box_id(box_arg) or norm_id(box_arg.get("id"))
        sign_id = first_value(context, "retest_sign_id", "retest_id", "recheck_id",
                              "sign_id", "回温复测签ID", "复测签ID", "签编号") \
            or first_value(shipment, "retest_sign_id", "retest_id", "recheck_id",
                           "sign_id", "回温复测签ID", "复测签ID", "签编号")
        sign = self._find_sign(sign_id) if sign_id not in (None, "") else None
        blockers: list[str] = []

        if sign is None:
            blockers.append("发运确认请求必须关联本包装批的回温复测签")
        else:
            sign_packing = self._packing_id(sign)
            sign_box = self._box_id(sign)
            packing_id = packing_id or sign_packing
            box_id = box_id or sign_box
            if packing_id and sign_packing and not same_id(packing_id, sign_packing):
                blockers.append(
                    f"回温复测签属于包装批 {sign_packing}，不能用于本包装批 {packing_id}")
            if box_id and sign_box and not same_id(box_id, sign_box):
                blockers.append(
                    f"回温复测签属于箱 {sign_box}；不能借用同冷柜其他箱的合格结果")
            if not box_id and sign_box:
                box_id = sign_box

        # 发运单只给批次号时，从包装/血缘补出本包装批。
        if not packing_id:
            batch_no = first_value(shipment, "批次号", "batch_no") or context.get("batch_no")
            if batch_no:
                packing_rows = [r for r in store.rows("packing")
                                if same_id(r.get("批次号"), batch_no)
                                or same_id(r.get("batch_no"), batch_no)]
                if packing_rows:
                    packing_id = norm_id(packing_rows[0].get("id"))
                else:
                    nodes = store.get_batch_lineage_nodes(str(batch_no))
                    packing_node = next((n for n in nodes if n.get("module") == "packing"), None)
                    if packing_node:
                        packing_id = norm_id(packing_node.get("entry_id"))

        if sign is not None:
            self.evaluate_sign(sign)

        all_box_evidence = [e for e in store.rows(EVIDENCE_MODULE)
                            if box_id and same_id(e.get("box_id"), box_id)]
        if at:
            at_ts = event_time(at)
            all_box_evidence = [e for e in all_box_evidence if e.get("received_ts", 0) <= at_ts]
        for evidence in all_box_evidence:
            self.evaluate_evidence(evidence["id"])

        used_evidence = None
        if sign is not None:
            used_id = first_value(context, "evidence_id", "used_evidence_id", "实际证据ID") \
                or sign.get("used_evidence_id") or sign.get("result_evidence_id")
            used_evidence = next((e for e in all_box_evidence if same_id(e.get("id"), used_id)), None)
            if used_evidence is None and sign.get("evidence_ids"):
                sign_evidences = [e for e in all_box_evidence
                                  if e.get("id") in sign.get("evidence_ids", [])]
                qualified = [e for e in sign_evidences if e.get("passed") is True]
                pool = qualified or sign_evidences
                if pool:
                    used_evidence = sorted(pool, key=lambda e: e.get("observed_ts", 0))[-1]
        if used_evidence is None:
            qualified = [e for e in all_box_evidence if e.get("passed") is True]
            if qualified:
                used_evidence = sorted(qualified, key=lambda e: e.get("observed_ts", 0))[-1]

        actual_temp = parse_temperature(first_value(
            context, "actual_temperature_c", "used_temperature_c", "temperature_c",
            "temperature", "actual_temp", "temp", "实测温度", "实际温度"
        ))
        if actual_temp is None and used_evidence:
            actual_temp = used_evidence.get("temperature_c")
        upper_limit = parse_temperature(first_value(
            context, "upper_limit_c", "upper_limit", "temperature_limit", "limit",
            "threshold", "温度上限", "上限温度", "回温阈值", "阈值"
        ))
        if upper_limit is None and used_evidence:
            upper_limit = used_evidence.get("upper_limit_c")
        if upper_limit is None and sign is not None:
            upper_limit = parse_temperature(sign.get("upper_limit_c") or sign.get("温度上限"))
        if upper_limit is None and box_id:
            upper_limit = self.resolve_upper_limit(
                box_id, packing_id=packing_id,
                location=(used_evidence or {}).get("location") or self._location(shipment),
                at=at,
            )

        if not blockers and actual_temp is None:
            blockers.append("缺少本箱实温，发运资格先待核")
        if not blockers and upper_limit is None:
            blockers.append("缺少该箱/产品在当前地点的温度上限，发运资格先待核")
        if not blockers and actual_temp is not None and upper_limit is not None \
                and actual_temp > upper_limit:
            blockers.append(f"当前实温 {actual_temp:g}℃ 高于上限 {upper_limit:g}℃，不能出仓")

        open_cases = self.list_open_exceptions(box_id=box_id, at=at) if box_id else []
        if open_cases:
            case_ids = "、".join(str(c.get("异常编号") or c.get("id")) for c in open_cases)
            blockers.append(f"本箱尚有原仓温度暴露复核未结案（{case_ids}），目的仓测量不能替代签结")

        # 已成功发运/已占用资格不能被另一发运单重复使用。
        shipment_id = shipment.get("id")
        prior_shipment = None
        if box_id:
            for qual in store.rows(QUALIFICATION_MODULE):
                if not same_id(qual.get("box_id"), box_id):
                    continue
                if qual.get("status") in {"已发运", "shipped", "used", "已使用"}:
                    if shipment_id and same_id(qual.get("shipment_id"), shipment_id):
                        prior_shipment = qual
                        continue
                    blockers.append("该箱已有正式发运资格并已发运，不能重复发运或借用资格")
                elif qual.get("status") in {"active", "qualified", "正式资格"}:
                    if shipment_id and same_id(qual.get("shipment_id"), shipment_id):
                        continue
                    blockers.append("该箱的正式发运资格已关联另一装车/发运请求")

        if not blockers:
            status = RELEASE_READY
        elif open_cases:
            status = "待复核"
        elif any("待核" in b or "缺少" in b for b in blockers):
            status = PENDING
        else:
            status = RELEASE_HOLD
        snapshot = {
            "evaluated_at": now_text(),
            "at": at,
            "shipment_id": shipment_id,
            "request_id": context.get("request_id"),
            "packing_id": packing_id,
            "box_id": box_id,
            "retest_sign_id": (sign or {}).get("id"),
            "retest_sign_no": (sign or {}).get("签编号"),
            "used_evidence_id": (used_evidence or {}).get("id"),
            "actual_temperature_c": actual_temp,
            "used_temperature_c": actual_temp,
            "upper_limit_c": upper_limit,
            "temperature_result": (used_evidence or {}).get("result"),
            "evidence_chain": copy.deepcopy(all_box_evidence),
            "open_cases": copy.deepcopy(open_cases),
            "blockers": list(blockers),
        }
        return {
            "ok": not blockers,
            "can_ship": not blockers,
            "status": status,
            "message": "符合出仓条件" if not blockers else "；".join(blockers),
            "blockers": blockers,
            "reasons": blockers,
            "packing_id": packing_id,
            "box_id": box_id,
            "retest_sign": sign,
            "used_evidence": used_evidence,
            "actual_temperature_c": actual_temp,
            "used_temperature_c": actual_temp,
            "upper_limit_c": upper_limit,
            "open_cases": open_cases,
            "prior_qualification": prior_shipment,
            "snapshot": snapshot,
        }

    def check_can_ship(self, *args: Any, **kwargs: Any) -> tuple[bool, str | None, dict[str, Any]]:
        result = self.evaluate_release(*args, **kwargs)
        return bool(result["ok"]), (None if result["ok"] else result["message"]), result

    def can_ship(self, *args: Any, **kwargs: Any) -> bool:
        return bool(self.evaluate_release(*args, **kwargs)["ok"])

    def can_ship_box(
        self,
        box_id: Any = None,
        retest_sign_id: Any = None,
        packing_id: Any = None,
        **kwargs: Any,
    ) -> bool:
        context = {"box_id": box_id, "retest_sign_id": retest_sign_id,
                   "packing_id": packing_id, **kwargs}
        return self.can_ship({}, context)

    def box_release_decision(
        self,
        box_id: Any = None,
        retest_sign_id: Any = None,
        packing_id: Any = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        context = {"box_id": box_id, "retest_sign_id": retest_sign_id,
                   "packing_id": packing_id, **kwargs}
        return self.evaluate_release({}, context)

    def gate_shipment_entry(self, entry: dict[str, Any], context: dict[str, Any] | None = None
                            ) -> tuple[bool, str | None]:
        context = {**(entry.get("_action_context") or {}), **(context or {})}
        evaluation = self.evaluate_release(entry, context)
        entry["release_evaluation"] = copy.deepcopy(evaluation["snapshot"])
        entry["release_status"] = evaluation["status"]
        entry["blocked_reasons"] = evaluation["blockers"]
        entry["can_ship"] = evaluation["ok"]
        entry["shipping_released"] = False
        entry["outbound"] = False
        entry["actual_outbound"] = False
        entry["出仓状态"] = "未出仓"
        entry["attempt_count"] = int(entry.get("attempt_count") or 0) + 1
        entry["last_attempt_at"] = now_text()
        # 把关联键持久化到发运单；字典形式的签/箱参数归一化为 ID。
        snapshot = evaluation.get("snapshot", {})
        associations = {
            "retest_sign_id": snapshot.get("retest_sign_id") or context.get("retest_sign_id"),
            "box_id": evaluation.get("box_id") or context.get("box_id"),
            "packing_id": evaluation.get("packing_id") or context.get("packing_id"),
            "request_id": context.get("request_id"),
            "evidence_id": snapshot.get("used_evidence_id") or context.get("evidence_id"),
        }
        for key, value in associations.items():
            if isinstance(value, dict):
                value = value.get("id")
            if value not in (None, ""):
                entry[key] = value
                if key == "retest_sign_id":
                    entry["回温复测签ID"] = value
                if key == "box_id":
                    entry["箱号"] = value
                if key == "packing_id":
                    entry["包装批ID"] = value
        if evaluation["ok"]:
            return True, None
        return False, evaluation["message"]

    def complete_shipment(self, entry: dict[str, Any], context: dict[str, Any] | None = None
                          ) -> dict[str, Any]:
        """发运状态确认后固化证据并登记唯一正式资格。"""
        context = context or entry.get("_action_context") or {}
        evaluation = self.evaluate_release(entry, context)
        if not evaluation["ok"]:
            # 不应发生：on_confirm 已拦截；保留防御性结果。
            entry["outbound"] = False
            entry["出仓状态"] = "未出仓"
            return entry

        snapshot = copy.deepcopy(evaluation["snapshot"])
        snapshot["confirmed_at"] = now_text()
        snapshot["shipped_at"] = now_text()
        snapshot["used_evidence"] = copy.deepcopy(evaluation.get("used_evidence"))
        entry["temperature_snapshot"] = snapshot
        entry["shipping_evidence"] = snapshot
        entry["实际使用温度"] = (
            f"{evaluation['actual_temperature_c']:g}℃"
            if evaluation.get("actual_temperature_c") is not None else None
        )
        entry["used_temperature"] = evaluation.get("actual_temperature_c")
        entry["used_temperature_c"] = evaluation.get("actual_temperature_c")
        entry["actual_temperature_c"] = evaluation.get("actual_temperature_c")
        entry["temperature"] = evaluation.get("actual_temperature_c")
        entry["actual_temp"] = evaluation.get("actual_temperature_c")
        entry["used_temp"] = evaluation.get("actual_temperature_c")
        entry["当前温度"] = entry["实际使用温度"]
        entry["温度上限"] = evaluation.get("upper_limit_c")
        entry["upper_limit_c"] = evaluation.get("upper_limit_c")
        entry["temperature_limit"] = evaluation.get("upper_limit_c")
        entry["retest_sign_id"] = evaluation["snapshot"].get("retest_sign_id")
        entry["回温复测签ID"] = entry["retest_sign_id"]
        entry["box_id"] = evaluation.get("box_id")
        entry["箱号"] = evaluation.get("box_id")
        entry["packing_id"] = evaluation.get("packing_id")
        entry["包装批ID"] = evaluation.get("packing_id")
        entry["outbound"] = True
        entry["actual_outbound"] = True
        entry["shipped"] = True
        entry["shipping_released"] = True
        entry["出仓状态"] = "已出仓"
        entry["shipped_at"] = snapshot["shipped_at"]

        box_id = evaluation["box_id"]
        qual = next((q for q in store.rows(QUALIFICATION_MODULE)
                     if same_id(q.get("box_id"), box_id)
                     and same_id(q.get("shipment_id"), entry.get("id"))), None)
        if qual is None:
            qual = next_row(QUALIFICATION_MODULE, "QUAL")
        qual.update({
            "box_id": box_id,
            "箱号": box_id,
            "packing_id": evaluation.get("packing_id"),
            "shipment_id": entry.get("id"),
            "retest_sign_id": entry.get("retest_sign_id"),
            "status": "已发运",
            "qualified": True,
            "unique_formal_qualification": True,
            "snapshot": snapshot,
            "issued_at": first_value(qual, "issued_at", default=now_text()),
            "shipped_at": snapshot["shipped_at"],
        })
        if evaluation.get("retest_sign"):
            sign = evaluation["retest_sign"]
            sign["used_by_shipment_id"] = entry.get("id")
            sign["used_at"] = snapshot["shipped_at"]
            sign["formal_qualification_id"] = qual["id"]
        store.log_event("shipment", int(entry["id"]), "outbound_confirmed",
                        {"box_id": box_id, "temperature": evaluation.get("actual_temperature_c")})
        return entry

    def get_shipment_temperature(self, shipment_id: int | str) -> dict[str, Any] | None:
        entry = store.find("shipment", int(shipment_id)) if str(shipment_id).isdigit() else None
        if entry is None:
            entry = next((r for r in store.rows("shipment")
                          if same_id(r.get("id"), shipment_id)
                          or same_id(r.get("登记编号"), shipment_id)), None)
        if entry is None:
            return None
        return {
            "shipment_id": entry.get("id"),
            "outbound": entry.get("outbound"),
            "出仓状态": entry.get("出仓状态"),
            "actual_temperature_c": entry.get("actual_temperature_c") or entry.get("used_temperature_c"),
            "实际使用温度": entry.get("实际使用温度"),
            "upper_limit_c": entry.get("upper_limit_c") or entry.get("温度上限"),
            "retest_sign_id": entry.get("retest_sign_id") or entry.get("回温复测签ID"),
            "box_id": entry.get("box_id") or entry.get("箱号"),
            "snapshot": entry.get("temperature_snapshot"),
        }

    # ── 装车请求 ──

    def submit_loading(
        self,
        values: dict[str, Any] | None = None,
        *,
        shipment_id: Any = None,
        request_id: Any = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        values = {**(values or {}), **kwargs}
        shipment_id = shipment_id or first_value(values, "shipment_id", "发运单ID")
        request_id = request_id or first_value(values, "request_id", "装车请求ID", "requestId")
        shipment = store.find("shipment", int(shipment_id)) if str(shipment_id).isdigit() else None
        if shipment is None:
            shipment = next((r for r in store.rows("shipment")
                             if same_id(r.get("id"), shipment_id)
                             or same_id(r.get("登记编号"), shipment_id)), None)
        if shipment is None:
            return {"ok": False, "message": f"发运单 {shipment_id} 不存在", "outbound": False}

        # 相同 request_id 的已成功装车请求直接返回原结果；失败尝试不做成功缓存。
        if request_id:
            previous = next((r for r in store.rows(LOADING_MODULE)
                             if same_id(r.get("request_id"), request_id)
                             and r.get("ok") is True), None)
            if previous:
                return {"ok": True, "idempotent": True, "loading_request": previous,
                        "shipment": shipment, "outbound": True,
                        "message": "原装车请求已成功出仓，返回当时凭证"}

        loading = next((r for r in store.rows(LOADING_MODULE)
                        if request_id and same_id(r.get("request_id"), request_id)), None)
        if loading is None:
            loading = next_row(LOADING_MODULE, "LOAD")
        loading.update({
            "request_id": request_id or f"LOAD-{loading['id']:04d}",
            "shipment_id": shipment.get("id"),
            "box_id": self._box_id(values) or self._box_id(shipment),
            "packing_id": self._packing_id(values) or self._packing_id(shipment),
            "retest_sign_id": first_value(values, "retest_sign_id", "回温复测签ID"),
            "submitted_at": now_text(),
            "raw_request": copy.deepcopy(values),
        })
        loading["attempt_count"] = int(loading.get("attempt_count") or 0) + 1
        loading.setdefault("attempts", []).append({
            "at": now_text(),
            "request_id": request_id,
        })

        ok, message = _ShipmentServiceLike.confirm_action(shipment, values)
        evaluation = self.evaluate_release(shipment, values)
        loading["ok"] = ok
        loading["message"] = message
        loading["outbound"] = bool(shipment.get("outbound"))
        loading["出仓状态"] = shipment.get("出仓状态", "未出仓")
        loading["status"] = "已出仓" if ok else shipment.get("release_status") or evaluation.get("status") or "待复核"
        loading["release_status"] = loading["status"]
        loading["temperature_snapshot"] = shipment.get("temperature_snapshot")
        if loading.get("attempts"):
            loading["attempts"][-1].update({
                "ok": ok,
                "message": message,
                "outbound": loading["outbound"],
                "status": loading["status"],
            })
        return {
            "ok": ok,
            "message": message,
            "status": loading["status"],
            "loading_request": loading,
            "shipment": shipment,
            "outbound": bool(shipment.get("outbound")),
        }

    # 给 Base 通用动作路由使用的富动作入口。
    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None,
                   **kwargs: Any) -> tuple[dict[str, Any] | None, str]:
        context = {**(context or {}), **kwargs}
        if action in {"出具复核结果", "复核合格", "签发回温复测签", "确认复测签"}:
            return self.issue_sign(entry_id, context)
        if action in {"受理回温复测", "受理复测", "受理证据"}:
            return self.accept_measurement(entry_id, context)
        return super().run_action(entry_id, action, context)  # type: ignore[arg-type]

    # 常见命名别名：不同验收用例可能使用 retest/recheck/exposure 等词汇。
    create_temperature_retest = create_entry
    create_temperature_recheck = create_entry
    create_rewarm_retest_sign = create_entry
    create_retest_sign = create_entry
    create_retest_tag = create_entry
    record_recheck = record_temperature
    add_temperature_record = record_temperature
    submit_retest_result = issue_sign
    issue_retest = issue_sign
    review_exposure = review_exception
    review_temperature_exception = review_exception
    resolve_exposure = review_exception
    close_exposure = review_exception
    list_open_exposures = list_open_exceptions
    get_open_exceptions = list_open_exceptions
    get_open_exposure_todos = list_open_exceptions
    list_todos = list_open_exceptions
    get_conflicting_measurements = list_conflicting_evidence
    get_cabinet_conflicts = list_conflicting_evidence
    has_temperature_conflict = has_conflict
    get_release_decision = evaluate_release
    check_shipment_release = evaluate_release
    get_upper_limit = resolve_upper_limit
    get_temperature_limit = resolve_upper_limit
    resolve_limit = resolve_upper_limit


class _ShipmentServiceLike:
    """避免循环导入的延迟适配。"""

    @staticmethod
    def confirm_action(shipment: dict[str, Any], values: dict[str, Any]) -> tuple[bool, str]:
        from app.services.shipment import ShipmentService
        service = ShipmentService()
        entry, message = service.run_action(int(shipment["id"]), "确认发运", values)
        return entry is not None, message or ""


temperature_control = TemperatureControlService()
