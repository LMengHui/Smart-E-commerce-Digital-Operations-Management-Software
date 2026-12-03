import datetime

from util import now


def load_demo_data(conn):
    from security import hash_password

    stamp = now()
    today = datetime.date.fromisoformat(stamp[:10])
    conn.execute(
        "INSERT INTO users(username,password,name,role,created_at) VALUES(?,?,?,?,?)",
        ("admin", hash_password("123456"), "系统管理员", "admin", stamp),
    )
    conn.execute(
        "INSERT INTO users(username,password,name,role,created_at) VALUES(?,?,?,?,?)",
        ("operator", hash_password("123456"), "运营专员", "operator", stamp),
    )
    shops = [
        ("企政通旗舰店", "天猫", "TM001", "正常", "林晓"),
        ("企政通京东自营店", "京东", "JD002", "正常", "周宁"),
        ("企政通抖音商城", "抖音", "DY003", "待授权", "许安"),
    ]
    conn.executemany(
        "INSERT INTO shops(name,platform,code,status,manager,created_at) VALUES(?,?,?,?,?,?)",
        [(a, b, c, d, e, stamp) for a, b, c, d, e in shops],
    )
    products = [
        (
            "QZT-1001",
            "智能考勤终端 S3",
            "办公设备",
            "企政通",
            1299,
            760,
            "在售",
            "支持人脸与刷卡识别",
        ),
        (
            "QZT-1002",
            "云会议麦克风 Pro",
            "音视频设备",
            "企政通",
            689,
            360,
            "在售",
            "全向拾音与降噪",
        ),
        (
            "QZT-1003",
            "政务服务一体机 24寸",
            "政务终端",
            "企政通",
            8999,
            6200,
            "在售",
            "自助查询与材料打印",
        ),
        (
            "QZT-1004",
            "无线投屏器 4K",
            "音视频设备",
            "企政通",
            459,
            230,
            "在售",
            "双频无线投屏",
        ),
        (
            "QZT-1005",
            "访客登记平板 V2",
            "办公设备",
            "企政通",
            2180,
            1370,
            "在售",
            "访客预约登记终端",
        ),
        (
            "QZT-1006",
            "智能门禁读卡器",
            "安防设备",
            "企政通",
            328,
            165,
            "草稿",
            "支持多类型门禁卡",
        ),
    ]
    for sku, name, category, brand, price, cost, status, description in products:
        cur = conn.execute(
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
        product_id = cur.lastrowid
        for shop_id in (1, 2):
            conn.execute(
                "INSERT INTO shop_products(shop_id,product_id,platform_sku,listing_status,price,updated_at) VALUES(?,?,?,?,?,?)",
                (
                    shop_id,
                    product_id,
                    sku + "-" + str(shop_id),
                    "已上架" if status == "在售" else "未上架",
                    price,
                    stamp,
                ),
            )
            quantity = max(0, 48 - product_id * 5 - shop_id * 3)
            conn.execute(
                "INSERT INTO inventory(shop_id,product_id,available,locked,threshold,updated_at) VALUES(?,?,?,?,?,?)",
                (shop_id, product_id, quantity, 0, 12, stamp),
            )
            conn.execute(
                "INSERT INTO inventory_logs(shop_id,product_id,delta,reason,reference,actor,created_at) VALUES(?,?,?,?,?,?,?)",
                (shop_id, product_id, quantity, "期初库存", "INIT", "系统", stamp),
            )
    buyers = [
        "王先生",
        "陈女士",
        "赵先生",
        "刘女士",
        "企业采购部",
        "周先生",
        "孙女士",
        "吴先生",
    ]
    statuses = [
        "待发货",
        "待发货",
        "已发货",
        "已完成",
        "待付款",
        "退款处理中",
        "已完成",
    ]
    for index in range(1, 61):
        shop_id = 1 + (index % 2)
        product_id = 1 + (index % 5)
        status = statuses[index % len(statuses)]
        qty = 1 + (index % 3)
        placed_at = (
            today - datetime.timedelta(days=(index - 1) % 7)
        ).isoformat() + stamp[10:]
        unit = conn.execute(
            "SELECT price FROM products WHERE id=?", (product_id,)
        ).fetchone()[0]
        order_id = conn.execute(
            "INSERT INTO orders(order_no,shop_id,buyer,amount,status,payment_status,shipping_status,placed_at,updated_at,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                "QZ2026%06d" % index,
                shop_id,
                buyers[index % len(buyers)],
                round(unit * qty, 2),
                status,
                "已支付" if status not in ("待付款",) else "未支付",
                "已发货" if status in ("已发货", "已完成") else "未发货",
                placed_at,
                stamp,
                "",
            ),
        ).lastrowid
        conn.execute(
            "INSERT INTO order_lines(order_id,product_id,quantity,unit_price) VALUES(?,?,?,?)",
            (order_id, product_id, qty, unit),
        )
    types = ["退货退款", "换货", "物流咨询", "商品咨询", "发票申请"]
    priorities = ["普通", "高", "紧急"]
    for index in range(1, 19):
        state = "处理中" if index % 3 else "待分派"
        conn.execute(
            "INSERT INTO tickets(ticket_no,order_id,shop_id,type,priority,status,title,detail,assignee,source,due_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "TK%05d" % index,
                index,
                1 + index % 2,
                types[index % 5],
                priorities[index % 3],
                state,
                types[index % 5] + "需要跟进",
                "客户反馈：请协助核查并尽快处理。",
                "林晓" if index % 2 else "",
                "订单中心",
                stamp,
                stamp,
                stamp,
            ),
        )
    comments = [
        ("包装完整，设备使用顺畅，单位采购很满意", 5),
        ("物流稍慢，但客服回复很及时", 4),
        ("设备性能不错，安装指导清楚", 5),
        ("收到后发现配件缺少，希望尽快补发", 2),
        ("质量一般，和描述有差异", 2),
        ("外观简洁，会议室使用效果不错", 5),
        ("发票开具很快，服务专业", 5),
        ("连接不稳定，已经联系客服处理", 3),
    ]
    for index in range(1, 41):
        content, rating = comments[index % len(comments)]
        conn.execute(
            "INSERT INTO reviews(shop_id,product_id,reviewer,rating,content,sentiment,confidence,topics,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                1 + index % 2,
                1 + index % 5,
                "顾客%02d" % index,
                rating,
                content,
                "待分析",
                0,
                "",
                stamp,
            ),
        )
    for index in range(1, 8):
        competitor_id = conn.execute(
            "INSERT INTO competitors(name,url,product_id,shop_id,enabled,threshold,created_at) VALUES(?,?,?,?,?,?,?)",
            (
                "竞品店铺%d" % index,
                "https://example.invalid/item/%d" % index,
                index % 5 + 1,
                1 + index % 2,
                1,
                5,
                stamp,
            ),
        ).lastrowid
        base = conn.execute(
            "SELECT price FROM products WHERE id=?", (index % 5 + 1,)
        ).fetchone()[0]
        for day in range(7):
            conn.execute(
                "INSERT INTO price_records(competitor_id,price,recorded_at) VALUES(?,?,?)",
                (
                    competitor_id,
                    round(base * (0.92 + day * 0.012 + index * 0.003), 2),
                    "2026-11-%02d 09:00:00" % (24 + day),
                ),
            )
    campaigns = [
        (
            "年末政企采购节",
            "满减",
            1,
            "2026-12-01",
            "2026-12-20",
            100,
            "进行中",
            "林晓",
            "重点客户专享",
        ),
        (
            "新品体验周",
            "限时折扣",
            2,
            "2026-12-03",
            "2026-12-10",
            0.9,
            "待审核",
            "周宁",
            "新款设备体验活动",
        ),
        (
            "双十二预热",
            "组合优惠",
            1,
            "2026-12-05",
            "2026-12-12",
            50,
            "草稿",
            "林晓",
            "待确认活动范围",
        ),
    ]
    for name, kind, shop, start, end, discount, status, owner, notes in campaigns:
        campaign_id = conn.execute(
            "INSERT INTO campaigns(name,kind,shop_id,starts_at,ends_at,discount,status,owner,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name, kind, shop, start, end, discount, status, owner, notes, stamp),
        ).lastrowid
        conn.execute(
            "INSERT INTO campaign_products(campaign_id,product_id) VALUES(?,?)",
            (campaign_id, 1),
        )
    task_rows = [
        (
            "核查一体机低库存",
            "库存",
            1,
            "inventory",
            3,
            "周宁",
            "高",
            "待处理",
            "重点型号库存已接近安全线",
        ),
        (
            "整理差评问题周报",
            "评论",
            1,
            "review",
            4,
            "林晓",
            "普通",
            "进行中",
            "跟进配件缺失与连接稳定性反馈",
        ),
        (
            "确认新品体验周活动范围",
            "营销",
            2,
            "campaign",
            2,
            "周宁",
            "普通",
            "待处理",
            "审核后同步活动执行计划",
        ),
        (
            "处理退款工单超时提醒",
            "售后",
            1,
            "ticket",
            2,
            "林晓",
            "紧急",
            "进行中",
            "优先联系客户并补充处理记录",
        ),
    ]
    for (
        title,
        category,
        shop,
        source,
        source_id,
        assignee,
        priority,
        status,
        detail,
    ) in task_rows:
        conn.execute(
            "INSERT INTO tasks(title,category,shop_id,source_type,source_id,assignee,priority,status,due_at,detail,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                title,
                category,
                shop,
                source,
                source_id,
                assignee,
                priority,
                status,
                stamp,
                detail,
                stamp,
                stamp,
            ),
        )
    templates = [
        (
            "订单发货通知",
            "订单",
            "shipped",
            "您好，您的订单 {order_no} 已发货，物流单号 {tracking_no}。",
        ),
        (
            "售后受理回复",
            "售后",
            "ticket_created",
            "您好，关于您反馈的 {issue} 已登记，我们会尽快为您核实处理。",
        ),
        (
            "物流进度说明",
            "物流",
            "shipping_query",
            "您好，订单 {order_no} 当前物流状态为 {shipping_status}，感谢您的耐心等待。",
        ),
        (
            "评价感谢回复",
            "评价",
            "positive_review",
            "感谢您对 {product_name} 的认可，祝您工作顺利！",
        ),
    ]
    for name, category, key, content in templates:
        conn.execute(
            "INSERT INTO templates(name,category,trigger_key,content,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (name, category, key, content, 1, stamp, stamp),
        )
    conn.execute(
        "INSERT INTO settings(key,value,updated_at) VALUES(?,?,?)",
        ("company_name", "企政通数字商务运营中心", stamp),
    )
