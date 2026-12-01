const USE_MOCK = true;
const API_BASE = "http://localhost:8000/api";

const chartInstances = {};

function getOrCreateChart(domId) {
  if (!chartInstances[domId]) {
    const el = document.getElementById(domId);
    chartInstances[domId] = echarts.init(el);
  }
  return chartInstances[domId];
}

async function fetchJson(url, { optional = false } = {}) {
  const res = await fetch(url);
  if (!res.ok) {
    if (optional && res.status === 404) return null;
    throw new Error(`API 요청 실패 (${res.status}): ${url}`);
  }
  return await res.json();
}

async function loadDashboardData() {
  if (USE_MOCK) {
    const res = await fetch("./mock.json");
    if (!res.ok) throw new Error("mock.json 로드 실패");
    return await res.json();
  }

  const [
    riskToday,
    riskHistory,
    marketToday,
    vixHistory,
    kospiHistory,
    usdkrwHistory,
    nasdaqHistory,
    etfRanking,
    stockRanking,
  ] = await Promise.all([
    fetchJson(`${API_BASE}/risk/today`),
    fetchJson(`${API_BASE}/risk/history?days=90`),
    fetchJson(`${API_BASE}/market/today`),
    fetchJson(`${API_BASE}/market/history?symbol=vix&days=90`),
    fetchJson(`${API_BASE}/market/history?symbol=kospi&days=1095`),
    fetchJson(`${API_BASE}/market/history?symbol=usdkrw&days=90`),
    fetchJson(`${API_BASE}/market/history?symbol=nasdaq&days=90`, { optional: true }),
    fetchJson(`${API_BASE}/risk/ranking?type=etf&order=asc&limit=10`),
    fetchJson(`${API_BASE}/risk/ranking?type=stock&order=desc&limit=10`),
  ]);

  const marketHistory = {
    kospi: kospiHistory,
    usdkrw: usdkrwHistory,
  };
  if (nasdaqHistory && Array.isArray(nasdaqHistory.data) && nasdaqHistory.data.length > 0) {
    marketHistory.nasdaq = nasdaqHistory;
  }

  return {
    riskToday,
    riskHistory,
    marketToday,
    vixHistory,
    marketHistory,
    etfRanking,
    stockRanking,
  };
}

function getRiskMeta(score, rawLevel) {
  const clamped = Math.min(100, Math.max(0, Number(score) || 0));
  if (clamped >= 75) {
    return { level: rawLevel || "위험", color: "#ef4444" };
  }
  if (clamped >= 50) {
    return { level: rawLevel || "주의", color: "#f97316" };
  }
  if (clamped >= 25) {
    return { level: rawLevel || "보통", color: "#eab308" };
  }
  return { level: rawLevel || "안전", color: "#22c55e" };
}

function hasCollectedValue(val) {
  return val !== null && val !== undefined && val !== "" && !Number.isNaN(Number(val));
}

function formatNumber(val, decimals = 2) {
  const num = Number(val);
  if (Number.isNaN(num)) return "-";
  return num.toLocaleString("ko-KR", {
    minimumFractionDigits: Number.isInteger(num) ? 0 : Math.min(decimals, 2),
    maximumFractionDigits: decimals,
  });
}

