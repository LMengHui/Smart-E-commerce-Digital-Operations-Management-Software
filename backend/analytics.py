import datetime
from storage import rows, one, scalar
from util import now, percent


def dashboard(shop_id=None):
    shop_id = int(shop_id) if shop_id not in (None, "") else None
    shop_filter = " AND shop_id=?" if shop_id is not None else ""
    shop_args = (shop_id,) if shop_id is not None else ()
    today = datetime.date.today().isoformat()
    start = (datetime.date.today() - datetime.timedelta(days=6)).isoformat()
    orders_today = scalar(
        "SELECT COUNT(*) FROM orders WHERE substr(placed_at,1,10)=?" + shop_filter,
        (today,) + shop_args,
    )
    revenue_today = scalar(
        "SELECT COALESCE(SUM(amount),0) FROM orders WHERE substr(placed_at,1,10)=? AND payment_status='已支付'"
        + shop_filter,
        (today,) + shop_args,
    )
    pending_orders = scalar(
        "SELECT COUNT(*) FROM orders WHERE status IN ('待付款','待发货')"
        + shop_filter,
        shop_args,
    )
    open_tickets = scalar(
        "SELECT COUNT(*) FROM tickets WHERE status IN ('待分派','处理中','待客户反馈')"
        + shop_filter,
        shop_args,
    )
    low_stock = scalar(
        "SELECT COUNT(*) FROM inventory WHERE available<=threshold" + shop_filter,
        shop_args,
    )
    negative_reviews = scalar(
        "SELECT COUNT(*) FROM reviews WHERE sentiment='负向'" + shop_filter,
        shop_args,
    )
    open_tasks = scalar(
        "SELECT COUNT(*) FROM tasks WHERE status IN ('待处理','进行中')"
        + shop_filter,
        shop_args,
    )
    selected_shop_filter = " AND id=?" if shop_id is not None else ""
    active_shops = scalar(
        "SELECT COUNT(*) FROM shops WHERE status='正常'" + selected_shop_filter,
        shop_args,
    )
    shops_attention = scalar(
        "SELECT COUNT(*) FROM shops WHERE status<>'正常'" + selected_shop_filter,
        shop_args,
    )
    active_campaigns = scalar(
        "SELECT COUNT(*) FROM campaigns WHERE status IN ('已审核','进行中')"
        + shop_filter,
        shop_args,
    )
    date_filter = shop_filter
    trend_by_day = {
        item["day"]: item
        for item in rows(
            "SELECT substr(placed_at,1,10) AS day,COUNT(*) AS orders,COALESCE(SUM(amount),0) AS revenue FROM orders WHERE substr(placed_at,1,10)>=? AND substr(placed_at,1,10)<=?"
            + date_filter
            + " GROUP BY day ORDER BY day",
            (start, today) + shop_args,
        )
    }
    order_trend = []
    for offset in range(7):
        day = datetime.date.fromisoformat(start) + datetime.timedelta(days=offset)
        item = trend_by_day.get(day.isoformat(), {})
        order_trend.append(
            {
                "day": day.isoformat(),
                "orders": int(item.get("orders", 0)),
                "revenue": float(item.get("revenue", 0)),
            }
        )
    status_distribution = rows(
        "SELECT status,COUNT(*) AS count FROM orders WHERE 1=1"
        + shop_filter
        + " GROUP BY status ORDER BY count DESC",
        shop_args,
    )
    performance_shop_filter = " WHERE s.id=?" if shop_id is not None else ""
    shop_performance = rows(
        'SELECT s.id,s.name,s.platform,COUNT(o.id) AS orders,COALESCE(SUM(CASE WHEN o.payment_status="已支付" THEN o.amount ELSE 0 END),0) AS revenue FROM shops s LEFT JOIN orders o ON o.shop_id=s.id AND substr(o.placed_at,1,10)>=?'
        + performance_shop_filter
        + " GROUP BY s.id ORDER BY revenue DESC",
        (start,) + shop_args,
    )
    top_products = rows(
        "SELECT p.id,p.name,p.sku,SUM(ol.quantity) AS units,SUM(ol.quantity*ol.unit_price) AS revenue FROM order_lines ol JOIN orders o ON o.id=ol.order_id JOIN products p ON p.id=ol.product_id WHERE substr(o.placed_at,1,10)>=?"
        + (" AND o.shop_id=?" if shop_id is not None else "")
        + " GROUP BY p.id ORDER BY revenue DESC LIMIT 5",
        (start,) + shop_args,
    )
    priorities = rows(
        "SELECT priority,COUNT(*) AS count FROM tickets WHERE status IN ('待分派','处理中')"
        + shop_filter
        + " GROUP BY priority ORDER BY CASE priority WHEN '紧急' THEN 0 WHEN '高' THEN 1 ELSE 2 END",
        shop_args,
    )
    return {
        "today": today,
        "kpis": {
            "orders_today": orders_today,
            "revenue_today": round(revenue_today, 2),
            "pending_orders": pending_orders,
            "open_tickets": open_tickets,
            "low_stock": low_stock,
            "negative_reviews": negative_reviews,
            "open_tasks": open_tasks,
            "active_shops": active_shops,
            "shops_attention": shops_attention,
            "active_campaigns": active_campaigns,
        },
        "order_trend": order_trend,
        "status_distribution": status_distribution,
        "shop_performance": shop_performance,
        "top_products": top_products,
        "ticket_priorities": priorities,
    }


