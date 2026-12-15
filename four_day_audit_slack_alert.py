import datetime
import json
import re
import urllib.request

PROJECT_ID = "horaz-product-tracker"
FIRESTORE_BASE = f"https://firestore.googleapis.com/v1/projects/{PROJECT_ID}/databases/(default)/documents/horaz_product_department"
SLACK_PROXY_URL = "https://horaz-slack-proxy.gavin0936042112.workers.dev"
TARGET_CHANNEL_ID = "C0A3CJJLVGT"

SLACK_USER_IDS = {
    "KAKA": "U035VUAE1NE",
    "張仟汶": "U09JH90NM34",
    "譚珍": "U08FW3GFCUC",
}


def decode_fs_value(val):
    if not isinstance(val, dict):
        return val
    if "stringValue" in val:
        return val["stringValue"]
    if "integerValue" in val:
        return int(val["integerValue"])
    if "doubleValue" in val:
        return float(val["doubleValue"])
    if "booleanValue" in val:
        return bool(val["booleanValue"])
    if "nullValue" in val:
        return None
    if "timestampValue" in val:
        return val["timestampValue"]
    if "arrayValue" in val:
        return [decode_fs_value(v) for v in val["arrayValue"].get("values", [])]
    if "mapValue" in val:
        return {k: decode_fs_value(v) for k, v in val["mapValue"].get("fields", {}).items()}
    return None


def fetch_firestore_doc(doc_name):
    url = f"{FIRESTORE_BASE}/{doc_name}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    fields = raw.get("fields", {})
    return {k: decode_fs_value(v) for k, v in fields.items()}


def parse_ymd_to_date(ymd):
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", str(ymd or "").strip())
    if not m:
        return None
    return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def parse_tour_days(group):
    name = str(group.get("tourName") or "")
    cn_map = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    m = re.search(r"([一二兩三四五六七八九1-9])\s*[日天]", name)
    if m:
        ch = m.group(1)
        d = cn_map.get(ch) or int(ch)
        if 1 <= d <= 9:
            return d
    code = str(group.get("groupCode") or "").strip().upper()
    cm = re.match(r"^[A-Z]{2,6}([1-9])[A-Z]\d{6}", code)
    if cm:
        d = int(cm.group(1))
        if 1 <= d <= 9:
            return d
    return 2


def get_audit_steps_for_group(group):
    days = parse_tour_days(group)
    nights = max(0, days - 1)
    steps = [
        {"key": "opSheetOpen", "fullLabel": "1. 操作書開立", "managerOnly": False},
        {"key": "slackLaunch", "fullLabel": "2. SLACK開團", "managerOnly": False},
    ]
    if nights == 1:
        steps.append({"key": "depositPayment", "fullLabel": "3. 飯店訂金請款", "managerOnly": False})
        steps.append({"key": "hotelRooming", "fullLabel": "4. 飯店分房提供", "managerOnly": False})
        steps.append({"key": "finalPayment", "fullLabel": "5. 飯店尾款請款", "managerOnly": False})
    elif nights >= 2:
        for n in range(1, nights + 1):
            key = "depositPayment" if n == 1 else f"depositPayment_{n}"
            steps.append({"key": key, "fullLabel": f"3-{n}. 飯店訂金請款（第{n}晚）", "managerOnly": False})
        for n in range(1, nights + 1):
            key = "hotelRooming" if n == 1 else f"hotelRooming_{n}"
            steps.append({"key": key, "fullLabel": f"4-{n}. 飯店分房提供（第{n}晚）", "managerOnly": False})
        for n in range(1, nights + 1):
            key = "finalPayment" if n == 1 else f"finalPayment_{n}"
            steps.append({"key": key, "fullLabel": f"5-{n}. 飯店尾款請款（第{n}晚）", "managerOnly": False})

    steps.append({"key": "opSheetApprove", "fullLabel": "6. 操作書簽核（限卡卡主管）", "managerOnly": True})
    return steps


def find_matched_product_data(group_code, product_data_list):
    code = str(group_code or "").strip().upper()
    if not code:
        return None
    valid = [x for x in product_data_list if isinstance(x, dict) and str(x.get("code") or "").strip()]
    for item in valid:
        if str(item["code"]).strip().upper() == code:
            return item
    valid.sort(key=lambda x: len(str(x["code"]).strip()), reverse=True)
    for item in valid:
        if code.startswith(str(item["code"]).strip().upper()):
            return item
    return None


def find_matched_gantt_product(code_or_type, gantt_products):
    target = str(code_or_type or "").strip().upper()
    if not target:
        return None
    valid = [gp for gp in gantt_products if isinstance(gp, dict) and str(gp.get("motherCode") or "").strip()]
    for gp in valid:
        if str(gp["motherCode"]).strip().upper() == target:
            return gp
    valid.sort(key=lambda x: len(str(x["motherCode"]).strip()), reverse=True)
    for gp in valid:
        if target.startswith(str(gp["motherCode"]).strip().upper()):
            return gp
    return None


