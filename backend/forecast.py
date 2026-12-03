import datetime
import math
from storage import rows, one
from util import integer, now
from operations import create_task_from_alert


DEFAULT_LEAD_DAYS = 7
DEFAULT_BUFFER_DAYS = 7


def _bounds(as_of, lookback_days):
    as_of = as_of or datetime.date.today()
    if isinstance(as_of, str):
        try:
            as_of = datetime.date.fromisoformat(as_of)
        except ValueError:
            raise ValueError("预测日期应为 YYYY-MM-DD")
    if not isinstance(as_of, datetime.date):
        raise ValueError("预测日期格式无效")
    return as_of, as_of - datetime.timedelta(days=lookback_days - 1)


def daily_sales(as_of=None, lookback_days=28, shop_id=None):
    lookback_days = integer(lookback_days, "统计天数", 7, 120)
    as_of, start = _bounds(as_of, lookback_days)
    clauses = [
        "date(o.placed_at)>=?",
        "date(o.placed_at)<=?",
        "o.payment_status='已支付'",
        "o.status NOT IN ('已关闭','退款处理中')",
    ]
    args = [start.isoformat(), as_of.isoformat()]
    if shop_id:
        clauses.append("o.shop_id=?")
        args.append(integer(shop_id, "店铺编号", 1))
    return rows(
        "SELECT o.shop_id,ol.product_id,date(o.placed_at) AS sale_day,SUM(ol.quantity) AS units FROM orders o JOIN order_lines ol ON ol.order_id=o.id WHERE "
        + " AND ".join(clauses)
        + " GROUP BY o.shop_id,ol.product_id,date(o.placed_at)",
        args,
    )


def _velocity(records, as_of, lookback_days):
    recent_start = as_of - datetime.timedelta(days=6)
    recent = 0
    previous = 0
    total = 0
    for record in records:
        day = datetime.date.fromisoformat(record["sale_day"])
        units = int(record["units"])
        total += units
        if day >= recent_start:
            recent += units
        else:
            previous += units
    recent_rate = recent / min(7, lookback_days)
    previous_days = max(1, lookback_days - 7)
    previous_rate = previous / previous_days
    if recent + previous == 0:
        velocity = 0.0
    elif lookback_days <= 7:
        velocity = recent_rate
    else:
        velocity = recent_rate * 0.65 + previous_rate * 0.35
    return {
        "units_in_period": total,
        "recent_units": recent,
        "recent_daily_rate": round(recent_rate, 3),
        "previous_daily_rate": round(previous_rate, 3),
        "daily_rate": round(velocity, 3),
    }


def inventory_forecast(
    shop_id=None,
    as_of=None,
    lead_days=DEFAULT_LEAD_DAYS,
    buffer_days=DEFAULT_BUFFER_DAYS,
):
    lead_days = integer(lead_days, "采购提前期", 1, 90)
    buffer_days = integer(buffer_days, "库存缓冲天数", 1, 90)
    as_of, start = _bounds(as_of, 28)
    history = daily_sales(as_of, 28, shop_id)
    by_key = {}
    for record in history:
        by_key.setdefault((record["shop_id"], record["product_id"]), []).append(record)
    clauses = []
    args = []
    if shop_id:
        clauses.append("i.shop_id=?")
        args.append(integer(shop_id, "店铺编号", 1))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    inventory = rows(
        "SELECT i.*,s.name AS shop_name,p.name AS product_name,p.sku,p.category FROM inventory i JOIN shops s ON s.id=i.shop_id JOIN products p ON p.id=i.product_id"
        + where
        + " ORDER BY i.available,i.shop_id,p.id",
        args,
    )
    forecast = []
    for item in inventory:
        rates = _velocity(
            by_key.get((item["shop_id"], item["product_id"]), []), as_of, 28
        )
        velocity = rates["daily_rate"]
        days_cover = item["available"] / velocity if velocity else None
        target = max(item["threshold"], math.ceil(velocity * (lead_days + buffer_days)))
        reorder_quantity = max(0, target - item["available"])
        if item["available"] == 0:
            risk = "缺货"
        elif days_cover is not None and days_cover <= lead_days:
            risk = "提前期风险"
        elif item["available"] <= item["threshold"]:
            risk = "低于安全线"
        elif days_cover is None:
            risk = "暂无销量"
        else:
            risk = "正常"
        forecast.append(
            {
                "inventory_id": item["id"],
                "shop_id": item["shop_id"],
                "shop_name": item["shop_name"],
                "product_id": item["product_id"],
                "product_name": item["product_name"],
                "sku": item["sku"],
                "category": item["category"],
                "available": item["available"],
                "threshold": item["threshold"],
                **rates,
                "estimated_days_cover": (
                    round(days_cover, 1) if days_cover is not None else None
                ),
                "lead_days": lead_days,
                "buffer_days": buffer_days,
                "target_stock": target,
                "recommended_replenishment": reorder_quantity,
                "risk": risk,
            }
        )
    risks = [
        item
        for item in forecast
        if item["risk"] in ("缺货", "提前期风险", "低于安全线")
    ]
    categories = {}
    for item in forecast:
        summary = categories.setdefault(
            item["category"], {"sku_count": 0, "available": 0, "risk_count": 0}
        )
        summary["sku_count"] += 1
        summary["available"] += item["available"]
        summary["risk_count"] += int(
            item["risk"] in ("缺货", "提前期风险", "低于安全线")
        )
    return {
        "as_of": as_of.isoformat(),
        "history_start": start.isoformat(),
        "lead_days": lead_days,
        "buffer_days": buffer_days,
        "items": forecast,
        "risk_count": len(risks),
        "recommended_units": sum(item["recommended_replenishment"] for item in risks),
        "category_summary": categories,
        "generated_at": now(),
    }


