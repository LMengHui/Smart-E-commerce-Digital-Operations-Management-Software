from storage import connect, rows, one, execute, scalar
from util import (
    now,
    text,
    money,
    integer,
    enum,
    page_args,
    clean_search,
    make_code,
    parse_time,
)

CAMPAIGN_STATES = ["草稿", "待审核", "已审核", "进行中", "已结束", "已取消"]
TASK_STATES = ["待处理", "进行中", "已完成", "已取消"]


def list_campaigns(query):
    page, size, offset = page_args(query)
    clauses = []
    args = []
    if query.get("q"):
        value = "%" + clean_search(query["q"]) + "%"
        clauses.append("(c.name LIKE ? OR c.owner LIKE ? OR c.kind LIKE ?)")
        args.extend((value, value, value))
    if query.get("status"):
        clauses.append("c.status=?")
        args.append(enum(query["status"], CAMPAIGN_STATES, "活动状态"))
    if query.get("shop_id"):
        clauses.append("c.shop_id=?")
        args.append(integer(query["shop_id"], "店铺编号", 1))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar("SELECT COUNT(*) FROM campaigns c" + where, args)
    items = rows(
        "SELECT c.*,s.name AS shop_name,(SELECT COUNT(*) FROM campaign_products cp WHERE cp.campaign_id=c.id) AS product_count FROM campaigns c JOIN shops s ON s.id=c.shop_id"
        + where
        + " ORDER BY c.starts_at DESC LIMIT ? OFFSET ?",
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def campaign_detail(campaign_id):
    campaign = one(
        "SELECT c.*,s.name AS shop_name FROM campaigns c JOIN shops s ON s.id=c.shop_id WHERE c.id=?",
        (campaign_id,),
    )
    if not campaign:
        raise ValueError("营销活动不存在")
    campaign["products"] = rows(
        "SELECT p.id,p.sku,p.name,p.price FROM campaign_products cp JOIN products p ON p.id=cp.product_id WHERE cp.campaign_id=?",
        (campaign_id,),
    )
    return campaign


def create_campaign(data, actor):
    name = text(data.get("name"), "活动名称", 120)
    kind = text(data.get("kind"), "活动类型", 40)
    shop_id = integer(data.get("shop_id"), "店铺编号", 1)
    if not one("SELECT id FROM shops WHERE id=?", (shop_id,)):
        raise ValueError("店铺不存在")
    starts = text(data.get("starts_at"), "开始日期", 20)
    ends = text(data.get("ends_at"), "结束日期", 20)
    start_time = parse_time(starts)
    end_time = parse_time(ends)
    if start_time > end_time:
        raise ValueError("活动开始时间不能晚于结束时间")
    discount = money(data.get("discount", 0), "优惠参数")
    owner = text(data.get("owner", actor), "活动负责人", 50)
    notes = text(data.get("notes", ""), "备注", 1000, False)
    product_ids = data.get("product_ids", [])
    if not isinstance(product_ids, list) or len(product_ids) > 200:
        raise ValueError("活动商品数量不正确")
    normalized = []
    for value in product_ids:
        product_id = integer(value, "商品编号", 1)
        product = one("SELECT id,status FROM products WHERE id=?", (product_id,))
        if not product or product["status"] != "在售":
            raise ValueError("活动商品必须存在且处于在售状态")
        normalized.append(product_id)
    stamp = now()
    campaign_id, _ = execute(
        "INSERT INTO campaigns(name,kind,shop_id,starts_at,ends_at,discount,status,owner,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (name, kind, shop_id, starts, ends, discount, "草稿", owner, notes, stamp),
    )
    for product_id in dict.fromkeys(normalized):
        execute(
            "INSERT INTO campaign_products(campaign_id,product_id) VALUES(?,?)",
            (campaign_id, product_id),
        )
    return campaign_detail(campaign_id)


def update_campaign_status(campaign_id, status, actor):
    status = enum(status, CAMPAIGN_STATES, "活动状态")
    current = campaign_detail(campaign_id)
    graph = {
        "草稿": ["待审核", "已取消"],
        "待审核": ["已审核", "已取消", "草稿"],
        "已审核": ["进行中", "已取消"],
        "进行中": ["已结束", "已取消"],
        "已结束": [],
        "已取消": [],
    }
    if status not in graph[current["status"]]:
        if current["status"] == status:
            return current
        raise ValueError("活动不能从“%s”流转到“%s”" % (current["status"], status))
    execute("UPDATE campaigns SET status=? WHERE id=?", (status, campaign_id))
    execute(
        "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
        (
            actor,
            "营销活动状态变更",
            "campaign",
            campaign_id,
            current["status"] + " → " + status,
            now(),
        ),
    )
    return campaign_detail(campaign_id)


def campaign_performance(campaign_id):
    campaign = campaign_detail(campaign_id)
    product_ids = [item["id"] for item in campaign["products"]]
    if not product_ids:
        return {"campaign": campaign, "orders": 0, "revenue": 0, "units": 0}
    marks = ",".join("?" for _ in product_ids)
    window = "substr(o.placed_at,1,10) BETWEEN ? AND ?"
    params = product_ids + [campaign["starts_at"][:10], campaign["ends_at"][:10]]
    units = scalar(
        "SELECT COALESCE(SUM(ol.quantity),0) FROM order_lines ol JOIN orders o ON o.id=ol.order_id WHERE ol.product_id IN ("
        + marks
        + ") AND "
        + window,
        params,
    )
    revenue = scalar(
        "SELECT COALESCE(SUM(ol.quantity*ol.unit_price),0) FROM order_lines ol JOIN orders o ON o.id=ol.order_id WHERE ol.product_id IN ("
        + marks
        + ") AND "
        + window,
        params,
    )
    orders = scalar(
        "SELECT COUNT(DISTINCT o.id) FROM orders o JOIN order_lines ol ON ol.order_id=o.id WHERE ol.product_id IN ("
        + marks
        + ") AND "
        + window,
        params,
    )
    return {
        "campaign": campaign,
        "orders": orders,
        "revenue": round(revenue, 2),
        "units": units,
    }


def list_tasks(query):
    page, size, offset = page_args(query)
    clauses = []
    args = []
    if query.get("q"):
        value = "%" + clean_search(query["q"]) + "%"
        clauses.append("(t.title LIKE ? OR t.detail LIKE ? OR t.assignee LIKE ?)")
        args.extend((value, value, value))
    if query.get("status"):
        clauses.append("t.status=?")
        args.append(enum(query["status"], TASK_STATES, "任务状态"))
    if query.get("assignee"):
        clauses.append("t.assignee=?")
        args.append(text(query["assignee"], "负责人", 50))
    if query.get("category"):
        clauses.append("t.category=?")
        args.append(text(query["category"], "任务分类", 40))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar("SELECT COUNT(*) FROM tasks t" + where, args)
    items = rows(
        "SELECT t.*,s.name AS shop_name FROM tasks t LEFT JOIN shops s ON s.id=t.shop_id"
        + where
        + ' ORDER BY CASE t.priority WHEN "紧急" THEN 0 WHEN "高" THEN 1 ELSE 2 END,t.due_at LIMIT ? OFFSET ?',
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def create_task(data, actor):
    title = text(data.get("title"), "任务标题", 120)
    category = text(data.get("category", "日常运营"), "任务分类", 40)
    shop_id = integer(data.get("shop_id", 1), "店铺编号", 1)
    if not one("SELECT id FROM shops WHERE id=?", (shop_id,)):
        raise ValueError("店铺不存在")
    assignee = text(data.get("assignee", actor), "负责人", 50)
    priority = enum(data.get("priority", "普通"), ["普通", "高", "紧急"], "优先级")
    due_at = text(data.get("due_at", ""), "截止时间", 20, False)
    detail = text(data.get("detail", ""), "任务说明", 2000, False)
    stamp = now()
    task_id, _ = execute(
        "INSERT INTO tasks(title,category,shop_id,source_type,source_id,assignee,priority,status,due_at,detail,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            title,
            category,
            shop_id,
            "manual",
            None,
            assignee,
            priority,
            "待处理",
            due_at,
            detail,
            stamp,
            stamp,
        ),
    )
    return one("SELECT * FROM tasks WHERE id=?", (task_id,))


def update_task(task_id, data):
    task = one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise ValueError("运营任务不存在")
    status = enum(data.get("status", task["status"]), TASK_STATES, "任务状态")
    if task["status"] in ("已完成", "已取消") and status != task["status"]:
        raise ValueError("已结束的任务不能重新打开")
    fields = {"status": status, "updated_at": now()}
    if "assignee" in data:
        fields["assignee"] = text(data["assignee"], "负责人", 50)
    if "priority" in data:
        fields["priority"] = enum(data["priority"], ["普通", "高", "紧急"], "优先级")
    if "detail" in data:
        fields["detail"] = text(data["detail"], "任务说明", 2000, False)
    execute(
        "UPDATE tasks SET " + ",".join(key + "=?" for key in fields) + " WHERE id=?",
        tuple(fields.values()) + (task_id,),
    )
    return one("SELECT * FROM tasks WHERE id=?", (task_id,))


def create_task_from_alert(
    title,
    category,
    shop_id,
    source_type,
    source_id,
    priority,
    detail,
    assignee="运营组",
):
    existing = one(
        'SELECT id FROM tasks WHERE source_type=? AND source_id=? AND status IN ("待处理","进行中")',
        (source_type, source_id),
    )
    if existing:
        return one("SELECT * FROM tasks WHERE id=?", (existing["id"],))
    stamp = now()
    task_id, _ = execute(
        "INSERT INTO tasks(title,category,shop_id,source_type,source_id,assignee,priority,status,due_at,detail,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            title,
            category,
            shop_id,
            source_type,
            source_id,
            assignee,
            priority,
            "待处理",
            stamp,
            detail,
            stamp,
            stamp,
        ),
    )
    return one("SELECT * FROM tasks WHERE id=?", (task_id,))


