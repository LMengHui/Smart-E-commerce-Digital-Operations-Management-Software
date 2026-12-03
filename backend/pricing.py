import statistics
from storage import connect, rows, one, scalar
from util import money, integer, now, text


DEFAULT_MINIMUM_MARGIN = 0.15


def _price_inputs(minimum_margin):
    try:
        minimum_margin = float(minimum_margin)
    except (TypeError, ValueError):
        raise ValueError("最低毛利率必须为数字")
    if minimum_margin < 0 or minimum_margin >= 0.9:
        raise ValueError("最低毛利率应在 0 至 90% 之间")
    return minimum_margin


def competitor_average(product_id):
    prices = [
        item["price"]
        for item in rows(
            "SELECT pr.price FROM price_records pr JOIN competitors c ON c.id=pr.competitor_id WHERE c.product_id=? AND c.enabled=1 AND pr.id IN (SELECT MAX(id) FROM price_records GROUP BY competitor_id)",
            (product_id,),
        )
    ]
    return round(statistics.median(prices), 2) if prices else None


def product_price_review(product_id, minimum_margin=DEFAULT_MINIMUM_MARGIN):
    product_id = integer(product_id, "商品编号", 1)
    minimum_margin = _price_inputs(minimum_margin)
    product = one("SELECT * FROM products WHERE id=?", (product_id,))
    if not product:
        raise ValueError("商品不存在")
    cost = float(product["cost"] or 0)
    price = float(product["price"] or 0)
    margin = (price - cost) / price if price else 0
    minimum_price = cost / (1 - minimum_margin) if cost else 0
    competitor_price = competitor_average(product_id)
    suggested = price
    reasons = []
    if margin < minimum_margin:
        suggested = max(suggested, minimum_price)
        reasons.append("当前毛利低于配置底线")
    if competitor_price is not None and price > competitor_price * 1.03:
        competitive_price = competitor_price * 0.99
        if competitive_price >= minimum_price:
            suggested = min(suggested, competitive_price)
            reasons.append("当前售价高于主要竞品中位价")
        else:
            reasons.append("竞品价格低于本商品最低毛利价，不建议直接跟价")
    if not reasons:
        reasons.append("当前价格未触发主要风险规则")
    recent_units = scalar(
        "SELECT COALESCE(SUM(ol.quantity),0) FROM order_lines ol JOIN orders o ON o.id=ol.order_id WHERE ol.product_id=? AND o.payment_status='已支付' AND date(o.placed_at)>=date('now','-30 day')",
        (product_id,),
    )
    available = scalar(
        "SELECT COALESCE(SUM(available),0) FROM inventory WHERE product_id=?",
        (product_id,),
    )
    return {
        "product_id": product_id,
        "sku": product["sku"],
        "name": product["name"],
        "category": product["category"],
        "cost": round(cost, 2),
        "current_price": round(price, 2),
        "current_margin": round(margin, 4),
        "minimum_margin": minimum_margin,
        "minimum_viable_price": round(minimum_price, 2),
        "competitor_median_price": competitor_price,
        "suggested_price": round(max(0, suggested), 2),
        "estimated_unit_profit": round(max(0, suggested) - cost, 2),
        "recent_30_day_units": recent_units,
        "available_inventory": available,
        "reasons": reasons,
    }


def pricing_review(minimum_margin=DEFAULT_MINIMUM_MARGIN, shop_id=None):
    minimum_margin = _price_inputs(minimum_margin)
    clauses = []
    args = []
    if shop_id:
        clauses.append("i.shop_id=?")
        args.append(integer(shop_id, "店铺编号", 1))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    products = rows(
        "SELECT DISTINCT p.id,p.name,p.sku FROM products p LEFT JOIN inventory i ON i.product_id=p.id"
        + where
        + " ORDER BY p.id",
        args,
    )
    results = [product_price_review(item["id"], minimum_margin) for item in products]
    warnings = [
        item
        for item in results
        if item["current_margin"] < minimum_margin
        or item["suggested_price"] != item["current_price"]
    ]
    categories = {}
    for item in results:
        group = categories.setdefault(
            item["category"],
            {
                "product_count": 0,
                "warning_count": 0,
                "margin_total": 0.0,
                "inventory_cost_value": 0.0,
            },
        )
        group["product_count"] += 1
        group["warning_count"] += int(item in warnings)
        group["margin_total"] += item["current_margin"]
        group["inventory_cost_value"] += item["available_inventory"] * item["cost"]
    for group in categories.values():
        group["average_margin"] = round(
            group["margin_total"] / max(1, group["product_count"]), 4
        )
        del group["margin_total"]
    return {
        "minimum_margin": minimum_margin,
        "total_products": len(results),
        "warning_count": len(warnings),
        "average_margin": round(
            sum(item["current_margin"] for item in results) / max(1, len(results)), 4
        ),
        "inventory_cost_value": round(
            sum(item["available_inventory"] * item["cost"] for item in results), 2
        ),
        "category_summary": categories,
        "products": results,
        "warnings": warnings,
    }


