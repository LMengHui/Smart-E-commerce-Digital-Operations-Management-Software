from storage import connect, rows, one
from util import integer, make_code, now, text


def order_ids(value):
    if not isinstance(value, list) or not value or len(value) > 100:
        raise ValueError("每个发货批次必须包含 1 至 100 个订单")
    result = [integer(item, "订单编号", 1) for item in value]
    if len(result) != len(set(result)):
        raise ValueError("发货批次内不能重复选择订单")
    return result


def load_orders(conn, selected_ids):
    marks = ",".join("?" for _ in selected_ids)
    return conn.execute(
        "SELECT * FROM orders WHERE id IN (" + marks + ") ORDER BY id",
        tuple(selected_ids),
    ).fetchall()


def load_quantities(conn, selected_ids):
    marks = ",".join("?" for _ in selected_ids)
    result = conn.execute(
        "SELECT ol.product_id,p.name,p.sku,SUM(ol.quantity) AS quantity FROM order_lines ol JOIN products p ON p.id=ol.product_id WHERE ol.order_id IN ("
        + marks
        + ") GROUP BY ol.product_id",
        tuple(selected_ids),
    ).fetchall()
    return {row["product_id"]: dict(row) for row in result}


def validate_batch_orders(conn, shop_id, selected_ids, excluded_batch=None):
    orders = load_orders(conn, selected_ids)
    if len(orders) != len(selected_ids):
        raise ValueError("所选订单中包含不存在的订单")
    for order in orders:
        if order["shop_id"] != shop_id:
            raise ValueError("同一发货批次不能混合不同店铺订单")
        if order["status"] != "待发货":
            raise ValueError("订单 %s 当前不是待发货状态" % order["order_no"])
        if order["payment_status"] != "已支付":
            raise ValueError("订单 %s 尚未完成支付" % order["order_no"])
        query = "SELECT b.batch_no FROM fulfillment_items i JOIN fulfillment_batches b ON b.id=i.batch_id WHERE i.order_id=? AND b.status<>'已取消'"
        params = [order["id"]]
        if excluded_batch is not None:
            query += " AND b.id<>?"
            params.append(excluded_batch)
        assigned = conn.execute(query, params).fetchone()
        if assigned:
            raise ValueError(
                "订单 %s 已加入发货批次 %s" % (order["order_no"], assigned["batch_no"])
            )
    quantities = load_quantities(conn, selected_ids)
    if not quantities:
        raise ValueError("所选订单没有商品明细")
    return orders, quantities


def validate_stock(conn, shop_id, quantities):
    shortages = []
    for product_id, product in quantities.items():
        inventory = conn.execute(
            "SELECT available FROM inventory WHERE shop_id=? AND product_id=?",
            (shop_id, product_id),
        ).fetchone()
        available = inventory["available"] if inventory else 0
        if available < product["quantity"]:
            shortages.append(
                {
                    "sku": product["sku"],
                    "name": product["name"],
                    "required": product["quantity"],
                    "available": available,
                    "short": product["quantity"] - available,
                }
            )
    if shortages:
        names = ", ".join(item["sku"] for item in shortages)
        raise ValueError("库存不足，无法创建发货批次：" + names)


def create_batch(shop_id, selected_ids, actor):
    shop_id = integer(shop_id, "店铺编号", 1)
    selected_ids = order_ids(selected_ids)
    actor = text(actor, "操作人", 50)
    stamp = now()
    with connect(write=True) as conn:
        if not conn.execute("SELECT id FROM shops WHERE id=?", (shop_id,)).fetchone():
            raise ValueError("店铺不存在")
        orders, quantities = validate_batch_orders(conn, shop_id, selected_ids)
        validate_stock(conn, shop_id, quantities)
        batch_no = make_code("FB")
        cursor = conn.execute(
            "INSERT INTO fulfillment_batches(batch_no,shop_id,status,carrier,tracking_no,created_by,created_at,shipped_at) VALUES(?,?,'待拣货','','',?,?, '')",
            (batch_no, shop_id, actor, stamp),
        )
        batch_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO fulfillment_items(batch_id,order_id) VALUES(?,?)",
            [(batch_id, order["id"]) for order in orders],
        )
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (
                actor,
                "创建发货批次",
                "fulfillment",
                batch_id,
                "%s 包含 %d 笔订单" % (batch_no, len(orders)),
                stamp,
            ),
        )
    return batch_detail(batch_id)


def batch_detail(batch_id):
    batch = one(
        "SELECT b.*,s.name AS shop_name FROM fulfillment_batches b JOIN shops s ON s.id=b.shop_id WHERE b.id=?",
        (batch_id,),
    )
    if not batch:
        raise ValueError("发货批次不存在")
    batch["orders"] = rows(
        "SELECT o.id,o.order_no,o.buyer,o.amount,o.status,o.placed_at FROM fulfillment_items i JOIN orders o ON o.id=i.order_id WHERE i.batch_id=? ORDER BY o.id",
        (batch_id,),
    )
    batch["lines"] = rows(
        "SELECT p.name AS product_name,p.sku,SUM(ol.quantity) AS quantity FROM fulfillment_items i JOIN order_lines ol ON ol.order_id=i.order_id JOIN products p ON p.id=ol.product_id WHERE i.batch_id=? GROUP BY p.id ORDER BY p.name",
        (batch_id,),
    )
    batch["order_count"] = len(batch["orders"])
    return batch


