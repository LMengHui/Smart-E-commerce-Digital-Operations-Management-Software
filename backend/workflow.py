import csv
import io
from storage import connect, one, rows, execute, scalar
from util import csv_cell, integer, now, text
from operations import create_task_from_alert


PRODUCT_EXPORT_FIELDS = [
    ("sku", "商品编码"),
    ("name", "商品名称"),
    ("category", "商品分类"),
    ("brand", "品牌"),
    ("price", "售价"),
    ("cost", "成本"),
    ("status", "商品状态"),
    ("description", "商品描述"),
]
ORDER_EXPORT_FIELDS = [
    ("order_no", "订单编号"),
    ("shop_name", "店铺名称"),
    ("buyer", "客户名称"),
    ("amount", "订单金额"),
    ("status", "订单状态"),
    ("payment_status", "支付状态"),
    ("shipping_status", "发货状态"),
    ("placed_at", "下单时间"),
]
INVENTORY_EXPORT_FIELDS = [
    ("shop_name", "店铺名称"),
    ("sku", "商品编码"),
    ("product_name", "商品名称"),
    ("available", "可用库存"),
    ("locked", "锁定库存"),
    ("threshold", "安全库存"),
    ("updated_at", "更新时间"),
]
TICKET_EXPORT_FIELDS = [
    ("ticket_no", "工单编号"),
    ("shop_name", "店铺名称"),
    ("type", "工单类型"),
    ("priority", "优先级"),
    ("status", "工单状态"),
    ("title", "工单标题"),
    ("assignee", "处理人员"),
    ("created_at", "创建时间"),
]


def export_rows(domain, shop_id=None):
    shop_id = integer(shop_id, "店铺编号", 1) if shop_id else None
    if domain == "products":
        data = rows("SELECT * FROM products ORDER BY id")
        fields = PRODUCT_EXPORT_FIELDS
    elif domain == "orders":
        query = "SELECT o.*,s.name AS shop_name FROM orders o JOIN shops s ON s.id=o.shop_id"
        args = ()
        if shop_id:
            query += " WHERE o.shop_id=?"
            args = (shop_id,)
        data = rows(query + " ORDER BY o.placed_at DESC", args)
        fields = ORDER_EXPORT_FIELDS
    elif domain == "inventory":
        query = "SELECT i.*,s.name AS shop_name,p.sku,p.name AS product_name FROM inventory i JOIN shops s ON s.id=i.shop_id JOIN products p ON p.id=i.product_id"
        args = ()
        if shop_id:
            query += " WHERE i.shop_id=?"
            args = (shop_id,)
        data = rows(query + " ORDER BY s.id,p.id", args)
        fields = INVENTORY_EXPORT_FIELDS
    elif domain == "tickets":
        query = "SELECT t.*,s.name AS shop_name FROM tickets t JOIN shops s ON s.id=t.shop_id"
        args = ()
        if shop_id:
            query += " WHERE t.shop_id=?"
            args = (shop_id,)
        data = rows(query + " ORDER BY t.created_at DESC", args)
        fields = TICKET_EXPORT_FIELDS
    else:
        raise ValueError("不支持导出的数据类型")
    return fields, data


def export_csv(domain, shop_id=None):
    fields, data = export_rows(domain, shop_id)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([label for _, label in fields])
    for item in data:
        writer.writerow([safe_export_value(item.get(key)) for key, _ in fields])
    return "\ufeff" + buffer.getvalue(), len(data)


def safe_export_value(value):
    if value is None:
        return ""
    text_value = str(value)
    if text_value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text_value
    return text_value