def margin_task_preview(minimum_margin=DEFAULT_MINIMUM_MARGIN, shop_id=None):
    report = pricing_review(minimum_margin, shop_id)
    candidates = []
    for item in report["warnings"]:
        shops = rows(
            "SELECT s.id AS shop_id,s.name AS shop_name FROM shop_products sp JOIN shops s ON s.id=sp.shop_id WHERE sp.product_id=? AND sp.listing_status='已上架' AND s.status='正常' ORDER BY s.id",
            (item["product_id"],),
        )
        if shop_id:
            shops = [shop for shop in shops if shop["shop_id"] == int(shop_id)]
        for shop in shops:
            candidates.append(
                {
                    "product_id": item["product_id"],
                    "sku": item["sku"],
                    "product_name": item["name"],
                    "shop_id": shop["shop_id"],
                    "shop_name": shop["shop_name"],
                    "current_price": item["current_price"],
                    "suggested_price": item["suggested_price"],
                    "current_margin": item["current_margin"],
                    "minimum_margin": item["minimum_margin"],
                    "reasons": item["reasons"],
                }
            )
    return {"candidate_count": len(candidates), "items": candidates}


def create_margin_tasks(actor, minimum_margin=DEFAULT_MINIMUM_MARGIN, shop_id=None):
    from operations import create_task
    from storage import connect

    preview = margin_task_preview(minimum_margin, shop_id)
    created = []
    for item in preview["items"]:
        with connect() as conn:
            existing = conn.execute(
                "SELECT id FROM tasks WHERE source_type='pricing_review' AND source_id=? AND shop_id=? AND status IN ('待处理','进行中')",
                (item["product_id"], item["shop_id"]),
            ).fetchone()
        if existing:
            created.append(existing["id"])
            continue
        task = create_task(
            {
                "title": "复核商品定价：" + item["product_name"],
                "category": "商品",
                "shop_id": item["shop_id"],
                "assignee": actor,
                "priority": "高",
                "detail": "当前售价 %.2f，建议复核价 %.2f；%s"
                % (
                    item["current_price"],
                    item["suggested_price"],
                    "；".join(item["reasons"]),
                ),
            },
            actor,
        )
        with connect(write=True) as conn:
            conn.execute(
                "UPDATE tasks SET source_type='pricing_review',source_id=? WHERE id=?",
                (item["product_id"], task["id"]),
            )
        created.append(task["id"])
    return {
        "examined": preview["candidate_count"],
        "created_or_active": len(created),
        "task_ids": created,
    }


def simulate_discount(
    product_id, discount, discount_kind="rate", minimum_margin=DEFAULT_MINIMUM_MARGIN
):
    product_id = integer(product_id, "商品编号", 1)
    discount = money(discount, "优惠参数")
    minimum_margin = _price_inputs(minimum_margin)
    product = one("SELECT * FROM products WHERE id=?", (product_id,))
    if not product:
        raise ValueError("商品不存在")
    current = float(product["price"] or 0)
    cost = float(product["cost"] or 0)
    if discount_kind == "rate":
        if discount < 0 or discount > 0.9:
            raise ValueError("折扣率应为 0 至 0.9，例如 0.1 表示九折")
        campaign_price = current * (1 - discount)
    elif discount_kind == "fixed":
        campaign_price = current - discount
    else:
        raise ValueError("优惠类型只能是 rate 或 fixed")
    campaign_price = round(max(0, campaign_price), 2)
    margin = (campaign_price - cost) / campaign_price if campaign_price else 0
    minimum_price = cost / (1 - minimum_margin) if cost else 0
    return {
        "product_id": product_id,
        "sku": product["sku"],
        "name": product["name"],
        "current_price": round(current, 2),
        "campaign_price": campaign_price,
        "cost": round(cost, 2),
        "unit_profit": round(campaign_price - cost, 2),
        "gross_margin": round(margin, 4),
        "minimum_margin": minimum_margin,
        "minimum_price": round(minimum_price, 2),
        "passes_margin_rule": campaign_price >= minimum_price,
        "discount_kind": discount_kind,
    }


