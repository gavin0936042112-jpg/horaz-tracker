// scripts/weekly-schedule-report.mjs
// 每週一（本週）與每週四（下週）09:00 (Asia/Taipei) 自動讀取 Firestore main_board_v1 並透過 Cloudflare Worker 推播至 Slack

const FIRESTORE_DOC_URL =
  "https://firestore.googleapis.com/v1/projects/horaz-product-tracker/databases/(default)/documents/horaz_product_department/main_board_v1";
const DEFAULT_PROXY_URL = "https://horaz-slack-proxy.gavin0936042112.workers.dev";
const DEFAULT_CHANNEL_ID = "C0A3CJJLVGT";

const CONTROLLER_SLACK_ID_MAP = {
  "譚　珍": "U08FW3GFCUC",
  "譚珍": "U08FW3GFCUC",
  "張仟汶": "U09JH90NM34",
};

const TOUR_TYPE_ICONS = {
  "傳統系列": "🚌",
  "寵物旅遊": "🐾",
  "親子企劃": "👨‍👩‍👧‍👦",
  "緩慢時光": "🌿",
  "花系列": "🌸",
  "一人旅行": "🎒",
  "旅拍拾光": "📸",
  "美食尋味": "🍽️",
  "不准客訴": "🛡️",
  "探索者": "🧭",
  "運動美學": "⛰️",
  "活動團型": "🎉",
};

function fromFirestoreValue(val) {
  if (!val || typeof val !== "object") return null;
  if ("stringValue" in val) return val.stringValue;
  if ("booleanValue" in val) return val.booleanValue;
  if ("integerValue" in val) return Number(val.integerValue);
  if ("doubleValue" in val) return Number(val.doubleValue);
  if ("nullValue" in val) return null;
  if ("arrayValue" in val) {
    return (val.arrayValue.values || []).map(fromFirestoreValue);
  }
  if ("mapValue" in val) {
    const out = {};
    for (const [k, v] of Object.entries(val.mapValue.fields || {})) {
      out[k] = fromFirestoreValue(v);
    }
    return out;
  }
  return null;
}

function getTaipeiNow() {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Taipei",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
  }).formatToParts(new Date());

  const get = (type) => parts.find((p) => p.type === type)?.value || "";
  const ymd = `${get("year")}-${get("month")}-${get("day")}`;
  const weekdayMap = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
  const dayOfWeek = weekdayMap[get("weekday")] ?? 1;
  return { ymd, dayOfWeek };
}