def import_products_csv(content, actor, maximum=1000):
    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = content.decode("gb18030")
    content = str(content)
    if len(content.encode("utf-8")) > 2_000_000:
        raise ValueError("导入文件不能超过 2 MB")
    stream = io.StringIO(content, newline="")
    reader = csv.DictReader(stream)
    aliases = {
        "商品编码": "sku",
        "SKU": "sku",
        "商品名称": "name",
        "名称": "name",
        "商品分类": "category",
        "分类": "category",
        "品牌": "brand",
        "售价": "price",
        "价格": "price",
        "成本": "cost",
        "商品状态": "status",
        "状态": "status",
        "商品描述": "description",
        "描述": "description",
    }
    if not reader.fieldnames:
        raise ValueError("CSV 文件缺少表头")
    normalized = {
        header: aliases.get(header.strip(), header.strip())
        for header in reader.fieldnames
        if header
    }
    required = {"sku", "name", "category", "price"}
    if not required.issubset(set(normalized.values())):
        raise ValueError("表头至少需要包含商品编码、商品名称、商品分类和售价")
    imported = []
    rejected = []
    for line_number, source in enumerate(reader, start=2):
        if line_number > maximum + 1:
            rejected.append(
                {"row": line_number, "error": "单次最多导入 %d 行" % maximum}
            )
            break
        data = {
            normalized[key]: value for key, value in source.items() if key in normalized
        }
        try:
            item = validate_import_product(data)
            imported.append((line_number, item))
        except ValueError as exc:
            rejected.append(
                {"row": line_number, "sku": data.get("sku", ""), "error": str(exc)}
            )
    stamp = now()
    with connect(write=True) as conn:
        for line_number, item in imported:
            exists = conn.execute(
                "SELECT id FROM products WHERE sku=?", (item["sku"],)
            ).fetchone()
            if exists:
                conn.execute(
                    "UPDATE products SET name=?,category=?,brand=?,price=?,cost=?,status=?,description=?,updated_at=? WHERE id=?",
                    (
                        item["name"],
                        item["category"],
                        item["brand"],
                        item["price"],
                        item["cost"],
                        item["status"],
                        item["description"],
                        stamp,
                        exists["id"],
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO products(sku,name,category,brand,price,cost,status,description,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        item["sku"],
                        item["name"],
                        item["category"],
                        item["brand"],
                        item["price"],
                        item["cost"],
                        item["status"],
                        item["description"],
                        stamp,
                        stamp,
                    ),
                )
        if imported:
            conn.execute(
                "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
                (
                    actor,
                    "批量导入商品",
                    "product",
                    None,
                    "读取 %d 行，通过 %d 行，拒绝 %d 行"
                    % (len(imported) + len(rejected), len(imported), len(rejected)),
                    stamp,
                ),
            )
    return {
        "accepted": len(imported),
        "rejected": len(rejected),
        "errors": rejected,
        "message": "导入校验完成，未通过的行未写入数据库",
    }


def validate_import_product(data):
    from util import enum, money

    sku = text(data.get("sku"), "商品编码", 50)
    name = text(data.get("name"), "商品名称", 120)
    category = text(data.get("category"), "商品分类", 60)
    brand = text(data.get("brand", ""), "品牌", 60, False)
    price = money(data.get("price"), "售价")
    cost = money(data.get("cost", 0), "成本")
    status = enum(data.get("status") or "草稿", ["草稿", "在售", "下架"], "商品状态")
    description = text(data.get("description", ""), "商品描述", 1000, False)
    return {
        "sku": sku,
        "name": name,
        "category": category,
        "brand": brand,
        "price": price,
        "cost": cost,
        "status": status,
        "description": description,
    }


def build_alert_tasks(actor="运营组"):
    created = []
    low_stock = rows(
        "SELECT i.id,i.shop_id,i.product_id,i.available,i.threshold,p.name AS product_name,s.name AS shop_name FROM inventory i JOIN products p ON p.id=i.product_id JOIN shops s ON s.id=i.shop_id WHERE i.available<=i.threshold ORDER BY i.available"
    )
    for item in low_stock:
        created.append(
            create_task_from_alert(
                "处理库存预警：" + item["product_name"],
                "库存",
                item["shop_id"],
                "inventory",
                item["id"],
                "高" if item["available"] == 0 else "普通",
                "%s 可用库存为 %d，安全库存为 %d"
                % (item["shop_name"], item["available"], item["threshold"]),
                actor,
            )
        )
    urgent_tickets = rows(
        "SELECT id,shop_id,ticket_no,title,assignee FROM tickets WHERE priority='紧急' AND status IN ('待分派','处理中') ORDER BY created_at"
    )
    for item in urgent_tickets:
        created.append(
            create_task_from_alert(
                "跟进紧急售后工单：" + item["ticket_no"],
                "售后",
                item["shop_id"],
                "ticket",
                item["id"],
                "紧急",
                item["title"],
                item["assignee"] or actor,
            )
        )
    negative_reviews = rows(
        "SELECT r.id,r.shop_id,r.product_id,p.name AS product_name,r.content FROM reviews r JOIN products p ON p.id=r.product_id WHERE r.sentiment='负向' AND r.reviewed=0 ORDER BY r.id DESC LIMIT 100"
    )
    for item in negative_reviews:
        created.append(
            create_task_from_alert(
                "复核负向评论：" + item["product_name"],
                "评论",
                item["shop_id"],
                "review",
                item["id"],
                "高",
                item["content"],
                actor,
            )
        )
    return {
        "examined": len(low_stock) + len(urgent_tickets) + len(negative_reviews),
        "active_tasks": sum(
            1 for item in created if item["status"] in ("待处理", "进行中")
        ),
        "tasks": created,
    }


def inventory_reconciliation(shop_id=None):
    args = []
    query = "SELECT i.id,i.shop_id,i.product_id,i.available,i.locked,i.threshold,i.updated_at,s.name AS shop_name,p.name AS product_name,p.sku,COALESCE(SUM(CASE WHEN l.delta>0 THEN l.delta ELSE 0 END),0) AS received,COALESCE(SUM(CASE WHEN l.delta<0 THEN -l.delta ELSE 0 END),0) AS deducted FROM inventory i JOIN shops s ON s.id=i.shop_id JOIN products p ON p.id=i.product_id LEFT JOIN inventory_logs l ON l.shop_id=i.shop_id AND l.product_id=i.product_id"
    if shop_id:
        query += " WHERE i.shop_id=?"
        args.append(integer(shop_id, "店铺编号", 1))
    query += " GROUP BY i.id ORDER BY s.id,p.id"
    records = rows(query, args)
    for item in records:
        item["net_movement"] = item["received"] - item["deducted"]
        item["trace_balance"] = item["net_movement"]
        item["balance_gap"] = item["available"] - item["trace_balance"]
        item["reconciled"] = item["balance_gap"] == 0
    return {
        "records": records,
        "total": len(records),
        "balanced": sum(1 for item in records if item["reconciled"]),
        "unbalanced": sum(1 for item in records if not item["reconciled"]),
        "generated_at": now(),
    }
