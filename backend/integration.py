from storage import connect, rows, one
from util import integer, money, now, text


ORDER_STATUS_MAP = {
    "WAIT_BUYER_PAY": "待付款",
    "待付款": "待付款",
    "UNPAID": "待付款",
    "WAIT_SELLER_SEND_GOODS": "待发货",
    "待发货": "待发货",
    "READY_TO_SHIP": "待发货",
    "WAIT_BUYER_CONFIRM_GOODS": "已发货",
    "已发货": "已发货",
    "SHIPPED": "已发货",
    "TRADE_FINISHED": "已完成",
    "已完成": "已完成",
    "FINISHED": "已完成",
    "REFUNDING": "退款处理中",
    "退款中": "退款处理中",
    "退款处理中": "退款处理中",
    "CLOSED": "已关闭",
    "已关闭": "已关闭",
}
PAYMENT_MAP = {
    "PAID": "已支付",
    "已支付": "已支付",
    "SUCCESS": "已支付",
    "UNPAID": "未支付",
    "未支付": "未支付",
    "WAIT_BUYER_PAY": "未支付",
}


def first_value(record, keys, fallback=None):
    for key in keys:
        value = record.get(key)
        if value is not None and value != "":
            return value
    return fallback


def normalize_order(platform, source):
    if not isinstance(source, dict):
        raise ValueError("订单记录必须为对象")
    order_no = text(
        first_value(source, ("order_no", "orderNo", "order_id", "orderId")),
        "平台订单编号",
        80,
    )
    buyer = text(
        first_value(
            source, ("buyer", "buyer_name", "buyerName", "customer"), "平台客户"
        ),
        "客户名称",
        80,
    )
    status_source = str(
        first_value(source, ("status", "order_status", "orderStatus"), "")
    )
    status = ORDER_STATUS_MAP.get(status_source)
    if not status:
        raise ValueError("未知订单状态：" + status_source)
    amount = money(
        first_value(source, ("amount", "payment", "total_fee", "totalAmount")),
        "订单金额",
    )
    payment_source = str(
        first_value(
            source,
            ("payment_status", "pay_status", "payStatus"),
            "已支付" if status != "待付款" else "未支付",
        )
    )
    payment_status = PAYMENT_MAP.get(payment_source)
    if not payment_status:
        raise ValueError("未知支付状态：" + payment_source)
    placed_at = text(
        first_value(source, ("placed_at", "created_at", "create_time", "createdAt")),
        "下单时间",
        30,
    )
    lines_source = first_value(source, ("lines", "items", "order_lines"), [])
    if not isinstance(lines_source, list) or not lines_source:
        raise ValueError("订单至少需要包含一条商品明细")
    lines = []
    for index, item in enumerate(lines_source, start=1):
        if not isinstance(item, dict):
            raise ValueError("第 %d 条订单明细格式错误" % index)
        sku = text(
            first_value(item, ("sku", "product_sku", "outer_sku")), "商品编码", 50
        )
        quantity = integer(
            first_value(item, ("quantity", "qty", "count")), "商品数量", 1
        )
        unit_price = money(
            first_value(item, ("unit_price", "price", "item_price")), "商品单价"
        )
        lines.append({"sku": sku, "quantity": quantity, "unit_price": unit_price})
    return {
        "platform": text(platform, "来源平台", 40),
        "order_no": order_no,
        "buyer": buyer,
        "amount": amount,
        "status": status,
        "payment_status": payment_status,
        "shipping_status": "已发货" if status in ("已发货", "已完成") else "未发货",
        "placed_at": placed_at,
        "lines": lines,
    }


def preview_orders(shop_id, platform, records):
    shop_id = integer(shop_id, "店铺编号", 1)
    shop = one("SELECT * FROM shops WHERE id=?", (shop_id,))
    if not shop:
        raise ValueError("店铺不存在")
    if not isinstance(records, list) or not records or len(records) > 1000:
        raise ValueError("订单数据必须为 1 至 1000 条的列表")
    seen = set()
    normalized = []
    errors = []
    for index, record in enumerate(records, start=1):
        try:
            item = normalize_order(platform, record)
            if item["order_no"] in seen:
                raise ValueError("本批次订单号重复")
            seen.add(item["order_no"])
            existing = one(
                "SELECT id FROM orders WHERE order_no=?", (item["order_no"],)
            )
            item["exists"] = bool(existing)
            item["shop_id"] = shop_id
            item["unmatched_skus"] = [
                line["sku"]
                for line in item["lines"]
                if not one("SELECT id FROM products WHERE sku=?", (line["sku"],))
            ]
            normalized.append(item)
        except ValueError as exc:
            errors.append({"row": index, "error": str(exc)})
    return {
        "shop": shop["name"],
        "platform": platform,
        "accepted": len(normalized),
        "rejected": len(errors),
        "duplicates": sum(1 for item in normalized if item["exists"]),
        "unmatched_skus": sum(len(item["unmatched_skus"]) for item in normalized),
        "errors": errors,
        "preview": normalized[:20],
    }