def list_templates(query):
    clauses = []
    args = []
    if query.get("q"):
        value = "%" + clean_search(query["q"]) + "%"
        clauses.append("(name LIKE ? OR category LIKE ? OR trigger_key LIKE ?)")
        args.extend((value, value, value))
    if query.get("category"):
        clauses.append("category=?")
        args.append(text(query["category"], "模板分类", 40))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return rows("SELECT * FROM templates" + where + " ORDER BY category,id", args)


def create_template(data):
    name = text(data.get("name"), "模板名称", 80)
    category = text(data.get("category"), "模板分类", 40)
    trigger_key = text(data.get("trigger_key"), "触发场景", 50)
    content = text(data.get("content"), "模板内容", 1000)
    stamp = now()
    template_id, _ = execute(
        "INSERT INTO templates(name,category,trigger_key,content,enabled,created_at,updated_at) VALUES(?,?,?,?,1,?,?)",
        (name, category, trigger_key, content, stamp, stamp),
    )
    return one("SELECT * FROM templates WHERE id=?", (template_id,))


def render_template(template_id, variables):
    template = one("SELECT * FROM templates WHERE id=? AND enabled=1", (template_id,))
    if not template:
        raise ValueError("模板不存在或已停用")
    content = template["content"]
    missing = []
    for key in set(
        part[1]
        for part in __import__("re").finditer(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", content)
    ):
        value = variables.get(key)
        if value is None:
            missing.append(key)
        else:
            content = content.replace("{" + key + "}", str(value))
    return {
        "template": template,
        "content": content,
        "missing_variables": missing,
        "ready": not missing,
    }


def send_message(data, actor):
    shop_id = integer(data.get("shop_id"), "店铺编号", 1)
    order_id = (
        integer(data.get("order_id"), "订单编号", 1) if data.get("order_id") else None
    )
    customer = text(data.get("customer", "客户"), "客户称呼", 60)
    template_id = (
        integer(data.get("template_id"), "模板编号", 1)
        if data.get("template_id")
        else None
    )
    if template_id:
        rendered = render_template(template_id, data.get("variables", {}))
        if not rendered["ready"]:
            raise ValueError(
                "缺少模板变量：" + ", ".join(rendered["missing_variables"])
            )
        content = rendered["content"]
    else:
        content = text(data.get("content"), "消息内容", 1000)
    if len(content) > 1000:
        raise ValueError("消息内容不能超过 1000 个字符")
    stamp = now()
    message_id, _ = execute(
        "INSERT INTO messages(shop_id,order_id,customer,template_id,content,status,created_at) VALUES(?,?,?,?,?,?,?)",
        (shop_id, order_id, customer, template_id, content, "待人工发送", stamp),
    )
    execute(
        "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
        (actor, "生成客服回复", "message", message_id, "本地生成待人工发送消息", stamp),
    )
    return one("SELECT * FROM messages WHERE id=?", (message_id,))


def message_history(limit=100):
    limit = integer(limit, "查询条数", 1, 500)
    return rows(
        "SELECT m.*,s.name AS shop_name,o.order_no,t.name AS template_name FROM messages m JOIN shops s ON s.id=m.shop_id LEFT JOIN orders o ON o.id=m.order_id LEFT JOIN templates t ON t.id=m.template_id ORDER BY m.id DESC LIMIT ?",
        (limit,),
    )


def create_sync_run(domain, shop_id, mode, fetcher):
    start = now()
    run_id, _ = execute(
        'INSERT INTO sync_runs(domain,shop_id,mode,status,fetched,changed,errors,started_at) VALUES(?,?,? ,"运行中",0,0,"",?)',
        (domain, shop_id, mode, start),
    )
    try:
        result = fetcher()
        finish = now()
        execute(
            "UPDATE sync_runs SET status=?,fetched=?,changed=?,errors=?,finished_at=? WHERE id=?",
            (
                "成功" if not result.get("errors") else "部分成功",
                result.get("fetched", 0),
                result.get("changed", 0),
                str(result.get("errors", "")),
                finish,
                run_id,
            ),
        )
    except Exception as exc:
        execute(
            'UPDATE sync_runs SET status="失败",errors=?,finished_at=? WHERE id=?',
            (str(exc), now(), run_id),
        )
        raise
    return one("SELECT * FROM sync_runs WHERE id=?", (run_id,))


def sync_history(query):
    page, size, offset = page_args(query)
    return {
        "items": rows(
            "SELECT r.*,s.name AS shop_name FROM sync_runs r LEFT JOIN shops s ON s.id=r.shop_id ORDER BY r.id DESC LIMIT ? OFFSET ?",
            (size, offset),
        ),
        "total": scalar("SELECT COUNT(*) FROM sync_runs"),
    }
