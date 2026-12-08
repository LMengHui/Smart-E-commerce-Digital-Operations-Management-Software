const state = {
  user: null,
  token: sessionStorage.getItem("qzt_token") || "",
  page: "dashboard",
  shop: "",
  search: "",
  status: "",
  pageNo: 1,
  alerts: [],
  shops: [],
  timer: null,
};
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) =>
  Array.from(root.querySelectorAll(selector));
const escapeHtml = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ],
  );
const money = (value) =>
  "¥" +
  Number(value || 0).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const number = (value) => Number(value || 0).toLocaleString("zh-CN");
const api = async (path, options = {}) => {
  const response = await fetch("/api" + path, {
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(state.token ? { Authorization: "Bearer " + state.token } : {}),
      ...(options.headers || {}),
    },
    ...options,
  });
  let result = {};
  try {
    result = await response.json();
  } catch (error) {
    throw new Error("服务器返回了无法识别的数据");
  }
  if (!response.ok) throw new Error(result.error || "请求失败");
  return result.data;
};
const queryString = (values) => {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== "" && value !== undefined && value !== null)
      params.set(key, value);
  });
  return params.toString() ? "?" + params.toString() : "";
};
const toast = (message, error = false) => {
  const element = $("#toast");
  element.textContent = message;
  element.classList.toggle("error", error);
  element.classList.add("show");
  clearTimeout(state.timer);
  state.timer = setTimeout(() => element.classList.remove("show"), 2600);
};
const statusTone = (value) =>
  ({
    正常: "green",
    已上架: "green",
    已完成: "green",
    已审核: "green",
    进行中: "blue",
    已发货: "blue",
    待处理: "orange",
    待审核: "orange",
    待分派: "orange",
    待发货: "orange",
    草稿: "gray",
    未上架: "gray",
    已关闭: "gray",
    已取消: "gray",
    下架: "gray",
    停用: "gray",
    负向: "red",
    退款处理中: "red",
    失败: "red",
    待授权: "orange",
    已解决: "green",
  })[value] || "gray";
const badge = (value) =>
  `<span class="status ${statusTone(value)}">${escapeHtml(value || "未设置")}</span>`;
const priority = (value) =>
  `<span class="priority ${escapeHtml(value || "普通")}">${escapeHtml(value || "普通")}</span>`;
const currentShopQuery = () => (state.shop ? { shop_id: state.shop } : {});
const pageHeading = (title, description, actions = "") =>
  `<div class="page-heading"><div><h1>${title}</h1><p>${description}</p></div><div class="heading-actions">${actions}</div></div>`;
const table = (heads, rows) =>
  `<div class="surface table-wrap"><table class="data-table"><thead><tr>${heads.map((item) => `<th>${item}</th>`).join("")}</tr></thead><tbody>${rows || `<tr><td colspan="${heads.length}"><div class="empty">暂无符合条件的数据</div></td></tr>`}</tbody></table></div>`;
const searchRow = (placeholder, filters = "", actions = "") =>
  `<div class="filter-row"><label class="search-box"><input id="table-search" placeholder="${placeholder}" value="${escapeHtml(state.search)}"></label>${filters}<span class="filter-spacer"></span>${actions}</div>`;
const pagination = (data) =>
  `<div class="pagination"><span>共 ${number(data.total)} 条记录</span><div class="page-buttons"><button data-page="${Math.max(1, data.page - 1)}">‹</button><button class="current">${data.page}</button><button data-page="${data.page + 1}" ${data.page * data.size >= data.total ? "disabled" : ""}>›</button></div></div>`;
const wrapTable = (heads, rows, data) =>
  table(heads, rows)
    .replace('class="surface table-wrap"', 'class="surface table-wrap paginated-table"')
    .replace("</table></div>", `</table>${pagination(data)}</div>`);
const optionList = (items, value, label) =>
  items
    .map(
      (item) =>
        `<option value="${escapeHtml(item[value])}">${escapeHtml(item[label])}</option>`,
    )
    .join("");

async function initialize() {
  try {
    const result = await api("/session");
    state.user = result.user;
    showApp();
    await loadShops();
    navigate("dashboard");
  } catch (error) {
    showLogin();
  }
}

function showLogin() {
  $("#login").classList.remove("hidden");
  $("#app").classList.add("hidden");
}
function showApp() {
  $("#login").classList.add("hidden");
  $("#app").classList.remove("hidden");
  $("#user-name").textContent = state.user?.name || "系统管理员";
  $("#top-date").textContent = new Date().toLocaleDateString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
  });
}

async function loadShops() {
  state.shops = await api("/shops");
  $("#shop-filter").innerHTML =
    '<option value="">全部店铺</option>' +
    state.shops
      .map(
        (shop) =>
          `<option value="${shop.id}">${escapeHtml(shop.name)}</option>`,
      )
      .join("");
}

async function navigate(page) {
  state.page = page;
  state.search = "";
  state.status = "";
  state.pageNo = 1;
  $$(".nav-item").forEach((item) =>
    item.classList.toggle("active", item.dataset.page === page),
  );
  const labels = {
    dashboard: "运营总览",
    tasks: "任务看板",
    products: "商品管理",
    inventory: "库存管理",
    orders: "订单中心",
    tickets: "售后工单",
    reviews: "评论分析",
    competitors: "竞品监控",
    campaigns: "营销活动",
    templates: "回复模板",
    reports: "数据报表",
  };
  $("#page-crumb").textContent = labels[page] || "运营总览";
  $("#page-content").innerHTML = '<div class="loading">正在加载运营数据…</div>';
  try {
    const views = {
      dashboard: renderDashboard,
      tasks: renderTasks,
      products: renderProducts,
      inventory: renderInventory,
      orders: renderOrders,
      tickets: renderTickets,
      reviews: renderReviews,
      competitors: renderCompetitors,
      campaigns: renderCampaigns,
      templates: renderTemplates,
      reports: renderReports,
    };
    await (views[page] || renderDashboard)();
  } catch (error) {
    $("#page-content").innerHTML =
      `<div class="surface empty">${escapeHtml(error.message)}<br><button class="button" data-action="reload" style="margin-top:12px">重新加载</button></div>`;
  }
}

async function renderDashboard() {
  const data = await api("/dashboard" + queryString(currentShopQuery()));
  const k = data.kpis;
  const cards = [
    ["今日订单", number(k.orders_today), "按订单创建日期统计", "▣", ""],
    ["运营店铺", number(k.active_shops), "授权正常的店铺数", "▤", "blue"],
    ["今日实收", money(k.revenue_today), "已支付订单金额", "¥", "orange"],
    ["待处理订单", number(k.pending_orders), "待付款与待发货", "↗", "blue"],
    ["待办售后", number(k.open_tickets), "待分派及处理中", "◷", "red"],
    ["库存预警", number(k.low_stock), "低于安全库存阈值", "▦", "orange"],
    ["负向评价", number(k.negative_reviews), "需要运营复核", "☆", "red"],
    ["运营任务", number(k.open_tasks), "待处理及进行中", "▤", "blue"],
  ];
  const alerts = await api("/alerts" + queryString(currentShopQuery()));
  const trend = drawLineChart(data.order_trend || []);
  const max = Math.max(1, ...data.top_products.map((row) => row.revenue));
  $("#page-content").innerHTML =
    pageHeading(
      "运营总览",
      "实时汇总订单、库存、售后和营销执行情况",
      `<button class="button" data-action="refresh">↻ 刷新数据</button><button class="button primary" data-action="create-task">＋ 新建任务</button>`,
    ) +
    `<div class="kpi-grid">${cards.map(([label, value, note, icon, tone]) => `<div class="kpi-card"><div class="kpi-top"><span>${label}</span><span class="kpi-icon ${tone}">${icon}</span></div><div class="kpi-value">${value}</div><div class="kpi-note">${note}</div></div>`).join("")}</div><div class="dashboard-grid"><section class="panel"><div class="panel-head"><h2>近 7 日订单趋势</h2><div class="legend"><span><i></i>订单量</span><span><i class="orange"></i>成交额</span></div></div><div class="panel-body">${trend}</div></section><section class="panel"><div class="panel-head"><h2>运营提醒</h2><button class="text-action" data-action="show-alerts">查看全部 ${alerts.length}</button></div><div class="panel-body alert-list">${
      alerts
        .slice(0, 5)
        .map(
          (alert) =>
            `<div class="alert-row"><span class="alert-marker ${alert.severity === "紧急" ? "red" : ""}"></span><div><strong>${escapeHtml(alert.title)}</strong><p>${escapeHtml(alert.detail)}</p></div><time>${escapeHtml(alert.kind)}</time></div>`,
        )
        .join("") || '<div class="empty">暂无需要处理的提醒</div>'
    }</div></section></div><div class="lower-grid"><section class="panel"><div class="panel-head"><h2>热销商品</h2><small>近 7 日</small></div><div class="panel-body bar-list">${data.top_products.map((item, index) => `<div class="bar-line"><span>${index + 1}. ${escapeHtml(item.name)}</span><span class="bar-track"><i class="bar-fill" style="width:${Math.max(3, (item.revenue / max) * 100)}%"></i></span><span class="bar-value">${number(item.units)} 件</span></div>`).join("") || '<div class="empty">暂无销售数据</div>'}</div></section><section class="panel"><div class="panel-head"><h2>店铺表现</h2><small>近 7 日已支付金额</small></div><div class="panel-body shop-performance">${data.shop_performance.map((shop) => `<div class="shop-tile"><strong>${escapeHtml(shop.name)}</strong><span>${money(shop.revenue)}</span><small>${escapeHtml(shop.platform)} · ${number(shop.orders)} 笔订单</small></div>`).join("")}</div></section></div>`;
  $("#task-count").textContent = number(k.open_tasks);
}