def import_orders(shop_id, platform, records, actor):
    preview = preview_orders(shop_id, platform, records)
    batch_stamp = now()
    accepted = []
    errors = list(preview["errors"])
    changed = 0
    for row_number, source in enumerate(records, start=1):
        try:
            item = normalize_order(platform, source)
            if one("SELECT id FROM orders WHERE order_no=?", (item["order_no"],)):
                continue
            missing = [
                line["sku"]
                for line in item["lines"]
                if not one("SELECT id FROM products WHERE sku=?", (line["sku"],))
            ]
            if missing:
                raise ValueError("找不到商品编码：" + ", ".join(missing))
            accepted.append((row_number, item))
        except ValueError as exc:
            if not any(entry["row"] == row_number for entry in errors):
                errors.append({"row": row_number, "error": str(exc)})
    with connect(write=True) as conn:
        for row_number, item in accepted:
            conn.execute("SAVEPOINT imported_order")
            try:
                cursor = conn.execute(
                    "INSERT INTO orders(order_no,shop_id,buyer,amount,status,payment_status,shipping_status,placed_at,updated_at,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        item["order_no"],
                        shop_id,
                        item["buyer"],
                        item["amount"],
                        item["status"],
                        item["payment_status"],
                        item["shipping_status"],
                        item["placed_at"],
                        batch_stamp,
                        "结构化导入：" + platform,
                    ),
                )
                order_id = cursor.lastrowid
                for line in item["lines"]:
                    product = conn.execute(
                        "SELECT id FROM products WHERE sku=?", (line["sku"],)
                    ).fetchone()
                    conn.execute(
                        "INSERT INTO order_lines(order_id,product_id,quantity,unit_price) VALUES(?,?,?,?)",
                        (order_id, product["id"], line["quantity"], line["unit_price"]),
                    )
                changed += 1
            except Exception as exc:
                conn.execute("ROLLBACK TO imported_order")
                errors.append({"row": row_number, "error": str(exc)})
            finally:
                conn.execute("RELEASE imported_order")
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (
                actor,
                "导入平台订单",
                "shop",
                shop_id,
                "%s 批次读取 %d 条，新增 %d 条，异常 %d 条"
                % (platform, len(records), changed, len(errors)),
                batch_stamp,
            ),
        )
        conn.execute(
            "INSERT INTO sync_runs(domain,shop_id,mode,status,fetched,changed,errors,started_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "orders",
                shop_id,
                "structured-import",
                "成功" if not errors else "部分成功",
                len(records),
                changed,
                str(errors[:50]),
                batch_stamp,
                now(),
            ),
        )
    return {
        "shop": preview["shop"],
        "read": len(records),
        "created": changed,
        "skipped_duplicates": preview["duplicates"],
        "errors": errors,
    }


def preview_reviews(shop_id, records):
    shop_id = integer(shop_id, "店铺编号", 1)
    if not one("SELECT id FROM shops WHERE id=?", (shop_id,)):
        raise ValueError("店铺不存在")
    if not isinstance(records, list) or not records or len(records) > 2000:
        raise ValueError("评论数据必须为 1 至 2000 条的列表")
    accepted = []
    errors = []
    for index, record in enumerate(records, start=1):
        try:
            if not isinstance(record, dict):
                raise ValueError("评论记录必须为对象")
            sku = text(first_value(record, ("sku", "product_sku")), "商品编码", 50)
            product = one("SELECT id FROM products WHERE sku=?", (sku,))
            if not product:
                raise ValueError("商品编码不存在：" + sku)
            content = text(
                first_value(record, ("content", "text", "comment")), "评论内容", 4000
            )
            rating = integer(
                first_value(record, ("rating", "score", "stars")), "评分", 1, 5
            )
            reviewer = text(
                first_value(record, ("reviewer", "buyer", "nickname"), "平台用户"),
                "评价人",
                80,
            )
            accepted.append(
                {
                    "product_id": product["id"],
                    "sku": sku,
                    "content": content,
                    "rating": rating,
                    "reviewer": reviewer,
                }
            )
        except ValueError as exc:
            errors.append({"row": index, "error": str(exc)})
    return {
        "accepted": len(accepted),
        "rejected": len(errors),
        "errors": errors,
        "preview": accepted[:20],
    }


