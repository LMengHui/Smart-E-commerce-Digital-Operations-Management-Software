import re
from collections import Counter
from storage import connect, rows, one, execute, scalar
from util import now, integer, money, text, page_args

POSITIVE = {
    "满意": 2,
    "不错": 2,
    "很好": 2,
    "顺畅": 2,
    "完整": 1,
    "及时": 1,
    "专业": 2,
    "清楚": 1,
    "稳定": 1,
    "感谢": 1,
    "方便": 1,
    "推荐": 2,
    "认可": 1,
    "快速": 1,
    "好用": 2,
    "优秀": 2,
    "喜欢": 1,
}
NEGATIVE = {
    "缺少": -2,
    "缺件": -2,
    "慢": -1,
    "差": -2,
    "问题": -1,
    "一般": -1,
    "不稳定": -2,
    "损坏": -3,
    "故障": -3,
    "失望": -2,
    "错误": -2,
    "无法": -2,
    "延迟": -1,
    "投诉": -3,
    "退货": -2,
    "退款": -1,
    "异味": -2,
}
TOPICS = {
    "质量": ["质量", "损坏", "故障", "不稳定", "异味"],
    "物流": ["物流", "快递", "配送", "延迟", "发货"],
    "服务": ["客服", "回复", "服务", "态度", "专业"],
    "包装": ["包装", "配件", "缺少", "缺件"],
    "功能": ["连接", "使用", "性能", "功能", "安装"],
    "价格": ["价格", "划算", "优惠", "贵"],
    "发票": ["发票", "开票"],
}


def sentiment_of(content, rating):
    content = content or ""
    score = sum(weight for term, weight in POSITIVE.items() if term in content)
    score += sum(weight for term, weight in NEGATIVE.items() if term in content)
    if rating <= 2:
        score -= 2
    elif rating >= 4:
        score += 1
    sentiment = "正向" if score > 0 else "负向" if score < 0 else "中性"
    evidence = [term for term in list(POSITIVE) + list(NEGATIVE) if term in content]
    confidence = min(0.99, 0.58 + 0.07 * len(evidence) + 0.05 * abs(score))
    topics = [
        topic
        for topic, terms in TOPICS.items()
        if any(term in content for term in terms)
    ]
    return sentiment, round(confidence, 2), topics, score


def analyze_review(review_id):
    review = one("SELECT * FROM reviews WHERE id=?", (review_id,))
    if not review:
        raise ValueError("评论不存在")
    sentiment, confidence, topics, score = sentiment_of(
        review["content"], review["rating"]
    )
    execute(
        "UPDATE reviews SET sentiment=?,confidence=?,topics=?,reviewed=0 WHERE id=?",
        (sentiment, confidence, ",".join(topics), review_id),
    )
    return {
        "id": review_id,
        "sentiment": sentiment,
        "confidence": confidence,
        "topics": topics,
        "score": score,
        "method": "关键词证据与评分校准规则",
    }


def analyze_pending(limit=500):
    limit = integer(limit, "处理数量", 1, 2000)
    pending = rows(
        "SELECT id FROM reviews WHERE sentiment='待分析' OR sentiment='' ORDER BY id LIMIT ?",
        (limit,),
    )
    results = [analyze_review(item["id"]) for item in pending]
    return {
        "processed": len(results),
        "negative": sum(1 for item in results if item["sentiment"] == "负向"),
        "results": results,
    }


def review_list(query):
    page, size, offset = page_args(query)
    clauses = []
    args = []
    if query.get("sentiment"):
        clauses.append("r.sentiment=?")
        args.append(text(query["sentiment"], "情感分类", 20))
    if query.get("shop_id"):
        clauses.append("r.shop_id=?")
        args.append(integer(query["shop_id"], "店铺编号", 1))
    if query.get("q"):
        term = "%" + text(query["q"], "搜索词", 80) + "%"
        clauses.append("(r.content LIKE ? OR p.name LIKE ? OR r.reviewer LIKE ?)")
        args.extend((term, term, term))
    if query.get("topic"):
        clauses.append("r.topics LIKE ?")
        args.append("%" + text(query["topic"], "问题主题", 20) + "%")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = scalar(
        "SELECT COUNT(*) FROM reviews r JOIN products p ON p.id=r.product_id" + where,
        args,
    )
    items = rows(
        "SELECT r.*,p.name AS product_name,p.sku,s.name AS shop_name FROM reviews r JOIN products p ON p.id=r.product_id JOIN shops s ON s.id=r.shop_id"
        + where
        + " ORDER BY r.created_at DESC LIMIT ? OFFSET ?",
        args + [size, offset],
    )
    return {"items": items, "total": total, "page": page, "size": size}


