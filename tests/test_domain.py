import os
import sys
import tempfile
import unittest
import datetime
import types
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import catalog
import analytics
import commerce
import dataquality
import integration
import fulfillment
import sla
import forecast
import pricing
import insights
import operations
import security
import storage
import workflow
from run import ExportApi
from util import clean_search, money, page_args, parse_time


class DomainTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = storage.DB_PATH
        self.old_dir = storage.DATA_DIR
        storage.DATA_DIR = self.temp.name
        storage.DB_PATH = os.path.join(self.temp.name, "test.db")
        storage.initialize()

    def tearDown(self):
        storage.DB_PATH = self.old_path
        storage.DATA_DIR = self.old_dir
        self.temp.cleanup()

    def test_dashboard_trend_has_seven_days_of_varied_seed_data(self):
        trend = analytics.dashboard()["order_trend"]
        today = datetime.date.today()
        expected_days = [
            (today - datetime.timedelta(days=offset)).isoformat()
            for offset in reversed(range(7))
        ]
        self.assertEqual([item["day"] for item in trend], expected_days)
        self.assertEqual(sum(item["orders"] for item in trend), 60)
        self.assertEqual(len({item["orders"] for item in trend}), 2)
        self.assertTrue(all(item["revenue"] > 0 for item in trend))

    def test_dashboard_shop_filter_scopes_orders_and_store_metrics(self):
        all_data = analytics.dashboard()
        selected = analytics.dashboard(1)
        self.assertEqual(sum(item["orders"] for item in all_data["order_trend"]), 60)
        self.assertEqual(sum(item["orders"] for item in selected["order_trend"]), 30)
        self.assertEqual([shop["id"] for shop in selected["shop_performance"]], [1])
        self.assertEqual(selected["kpis"]["active_shops"], 1)
        self.assertNotEqual(
            selected["kpis"]["revenue_today"], all_data["kpis"]["revenue_today"]
        )

    def test_export_api_saves_csv_to_selected_path_and_handles_cancel(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "orders.csv")
            exporter = ExportApi()
            exporter.window = types.SimpleNamespace(
                create_file_dialog=lambda *args, **kwargs: (path,)
            )
            webview_stub = types.SimpleNamespace(
                FileDialog=types.SimpleNamespace(SAVE=30)
            )
            with patch.dict(sys.modules, {"webview": webview_stub}):
                saved = exporter.save_csv("订单列表.csv", "\ufeffa,b\r\n1,2")
                with open(path, encoding="utf-8", newline="") as exported:
                    content = exported.read()
                self.assertEqual(saved, path)
                self.assertEqual(content, "\ufeffa,b\r\n1,2")
                exporter.window.create_file_dialog = lambda *args, **kwargs: None
                self.assertEqual(exporter.save_csv("订单列表.csv", ""), "")

    def test_demo_users_are_created_with_encoded_passwords(self):
        user = storage.one("SELECT * FROM users WHERE username='admin'")
        self.assertTrue(security.verify_password("123456", user["password"]))
        self.assertNotEqual(user["password"], "123456")

    def test_login_rejects_invalid_credentials(self):
        with self.assertRaisesRegex(ValueError, "用户名或密码"):
            security.login("admin", "wrong")

    def test_login_returns_role_permissions(self):
        result = security.login("operator", "123456")
        self.assertIn("products.write", result["user"]["permissions"])
        self.assertNotIn("*", result["user"]["permissions"])

    def test_logout_invalidates_session_token(self):
        result = security.login("admin", "123456")
        self.assertIsNotNone(security.session(result["token"]))
        security.logout(result["token"])
        self.assertIsNone(security.session(result["token"]))

    def test_permission_guard_denies_unauthorized_action(self):
        user = {"role": "operator"}
        with self.assertRaises(PermissionError):
            security.require(user, "audit.write")

    def test_shop_code_must_be_unique(self):
        with self.assertRaisesRegex(ValueError, "已存在"):
            catalog.create_shop(
                {
                    "name": "同编码店铺",
                    "platform": "自有商城",
                    "code": "TM001",
                }
            )

    def test_product_creation_validates_required_fields(self):
        with self.assertRaisesRegex(ValueError, "商品名称不能为空"):
            catalog.create_product(
                {
                    "sku": "NEW-1",
                    "category": "办公设备",
                    "price": 10,
                }
            )

    def test_product_search_and_pagination(self):
        result = catalog.list_products({"q": "考勤", "page": "1", "size": "1"})
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["items"]), 1)
        self.assertIn("考勤", result["items"][0]["name"])

    def test_listing_rejects_shop_without_valid_authorization(self):
        result = catalog.publish_product(1, [3])
        self.assertFalse(result[0]["success"])
        self.assertIn("未授权", result[0]["reason"])

    def test_listing_creates_local_shop_product_mapping(self):
        result = catalog.publish_product(6, [1])
        self.assertTrue(result[0]["success"])
        mapping = storage.one(
            "SELECT * FROM shop_products WHERE shop_id=1 AND product_id=6"
        )
        self.assertEqual(mapping["listing_status"], "已上架")

    def test_inventory_adjustment_updates_balance_and_ledger(self):
        before = storage.one(
            "SELECT available FROM inventory WHERE shop_id=1 AND product_id=1"
        )["available"]
        result = catalog.adjust_inventory(
            {
                "shop_id": 1,
                "product_id": 1,
                "delta": 4,
                "reason": "入库补充",
            },
            "测试人员",
        )
        after = storage.one(
            "SELECT available FROM inventory WHERE shop_id=1 AND product_id=1"
        )["available"]
        self.assertEqual(result["after"], before + 4)
        self.assertEqual(after, before + 4)
        log = storage.one(
            "SELECT * FROM inventory_logs WHERE shop_id=1 AND product_id=1 ORDER BY id DESC"
        )
        self.assertEqual(log["delta"], 4)

    def test_inventory_adjustment_prevents_negative_balance(self):
        before = storage.one(
            "SELECT available FROM inventory WHERE shop_id=1 AND product_id=1"
        )["available"]
        with self.assertRaisesRegex(ValueError, "库存不足"):
            catalog.adjust_inventory(
                {
                    "shop_id": 1,
                    "product_id": 1,
                    "delta": -before - 1,
                    "reason": "盘点调整",
                },
                "测试人员",
            )

    def test_order_state_graph_rejects_invalid_transition(self):
        order = storage.one("SELECT * FROM orders WHERE status='已完成' LIMIT 1")
        with self.assertRaisesRegex(ValueError, "不能从"):
            commerce.transition_order(order["id"], "已发货", "测试人员")

    def test_order_transition_records_actor_audit(self):
        order = storage.one("SELECT * FROM orders WHERE status='待发货' LIMIT 1")
        line = storage.one(
            "SELECT * FROM order_lines WHERE order_id=? LIMIT 1", (order["id"],)
        )
        before = storage.one(
            "SELECT available FROM inventory WHERE shop_id=? AND product_id=?",
            (order["shop_id"], line["product_id"]),
        )["available"]
        updated = commerce.transition_order(order["id"], "已发货", "测试人员")
        audit = storage.one(
            "SELECT * FROM audit_logs WHERE target_type='order' AND target_id=?",
            (order["id"],),
        )
        after = storage.one(
            "SELECT available FROM inventory WHERE shop_id=? AND product_id=?",
            (order["shop_id"], line["product_id"]),
        )["available"]
        self.assertEqual(updated["status"], "已发货")
        self.assertEqual(audit["actor"], "测试人员")
        self.assertEqual(after, before - line["quantity"])

    def test_order_cannot_ship_when_available_inventory_is_insufficient(self):
        order = storage.one("SELECT * FROM orders WHERE status='待发货' LIMIT 1")
        line = storage.one(
            "SELECT * FROM order_lines WHERE order_id=? LIMIT 1", (order["id"],)
        )
        storage.execute(
            "UPDATE inventory SET available=0 WHERE shop_id=? AND product_id=?",
            (order["shop_id"], line["product_id"]),
        )
        with self.assertRaisesRegex(ValueError, "库存不足"):
            commerce.transition_order(order["id"], "已发货", "测试人员")

    def test_ticket_recommendation_returns_candidates(self):
        result = commerce.recommend_assignee(1)
        self.assertTrue(result["assignee"])
        self.assertGreaterEqual(len(result["candidates"]), 1)
        self.assertIn("reason", result)

    def test_ticket_assignment_rejects_closed_ticket(self):
        ticket_id, _ = storage.execute(
            "INSERT INTO tickets(ticket_no,shop_id,type,priority,status,title,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                "CLOSED-TEST",
                1,
                "咨询",
                "普通",
                "已解决",
                "已结束工单",
                "2026-01-01",
                "2026-01-01",
            ),
        )
        with self.assertRaisesRegex(ValueError, "不能重新分派"):
            commerce.assign_ticket(ticket_id, "运营专员", "测试人员")

    def test_ticket_resolution_requires_outcome(self):
        with self.assertRaisesRegex(ValueError, "必须填写处理结论"):
            commerce.update_ticket(1, {"status": "已解决"}, "测试人员")

    def test_sentiment_classifier_uses_text_and_rating(self):
        sentiment, confidence, topics, score = insights.sentiment_of(
            "设备损坏，服务回复及时", 1
        )
        self.assertEqual(sentiment, "负向")
        self.assertGreater(confidence, 0)
        self.assertIn("服务", topics)
        self.assertLess(score, 0)

    def test_review_analysis_persists_topics(self):
        result = insights.analyze_review(1)
        saved = storage.one("SELECT * FROM reviews WHERE id=1")
        self.assertEqual(saved["sentiment"], result["sentiment"])
        self.assertIsInstance(result["topics"], list)

    def test_price_record_calculates_relative_difference(self):
        result = insights.record_price(1, 1500)
        self.assertEqual(result["price"], 1500)
        self.assertIn("difference_percent", result)
        self.assertIsInstance(result["alert"], bool)

    def test_campaign_state_transition_requires_review_step(self):
        campaign = operations.create_campaign(
            {
                "name": "测试活动",
                "kind": "满减",
                "shop_id": 1,
                "starts_at": "2026-12-01",
                "ends_at": "2026-12-10",
                "discount": 20,
                "product_ids": [1],
            },
            "测试人员",
        )
        with self.assertRaisesRegex(ValueError, "不能从"):
            operations.update_campaign_status(campaign["id"], "进行中", "测试人员")

    def test_campaign_approval_flow_records_each_transition(self):
        campaign = operations.create_campaign(
            {
                "name": "测试活动流程",
                "kind": "折扣",
                "shop_id": 1,
                "starts_at": "2026-12-01",
                "ends_at": "2026-12-10",
                "discount": 0.9,
                "product_ids": [1],
            },
            "测试人员",
        )
        for status in ("待审核", "已审核", "进行中"):
            campaign = operations.update_campaign_status(
                campaign["id"], status, "测试人员"
            )
        self.assertEqual(campaign["status"], "进行中")
        self.assertEqual(
            storage.scalar(
                "SELECT COUNT(*) FROM audit_logs WHERE target_type='campaign'"
            ),
            3,
        )

    def test_template_render_reports_missing_variables(self):
        template = storage.one("SELECT * FROM templates LIMIT 1")
        result = operations.render_template(template["id"], {})
        self.assertFalse(result["ready"])
        self.assertGreater(len(result["missing_variables"]), 0)

    def test_template_render_replaces_supplied_variables(self):
        template = storage.one("SELECT * FROM templates WHERE trigger_key='shipped'")
        result = operations.render_template(
            template["id"], {"order_no": "A123", "tracking_no": "SF456"}
        )
        self.assertTrue(result["ready"])
        self.assertIn("A123", result["content"])
        self.assertIn("SF456", result["content"])

    def test_template_message_is_saved_as_manual_draft(self):
        template = storage.one("SELECT * FROM templates WHERE trigger_key='shipped'")
        result = operations.send_message(
            {
                "shop_id": 1,
                "customer": "测试客户",
                "template_id": template["id"],
                "variables": {"order_no": "A123", "tracking_no": "SF456"},
            },
            "测试人员",
        )
        self.assertEqual(result["status"], "待人工发送")

    def test_csv_import_validates_rows_and_preserves_valid_data(self):
        content = (
            "商品编码,商品名称,商品分类,售价,成本\n"
            "CSV-1,导入测试商品,办公设备,120,60\n"
            "CSV-2,,办公设备,99,40\n"
        )
        result = workflow.import_products_csv(content, "测试人员")
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(result["rejected"], 1)
        self.assertIsNotNone(storage.one("SELECT id FROM products WHERE sku='CSV-1'"))
        self.assertIsNone(storage.one("SELECT id FROM products WHERE sku='CSV-2'"))

    def test_csv_export_escapes_formula_cells(self):
        storage.execute(
            "INSERT INTO products(sku,name,category,price,cost,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            ("=1+1", "安全测试", "办公设备", 1, 1, "草稿", "2026", "2026"),
        )
        content, count = workflow.export_csv("products")
        self.assertGreaterEqual(count, 1)
        self.assertIn("'=1+1", content)

    def test_alert_task_generation_deduplicates_active_sources(self):
        first = workflow.build_alert_tasks("运营组")
        second = workflow.build_alert_tasks("运营组")
        self.assertGreater(first["examined"], 0)
        self.assertEqual(first["active_tasks"], second["active_tasks"])

    def test_inventory_reconciliation_matches_seeded_movements(self):
        result = workflow.inventory_reconciliation()
        self.assertGreater(result["total"], 0)
        self.assertEqual(result["unbalanced"], 0)

    def test_input_helpers_reject_out_of_range_values(self):
        with self.assertRaises(ValueError):
            money(-5)
        with self.assertRaises(ValueError):
            page_args({"page": "0"})
        with self.assertRaises(ValueError):
            parse_time("yesterday")

    def test_search_helper_removes_like_wildcards(self):
        self.assertEqual(clean_search("a%_b"), "ab")

    def test_platform_order_status_is_mapped_to_internal_state(self):
        result = integration.normalize_order(
            "天猫",
            {
                "orderNo": "PLAT-1",
                "buyerName": "平台客户",
                "total_fee": 120,
                "orderStatus": "WAIT_SELLER_SEND_GOODS",
                "createdAt": "2026-12-01 10:00:00",
                "items": [{"outer_sku": "QZT-1001", "qty": 1, "price": 120}],
            },
        )
        self.assertEqual(result["status"], "待发货")
        self.assertEqual(result["lines"][0]["sku"], "QZT-1001")

    def test_order_import_is_idempotent_by_platform_order_number(self):
        records = [
            {
                "order_no": "PLAT-IDEMPOTENT-1",
                "buyer": "导入客户",
                "amount": 120,
                "status": "待发货",
                "placed_at": "2026-12-01 10:00:00",
                "lines": [{"sku": "QZT-1001", "quantity": 1, "price": 120}],
            }
        ]
        first = integration.import_orders(1, "天猫", records, "测试人员")
        second = integration.import_orders(1, "天猫", records, "测试人员")
        self.assertEqual(first["created"], 1)
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["skipped_duplicates"], 1)

    def test_order_preview_flags_unmapped_product_skus(self):
        result = integration.preview_orders(
            1,
            "京东",
            [
                {
                    "order_no": "PLAT-MISSING-SKU",
                    "buyer": "导入客户",
                    "amount": 120,
                    "status": "待发货",
                    "placed_at": "2026-12-01",
                    "lines": [{"sku": "MISSING", "quantity": 1, "price": 120}],
                }
            ],
        )
        self.assertEqual(result["unmatched_skus"], 1)

    def test_inventory_import_updates_stock_and_writes_adjustment(self):
        result = integration.import_inventory(
            1, [{"sku": "QZT-1001", "available": 90}], "测试人员"
        )
        quantity = storage.one(
            "SELECT available FROM inventory WHERE shop_id=1 AND product_id=1"
        )["available"]
        log = storage.one(
            "SELECT * FROM inventory_logs WHERE shop_id=1 AND product_id=1 ORDER BY id DESC"
        )
        self.assertEqual(quantity, 90)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(log["reason"], "结构化库存导入")

    def test_review_import_ignores_duplicate_content(self):
        records = [
            {
                "sku": "QZT-1001",
                "reviewer": "导入用户",
                "rating": 4,
                "content": "商品不错",
            }
        ]
        first = integration.import_reviews(1, records, "测试人员")
        second = integration.import_reviews(1, records, "测试人员")
        self.assertEqual(first["created"], 1)
        self.assertEqual(second["created"], 0)

    def test_health_report_includes_database_integrity_and_findings(self):
        report = dataquality.health_report()
        self.assertIn("score", report)
        self.assertEqual(report["database"]["integrity"], "ok")
        self.assertTrue(all("healthy" in item for item in report["checks"]))

    def test_settings_update_validates_and_audits_values(self):
        result = dataquality.update_settings(
            {"company_name": "企政通测试中心", "review_negative_threshold": "3"},
            "测试人员",
        )
        self.assertEqual(result["company_name"], "企政通测试中心")
        with self.assertRaisesRegex(ValueError, "1 至 5"):
            dataquality.update_settings({"review_negative_threshold": "9"}, "测试人员")

    def test_database_backup_is_created_inside_data_backups(self):
        result = dataquality.backup_database()
        self.assertTrue(os.path.isfile(result["path"]))
        self.assertEqual(len(dataquality.list_backups()), 1)

    def test_database_backup_rejects_path_outside_data_directory(self):
        outside = os.path.join(self.temp.name, "outside.db")
        with self.assertRaisesRegex(ValueError, "backups"):
            dataquality.backup_database(outside)

    def test_fulfillment_batch_rejects_orders_from_different_shops(self):
        orders = [
            storage.one(
                "SELECT id,shop_id FROM orders WHERE status='待发货' AND shop_id=? LIMIT 1",
                (shop_id,),
            )
            for shop_id in (1, 2)
        ]
        with self.assertRaisesRegex(ValueError, "不能混合"):
            fulfillment.create_batch(1, [item["id"] for item in orders], "测试人员")

    def test_fulfillment_batch_requires_paid_orders(self):
        storage.execute(
            "UPDATE orders SET status='待发货',payment_status='未支付' WHERE id=1"
        )
        with self.assertRaisesRegex(ValueError, "尚未完成支付"):
            fulfillment.create_batch(2, [1], "测试人员")

    def test_fulfillment_batch_checks_shop_inventory(self):
        order = storage.one("SELECT * FROM orders WHERE status='待发货' LIMIT 1")
        line = storage.one(
            "SELECT * FROM order_lines WHERE order_id=? LIMIT 1", (order["id"],)
        )
        storage.execute(
            "UPDATE inventory SET available=0 WHERE shop_id=? AND product_id=?",
            (order["shop_id"], line["product_id"]),
        )
        with self.assertRaisesRegex(ValueError, "库存不足"):
            fulfillment.create_batch(order["shop_id"], [order["id"]], "测试人员")

    def test_shipment_batch_deducts_stock_and_tracks_carrier(self):
        order = storage.one("SELECT * FROM orders WHERE status='待发货' LIMIT 1")
        line = storage.one(
            "SELECT * FROM order_lines WHERE order_id=? LIMIT 1", (order["id"],)
        )
        before = storage.one(
            "SELECT available FROM inventory WHERE shop_id=? AND product_id=?",
            (order["shop_id"], line["product_id"]),
        )["available"]
        batch = fulfillment.create_batch(order["shop_id"], [order["id"]], "测试人员")
        shipped = fulfillment.ship_batch(
            batch["id"], "顺丰速运", "SF123456", "测试人员"
        )
        after = storage.one(
            "SELECT available FROM inventory WHERE shop_id=? AND product_id=?",
            (order["shop_id"], line["product_id"]),
        )["available"]
        updated_order = storage.one("SELECT * FROM orders WHERE id=?", (order["id"],))
        self.assertEqual(shipped["status"], "已发货")
        self.assertEqual(shipped["tracking_no"], "SF123456")
        self.assertEqual(after, before - line["quantity"])
        self.assertEqual(updated_order["status"], "已发货")

    def test_fulfillment_batch_can_be_cancelled_before_shipment(self):
        order = storage.one("SELECT * FROM orders WHERE status='待发货' LIMIT 1")
        batch = fulfillment.create_batch(order["shop_id"], [order["id"]], "测试人员")
        cancelled = fulfillment.cancel_batch(batch["id"], "测试人员", "订单信息需复核")
        self.assertEqual(cancelled["status"], "已取消")
        self.assertEqual(
            storage.one("SELECT status FROM orders WHERE id=?", (order["id"],))[
                "status"
            ],
            "待发货",
        )

    def test_shipped_batch_cannot_be_cancelled(self):
        order = storage.one("SELECT * FROM orders WHERE status='待发货' LIMIT 1")
        batch = fulfillment.create_batch(order["shop_id"], [order["id"]], "测试人员")
        fulfillment.ship_batch(batch["id"], "顺丰速运", "SF999", "测试人员")
        with self.assertRaisesRegex(ValueError, "只有待拣货批次可以取消"):
            fulfillment.cancel_batch(batch["id"], "测试人员", "不应成功")

    def test_ticket_sla_marks_past_due_active_ticket(self):
        result = sla.classify_ticket(
            {
                "id": 77,
                "ticket_no": "SLA-1",
                "title": "逾期测试",
                "assignee": "运营专员",
                "shop_id": 1,
                "status": "处理中",
                "priority": "普通",
                "due_at": "2026-11-30 12:00:00",
            },
            current=__import__("datetime").datetime(2026, 12, 1, 12, 0),
        )
        self.assertEqual(result["state"], "逾期")
        self.assertEqual(result["remaining_minutes"], -1440)

    def test_sla_escalation_promotes_priority_and_creates_followup_task(self):
        ticket_id, _ = storage.execute(
            "INSERT INTO tickets(ticket_no,shop_id,type,priority,status,title,detail,assignee,due_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                "SLA-OVERDUE",
                1,
                "退货退款",
                "普通",
                "处理中",
                "逾期工单",
                "测试逾期升级流程",
                "运营专员",
                "2020-01-01 00:00:00",
                "2020-01-01 00:00:00",
                "2020-01-01 00:00:00",
            ),
        )
        result = sla.escalate_overdue_tickets("测试人员", 60)
        ticket = storage.one("SELECT * FROM tickets WHERE id=?", (ticket_id,))
        task_count = storage.scalar(
            "SELECT COUNT(*) FROM tasks WHERE source_type='sla_ticket' AND source_id=?",
            (ticket_id,),
        )
        self.assertGreaterEqual(result["examined"], 1)
        self.assertEqual(ticket["priority"], "高")
        self.assertEqual(task_count, 1)

    def test_inventory_forecast_reports_velocity_and_restock_target(self):
        result = forecast.inventory_forecast(shop_id=1)
        item = next(row for row in result["items"] if row["product_id"] == 1)
        self.assertIn("daily_rate", item)
        self.assertGreaterEqual(item["target_stock"], item["threshold"])
        self.assertIn("category_summary", result)

    def test_stock_projection_contains_daily_points(self):
        result = forecast.stock_projection(1, 1, horizon_days=3)
        self.assertEqual(len(result["points"]), 4)
        self.assertIn("method", result)

    def test_replenishment_task_generation_uses_inventory_risk(self):
        storage.execute(
            "UPDATE inventory SET available=0 WHERE shop_id=1 AND product_id=1"
        )
        first = forecast.create_replenishment_tasks(shop_id=1, actor="测试人员")
        second = forecast.create_replenishment_tasks(shop_id=1, actor="测试人员")
        self.assertGreaterEqual(first["created_or_active"], 1)
        task_ids = [task["id"] for task in second["tasks"]]
        self.assertEqual(len(task_ids), len(set(task_ids)))

    def test_price_simulation_enforces_margin_floor(self):
        safe = pricing.simulate_discount(1, 0.1, "rate", 0.15)
        unsafe = pricing.simulate_discount(1, 800, "fixed", 0.15)
        self.assertTrue(safe["passes_margin_rule"])
        self.assertFalse(unsafe["passes_margin_rule"])

    def test_price_simulation_rejects_invalid_discount_rule(self):
        with self.assertRaisesRegex(ValueError, "折扣率"):
            pricing.simulate_discount(1, 0.95, "rate")

    def test_campaign_pricing_review_checks_margin_before_approval(self):
        result = pricing.campaign_price_review(1)
        self.assertEqual(result["product_count"], 1)
        self.assertTrue(result["products"][0]["passes_margin_rule"])

    def test_pricing_review_tasks_are_deduplicated(self):
        first = pricing.create_margin_tasks("测试人员", minimum_margin=0.8, shop_id=1)
        second = pricing.create_margin_tasks("测试人员", minimum_margin=0.8, shop_id=1)
        self.assertGreaterEqual(first["created_or_active"], 1)
        self.assertEqual(first["task_ids"], second["task_ids"])

    def test_price_change_updates_shop_mapping_and_history(self):
        result = pricing.change_product_price(
            1, 1399, "年度价格复核", "测试人员", expected_price=1299
        )
        mapping = storage.one(
            "SELECT price FROM shop_products WHERE product_id=1 AND shop_id=1"
        )
        history = pricing.price_change_history(1)
        self.assertEqual(result["new_price"], 1399)
        self.assertEqual(mapping["price"], 1399)
        self.assertEqual(history[0]["reason"], "年度价格复核")

    def test_price_change_rejects_stale_expected_price(self):
        with self.assertRaisesRegex(ValueError, "售价已变化"):
            pricing.change_product_price(
                1, 1399, "冲突检查", "测试人员", expected_price=1000
            )

    def test_price_change_respects_minimum_margin_floor(self):
        with self.assertRaisesRegex(ValueError, "最低毛利价"):
            pricing.change_product_price(1, 700, "毛利测试", "测试人员")

    def test_bulk_price_change_is_atomic_when_any_row_is_invalid(self):
        with self.assertRaisesRegex(ValueError, "未全部通过"):
            pricing.bulk_change_prices(
                [
                    {"product_id": 1, "new_price": 1400, "expected_price": 1299},
                    {"product_id": 9999, "new_price": 100},
                ],
                "批量改价",
                "测试人员",
            )
        self.assertEqual(
            storage.one("SELECT price FROM products WHERE id=1")["price"], 1299
        )

    def test_bulk_price_preview_reports_each_row_validation(self):
        result = pricing.preview_bulk_price_change(
            [
                {"product_id": 1, "new_price": 1400},
                {"product_id": 9999, "new_price": 100},
            ]
        )
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(result["rejected"], 1)
        self.assertFalse(result["ready"])

    def test_price_impact_uses_same_volume_assumption(self):
        result = pricing.price_change_impact(1, 1399)
        self.assertEqual(result["proposed_price"], 1399)
        self.assertGreaterEqual(result["observed_units_30_days"], 0)
        self.assertIn("持平假设", result["warning"])


if __name__ == "__main__":
    unittest.main()
