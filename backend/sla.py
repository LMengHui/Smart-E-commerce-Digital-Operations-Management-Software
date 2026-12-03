import datetime
from storage import connect, rows, one
from util import now, parse_time


SLA_HOURS = {"紧急": 4, "高": 12, "普通": 48}
ACTIVE_STATES = ("待分派", "处理中", "待客户反馈")


def ticket_deadline(ticket):
    if ticket.get("due_at"):
        try:
            return parse_time(ticket["due_at"])
        except ValueError:
            return None
    try:
        created = parse_time(ticket.get("created_at"))
    except ValueError:
        return None
    if not created:
        return None
    hours = SLA_HOURS.get(ticket.get("priority"), SLA_HOURS["普通"])
    return created + datetime.timedelta(hours=hours)


def classify_ticket(ticket, current=None):
    current = current or datetime.datetime.now()
    finished = ticket.get("status") not in ACTIVE_STATES
    deadline = ticket_deadline(ticket)
    if not deadline:
        return {
            "ticket_id": ticket["id"],
            "ticket_no": ticket["ticket_no"],
            "status": ticket["status"],
            "priority": ticket["priority"],
            "deadline": None,
            "remaining_minutes": None,
            "state": "已结束" if finished else "无截止时间",
            "overdue": False,
        }
    remaining = int((deadline - current).total_seconds() // 60)
    if finished:
        sla_state = "已结束"
    elif remaining < 0:
        sla_state = "逾期"
    elif remaining <= 120:
        sla_state = "临近"
    else:
        sla_state = "正常"
    return {
        "ticket_id": ticket["id"],
        "ticket_no": ticket["ticket_no"],
        "title": ticket["title"],
        "assignee": ticket["assignee"],
        "shop_id": ticket["shop_id"],
        "status": ticket["status"],
        "priority": ticket["priority"],
        "deadline": deadline.isoformat(sep=" "),
        "remaining_minutes": remaining,
        "state": sla_state,
        "overdue": not finished and remaining < 0,
    }


def ticket_sla_report(shop_id=None, current=None):
    current = current or datetime.datetime.now()
    query = (
        "SELECT t.*,s.name AS shop_name FROM tickets t JOIN shops s ON s.id=t.shop_id"
    )
    args = []
    if shop_id:
        query += " WHERE t.shop_id=?"
        args.append(int(shop_id))
    tickets = rows(query + " ORDER BY t.created_at", args)
    items = []
    completed_on_time = 0
    completed_late = 0
    for ticket in tickets:
        item = classify_ticket(ticket, current)
        item["shop_name"] = ticket["shop_name"]
        item["type"] = ticket["type"]
        items.append(item)
        if ticket["status"] not in ACTIVE_STATES:
            deadline = ticket_deadline(ticket)
            try:
                closed_at = parse_time(ticket["updated_at"])
            except ValueError:
                closed_at = None
            if deadline and closed_at:
                if closed_at <= deadline:
                    completed_on_time += 1
                else:
                    completed_late += 1
    active = [item for item in items if item["state"] != "已结束"]
    overdue = [item for item in active if item["overdue"]]
    approaching = [item for item in active if item["state"] == "临近"]
    by_priority = []
    for priority in ("紧急", "高", "普通"):
        matching = [item for item in active if item["priority"] == priority]
        by_priority.append(
            {
                "priority": priority,
                "active": len(matching),
                "overdue": sum(1 for item in matching if item["overdue"]),
            }
        )
    return {
        "active": len(active),
        "overdue": len(overdue),
        "approaching": len(approaching),
        "completed_on_time": completed_on_time,
        "completed_late": completed_late,
        "resolution_rate": round(
            completed_on_time * 100 / max(1, completed_on_time + completed_late), 1
        ),
        "by_priority": by_priority,
        "items": sorted(
            active,
            key=lambda item: (
                not item["overdue"],
                (
                    item["remaining_minutes"]
                    if item["remaining_minutes"] is not None
                    else 99999999
                ),
            ),
        ),
        "generated_at": now(),
    }


def escalate_overdue_tickets(actor="运营组", minimum_overdue_minutes=60):
    try:
        minimum_overdue_minutes = max(0, int(minimum_overdue_minutes))
    except (TypeError, ValueError):
        raise ValueError("逾期分钟数必须为非负整数")
    report = ticket_sla_report()
    candidates = [
        item
        for item in report["items"]
        if item["overdue"] and abs(item["remaining_minutes"]) >= minimum_overdue_minutes
    ]
    changed = []
    stamp = now()
    with connect(write=True) as conn:
        for item in candidates:
            ticket = conn.execute(
                "SELECT * FROM tickets WHERE id=?", (item["ticket_id"],)
            ).fetchone()
            if not ticket or ticket["status"] not in ACTIVE_STATES:
                continue
            next_priority = "紧急" if ticket["priority"] == "高" else ticket["priority"]
            if ticket["priority"] == "普通":
                next_priority = "高"
            if next_priority != ticket["priority"]:
                conn.execute(
                    "UPDATE tickets SET priority=?,updated_at=? WHERE id=?",
                    (next_priority, stamp, ticket["id"]),
                )
                conn.execute(
                    "INSERT INTO ticket_events(ticket_id,event,actor,detail,created_at) VALUES(?,?,?,?,?)",
                    (
                        ticket["id"],
                        "SLA 逾期升级",
                        actor,
                        "%s → %s，已逾期 %d 分钟"
                        % (
                            ticket["priority"],
                            next_priority,
                            abs(item["remaining_minutes"]),
                        ),
                        stamp,
                    ),
                )
                changed.append(ticket["id"])
            existing = conn.execute(
                "SELECT id FROM tasks WHERE source_type='sla_ticket' AND source_id=? AND status IN ('待处理','进行中')",
                (ticket["id"],),
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO tasks(title,category,shop_id,source_type,source_id,assignee,priority,status,due_at,detail,created_at,updated_at) VALUES(?,?,?,?,?,?,?,'待处理',?,?,?,?)",
                    (
                        "处理 SLA 逾期工单：" + ticket["ticket_no"],
                        "售后",
                        ticket["shop_id"],
                        "sla_ticket",
                        ticket["id"],
                        ticket["assignee"] or actor,
                        "紧急" if next_priority == "紧急" else "高",
                        stamp,
                        "%s 已超过工单时限 %d 分钟"
                        % (ticket["title"], abs(item["remaining_minutes"])),
                        stamp,
                        stamp,
                    ),
                )
    return {
        "examined": len(candidates),
        "priority_changed": len(changed),
        "ticket_ids": changed,
    }