function drawLineChart(data) {
  const width = 680,
    height = 190,
    left = 38,
    right = 15,
    top = 14,
    bottom = 29,
    plotW = width - left - right,
    plotH = height - top - bottom;
  const maxOrder = Math.max(1, ...data.map((item) => item.orders));
  const maxMoney = Math.max(1, ...data.map((item) => item.revenue));
  const x = (index) =>
    left + (data.length < 2 ? plotW / 2 : (index * plotW) / (data.length - 1));
  const y = (value, max) => top + plotH - (value / max) * plotH;
  const orders = data
    .map(
      (item, index) =>
        `${index ? "L" : "M"} ${x(index)} ${y(item.orders, maxOrder)}`,
    )
    .join(" ");
  const revenue = data
    .map(
      (item, index) =>
        `${index ? "L" : "M"} ${x(index)} ${y(item.revenue, maxMoney)}`,
    )
    .join(" ");
  const guides = [0, 0.33, 0.66, 1]
    .map(
      (ratio) =>
        `<line x1="${left}" y1="${top + plotH * ratio}" x2="${width - right}" y2="${top + plotH * ratio}" class="chart-grid"/>`,
    )
    .join("");
  const labels = data
    .map(
      (item, index) =>
        `<text x="${x(index)}" y="${height - 6}" text-anchor="middle" class="chart-label">${escapeHtml(item.day.slice(5))}</text>`,
    )
    .join("");
  return `<svg class="chart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="每日订单和成交额趋势">${guides}<path d="${orders}" fill="none" stroke="#18816b" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/><path d="${revenue}" fill="none" stroke="#d38a48" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="5 4"/>${data.map((item, index) => `<circle cx="${x(index)}" cy="${y(item.orders, maxOrder)}" r="3" fill="#18816b"/>`).join("")}${labels}</svg>`;
}

async function renderProducts() {
  const [data, cats] = await Promise.all([
    api(
      "/products" +
        queryString({
          ...currentShopQuery(),
          q: state.search,
          status: state.status,
          page: state.pageNo,
        }),
    ),
    api("/categories"),
  ]);
  const rows = data.items
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.name)}</span><span class="secondary-cell">${escapeHtml(item.sku)} · ${escapeHtml(item.brand || "未设置品牌")}</span></td><td>${escapeHtml(item.category)}</td><td>${money(item.price)}<span class="secondary-cell">成本 ${money(item.cost)}</span></td><td>${number(item.shop_count)} 家店铺</td><td><span class="inventory-meter"><i class="${item.stock < 20 ? "low" : ""}" style="width:${Math.min(100, (item.stock / Math.max(1, item.stock + 20)) * 100)}%"></i></span>${number(item.stock)}</td><td>${badge(item.status)}</td><td><div class="table-actions"><button class="text-action" data-action="product-detail" data-id="${item.id}">详情</button><button class="text-action" data-action="price-change" data-id="${item.id}">改价</button><button class="text-action" data-action="publish" data-id="${item.id}">上架</button></div></td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "商品管理",
      "维护商品档案、店铺上架状态与基础售价",
      `<button class="button" data-action="pricing-review">毛利分析</button><button class="button" data-action="export-products">⇩ 导出</button><button class="button primary" data-action="create-product">＋ 新建商品</button>`,
    ) +
    searchRow(
      "搜索商品名称、编码或品牌",
      `<select id="status-filter"><option value="">全部状态</option>${["在售", "草稿", "下架"].map((value) => `<option ${state.status === value ? "selected" : ""}>${value}</option>`).join("")}</select><select id="category-filter"><option value="">全部分类</option>${cats.map((item) => `<option>${escapeHtml(item.category)}</option>`).join("")}</select>`,
    ) +
    wrapTable(
      [
        "商品信息",
        "分类",
        "售价 / 成本",
        "已关联店铺",
        "库存合计",
        "状态",
        "操作",
      ],
      rows,
      data,
    );
}

async function renderInventory() {
  const data = await api(
    "/inventory" +
      queryString({
        ...currentShopQuery(),
        q: state.search,
        low: state.status === "low" ? "1" : "",
        page: state.pageNo,
      }),
  );
  const rows = data.items
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.product_name)}</span><span class="secondary-cell">${escapeHtml(item.sku)}</span></td><td>${escapeHtml(item.shop_name)}</td><td>${number(item.available)}</td><td>${number(item.locked)}</td><td>${number(item.threshold)}</td><td>${item.available <= item.threshold ? '<span class="status orange">低库存</span>' : '<span class="status green">正常</span>'}</td><td><button class="text-action" data-action="adjust-stock" data-id="${item.id}" data-shop="${item.shop_id}" data-product="${item.product_id}">调整</button></td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "库存管理",
      "查看多店铺可用库存，记录调整原因与变更流水",
      `<button class="button" data-action="inventory-forecast">补货预测</button><button class="button" data-action="inventory-check">核对库存账务</button><button class="button" data-action="inventory-history">◷ 库存流水</button><button class="button primary" data-action="adjust-stock">＋ 库存调整</button>`,
    ) +
    searchRow(
      "搜索商品名称、编码或店铺",
      `<select id="stock-status"><option value="">全部库存</option><option value="low" ${state.status === "low" ? "selected" : ""}>仅看预警</option></select>`,
    ) +
    wrapTable(
      ["商品", "店铺", "可用库存", "锁定库存", "安全库存", "状态", "操作"],
      rows,
      data,
    );
}

async function renderOrders() {
  const data = await api(
    "/orders" +
      queryString({
        ...currentShopQuery(),
        q: state.search,
        status: state.status,
        page: state.pageNo,
      }),
  );
  const rows = data.items
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.order_no)}</span><span class="secondary-cell">${escapeHtml(item.buyer)}</span></td><td>${escapeHtml(item.shop_name)}</td><td>${escapeHtml(item.product_names || "商品信息")}</td><td>${money(item.amount)}</td><td>${badge(item.status)}</td><td>${escapeHtml(item.placed_at)}</td><td><button class="text-action" data-action="order-detail" data-id="${item.id}">查看</button>${item.status === "已发货" ? `<button class="text-action" data-action="order-next" data-id="${item.id}" data-status="已完成">完成</button>` : ""}</td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "订单中心",
      "集中查看多店铺订单，按业务状态完成处理与跟踪",
      `<button class="button" data-action="fulfillment-batches">发货批次</button><button class="button" data-action="export-orders">⇩ 导出订单</button><button class="button" data-action="refresh">↻ 同步记录</button>`,
    ) +
    searchRow(
      "搜索订单号、客户或店铺",
      `<select id="status-filter"><option value="">全部状态</option>${["待付款", "待发货", "已发货", "已完成", "退款处理中", "已关闭"].map((value) => `<option ${state.status === value ? "selected" : ""}>${value}</option>`).join("")}</select>`,
    ) +
    wrapTable(
      [
        "订单 / 客户",
        "来源店铺",
        "商品",
        "实付金额",
        "订单状态",
        "下单时间",
        "操作",
      ],
      rows,
      data,
    );
}

async function renderTickets() {
  const data = await api(
    "/tickets" +
      queryString({
        ...currentShopQuery(),
        q: state.search,
        status: state.status,
        page: state.pageNo,
      }),
  );
  const rows = data.items
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.ticket_no)}</span><span class="secondary-cell">${escapeHtml(item.title)}</span></td><td>${escapeHtml(item.shop_name)}</td><td>${escapeHtml(item.type)}</td><td>${priority(item.priority)}</td><td>${badge(item.status)}</td><td>${escapeHtml(item.assignee || "待分派")}</td><td><div class="table-actions"><button class="text-action" data-action="ticket-detail" data-id="${item.id}">跟进</button>${!["已解决", "已关闭"].includes(item.status) ? `<button class="text-action" data-action="ticket-assign" data-id="${item.id}">智能分派</button>` : ""}</div></td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "售后工单",
      "按优先级和处理负载分派工单，持续跟踪处理结果",
      `<button class="button" data-action="ticket-sla">SLA 监控</button><button class="button primary" data-action="create-ticket">＋ 新建工单</button>`,
    ) +
    searchRow(
      "搜索工单号、标题或负责人",
      `<select id="status-filter"><option value="">全部状态</option>${["待分派", "处理中", "待客户反馈", "已解决", "已关闭"].map((value) => `<option ${state.status === value ? "selected" : ""}>${value}</option>`).join("")}</select>`,
    ) +
    wrapTable(
      [
        "工单 / 主题",
        "店铺",
        "工单类型",
        "优先级",
        "处理状态",
        "负责人",
        "操作",
      ],
      rows,
      data,
    );
}

