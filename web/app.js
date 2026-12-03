const API_BASE = window.API_BASE_URL || "http://localhost:8000/api";

const chartInstances = {};

function getOrCreateChart(domId) {
  if (!chartInstances[domId]) {
    const el = document.getElementById(domId);
    if (!el) return null;
    chartInstances[domId] = echarts.init(el);
  }
  return chartInstances[domId];
}

function buildApiUrl(path, params = {}) {
  const cleanBase = API_BASE.replace(/\/+$/, "");
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  const url = new URL(`${cleanBase}${cleanPath}`);

  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  });

  return url.toString();
}

async function apiGet(path, params = {}) {
  const targetUrl = buildApiUrl(path, params);
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 10000);

  try {
    const res = await fetch(targetUrl, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} (${path})`);
    }
    return await res.json();
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error(`요청 시간 초과 (${path})`);
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

function unwrapSettled(result, label) {
  if (result.status === "fulfilled") {
    return { data: result.value, error: null };
  }
  console.warn(`[${label}] 로드 실패:`, result.reason);
  return {
    data: null,
    error: result.reason?.message || `${label} 데이터를 불러오지 못했습니다.`,
  };
}

function hasCollectedValue(val) {
  return val !== null && val !== undefined && val !== "" && !Number.isNaN(Number(val));
}

function formatNumber(val, decimals = 2) {
  if (!hasCollectedValue(val)) return "-";
  const num = Number(val);
  return num.toLocaleString("ko-KR", {
    minimumFractionDigits: Number.isInteger(num) ? 0 : Math.min(decimals, 2),
    maximumFractionDigits: decimals,
  });
}

function formatSigned(val, suffix = "", decimals = 2) {
  if (!hasCollectedValue(val)) return "-";
  const num = Number(val);
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toLocaleString("ko-KR", {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  })}${suffix}`;
}

const RISK_LEVEL_CONFIG = [
  { min: 75, level: "위험", color: "#ef4444", axisStop: 1.0, label: "75점 이상: 위험" },
  { min: 50, level: "주의", color: "#f97316", axisStop: 0.75, label: "50~74점: 주의" },
  { min: 25, level: "보통", color: "#eab308", axisStop: 0.5, label: "25~49점: 보통" },
  { min: 0, level: "안전", color: "#22c55e", axisStop: 0.25, label: "0~24점: 안전" },
];

const GAUGE_AXIS_COLOR_STOPS = [...RISK_LEVEL_CONFIG]
  .reverse()
  .map((item) => [item.axisStop, item.color]);

function getRiskMeta(score, rawLevel) {
  if (!hasCollectedValue(score)) {
    return {
      score: null,
      hasScore: false,
      level: rawLevel || "미산출",
      color: "#71717a",
    };
  }
  const num = Number(score);
  const clamped = Number.isNaN(num) ? 0 : Math.min(100, Math.max(0, num));
  const matched =
    RISK_LEVEL_CONFIG.find((item) => clamped >= item.min) ??
    RISK_LEVEL_CONFIG[RISK_LEVEL_CONFIG.length - 1];

  return {
    score: clamped,
    hasScore: true,
    level: rawLevel || matched.level,
    color: matched.color,
  };
}

function renderRiskLegend() {
  const legendEl = document.getElementById("risk-legend");
  if (!legendEl) return;

  legendEl.innerHTML = RISK_LEVEL_CONFIG.map(
    (item) =>
      `<span style="display:inline-flex;align-items:center;gap:4px;margin-right:10px;">` +
      `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${item.color};"></span>` +
      `<span>${item.label}</span>` +
      `</span>`
  ).join("");
}

function renderAssetsSummary(assetsRes) {
  const el = document.getElementById("assets-summary");
  if (!el) return;

  if (assetsRes.error) {
    el.textContent = `분석 대상 자산: 정보 조회 실패 (${assetsRes.error})`;
    return;
  }

  const payload = assetsRes.data;
  const list = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.data)
    ? payload.data
    : Array.isArray(payload?.assets)
    ? payload.assets
    : [];

  if (list.length === 0) {
    el.textContent = "분석 대상 자산: 등록된 자산 없음";
    return;
  }

  const names = list
    .slice(0, 6)
    .map((a) => a.name || a.ticker || a.symbol)
    .filter(Boolean);
  const extra = list.length > 6 ? ` 외 ${list.length - 6}종목` : "";
  el.textContent = `분석 대상 자산(${list.length}개): ${names.join(", ")}${extra}`;
}