def review_summary():
    distribution = rows(
        "SELECT sentiment,COUNT(*) AS count FROM reviews GROUP BY sentiment ORDER BY count DESC"
    )
    topics = Counter()
    for review in rows("SELECT topics FROM reviews WHERE topics<>''"):
        for topic in review["topics"].split(","):
            topics[topic] += 1
    return {
        "distribution": distribution,
        "topics": [
            {"name": key, "count": count} for key, count in topics.most_common(8)
        ],
        "average_rating": round(
            scalar("SELECT AVG(rating) FROM reviews", default=0) or 0, 2
        ),
        "total": scalar("SELECT COUNT(*) FROM reviews"),
    }


def mark_reviewed(review_id, reviewed=True):
    if not one("SELECT id FROM reviews WHERE id=?", (review_id,)):
        raise ValueError("评论不存在")
    execute(
        "UPDATE reviews SET reviewed=? WHERE id=?", (1 if reviewed else 0, review_id)
    )
    return one("SELECT * FROM reviews WHERE id=?", (review_id,))


def review_issues():
    return rows(
        "SELECT p.id AS product_id,p.name,p.sku,COUNT(*) AS negative_count,GROUP_CONCAT(DISTINCT r.topics) AS topics FROM reviews r JOIN products p ON p.id=r.product_id WHERE r.sentiment='负向' GROUP BY p.id ORDER BY negative_count DESC LIMIT 20"
    )


def add_competitor(data):
    name = text(data.get("name"), "竞品名称", 100)
    url = text(data.get("url", ""), "竞品链接", 500, False)
    product_id = integer(data.get("product_id"), "关联商品", 1)
    shop_id = integer(data.get("shop_id"), "店铺编号", 1)
    threshold = money(data.get("threshold", 5), "告警阈值")
    if not one("SELECT id FROM products WHERE id=?", (product_id,)):
        raise ValueError("关联商品不存在")
    if not one("SELECT id FROM shops WHERE id=?", (shop_id,)):
        raise ValueError("店铺不存在")
    competitor_id, _ = execute(
        "INSERT INTO competitors(name,url,product_id,shop_id,enabled,threshold,created_at) VALUES(?,?,?,?,1,?,?)",
        (name, url, product_id, shop_id, threshold, now()),
    )
    return one("SELECT * FROM competitors WHERE id=?", (competitor_id,))


def record_price(competitor_id, price, source="人工录入"):
    competitor = one("SELECT * FROM competitors WHERE id=?", (competitor_id,))
    if not competitor:
        raise ValueError("竞品记录不存在")
    value = money(price, "竞品价格")
    record_id, _ = execute(
        "INSERT INTO price_records(competitor_id,price,recorded_at) VALUES(?,?,?)",
        (competitor_id, value, now()),
    )
    product = one("SELECT price FROM products WHERE id=?", (competitor["product_id"],))
    diff = round(value - product["price"], 2)
    pct = round(diff / product["price"] * 100, 1) if product["price"] else 0
    warning = abs(pct) >= competitor["threshold"]
    return {
        "id": record_id,
        "competitor_id": competitor_id,
        "price": value,
        "our_price": product["price"],
        "difference": diff,
        "difference_percent": pct,
        "alert": warning,
        "source": source,
    }


def competitor_list():
    return rows(
        "SELECT c.*,p.name AS product_name,p.price AS our_price,s.name AS shop_name,(SELECT price FROM price_records WHERE competitor_id=c.id ORDER BY id DESC LIMIT 1) AS latest_price,(SELECT recorded_at FROM price_records WHERE competitor_id=c.id ORDER BY id DESC LIMIT 1) AS latest_at FROM competitors c JOIN products p ON p.id=c.product_id JOIN shops s ON s.id=c.shop_id ORDER BY c.id DESC"
    )


def competitor_history(competitor_id):
    competitor = one("SELECT * FROM competitors WHERE id=?", (competitor_id,))
    if not competitor:
        raise ValueError("竞品记录不存在")
    product = one("SELECT price FROM products WHERE id=?", (competitor["product_id"],))
    records = rows(
        "SELECT * FROM price_records WHERE competitor_id=? ORDER BY recorded_at DESC LIMIT 100",
        (competitor_id,),
    )
    for record in records:
        record["difference"] = round(record["price"] - product["price"], 2)
        record["difference_percent"] = (
            round(record["difference"] / product["price"] * 100, 1)
            if product["price"]
            else 0
        )
    return {"competitor": competitor, "our_price": product["price"], "records": records}


def set_competitor_enabled(competitor_id, enabled):
    if not one("SELECT id FROM competitors WHERE id=?", (competitor_id,)):
        raise ValueError("竞品记录不存在")
    execute(
        "UPDATE competitors SET enabled=? WHERE id=?",
        (1 if enabled else 0, competitor_id),
    )
    return one("SELECT * FROM competitors WHERE id=?", (competitor_id,))