def import_reviews(shop_id, records, actor):
    preview = preview_reviews(shop_id, records)
    stamp = now()
    count = 0
    errors = list(preview["errors"])
    accepted = []
    for row_number, record in enumerate(records, start=1):
        if any(item["row"] == row_number for item in errors):
            continue
        sku = first_value(record, ("sku", "product_sku"))
        product = one("SELECT id FROM products WHERE sku=?", (sku,))
        accepted.append(
            (
                row_number,
                product["id"],
                text(
                    first_value(record, ("reviewer", "buyer", "nickname"), "平台用户"),
                    "评价人",
                    80,
                ),
                integer(
                    first_value(record, ("rating", "score", "stars")), "评分", 1, 5
                ),
                text(
                    first_value(record, ("content", "text", "comment")),
                    "评论内容",
                    4000,
                ),
            )
        )
    with connect(write=True) as conn:
        for row_number, product_id, reviewer, rating, content in accepted:
            exists = conn.execute(
                "SELECT id FROM reviews WHERE shop_id=? AND product_id=? AND reviewer=? AND content=?",
                (shop_id, product_id, reviewer, content),
            ).fetchone()
            if exists:
                continue
            conn.execute(
                "INSERT INTO reviews(shop_id,product_id,reviewer,rating,content,sentiment,confidence,topics,created_at) VALUES(?,?,?,?,?,'待分析',0,'',?)",
                (shop_id, product_id, reviewer, rating, content, stamp),
            )
            count += 1
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (
                actor,
                "导入平台评论",
                "shop",
                shop_id,
                "读取 %d 条，新增 %d 条，异常 %d 条"
                % (len(records), count, len(errors)),
                stamp,
            ),
        )
        conn.execute(
            "INSERT INTO sync_runs(domain,shop_id,mode,status,fetched,changed,errors,started_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "reviews",
                shop_id,
                "structured-import",
                "成功" if not errors else "部分成功",
                len(records),
                count,
                str(errors[:50]),
                stamp,
                now(),
            ),
        )
    return {"read": len(records), "created": count, "errors": errors}


def import_inventory(shop_id, records, actor):
    shop_id = integer(shop_id, "店铺编号", 1)
    if not one("SELECT id FROM shops WHERE id=?", (shop_id,)):
        raise ValueError("店铺不存在")
    if not isinstance(records, list) or not records or len(records) > 2000:
        raise ValueError("库存数据必须为 1 至 2000 条的列表")
    accepted = []
    errors = []
    seen = set()
    for index, record in enumerate(records, start=1):
        try:
            if not isinstance(record, dict):
                raise ValueError("库存记录必须为对象")
            sku = text(first_value(record, ("sku", "product_sku")), "商品编码", 50)
            if sku in seen:
                raise ValueError("本批次商品编码重复")
            seen.add(sku)
            product = one("SELECT id FROM products WHERE sku=?", (sku,))
            if not product:
                raise ValueError("商品编码不存在：" + sku)
            available = integer(
                first_value(record, ("available", "stock", "quantity")), "可用库存", 0
            )
            accepted.append((index, sku, product["id"], available))
        except ValueError as exc:
            errors.append({"row": index, "error": str(exc)})
    stamp = now()
    changed = 0
    with connect(write=True) as conn:
        for row_number, sku, product_id, available in accepted:
            current = conn.execute(
                "SELECT id,available FROM inventory WHERE shop_id=? AND product_id=?",
                (shop_id, product_id),
            ).fetchone()
            if current:
                delta = available - current["available"]
                if delta == 0:
                    continue
                conn.execute(
                    "UPDATE inventory SET available=?,updated_at=? WHERE id=?",
                    (available, stamp, current["id"]),
                )
            else:
                delta = available
                conn.execute(
                    "INSERT INTO inventory(shop_id,product_id,available,locked,threshold,updated_at) VALUES(?,?,?,0,10,?)",
                    (shop_id, product_id, available, stamp),
                )
            conn.execute(
                "INSERT INTO inventory_logs(shop_id,product_id,delta,reason,reference,actor,created_at) VALUES(?,?,?,?,?,?,?)",
                (shop_id, product_id, delta, "结构化库存导入", sku, actor, stamp),
            )
            changed += 1
        conn.execute(
            "INSERT INTO sync_runs(domain,shop_id,mode,status,fetched,changed,errors,started_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "inventory",
                shop_id,
                "absolute-stock-import",
                "成功" if not errors else "部分成功",
                len(records),
                changed,
                str(errors[:50]),
                stamp,
                now(),
            ),
        )
    return {"read": len(records), "changed": changed, "errors": errors}