function renderMarketCards(marketTodayRes) {
  const container = document.getElementById("market-cards");
  if (!container) return;

  if (marketTodayRes.error) {
    container.innerHTML = `<div class="meta">시장 지표를 불러오지 못했습니다: ${marketTodayRes.error}</div>`;
    return;
  }

  const rawItems = Array.isArray(marketTodayRes.data?.data)
    ? marketTodayRes.data.data
    : Array.isArray(marketTodayRes.data)
    ? marketTodayRes.data
    : [];

  const items = rawItems;

  if (items.length === 0) {
    container.innerHTML = `<div class="meta">표시할 시장 데이터가 없습니다.</div>`;
    return;
  }

  container.innerHTML = items
    .map((item) => {
      const sym = (item.symbol || "").toLowerCase();
      const hasVal = hasCollectedValue(item.value);
      const valText = hasVal ? formatNumber(item.value) : sym === "nasdaq" ? "미수집" : "N/A";
      const numChange = hasCollectedValue(item.change) ? Number(item.change) : null;
      const numRate = hasCollectedValue(item.change_rate) ? Number(item.change_rate) : null;

      const refNum = numChange !== null ? numChange : numRate;
      let toneClass = "";
      if (hasVal && refNum !== null) {
        if (refNum > 0) toneClass = "is-pos";
        else if (refNum < 0) toneClass = "is-neg";
      }

      const changeText = hasVal && numChange !== null ? formatSigned(numChange) : "-";
      const rateText = hasVal && numRate !== null ? formatSigned(numRate, "%") : "-";
      const unitLabel = item.unit ? ` (${item.unit})` : "";

      return `
        <div class="market-item">
          <div class="market-name">${item.name ?? item.symbol ?? "지표"}${unitLabel}</div>
          <div class="market-val">${valText}</div>
          <div class="market-chg ${toneClass}">전일 대비 ${changeText} (${rateText})</div>
        </div>
      `;
    })
    .join("");
}

function isStrictlyValidScore(raw) {
  if (raw === null || raw === undefined || typeof raw === "boolean") {
    return false;
  }
  if (Array.isArray(raw) || typeof raw === "object") {
    return false;
  }
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    if (trimmed === "") return false;
    const num = Number(trimmed);
    return Number.isFinite(num) && num >= 0 && num <= 100;
  }
  if (typeof raw === "number") {
    return Number.isFinite(raw) && raw >= 0 && raw <= 100;
  }
  return false;
}

function parseStrictScore(raw) {
  if (!isStrictlyValidScore(raw)) return null;
  return typeof raw === "number" ? raw : Number(String(raw).trim());
}

function getUnifiedLevelColors() {
  const cfg = typeof RISK_LEVEL_CONFIG === "object" && RISK_LEVEL_CONFIG ? RISK_LEVEL_CONFIG : {};
  return {
    안전: cfg["안전"]?.color ?? "#22c55e",
    보통: cfg["보통"]?.color ?? "#38bdf8",
    주의: cfg["주의"]?.color ?? "#f59e0b",
    위험: cfg["위험"]?.color ?? "#ef4444",
    미산출: cfg["미산출"]?.color ?? "#71717a",
    오류: cfg["오류"]?.color ?? "#ef4444",
  };
}

function inferRiskLevelFromScore(score) {
  if (score === null || score === undefined) return "미산출";
  if (score >= 75) return "위험";
  if (score >= 50) return "주의";
  if (score >= 25) return "보통";
  return "안전";
}

function resolveRiskPresentation(rawScore, rawLevel) {
  const colors = getUnifiedLevelColors();
  const isBlankOrNull =
    rawScore === null ||
    rawScore === undefined ||
    (typeof rawScore === "string" && rawScore.trim() === "");

  if (isBlankOrNull) {
    const level =
      typeof rawLevel === "string" && rawLevel.trim().length > 0
        ? rawLevel.trim()
        : "미산출";
    return {
      isInvalid: false,
      isUncomputed: level === "미산출",
      score: null,
      level,
      color: colors[level] ?? colors["미산출"],
    };
  }

  const validScore = parseStrictScore(rawScore);
  if (validScore === null) {
    return {
      isInvalid: true,
      isUncomputed: false,
      score: null,
      level: "오류",
      color: colors["오류"],
    };
  }

  const normalizedLevel =
    typeof rawLevel === "string" && rawLevel.trim().length > 0
      ? rawLevel.trim()
      : inferRiskLevelFromScore(validScore);

  return {
    isInvalid: false,
    isUncomputed: false,
    score: validScore,
    level: normalizedLevel,
    color:
      colors[normalizedLevel] ??
      colors[inferRiskLevelFromScore(validScore)] ??
      colors["보통"],
  };
}

