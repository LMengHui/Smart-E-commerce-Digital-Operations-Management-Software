from storage import connect, rows, one, execute, scalar
from util import now, text, money, integer, enum, page_args, clean_search, make_code

ORDER_STATES = ["待付款", "待发货", "已发货", "已完成", "退款处理中", "已关闭"]
TICKET_STATES = ["待分派", "处理中", "待客户反馈", "已解决", "已关闭"]
PRIORITIES = ["普通", "高", "紧急"]


def list_orders(query):
    page, size, offset = page_args(query)
    clauses = []
    args = []
    if query.get("q"):
        value = "%" + clean_search(query["q"]) + "%"
        clauses.append("(o.order_no LIKE ? OR o.buyer LIKE ? OR s.name LIKE ?)")
        args.extend((value, value, value))
    if query.get("status"):
        clauses.append("o.status=?")
        args.append(enum(query["status"], ORDER_STATES, "订单状态"))
    if query.get("shop_id"):
        clauses.append("o.shop_id=?")
        args.append(integer(query["shop_id"], "店铺编号", 1))
    if query.get("date"):
        clauses.append("substr(o.placed_at,1,10)=?")
        args.append(text(query["date"], "订单日期", 10))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar(
        "SELECT COUNT(*) FROM orders o JOIN shops s ON s.id=o.shop_id" + where, args
    )
    items = rows(
        'SELECT o.*,s.name AS shop_name,(SELECT COUNT(*) FROM order_lines l WHERE l.order_id=o.id) AS line_count,(SELECT GROUP_CONCAT(p.name,", ") FROM order_lines l JOIN products p ON p.id=l.product_id WHERE l.order_id=o.id) AS product_names FROM orders o JOIN shops s ON s.id=o.shop_id'
        + where
        + " ORDER BY o.placed_at DESC LIMIT ? OFFSET ?",
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def order_detail(order_id):
    order = one(
        "SELECT o.*,s.name AS shop_name FROM orders o JOIN shops s ON s.id=o.shop_id WHERE o.id=?",
        (order_id,),
    )
    if not order:
        raise ValueError("订单不存在")
    order["lines"] = rows(
        "SELECT l.*,p.name AS product_name,p.sku FROM order_lines l JOIN products p ON p.id=l.product_id WHERE l.order_id=?",
        (order_id,),
    )
    order["tickets"] = rows(
        "SELECT * FROM tickets WHERE order_id=? ORDER BY created_at DESC", (order_id,)
    )
    order["messages"] = rows(
        "SELECT * FROM messages WHERE order_id=? ORDER BY created_at DESC", (order_id,)
    )
    return order


def transition_order(order_id, next_status, actor, note=""):
    next_status = enum(next_status, ORDER_STATES, "订单状态")
    with connect(write=True) as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            raise ValueError("订单不存在")
        allowed = {
            "待付款": ["待发货", "退款处理中", "已关闭"],
            "待发货": ["已发货", "退款处理中", "已关闭"],
            "已发货": ["已完成", "退款处理中"],
            "退款处理中": ["已关闭", "已完成"],
            "已完成": [],
            "已关闭": [],
        }
        if next_status not in allowed[order["status"]]:
            raise ValueError(
                "订单不能从“%s”流转到“%s”" % (order["status"], next_status)
            )
        stamp = now()
        if next_status == "已发货":
            lines = conn.execute(
                "SELECT product_id,SUM(quantity) AS quantity FROM order_lines WHERE order_id=? GROUP BY product_id",
                (order_id,),
            ).fetchall()
            for line in lines:
                updated = conn.execute(
                    "UPDATE inventory SET available=available-?,updated_at=? WHERE shop_id=? AND product_id=? AND available>=?",
                    (
                        line["quantity"],
                        stamp,
                        order["shop_id"],
                        line["product_id"],
                        line["quantity"],
                    ),
                )
                if updated.rowcount != 1:
                    raise ValueError("订单商品库存不足，无法标记发货")
                conn.execute(
                    "INSERT INTO inventory_logs(shop_id,product_id,delta,reason,reference,actor,created_at) VALUES(?,?,?,?,?,?,?)",
                    (
                        order["shop_id"],
                        line["product_id"],
                        -line["quantity"],
                        "订单发货扣减",
                        order["order_no"],
                        actor,
                        stamp,
                    ),
                )
        shipping = (
            "已发货"
            if next_status in ("已发货", "已完成")
            else order["shipping_status"]
        )
        conn.execute(
            "UPDATE orders SET status=?,shipping_status=?,updated_at=?,note=? WHERE id=?",
            (next_status, shipping, stamp, text(note, "备注", 300, False), order_id),
        )
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (
                actor,
                "订单状态变更",
                "order",
                order_id,
                order["status"] + " → " + next_status + " " + note,
                stamp,
            ),
        )
        return dict(
            conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        )