function formatSigned(val, suffix = "", decimals = 2) {
  const num = Number(val);
  if (val === null || val === undefined || Number.isNaN(num)) return "-";
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toLocaleString("ko-KR", {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  })}${suffix}`;
}

function renderMarketCards(marketToday) {
  const container = document.getElementById("market-cards");
  const rawItems = Array.isArray(marketToday?.data) ? marketToday.data : [];

  const items = rawItems.filter((item) => {
    const sym = (item.symbol || "").toLowerCase();
    if (sym === "nasdaq") {
      return hasCollectedValue(item.value);
    }
    return true;
  });

  if (items.length === 0) {
    container.innerHTML = `<div class="meta">표시할 시장 데이터가 없습니다.</div>`;
    return;
  }

  container.innerHTML = items
    .map((item) => {
      const hasVal = hasCollectedValue(item.value);
      const valText = hasVal ? formatNumber(item.value) : "-";
      const numChange = hasCollectedValue(item.change) ? Number(item.change) : null;
      const numRate = hasCollectedValue(item.change_rate) ? Number(item.change_rate) : null;

      const refNum = numChange !== null ? numChange : numRate;
      let toneClass = "";
      if (refNum !== null) {
        if (refNum > 0) toneClass = "is-pos";
        else if (refNum < 0) toneClass = "is-neg";
      }

      const changeText = numChange !== null ? formatSigned(numChange) : "-";
      const rateText = numRate !== null ? formatSigned(numRate, "%") : "-";
      const unitLabel = item.unit ? ` (${item.unit})` : "";

      return `
        <div class="market-item">
          <div class="market-name">${item.name ?? item.symbol}${unitLabel}</div>
          <div class="market-val">${valText}</div>
          <div class="market-chg ${toneClass}">전일 대비 ${changeText} (${rateText})</div>
        </div>
      `;
    })
    .join("");
}

function renderGauge(riskToday) {
  const chart = getOrCreateChart("gauge-chart");
  const rawScore =
    typeof riskToday?.score === "number" ? riskToday.score : Number(riskToday?.score) || 0;
  const score = Math.min(100, Math.max(0, rawScore));
  const meta = getRiskMeta(score, riskToday?.level);

  chart.setOption({
    tooltip: {
      trigger: "item",
      formatter: () => {
        const baseDate = riskToday?.date ?? "-";
        return `기준일: ${baseDate}<br/>종합 위험도: <strong>${score}점</strong> (${meta.level})`;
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
            color: [
              [0.25, "#22c55e"],
              [0.5, "#eab308"],
              [0.75, "#f97316"],
              [1.0, "#ef4444"],
            ],
          },
        },
        axisTick: {
          lineStyle: { color: "#52525b" },
        },
        splitLine: {
          lineStyle: { color: "#71717a" },
        },
        axisLabel: {
          color: "#a1a1aa",
          fontSize: 10,
        },
        pointer: {
          show: true,
          length: "62%",
          width: 5,
          itemStyle: { color: "#f4f4f6" },
        },
        anchor: {
          show: true,
          showAbove: true,
          size: 8,
          itemStyle: { color: "#f4f4f6" },
        },
        detail: {
          valueAnimation: true,
          offsetCenter: [0, "72%"],
          fontSize: 15,
          lineHeight: 20,
          color: meta.color,
          formatter: `{value}점\n${meta.level}`,
        },
        data: [{ value: score }],
      },
    ],
  });

  const ind = riskToday?.indicators ?? {};
  const w = riskToday?.weights ?? {};
  const summaryEl = document.getElementById("indicator-summary");
  summaryEl.innerHTML = `
    <div>변동성: <strong>${ind.volatility ?? "-"}점</strong> (${Math.round((w.volatility ?? 0) * 100)}%)</div>
    <div>하락률: <strong>${ind.drawdown ?? "-"}점</strong> (${Math.round((w.drawdown ?? 0) * 100)}%)</div>
    <div>이격도: <strong>${ind.ma_gap ?? "-"}점</strong> (${Math.round((w.ma_gap ?? 0) * 100)}%)</div>
    <div>환율: <strong>${ind.fx ?? "-"}점</strong> (${Math.round((w.fx ?? 0) * 100)}%)</div>
  `;
}

function renderRiskHistoryChart(riskHistory) {
  const chart = getOrCreateChart("history-chart");
  const rows = Array.isArray(riskHistory?.data) ? riskHistory.data : [];

  chart.setOption({
    tooltip: {
      trigger: "axis",
      formatter: (params) => {
        const first = Array.isArray(params) ? params[0] : params;
        if (!first) return "";
        const row = rows[first.dataIndex] ?? {};
        const score = row.score ?? first.value ?? "-";
        const level = row.level ?? getRiskMeta(score).level;
        return `${row.date ?? first.axisValue}<br/>위험도: <strong>${score}점</strong> (${level})`;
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
        smooth: true,
        symbol: "circle",
        symbolSize: 5,
        data: rows.map((r) => r.score),
        lineStyle: { color: "#38bdf8", width: 2.5 },
        itemStyle: { color: "#38bdf8" },
        areaStyle: {
          color: "rgba(56, 189, 248, 0.12)",
        },
      },
    ],
  });
}

function renderLineChart(domId, historyObj, fallbackName, color) {
  const chart = getOrCreateChart(domId);
  const rows = Array.isArray(historyObj?.data) ? historyObj.data : [];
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
        color: "#9ca3af",
        fontSize: 11,
        formatter: (val) => (unit ? `${val} ${unit}` : `${val}`),
      },
      splitLine: { lineStyle: { color: "#222228" } },
    },
    series: [
      {
        name: seriesName,
        type: "line",
        smooth: true,
        symbol: "circle",
        symbolSize: 6,
        data: rows.map((r) => r.score ?? r.value),
        lineStyle: { color, width: 2.5 },
        itemStyle: { color },
      },
    ],
  });
}

function renderRankingList(listId, metaId, rankingObj) {
  const ul = document.getElementById(listId);
  const metaEl = document.getElementById(metaId);
  const rows = Array.isArray(rankingObj?.data) ? rankingObj.data : [];
  const baseDate = rankingObj?.date ?? "-";
  const limit = rankingObj?.limit ?? 10;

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
      const scoreText = hasCollectedValue(item.score) ? `${formatNumber(item.score)}점` : "N/A";
      const levelText = item.level ?? "등급 없음";
      const reasonText = item.reason ?? "근거 정보 없음";

      return `
        <li class="rank-item">
          <div class="rank-top">
            <span>#${rankNum} <strong>${name}</strong><span class="meta">${ticker}</span></span>
            <span>
              <span class="badge">${levelText}</span>
              <strong>${scoreText}</strong>
            </span>
          </div>
          <div class="rank-reason">판단 근거: ${reasonText}</div>
        </li>
      `;
    })
    .join("");
}

function bindMarketChartSelector(marketHistory) {
  const selectEl = document.getElementById("market-symbol-select");
  const metaEl = document.getElementById("market-chart-meta");

  const nasdaqOption = Array.from(selectEl.options).find((opt) => opt.value === "nasdaq");
  const hasNasdaqHistory =
    Boolean(marketHistory?.nasdaq) &&
    Array.isArray(marketHistory.nasdaq.data) &&
    marketHistory.nasdaq.data.length > 0;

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
    const selected = marketHistory?.[symbol];
    renderLineChart(
      "market-chart",
      selected,
      selected?.name ?? symbol.toUpperCase(),
      colorMap[symbol] ?? "#34d399"
    );

    if (metaEl) {
      const start = selected?.start_date ?? "-";
      const end = selected?.end_date ?? "-";
      const unit = selected?.unit ? ` · 단위: ${selected.unit}` : "";
      metaEl.textContent = `기간: ${start} ~ ${end}${unit}`;
    }
  };

  selectEl.addEventListener("change", updateChart);
  updateChart();
}

async function init() {
  const statusEl = document.getElementById("status-text");
  const dateEl = document.getElementById("base-date");

  try {
    const data = await loadDashboardData();
    const baseDate = data.riskToday?.date ?? "-";
    dateEl.textContent = `기준일: ${baseDate}`;
    statusEl.textContent = USE_MOCK
      ? "목업 데이터(mock.json)로 표시 중"
      : "실시간 API(http://localhost:8000/api) 연결됨";

    renderMarketCards(data.marketToday);
    renderGauge(data.riskToday);
    renderRiskHistoryChart(data.riskHistory);
    renderLineChart("vix-chart", data.vixHistory, "VIX", "#fbbf24");
    bindMarketChartSelector(data.marketHistory);
    renderRankingList("etf-list", "etf-meta", data.etfRanking);
    renderRankingList("stock-list", "stock-meta", data.stockRanking);

    window.addEventListener("resize", () => {
      Object.values(chartInstances).forEach((chart) => chart.resize());
    });
  } catch (err) {
    console.error(err);
    statusEl.textContent = `오류 발생: ${err.message}`;
  }
}

init();