async function showTicketSla() {
  const data = await api("/sla/tickets" + queryString(currentShopQuery()));
  const rows = data.items
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.ticket_no)}<span class="secondary-cell">${escapeHtml(item.title || "")}</span></td><td>${escapeHtml(item.shop_name)}</td><td>${escapeHtml(item.assignee || "待分派")}</td><td>${escapeHtml(item.priority)}</td><td>${item.state === "逾期" ? badge("逾期") : item.state === "临近" ? badge("临近") : badge(item.state)}</td><td>${item.remaining_minutes === null ? "—" : item.remaining_minutes < 0 ? "逾期 " + number(Math.abs(item.remaining_minutes)) + " 分钟" : number(item.remaining_minutes) + " 分钟"}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "工单 SLA 监控";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="review-summary"><div class="summary-box"><span>活跃工单</span><strong>${number(data.active)}</strong></div><div class="summary-box"><span>已逾期</span><strong>${number(data.overdue)}</strong></div><div class="summary-box"><span>两小时内到期</span><strong>${number(data.approaching)}</strong></div><div class="summary-box"><span>处理时限</span><strong>4 / 12 / 48</strong><small>紧急 / 高 / 普通（小时）</small></div></div><div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button class="button primary" id="escalate-sla">升级逾期工单</button></div>${table(["工单", "店铺", "负责人", "优先级", "SLA 状态", "剩余时间"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
  $("#escalate-sla").onclick = async () => {
    try {
      const result = await api("/sla/escalate", {
        method: "POST",
        body: JSON.stringify({ minimum_overdue_minutes: 60 }),
      });
      toast(`检查 ${result.examined} 条，升级 ${result.priority_changed} 条`);
      await showTicketSla();
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function renderReviews() {
  const [data, summary] = await Promise.all([
    api(
      "/reviews" +
        queryString({
          ...currentShopQuery(),
          q: state.search,
          sentiment: state.status,
          page: state.pageNo,
        }),
    ),
    api("/reviews/summary"),
  ]);
  const counts = Object.fromEntries(
    summary.distribution.map((item) => [item.sentiment, item.count]),
  );
  const rows = data.items
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.product_name)}</span><span class="secondary-cell">${escapeHtml(item.reviewer)} · ${item.rating} 星</span></td><td><span class="sentiment ${escapeHtml(item.sentiment)}"></span>${escapeHtml(item.sentiment)}</td><td>${number(Math.round(item.confidence * 100))}%</td><td>${escapeHtml(item.topics || "待识别")}</td><td><span class="review-content">${escapeHtml(item.content)}</span></td><td>${item.reviewed ? '<span class="status green">已复核</span>' : '<span class="status orange">待复核</span>'}</td><td>${item.sentiment === "待分析" ? `<button class="text-action" data-action="review-analyze" data-id="${item.id}">分析</button>` : ""}<button class="text-action" data-action="review-mark" data-id="${item.id}">${item.reviewed ? "取消复核" : "确认复核"}</button></td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "评论分析",
      "基于关键词与评分校准的本地情感分类，分析后可人工复核",
      `<button class="button primary" data-action="analyze-reviews">✦ 分析待处理评论</button>`,
    ) +
    `<div class="review-summary"><div class="summary-box"><span>评论总量</span><strong>${number(summary.total)}</strong><small>全部店铺</small></div><div class="summary-box"><span>正向评价</span><strong>${number(counts["正向"] || 0)}</strong><small>评论倾向分类</small></div><div class="summary-box"><span>负向评价</span><strong>${number(counts["负向"] || 0)}</strong><small>建议优先关注</small></div><div class="summary-box"><span>平均评分</span><strong>${Number(summary.average_rating).toFixed(1)}</strong><small>满分 5 星</small></div></div>` +
    searchRow(
      "搜索商品、评价内容或用户",
      `<select id="status-filter"><option value="">全部情感</option>${["正向", "中性", "负向", "待分析"].map((value) => `<option ${state.status === value ? "selected" : ""}>${value}</option>`).join("")}</select>`,
    ) +
    wrapTable(
      [
        "商品 / 用户",
        "情感分类",
        "置信参考",
        "问题主题",
        "评价内容",
        "复核状态",
        "操作",
      ],
      rows,
      data,
    );
}

async function renderCompetitors() {
  const data = await api("/competitors");
  const rows = data
    .map((item) => {
      const diff =
        item.latest_price === null
          ? null
          : Number(item.latest_price) - Number(item.our_price);
      const pct = diff === null ? 0 : (diff / Number(item.our_price)) * 100;
      return `<tr><td><span class="primary-cell">${escapeHtml(item.name)}</span><span class="secondary-cell">${escapeHtml(item.product_name)}</span></td><td>${escapeHtml(item.shop_name)}</td><td>${money(item.our_price)}</td><td>${item.latest_price === null ? "暂无记录" : money(item.latest_price)}</td><td>${pct === 0 ? "—" : `<span class="price-diff ${pct < 0 ? "down" : "up"}">${pct > 0 ? "+" : ""}${pct.toFixed(1)}%</span>`}</td><td>${escapeHtml(item.latest_at || "未采集")}</td><td><div class="table-actions"><button class="text-action" data-action="record-price" data-id="${item.id}">录入价格</button><button class="text-action" data-action="competitor-history" data-id="${item.id}">趋势</button></div></td></tr>`;
    })
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "竞品监控",
      "记录竞品价格并按变化阈值识别价格差异",
      `<button class="button primary" data-action="create-competitor">＋ 添加竞品</button>`,
    ) +
    `<div class="panel" style="margin-bottom:12px"><div class="panel-head"><h2>监控说明</h2><small>当前价格数据由人工录入或导入，不代表已连接外部平台</small></div><div class="panel-body" style="font-size:10px;color:#82908a">系统以本店商品售价为基准计算差异百分比，触发阈值后在列表中提示。定时采集需后续配置合规的数据接口。</div></div>` +
    table(
      [
        "竞品 / 对应商品",
        "关联店铺",
        "本店价格",
        "竞品价格",
        "价格差异",
        "最近记录",
        "操作",
      ],
      rows,
    );
}

async function renderCampaigns() {
  const data = await api(
    "/campaigns" +
      queryString({
        ...currentShopQuery(),
        q: state.search,
        status: state.status,
        page: state.pageNo,
      }),
  );
  const rows = data.items
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.name)}</span><span class="secondary-cell">${escapeHtml(item.kind)} · ${number(item.product_count)} 个商品</span></td><td>${escapeHtml(item.shop_name)}</td><td>${escapeHtml(item.starts_at)} 至 ${escapeHtml(item.ends_at)}</td><td>${Number(item.discount) > 0 ? (Number(item.discount) < 1 ? Number(item.discount) * 10 + "折" : "减 ¥" + item.discount) : "—"}</td><td>${badge(item.status)}</td><td>${escapeHtml(item.owner)}</td><td><div class="table-actions"><button class="text-action" data-action="campaign-pricing" data-id="${item.id}">价格校验</button><button class="text-action" data-action="campaign-detail" data-id="${item.id}">详情</button>${nextCampaignState(item.status) ? `<button class="text-action" data-action="campaign-next" data-id="${item.id}" data-status="${nextCampaignState(item.status)}">${nextCampaignState(item.status)}</button>` : ""}</div></td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "营销活动",
      "维护活动范围、有效期、审核节点与执行记录",
      `<button class="button primary" data-action="create-campaign">＋ 新建活动</button>`,
    ) +
    searchRow(
      "搜索活动名称、类型或负责人",
      `<select id="status-filter"><option value="">全部状态</option>${["草稿", "待审核", "已审核", "进行中", "已结束", "已取消"].map((value) => `<option ${state.status === value ? "selected" : ""}>${value}</option>`).join("")}</select>`,
    ) +
    wrapTable(
      ["活动", "店铺", "活动时间", "优惠参数", "活动状态", "负责人", "操作"],
      rows,
      data,
    );
}

function nextCampaignState(status) {
  return (
    { 草稿: "待审核", 待审核: "已审核", 已审核: "进行中", 进行中: "已结束" }[
      status
    ] || ""
  );
}