def create_ticket(data, actor):
    order_id = (
        integer(data.get("order_id"), "订单编号", 1) if data.get("order_id") else None
    )
    order = (
        one("SELECT shop_id,buyer FROM orders WHERE id=?", (order_id,))
        if order_id
        else None
    )
    shop_id = integer(
        data.get("shop_id", order["shop_id"] if order else 0), "店铺编号", 1
    )
    if not one("SELECT id FROM shops WHERE id=?", (shop_id,)):
        raise ValueError("店铺不存在")
    ticket_type = text(data.get("type"), "工单类型", 40)
    priority = enum(data.get("priority", "普通"), PRIORITIES, "优先级")
    title = text(data.get("title"), "工单标题", 120)
    detail = text(data.get("detail", ""), "问题描述", 2000, False)
    stamp = now()
    ticket_no = make_code("TK")
    ticket_id, _ = execute(
        "INSERT INTO tickets(ticket_no,order_id,shop_id,type,priority,status,title,detail,assignee,source,due_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            ticket_no,
            order_id,
            shop_id,
            ticket_type,
            priority,
            "待分派",
            title,
            detail,
            "",
            "手动创建",
            data.get("due_at", ""),
            stamp,
            stamp,
        ),
    )
    execute(
        "INSERT INTO ticket_events(ticket_id,event,actor,detail,created_at) VALUES(?,?,?,?,?)",
        (ticket_id, "创建", actor, detail, stamp),
    )
    return one("SELECT * FROM tickets WHERE id=?", (ticket_id,))


def list_tickets(query):
    page, size, offset = page_args(query)
    clauses = []
    args = []
    if query.get("q"):
        value = "%" + clean_search(query["q"]) + "%"
        clauses.append(
            "(t.ticket_no LIKE ? OR t.title LIKE ? OR t.detail LIKE ? OR t.assignee LIKE ?)"
        )
        args.extend((value, value, value, value))
    for key, column, choices in [
        ("status", "t.status", TICKET_STATES),
        ("priority", "t.priority", PRIORITIES),
    ]:
        if query.get(key):
            clauses.append(column + "=?")
            args.append(enum(query[key], choices, key))
    if query.get("shop_id"):
        clauses.append("t.shop_id=?")
        args.append(integer(query["shop_id"], "店铺编号", 1))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar("SELECT COUNT(*) FROM tickets t" + where, args)
    items = rows(
        "SELECT t.*,s.name AS shop_name,o.order_no FROM tickets t JOIN shops s ON s.id=t.shop_id LEFT JOIN orders o ON o.id=t.order_id"
        + where
        + ' ORDER BY CASE t.priority WHEN "紧急" THEN 0 WHEN "高" THEN 1 ELSE 2 END,t.created_at DESC LIMIT ? OFFSET ?',
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def assign_ticket(ticket_id, assignee, actor, automatic=False):
    assignee = text(assignee, "处理人", 50)
    with connect(write=True) as conn:
        ticket = conn.execute(
            "SELECT * FROM tickets WHERE id=?", (ticket_id,)
        ).fetchone()
        if not ticket:
            raise ValueError("工单不存在")
        if ticket["status"] in ("已解决", "已关闭"):
            raise ValueError("已结束工单不能重新分派")
        stamp = now()
        conn.execute(
            "UPDATE tickets SET assignee=?,status='处理中',updated_at=? WHERE id=?",
            (assignee, stamp, ticket_id),
        )
        reason = "规则自动分派" if automatic else "人工分派"
        conn.execute(
            "INSERT INTO ticket_events(ticket_id,event,actor,detail,created_at) VALUES(?,?,?,?,?)",
            (ticket_id, "分派", actor, reason + "给 " + assignee, stamp),
        )
        return dict(
            conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        )


def recommend_assignee(ticket_id):
    ticket = one("SELECT * FROM tickets WHERE id=?", (ticket_id,))
    if not ticket:
        raise ValueError("工单不存在")
    agents = rows(
        "SELECT name FROM users WHERE active=1 AND role IN ('operator','admin') ORDER BY id"
    )
    if not agents:
        raise ValueError("没有可分派的运营人员")
    loads = []
    for agent in agents:
        load = scalar(
            "SELECT COUNT(*) FROM tickets WHERE assignee=? AND status IN ('处理中','待客户反馈')",
            (agent["name"],),
        )
        same_shop = scalar(
            "SELECT COUNT(*) FROM tickets WHERE assignee=? AND shop_id=? AND status IN ('处理中','待客户反馈')",
            (agent["name"], ticket["shop_id"]),
        )
        loads.append((load * 3 + same_shop, load, agent["name"]))
    loads.sort()
    return {
        "assignee": loads[0][2],
        "active_load": loads[0][1],
        "reason": "优先分配给当前未完成工单量较少且熟悉本店铺的人员",
        "candidates": [
            {"name": name, "open_tickets": load, "score": score}
            for score, load, name in loads
        ],
    }


def update_ticket(ticket_id, data, actor):
    ticket = one("SELECT * FROM tickets WHERE id=?", (ticket_id,))
    if not ticket:
        raise ValueError("工单不存在")
    status = enum(data.get("status", ticket["status"]), TICKET_STATES, "工单状态")
    resolution = text(
        data.get("resolution", ticket["resolution"] or ""), "处理结论", 1000, False
    )
    if status == "已解决" and not resolution:
        raise ValueError("解决工单时必须填写处理结论")
    execute(
        "UPDATE tickets SET status=?,resolution=?,updated_at=? WHERE id=?",
        (status, resolution, now(), ticket_id),
    )
    execute(
        "INSERT INTO ticket_events(ticket_id,event,actor,detail,created_at) VALUES(?,?,?,?,?)",
        (ticket_id, "状态更新", actor, status + " " + resolution, now()),
    )
    return one("SELECT * FROM tickets WHERE id=?", (ticket_id,))


def ticket_history(ticket_id):
    if not one("SELECT id FROM tickets WHERE id=?", (ticket_id,)):
        raise ValueError("工单不存在")
    return rows(
        "SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id DESC", (ticket_id,)
    )
