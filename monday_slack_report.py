import datetime
import json
import os
import urllib.parse
import urllib.request

PROJECT_ID = "horaz-product-tracker"
FIRESTORE_BASE = f"https://firestore.googleapis.com/v1/projects/{PROJECT_ID}/databases/(default)/documents/horaz_product_department"
SLACK_PROXY_URL = "https://horaz-slack-proxy.gavin0936042112.workers.dev"
DEFAULT_CHANNEL_ID = "C02L1AYKU65"

DEFAULT_TEMPLATE = """📣 【國內產品部・每週成團與預計上架快報】（{週區間}）

📌 常用行銷與銷售資源：
• <https://shallweogo.slack.com/docs/T02L1AYKM2M/F08QTJ4L40M|國內旅遊產品資訊>
• <https://www.horaz.com/dm/|國內旅遊行程DM>
• <https://docs.google.com/spreadsheets/d/1djIf9F2kyuOWGGTbed8__X25GyhMiAJlLdN1A4Y-ni4/edit?gid=29988234#gid=29988234|國內旅遊本週主打產品表>
• <https://link.horaz.com/何時國旅銷售行事曆|業務專屬銷售行事曆>

🚀 本週預計上架產品預告：
{本週預計上架清單}

🚀 本週預計加開產品預告：
{本週預計加開清單}

🎉 S系列已成團／手動保出名單：
{成團清單}"""

THEME_ORDER_WITH_ICON = [
    {"name": "傳統系列", "icon": "🚌"},
    {"name": "寵物旅遊", "icon": "🐾"},
    {"name": "親子企劃", "icon": "👨‍👩‍👧‍👦"},
    {"name": "緩慢時光", "icon": "🌿"},
    {"name": "花系列",   "icon": "🌸"},
    {"name": "一人旅行", "icon": "🎒"},
    {"name": "旅拍拾光", "icon": "📸"},
    {"name": "美食尋味", "icon": "🍽️"},
    {"name": "不准客訴", "icon": "🛡️"},
    {"name": "探索者",   "icon": "🧭"},
    {"name": "運動美學", "icon": "⛰️"},
    {"name": "活動團型", "icon": "🎉"},
]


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


def pad_two(n):
    num = max(0, int(float(n or 0)))
    return f"0{num}" if num < 10 else str(num)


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


def resolve_website_url(group, gantt_products):
    t_type = str(group.get("tourType") or "").strip().upper()
    g_code = str(group.get("groupCode") or "").strip().upper()
    gp = find_matched_gantt_product(t_type, gantt_products) or find_matched_gantt_product(g_code, gantt_products)
    if gp:
        if gp.get("websiteUrl"):
            return str(gp["websiteUrl"]).strip()
        if gp.get("motherCode"):
            mc = urllib.parse.quote(str(gp["motherCode"]).strip().upper(), safe="")
            return f"https://www.horaz.com/products/domestic/mold/{mc}"
    if t_type:
        return f"https://www.horaz.com/products/domestic/mold/{urllib.parse.quote(t_type, safe='')}"
    return "https://www.horaz.com/dm/"


def resolve_theme_category(group, product_data_list, gantt_products):
    t_type = str(group.get("tourType") or "").strip().upper()
    g_code = str(group.get("groupCode") or "").strip().upper()
    pd = find_matched_product_data(t_type, product_data_list) or find_matched_product_data(g_code, product_data_list)
    gp = find_matched_gantt_product(t_type, gantt_products) or find_matched_gantt_product(g_code, gantt_products)
    raw_cat = str((gp or {}).get("tourType") or (pd or {}).get("category") or "").strip()
    theme_names = {t["name"] for t in THEME_ORDER_WITH_ICON}
    if raw_cat in theme_names:
        return raw_cat
    title = str(group.get("tourName") or "").strip()
    for t in THEME_ORDER_WITH_ICON:
        if t["name"] in title:
            return t["name"]
    if "旺旅趣" in title or "寵物" in title:
        return "寵物旅遊"
    if "一人" in title:
        return "一人旅行"
    if "緩慢" in title:
        return "緩慢時光"
    if "親子" in title:
        return "親子企劃"
    if any(k in title for k in ("賞花", "櫻花", "繡球花", "金針花", "楓")):
        return "花系列"
    return "傳統系列"