function renderGauge(riskTodayRes) {
  const summaryEl = document.getElementById("indicator-summary");
  const chart = getOrCreateChart("gauge-chart");

  if (riskTodayRes.error || !riskTodayRes.data) {
    if (chart) chart.clear();
    if (summaryEl) {
      summaryEl.innerHTML = `<div class="meta">오늘 위험도 데이터를 불러오지 못했습니다.</div>`;
    }
    return;
  }


  const riskToday = riskTodayRes.data;
  const pres = resolveRiskPresentation(riskToday.score, riskToday.level);
  const showNeedle = !pres.isUncomputed && !pres.isInvalid && pres.score !== null;

  if (chart) {
    chart.setOption({
      tooltip: {
        trigger: "item",
        formatter: () => {
          const baseDate = riskToday.date ?? "-";
          const displayScore = showNeedle ? `${formatNumber(pres.score)}점` : "N/A";
          return `기준일: ${baseDate}<br/>종합 위험도: <strong>${displayScore}</strong> (${pres.level})`;
        },
      },
      series: [
        {
          type: "gauge",
          min: 0,
          max: 100,
          startAngle: 210,
          endAngle: -30,
          axisLine: {
            lineStyle: {
              width: 16,
              color:
                Array.isArray(GAUGE_AXIS_COLOR_STOPS) && GAUGE_AXIS_COLOR_STOPS.length > 0
                  ? GAUGE_AXIS_COLOR_STOPS
                  : [
                      [0.25, "#22c55e"],
                      [0.5, "#eab308"],
                      [0.75, "#f97316"],
                      [1.0, "#ef4444"],
                    ],
            },
          },
          axisTick: { lineStyle: { color: "#52525b" } },
          splitLine: { lineStyle: { color: "#71717a" } },
          axisLabel: { color: "#a1a1aa", fontSize: 10 },
          pointer: {
            show: showNeedle,
            length: "62%",
            width: 5,
            itemStyle: { color: "#f4f4f6" },
          },
          anchor: {
            show: showNeedle,
            showAbove: true,
            size: 8,
            itemStyle: { color: "#f4f4f6" },
          },
          detail: {
            valueAnimation: showNeedle,
            offsetCenter: [0, "72%"],
            fontSize: 15,
            lineHeight: 20,
            color: pres.color,
            formatter: showNeedle
              ? `${formatNumber(pres.score)}점
${pres.level}`
              : `N/A
${pres.level}`,
          },
          data: [{ value: showNeedle ? pres.score : null }],
        },
      ],
    });
  }


  if (summaryEl) {
    const ind = riskToday.indicators ?? {};
    const w = riskToday.weights ?? {};
    const fmtScore = (v) => (hasCollectedValue(v) ? `${formatNumber(v)}점` : "-");
    const fmtWeight = (v) => (hasCollectedValue(v) ? `${Math.round(Number(v) * 100)}%` : "-");

    summaryEl.innerHTML = `
      <div>변동성: <strong>${fmtScore(ind.volatility)}</strong> (${fmtWeight(w.volatility)})</div>
      <div>하락률: <strong>${fmtScore(ind.drawdown)}</strong> (${fmtWeight(w.drawdown)})</div>
      <div>이격도: <strong>${fmtScore(ind.ma_gap)}</strong> (${fmtWeight(w.ma_gap)})</div>
      <div>환율: <strong>${fmtScore(ind.fx)}</strong> (${fmtWeight(w.fx)})</div>
    `;
  }
}

function normalizeHistoryRows(rawList, valueKeys = ["score", "value", "close", "price"]) {
  if (!Array.isArray(rawList)) return [];
  return rawList.map((row) => {
    const date = row?.date ?? row?.trade_date ?? row?.dt ?? "";
    let picked = null;
    for (const key of valueKeys) {
      if (row && key in row && row[key] !== undefined && row[key] !== "") {
        picked = row[key];
        break;
      }
    }
    return {
      ...row,
      date,
      score: hasCollectedValue(picked) ? Number(picked) : null,
      value: hasCollectedValue(picked) ? Number(picked) : null,
    };
  });
}