def list_batches(query):
    clauses = []
    args = []
    if query.get("shop_id"):
        clauses.append("b.shop_id=?")
        args.append(integer(query["shop_id"], "店铺编号", 1))
    if query.get("status"):
        clauses.append("b.status=?")
        args.append(text(query["status"], "批次状态", 20))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return rows(
        "SELECT b.*,s.name AS shop_name,COUNT(i.id) AS order_count FROM fulfillment_batches b JOIN shops s ON s.id=b.shop_id LEFT JOIN fulfillment_items i ON i.batch_id=b.id"
        + where
        + " GROUP BY b.id ORDER BY b.id DESC",
        args,
    )


def ship_batch(batch_id, carrier, tracking_no, actor):
    carrier = text(carrier, "物流公司", 60)
    tracking_no = text(tracking_no, "物流单号", 80)
    actor = text(actor, "操作人", 50)
    stamp = now()
    with connect(write=True) as conn:
        batch = conn.execute(
            "SELECT * FROM fulfillment_batches WHERE id=?", (batch_id,)
        ).fetchone()
        if not batch:
            raise ValueError("发货批次不存在")
        if batch["status"] != "待拣货":
            raise ValueError("只有待拣货批次可以确认发货")
        selected_ids = [
            row["order_id"]
            for row in conn.execute(
                "SELECT order_id FROM fulfillment_items WHERE batch_id=?",
                (batch_id,),
            ).fetchall()
        ]
        if not selected_ids:
            raise ValueError("发货批次没有订单")
        _, quantities = validate_batch_orders(
            conn, batch["shop_id"], selected_ids, batch_id
        )
        validate_stock(conn, batch["shop_id"], quantities)
        for product_id, product in quantities.items():
            cursor = conn.execute(
                "UPDATE inventory SET available=available-?,updated_at=? WHERE shop_id=? AND product_id=? AND available>=?",
                (
                    product["quantity"],
                    stamp,
                    batch["shop_id"],
                    product_id,
                    product["quantity"],
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("库存发生变化，请重新检查拣货数量")
            conn.execute(
                "INSERT INTO inventory_logs(shop_id,product_id,delta,reason,reference,actor,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    batch["shop_id"],
                    product_id,
                    -product["quantity"],
                    "订单发货扣减",
                    batch["batch_no"],
                    actor,
                    stamp,
                ),
            )
        marks = ",".join("?" for _ in selected_ids)
        conn.execute(
            "UPDATE orders SET status='已发货',shipping_status='已发货',updated_at=?,note=? WHERE id IN ("
            + marks
            + ")",
            (stamp, carrier + " " + tracking_no, *selected_ids),
        )
        conn.execute(
            "UPDATE fulfillment_batches SET status='已发货',carrier=?,tracking_no=?,shipped_at=? WHERE id=?",
            (carrier, tracking_no, stamp, batch_id),
        )
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (
                actor,
                "确认批次发货",
                "fulfillment",
                batch_id,
                carrier + " " + tracking_no,
                stamp,
            ),
        )
    return batch_detail(batch_id)


def cancel_batch(batch_id, actor, reason):
    actor = text(actor, "操作人", 50)
    reason = text(reason, "取消原因", 200)
    with connect(write=True) as conn:
        batch = conn.execute(
            "SELECT * FROM fulfillment_batches WHERE id=?", (batch_id,)
        ).fetchone()
        if not batch:
            raise ValueError("发货批次不存在")
        if batch["status"] != "待拣货":
            raise ValueError("只有待拣货批次可以取消")
        stamp = now()
        conn.execute(
            "UPDATE fulfillment_batches SET status='已取消' WHERE id=?", (batch_id,)
        )
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (actor, "取消发货批次", "fulfillment", batch_id, reason, stamp),
        )
    return batch_detail(batch_id)


def shipping_summary(shop_id=None):
    status_rows = rows(
        "SELECT b.status,COUNT(DISTINCT b.id) AS batches,COUNT(i.id) AS orders FROM fulfillment_batches b LEFT JOIN fulfillment_items i ON i.batch_id=b.id"
        + (" WHERE b.shop_id=?" if shop_id else "")
        + " GROUP BY b.status ORDER BY b.status",
        [integer(shop_id, "店铺编号", 1)] if shop_id else [],
    )
    ready_query = "SELECT o.id,o.order_no,o.shop_id,o.amount,o.placed_at,s.name AS shop_name FROM orders o JOIN shops s ON s.id=o.shop_id WHERE o.status='待发货' AND o.payment_status='已支付' AND NOT EXISTS (SELECT 1 FROM fulfillment_items fi JOIN fulfillment_batches fb ON fb.id=fi.batch_id WHERE fi.order_id=o.id AND fb.status<>'已取消')"
    ready_args = []
    if shop_id:
        ready_query += " AND o.shop_id=?"
        ready_args.append(integer(shop_id, "店铺编号", 1))
    ready_orders = rows(ready_query + " ORDER BY o.placed_at,o.id", ready_args)
    return {
        "status_counts": status_rows,
        "ready_orders": ready_orders,
        "ready_count": len(ready_orders),
        "generated_at": now(),
    }
