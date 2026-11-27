"""回温复测、温度证据、原仓异常和装车放行的语义化接口。

通用资源接口 /api/rewarm_retest 已能完成标准登记/动作；本路由提供更贴近
业务动作的 URL，并允许一次请求携带完整关联上下文。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.services.shipment import ShipmentService
from app.services.temperature_control import temperature_control

router = APIRouter(prefix="/api/cold-chain", tags=["回温复测与冷链放行"])


async def _body(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


@router.post("/boxes")
async def register_box(request: Request) -> dict[str, Any]:
    row = temperature_control.register_box(await _body(request))
    return {"ok": True, "entry": row}


@router.post("/thresholds")
async def set_threshold(request: Request) -> dict[str, Any]:
    row = temperature_control.set_threshold(await _body(request))
    return {"ok": True, "entry": row}


@router.post("/evidence")
async def record_evidence(request: Request) -> dict[str, Any]:
    row, error = temperature_control.record_temperature(await _body(request))
    return {"ok": row is not None, "message": error or "温度证据已记录", "entry": row}


@router.post("/retests")
async def create_retest(request: Request) -> dict[str, Any]:
    row, errors = temperature_control.create_entry(await _body(request))
    message = "回温复测签已登记" if row is not None else f"登记失败：{'、'.join(errors) if errors else '校验未通过'}"
    return {"ok": row is not None, "message": message, "entry": row, "errors": errors}


@router.post("/retests/{sign_id}/issue")
async def issue_retest(sign_id: str, request: Request) -> dict[str, Any]:
    body = await _body(request)
    row, message = temperature_control.issue_sign(sign_id, body)
    return {"ok": row is not None, "message": message, "entry": row}


@router.post("/exceptions")
async def open_exception(request: Request) -> dict[str, Any]:
    row = temperature_control.open_exception(await _body(request))
    return {"ok": True, "entry": row}


@router.get("/exceptions")
async def list_exceptions(location: str | None = None, box_id: str | None = None,
                          shift: str | None = None) -> dict[str, Any]:
    rows = temperature_control.list_open_exceptions(location=location, box_id=box_id, shift=shift)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/exceptions/{case_id}/review")
async def review_exception(case_id: str, request: Request) -> dict[str, Any]:
    body = await _body(request)
    row, message = temperature_control.review_exception(case_id, body)
    return {"ok": row is not None, "message": message, "entry": row}


@router.get("/shifts/can-close")
async def can_close_shift(location: str | None = None, shift: str | None = None) -> dict[str, Any]:
    blockers = temperature_control.shift_blockers(location, shift)
    return {
        "ok": not blockers,
        "can_close": not blockers,
        "blockers": blockers,
        "message": "当班可以结案" if not blockers else "仍有未复核温度暴露",
    }


@router.post("/shifts/close")
async def close_shift(request: Request) -> dict[str, Any]:
    body = await _body(request)
    row, message = temperature_control.close_shift(
        body.get("location"), body.get("shift"), body.get("reviewer"))
    return {"ok": row is not None, "message": message, "entry": row}


@router.post("/release-check")
async def release_check(request: Request) -> dict[str, Any]:
    body = await _body(request)
    shipment = body.get("shipment")
    shipment_id = body.get("shipment_id")
    if shipment is None and shipment_id is not None:
        from app.store import store
        try:
            shipment = store.find("shipment", int(shipment_id))
        except (TypeError, ValueError):
            shipment = next((r for r in store.rows("shipment")
                             if str(r.get("id")) == str(shipment_id)
                             or r.get("登记编号") == shipment_id), None)
    result = temperature_control.evaluate_release(shipment or {}, body)
    return result


@router.get("/shipments/{shipment_id}/temperature")
async def shipment_temperature(shipment_id: str) -> dict[str, Any]:
    result = temperature_control.get_shipment_temperature(shipment_id)
    return {"ok": result is not None, "entry": result}


@router.post("/shipments/{shipment_id}/loading")
async def submit_loading(shipment_id: str, request: Request) -> dict[str, Any]:
    body = await _body(request)
    result = ShipmentService().submit_loading(shipment_id=shipment_id, **body)
    return result
