from storage import connect, rows, one, execute, scalar
from util import now, money, integer, text, enum, clean_search, page_args


def list_shops(query):
    search = clean_search(query.get("q", ""))
    sql = "SELECT * FROM shops"
    args = []
    if search:
        sql += " WHERE name LIKE ? OR platform LIKE ? OR code LIKE ?"
        args.extend(["%" + search + "%"] * 3)
    sql += " ORDER BY id"
    return rows(sql, args)


def create_shop(data):
    name = text(data.get("name"), "店铺名称", 80)
    platform = text(data.get("platform"), "平台", 40)
    code = text(data.get("code"), "店铺编码", 40)
    manager = text(data.get("manager"), "负责人", 40, False)
    status = enum(data.get("status", "待授权"), ["正常", "待授权", "停用"], "店铺状态")
    try:
        shop_id, _ = execute(
            "INSERT INTO shops(name,platform,code,status,manager,created_at) VALUES(?,?,?,?,?,?)",
            (name, platform, code, status, manager, now()),
        )
    except Exception as exc:
        if "UNIQUE" in str(exc):
            raise ValueError("店铺编码已存在")
        raise
    return one("SELECT * FROM shops WHERE id=?", (shop_id,))


def update_shop(shop_id, data):
    current = one("SELECT * FROM shops WHERE id=?", (shop_id,))
    if not current:
        raise ValueError("店铺不存在")
    fields = {
        key: data[key]
        for key in ("name", "platform", "manager", "status")
        if key in data
    }
    if "name" in fields:
        fields["name"] = text(fields["name"], "店铺名称", 80)
    if "platform" in fields:
        fields["platform"] = text(fields["platform"], "平台", 40)
    if "manager" in fields:
        fields["manager"] = text(fields["manager"], "负责人", 40, False)
    if "status" in fields:
        fields["status"] = enum(
            fields["status"], ["正常", "待授权", "停用"], "店铺状态"
        )
    if fields:
        clause = ",".join(key + "=?" for key in fields)
        execute(
            "UPDATE shops SET " + clause + " WHERE id=?",
            tuple(fields.values()) + (shop_id,),
        )
    return one("SELECT * FROM shops WHERE id=?", (shop_id,))


def list_products(query):
    page, size, offset = page_args(query)
    search = clean_search(query.get("q", ""))
    category = clean_search(query.get("category", ""))
    status = query.get("status", "")
    conditions = []
    params = []
    if search:
        conditions.append("(p.sku LIKE ? OR p.name LIKE ? OR p.brand LIKE ?)")
        params.extend(["%" + search + "%"] * 3)
    if category:
        conditions.append("p.category=?")
        params.append(category)
    if status:
        conditions.append("p.status=?")
        params.append(status)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    total = scalar("SELECT COUNT(*) FROM products p" + where, params)
    items = rows(
        "SELECT p.*,COUNT(DISTINCT sp.shop_id) AS shop_count,COALESCE(SUM(i.available),0) AS stock FROM products p LEFT JOIN shop_products sp ON sp.product_id=p.id LEFT JOIN inventory i ON i.product_id=p.id"
        + where
        + " GROUP BY p.id ORDER BY p.updated_at DESC LIMIT ? OFFSET ?",
        params + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def create_product(data):
    sku = text(data.get("sku"), "商品编码", 50)
    name = text(data.get("name"), "商品名称", 120)
    category = text(data.get("category"), "商品分类", 60)
    brand = text(data.get("brand", ""), "品牌", 60, False)
    price = money(data.get("price"), "售价")
    cost = money(data.get("cost", 0), "成本")
    status = enum(data.get("status", "草稿"), ["草稿", "在售", "下架"], "商品状态")
    description = text(data.get("description", ""), "商品描述", 1000, False)
    stamp = now()
    try:
        product_id, _ = execute(
            "INSERT INTO products(sku,name,category,brand,price,cost,status,description,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                sku,
                name,
                category,
                brand,
                price,
                cost,
                status,
                description,
                stamp,
                stamp,
            ),
        )
    except Exception as exc:
        if "UNIQUE" in str(exc):
            raise ValueError("商品编码已存在")
        raise
    return one("SELECT * FROM products WHERE id=?", (product_id,))