function normalizeRankingPayload(rankingObj) {
  const obj = rankingObj ?? {};
  const rawList = Array.isArray(obj.data)
    ? obj.data
    : Array.isArray(obj.items)
      ? obj.items
      : Array.isArray(obj.rankings)
        ? obj.rankings
        : [];

  const limit = Number(obj.limit ?? obj.top_n) > 0 ? Number(obj.limit ?? obj.top_n) : 10;
  const date = obj.date ?? obj.as_of_date ?? obj.base_date ?? "-";

  const data = rawList.slice(0, limit).map((item, idx) => {
    const rawScore = item?.score ?? item?.risk_score ?? item?.value ?? null;
    return {
      rank: item?.rank ?? idx + 1,
      ticker: item?.ticker ?? item?.symbol ?? item?.code ?? "",
      name: item?.name ?? item?.stock_name ?? item?.title ?? item?.ticker ?? "종목명 미상",
      score: hasCollectedValue(rawScore) ? Number(rawScore) : null,
      level: item?.level ?? item?.risk_level ?? null,
      reason: item?.reason ?? item?.summary ?? item?.description ?? "근거 정보 없음",
    };
  });

  return { date, limit, data };
}

function renderRiskHistoryChart(riskHistoryRes) {
  const chart = getOrCreateChart("history-chart");
  if (!chart) return;

  if (riskHistoryRes.error) {
    chart.clear();
    return;
  }

  const rawSeries = Array.isArray(riskHistoryRes.data?.data)
    ? riskHistoryRes.data.data
    : Array.isArray(riskHistoryRes.data?.items)
      ? riskHistoryRes.data.items
      : [];
  const rows = normalizeHistoryRows(rawSeries, ["score", "risk_score", "value"]);
  if (rows.length === 0) {
    chart.clear();
    return;
  }

  const pointSize = rows.length > 90 ? 0 : 5;

  chart.setOption({
    tooltip: {
      trigger: "axis",
      formatter: (params) => {
        const first = Array.isArray(params) ? params[0] : params;
        if (!first) return "";
        const idx = typeof first.dataIndex === "number" ? first.dataIndex : 0;
        const row = rows[idx] ?? {};
        const scoreText = hasCollectedValue(row.score) ? `${formatNumber(row.score)}점` : "-";
        const level = row.level ?? getRiskMeta(row.score).level;
        return `${row.date ?? first.axisValue}<br/>위험도: <strong>${scoreText}</strong> (${level})`;
      },
    },
    xAxis: {
      type: "category",
      data: rows.map((r) => r.date),
      axisLine: { lineStyle: { color: "#27272d" } },
      axisLabel: { color: "#9ca3af", fontSize: 11, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      min: 0,
      max: 100,
      interval: 25,
      axisLabel: {
        color: "#9ca3af",
        fontSize: 11,
        formatter: "{value}점",
      },
      splitLine: { lineStyle: { color: "#222228" } },
    },
    series: [
      {
        name: "위험도 점수",
        type: "line",
        smooth: false,
        showSymbol: pointSize > 0,
        symbol: "circle",
        symbolSize: pointSize,
        data: rows.map((r) => (hasCollectedValue(r.score) ? Number(r.score) : null)),
        lineStyle: { color: "#38bdf8", width: 2.5 },
        itemStyle: { color: "#38bdf8" },
        areaStyle: { color: "rgba(56, 189, 248, 0.12)" },
      },
    ],
  });
}

function renderLineChart(domId, historyRes, fallbackName, color) {
  const chart = getOrCreateChart(domId);
  if (!chart) return;

  if (!historyRes || historyRes.error) {
    chart.clear();
    return;
  }

  const historyObj = historyRes.data ?? historyRes;
  const rawSeries = Array.isArray(historyObj?.data)
    ? historyObj.data
    : Array.isArray(historyObj?.items)
      ? historyObj.items
      : [];
  const rows = normalizeHistoryRows(rawSeries, ["value", "score", "close", "price"]);
  if (rows.length === 0) {
    chart.clear();
    return;
  }

  const seriesName = historyObj?.name ?? fallbackName;
  const unit = historyObj?.unit ?? "";

  chart.setOption({
    tooltip: {
      trigger: "axis",
      formatter: (params) => {
        const first = Array.isArray(params) ? params[0] : params;
        if (!first) return "";
        const row = rows[first.dataIndex] ?? {};
        const rawVal = row.score ?? row.value ?? first.value;
        const formattedVal = hasCollectedValue(rawVal) ? formatNumber(rawVal) : "-";
        const unitSuffix = unit ? ` ${unit}` : "";
        return `${row.date ?? first.axisValue}<br/>${seriesName}: <strong>${formattedVal}${unitSuffix}</strong>`;
      },
    },
    xAxis: {
      type: "category",
      data: rows.map((r) => r.date),
      axisLine: { lineStyle: { color: "#27272d" } },
      axisLabel: { color: "#9ca3af", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      scale: true,
      axisLabel: {
        color: "#a1a1aa",
        fontSize: 10,
        formatter: (value) => {
          if (value === null || value === undefined || Number.isNaN(Number(value))) {
            return "";
          }
          return Number(value).toLocaleString("ko-KR");
        },
      },
      splitLine: {
        lineStyle: { color: "#27272a" },
      },
    },
    series: [
      {
        name: seriesName,
        type: "line",
        smooth: false,
        symbol: "circle",
        symbolSize: 6,
        data: rows.map((r) => {
          const v = r.score ?? r.value;
          return hasCollectedValue(v) ? Number(v) : null;
        }),
        lineStyle: { color, width: 2.5 },
        itemStyle: { color },
      },
    ],
  });
}

function renderRankingList(listId, metaId, rankingRes) {
  const ul = document.getElementById(listId);
  const metaEl = document.getElementById(metaId);
  if (!ul) return;

  if (rankingRes.error) {
    if (metaEl) metaEl.textContent = "기준일: -";
    ul.innerHTML = `<li class="rank-item meta">순위 데이터를 불러오지 못했습니다: ${rankingRes.error}</li>`;
    return;
  }

  const { date: baseDate, limit, data: rows } = normalizeRankingPayload(rankingRes.data);

  if (metaEl) {
    metaEl.textContent = `기준일: ${baseDate} (${rows.length}/${limit}건)`;
  }

  if (rows.length === 0) {
    ul.innerHTML = `<li class="rank-item meta">표시할 순위 데이터가 없습니다. (기준일: ${baseDate})</li>`;
    return;
  }

  ul.innerHTML = rows
    .map((item, idx) => {
      const rankNum = item.rank ?? idx + 1;
      const ticker = item.ticker ? ` [${item.ticker}]` : "";
      const name = item.name ?? item.ticker ?? "종목명 미상";
      const pres = resolveRiskPresentation(item.score, item.level);
      const scoreText = pres.score !== null ? `${formatNumber(pres.score)}점` : "N/A";
      const levelText = pres.level;
      const badgeColor = pres.color;
      const reasonText = item.reason ?? "근거 정보 없음";

      return `
        <li class="rank-item">
          <div class="rank-top">
            <span>#${rankNum} <strong>${name}</strong><span class="meta">${ticker}</span></span>
            <span>
              <span class="badge" style="color: ${badgeColor}; border-color: ${badgeColor};">${levelText}</span>
              <strong>${scoreText}</strong>
            </span>
          </div>
          <div class="rank-reason">판단 근거: ${reasonText}</div>
        </li>
      `;
    })
    .join("");
}

function bindMarketChartSelector(marketHistoryMap) {
  const selectEl = document.getElementById("market-symbol-select");
  const metaEl = document.getElementById("market-chart-meta");
  if (!selectEl) return;

  const nasdaqOption = Array.from(selectEl.options).find((opt) => opt.value === "nasdaq");
  const nasdaqRes = marketHistoryMap?.nasdaq;
  const nasdaqRows = Array.isArray(nasdaqRes?.data?.data) ? nasdaqRes.data.data : [];
  const hasNasdaqHistory = Boolean(nasdaqRes && !nasdaqRes.error && nasdaqRows.length > 0);

  if (nasdaqOption) {
    nasdaqOption.disabled = !hasNasdaqHistory;
    nasdaqOption.textContent = hasNasdaqHistory ? "NASDAQ" : "NASDAQ (미수집)";
  }

  if (selectEl.value === "nasdaq" && !hasNasdaqHistory) {
    selectEl.value = "kospi";
  }

  const colorMap = {
    kospi: "#34d399",
    usdkrw: "#60a5fa",
    nasdaq: "#c084fc",
  };

  const updateChart = () => {
    const symbol = selectEl.value;
    const selectedRes = marketHistoryMap?.[symbol];
    const selectedObj = selectedRes && !selectedRes.error ? selectedRes.data : null;

    renderLineChart(
      "market-chart",
      selectedRes,
      selectedObj?.name ?? symbol.toUpperCase(),
      colorMap[symbol] ?? "#34d399"
    );

    if (metaEl) {
      if (selectedRes?.error) {
        metaEl.textContent = `데이터 조회 실패: ${selectedRes.error}`;
      } else {
        const start = selectedObj?.start_date ?? "-";
        const end = selectedObj?.end_date ?? "-";
        const unit = selectedObj?.unit ? ` · 단위: ${selectedObj.unit}` : "";
        metaEl.textContent = `기간: ${start} ~ ${end}${unit}`;
      }
    }
  };

  selectEl.addEventListener("change", updateChart);
  updateChart();
}

async function init() {
  const statusEl = document.getElementById("status-text");
  const dateEl = document.getElementById("base-date");

  const results = await Promise.allSettled([
    apiGet("/assets"),
    apiGet("/risk/today"),
    apiGet("/risk/history", { days: 90 }),
    apiGet("/risk/ranking", { type: "etf", order: "asc", limit: 10 }),
    apiGet("/risk/ranking", { type: "stock", order: "desc", limit: 10 }),
    apiGet("/market/today"),
    apiGet("/market/history", { symbol: "vix", days: 90 }),
    apiGet("/market/history", { symbol: "kospi", days: 1095 }),
    apiGet("/market/history", { symbol: "usdkrw", days: 90 }),
    apiGet("/market/history", { symbol: "nasdaq", days: 1095 }),
  ]);

  const assetsRes = unwrapSettled(results[0], "/api/assets");
  const riskTodayRes = unwrapSettled(results[1], "/api/risk/today");
  const riskHistoryRes = unwrapSettled(results[2], "/api/risk/history");
  const etfRankingRes = unwrapSettled(results[3], "/api/risk/ranking (etf)");
  const stockRankingRes = unwrapSettled(results[4], "/api/risk/ranking (stock)");
  const marketTodayRes = unwrapSettled(results[5], "/api/market/today");
  const vixHistoryRes = unwrapSettled(results[6], "/api/market/history (vix)");
  const kospiHistoryRes = unwrapSettled(results[7], "/api/market/history (kospi)");
  const usdkrwHistoryRes = unwrapSettled(results[8], "/api/market/history (usdkrw)");
  const nasdaqHistoryRes = unwrapSettled(results[9], "/api/market/history (nasdaq)");

  const allRes = [
    assetsRes,
    riskTodayRes,
    riskHistoryRes,
    etfRankingRes,
    stockRankingRes,
    marketTodayRes,
    vixHistoryRes,
    kospiHistoryRes,
    usdkrwHistoryRes,
    nasdaqHistoryRes,
  ];
  const failCount = allRes.filter((r) => Boolean(r.error)).length;

  const baseDate =
    riskTodayRes.data?.date ??
    marketTodayRes.data?.data?.[0]?.date ??
    etfRankingRes.data?.date ??
    "-";

  if (dateEl) dateEl.textContent = `기준일: ${baseDate}`;
  if (statusEl) {
    if (failCount === 0) {
      statusEl.textContent = `실시간 API(${API_BASE}) 정상 연동됨`;
    } else if (failCount < allRes.length) {
      statusEl.textContent = `일부 API 응답 오류(${failCount}건) — 가용 데이터 표시 중`;
    } else {
      statusEl.textContent = `API 연결 실패(${API_BASE}) — 백엔드 서버 및 CORS 설정을 확인하세요`;
    }
  }

  renderRiskLegend();
  renderAssetsSummary(assetsRes);
  renderMarketCards(marketTodayRes);
  renderGauge(riskTodayRes);
  renderRiskHistoryChart(riskHistoryRes);
  renderLineChart("vix-chart", vixHistoryRes, "VIX", "#fbbf24");
  bindMarketChartSelector({
    kospi: kospiHistoryRes,
    usdkrw: usdkrwHistoryRes,
    nasdaq: nasdaqHistoryRes,
  });
  renderRankingList("etf-list", "etf-meta", etfRankingRes);
  renderRankingList("stock-list", "stock-meta", stockRankingRes);

  window.addEventListener("resize", () => {
    Object.values(chartInstances).forEach((chart) => {
      if (chart) chart.resize();
    });
  });
}

init();
