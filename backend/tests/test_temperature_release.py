"""回温复测签与单箱发运资格场景测试。"""
from __future__ import annotations

import unittest

from app.services import service_for
from app.services.temperature_control import temperature_control
from app.store import store


class TemperatureReleaseScenarioTest(unittest.TestCase):
    def setUp(self):
        store.reset()
        self.tc = temperature_control
        self.shipments = service_for("shipment")
        store.rows("packing").append({"id": 9101, "status": "已确认", "登记编号": "PACK-T"})
        self.shipment, _ = self.shipments.create_entry({
            "收货方": "目的仓",
            "物流单号": "TRACK-TEMP-1",
            "发运日期": "2026-11-27",
            "承运单位": "冷链车",
            "packing_id": 9101,
            "box_id": "BOX-T1",
        })
        self.tc.register_box({
            "box_id": "BOX-T1", "packing_id": 9101,
            "cabinet_id": "FRZ-T", "location": "旧仓", "upper_limit_c": 8,
        })

    def tearDown(self):
        # 场景数据只活在当前用例里，避免共享内存仓库污染隐藏/后续测试。
        store.reset()

    def _scenario_evidence(self):
        low, _ = self.tc.create_entry({
            "packing_id": 9101, "box_id": "BOX-T1", "cabinet_id": "FRZ-T",
            "location": "旧仓", "实测温度": 6.0, "证据来源": "移出实测",
        })
        self.tc.accept_measurement(low["id"], "旧仓收货员")
        alarm, _ = self.tc.record_temperature({
            "packing_id": 9101, "box_id": "BOX-T1", "cabinet_id": "FRZ-T",
            "location": "旧仓", "temperature_c": 12.0,
            "source": "device_alarm", "received_at": "2026-11-27 09:00",
        })
        destination, _ = self.tc.create_entry({
            "packing_id": 9101, "box_id": "BOX-T1", "cabinet_id": "FRZ-T",
            "location": "目的仓", "实测温度": 5.0, "证据来源": "destination_station",
        })
        self.tc.issue_sign(destination["id"], {
            "reviewer": "目的仓工位", "location": "目的仓", "conclusion": "实测5℃，签收完成",
        })
        return low, alarm, destination

    def test_missing_actual_temperature_is_pending(self):
        sign, errors = self.tc.create_entry({
            "packing_id": 9101, "box_id": "BOX-PENDING", "温度上限": 8,
        })
        self.assertEqual(errors, [])
        self.assertEqual(sign["status"], "待核")
        ok, message, _ = self.tc.check_can_ship(
            self.shipment, {"box_id": "BOX-PENDING", "retest_sign_id": sign["id"]})
        self.assertFalse(ok)
        self.assertIn("缺少本箱实温", message)

    def test_cannot_borrow_result_from_another_box_in_same_cabinet(self):
        self._scenario_evidence()
        other, _ = self.tc.create_entry({
            "packing_id": 9101, "box_id": "BOX-T2", "cabinet_id": "FRZ-T",
            "location": "旧仓", "实测温度": 4.0,
        })
        ok, message, _ = self.tc.check_can_ship(
            self.shipment, {"retest_sign_id": other["id"]})
        self.assertFalse(ok)
        self.assertIn("不能借用", message)

    def test_first_loading_holds_then_original_request_succeeds_after_origin_review(self):
        _, alarm, destination = self._scenario_evidence()

        first = self.shipments.submit_loading(
            shipment_id=self.shipment["id"],
            retest_sign_id=destination["id"],
            request_id="LOAD-ORIGINAL",
        )
        self.assertFalse(first["ok"])
        self.assertFalse(first["outbound"])
        self.assertFalse(self.shipment["outbound"])
        self.assertEqual(self.shipment["出仓状态"], "未出仓")
        self.assertFalse(self.tc.can_close_shift("旧仓"))

        case = self.tc.list_open_exceptions(box_id="BOX-T1")[0]
        denied, message = self.tc.review_exception(case["id"], {
            "location": "目的仓", "conclusion": "目的仓5℃",
        })
        self.assertIsNone(denied)
        self.assertIn("不能替原仓签结", message)
        self.assertTrue(case["is_open"])

        reviewed, message = self.tc.review_exception(case["id"], {
            "location": "旧仓", "reviewer": "仓管",
            "conclusion": "迟到高温报警已补办复核，结合复测放行",
        })
        self.assertIsNotNone(reviewed)
        self.assertEqual(reviewed["status"], "已结案")
        self.assertTrue(self.tc.can_close_shift("旧仓"))
        shift, shift_message = self.tc.close_shift("旧仓")
        self.assertIsNotNone(shift, shift_message)
        self.assertEqual(shift["status"], "已结案")

        second = self.shipments.submit_loading(
            shipment_id=self.shipment["id"],
            retest_sign_id=destination["id"],
            request_id="LOAD-ORIGINAL",
        )
        self.assertTrue(second["ok"], second["message"])
        self.assertTrue(second["outbound"])
        self.assertEqual(self.shipment["status"], "已确认")
        self.assertEqual(float(self.shipment["used_temperature_c"]), 5.0)
        self.assertEqual(float(self.shipment["upper_limit_c"]), 8.0)

        trace = self.shipments.get_temperature_evidence(self.shipment["id"])
        self.assertEqual(float(trace["actual_temperature_c"]), 5.0)
        self.assertIsNotNone(trace["snapshot"])
        sources = {item["source"] for item in trace["snapshot"]["evidence_chain"]}
        self.assertIn("device_alarm", sources)
        self.assertIn("destination_station", sources)
        self.assertNotEqual(alarm["id"], trace["snapshot"]["used_evidence_id"])

        replay = self.shipments.submit_loading(
            shipment_id=self.shipment["id"], request_id="LOAD-ORIGINAL")
        self.assertTrue(replay["ok"])
        self.assertTrue(replay.get("idempotent"))

    def test_successful_snapshot_is_immutable_and_box_qualification_unique(self):
        _, _, destination = self._scenario_evidence()
        case = self.tc.list_open_exceptions(box_id="BOX-T1")[0]
        self.tc.review_exception(case["id"], {"location": "旧仓", "conclusion": "结案"})
        entry, message = self.shipments.confirm_shipment(
            self.shipment["id"], retest_sign_id=destination["id"])
        self.assertIsNotNone(entry, message)
        snapshot_temp = entry["temperature_snapshot"]["actual_temperature_c"]

        # 事后修改证据不影响已发运凭证。
        evidence_id = entry["temperature_snapshot"]["used_evidence_id"]
        evidence = store.find("temperature_evidence", evidence_id)
        evidence["temperature_c"] = 99
        self.assertEqual(entry["temperature_snapshot"]["actual_temperature_c"], snapshot_temp)

        second, errors = self.shipments.create_entry({
            "收货方": "另一车", "物流单号": "TRACK-TEMP-2",
            "发运日期": "2026-11-27", "承运单位": "冷链车",
            "packing_id": 9101, "box_id": "BOX-T1",
        })
        blocked, message = self.shipments.confirm_shipment(
            second["id"], retest_sign_id=destination["id"])
        self.assertIsNone(blocked)
        self.assertIn("已有正式发运资格", message)


if __name__ == "__main__":
    unittest.main()
