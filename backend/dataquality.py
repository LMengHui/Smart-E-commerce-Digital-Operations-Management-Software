import os
import sqlite3
import time
import storage
from storage import connect, rows, scalar
from util import now, text


SETTING_RULES = {
    "company_name": (120, False),
    "default_task_assignee": (50, False),
    "review_negative_threshold": (1, False),
    "inventory_warning_enabled": (1, False),
    "competitor_warning_enabled": (1, False),
}


def setting_values():
    values = {
        item["key"]: item["value"] for item in rows("SELECT key,value FROM settings")
    }
    defaults = {
        "company_name": "企政通数字商务运营中心",
        "default_task_assignee": "运营组",
        "review_negative_threshold": "2",
        "inventory_warning_enabled": "1",
        "competitor_warning_enabled": "1",
    }
    defaults.update(values)
    return defaults


def update_settings(data, actor):
    if not isinstance(data, dict) or not data:
        raise ValueError("请至少提交一项配置")
    unknown = set(data) - set(SETTING_RULES)
    if unknown:
        raise ValueError("不允许修改的配置项：" + ", ".join(sorted(unknown)))
    prepared = {}
    for key, value in data.items():
        limit, boolean = SETTING_RULES[key]
        normalized = text(value, key, limit)
        if boolean and normalized not in ("0", "1"):
            raise ValueError(key + "只能设置为 0 或 1")
        if key == "review_negative_threshold":
            try:
                number = int(normalized)
            except ValueError:
                raise ValueError("负向评价阈值必须为整数")
            if number < 1 or number > 5:
                raise ValueError("负向评价阈值应为 1 至 5")
        prepared[key] = normalized
    stamp = now()
    with connect(write=True) as conn:
        for key, value in prepared.items():
            conn.execute(
                "INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                (key, value, stamp),
            )
        conn.execute(
            "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
            (actor, "更新运营配置", "settings", None, ",".join(prepared), stamp),
        )
    return setting_values()


def check_database_integrity():
    with connect() as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = [dict(row) for row in conn.execute("PRAGMA foreign_key_check")]
        page_count = conn.execute("PRAGMA page_count").fetchone()[0]
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    return {
        "integrity": result,
        "foreign_key_violations": foreign_keys,
        "database_bytes": page_count * page_size,
        "healthy": result == "ok" and not foreign_keys,
    }


def _check(name, severity, count, detail, target=None):
    return {
        "name": name,
        "severity": severity,
        "count": int(count or 0),
        "detail": detail,
        "target": target,
        "healthy": not bool(count),
    }