function parseYMD(ymd) {
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

function formatYMD(dateObj) {
  const y = dateObj.getFullYear();
  const m = String(dateObj.getMonth() + 1).padStart(2, "0");
  const d = String(dateObj.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function formatMD(ymd) {
  if (!ymd) return "";
  const parts = ymd.split("-");
  return parts.length === 3 ? `${parts[1]}/${parts[2]}` : ymd;
}

function addDaysStr(ymd, days) {
  const d = parseYMD(ymd);
  d.setDate(d.getDate() + days);
  return formatYMD(d);
}

function getMondayOfWeekYmd(ymd) {
  const d = parseYMD(ymd);
  const mondayOffset = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - mondayOffset);
  return formatYMD(d);
}

function formatControllerSlackMention(controllerName) {
  const raw = (controllerName || "").trim();
  const compact = raw.replace(/[\s\u3000]/g, "");
  const slackId = CONTROLLER_SLACK_ID_MAP[raw] || CONTROLLER_SLACK_ID_MAP[compact];
  return slackId ? `<@${slackId}>` : raw || "未指定";
}

async function main() {
  const { ymd: todayYmd, dayOfWeek } = getTaipeiNow();
  // 週四推播下週排程，其餘（含週一及手動測試）推播本週排程
  const mode = dayOfWeek === 4 ? "NEXT_WEEK" : "THIS_WEEK";

  const fsRes = await fetch(FIRESTORE_DOC_URL);
  if (!fsRes.ok) {
    throw new Error(`Firestore read failed: ${fsRes.status} ${await fsRes.text()}`);
  }
  const fsJson = await fsRes.json();
  const fields = fsJson.fields || {};
  const products = fromFirestoreValue(fields.products) || [];
  const slackConfig = fromFirestoreValue(fields.slackConfig) || {};

  const channelId = slackConfig.channelId || DEFAULT_CHANNEL_ID;
  const proxyUrl = slackConfig.proxyUrl || DEFAULT_PROXY_URL;

  const baseMonday = getMondayOfWeekYmd(todayYmd);
  const targetMonday = mode === "NEXT_WEEK" ? addDaysStr(baseMonday, 7) : baseMonday;
  const targetSunday = addDaysStr(targetMonday, 6);
  const rangeLabel = `${formatMD(targetMonday)}（週一）～ ${formatMD(targetSunday)}（週日）`;

  const prepList = products.filter((p) => {
    if (!p || p.status !== "PRE_LAUNCH") return false;
    const pStart = p.prepStart || p.launchDate;
    const pEnd = p.launchDate || p.prepStart;
    return pStart && pEnd && pStart <= targetSunday && pEnd >= targetMonday;
  });

  const launchList = products
    .filter((p) => {
      if (!p || p.status !== "PRE_LAUNCH") return false;
      return p.launchDate && p.launchDate >= targetMonday && p.launchDate <= targetSunday;
    })
    .sort((a, b) => (a.launchDate || "").localeCompare(b.launchDate || ""));

  const titleLine =
    mode === "NEXT_WEEK"
      ? `📅 *【國內產品部・下週製作與預計上架排程預告】*（${rangeLabel}）`
      : `📅 *【國內產品部・本週製作與預計上架排程提醒】*（${rangeLabel}）`;

  const prepLines =
    prepList.length > 0
      ? prepList
          .map((p) => {
            const icon = TOUR_TYPE_ICONS[p.tourType] || "🚌";
            const mention = formatControllerSlackMention(p.controller);
            const sopDone = Array.isArray(p.checklist) ? p.checklist.filter(Boolean).length : 0;
            const launchHint = p.launchDate ? `，預計上架日：${formatMD(p.launchDate)}` : "";
            return `• ${mention}｜${icon} ${p.tourType}｜*${p.tourName}*（製作期：${formatMD(p.prepStart)}～${formatMD(p.launchDate)}${launchHint}，SOP ${sopDone}/12）`;
          })
          .join("\n")
      : "• （此週目前無排定製作中之行程）";

  const launchLines =
    launchList.length > 0
      ? launchList
          .map((p) => {
            const icon = TOUR_TYPE_ICONS[p.tourType] || "🚌";
            const mention = formatControllerSlackMention(p.controller);
            const sopDone = Array.isArray(p.checklist) ? p.checklist.filter(Boolean).length : 0;
            return `• 🚀 *${formatMD(p.launchDate)} 預計上架*｜${mention}｜${icon} ${p.tourType}｜*${p.tourName}*（SOP ${sopDone}/12）`;
          })
          .join("\n")
      : "• （此週目前無預計上架之行程）";

  const fullMsg = [
    titleLine,
    "",
    mode === "NEXT_WEEK" ? "*🛠️ 下週製作中產品清單：*" : "*🛠️ 本週製作中產品清單：*",
    prepLines,
    "",
    mode === "NEXT_WEEK" ? "*🚀 下週預計上架日期與產品：*" : "*🚀 本週預計上架日期與產品：*",
    launchLines,
    "",
    "👉 請各位團控夥伴依排程推進 SOP 檢核，完成 12/12 項後送出卡卡審核上架！",
  ].join("\n");

  const slackRes = await fetch(proxyUrl, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({
      channel: channelId,
      text: fullMsg,
      unfurl_links: false,
    }),
  });

  const slackData = await slackRes.json();
  if (!slackData.ok) {
    throw new Error(`Slack API error: ${slackData.error || JSON.stringify(slackData)}`);
  }
  console.log(`✅ Successfully sent ${mode} schedule report to ${channelId} (ts: ${slackData.ts})`);
}

main().catch((err) => {
  console.error("❌ Failed:", err);
  process.exit(1);
});