def build_report():
    tz_tw = datetime.timezone(datetime.timedelta(hours=8))
    now_tw = datetime.datetime.now(tz_tw)
    today_date = now_tw.date()
    today_ymd = today_date.strftime("%Y-%m-%d")

    monday_date = today_date - datetime.timedelta(days=today_date.weekday())
    sunday_date = monday_date + datetime.timedelta(days=6)
    week_start_ymd = monday_date.strftime("%Y-%m-%d")
    week_end_ymd = sunday_date.strftime("%Y-%m-%d")
    week_range_label = f"{monday_date.strftime('%m/%d')}（週一）～ {sunday_date.strftime('%m/%d')}（週日）"

    dispatch_doc = fetch_firestore_doc("dispatch_board_v1")
    main_doc = fetch_firestore_doc("main_board_v1")

    groups = dispatch_doc.get("groups") or []
    product_data = dispatch_doc.get("productData") or []
    gantt_products = main_doc.get("products") or []

    channel_id = (os.environ.get("SLACK_CHANNEL_ID") or dispatch_doc.get("mondaySlackChannelId") or DEFAULT_CHANNEL_ID).strip().upper()
    raw_tpl = dispatch_doc.get("mondaySlackReportTemplate") or DEFAULT_TEMPLATE
    clean_tpl = str(raw_tpl).replace("*", "")

    def norm_ymd(raw):
        parts = str(raw or "").strip().replace("/", "-").split("-")
        if len(parts) >= 3 and parts[0].isdigit():
            return f"{parts[0]}-{parts[1].zfill(2)}-{parts[2][:2].zfill(2)}"
        return str(raw or "").strip()

    def is_extra_batch(p):
        return bool(p.get("isExtraBatch")) or ("加開" in str(p.get("tourName") or ""))

    # 1. 本週預計上架（一般新品）與本週預計加開（加開梯次）產品預告
    all_week_pre = [
        p for p in gantt_products
        if isinstance(p, dict)
        and p.get("status") == "PRE_LAUNCH"
        and week_start_ymd <= norm_ymd(p.get("launchDate")) <= week_end_ymd
    ]
    all_week_pre.sort(key=lambda x: norm_ymd(x.get("launchDate")))

    upcoming_new = [p for p in all_week_pre if not is_extra_batch(p)]
    upcoming_extra = [p for p in all_week_pre if is_extra_batch(p)]

    if upcoming_new:
        upcoming_lines = "\n".join(
            f"• {norm_ymd(p.get('launchDate'))[5:].replace('-', '/')} 預計上架｜"
            f"{('【' + p['tourType'] + '】') if p.get('tourType') else ''}"
            f"{p.get('tourName') or '未命名行程'}"
            f"{('（團控：' + str(p['controller']).replace(' ', '').replace('　', '') + '）') if p.get('controller') else ''}"
            for p in upcoming_new
        )
    else:
        upcoming_lines = "• （本週暫無排定預計上架新行程）"

    if upcoming_extra:
        upcoming_extra_lines = "\n".join(
            f"• {norm_ymd(p.get('launchDate'))[5:].replace('-', '/')} 預計加開｜"
            f"{('【' + p['tourType'] + '】') if p.get('tourType') else ''}"
            f"{p.get('tourName') or '未命名行程'}"
            f"{('（團控：' + str(p['controller']).replace(' ', '').replace('　', '') + '）') if p.get('controller') else ''}"
            for p in upcoming_extra
        )
    else:
        upcoming_extra_lines = "• （本週暫無排定預計加開行程）"

    def is_charter(grp):
        return "包團" in f"{str(grp.get('tourName') or '')} {str(grp.get('staffNote') or '')}"

    # 2. S開頭已成團或手動下保出之系列團（排除取消、已過出發日、可售為 0 與包團，由近到遠）
    eligible = []
    near_formed = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        code = str(g.get("groupCode") or "").strip().upper()
        if not code.startswith("S"):
            continue
        if g.get("isCancelled") or "取消" in str(g.get("statusText") or ""):
            continue
        dep_date = str(g.get("departureDate") or "").strip()
        if not dep_date or dep_date < today_ymd:
            continue
        if is_charter(g):
            continue
        avail_seats = max(0, int(float(g.get("availableSeats") or 0)))
        if avail_seats <= 0:
            continue

        pd = find_matched_product_data(code, product_data)
        min_pax = int(float((pd or {}).get("minPax") or 0))
        conf_pax = int(float(g.get("confirmedPax") or 0))
        is_manual = bool(g.get("manualGuaranteed"))
        is_formed = (min_pax > 0 and conf_pax >= min_pax) or is_manual
        if is_formed:
            eligible.append({
                "group": g,
                "minPax": min_pax,
                "confPax": conf_pax,
                "isManual": is_manual,
            })
        elif min_pax > 0:
            gap = min_pax - conf_pax
            if 1 <= gap <= 10:
                near_formed.append({
                    "group": g,
                    "minPax": min_pax,
                    "confPax": conf_pax,
                    "gap": gap,
                })

    eligible.sort(key=lambda x: str(x["group"].get("departureDate") or "9999-12-31"))

    grouped_by_name = {}
    for item in eligible:
        g = item["group"]
        t_name = str(g.get("tourName") or "").strip() or str(g.get("groupCode") or "")
        if t_name not in grouped_by_name:
            grouped_by_name[t_name] = {
                "tourName": t_name,
                "themeName": resolve_theme_category(g, product_data, gantt_products),
                "websiteUrl": resolve_website_url(g, gantt_products),
                "entries": [],
            }
        grouped_by_name[t_name]["entries"].append(item)

    formed_blocks = []
    for theme in THEME_ORDER_WITH_ICON:
        theme_items = [v for v in grouped_by_name.values() if v["themeName"] == theme["name"]]
        if not theme_items:
            continue
        theme_items.sort(key=lambda x: str(x["entries"][0]["group"].get("departureDate") or "9999-12-31"))

        entry_lines = []
        for entry in theme_items:
            linked_title = f"<{entry['websiteUrl']}|【{entry['tourName']}】>" if entry["websiteUrl"] else f"【{entry['tourName']}】"
            sub_lines = []
            for item in entry["entries"]:
                dep = item["group"]
                avail = pad_two(dep.get("availableSeats"))
                resv = pad_two(dep.get("reservedPax"))
                conf = pad_two(dep.get("confirmedPax"))
                manual_tag = "（手動保出）" if (item["isManual"] and not (item["minPax"] > 0 and item["confPax"] >= item["minPax"])) else ""
                sub_lines.append(f"  - {str(dep.get('departureDate') or '-')}｜可售 {avail} 席｜預訂 {resv} 席｜確認 {conf} 席{manual_tag}")
            entry_lines.append(f"• {linked_title}\n" + "\n".join(sub_lines))

        formed_blocks.append(f"{theme['icon']} {theme['name']}\n" + "\n".join(entry_lines))

    formed_list_text = "\n".join(formed_blocks) if formed_blocks else "• （目前尚無已成團或手動保出之 S 系列團）"

    near_formed.sort(key=lambda x: str(x["group"].get("departureDate") or "9999-12-31"))
    grouped_near_by_name = {}
    for item in near_formed:
        g = item["group"]
        t_name = str(g.get("tourName") or "").strip() or str(g.get("groupCode") or "")
        if t_name not in grouped_near_by_name:
            grouped_near_by_name[t_name] = {
                "tourName": t_name,
                "themeName": resolve_theme_category(g, product_data, gantt_products),
                "websiteUrl": resolve_website_url(g, gantt_products),
                "items": [],
            }
        grouped_near_by_name[t_name]["items"].append(item)

    if grouped_near_by_name:
        near_blocks = []
        for theme in THEME_ORDER_WITH_ICON:
            theme_entries = [v for v in grouped_near_by_name.values() if v["themeName"] == theme["name"]]
            if not theme_entries:
                continue
            theme_entries.sort(key=lambda x: str(x["items"][0]["group"].get("departureDate") or "9999-12-31"))

            entry_lines = []
            for entry in theme_entries:
                w_url = entry["websiteUrl"]
                title_part = f"<{w_url}|【{entry['tourName']}】>" if w_url else f"【{entry['tourName']}】"
                sub_lines = []
                for item in entry["items"]:
                    dep = item["group"]
                    sub_lines.append(
                        f"  - {str(dep.get('departureDate') or '-')}｜差 {pad_two(item['gap'])} 席成團"
                        f"（確認 {pad_two(item['confPax'])} 席／門檻 {pad_two(item['minPax'])} 席｜可售 {pad_two(dep.get('availableSeats'))} 席）"
                    )
                entry_lines.append(f"• {title_part}\n" + "\n".join(sub_lines))

            near_blocks.append(f"{theme['icon']} {theme['name']}\n" + "\n".join(entry_lines))
        near_formed_text = "\n".join(near_blocks)
    else:
        near_formed_text = "• （目前尚無差 10 席以內即將成團的 S 系列團）"

    if "{本週預計加開清單}" not in clean_tpl and "{本週預計上架清單}" in clean_tpl:
        clean_tpl = clean_tpl.replace("{本週預計上架清單}", "{本週預計上架清單}\n\n🚀 本週預計加開產品預告：\n{本週預計加開清單}")
    if "{即將成團清單}" not in clean_tpl and "{成團清單}" in clean_tpl:
        clean_tpl = clean_tpl.replace("{成團清單}", "{成團清單}\n\n🔥 即將成團的團體（差 10 席以內）：\n{即將成團清單}")

    message = (
        clean_tpl
        .replace("{週區間}", week_range_label)
        .replace("{本週預計上架清單}", upcoming_lines)
        .replace("{本週預計加開清單}", upcoming_extra_lines)
        .replace("{成團清單}", formed_list_text)
        .replace("{即將成團清單}", near_formed_text)
    )
    return channel_id, message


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
            "User-Agent": "horaz-tracker-monday-scheduler/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    if not res.get("ok"):
        raise RuntimeError(f"Slack API error: {res}")
    print(f"Successfully sent Monday report to channel {channel_id}")


if __name__ == "__main__":
    ch, msg = build_report()
    print("=== Preview ===\n" + msg)
    send_to_slack(ch, msg)