def campaign_price_review(campaign_id, minimum_margin=DEFAULT_MINIMUM_MARGIN):
    campaign = one("SELECT * FROM campaigns WHERE id=?", (campaign_id,))
    if not campaign:
        raise ValueError("营销活动不存在")
    product_ids = [
        item["product_id"]
        for item in rows(
            "SELECT product_id FROM campaign_products WHERE campaign_id=?",
            (campaign_id,),
        )
    ]
    kind = "rate" if 0 < campaign["discount"] <= 0.9 else "fixed"
    simulations = [
        simulate_discount(
            product_id,
            campaign["discount"],
            kind,
            minimum_margin,
        )
        for product_id in product_ids
    ]
    violations = [item for item in simulations if not item["passes_margin_rule"]]
    return {
        "campaign_id": campaign_id,
        "campaign_name": campaign["name"],
        "discount_kind": kind,
        "products": simulations,
        "product_count": len(simulations),
        "margin_violations": len(violations),
        "ready_for_review": bool(simulations) and not violations,
        "violations": violations,
    }


def discount_scenarios(product_id, minimum_margin=DEFAULT_MINIMUM_MARGIN):
    scenarios = []
    for rate in (0, 0.05, 0.1, 0.15, 0.2):
        result = simulate_discount(
            product_id,
            rate,
            "rate",
            minimum_margin,
        )
        result["discount_rate"] = rate
        result["label"] = "不打折" if rate == 0 else "%d%% 优惠" % (rate * 100)
        scenarios.append(result)
    safe = [item for item in scenarios if item["passes_margin_rule"]]
    return {
        "product_id": product_id,
        "scenarios": scenarios,
        "maximum_safe_discount_rate": max(
            (item["discount_rate"] for item in safe), default=0
        ),
        "minimum_margin": _price_inputs(minimum_margin),
    }


def validate_price_change(conn, record, minimum_margin):
    product_id = integer(record.get("product_id"), "商品编号", 1)
    product = conn.execute(
        "SELECT id,sku,name,price,cost FROM products WHERE id=?", (product_id,)
    ).fetchone()
    if not product:
        raise ValueError("商品不存在")
    new_price = money(record.get("new_price"), "新售价")
    expected = record.get("expected_price")
    if expected is not None and abs(float(expected) - product["price"]) > 0.005:
        raise ValueError("商品 %s 的售价已变化，请重新载入后提交" % product["sku"])
    cost = float(product["cost"] or 0)
    floor_price = cost / (1 - minimum_margin) if cost else 0
    if new_price < floor_price:
        raise ValueError(
            "商品 %s 新售价低于最低毛利价 %.2f" % (product["sku"], floor_price)
        )
    return dict(product), new_price


def _write_price_change(conn, product, new_price, reason, actor, source, stamp):
    old_price = float(product["price"])
    conn.execute(
        "UPDATE products SET price=?,updated_at=? WHERE id=?",
        (new_price, stamp, product["id"]),
    )
    conn.execute(
        "UPDATE shop_products SET price=?,updated_at=? WHERE product_id=?",
        (new_price, stamp, product["id"]),
    )
    cursor = conn.execute(
        "INSERT INTO product_price_history(product_id,old_price,new_price,reason,source,actor,created_at) VALUES(?,?,?,?,?,?,?)",
        (product["id"], old_price, new_price, reason, source, actor, stamp),
    )
    conn.execute(
        "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
        (
            actor,
            "商品售价调整",
            "product",
            product["id"],
            "%.2f → %.2f；%s" % (old_price, new_price, reason),
            stamp,
        ),
    )
    return cursor.lastrowid


def change_product_price(
    product_id,
    new_price,
    reason,
    actor,
    minimum_margin=DEFAULT_MINIMUM_MARGIN,
    expected_price=None,
):
    minimum_margin = _price_inputs(minimum_margin)
    record = {
        "product_id": product_id,
        "new_price": new_price,
        "expected_price": expected_price,
    }
    reason = text(reason, "调价原因", 200)
    actor = text(actor, "操作人", 50)
    stamp = now()
    with connect(write=True) as conn:
        product, normalized_price = validate_price_change(conn, record, minimum_margin)
        if abs(normalized_price - product["price"]) <= 0.005:
            raise ValueError("新售价与当前售价相同")
        history_id = _write_price_change(
            conn, product, normalized_price, reason, actor, "manual", stamp
        )
    return {
        "history_id": history_id,
        "product_id": product_id,
        "sku": product["sku"],
        "old_price": product["price"],
        "new_price": normalized_price,
        "reason": reason,
        "updated_at": stamp,
    }


