#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ربات شکار طلادار دیوار.

پایش آگهی‌های کالای دیجیتال استان آذربایجان شرقی در بازهٔ قیمتی مشخص و
اعلان فوری آگهی‌های تازهٔ باارزش (قابل استرداد طلا: گوشی، مادربرد،
پردازنده، رم، هارد، کنسول، بورد صنعتی و ...) به موضوع ntfy — تا زودتر
از بقیهٔ خریدارها خبردار شوید.

فقط کتابخانهٔ استاندارد پایتون ۳.۷+ — هیچ نصبی لازم نیست.
همهٔ تنظیمات در config.json (کلیدِ حذف‌شده = پیش‌فرض داخلی همین فایل).

    python3 divar_gold_monitor.py                اجرای دائمی
    python3 divar_gold_monitor.py --once         فقط یک دور بررسی
    python3 divar_gold_monitor.py --status       وضعیت و آمار
    python3 divar_gold_monitor.py --test-notify  تست رسیدن اعلان
    python3 divar_gold_monitor.py --reset        پاک کردن حافظهٔ آگهی‌ها
"""

import argparse
import copy
import json
import os
import random
import re
import sched
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

DIVAR_URL = "https://api.divar.ir/v8/postlist/w/search"
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                  " (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://divar.ir",
    "Referer": "https://divar.ir/",
}
LOG_MAX_BYTES = 5 * 1024 * 1024  # لاگ بزرگ‌تر از این شد → پشتیبان و شروع تازه

# --------------------------- پیش‌فرض‌های تنظیمات ---------------------------
DEFAULTS = {
    "ntfy": {
        "server": "https://ntfy.sh",
        "topic": "znxn8585",
        "relay_enabled": False,  # ارسال از رلهٔ گوگل‌ترنسلیت وقتی ntfy.sh فیلتر است
    },
    "scan": {
        "interval_seconds": 120,           # فاصلهٔ دوره‌ها (کمتر از ۶۰ توصیه نمی‌شود)
        "city_ids": ["891"],               # 891 = کل آذربایجان شرقی، تبریز = 5
        "price_min_toman": 100000,
        "price_max_toman": 1000000,
        "max_ad_age_minutes": 60,          # آگهی قدیمی‌تر فقط ثبت می‌شود، اعلان نمی‌گیرد
        "max_pages_per_job": 3,            # عمق صفحه‌بندی هر جستجو (هر صفحه ~۲۵ آگهی)
        "request_jitter_seconds": [2.0, 4.5],  # فاصلهٔ تصادفی بین درخواست‌ها
    },
    "filters": {
        # در عنوان باشد → اعلان نمی‌شود (لوازم جانبی بی‌طلا، کالای مجازی،
        # آگهی‌های «می‌خرمِ» خریدارها و ...). تطبیق مقاوم به فاصله/نیم‌فاصله است:
        # «سیمکارت» هم «سیم کارت» را می‌گیرد، «کا‌ور» (با نیم‌فاصله) هم کاور را.
        "exclude_keywords": [
            "قاب", "گلس", "کاور", "هولدر", "شارژر", "کابل", "پاوربانک",
            "هندزفری", "هدست", "سیمکارت", "گارد", "پوسته", "باتری", "باطری",
            "لمس", "قلم", "استیکر", "نصب", "تعمیرات", "اجاره", "اکانت",
            "اقساط", "کنسول وسط", "پیج", "اینستا", "اینستاگرام", "فالوور",
            "ممبر", "بازدید", "ادمین", "یوتیوب", "تلگرام", "سابسکرایب",
            "کانال تلگرام", "آموزش", "دوره", "درآمد", "استخدام", "اسباب",
            "عروسک", "پاپیون", "فن", "سمنت", "وایت", "فایبر", "میخرم",
            "خریدار", "خریدبرد",
        ],
        # در عنوان باشد → اولویت اضطراری (۵) + ⭐
        "high_value_keywords": [
            "مادربرد", "مادربورد", "برد", "پردازنده", "سیپیو", "cpu", "رم",
            "هارد", "ssd", "گرافیک", "گوشی", "موبایل", "آیفون", "سامسونگ",
            "شیائومی", "تبلت", "آیپد", "لپتاپ", "پلیاستیشن", "ps3", "ps4",
            "ps5", "xbox", "ایکسباکس", "کنسول", "نینتندو", "playstation",
            "nintendo", "مودم", "روتر",
            "سوئیچ", "مداربسته", "دوربین", "تلویزیون", "مانیتور", "پروژکتور",
            "پرینتر", "plc", "پیالسی", "اینورتر", "کنتاکتور", "آسانسور",
        ],
    },
    "jobs": [
        # category الزامی است: بدون آن فیلتر قیمت و مرتب‌سازی دیوار کار نمی‌کند.
        # query یعنی جستجوی متنی داخل آن دسته (null = کل دسته).
        {"name": "کالای دیجیتال", "category": "electronic-devices", "query": None},
        {"name": "ضبط خودرو", "category": "parts-accessories", "query": "ضبط"},
        {"name": "بورد صنعتی", "category": "tools-materials-equipment", "query": "بورد"},
        {"name": "پی‌ال‌سی", "category": "tools-materials-equipment", "query": "plc"},
        {"name": "ماژول صنعتی", "category": "tools-materials-equipment", "query": "ماژول"},
    ],
    "notifications": {
        "heartbeat_hours": 6,   # هر چند ساعت پیام «ربات فعاله»؛ ۰ = خاموش
        "priority_normal": 4,
        "priority_high_value": 5,
    },
    "storage": {
        "state_file": "data/seen_ads.json",
        "log_file": "data/divar_monitor.log",
        "seen_ttl_days": 21,    # عمر رکوردهای حافظه
    },
}

# --------------------------- وضعیت سراسری برنامه ---------------------------
CFG = copy.deepcopy(DEFAULTS)
RELAY = False                                  # ارسال از رلهٔ گوگل‌ترنسلیت؟
STATE_PATH = LOG_PATH = ""
EXCLUDE, HIGH_VALUE = [], []


# --------------------------- ابزارهای کوچک ---------------------------
def log(message):
    """چاپ در کنسول + افزودن به فایل لاگ (با چرخش ساده در ۵ مگابایت)."""
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message)
    print(line, flush=True)
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


FA2EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_SQUASH_RE = re.compile(r"[\s\u200c\u200f\u200eـ]+")


def parse_price(text):
    """«۴۹۰,۰۰۰ تومان» → 490000 ؛ بدون قیمت (توافقی و ...) → None"""
    digits = re.sub(r"\D", "", text.translate(FA2EN))
    return int(digits) if digits else None


def parse_age_minutes(text):
    """«۳ دقیقه پیش» → 3.0 — پشتیبانِ sort_date دیوار."""
    text = text.translate(FA2EN)
    if "لحظه" in text:
        return 0.0
    if "ربع" in text:
        return 15.0
    m = re.search(r"(\d+)\s*(ثانیه|دقیقه|ساعت|روز)", text)
    if not m:
        return None
    return int(m.group(1)) * {"ثانیه": 1 / 60, "دقیقه": 1, "ساعت": 60, "روز": 1440}[m.group(2)]


def _squash(text):
    """حذف هر فاصله/نیم‌فاصله/کشیده + کوچک‌سازی حروف."""
    return _SQUASH_RE.sub("", text).lower()


def keyword_hit(title, keywords):
    """آیا یکی از کلیدواژه‌ها در عنوان هست؟

    کلیدواژه‌های کوتاه (تا ۳ نویسه، مثل «رم» و «cpu») فقط به‌صورت کلمهٔ کامل
    می‌خورند تا داخل کلمات دیگر خطا ندهند؛ بقیه روی متنِ بدون فاصله تطبیق
    می‌شوند تا «کا‌ور» یا «سیم کارت» با هر فاصله‌گذاری‌ای گرفته شوند.
    """
    words = set(_SQUASH_RE.split(title.lower()))
    squashed = _squash(title)
    for keyword in keywords:
        k = _squash(keyword)
        if len(k) <= 3:
            if keyword.lower() in words:
                return True
        elif k in squashed:
            return True
    return False


def http(url, payload=None, timeout=30):
    """GET/POST با تا ۳ تلاش برای خطاهای شبکه‌ای. خروجی: (کد وضعیت, متن)."""
    headers = dict(HTTP_HEADERS)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")  # HTTP: بدون تلاش مجدد
        except (urllib.error.URLError, OSError):
            if attempt == 2:
                return 0, ""
            time.sleep(3)


# --------------------------- جستجوی دیوار ---------------------------
def search_ads(job, last_post_date=None):
    """یک صفحهٔ نتیجه → (فهرست آگهی‌ها، نشانگر صفحهٔ بعد، متن خطا)."""
    form_data = {
        "category": {"str": {"value": job["category"]}},
        "price": {"number_range": {"minimum": str(CFG["scan"]["price_min_toman"]),
                                   "maximum": str(CFG["scan"]["price_max_toman"])}},
        "sort": {"str": {"value": "sort_date"}},
    }
    search_data = {"form_data": {"data": form_data}}
    if job.get("query"):
        search_data["query"] = job["query"]
    payload = {"city_ids": CFG["scan"]["city_ids"], "search_data": search_data}
    if last_post_date:
        payload["pagination_data"] = {
            "@type": "type.googleapis.com/post_list.PaginationData",
            "last_post_date": last_post_date,
            "page": 2,
            "layer_page": 2,
        }

    status, text = http(DIVAR_URL, payload)
    if status != 200:
        return [], None, "خطای HTTP %s" % status
    try:
        resp = json.loads(text)
    except ValueError:
        return [], None, "پاسخ نامعتبر (JSON)"

    ads = []
    for w in resp.get("list_widgets", []):
        if w.get("widget_type") != "POST_ROW":
            continue
        d = w.get("data", {})
        info = ((w.get("action_log") or {}).get("server_side_info") or {}).get("info") or {}
        web = ((d.get("action") or {}).get("payload") or {}).get("web_info") or {}
        # زمان دقیق انتشار (ISO UTC) → سن به دقیقه؛ نبود → زمان نسبی عنوان
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})",
                     info.get("sort_date") or "")
        if m:
            published = datetime(*map(int, m.groups()), tzinfo=timezone.utc).timestamp()
            age = (time.time() - published) / 60
        else:
            age = parse_age_minutes(d.get("bottom_description_text") or "")
        ads.append({
            "token": d.get("token") or "",
            "title": d.get("title") or "",
            "price": parse_price(d.get("middle_description_text") or ""),
            "city": web.get("city_persian") or "",
            "image": d.get("image_url") or "",
            "age": age,  # None = نامعلوم
        })

    pagination = resp.get("pagination") or {}
    pdata = pagination.get("data") or {}
    next_date = pdata.get("last_post_date") if pagination.get("has_next_page") else None
    return ads, next_date, None


# --------------------------- حافظهٔ آگهی‌ها ---------------------------
def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"seen": {}, "stats": {"notified": 0, "cycles": 0},
                "first_run_done": False, "last_heartbeat": 0.0}


def save_state(state):
    """نوشتن اتمیکی (اول tmp بعد جایگزینی) + حذف رکوردهای بیش از عمر."""
    cutoff = time.time() - CFG["storage"]["seen_ttl_days"] * 86400
    state["seen"] = {t: ts for t, ts in state["seen"].items() if ts >= cutoff}
    os.makedirs(os.path.dirname(STATE_PATH) or ".", exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(tmp, STATE_PATH)


# --------------------------- اعلان‌ها ---------------------------
def send_notification(title, message, priority=4, click="", icon="", tags=()):
    """ارسال به ntfy (JSON POST)؛ اگر نشد و رله فعال بود → رلهٔ گوگل‌ترنسلیت."""
    body = {"topic": CFG["ntfy"]["topic"], "title": title,
            "message": message, "priority": priority, "tags": list(tags)}
    if click:
        body["click"] = click
    if icon:
        body["icon"] = icon
    status, _ = http(CFG["ntfy"]["server"].rstrip("/") + "/", body)
    if status == 200:
        return True
    if not RELAY:
        return False
    # رلهٔ گوگل‌ترنسلیت — برای سرورهایی که به ntfy.sh مستقیم دسترسی ندارند:
    #   https://ntfy.sh  →  https://ntfy-sh.translate.goog  (فقط GET publish)
    host = urllib.parse.urlparse(CFG["ntfy"]["server"]).netloc.replace(".", "-")
    params = {"title": title, "message": message, "priority": str(priority),
              "tags": ",".join(tags), "click": click, "_x_tr_sl": "en", "_x_tr_tl": "es"}
    url = "https://%s.translate.goog/%s/publish?%s" % (
        host, CFG["ntfy"]["topic"], urllib.parse.urlencode(params))
    status, _ = http(url)
    return status == 200


def notify_ad(ad):
    """اعلان یک آگهی؛ True اگر اعلان رسید."""
    high = keyword_hit(ad["title"], HIGH_VALUE)
    title = ("⭐ " if high else "") + ad["title"]
    if ad["price"]:
        title += " | {:,} تومان".format(ad["price"])
    lines = ["📍 " + (ad["city"] or "—")]
    if ad["age"] is not None:
        lines.append("🕐 {} دقیقه پیش".format(int(ad["age"])))
    lines.append("🔗 https://divar.ir/v/" + ad["token"])
    return send_notification(
        title, "\n".join(lines),
        priority=CFG["notifications"]["priority_high_value" if high else "priority_normal"],
        click="https://divar.ir/v/" + ad["token"],
        icon=ad["image"],
        tags=("fire", "moneybag") if high else ("shopping_cart",))


def send_heartbeat(state):
    """هر چند ساعت یک پیام «ربات فعاله» تا قطعی بی‌صدا گمراه‌تان نکند."""
    hours = CFG["notifications"]["heartbeat_hours"]
    if hours and time.time() - state.get("last_heartbeat", 0) >= hours * 3600:
        if send_notification("🟢 ربات شکار طلادار فعال است",
                             "آخرین بررسی: " + datetime.now().strftime("%H:%M:%S"),
                             priority=3):
            state["last_heartbeat"] = time.time()
            save_state(state)


# --------------------------- منطق اصلی ---------------------------
def consider_ad(ad, state, notify):
    """اعمال فیلترها روی یک آگهی. True = اعلان فرستاد.

    آگهیِ رد‌شده (قیمت/سن/کلیدواژه) فقط در حافظه ثبت می‌شود تا دوباره
    بررسی نشود؛ اگر ارسال اعلان شکست بخورد ثبت «نمی‌شود» تا دور بعدی
    دوباره تلاش کند. در حالت --no-notify آگهی واجد شرایط عمداً ثبت
    نمی‌شود تا اجرای واقعی اعلانش را بدهد.
    """
    token = ad["token"]
    if not token or token in state["seen"]:
        return False
    scan = CFG["scan"]
    price_ok = (ad["price"] is not None
                and scan["price_min_toman"] <= ad["price"] <= scan["price_max_toman"])
    age_ok = ad["age"] is None or ad["age"] <= scan["max_ad_age_minutes"]
    if not (price_ok and age_ok) or keyword_hit(ad["title"], EXCLUDE):
        state["seen"][token] = time.time()
        return False
    if not state["first_run_done"]:
        state["seen"][token] = time.time()  # دور اول: فقط پر کردن حافظه
        return False
    if notify:
        if not notify_ad(ad):
            return False
        state["stats"]["notified"] += 1
        state["seen"][token] = time.time()
    return True


def run_cycle(state, notify=True):
    """یک دور کامل: همهٔ جستجوها → فیلتر → اعلان. خروجی: IP محدود شد؟"""
    scan = CFG["scan"]
    stats = {"new": 0, "sent": 0}
    blocked = False
    was_first = not state["first_run_done"]

    for job in CFG["jobs"]:
        next_date, checked, err = None, 0, None
        for _ in range(scan["max_pages_per_job"]):
            ads, next_date, err = search_ads(job, next_date)
            if err:
                break
            checked += len(ads)
            for ad in ads:
                if ad["token"] and ad["token"] not in state["seen"]:
                    stats["new"] += 1
                if consider_ad(ad, state, notify):
                    stats["sent"] += 1
            if not next_date:
                break
            time.sleep(random.uniform(*scan["request_jitter_seconds"]))
        if err:
            log("⚠ %s: %s" % (job["name"], err))
            if "403" in err or "429" in err:
                blocked = True
        else:
            log("• %s: %d آگهی بررسی شد" % (job["name"], checked))

    state["stats"]["cycles"] += 1
    if was_first:
        state["first_run_done"] = True
        log("🏁 دور اول کامل شد: %d آگهی در حافظه ثبت شد — بدون اعلان "
            "(از دور بعد فقط آگهی‌های جدید اعلان می‌گیرند)" % stats["new"])
    else:
        log("دور کامل شد: %d آگهی جدید، %d اعلان" % (stats["new"], stats["sent"]))
    save_state(state)
    return blocked


def run_forever(state):
    """حلقهٔ اصلی با زمان‌بند داخلی پایتون (sched — بدون cron/systemd).

    با 403/429 فاصلهٔ دوره‌ها تا ۸ برابر زیاد می‌شود و با موفقیت‌های
    پیاپی به‌تدریج به حالت عادی برمی‌گردد.
    """
    scheduler = sched.scheduler(time.time, time.sleep)
    multiplier = 1.0

    def tick():
        nonlocal multiplier
        start = time.time()
        blocked = run_cycle(state)
        multiplier = min(8.0, multiplier * 2) if blocked else max(1.0, multiplier / 2)
        send_heartbeat(state)
        delay = max(20, CFG["scan"]["interval_seconds"] * multiplier - (time.time() - start))
        scheduler.enterabs(time.time() + delay, 1, tick)

    log("🟢 شروع پایش — هر %d ثانیه (اعلان‌ها به ntfy/%s)"
        % (CFG["scan"]["interval_seconds"], CFG["ntfy"]["topic"]))
    tick()
    try:
        scheduler.run()
    except KeyboardInterrupt:
        log("⏹ متوقف شد.")


# --------------------------- تنظیمات و خط فرمان ---------------------------
def load_config(path):
    """پیش‌فرض‌ها ← config.json (بازنویسی عمیق) + فهرست کلیدهای ناشناخته."""
    cfg = copy.deepcopy(DEFAULTS)
    unknown = []
    try:
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
    except FileNotFoundError:
        return cfg, unknown
    except ValueError as e:
        raise SystemExit("⛔ config.json نامعتبر است: %s" % e)

    def merge(base, extra, prefix=""):
        for key, value in extra.items():
            if key not in base:
                unknown.append(prefix + key)
            elif isinstance(value, dict) and isinstance(base[key], dict):
                merge(base[key], value, prefix + key + ".")
            else:
                base[key] = value

    merge(cfg, user)
    return cfg, unknown


def main():
    global CFG, RELAY, STATE_PATH, LOG_PATH, EXCLUDE, HIGH_VALUE
    parser = argparse.ArgumentParser(description="ربات شکار طلادار دیوار")
    parser.add_argument("--config", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "config.json"),
        help="مسیر فایل تنظیمات (پیش‌فرض: config.json کنار همین اسکریپت)")
    parser.add_argument("--once", action="store_true", help="فقط یک دور بررسی و خروج")
    parser.add_argument("--test-notify", action="store_true", help="ارسال یک پیام تست و خروج")
    parser.add_argument("--status", action="store_true", help="نمایش وضعیت و آمار")
    parser.add_argument("--reset", action="store_true", help="پاک کردن حافظهٔ آگهی‌های دیده‌شده")
    parser.add_argument("--no-notify", action="store_true", help="بررسی کامل بدون ارسال اعلان (تست)")
    parser.add_argument("--relay", action="store_true", help="ارسال اعلان‌ها از رلهٔ گوگل‌ترنسلیت")
    parser.add_argument("--interval", type=int, help="فاصلهٔ دوره‌ها بر حسب ثانیه (حداقل ۳۰)")
    parser.add_argument("--topic", help="بازنویسی موضوع ntfy")
    args = parser.parse_args()

    CFG, unknown = load_config(args.config)
    if args.interval:
        CFG["scan"]["interval_seconds"] = max(30, args.interval)
    if args.topic:
        CFG["ntfy"]["topic"] = args.topic
    RELAY = args.relay or CFG["ntfy"]["relay_enabled"]
    base = os.path.dirname(os.path.abspath(__file__))
    STATE_PATH = os.path.join(base, CFG["storage"]["state_file"])
    LOG_PATH = os.path.join(base, CFG["storage"]["log_file"])
    EXCLUDE = CFG["filters"]["exclude_keywords"]
    HIGH_VALUE = CFG["filters"]["high_value_keywords"]

    if unknown:
        log("⚠ کلیدهای ناشناخته در config.json: %s" % ", ".join(unknown))

    if args.reset:
        try:
            os.remove(STATE_PATH)
        except OSError:
            pass
        print("✓ حافظهٔ آگهی‌ها پاک شد؛ دور بعدی دوباره دور اول است (بدون اعلان).")
        return

    if args.status:
        state = load_state()
        print("وضعیت ربات شکار طلادار")
        print("─" * 48)
        print("اعلان‌ها       : %s/%s (رلهٔ گوگل: %s)"
              % (CFG["ntfy"]["server"], CFG["ntfy"]["topic"], "روشن" if RELAY else "خاموش"))
        print("بازهٔ قیمت     : %s تا %s تومان"
              % ("{:,}".format(CFG["scan"]["price_min_toman"]),
                 "{:,}".format(CFG["scan"]["price_max_toman"])))
        print("شهرها         : %s (891 = کل آذربایجان شرقی، تبریز = 5)"
              % ", ".join(CFG["scan"]["city_ids"]))
        print("فاصلهٔ دوره‌ها : هر %s ثانیه" % CFG["scan"]["interval_seconds"])
        print("جستجوها       : %d دسته" % len(CFG["jobs"]))
        print("─" * 48)
        print("در حافظه      : %d آگهی" % len(state["seen"]))
        print("اعلان ارسالی  : %d" % state["stats"]["notified"])
        print("دوره‌ها        : %d" % state["stats"]["cycles"])
        print("دور اول       : %s" % ("انجام شده" if state["first_run_done"] else "نه"))
        print("فایل وضعیت    : %s" % STATE_PATH)
        return

    state = load_state()

    if args.test_notify:
        ok = send_notification("🔔 تست ربات شکار طلادار",
                               "اگر این پیام رسید، اعلان‌ها درست کار می‌کند.", priority=4)
        print("تست اعلان: " + ("موفق ✓" if ok else
                               "ناموفق ✗ — سرور به ntfy دسترسی ندارد؟ --relay را امتحان کنید"))
        raise SystemExit(0 if ok else 1)

    if args.once:
        run_cycle(state, notify=not args.no_notify)
        return

    run_forever(state)


if __name__ == "__main__":
    main()
