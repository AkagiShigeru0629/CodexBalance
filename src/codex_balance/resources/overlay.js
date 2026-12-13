(function () {
  "use strict";

  const ROOT_ID = "codex-balance-overlay-root";
  const DEFAULT_ROUTE_KEY = "__codex_balance_default__";
  const REFRESH_TIMEOUT_MS = 25000;
  const HEARTBEAT_TIMEOUT_MS = 30000;
  const HEARTBEAT_CHECK_MS = 5000;
  const POSITION_MARGIN = 4;
  const MAX_CARD_WIDTH = 282;
  const MAX_CARD_HEIGHT = 204;
  const config = __CODEX_BALANCE_CONFIG__;
  let threadRoutes = config.threadRoutes || {};
  let activeThreadId = null;
  let activeThreadIsPlaceholder = false;
  let lastSnapshot = null;
  let lastResolvedRoute = null;
  let overlayDisabled = false;
  try {
    overlayDisabled = localStorage.getItem("codex-balance-disabled") === "1";
  } catch (_) {
    overlayDisabled = false;
  }
  if (!config.clearDisabled && overlayDisabled) {
    return;
  }
  if (config.clearDisabled) {
    try {
      localStorage.removeItem("codex-balance-disabled");
    } catch (_) {
      // Manual reinjection still proceeds when storage is unavailable.
    }
  }
  const previous = window.__codexBalanceOverlayCleanup;
  if (typeof previous === "function") {
    previous();
  }
  const existing = document.getElementById(ROOT_ID);
  if (existing) {
    existing.remove();
  }

  let cleaned = false;
  let dragging = false;
  let dragOffsetX = 0;
  let dragOffsetY = 0;
  let refreshTimeout = null;
  let threadTimer = null;
  let watchdogTimer = null;
  let lastHostSeenAt = Date.now();

  function makeNode(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined) {
      node.textContent = text;
    }
    return node;
  }

  function readStorage(key) {
    try {
      return localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (_) {
      // The overlay remains usable when storage is unavailable.
    }
  }

  function clampOverlayPosition(left, top) {
    return {
      left: Math.max(
        POSITION_MARGIN,
        Math.min(innerWidth - MAX_CARD_WIDTH, left)
      ),
      top: Math.max(
        POSITION_MARGIN,
        Math.min(innerHeight - MAX_CARD_HEIGHT, top)
      ),
    };
  }

  function formatAmount(item) {
    if (!item || !item.ok || item.total === null || item.total === undefined) {
      return "--";
    }
    const parsed = Number(item.total);
    const value = isFinite(parsed) ? parsed.toFixed(2) : String(item.total);
    const currency = String(item.currency || "CNY").toUpperCase();
    if (currency === "CNY") {
      return "¥" + value;
    }
    if (currency === "USD") {
      return "$" + value;
    }
    if (currency === "EUR") {
      return "€" + value;
    }
    return value + " " + currency;
  }

  function pad2(value) {
    return value < 10 ? "0" + value : String(value);
  }

  function timeText(fetchedAt) {
    const seconds = Number(fetchedAt);
    const date =
      isFinite(seconds) && seconds > 0 ? new Date(seconds * 1000) : new Date();
    return (
      pad2(date.getHours()) +
      ":" +
      pad2(date.getMinutes()) +
      ":" +
      pad2(date.getSeconds())
    );
  }

  const host = document.createElement("div");
  host.id = ROOT_ID;
  host.style.position = "fixed";
  host.style.right = "18px";
  host.style.bottom = "18px";
  host.style.zIndex = "2147482000";
  host.style.contain = "layout style";

  const shadow = host.attachShadow({ mode: "closed" });
  const style = document.createElement("style");
  style.textContent = config.css;
  shadow.appendChild(style);

  const card = makeNode("section", "balance-card");
  card.id = "codex-balance-card";
  card.setAttribute("aria-label", "Codex 余额浮层");

  const header = makeNode("header", "balance-header");
  const title = makeNode("div", "balance-title");
  title.appendChild(makeNode("span", "balance-dot"));
  title.appendChild(makeNode("span", "balance-title-text", "余额监控"));
  const collapsedSummary = makeNode("div", "balance-collapsed-summary");
  const summaryName = makeNode("span", "balance-summary-name");
  summaryName.id = "codex-balance-summary-name";
  const summaryAmount = makeNode("span", "balance-summary-amount");
  summaryAmount.id = "codex-balance-summary-amount";
  collapsedSummary.appendChild(summaryName);
  collapsedSummary.appendChild(summaryAmount);

  const actions = makeNode("div", "balance-actions");
  const refreshButton = makeNode("button", "balance-button", "↻");
  refreshButton.type = "button";
  refreshButton.title = "刷新余额";
  refreshButton.setAttribute("aria-label", "刷新余额");
  const collapseButton = makeNode("button", "balance-button", "−");
  collapseButton.type = "button";
  const closeButton = makeNode("button", "balance-button close", "\u00d7");
  closeButton.type = "button";
  closeButton.title = "退出余额监控";
  closeButton.setAttribute("aria-label", "退出余额监控");
  collapseButton.title = "折叠浮层";
  collapseButton.setAttribute("aria-label", "折叠浮层");
  actions.appendChild(refreshButton);
  actions.appendChild(collapseButton);
  actions.appendChild(closeButton);
  header.appendChild(title);
  header.appendChild(collapsedSummary);
  header.appendChild(actions);

  const body = makeNode("div", "balance-body");
  const primary = makeNode("div", "balance-primary", "--");
  primary.id = "codex-balance-primary";
  const rows = makeNode("div", "balance-rows");
  const status = makeNode("div", "balance-status", "正在读取余额");
  status.id = "codex-balance-status";
  body.appendChild(primary);
  body.appendChild(rows);
  body.appendChild(status);
  card.appendChild(header);
  card.appendChild(body);
  shadow.appendChild(card);

  function normalizeThreadId(value) {
    if (!value || typeof value !== "string") {
      return null;
    }
    let threadId = value;
    const prefixes = ["local:", "client-new-thread:", "codex_", "thread:"];
    for (let index = 0; index < prefixes.length; index += 1) {
      const prefix = prefixes[index];
      if (threadId.indexOf(prefix) === 0) {
        threadId = threadId.slice(prefix.length);
      }
    }
    return threadId || null;
  }

  function hasRoute(threadId) {
    return Boolean(
      threadId && Object.prototype.hasOwnProperty.call(threadRoutes, threadId)
    );
  }

  function defaultRoute() {
    return threadRoutes[DEFAULT_ROUTE_KEY] || null;
  }

  function activeRoute() {
    if (!activeThreadId) {
      const fallbackDefault = defaultRoute();
      if (activeThreadIsPlaceholder && fallbackDefault) {
        return fallbackDefault;
      }
      return lastResolvedRoute || fallbackDefault;
    }
    const route = threadRoutes[activeThreadId] || null;
    if (route) {
      lastResolvedRoute = route;
      return route;
    }
    if (activeThreadIsPlaceholder) {
      return defaultRoute() || lastResolvedRoute;
    }
    return null;
  }

  function activeBalance(snapshot) {
    const providers = Array.isArray(snapshot && snapshot.providers)
      ? snapshot.providers
      : [];
    const route = activeRoute();
    if (route) {
      if (!route.provider_key) {
        return null;
      }
      return (
        providers.find(function (item) {
          return item.provider === route.provider_key;
        }) || null
      );
    }
    if (Object.keys(threadRoutes).length > 0) {
      return null;
    }
    return (
      providers.find(function (item) {
        return item.provider === snapshot.active;
      }) || providers[0]
    );
  }

  function renderSnapshot(snapshot) {
    const providers = Array.isArray(snapshot && snapshot.providers)
      ? snapshot.providers
      : [];
    lastSnapshot = snapshot;
    const active = activeBalance(snapshot);
    const route = activeRoute();
    primary.textContent = formatAmount(active);
    summaryName.textContent = route
      ? route.provider_label || "未知供应商"
      : Object.keys(threadRoutes).length > 0
        ? "未知供应商"
        : active
          ? active.label || active.provider
          : "暂无余额";
    summaryAmount.textContent = formatAmount(active);
    rows.textContent = "";

    const errors = [];
    providers.forEach(function (item) {
      const row = makeNode("div", "balance-row");
      const label = makeNode("span", "balance-label", item.label || item.provider);
      const amount = makeNode("span", "balance-amount", formatAmount(item));
      amount.classList.add(item.ok ? "ok" : "error");
      row.appendChild(label);
      row.appendChild(amount);
      rows.appendChild(row);
      if (!item.ok) {
        errors.push((item.label || item.provider) + "：" + (item.error || "查询失败"));
      }
    });

    if (errors.length > 0) {
      status.textContent = errors.join("；");
      card.dataset.state = "error";
    } else {
      status.textContent =
        timeText(snapshot && snapshot.fetched_at) + " 已刷新";
      card.dataset.state = "ok";
    }
  }

  function renderFailure(message) {
    const route = activeRoute();
    primary.textContent = "--";
    summaryName.textContent = route
      ? route.provider_label || "未知供应商"
      : "余额服务";
    summaryAmount.textContent = "--";
    rows.textContent = "";
    const row = makeNode("div", "balance-row");
    row.appendChild(makeNode("span", "balance-label", "余额服务"));
    const amount = makeNode("span", "balance-amount error", "--");
    row.appendChild(amount);
    rows.appendChild(row);
    status.textContent = timeText(Date.now() / 1000) + " 刷新失败：" + message;
    card.dataset.state = "error";
  }

  function finishRefreshVisual() {
    if (refreshTimeout !== null) {
      clearTimeout(refreshTimeout);
      refreshTimeout = null;
    }
    refreshButton.disabled = false;
    refreshButton.classList.remove("refreshing");
    refreshButton.removeAttribute("aria-busy");
  }

  function requestHostRefresh() {
    refreshButton.disabled = true;
    refreshButton.classList.add("refreshing");
    refreshButton.setAttribute("aria-busy", "true");
    status.textContent = "正在刷新";
    if (typeof window.codexBalanceRefresh !== "function") {
      renderFailure("余额刷新通道不可用");
      finishRefreshVisual();
      return;
    }
    try {
      window.codexBalanceRefresh("manual");
      refreshTimeout = setTimeout(function () {
        refreshTimeout = null;
        finishRefreshVisual();
        renderFailure("请求超时");
      }, REFRESH_TIMEOUT_MS);
    } catch (error) {
      renderFailure(error && error.message ? error.message : "余额刷新失败");
      finishRefreshVisual();
    }
  }

  function heartbeat() {
    lastHostSeenAt = Date.now();
  }

  function checkHostHeartbeat() {
    if (cleaned || Date.now() - lastHostSeenAt <= HEARTBEAT_TIMEOUT_MS) {
      return;
    }
    cleanup();
    host.remove();
  }

  function applySnapshot(snapshot) {
    heartbeat();
    finishRefreshVisual();
    renderSnapshot(snapshot);
  }

  function onCollapse() {
    const collapsed = card.classList.toggle("collapsed");
    collapseButton.textContent = "−";
    collapseButton.title = collapsed ? "展开浮层" : "折叠浮层";
    collapseButton.setAttribute(
      "aria-label",
      collapsed ? "展开浮层" : "折叠浮层"
    );
    writeStorage("codex-balance-collapsed", collapsed ? "1" : "0");
  }

  function onRefresh() {
    requestHostRefresh();
  }

  function onClose() {
    if (typeof window.codexBalanceQuit !== "function") {
      renderFailure("退出通道不可用");
      return;
    }
    try {
      window.codexBalanceQuit("quit");
    } catch (error) {
      renderFailure("退出请求失败");
    }
  }

  function elementIsVisible(element) {
    if (!element || typeof element.getBoundingClientRect !== "function") {
      return false;
    }
    const rect = element.getBoundingClientRect();
    const style =
      typeof window.getComputedStyle === "function"
        ? window.getComputedStyle(element)
        : null;
    return (
      rect.width > 0 &&
      rect.height > 0 &&
      rect.bottom > 0 &&
      rect.top < innerHeight &&
      (!style || style.display !== "none") &&
      (!style || style.visibility !== "hidden") &&
      (!style || style.opacity !== "0")
    );
  }

  function currentThreadId() {
    const selectedThreads = Array.from(
      document.querySelectorAll(
        '[data-app-action-sidebar-thread-selected="true"]'
      )
    );
    const composers = Array.from(
      document.querySelectorAll("[data-above-composer-conversation-id]")
    );
    activeThreadIsPlaceholder = selectedThreads.some(function (node) {
      const value = node.getAttribute("data-app-action-sidebar-thread-id");
      return Boolean(value && value.indexOf("client-new-thread:") >= 0);
    });

    for (let index = selectedThreads.length - 1; index >= 0; index -= 1) {
      const node = selectedThreads[index];
      const threadId = normalizeThreadId(
        node.getAttribute("data-app-action-sidebar-thread-id")
      );
      if (threadId && hasRoute(threadId) && elementIsVisible(node)) {
        return threadId;
      }
    }

    if (activeThreadIsPlaceholder && hasRoute(DEFAULT_ROUTE_KEY)) {
      return null;
    }

    for (let index = composers.length - 1; index >= 0; index -= 1) {
      const node = composers[index];
      const threadId = normalizeThreadId(
        node.getAttribute("data-above-composer-conversation-id")
      );
      if (threadId && hasRoute(threadId) && elementIsVisible(node)) {
        return threadId;
      }
    }

    if (activeThreadIsPlaceholder && !hasRoute(DEFAULT_ROUTE_KEY)) {
      for (let index = composers.length - 1; index >= 0; index -= 1) {
        const threadId = normalizeThreadId(
          composers[index].getAttribute("data-above-composer-conversation-id")
        );
        if (threadId && hasRoute(threadId)) {
          return threadId;
        }
      }
    }

    for (let index = selectedThreads.length - 1; index >= 0; index -= 1) {
      const node = selectedThreads[index];
      const threadId = normalizeThreadId(
        node.getAttribute("data-app-action-sidebar-thread-id")
      );
      if (threadId && elementIsVisible(node)) {
        return threadId;
      }
    }
    return null;
  }

  function updateActiveThread() {
    const threadId = currentThreadId();
    if (threadId === activeThreadId) {
      return;
    }
    activeThreadId = threadId;
    if (lastSnapshot) {
      renderSnapshot(lastSnapshot);
    }
  }

  function applyRoutes(routes) {
    heartbeat();
    threadRoutes = routes && typeof routes === "object" ? routes : {};
    if (lastSnapshot) {
      renderSnapshot(lastSnapshot);
    }
  }

  function onPointerDown(event) {
    if (event.button !== undefined && event.button !== 0) {
      return;
    }
    if (
      event.target &&
      typeof event.target.closest === "function" &&
      event.target.closest(".balance-actions")
    ) {
      return;
    }
    const rect = host.getBoundingClientRect();
    dragging = true;
    dragOffsetX = event.clientX - rect.left;
    dragOffsetY = event.clientY - rect.top;
    if (header.setPointerCapture && event.pointerId !== undefined) {
      header.setPointerCapture(event.pointerId);
    }
  }

  function onPointerMove(event) {
    if (!dragging) {
      return;
    }
    const position = clampOverlayPosition(
      event.clientX - dragOffsetX,
      event.clientY - dragOffsetY
    );
    host.style.left = position.left + "px";
    host.style.top = position.top + "px";
    host.style.right = "auto";
    host.style.bottom = "auto";
  }

  function onPointerUp() {
    if (!dragging) {
      return;
    }
    dragging = false;
    writeStorage(
      "codex-balance-position",
      JSON.stringify({ left: host.style.left, top: host.style.top })
    );
  }

  function onWindowResize() {
    const left = parseFloat(host.style.left);
    const top = parseFloat(host.style.top);
    if (!isFinite(left) || !isFinite(top)) {
      return;
    }
    const position = clampOverlayPosition(left, top);
    host.style.left = position.left + "px";
    host.style.top = position.top + "px";
  }

  function onKeyDown(event) {
    if (event.ctrlKey && event.altKey && event.shiftKey && event.key.toUpperCase() === "B") {
      event.preventDefault();
      writeStorage("codex-balance-disabled", "1");
      cleanup();
      host.remove();
    }
  }

  function cleanup() {
    if (cleaned) {
      return;
    }
    cleaned = true;
    document.removeEventListener("keydown", onKeyDown, true);
    window.removeEventListener("resize", onWindowResize);
    if (window.__codexBalanceOverlayCleanup === cleanup) {
      window.__codexBalanceOverlayCleanup = null;
    }
    if (window.__codexBalanceApplySnapshot === applySnapshot) {
      window.__codexBalanceApplySnapshot = null;
    }
    if (refreshTimeout !== null) {
      clearTimeout(refreshTimeout);
      refreshTimeout = null;
    }
    if (threadTimer !== null) {
      clearInterval(threadTimer);
      threadTimer = null;
    }
    if (window.__codexBalanceApplyRoutes === applyRoutes) {
      window.__codexBalanceApplyRoutes = null;
    }
    if (watchdogTimer !== null) {
      clearInterval(watchdogTimer);
      watchdogTimer = null;
    }
    if (window.__codexBalanceHeartbeat === heartbeat) {
      window.__codexBalanceHeartbeat = null;
    }
  }

  refreshButton.addEventListener("click", onRefresh);
  collapseButton.addEventListener("click", onCollapse);
  closeButton.addEventListener("click", onClose);
  header.addEventListener("pointerdown", onPointerDown);
  window.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", onPointerUp);
  window.addEventListener("resize", onWindowResize);
  document.addEventListener("keydown", onKeyDown, true);

  const savedPosition = readStorage("codex-balance-position");
  if (savedPosition) {
    try {
      const position = JSON.parse(savedPosition);
      const left = parseFloat(position.left);
      const top = parseFloat(position.top);
      if (isFinite(left) && isFinite(top)) {
        const clamped = clampOverlayPosition(left, top);
        host.style.left = clamped.left + "px";
        host.style.top = clamped.top + "px";
        host.style.right = "auto";
        host.style.bottom = "auto";
      }
    } catch (_) {
      // Ignore an invalid saved position.
    }
  }

  if (readStorage("codex-balance-collapsed") === "1") {
    card.classList.add("collapsed");
    collapseButton.textContent = "−";
    collapseButton.title = "展开浮层";
    collapseButton.setAttribute("aria-label", "展开浮层");
  }

  window.__codexBalanceOverlayCleanup = cleanup;
  window.__codexBalanceApplySnapshot = applySnapshot;
  window.__codexBalanceApplyRoutes = applyRoutes;
  window.__codexBalanceHeartbeat = heartbeat;
  document.documentElement.appendChild(host);
  activeThreadId = currentThreadId();
  renderSnapshot(config.initialSnapshot);
  watchdogTimer = setInterval(checkHostHeartbeat, HEARTBEAT_CHECK_MS);
  threadTimer = setInterval(updateActiveThread, 1000);
})();