def operational_checks():
    checks = []
    checks.append(
        _check(
            "负库存记录",
            "严重",
            scalar("SELECT COUNT(*) FROM inventory WHERE available<0 OR locked<0"),
            "库存可用量或锁定量小于零",
            "inventory",
        )
    )
    checks.append(
        _check(
            "商品编码重复",
            "严重",
            scalar(
                "SELECT COUNT(*) FROM (SELECT sku FROM products GROUP BY sku HAVING COUNT(*)>1)"
            ),
            "存在重复商品编码，需合并或修正主数据",
            "products",
        )
    )
    checks.append(
        _check(
            "未分析评论",
            "普通",
            scalar(
                "SELECT COUNT(*) FROM reviews WHERE sentiment='待分析' OR sentiment=''"
            ),
            "评论尚未完成情感分类",
            "reviews",
        )
    )
    checks.append(
        _check(
            "待分派售后工单",
            "高",
            scalar("SELECT COUNT(*) FROM tickets WHERE status='待分派'"),
            "工单尚未分配处理人员",
            "tickets",
        )
    )
    checks.append(
        _check(
            "未关联店铺商品",
            "普通",
            scalar(
                "SELECT COUNT(*) FROM products p WHERE p.status='在售' AND NOT EXISTS (SELECT 1 FROM shop_products sp WHERE sp.product_id=p.id AND sp.listing_status='已上架')"
            ),
            "在售商品没有已上架的店铺记录",
            "products",
        )
    )
    checks.append(
        _check(
            "缺少商品明细的有效订单",
            "高",
            scalar(
                "SELECT COUNT(*) FROM orders o WHERE o.status NOT IN ('已关闭') AND NOT EXISTS (SELECT 1 FROM order_lines l WHERE l.order_id=o.id)"
            ),
            "订单没有关联任何商品明细",
            "orders",
        )
    )
    checks.append(
        _check(
            "已结束工单未记录结论",
            "普通",
            scalar(
                "SELECT COUNT(*) FROM tickets WHERE status='已解决' AND COALESCE(resolution,'')=''"
            ),
            "工单已标记解决，但没有处理结论",
            "tickets",
        )
    )
    checks.append(
        _check(
            "同步任务异常",
            "高",
            scalar(
                "SELECT COUNT(*) FROM sync_runs WHERE status IN ('失败','部分成功')"
            ),
            "数据导入或同步任务有失败记录",
            "sync_runs",
        )
    )
    checks.append(
        _check(
            "营销活动时间错误",
            "高",
            scalar("SELECT COUNT(*) FROM campaigns WHERE starts_at>ends_at"),
            "活动开始日期晚于结束日期",
            "campaigns",
        )
    )
    checks.append(
        _check(
            "待处理任务无负责人",
            "普通",
            scalar(
                "SELECT COUNT(*) FROM tasks WHERE status IN ('待处理','进行中') AND COALESCE(assignee,'')=''"
            ),
            "运营任务没有指定负责人",
            "tasks",
        )
    )
    return checks


def health_report():
    checks = operational_checks()
    database = check_database_integrity()
    failed = [item for item in checks if not item["healthy"]]
    severe = sum(1 for item in failed if item["severity"] == "严重")
    high = sum(1 for item in failed if item["severity"] == "高")
    score = max(0, 100 - severe * 25 - high * 12 - (len(failed) - severe - high) * 5)
    return {
        "score": score,
        "checks": checks,
        "failed": len(failed),
        "passed": len(checks) - len(failed),
        "total_checks": len(checks),
        "status": "正常" if not failed and database["healthy"] else "需关注",
        "database": database,
        "generated_at": now(),
    }


def recent_data_changes(limit=100):
    try:
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        raise ValueError("查询数量必须为整数")
    return rows(
        "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
        (limit,),
    )


def backup_database(destination=None):
    source = os.path.abspath(storage.DB_PATH)
    if not os.path.isfile(source):
        raise ValueError("业务数据库不存在")
    backup_dir = os.path.join(os.path.dirname(source), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    if destination is None:
        filename = "operations-%s.db" % time.strftime("%Y%m%d-%H%M%S")
        target = os.path.join(backup_dir, filename)
    else:
        target = os.path.abspath(destination)
        if os.path.commonpath((backup_dir, target)) != backup_dir:
            raise ValueError("备份文件必须保存在业务数据目录的 backups 子目录内")
    if source == target:
        raise ValueError("备份目标不能覆盖业务数据库")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    source_conn = sqlite3.connect(source)
    target_conn = sqlite3.connect(target)
    try:
        source_conn.backup(target_conn)
        target_conn.commit()
    finally:
        target_conn.close()
        source_conn.close()
    return {
        "path": target,
        "bytes": os.path.getsize(target),
        "created_at": now(),
    }


def list_backups():
    backup_dir = os.path.join(
        os.path.dirname(os.path.abspath(storage.DB_PATH)), "backups"
    )
    if not os.path.isdir(backup_dir):
        return []
    result = []
    for filename in sorted(os.listdir(backup_dir), reverse=True):
        path = os.path.join(backup_dir, filename)
        if not os.path.isfile(path) or not filename.lower().endswith(".db"):
            continue
        result.append(
            {
                "filename": filename,
                "bytes": os.path.getsize(path),
                "modified_at": time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path))
                ),
            }
        )
    return result