async function renderTasks() {
  const data = await api(
    "/tasks" +
      queryString({
        ...currentShopQuery(),
        q: state.search,
        page: state.pageNo,
      }),
  );
  const groups = ["待处理", "进行中", "已完成", "已取消"];
  $("#page-content").innerHTML =
    pageHeading(
      "任务看板",
      "集中跟踪跨商品、订单、库存和营销环节的运营任务",
      `<button class="button" data-action="build-alert-tasks">从预警生成任务</button><button class="button primary" data-action="create-task">＋ 新建任务</button>`,
    ) +
    `<div class="task-board">${groups
      .map(
        (status) =>
          `<section class="task-column"><div class="column-head"><span>${status}</span><span class="column-count">${data.items.filter((item) => item.status === status).length}</span></div>${data.items
            .filter((item) => item.status === status)
            .map(
              (item) =>
                `<article class="task-card"><div>${priority(item.priority)} <span class="secondary-cell" style="display:inline;margin-left:6px">${escapeHtml(item.category)}</span></div><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.detail || "暂无任务说明")}</p><div class="task-meta"><span>${escapeHtml(item.shop_name || "全局")}</span><span>${escapeHtml(item.due_at || "未设置期限")}</span></div><div class="task-footer"><span class="avatar">${escapeHtml(item.assignee.slice(0, 1))}</span><span>${escapeHtml(item.assignee)}</span><span class="filter-spacer"></span>${item.status === "待处理" ? `<button class="text-action" data-action="task-state" data-id="${item.id}" data-status="进行中">开始</button>` : ""}${item.status === "进行中" ? `<button class="text-action" data-action="task-state" data-id="${item.id}" data-status="已完成">完成</button>` : ""}</div></article>`,
            )
            .join("")}</section>`,
      )
      .join("")}</div>`;
}

async function renderTemplates() {
  const [data, messages] = await Promise.all([
    api("/templates" + queryString({ q: state.search })),
    api("/messages"),
  ]);
  const rows = data
    .map(
      (item) =>
        `<tr><td><span class="primary-cell">${escapeHtml(item.name)}</span><span class="secondary-cell">${escapeHtml(item.trigger_key)}</span></td><td>${escapeHtml(item.category)}</td><td><span style="white-space:normal;display:block;max-width:410px;color:#78827d">${escapeHtml(item.content)}</span></td><td>${item.enabled ? badge("启用") : badge("停用")}</td><td><button class="text-action" data-action="use-template" data-id="${item.id}">生成回复</button></td></tr>`,
    )
    .join("");
  const messageRows = messages
    .slice(0, 8)
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.customer)}</td><td>${escapeHtml(item.shop_name)}</td><td style="white-space:normal;min-width:250px">${escapeHtml(item.content)}</td><td>${badge(item.status)}</td><td>${escapeHtml(item.created_at)}</td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "回复模板",
      "维护客服回复场景与变量，生成的消息需要人工发送",
      `<button class="button primary" data-action="create-template">＋ 新建模板</button>`,
    ) +
    table(["模板名称 / 触发场景", "分类", "模板内容", "状态", "操作"], rows) +
    `<div style="height:13px"></div><div class="panel"><div class="panel-head"><h2>待发送消息记录</h2><small>系统仅生成草稿，不会直接向客户发送</small></div>${table(["客户", "店铺", "消息内容", "状态", "创建时间"], messageRows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
}

async function renderReports() {
  const [sales, ops, health] = await Promise.all([
    api("/reports/sales"),
    api("/reports/operations"),
    api("/health"),
  ]);
  const inventoryRows = ops.inventory
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.shop_name)}</td><td>${number(item.sku_count)}</td><td>${number(item.available)}</td><td>${number(item.locked)}</td><td>${number(item.low_count)}</td></tr>`,
    )
    .join("");
  const statusRows = sales.status
    .map(
      (item) =>
        `<div class="bar-line"><span>${escapeHtml(item.status)}</span><span class="bar-track"><i class="bar-fill" style="width:${Math.max(4, (item.count / Math.max(1, sales.totals.order_count)) * 100)}%"></i></span><span class="bar-value">${number(item.count)}</span></div>`,
    )
    .join("");
  const dailyRows = sales.daily
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.day)}</td><td>${number(item.orders)}</td><td>${number(item.paid_orders)}</td><td>${money(item.paid_amount)}</td></tr>`,
    )
    .join("");
  $("#page-content").innerHTML =
    pageHeading(
      "数据报表",
      "汇总销售表现、库存分布和日常运营指标",
      `<button class="button" data-action="backup-database">数据库备份</button><button class="button" data-action="export-report">⇩ 导出报表</button><button class="button" data-action="refresh">↻ 刷新</button>`,
    ) +
    `<div class="review-summary"><div class="summary-box"><span>统计区间订单</span><strong>${number(sales.totals.order_count)}</strong><small>${sales.range.start} 至 ${sales.range.end}</small></div><div class="summary-box"><span>区间实收</span><strong style="font-size:17px">${money(sales.totals.revenue)}</strong><small>仅统计已支付订单</small></div><div class="summary-box"><span>平均客单价</span><strong style="font-size:17px">${money(sales.totals.average_order)}</strong><small>已支付订单均值</small></div><div class="summary-box"><span>库存预警 SKU</span><strong>${number(ops.inventory.reduce((sum, item) => sum + item.low_count, 0))}</strong><small>按店铺库存记录计数</small></div></div><div class="lower-grid"><section class="panel"><div class="panel-head"><h2>订单状态分布</h2></div><div class="panel-body bar-list">${statusRows}</div></section><section class="panel"><div class="panel-head"><h2>店铺库存概况</h2></div>${table(["店铺", "SKU 记录", "可用库存", "锁定库存", "预警项"], inventoryRows).replace('class="surface table-wrap"', 'class="table-wrap"')}</section></div><div style="height:12px"></div><section class="panel"><div class="panel-head"><h2>数据质量检查</h2><span class="status ${health.score >= 90 ? "green" : health.score >= 70 ? "orange" : "red"}">健康评分 ${health.score}</span></div><div class="panel-body alert-list">${
      health.checks
        .filter((item) => !item.healthy)
        .map(
          (item) =>
            `<div class="alert-row"><span class="alert-marker ${item.severity === "严重" ? "red" : ""}"></span><div><strong>${escapeHtml(item.name)} · ${number(item.count)} 项</strong><p>${escapeHtml(item.detail)}</p></div><time>${escapeHtml(item.severity)}</time></div>`,
        )
        .join("") ||
      '<div class="empty" style="padding:20px">数据质量检查全部通过</div>'
    }</div></section><div style="height:12px"></div><section class="panel"><div class="panel-head"><h2>每日销售数据</h2><small>按下单日期汇总</small></div>${table(["日期", "订单量", "已支付订单", "已支付金额"], dailyRows).replace('class="surface table-wrap"', 'class="table-wrap"')}</section>`;
}

function field(name, label, type = "text", options = {}) {
  const id = "field-" + name;
  let input =
    type === "select"
      ? `<select name="${name}" id="${id}" ${options.required ? "required" : ""}>${options.items.map((item) => `<option value="${escapeHtml(item.value ?? item)}">${escapeHtml(item.label ?? item)}</option>`).join("")}</select>`
      : type === "textarea"
        ? `<textarea name="${name}" id="${id}" placeholder="${options.placeholder || ""}" ${options.required ? "required" : ""}></textarea>`
        : `<input name="${name}" id="${id}" type="${type}" ${options.required ? "required" : ""} ${options.step ? `step="${options.step}"` : ""} ${options.min !== undefined ? `min="${options.min}"` : ""} placeholder="${options.placeholder || ""}" ${options.value ? `value="${escapeHtml(options.value)}"` : ""}>`;
  return `<div class="form-field ${options.full ? "full" : ""}"><label for="${id}">${label}${options.required ? " *" : ""}</label>${input}</div>`;
}

function modal(title, content, submitText = "保存") {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML =
    `<form id="modal-form" class="modal-form">${content}<div class="form-actions"><button type="button" class="button close-modal">取消</button><button class="button primary" type="submit">${submitText}</button></div></form>`;
  $("#modal").classList.remove("hidden");
  setTimeout(() => $("#modal input, #modal select")?.focus(), 40);
}
function closeModal() {
  $("#modal").classList.add("hidden");
  $("#modal-body").innerHTML = "";
}
const shopOptions = () =>
  state.shops.map((item) => ({ value: item.id, label: item.name }));
const productOptions = async () => {
  const result = await api("/products?size=100");
  return result.items.map((item) => ({
    value: item.id,
    label: item.sku + " · " + item.name,
  }));
};

async function openCreateProduct() {
  modal(
    "新建商品",
    `<div class="form-grid">${field("sku", "商品编码", "text", { required: true })}${field("name", "商品名称", "text", { required: true })}${field("category", "商品分类", "text", { required: true })}${field("brand", "品牌")}${field("price", "销售价格", "number", { required: true, step: "0.01", min: 0 })}${field("cost", "商品成本", "number", { step: "0.01", min: 0 })}${field("status", "商品状态", "select", { items: ["草稿", "在售", "下架"] })}${field("description", "商品描述", "textarea", { full: true })}</div>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      async (data) =>
        api("/products", { method: "POST", body: JSON.stringify(data) }),
      "商品已创建",
      renderProducts,
    );
  };
}