def resolve_controller(group, product_data_list, gantt_products):
    t_type = str(group.get("tourType") or "").strip().upper()
    g_code = str(group.get("groupCode") or "").strip().upper()
    if t_type:
        gp = find_matched_gantt_product(t_type, gantt_products)
        if gp and gp.get("controller"):
            return str(gp["controller"]).strip()
    if g_code:
        gp = find_matched_gantt_product(g_code, gantt_products)
        if gp and gp.get("controller"):
            return str(gp["controller"]).strip()
    pd = (find_matched_product_data(t_type, product_data_list) if t_type else None) or find_matched_product_data(g_code, product_data_list)
    if pd and pd.get("controller"):
        return str(pd["controller"]).strip()
    return "譚　珍"


def is_group_formed(group, product_data_list):
    code = str(group.get("groupCode") or "").strip().upper()
    if not code.startswith("S"):
        return True
    if bool(group.get("manualGuaranteed")):
        return True
    pd = find_matched_product_data(code, product_data_list)
    min_pax = int(float((pd or {}).get("minPax") or 0))
    conf_pax = int(float(group.get("confirmedPax") or 0))
    return min_pax > 0 and conf_pax >= min_pax


def format_slack_mentions(controller_name, missing_steps):
    mentions = []
    clean_ctrl = re.sub(r"[\s\u3000]+", "", str(controller_name or ""))
    ctrl_uid = SLACK_USER_IDS.get(clean_ctrl)
    has_non_sign_missing = any(not st.get("managerOnly") for st in missing_steps)
    has_sign_missing = any(st.get("managerOnly") for st in missing_steps)

    if has_non_sign_missing and ctrl_uid:
        mentions.append(f"<@{ctrl_uid}>")
    if has_sign_missing and SLACK_USER_IDS.get("KAKA"):
        kaka_tag = f"<@{SLACK_USER_IDS['KAKA']}>"
        if kaka_tag not in mentions:
            mentions.append(kaka_tag)
    if not mentions and ctrl_uid:
        mentions.append(f"<@{ctrl_uid}>")
    return " ".join(mentions)


def build_four_day_audit_alert():
    tz_tw = datetime.timezone(datetime.timedelta(hours=8))
    now_tw = datetime.datetime.now(tz_tw)
    today = now_tw.date()
    today_str = today.strftime("%Y/%m/%d")

    dispatch_doc = fetch_firestore_doc("dispatch_board_v1")
    main_doc = fetch_firestore_doc("main_board_v1")

    groups = dispatch_doc.get("groups") or []
    product_data = dispatch_doc.get("productData") or []
    gantt_products = main_doc.get("products") or []

    alert_items = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        if g.get("isCancelled") or "取消" in str(g.get("statusText") or ""):
            continue
        dep_date = parse_ymd_to_date(g.get("departureDate"))
        if not dep_date:
            continue
        diff_days = (dep_date - today).days
        if diff_days < 0 or diff_days > 4:
            continue
        if not is_group_formed(g, product_data):
            continue

        steps = get_audit_steps_for_group(g)
        audit_map = g.get("auditSteps") if isinstance(g.get("auditSteps"), dict) else {}
        missing = [st for st in steps if not (isinstance(audit_map.get(st["key"]), dict) and audit_map[st["key"]].get("done"))]
        if not missing:
            continue

        controller = resolve_controller(g, product_data, gantt_products)
        alert_items.append({
            "dep_date": dep_date,
            "diff_days": diff_days,
            "group_code": str(g.get("groupCode") or "").strip().upper(),
            "tour_name": str(g.get("tourName") or "").strip(),
            "controller": controller,
            "done_count": len(steps) - len(missing),
            "total_count": len(steps),
            "missing": missing,
        })

    alert_items.sort(key=lambda x: (x["dep_date"], x["group_code"]))

    if not alert_items:
        return None

    lines = [
        f"🚨 【出團前 4 日內・作業稽核未完成提醒】（{today_str}）",
        "以下已成團團體即將於 4 天內出發，尚有開團作業步驟未完成，請盡速處理：",
    ]

    for item in alert_items:
        day_tag = "今日出發" if item["diff_days"] == 0 else f"倒數 {item['diff_days']} 天"
        dep_md = item["dep_date"].strftime("%m/%d")
        mentions = format_slack_mentions(item["controller"], item["missing"])
        mention_suffix = f" {mentions}" if mentions else ""
        missing_text = "、".join(st["fullLabel"] for st in item["missing"])

        lines.append(
            f"\n• {dep_md}（{day_tag}）｜{item['group_code']}｜{item['tour_name']}"
            f"\n  👤 負責團控：{item['controller']}（進度：{item['done_count']}/{item['total_count']}）{mention_suffix}"
            f"\n  ❌ 未完成步驟：{missing_text}"
        )

    return "\n".join(lines)


def send_to_slack(channel_id, text):
    payload = json.dumps({
        "channel": channel_id,
        "text": text,
        "unfurl_links": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        SLACK_PROXY_URL,
        data=payload,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "horaz-tracker-4day-audit-alert/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    if not res.get("ok"):
        raise RuntimeError(f"Slack API error: {res}")
    print(f"Successfully sent 4-day audit alert to channel {channel_id}")


if __name__ == "__main__":
    msg = build_four_day_audit_alert()
    if not msg:
        print("No formed groups within 0-4 days have incomplete audit steps today.")
    else:
        print("=== Preview ===\n" + msg)
        send_to_slack(TARGET_CHANNEL_ID, msg)
