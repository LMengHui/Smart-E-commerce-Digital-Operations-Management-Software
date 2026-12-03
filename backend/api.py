import json
import urllib.parse
import analytics
import catalog
import commerce
import insights
import operations
import security
import workflow
import dataquality
import integration
import fulfillment
import sla
import forecast
import pricing


def body(handler):
    length = min(int(handler.headers.get("Content-Length", "0") or 0), 2_000_000)
    raw = handler.rfile.read(length) if length else b"{}"
    if not raw:
        return {}
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("请求数据格式错误")
    if not isinstance(value, dict):
        raise ValueError("请求数据必须为对象")
    return value


def respond(handler, status, data, headers=None):
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    raw = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def parse_path(path):
    parsed = urllib.parse.urlsplit(path)
    query = {
        key: values[-1]
        for key, values in urllib.parse.parse_qs(
            parsed.query, keep_blank_values=True
        ).items()
    }
    return parsed.path.rstrip("/") or "/", query


def dispatch(handler, method, path, query, request_body, user):
    if path == "/api/login" and method == "POST":
        return security.login(
            request_body.get("username"), request_body.get("password")
        )
    if path == "/api/logout" and method == "POST":
        security.logout(handler.token)
        return {"success": True}
    if path == "/api/session" and method == "GET":
        if not user:
            raise PermissionError("请先登录")
        return {
            "user": {
                "id": user["user_id"],
                "username": user["username"],
                "name": user["name"],
                "role": user["role"],
            }
        }
    if path.startswith("/api/") and not user:
        raise PermissionError("请先登录")
    if path == "/api/dashboard" and method == "GET":
        security.require(user, "dashboard")
        return analytics.dashboard(query.get("shop_id"))
    if path == "/api/workflows/alert-tasks" and method == "POST":
        security.require(user, "tasks.write")
        return workflow.build_alert_tasks(user["name"])
    if path == "/api/health" and method == "GET":
        security.require(user, "reports.read")
        return dataquality.health_report()
    if path == "/api/backups" and method == "GET":
        security.require(user, "*")
        return dataquality.list_backups()
    if path == "/api/backups" and method == "POST":
        security.require(user, "*")
        result = dataquality.backup_database()
        security.record(user["name"], "创建数据库备份", "backup", None, result["path"])
        return result
    if path == "/api/settings" and method == "GET":
        security.require(user, "*")
        return dataquality.setting_values()
    if path == "/api/settings" and method == "PATCH":
        security.require(user, "*")
        return dataquality.update_settings(request_body, user["name"])
    if path == "/api/workflows/inventory-check" and method == "GET":
        security.require(user, "inventory.read")
        return workflow.inventory_reconciliation(query.get("shop_id"))
    if path == "/api/inventory/forecast" and method == "GET":
        security.require(user, "inventory.read")
        return forecast.inventory_forecast(
            query.get("shop_id"),
            query.get("as_of"),
            query.get("lead_days", 7),
            query.get("buffer_days", 7),
        )
    if path == "/api/inventory/forecast/tasks" and method == "POST":
        security.require(user, "tasks.write")
        return forecast.create_replenishment_tasks(
            query.get("shop_id"), user["name"], request_body.get("minimum_quantity", 1)
        )
    if path == "/api/pricing" and method == "GET":
        security.require(user, "reports.read")
        return pricing.pricing_review(
            query.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
            query.get("shop_id"),
        )
    if path == "/api/pricing/simulate" and method == "POST":
        security.require(user, "campaigns.write")
        return pricing.simulate_discount(
            request_body.get("product_id"),
            request_body.get("discount"),
            request_body.get("discount_kind", "rate"),
            request_body.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
        )
    if path == "/api/pricing/tasks" and method == "POST":
        security.require(user, "tasks.write")
        return pricing.create_margin_tasks(
            user["name"],
            request_body.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
            query.get("shop_id"),
        )
    if path == "/api/pricing/preview-bulk" and method == "POST":
        security.require(user, "products.write")
        return pricing.preview_bulk_price_change(
            request_body.get("records"),
            request_body.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
        )
    if path == "/api/pricing/bulk" and method == "POST":
        security.require(user, "products.write")
        return pricing.bulk_change_prices(
            request_body.get("records"),
            request_body.get("reason"),
            user["name"],
            request_body.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
        )
    if (
        path.startswith("/api/pricing/products/")
        and path.endswith("/scenarios")
        and method == "GET"
    ):
        security.require(user, "reports.read")
        return pricing.discount_scenarios(
            int(path.split("/")[-2]),
            query.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
        )
    if (
        path.startswith("/api/pricing/products/")
        and path.endswith("/impact")
        and method == "GET"
    ):
        security.require(user, "reports.read")
        return pricing.price_change_impact(
            int(path.split("/")[-2]), query.get("proposed_price")
        )
    if path == "/api/import/products" and method == "POST":
        security.require(user, "products.write")
        return workflow.import_products_csv(
            request_body.get("content", ""), user["name"]
        )
    if path == "/api/import/orders/preview" and method == "POST":
        security.require(user, "orders.write")
        return integration.preview_orders(
            request_body.get("shop_id"),
            request_body.get("platform"),
            request_body.get("records"),
        )
    if path == "/api/import/orders" and method == "POST":
        security.require(user, "orders.write")
        return integration.import_orders(
            request_body.get("shop_id"),
            request_body.get("platform"),
            request_body.get("records"),
            user["name"],
        )
    if path == "/api/import/reviews" and method == "POST":
        security.require(user, "reviews.write")
        return integration.import_reviews(
            request_body.get("shop_id"), request_body.get("records"), user["name"]
        )
    if path == "/api/import/inventory" and method == "POST":
        security.require(user, "inventory.write")
        return integration.import_inventory(
            request_body.get("shop_id"), request_body.get("records"), user["name"]
        )
    if path.startswith("/api/export/") and method == "GET":
        security.require(user, "reports.read")
        csv_text, count = workflow.export_csv(
            path.rsplit("/", 1)[1], query.get("shop_id")
        )
        return {
            "filename": path.rsplit("/", 1)[1] + ".csv",
            "count": count,
            "content": csv_text,
        }
    if path == "/api/alerts" and method == "GET":
        security.require(user, "dashboard")
        return analytics.alerts(query.get("shop_id"))
    if path == "/api/fulfillment" and method == "GET":
        security.require(user, "orders.read")
        return fulfillment.shipping_summary(query.get("shop_id"))
    if path == "/api/sla/tickets" and method == "GET":
        security.require(user, "tickets.read")
        return sla.ticket_sla_report(query.get("shop_id"))
    if path == "/api/sla/escalate" and method == "POST":
        security.require(user, "tickets.write")
        return sla.escalate_overdue_tickets(
            user["name"], request_body.get("minimum_overdue_minutes", 60)
        )
    if path == "/api/fulfillment/batches" and method == "GET":
        security.require(user, "orders.read")
        return fulfillment.list_batches(query)
    if path == "/api/fulfillment/batches" and method == "POST":
        security.require(user, "orders.write")
        return fulfillment.create_batch(
            request_body.get("shop_id"),
            request_body.get("order_ids"),
            user["name"],
        )
    if (
        path.startswith("/api/fulfillment/batches/")
        and path.endswith("/ship")
        and method == "POST"
    ):
        security.require(user, "orders.write")
        return fulfillment.ship_batch(
            int(path.split("/")[-2]),
            request_body.get("carrier"),
            request_body.get("tracking_no"),
            user["name"],
        )
    if (
        path.startswith("/api/fulfillment/batches/")
        and path.endswith("/cancel")
        and method == "POST"
    ):
        security.require(user, "orders.write")
        return fulfillment.cancel_batch(
            int(path.split("/")[-2]),
            user["name"],
            request_body.get("reason", "人工取消"),
        )
    if path.startswith("/api/fulfillment/batches/") and method == "GET":
        security.require(user, "orders.read")
        return fulfillment.batch_detail(int(path.rsplit("/", 1)[1]))
    if path == "/api/reports/sales" and method == "GET":
        security.require(user, "reports.read")
        return analytics.sales_report(
            query.get("start"),
            query.get("end"),
            int(query["shop_id"]) if query.get("shop_id") else None,
        )
    if path == "/api/reports/operations" and method == "GET":
        security.require(user, "reports.read")
        return analytics.operations_report()
    if path == "/api/shops" and method == "GET":
        security.require(user, "shops.read")
        return catalog.list_shops(query)
    if path == "/api/shops" and method == "POST":
        security.require(user, "products.write")
        return catalog.create_shop(request_body)
    if path.startswith("/api/shops/") and method == "PATCH":
        security.require(user, "products.write")
        shop = catalog.update_shop(int(path.rsplit("/", 1)[1]), request_body)
        return shop
    if path == "/api/products" and method == "GET":
        security.require(user, "products.read")
        return catalog.list_products(query)
    if path == "/api/products" and method == "POST":
        security.require(user, "products.write")
        return catalog.create_product(request_body)
    if path == "/api/products/bulk-status" and method == "POST":
        security.require(user, "products.write")
        return catalog.bulk_status(
            request_body.get("product_ids"), request_body.get("status")
        )
    if (
        path.startswith("/api/products/")
        and path.endswith("/publish")
        and method == "POST"
    ):
        security.require(user, "products.write")
        product_id = int(path.split("/")[-2])
        return catalog.publish_product(product_id, request_body.get("shop_ids"))
    if (
        path.startswith("/api/products/")
        and path.endswith("/price")
        and method == "POST"
    ):
        security.require(user, "products.write")
        return pricing.change_product_price(
            int(path.split("/")[-2]),
            request_body.get("new_price"),
            request_body.get("reason"),
            user["name"],
            request_body.get("minimum_margin", pricing.DEFAULT_MINIMUM_MARGIN),
            request_body.get("expected_price"),
        )
    if (
        path.startswith("/api/products/")
        and path.endswith("/price-history")
        and method == "GET"
    ):
        security.require(user, "products.read")
        return pricing.price_change_history(
            int(path.split("/")[-2]), query.get("limit", 100)
        )
    if path.startswith("/api/products/") and method == "GET":
        security.require(user, "products.read")
        return catalog.product_detail(int(path.rsplit("/", 1)[1]))
    if path == "/api/categories" and method == "GET":
        return catalog.categories()
    if path == "/api/inventory" and method == "GET":
        security.require(user, "inventory.read")
        return catalog.inventory_list(query)
    if path == "/api/inventory/adjust" and method == "POST":
        security.require(user, "inventory.write")
        result = catalog.adjust_inventory(request_body, user["name"])
        security.record(
            user["name"],
            "库存调整",
            "inventory",
            request_body.get("product_id"),
            str(result),
        )
        return result
    if path == "/api/inventory/history" and method == "GET":
        security.require(user, "inventory.read")
        return catalog.inventory_history(query)
    if path == "/api/orders" and method == "GET":
        security.require(user, "orders.read")
        return commerce.list_orders(query)
    if (
        path.startswith("/api/orders/")
        and path.endswith("/status")
        and method == "POST"
    ):
        security.require(user, "orders.write")
        order_id = int(path.split("/")[-2])
        return commerce.transition_order(
            order_id,
            request_body.get("status"),
            user["name"],
            request_body.get("note", ""),
        )
    if path.startswith("/api/orders/") and method == "GET":
        security.require(user, "orders.read")
        return commerce.order_detail(int(path.rsplit("/", 1)[1]))
    if path == "/api/tickets" and method == "GET":
        security.require(user, "tickets.read")
        return commerce.list_tickets(query)
    if path == "/api/tickets" and method == "POST":
        security.require(user, "tickets.write")
        return commerce.create_ticket(request_body, user["name"])
    if (
        path.startswith("/api/tickets/")
        and path.endswith("/recommend")
        and method == "GET"
    ):
        security.require(user, "tickets.write")
        return commerce.recommend_assignee(int(path.split("/")[-2]))
    if (
        path.startswith("/api/tickets/")
        and path.endswith("/assign")
        and method == "POST"
    ):
        security.require(user, "tickets.write")
        ticket_id = int(path.split("/")[-2])
        return commerce.assign_ticket(
            ticket_id,
            request_body.get("assignee"),
            user["name"],
            request_body.get("automatic", False),
        )
    if (
        path.startswith("/api/tickets/")
        and path.endswith("/history")
        and method == "GET"
    ):
        security.require(user, "tickets.read")
        return commerce.ticket_history(int(path.split("/")[-2]))
    if path.startswith("/api/tickets/") and method == "PATCH":
        security.require(user, "tickets.write")
        return commerce.update_ticket(
            int(path.rsplit("/", 1)[1]), request_body, user["name"]
        )
    if path == "/api/reviews" and method == "GET":
        security.require(user, "reviews.read")
        return insights.review_list(query)
    if path == "/api/reviews/summary" and method == "GET":
        security.require(user, "reviews.read")
        return insights.review_summary()
    if path == "/api/reviews/analyze" and method == "POST":
        security.require(user, "reviews.write")
        return insights.analyze_pending(request_body.get("limit", 500))
    if (
        path.startswith("/api/reviews/")
        and path.endswith("/analyze")
        and method == "POST"
    ):
        security.require(user, "reviews.write")
        return insights.analyze_review(int(path.split("/")[-2]))
    if (
        path.startswith("/api/reviews/")
        and path.endswith("/reviewed")
        and method == "POST"
    ):
        security.require(user, "reviews.write")
        return insights.mark_reviewed(
            int(path.split("/")[-2]), request_body.get("reviewed", True)
        )
    if path == "/api/competitors" and method == "GET":
        security.require(user, "competitors.read")
        return insights.competitor_list()
    if path == "/api/competitors" and method == "POST":
        security.require(user, "competitors.write")
        return insights.add_competitor(request_body)
    if (
        path.startswith("/api/competitors/")
        and path.endswith("/price")
        and method == "POST"
    ):
        security.require(user, "competitors.write")
        return insights.record_price(
            int(path.split("/")[-2]), request_body.get("price")
        )
    if (
        path.startswith("/api/competitors/")
        and path.endswith("/history")
        and method == "GET"
    ):
        security.require(user, "competitors.read")
        return insights.competitor_history(int(path.split("/")[-2]))
    if (
        path.startswith("/api/competitors/")
        and path.endswith("/enabled")
        and method == "POST"
    ):
        security.require(user, "competitors.write")
        return insights.set_competitor_enabled(
            int(path.split("/")[-2]), request_body.get("enabled", True)
        )
    if path == "/api/campaigns" and method == "GET":
        security.require(user, "campaigns.read")
        return operations.list_campaigns(query)
    if path == "/api/campaigns" and method == "POST":
        security.require(user, "campaigns.write")
        return operations.create_campaign(request_body, user["name"])
    if (
        path.startswith("/api/campaigns/")
        and path.endswith("/status")
        and method == "POST"
    ):
        security.require(user, "campaigns.write")
        return operations.update_campaign_status(
            int(path.split("/")[-2]), request_body.get("status"), user["name"]
        )
    if (
        path.startswith("/api/campaigns/")
        and path.endswith("/performance")
        and method == "GET"
    ):
        security.require(user, "campaigns.read")
        return operations.campaign_performance(int(path.split("/")[-2]))
    if (
        path.startswith("/api/campaigns/")
        and path.endswith("/pricing")
        and method == "GET"
    ):
        security.require(user, "campaigns.read")
        return pricing.campaign_price_review(int(path.split("/")[-2]))
    if path.startswith("/api/campaigns/") and method == "GET":
        security.require(user, "campaigns.read")
        return operations.campaign_detail(int(path.rsplit("/", 1)[1]))
    if path == "/api/tasks" and method == "GET":
        security.require(user, "tasks.read")
        return operations.list_tasks(query)
    if path == "/api/tasks" and method == "POST":
        security.require(user, "tasks.write")
        return operations.create_task(request_body, user["name"])
    if path.startswith("/api/tasks/") and method == "PATCH":
        security.require(user, "tasks.write")
        return operations.update_task(int(path.rsplit("/", 1)[1]), request_body)
    if path == "/api/templates" and method == "GET":
        security.require(user, "templates.read")
        return operations.list_templates(query)
    if path == "/api/templates" and method == "POST":
        security.require(user, "templates.write")
        return operations.create_template(request_body)
    if path == "/api/messages" and method == "GET":
        security.require(user, "templates.read")
        return operations.message_history()
    if path == "/api/messages" and method == "POST":
        security.require(user, "messages.write")
        return operations.send_message(request_body, user["name"])
    if path == "/api/audit" and method == "GET":
        security.require(user, "*")
        return security.audit_list(query)
    return None