async function openPriceChange(productId) {
  const product = await api("/products/" + productId);
  modal(
    "调整商品售价",
    `<div class="form-grid"><div class="detail-field full"><small>当前商品</small><strong>${escapeHtml(product.sku)} · ${escapeHtml(product.name)}</strong></div><div class="detail-field"><small>当前售价</small><strong>${money(product.price)}</strong></div><div class="detail-field"><small>最低毛利价（15%）</small><strong>${money(product.cost / 0.85)}</strong></div>${field("new_price", "新售价", "number", { required: true, step: "0.01", min: 0 })}${field("reason", "调价原因", "text", { required: true, full: true })}</div><div class="detail-text">提交后会同步更新本地店铺商品价并保留调价流水。低于最低毛利价的价格将被拒绝。</div>`,
    "保存调价",
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(
      new FormData(event.currentTarget).entries(),
    );
    try {
      await api("/products/" + productId + "/price", {
        method: "POST",
        body: JSON.stringify({
          ...data,
          expected_price: product.price,
          minimum_margin: 0.15,
        }),
      });
      closeModal();
      toast("商品售价已更新并记录调价流水");
      await renderProducts();
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function openAdjustStock(shopId = "", productId = "") {
  const products = await productOptions();
  modal(
    "库存调整",
    `<div class="form-grid">${field("shop_id", "店铺", "select", { required: true, items: shopOptions() })}${field("product_id", "商品", "select", { required: true, items: products })}${field("delta", "变更数量", "number", { required: true, step: "1" })}${field("reason", "变更原因", "select", { required: true, items: ["入库补充", "盘点调整", "损耗报废", "退货入库", "其他"] })}${field("reference", "关联单号", "text", { full: true })}</div>`,
  );
  if (shopId) $("#field-shop_id").value = shopId;
  if (productId) $("#field-product_id").value = productId;
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      async (data) =>
        api("/inventory/adjust", {
          method: "POST",
          body: JSON.stringify(data),
        }),
      "库存调整已记账",
      renderInventory,
    );
  };
}

async function openCreateTask() {
  modal(
    "新建运营任务",
    `<div class="form-grid">${field("title", "任务标题", "text", { required: true, full: true })}${field("category", "任务分类", "select", { items: ["日常运营", "商品", "库存", "订单", "售后", "评论", "竞品", "营销"] })}${field("shop_id", "关联店铺", "select", { items: shopOptions() })}${field("assignee", "负责人", "text", { required: true, value: state.user?.name || "运营组" })}${field("priority", "优先级", "select", { items: ["普通", "高", "紧急"] })}${field("due_at", "截止时间", "datetime-local")}${field("detail", "任务说明", "textarea", { full: true })}</div>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      async (data) =>
        api("/tasks", { method: "POST", body: JSON.stringify(data) }),
      "运营任务已创建",
      () => navigate(state.page),
    );
  };
}

async function openCreateTicket() {
  const orders = await api("/orders?size=100");
  modal(
    "新建售后工单",
    `<div class="form-grid">${field("title", "工单标题", "text", { required: true, full: true })}${field("type", "工单类型", "select", { items: ["退货退款", "换货", "物流咨询", "商品咨询", "发票申请", "其他"] })}${field("priority", "优先级", "select", { items: ["普通", "高", "紧急"] })}${field("shop_id", "店铺", "select", { required: true, items: shopOptions() })}${field("order_id", "关联订单", "select", { items: [{ value: "", label: "不关联订单" }, ...orders.items.map((item) => ({ value: item.id, label: item.order_no + " · " + item.buyer }))] })}${field("due_at", "期望完成时间", "datetime-local")}${field("detail", "问题描述", "textarea", { full: true })}</div>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      async (data) =>
        api("/tickets", { method: "POST", body: JSON.stringify(data) }),
      "售后工单已创建",
      renderTickets,
    );
  };
}

async function openCreateCampaign() {
  const products = await productOptions();
  modal(
    "新建营销活动",
    `<div class="form-grid">${field("name", "活动名称", "text", { required: true, full: true })}${field("kind", "活动类型", "select", { items: ["满减", "限时折扣", "组合优惠", "新品推广", "其他"] })}${field("shop_id", "参与店铺", "select", { required: true, items: shopOptions() })}${field("starts_at", "开始日期", "date", { required: true })}${field("ends_at", "结束日期", "date", { required: true })}${field("discount", "优惠参数", "number", { step: "0.01", min: 0 })}${field("owner", "活动负责人", "text", { required: true, value: state.user?.name || "" })}${field("product_ids", "活动商品", "select", { items: products, full: true })}${field("notes", "活动说明", "textarea", { full: true })}</div><p style="font-size:9px;color:#89938e">当前商品选择器为单选，后续可以扩展为多商品选择。</p>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      async (data) => {
        data.product_ids = data.product_ids ? [data.product_ids] : [];
        return api("/campaigns", {
          method: "POST",
          body: JSON.stringify(data),
        });
      },
      "营销活动已保存为草稿",
      renderCampaigns,
    );
  };
}

function openCreateTemplate() {
  modal(
    "新建回复模板",
    `<div class="form-grid">${field("name", "模板名称", "text", { required: true })}${field("category", "模板分类", "select", { items: ["订单", "售后", "物流", "评价", "商品咨询", "其他"] })}${field("trigger_key", "触发场景", "text", { required: true })}${field("content", "模板内容", "textarea", { required: true, full: true, placeholder: "可使用 {order_no} 等变量" })}</div>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      (data) =>
        api("/templates", { method: "POST", body: JSON.stringify(data) }),
      "回复模板已保存",
      renderTemplates,
    );
  };
}

async function openCreateCompetitor() {
  const products = await productOptions();
  modal(
    "添加竞品监控",
    `<div class="form-grid">${field("name", "竞品名称", "text", { required: true })}${field("url", "商品链接", "url")}${field("product_id", "关联本店商品", "select", { required: true, items: products })}${field("shop_id", "关联店铺", "select", { required: true, items: shopOptions() })}${field("threshold", "价格变动阈值 (%)", "number", { required: true, step: "0.1", min: 0, value: "5" })}</div><p style="font-size:9px;color:#89938e">竞品价格需人工录入或通过合规接口导入。</p>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      (data) =>
        api("/competitors", { method: "POST", body: JSON.stringify(data) }),
      "竞品监控已添加",
      renderCompetitors,
    );
  };
}

async function submitForm(event, action, success, refresh) {
  const button = $("button[type=submit]", event.currentTarget);
  button.disabled = true;
  button.textContent = "处理中…";
  try {
    const data = Object.fromEntries(
      new FormData(event.currentTarget).entries(),
    );
    await action(data);
    closeModal();
    toast(success);
    await refresh();
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
    button.textContent = "保存";
  }
}

async function openUseTemplate(id) {
  const data = await api("/templates");
  const template = data.find((item) => item.id === id);
  if (!template) return;
  const variables = [
    ...template.content.matchAll(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g),
  ].map((item) => item[1]);
  modal(
    "生成客服回复",
    `<div class="form-grid">${field("shop_id", "关联店铺", "select", { required: true, items: shopOptions() })}${field("customer", "客户称呼", "text", { required: true, value: "客户" })}${field("order_id", "订单编号", "number", { min: 1 })}${variables.map((key) => field("var_" + key, key, "text", { required: true, placeholder: "填写 " + key })).join("")}<div class="form-field full"><label>回复预览</label><div class="detail-text" id="template-preview">${escapeHtml(template.content)}</div></div></div>`,
    "生成草稿",
  );
  const updatePreview = () => {
    let content = template.content;
    variables.forEach(
      (key) =>
        (content = content.replaceAll(
          "{" + key + "}",
          $(`[name="var_${key}"]`, $("#modal-form")).value || "{" + key + "}",
        )),
    );
    $("#template-preview").textContent = content;
  };
  $$("#modal-form input").forEach((input) =>
    input.addEventListener("input", updatePreview),
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(
      variables.map((key) => [key, $(`[name="var_${key}"]`).value]),
    );
    const form = Object.fromEntries(
      new FormData(event.currentTarget).entries(),
    );
    await submitForm(
      event,
      () =>
        api("/messages", {
          method: "POST",
          body: JSON.stringify({
            shop_id: form.shop_id,
            customer: form.customer,
            order_id: form.order_id || undefined,
            template_id: id,
            variables: values,
          }),
        }),
      "消息草稿已生成",
      renderTemplates,
    );
  };
}

async function showDetail(title, data) {
  $("#modal-title").textContent = title;
  const entries = Object.entries(data).filter(
    ([key]) =>
      ![
        "lines",
        "tickets",
        "messages",
        "shops",
        "recent_orders",
        "review_summary",
        "products",
        "events",
      ].includes(key),
  );
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-grid">${entries
      .slice(0, 14)
      .map(
        ([key, value]) =>
          `<div class="detail-field"><small>${escapeHtml(keyLabel(key))}</small><strong>${escapeHtml(formatValue(value))}</strong></div>`,
      )
      .join(
        "",
      )}</div>${data.detail ? `<div class="detail-text">${escapeHtml(data.detail)}</div>` : ""}${data.content ? `<div class="detail-text">${escapeHtml(data.content)}</div>` : ""}${data.resolution ? `<div class="detail-text">处理结论：${escapeHtml(data.resolution)}</div>` : ""}${data.lines ? `<h3 style="font-size:11px;margin-top:18px">订单商品</h3>${table(["商品", "编码", "数量", "单价"], data.lines.map((item) => `<tr><td>${escapeHtml(item.product_name)}</td><td>${escapeHtml(item.sku)}</td><td>${number(item.quantity)}</td><td>${money(item.unit_price)}</td></tr>`).join("")).replace('class="surface table-wrap"', 'class="table-wrap"')}` : ""}</div>`;
  $("#modal").classList.remove("hidden");
}

function keyLabel(key) {
  return (
    {
      order_no: "订单编号",
      ticket_no: "工单编号",
      shop_name: "店铺",
      buyer: "客户",
      amount: "订单金额",
      status: "状态",
      payment_status: "支付状态",
      shipping_status: "物流状态",
      placed_at: "下单时间",
      priority: "优先级",
      type: "工单类型",
      assignee: "负责人",
      title: "标题",
      created_at: "创建时间",
      updated_at: "更新时间",
      sentiment: "情感倾向",
      confidence: "置信参考",
      topics: "主题标签",
      rating: "评分",
      price: "售价",
      sku: "商品编码",
      name: "名称",
      category: "分类",
      owner: "负责人",
      starts_at: "开始日期",
      ends_at: "结束日期",
      notes: "备注",
      available: "可用库存",
      threshold: "安全库存",
      delta: "库存变更",
      reason: "变更原因",
    }[key] || key
  );
}
function formatValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number" && Number.isInteger(value))
    return number(value);
  return String(value);
}