def sales_report(start_date=None, end_date=None, shop_id=None):
    end_date = end_date or datetime.date.today().isoformat()
    start_date = (
        start_date or (datetime.date.today() - datetime.timedelta(days=29)).isoformat()
    )
    clauses = ["substr(o.placed_at,1,10)>=?", "substr(o.placed_at,1,10)<=?"]
    args = [start_date, end_date]
    if shop_id:
        clauses.append("o.shop_id=?")
        args.append(shop_id)
    where = " AND ".join(clauses)
    daily = rows(
        'SELECT substr(o.placed_at,1,10) AS day,COUNT(*) AS orders,SUM(CASE WHEN o.payment_status="已支付" THEN o.amount ELSE 0 END) AS paid_amount,SUM(CASE WHEN o.payment_status="已支付" THEN 1 ELSE 0 END) AS paid_orders FROM orders o WHERE '
        + where
        + " GROUP BY day ORDER BY day",
        args,
    )
    totals = one(
        'SELECT COUNT(*) AS order_count,COALESCE(SUM(CASE WHEN payment_status="已支付" THEN amount ELSE 0 END),0) AS revenue,COALESCE(AVG(CASE WHEN payment_status="已支付" THEN amount END),0) AS average_order FROM orders o WHERE '
        + where,
        args,
    )
    status = rows(
        "SELECT o.status,COUNT(*) AS count FROM orders o WHERE "
        + where
        + " GROUP BY o.status ORDER BY count DESC",
        args,
    )
    return {
        "range": {"start": start_date, "end": end_date},
        "totals": totals,
        "daily": daily,
        "status": status,
    }


def operations_report():
    inventory = rows(
        "SELECT s.name AS shop_name,COUNT(*) AS sku_count,SUM(i.available) AS available,SUM(i.locked) AS locked,SUM(CASE WHEN i.available<=i.threshold THEN 1 ELSE 0 END) AS low_count FROM inventory i JOIN shops s ON s.id=i.shop_id GROUP BY s.id ORDER BY s.id"
    )
    tickets = rows(
        "SELECT status,priority,COUNT(*) AS count FROM tickets GROUP BY status,priority ORDER BY status,priority"
    )
    tasks = rows(
        "SELECT assignee,status,COUNT(*) AS count FROM tasks GROUP BY assignee,status ORDER BY assignee,status"
    )
    campaigns = rows("SELECT status,COUNT(*) AS count FROM campaigns GROUP BY status")
    return {
        "inventory": inventory,
        "tickets": tickets,
        "tasks": tasks,
        "campaigns": campaigns,
    }


def product_report():
    products = rows(
        "SELECT p.id,p.sku,p.name,p.category,p.price,p.cost,p.status,COALESCE(SUM(ol.quantity),0) AS sold,COALESCE(SUM(ol.quantity*ol.unit_price),0) AS revenue,COALESCE(SUM(i.available),0) AS inventory FROM products p LEFT JOIN order_lines ol ON ol.product_id=p.id LEFT JOIN inventory i ON i.product_id=p.id GROUP BY p.id ORDER BY revenue DESC"
    )
    categories = rows(
        "SELECT category,COUNT(*) AS products,COALESCE(AVG(price),0) AS average_price FROM products GROUP BY category ORDER BY products DESC"
    )
    return {"products": products, "categories": categories}


def alerts(shop_id=None):
    shop_id = int(shop_id) if shop_id not in (None, "") else None
    inventory_filter = " AND i.shop_id=?" if shop_id is not None else ""
    ticket_filter = " AND t.shop_id=?" if shop_id is not None else ""
    review_filter = " AND r.shop_id=?" if shop_id is not None else ""
    shop_args = (shop_id,) if shop_id is not None else ()
    result = []
    for row in rows(
        "SELECT i.*,p.name AS product_name,s.name AS shop_name FROM inventory i JOIN products p ON p.id=i.product_id JOIN shops s ON s.id=i.shop_id WHERE i.available<=i.threshold"
        + inventory_filter
        + " ORDER BY i.available",
        shop_args,
    ):
        result.append(
            {
                "kind": "库存预警",
                "severity": "高" if row["available"] == 0 else "普通",
                "title": row["shop_name"] + " · " + row["product_name"],
                "detail": "可用库存 %d，安全库存 %d"
                % (row["available"], row["threshold"]),
                "target_type": "inventory",
                "target_id": row["id"],
            }
        )
    for row in rows(
        "SELECT t.*,s.name AS shop_name FROM tickets t JOIN shops s ON s.id=t.shop_id WHERE t.status IN ('待分派','处理中') AND t.priority='紧急'"
        + ticket_filter
        + " ORDER BY t.created_at",
        shop_args,
    ):
        result.append(
            {
                "kind": "售后工单",
                "severity": "紧急",
                "title": row["ticket_no"] + " · " + row["title"],
                "detail": row["shop_name"] + " · " + row["status"],
                "target_type": "ticket",
                "target_id": row["id"],
            }
        )
    for row in rows(
        "SELECT r.*,p.name AS product_name,s.name AS shop_name FROM reviews r JOIN products p ON p.id=r.product_id JOIN shops s ON s.id=r.shop_id WHERE r.sentiment='负向' AND r.reviewed=0"
        + review_filter
        + " ORDER BY r.created_at DESC LIMIT 20",
        shop_args,
    ):
        result.append(
            {
                "kind": "负向评论",
                "severity": "高",
                "title": row["product_name"] + " · " + str(row["rating"]) + "星评价",
                "detail": row["content"],
                "target_type": "review",
                "target_id": row["id"],
            }
        )
    return result


def report_summary():
    data = dashboard()
    sales = sales_report()
    operations = operations_report()
    return {
        "dashboard": data,
        "sales": sales,
        "operations": operations,
        "alerts": alerts(),
        "generated_at": now(),
    }