def update_product(product_id, data):
    current = one("SELECT * FROM products WHERE id=?", (product_id,))
    if not current:
        raise ValueError("商品不存在")
    rules = {
        "name": lambda v: text(v, "商品名称", 120),
        "category": lambda v: text(v, "商品分类", 60),
        "brand": lambda v: text(v, "品牌", 60, False),
        "price": lambda v: money(v, "售价"),
        "cost": lambda v: money(v, "成本"),
        "status": lambda v: enum(v, ["草稿", "在售", "下架"], "商品状态"),
        "description": lambda v: text(v, "商品描述", 1000, False),
    }
    values = {key: rules[key](data[key]) for key in rules if key in data}
    if values:
        values["updated_at"] = now()
        execute(
            "UPDATE products SET "
            + ",".join(key + "=?" for key in values)
            + " WHERE id=?",
            tuple(values.values()) + (product_id,),
        )
    return one("SELECT * FROM products WHERE id=?", (product_id,))


def publish_product(product_id, shop_ids):
    product = one("SELECT * FROM products WHERE id=?", (product_id,))
    if not product:
        raise ValueError("商品不存在")
    if product["status"] == "下架":
        raise ValueError("下架商品不能上架")
    if not isinstance(shop_ids, list) or not shop_ids:
        raise ValueError("请选择至少一个店铺")
    results = []
    for raw_id in shop_ids:
        shop_id = integer(raw_id, "店铺编号", 1)
        shop = one("SELECT * FROM shops WHERE id=?", (shop_id,))
        if not shop or shop["status"] != "正常":
            results.append(
                {"shop_id": shop_id, "success": False, "reason": "店铺不存在或未授权"}
            )
            continue
        stamp = now()
        row = one(
            "SELECT id FROM shop_products WHERE shop_id=? AND product_id=?",
            (shop_id, product_id),
        )
        if row:
            execute(
                "UPDATE shop_products SET listing_status='已上架',price=?,updated_at=? WHERE id=?",
                (product["price"], stamp, row["id"]),
            )
        else:
            execute(
                "INSERT INTO shop_products(shop_id,product_id,platform_sku,listing_status,price,updated_at) VALUES(?,?,?,'已上架',?,?)",
                (
                    shop_id,
                    product_id,
                    product["sku"] + "-" + shop["code"],
                    product["price"],
                    stamp,
                ),
            )
        results.append(
            {"shop_id": shop_id, "success": True, "reason": "本地上架记录已更新"}
        )
    return results


def product_detail(product_id):
    product = one("SELECT * FROM products WHERE id=?", (product_id,))
    if not product:
        raise ValueError("商品不存在")
    product["shops"] = rows(
        "SELECT s.id,s.name,s.platform,sp.platform_sku,sp.listing_status,sp.price,COALESCE(i.available,0) AS available,COALESCE(i.threshold,0) AS threshold FROM shop_products sp JOIN shops s ON s.id=sp.shop_id LEFT JOIN inventory i ON i.shop_id=sp.shop_id AND i.product_id=sp.product_id WHERE sp.product_id=? ORDER BY s.id",
        (product_id,),
    )
    product["recent_orders"] = rows(
        "SELECT o.order_no,o.status,o.placed_at,ol.quantity FROM order_lines ol JOIN orders o ON o.id=ol.order_id WHERE ol.product_id=? ORDER BY o.placed_at DESC LIMIT 10",
        (product_id,),
    )
    product["review_summary"] = one(
        "SELECT COUNT(*) AS total,AVG(rating) AS average_rating FROM reviews WHERE product_id=?",
        (product_id,),
    )
    return product