async function handleAction(button) {
  const action = button.dataset.action,
    id = Number(button.dataset.id);
  if (action === "refresh" || action === "reload") return navigate(state.page);
  if (action === "create-product") return openCreateProduct();
  if (action === "create-task") return openCreateTask();
  if (action === "create-ticket") return openCreateTicket();
  if (action === "create-campaign") return openCreateCampaign();
  if (action === "create-template") return openCreateTemplate();
  if (action === "create-competitor") return openCreateCompetitor();
  if (action === "adjust-stock")
    return openAdjustStock(button.dataset.shop, button.dataset.product);
  if (action === "product-detail")
    return showDetail("商品详情", await api("/products/" + id));
  if (action === "price-change") return openPriceChange(id);
  if (action === "publish") return publishProduct(id);
  if (action === "order-detail")
    return showDetail("订单详情", await api("/orders/" + id));
  if (action === "order-next") {
    await api("/orders/" + id + "/status", {
      method: "POST",
      body: JSON.stringify({
        status: button.dataset.status,
        note: "运营工作台处理",
      }),
    });
    toast("订单状态已更新");
    return renderOrders();
  }
  if (action === "fulfillment-batches") return showFulfillmentBatches();
  if (action === "create-fulfillment") return openFulfillmentBatch();
  if (action === "ship-batch") return openShipBatch(id);
  if (action === "cancel-batch") {
    await api("/fulfillment/batches/" + id + "/cancel", {
      method: "POST",
      body: JSON.stringify({ reason: "运营工作台取消" }),
    });
    toast("发货批次已取消");
    return showFulfillmentBatches();
  }
  if (action === "ticket-detail") return openTicketDetail(id);
  if (action === "ticket-assign") return smartAssign(id);
  if (action === "ticket-sla") return showTicketSla();
  if (action === "review-analyze") {
    const result = await api("/reviews/" + id + "/analyze", {
      method: "POST",
      body: "{}",
    });
    toast("已分类为 " + result.sentiment);
    return renderReviews();
  }
  if (action === "review-mark") {
    const rows = await api("/reviews?size=100");
    const row = rows.items.find((item) => item.id === id);
    await api("/reviews/" + id + "/reviewed", {
      method: "POST",
      body: JSON.stringify({ reviewed: !row?.reviewed }),
    });
    toast(row?.reviewed ? "已取消复核" : "已标记复核");
    return renderReviews();
  }
  if (action === "analyze-reviews") {
    const result = await api("/reviews/analyze", {
      method: "POST",
      body: JSON.stringify({ limit: 500 }),
    });
    toast(`已分析 ${result.processed} 条评论，其中负向 ${result.negative} 条`);
    return renderReviews();
  }
  if (action === "record-price") return recordCompetitorPrice(id);
  if (action === "competitor-history") return showCompetitorHistory(id);
  if (action === "campaign-detail")
    return showDetail("活动详情", await api("/campaigns/" + id));
  if (action === "campaign-pricing") return showCampaignPricing(id);
  if (action === "campaign-next") {
    await api("/campaigns/" + id + "/status", {
      method: "POST",
      body: JSON.stringify({ status: button.dataset.status }),
    });
    toast("活动已更新为" + button.dataset.status);
    return renderCampaigns();
  }
  if (action === "task-state") {
    await api("/tasks/" + id, {
      method: "PATCH",
      body: JSON.stringify({ status: button.dataset.status }),
    });
    toast("任务状态已更新");
    return renderTasks();
  }
  if (action === "use-template") return openUseTemplate(id);
  if (action === "show-alerts") return showAlerts();
  if (action === "inventory-history") return showInventoryHistory();
  if (action === "inventory-check") return showInventoryCheck();
  if (action === "inventory-forecast") return showInventoryForecast();
  if (action === "pricing-review") return showPricingReview();
  if (action === "build-alert-tasks") {
    const result = await api("/workflows/alert-tasks", {
      method: "POST",
      body: "{}",
    });
    toast(`检查 ${result.examined} 项，当前活跃任务 ${result.active_tasks} 项`);
    return navigate("tasks");
  }
  if (action === "backup-database") {
    const result = await api("/backups", { method: "POST", body: "{}" });
    toast(`数据库备份完成，文件大小 ${number(result.bytes)} 字节`);
    return;
  }
  if (action.startsWith("export-")) return exportData(action);
}

async function publishProduct(id) {
  const checks = state.shops
    .filter((shop) => shop.status === "正常")
    .map(
      (shop) =>
        `<label style="display:flex;align-items:center;gap:8px;padding:9px 0;font-size:11px"><input type="checkbox" name="shop_ids" value="${shop.id}" checked>${escapeHtml(shop.name)} <span style="color:#939d98">${escapeHtml(shop.platform)}</span></label>`,
    )
    .join("");
  modal(
    "选择上架店铺",
    `<div class="form-field">${checks || "暂无可用店铺"}</div><p style="font-size:9px;color:#89938e">此操作更新本地店铺上架记录，不会调用外部平台。</p>`,
    "确认上架",
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    const shop_ids = $$(
      "input[name=shop_ids]:checked",
      event.currentTarget,
    ).map((item) => Number(item.value));
    const result = await api("/products/" + id + "/publish", {
      method: "POST",
      body: JSON.stringify({ shop_ids }),
    });
    closeModal();
    toast("已处理 " + result.filter((item) => item.success).length + " 家店铺");
    return renderProducts();
  };
}

async function smartAssign(id) {
  const result = await api("/tickets/" + id + "/recommend");
  modal(
    "工单智能分派建议",
    `<div class="detail-text" style="margin-top:0"><strong>推荐处理人：${escapeHtml(result.assignee)}</strong><br>${escapeHtml(result.reason)}<br>当前待处理工单：${number(result.active_load)}</div><div class="bar-list" style="margin-top:14px">${result.candidates.map((item) => `<div class="bar-line"><span>${escapeHtml(item.name)}</span><span class="bar-track"><i class="bar-fill" style="width:${Math.max(5, 100 - item.score * 8)}%"></i></span><span class="bar-value">${number(item.open_tickets)} 单</span></div>`).join("")}</div><div class="form-actions"><button type="button" class="button close-modal">取消</button><button type="button" class="button primary" id="confirm-assign">分派给 ${escapeHtml(result.assignee)}</button></div>`,
  );
  $("#modal-form").onsubmit = (event) => event.preventDefault();
  $("#confirm-assign").onclick = async () => {
    await api("/tickets/" + id + "/assign", {
      method: "POST",
      body: JSON.stringify({ assignee: result.assignee, automatic: true }),
    });
    closeModal();
    toast("工单已分派给 " + result.assignee);
    renderTickets();
  };
}