def forecast_item(
    shop_id,
    product_id,
    as_of=None,
    lead_days=DEFAULT_LEAD_DAYS,
    buffer_days=DEFAULT_BUFFER_DAYS,
):
    shop_id = integer(shop_id, "店铺编号", 1)
    product_id = integer(product_id, "商品编号", 1)
    report = inventory_forecast(shop_id, as_of, lead_days, buffer_days)
    result = next(
        (item for item in report["items"] if item["product_id"] == product_id), None
    )
    if not result:
        raise ValueError("未找到该店铺的商品库存")
    return result


def stock_projection(shop_id, product_id, horizon_days=30, as_of=None):
    horizon_days = integer(horizon_days, "预测天数", 1, 180)
    item = forecast_item(shop_id, product_id, as_of)
    as_of_date, _ = _bounds(as_of, 28)
    velocity = item["daily_rate"]
    points = []
    threshold_day = None
    stockout_day = None
    for offset in range(horizon_days + 1):
        projected = max(0, round(item["available"] - velocity * offset, 1))
        day = (as_of_date + datetime.timedelta(days=offset)).isoformat()
        points.append({"day": day, "projected_stock": projected})
        if threshold_day is None and projected <= item["threshold"]:
            threshold_day = day
        if stockout_day is None and projected <= 0:
            stockout_day = day
    return {
        "product": item,
        "horizon_days": horizon_days,
        "points": points,
        "threshold_day": threshold_day,
        "stockout_day": stockout_day,
        "method": "近 7 日与此前 21 日移动加权日均销量",
    }


def create_replenishment_tasks(shop_id=None, actor="运营组", minimum_quantity=1):
    minimum_quantity = integer(minimum_quantity, "最小补货量", 1, 100000)
    report = inventory_forecast(shop_id)
    selected = [
        item
        for item in report["items"]
        if item["recommended_replenishment"] >= minimum_quantity
    ]
    tasks = []
    for item in selected:
        from storage import connect

        with connect() as conn:
            existing = conn.execute(
                "SELECT id FROM tasks WHERE source_type='replenishment' AND source_id=? AND shop_id=? AND status IN ('待处理','进行中')",
                (item["inventory_id"], item["shop_id"]),
            ).fetchone()
        if existing:
            tasks.append(one("SELECT * FROM tasks WHERE id=?", (existing["id"],)))
            continue
        from operations import create_task

        task = create_task(
            {
                "title": "补充库存：" + item["product_name"],
                "category": "库存",
                "shop_id": item["shop_id"],
                "assignee": actor,
                "priority": "紧急" if item["risk"] == "缺货" else "高",
                "detail": "建议补充 %d 件，预计可用库存覆盖 %.1f 天"
                % (
                    item["recommended_replenishment"],
                    item["estimated_days_cover"] or 0,
                ),
            },
            actor,
        )
        with connect(write=True) as conn:
            conn.execute(
                "UPDATE tasks SET source_type='replenishment',source_id=? WHERE id=?",
                (item["inventory_id"], task["id"]),
            )
        tasks.append(one("SELECT * FROM tasks WHERE id=?", (task["id"],)))
    return {
        "examined": len(report["items"]),
        "created_or_active": len(tasks),
        "tasks": tasks,
    }