def categories():
    return rows(
        'SELECT category,COUNT(*) AS product_count,SUM(CASE WHEN status="在售" THEN 1 ELSE 0 END) AS active_count FROM products GROUP BY category ORDER BY product_count DESC'
    )


def bulk_status(product_ids, status):
    status = enum(status, ["草稿", "在售", "下架"], "商品状态")
    if not isinstance(product_ids, list) or len(product_ids) > 200:
        raise ValueError("批量商品数量应在 1 至 200 之间")
    ids = [integer(item, "商品编号", 1) for item in product_ids]
    with connect(write=True) as conn:
        marks = ",".join("?" for _ in ids)
        cursor = conn.execute(
            "UPDATE products SET status=?,updated_at=? WHERE id IN (" + marks + ")",
            (status, now(), *ids),
        )
        return {"updated": cursor.rowcount, "status": status}


def inventory_list(query):
    page, size, offset = page_args(query)
    search = clean_search(query.get("q", ""))
    shop_id = query.get("shop_id")
    clauses = []
    args = []
    if search:
        clauses.append("(p.name LIKE ? OR p.sku LIKE ? OR s.name LIKE ?)")
        args.extend(["%" + search + "%"] * 3)
    if shop_id:
        clauses.append("i.shop_id=?")
        args.append(integer(shop_id, "店铺编号", 1))
    if query.get("low") == "1":
        clauses.append("i.available<=i.threshold")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar(
        "SELECT COUNT(*) FROM inventory i JOIN products p ON p.id=i.product_id JOIN shops s ON s.id=i.shop_id"
        + where,
        args,
    )
    items = rows(
        "SELECT i.*,p.name AS product_name,p.sku,p.category,s.name AS shop_name FROM inventory i JOIN products p ON p.id=i.product_id JOIN shops s ON s.id=i.shop_id"
        + where
        + " ORDER BY CASE WHEN i.available<=i.threshold THEN 0 ELSE 1 END,i.available LIMIT ? OFFSET ?",
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def adjust_inventory(data, actor):
    shop_id = integer(data.get("shop_id"), "店铺编号", 1)
    product_id = integer(data.get("product_id"), "商品编号", 1)
    delta = integer(data.get("delta"), "变更数量", -1000000, 1000000)
    reason = text(data.get("reason"), "变更原因", 100)
    reference = text(data.get("reference", ""), "关联单号", 80, False)
    if delta == 0:
        raise ValueError("库存变更数量不能为零")
    with connect(write=True) as conn:
        row = conn.execute(
            "SELECT * FROM inventory WHERE shop_id=? AND product_id=?",
            (shop_id, product_id),
        ).fetchone()
        if not row:
            raise ValueError("未找到该店铺的商品库存")
        new_value = row["available"] + delta
        if new_value < 0:
            raise ValueError("可用库存不足，不能扣减")
        stamp = now()
        conn.execute(
            "UPDATE inventory SET available=?,updated_at=? WHERE id=?",
            (new_value, stamp, row["id"]),
        )
        conn.execute(
            "INSERT INTO inventory_logs(shop_id,product_id,delta,reason,reference,actor,created_at) VALUES(?,?,?,?,?,?,?)",
            (shop_id, product_id, delta, reason, reference, actor, stamp),
        )
        return {"before": row["available"], "after": new_value, "delta": delta}


def inventory_history(query):
    page, size, offset = page_args(query)
    clauses = []
    args = []
    for key, column in [("shop_id", "l.shop_id"), ("product_id", "l.product_id")]:
        if query.get(key):
            clauses.append(column + "=?")
            args.append(integer(query[key], key, 1))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar("SELECT COUNT(*) FROM inventory_logs l" + where, args)
    items = rows(
        "SELECT l.*,s.name AS shop_name,p.name AS product_name,p.sku FROM inventory_logs l JOIN shops s ON s.id=l.shop_id JOIN products p ON p.id=l.product_id"
        + where
        + " ORDER BY l.id DESC LIMIT ? OFFSET ?",
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}