async function openTicketDetail(id) {
  const page = await api("/tickets?size=100");
  const ticket = page.items.find((item) => item.id === id);
  if (!ticket) return;
  const events = await api("/tickets/" + id + "/history");
  $("#modal-title").textContent = "工单处理详情";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-grid"><div class="detail-field"><small>工单编号</small><strong>${escapeHtml(ticket.ticket_no)}</strong></div><div class="detail-field"><small>优先级 / 状态</small><strong>${escapeHtml(ticket.priority)} · ${escapeHtml(ticket.status)}</strong></div><div class="detail-field"><small>店铺 / 负责人</small><strong>${escapeHtml(ticket.shop_name)} · ${escapeHtml(ticket.assignee || "待分派")}</strong></div><div class="detail-field"><small>工单类型</small><strong>${escapeHtml(ticket.type)}</strong></div></div><div class="detail-text">${escapeHtml(ticket.detail || "暂无问题描述")}</div><div class="bar-list" style="margin-top:13px">${events.map((item) => `<div class="alert-row"><span class="alert-marker green"></span><div><strong>${escapeHtml(item.event)} · ${escapeHtml(item.actor)}</strong><p>${escapeHtml(item.detail)}</p></div><time>${escapeHtml(item.created_at)}</time></div>`).join("")}</div><form id="ticket-update" class="modal-form" style="padding:14px 0 0"><div class="form-grid">${field("status", "处理状态", "select", { items: ["处理中", "待客户反馈", "已解决", "已关闭"] })}${field("resolution", "处理结论", "textarea", { full: true, placeholder: "解决工单时必填" })}</div><div class="form-actions"><button class="button primary">保存跟进</button></div></form></div>`;
  $("#modal").classList.remove("hidden");
  $("#ticket-update [name=status]").value = ticket.status;
  $("#ticket-update").onsubmit = async (event) => {
    event.preventDefault();
    try {
      await api("/tickets/" + id, {
        method: "PATCH",
        body: JSON.stringify(
          Object.fromEntries(new FormData(event.currentTarget).entries()),
        ),
      });
      closeModal();
      toast("工单跟进已保存");
      renderTickets();
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function recordCompetitorPrice(id) {
  modal(
    "录入竞品价格",
    `<div class="form-grid">${field("price", "当前价格", "number", { required: true, step: "0.01", min: 0 })}</div><p style="font-size:9px;color:#89938e">记录将保存在价格历史中，并按阈值计算与本店售价的差异。</p>`,
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    await submitForm(
      event,
      (data) =>
        api("/competitors/" + id + "/price", {
          method: "POST",
          body: JSON.stringify(data),
        }),
      "竞品价格已记录",
      renderCompetitors,
    );
  };
}

async function showCompetitorHistory(id) {
  const data = await api("/competitors/" + id + "/history");
  const rows = data.records
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.recorded_at)}</td><td>${money(item.price)}</td><td>${money(item.difference)}</td><td>${item.difference_percent.toFixed(1)}%</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "竞品价格历史";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-text">关联商品本店价格：${money(data.our_price)}</div>${table(["记录时间", "竞品价格", "价差", "差异率"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
}

async function showInventoryHistory() {
  const data = await api("/inventory/history?size=80");
  const rows = data.items
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.created_at)}</td><td>${escapeHtml(item.product_name)}</td><td>${escapeHtml(item.shop_name)}</td><td>${item.delta > 0 ? "+" : ""}${item.delta}</td><td>${escapeHtml(item.reason)}</td><td>${escapeHtml(item.actor)}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "库存变更流水";
  $("#modal-body").innerHTML =
    `<div class="modal-detail">${table(["发生时间", "商品", "店铺", "数量变化", "原因", "操作人"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
}

async function showInventoryCheck() {
  const result = await api(
    "/workflows/inventory-check" + queryString(currentShopQuery()),
  );
  const rows = result.records
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.shop_name)}</td><td>${escapeHtml(item.product_name)}<span class="secondary-cell">${escapeHtml(item.sku)}</span></td><td>${number(item.available)}</td><td>${number(item.trace_balance)}</td><td>${item.reconciled ? badge("一致") : badge("异常")}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "库存账务核对";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-text" style="margin-top:0">已核对 ${number(result.total)} 条记录，其中 ${number(result.balanced)} 条一致，${number(result.unbalanced)} 条存在差异。</div>${table(["店铺", "商品", "当前可用量", "流水净变动", "核对结果"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
}

async function showInventoryForecast() {
  const data = await api(
    "/inventory/forecast" + queryString(currentShopQuery()),
  );
  const rows = data.items
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.product_name)}<span class="secondary-cell">${escapeHtml(item.sku)} · ${escapeHtml(item.shop_name)}</span></td><td>${number(item.available)}</td><td>${item.daily_rate ? number(item.daily_rate) + " 件/日" : "暂无销量"}</td><td>${item.estimated_days_cover === null ? "—" : number(item.estimated_days_cover) + " 天"}</td><td>${number(item.recommended_replenishment)}</td><td>${badge(item.risk)}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "库存补货预测";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-text" style="margin-top:0">近 28 日移动加权销量预测，采购提前期 ${number(data.lead_days)} 天、缓冲 ${number(data.buffer_days)} 天。建议补货总量 ${number(data.recommended_units)} 件。</div><div style="display:flex;justify-content:flex-end;margin:10px 0"><button class="button primary" id="make-replenishment-tasks">生成补货任务</button></div>${table(["商品 / 店铺", "可用量", "日均销量", "库存覆盖", "建议补货", "风险"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
  $("#make-replenishment-tasks").onclick = async () => {
    try {
      const result = await api(
        "/inventory/forecast/tasks" + queryString(currentShopQuery()),
        { method: "POST", body: JSON.stringify({ minimum_quantity: 1 }) },
      );
      toast(
        `检查 ${result.examined} 个 SKU，生成或保留 ${result.created_or_active} 项任务`,
      );
      await navigate("tasks");
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function showPricingReview() {
  const data = await api("/pricing" + queryString(currentShopQuery()));
  const rows = data.products
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.name)}<span class="secondary-cell">${escapeHtml(item.sku)}</span></td><td>${money(item.current_price)}</td><td>${money(item.cost)}</td><td>${(item.current_margin * 100).toFixed(1)}%</td><td>${item.competitor_median_price === null ? "—" : money(item.competitor_median_price)}</td><td>${money(item.suggested_price)}</td><td>${item.reasons.map(escapeHtml).join("；")}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "商品毛利与竞价分析";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-text" style="margin-top:0">分析 ${number(data.total_products)} 个商品，${number(data.warning_count)} 项建议复核；组合平均毛利 ${(data.average_margin * 100).toFixed(1)}%，当前库存成本额 ${money(data.inventory_cost_value)}。价格建议仅供运营决策，不会自动改价。</div><div style="display:flex;justify-content:flex-end;margin:10px 0"><button class="button primary" id="create-pricing-tasks">生成定价复核任务</button></div>${table(["商品", "当前价", "成本", "当前毛利", "竞品中位价", "建议价", "依据"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
  $("#create-pricing-tasks").onclick = async () => {
    try {
      const result = await api(
        "/pricing/tasks" + queryString(currentShopQuery()),
        {
          method: "POST",
          body: JSON.stringify({ minimum_margin: 0.15 }),
        },
      );
      toast(
        `分析 ${result.examined} 项，生成或保留 ${result.created_or_active} 项任务`,
      );
      await navigate("tasks");
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function showCampaignPricing(campaignId) {
  const data = await api("/campaigns/" + campaignId + "/pricing");
  const rows = data.products
    .map(
      (item) =>
        `<tr><td>${escapeHtml(item.name)}<span class="secondary-cell">${escapeHtml(item.sku)}</span></td><td>${money(item.current_price)}</td><td>${money(item.campaign_price)}</td><td>${money(item.unit_profit)}</td><td>${(item.gross_margin * 100).toFixed(1)}%</td><td>${item.passes_margin_rule ? badge("通过") : badge("毛利风险")}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "活动价格校验：" + data.campaign_name;
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div class="detail-text" style="margin-top:0">${data.ready_for_review ? "当前活动价格通过最低毛利率规则。" : `发现 ${number(data.margin_violations)} 个商品低于毛利底线，建议调整优惠后再提交审核。`}</div>${table(["商品", "日常售价", "活动价", "单件毛利", "活动毛利", "校验"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
}

async function openFulfillmentBatch() {
  const defaultShop = state.shop || state.shops[0]?.id || "";
  modal(
    "创建发货批次",
    `<div class="form-grid"><div class="form-field full"><label for="batch-shop">发货店铺</label><select id="batch-shop" name="shop_id">${shopOptions()
      .map(
        (option) =>
          `<option value="${option.value}" ${String(option.value) === String(defaultShop) ? "selected" : ""}>${escapeHtml(option.label)}</option>`,
      )
      .join(
        "",
      )}</select></div><div class="form-field full"><label>待发货订单</label><div id="batch-order-list" class="detail-text">正在读取可发货订单…</div></div></div>`,
    "创建拣货批次",
  );
  const list = async () => {
    const result = await api(
      "/fulfillment" + queryString({ shop_id: $("#batch-shop").value }),
    );
    const target = $("#batch-order-list");
    target.innerHTML = result.ready_orders.length
      ? result.ready_orders
          .map(
            (order) =>
              `<label style="display:flex;align-items:center;gap:8px;padding:6px 0"><input type="checkbox" name="order_ids" value="${order.id}"><span><strong>${escapeHtml(order.order_no)}</strong><span class="secondary-cell">${escapeHtml(order.buyer)} · ${money(order.amount)}</span></span></label>`,
          )
          .join("")
      : "当前店铺没有可拣货订单";
  };
  $("#batch-shop").addEventListener("change", () => {
    list().catch((error) => toast(error.message, true));
  });
  await list();
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    const selected = $$(
      'input[name="order_ids"]:checked',
      event.currentTarget,
    ).map((input) => Number(input.value));
    try {
      await api("/fulfillment/batches", {
        method: "POST",
        body: JSON.stringify({
          shop_id: Number($("#batch-shop").value),
          order_ids: selected,
        }),
      });
      closeModal();
      toast("发货批次已创建");
      await showFulfillmentBatches();
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function showFulfillmentBatches() {
  const data = await api(
    "/fulfillment/batches" + queryString(currentShopQuery()),
  );
  const rows = data
    .map(
      (batch) =>
        `<tr><td><span class="primary-cell">${escapeHtml(batch.batch_no)}</span><span class="secondary-cell">${escapeHtml(batch.shop_name)}</span></td><td>${number(batch.order_count)}</td><td>${badge(batch.status)}</td><td>${escapeHtml(batch.carrier || "—")}</td><td>${escapeHtml(batch.tracking_no || "—")}</td><td>${escapeHtml(batch.created_at)}</td><td>${batch.status === "待拣货" ? `<button class="text-action" data-batch-ship="${batch.id}">确认发货</button><button class="text-action red" data-batch-cancel="${batch.id}">取消</button>` : `<button class="text-action" data-batch-detail="${batch.id}">查看</button>`}</td></tr>`,
    )
    .join("");
  $("#modal-title").textContent = "发货批次";
  $("#modal-body").innerHTML =
    `<div class="modal-detail"><div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button class="button primary" id="new-fulfillment-batch">＋ 创建拣货批次</button></div>${table(["批次 / 店铺", "订单数", "状态", "物流公司", "物流单号", "创建时间", "操作"], rows).replace('class="surface table-wrap"', 'class="table-wrap"')}</div>`;
  $("#modal").classList.remove("hidden");
  $("#new-fulfillment-batch").onclick = () =>
    openFulfillmentBatch().catch((error) => toast(error.message, true));
  $$("[data-batch-ship]", $("#modal-body")).forEach((button) => {
    button.onclick = () =>
      openShipBatch(Number(button.dataset.batchShip)).catch((error) =>
        toast(error.message, true),
      );
  });
  $$("[data-batch-cancel]", $("#modal-body")).forEach((button) => {
    button.onclick = async () => {
      try {
        await api(
          "/fulfillment/batches/" + button.dataset.batchCancel + "/cancel",
          {
            method: "POST",
            body: JSON.stringify({ reason: "运营工作台取消" }),
          },
        );
        toast("发货批次已取消");
        await showFulfillmentBatches();
      } catch (error) {
        toast(error.message, true);
      }
    };
  });
  $$("[data-batch-detail]", $("#modal-body")).forEach((button) => {
    button.onclick = async () => {
      const detail = await api(
        "/fulfillment/batches/" + button.dataset.batchDetail,
      );
      await showDetail("发货批次详情", detail);
    };
  });
}

async function openShipBatch(batchId) {
  modal(
    "确认批次发货",
    `<div class="form-grid">${field("carrier", "物流公司", "text", { required: true })}${field("tracking_no", "物流单号", "text", { required: true })}</div><div class="detail-text">确认后会按批次商品数量扣减对应店铺库存，订单进入已发货状态。</div>`,
    "确认发货",
  );
  $("#modal-form").onsubmit = async (event) => {
    event.preventDefault();
    try {
      await api("/fulfillment/batches/" + batchId + "/ship", {
        method: "POST",
        body: JSON.stringify(
          Object.fromEntries(new FormData(event.currentTarget).entries()),
        ),
      });
      closeModal();
      toast("批次发货成功，库存流水已更新");
      await renderOrders();
    } catch (error) {
      toast(error.message, true);
    }
  };
}

async function showAlerts() {
  const data = await api("/alerts" + queryString(currentShopQuery()));
  modal(
    "运营提醒",
    `<div class="alert-list">${data.map((item) => `<div class="alert-row"><span class="alert-marker ${item.severity === "紧急" ? "red" : ""}"></span><div><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.detail)}</p></div><time>${escapeHtml(item.kind)}</time></div>`).join("") || '<div class="empty">暂无运营提醒</div>'}</div>`,
  );
}

async function exportData(action) {
  let rows = [],
    headers = [],
    filename = "企政通运营数据.csv";
  if (action === "export-products") {
    const data = await api("/products?size=100");
    headers = ["商品编码", "商品名称", "分类", "售价", "成本", "状态", "库存"];
    rows = data.items.map((item) => [
      item.sku,
      item.name,
      item.category,
      item.price,
      item.cost,
      item.status,
      item.stock,
    ]);
    filename = "商品档案.csv";
  }
  if (action === "export-orders") {
    const data = await api("/orders?size=100");
    headers = ["订单编号", "店铺", "客户", "金额", "状态", "下单时间"];
    rows = data.items.map((item) => [
      item.order_no,
      item.shop_name,
      item.buyer,
      item.amount,
      item.status,
      item.placed_at,
    ]);
    filename = "订单列表.csv";
  }
  if (action === "export-report") {
    const data = await api("/reports/sales");
    headers = ["日期", "订单量", "已支付订单", "已支付金额"];
    rows = data.daily.map((item) => [
      item.day,
      item.orders,
      item.paid_orders,
      item.paid_amount,
    ]);
    filename = "销售报表.csv";
  }
  const quote = (value) =>
    '"' +
    String(value ?? "")
      .replace(/[\r\n]/g, " ")
      .replace(/"/g, '""') +
    '"';
  const content =
    "\ufeff" +
    [headers, ...rows].map((row) => row.map(quote).join(",")).join("\r\n");
  if (window.pywebview?.api?.save_csv) {
    const path = await window.pywebview.api.save_csv(filename, content);
    toast(path ? "文件已保存：" + path : "已取消导出");
    return;
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([content], { type: "text/csv;charset=utf-8" }),
  );
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
  toast("数据已导出，请在浏览器下载列表中查看");
}

$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.currentTarget).entries());
  $("#login-error").textContent = "";
  try {
    const result = await api("/login", {
      method: "POST",
      body: JSON.stringify(data),
    });
    state.token = result.token;
    sessionStorage.setItem("qzt_token", result.token);
    state.user = result.user;
    showApp();
    await loadShops();
    navigate("dashboard");
  } catch (error) {
    $("#login-error").textContent = error.message;
  }
});
$("#logout").addEventListener("click", async () => {
  await api("/logout", { method: "POST", body: "{}" });
  state.token = "";
  sessionStorage.removeItem("qzt_token");
  state.user = null;
  showLogin();
});
$("#navigation").addEventListener("click", (event) => {
  const item = event.target.closest("[data-page]");
  if (item) navigate(item.dataset.page);
});
$("#page-content").addEventListener("click", (event) => {
  const button = event.target.closest("[data-action],[data-page]");
  if (!button) return;
  if (button.dataset.page) return navigate(button.dataset.page);
  handleAction(button).catch((error) => toast(error.message, true));
});
$("#page-content").addEventListener("change", (event) => {
  if (
    event.target.id === "status-filter" ||
    event.target.id === "category-filter" ||
    event.target.id === "stock-status"
  ) {
    state.status =
      event.target.id === "stock-status"
        ? event.target.value
        : event.target.value;
    state.pageNo = 1;
    navigateSamePage();
  }
});
$("#page-content").addEventListener("keydown", (event) => {
  if (event.target.id === "table-search" && event.key === "Enter") {
    state.search = event.target.value;
    state.pageNo = 1;
    navigateSamePage();
  }
});
$("#page-content").addEventListener("input", (event) => {
  if (event.target.id === "table-search") {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => {
      state.search = event.target.value;
      state.pageNo = 1;
      navigateSamePage();
    }, 350);
  }
});
$("#page-content").addEventListener("click", (event) => {
  const button = event.target.closest("[data-page]");
  if (button) {
    state.pageNo = Number(button.dataset.page);
    navigateSamePage();
  }
});
$("#shop-filter").addEventListener("change", (event) => {
  state.shop = event.target.value;
  navigateSamePage();
});
$("#alerts-button").addEventListener("click", () =>
  showAlerts().catch((error) => toast(error.message, true)),
);
$("#modal").addEventListener("click", (event) => {
  if (event.target.id === "modal" || event.target.closest(".close-modal"))
    closeModal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeModal();
});
function navigateSamePage() {
  const page = state.page;
  const active = $(".nav-item.active");
  if (active) active.classList.remove("active");
  const item = $(`.nav-item[data-page="${page}"]`);
  item?.classList.add("active");
  const labels = {
    dashboard: "运营总览",
    tasks: "任务看板",
    products: "商品管理",
    inventory: "库存管理",
    orders: "订单中心",
    tickets: "售后工单",
    reviews: "评论分析",
    competitors: "竞品监控",
    campaigns: "营销活动",
    templates: "回复模板",
    reports: "数据报表",
  };
  $("#page-crumb").textContent = labels[page] || "运营总览";
  const views = {
    dashboard: renderDashboard,
    tasks: renderTasks,
    products: renderProducts,
    inventory: renderInventory,
    orders: renderOrders,
    tickets: renderTickets,
    reviews: renderReviews,
    competitors: renderCompetitors,
    campaigns: renderCampaigns,
    templates: renderTemplates,
    reports: renderReports,
  };
  (views[page] || renderDashboard)().catch((error) =>
    toast(error.message, true),
  );
}
initialize();