def preview_bulk_price_change(records, minimum_margin=DEFAULT_MINIMUM_MARGIN):
    minimum_margin = _price_inputs(minimum_margin)
    if not isinstance(records, list) or not records or len(records) > 100:
        raise ValueError("批量调价应包含 1 至 100 条商品记录")
    seen = set()
    preview = []
    errors = []
    with connect() as conn:
        for index, record in enumerate(records, start=1):
            try:
                product, new_price = validate_price_change(conn, record, minimum_margin)
                if product["id"] in seen:
                    raise ValueError("同一批次不能重复提交商品")
                seen.add(product["id"])
                preview.append(
                    {
                        "row": index,
                        "product_id": product["id"],
                        "sku": product["sku"],
                        "name": product["name"],
                        "old_price": product["price"],
                        "new_price": new_price,
                        "difference": round(new_price - product["price"], 2),
                    }
                )
            except ValueError as exc:
                errors.append({"row": index, "error": str(exc)})
    return {
        "accepted": len(preview),
        "rejected": len(errors),
        "items": preview,
        "errors": errors,
        "ready": bool(preview) and not errors,
    }


def bulk_change_prices(records, reason, actor, minimum_margin=DEFAULT_MINIMUM_MARGIN):
    preview = preview_bulk_price_change(records, minimum_margin)
    if not preview["ready"]:
        raise ValueError("批量调价校验未全部通过，请先修正错误行")
    reason = text(reason, "调价原因", 200)
    actor = text(actor, "操作人", 50)
    minimum_margin = _price_inputs(minimum_margin)
    stamp = now()
    changed = []
    with connect(write=True) as conn:
        for record in records:
            product, new_price = validate_price_change(conn, record, minimum_margin)
            if abs(new_price - product["price"]) <= 0.005:
                raise ValueError("商品 %s 新售价与当前售价相同" % product["sku"])
            history_id = _write_price_change(
                conn, product, new_price, reason, actor, "bulk", stamp
            )
            changed.append(
                {
                    "history_id": history_id,
                    "product_id": product["id"],
                    "sku": product["sku"],
                    "old_price": product["price"],
                    "new_price": new_price,
                }
            )
    return {"changed": len(changed), "items": changed, "reason": reason}


def price_change_history(product_id, limit=100):
    product_id = integer(product_id, "商品编号", 1)
    if not one("SELECT id FROM products WHERE id=?", (product_id,)):
        raise ValueError("商品不存在")
    limit = integer(limit, "查询条数", 1, 500)
    return rows(
        "SELECT * FROM product_price_history WHERE product_id=? ORDER BY id DESC LIMIT ?",
        (product_id, limit),
    )


def price_change_impact(product_id, proposed_price):
    product_id = integer(product_id, "商品编号", 1)
    proposed_price = money(proposed_price, "建议售价")
    product = one("SELECT * FROM products WHERE id=?", (product_id,))
    if not product:
        raise ValueError("商品不存在")
    sales = one(
        "SELECT COALESCE(SUM(ol.quantity),0) AS units,COALESCE(SUM(ol.quantity*ol.unit_price),0) AS revenue FROM order_lines ol JOIN orders o ON o.id=ol.order_id WHERE ol.product_id=? AND o.payment_status='已支付' AND date(o.placed_at)>=date('now','-30 day')",
        (product_id,),
    )
    units = sales["units"]
    current_revenue = round(float(sales["revenue"]), 2)
    estimated_revenue = round(units * proposed_price, 2)
    cost = float(product["cost"] or 0)
    estimated_profit = round(units * (proposed_price - cost), 2)
    margin = (proposed_price - cost) / proposed_price if proposed_price else 0
    delta = round(estimated_revenue - current_revenue, 2)
    return {
        "product_id": product_id,
        "sku": product["sku"],
        "name": product["name"],
        "observed_units_30_days": units,
        "observed_revenue_30_days": current_revenue,
        "proposed_price": proposed_price,
        "estimated_revenue_at_same_volume": estimated_revenue,
        "revenue_change": delta,
        "revenue_change_percent": (
            round(delta * 100 / current_revenue, 1) if current_revenue else None
        ),
        "estimated_gross_profit_at_same_volume": estimated_profit,
        "estimated_gross_margin": round(margin, 4),
        "warning": "销量按过去 30 日持平假设估算，不代表销量预测",
    }
