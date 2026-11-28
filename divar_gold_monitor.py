#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ربات شکار طلادار — مانیتور لحظه‌ای آگهی‌های دستگاه‌های الکترونیکی دیوار (آذربایجان شرقی)
========================================================================================
این برنامه به‌صورت خودکار و مداوم سایت دیوار را برای آگهی‌های تازهٔ دستگاه‌های
الکترونیکی حاوی قطعات طلادار (موبایل، تبلت، مادربرد، پردازنده، رم، هارد، کارت
گرافیک، لپ‌تاپ، تلویزیون، پخش DVD، کنسول بازی، دوربین، تجهیزات شبکه، تلفن، پخش
خودرو، بورد و ماژول صنعتی و...) در کل آذربایجان شرقی با قیمت ۱۰۰ هزار تا ۱ میلیون
تومان می‌کاود و هر آگهی جدید را بلافاصله به ntfy شما ارسال می‌کند تا زودتر از
بقیه خریدارها خبردار شوید و برای خرید اقدام کنید.

ویژگی‌ها:
  • پوشش کامل دستهٔ «کالای دیجیتال» + پخش خودرو + بورد و ماژول صنعتی
  • فیلتر قیمت به‌صورت سروری + بازبینی مجدد در خود برنامه
  • تشخیص دقیق «تازگی» آگهی بر اساس زمان ثبت (نه حدس)
  • حذف آگهی‌های بی‌ارزش و اسپم (قاب، شارژر، پیج اینستاگرام، اسباب‌بازی و...)
    با لیست قابل ویرایش + تطبیق مقاوم در برابر نیم‌فاصله («کا‌ور» = «کاور»)
  • اولویت اضطراری برای کالاهای پرارزش (پردازنده، رم، مادربرد، موبایل و...)
  • ارسال عکس آگهی + باز شدن مستقیم آگهی با یک لمس روی اعلان
  • حافظهٔ آگهی‌های دیده‌شده (هیچ اعلان تکراری ارسال نمی‌شود)
  • همهٔ تنظیمات در فایل config.json (کنار اسکریپت)
  • زمان‌بندی دوره‌ها با زمان‌بند داخلی پایتون (sched) — بدون systemd/cron
  • اجرای دائمی آسان با Docker (Dockerfile + docker-compose.yml)
  • فقط کتابخانهٔ استاندارد پایتون؛ هیچ نصب اضافه‌ای لازم نیست

اجرا با Docker (روش پیشنهادی برای سرور):
  docker compose up -d --build     ساخت و اجرای دائمی
  docker compose logs -f           دیدن لاگ زنده
  docker compose restart           ری‌استارت بعد از تغییر config.json

اجرا مستقیم با پایتون:
  python3 divar_gold_monitor.py                  اجرای دائمی (زمان‌بند داخلی)
  python3 divar_gold_monitor.py --once           فقط یک دور بررسی
  python3 divar_gold_monitor.py --test-notify    ارسال پیام تست به ntfy
  python3 divar_gold_monitor.py --status         نمایش وضعیت و آمار
  python3 divar_gold_monitor.py --reset          پاک کردن حافظهٔ آگهی‌های دیده‌شده
  python3 divar_gold_monitor.py --config f.json  خواندن تنظیمات از فایل دلخواه
  python3 divar_gold_monitor.py --interval 60    تغییر فاصلهٔ بررسی (ثانیه)
  python3 divar_gold_monitor.py --no-notify      بررسی بدون ارسال اعلان (تست)
  python3 divar_gold_monitor.py --relay          ارسال اعلان‌ها از رلهٔ گوگل‌ترنسلیت

نکته‌های مهم:
  • همهٔ تنظیمات (ntfy، قیمت، شهرها، دسته‌ها، کلمات حذفی و...) در config.json
    است؛ اگر فایل نباشد از همین پیش‌فرض‌های داخلی استفاده می‌شود. آرگومان‌های
    خط فرمان بر config.json اولویت دارند.
  • اگر فقط تبریز را می‌خواهید، در config.json مقدار scan.city_ids را به
    ["5"] تغییر دهید.
  • API استفاده‌شده غیررسمی است؛ فاصلهٔ بررسی را از ۶۰ ثانیه کمتر نکنید و
    ترجیحاً روی سروری داخل ایران اجرا کنید تا نتیجه‌ها کامل باشند.
  • اگر ntfy.sh در دسترس نبود، ntfy.relay_enabled را true کنید (یا --relay
    بدهید) تا اعلان‌ها از طریق رلهٔ گوگل‌ترنسلیت ارسال شوند.
  • مستندات فنی کامل در README.md — قبل از هر توسعه/تغییری آن را بخوانید
    و پس از تغییر، آن را به‌روز کنید.
"""

import argparse
import json
import os
import random
import re
import sched
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# ════════════════════════════════════════════════════════════════════════════
#                              تنظیمات اصلی
# ════════════════════════════════════════════════════════════════════════════

# آدرس اعلان‌ها: موضوع (topic) ntfy شما — در اپلیکیشن ntfy همین را subscribe کنید
NTFY_SERVER = "https://ntfy.sh"
NTFY_TOPIC = "znxn8585"

# بازه قیمت (تومان) — فقط آگهی‌های قیمت‌دار در این بازه اطلاع‌رسانی می‌شوند
PRICE_MIN = 100_000          # ۱۰۰ هزار تومان
PRICE_MAX = 1_000_000        # ۱ میلیون تومان

# محدوده جغرافیایی:
#   ["891"]  ← کل آذربایجان شرقی (پیش‌فرض)
#   ["5"]    ← فقط تبریز
#   چند شهر: ["5", "762", "763"]  (تبریز، مراغه، مرند)
# کد برخی شهرها: تبریز=5  اهر=759  بناب=760  سهند=761  مراغه=762  مرند=763
#                میانه=764  سراب=852  آذرشهر=853  اسکو=3518  شبستر=3503  جلفا=3506
CITY_IDS = ["891"]

# هر چند ثانیه یک‌بار بررسی شود (پیش‌فرض ۱۲۰ ثانیه؛ کمتر از ۶۰ توصیه نمی‌شود)
POLL_INTERVAL = 120

# حداکثر «سن» آگهی برای اطلاع‌رسانی (دقیقه). آگهی‌های قدیمی‌تر فقط ثبت می‌شوند
# و اعلان نمی‌گیرند. بعد از قطعی طولانی، از این عدد برای جلوگیری از بمباران
# اعلان‌های قدیمی استفاده می‌شود.
MAX_AGE_MINUTES = 60

# بیشترین تعداد صفحه‌ای که در هر بررسی برای هر دسته خوانده می‌شود (هر صفحه ~۲۵ آگهی)
MAX_PAGES_PER_JOB = 3

# فاصله تصادفی بین درخواست‌های پشت‌سرهم (ثانیه) — برای کم‌ریسک‌تر شدن
REQUEST_JITTER = (2.0, 4.5)

# هر چند ساعت یک پیام «ربات فعاله» بفرست (۰ = غیرفعال)
HEARTBEAT_HOURS = 6

# کلماتی که اگر در عنوان آگهی باشند، آگهی بی‌ارزش تلقی شده و اعلان نمی‌گیرد
# (لوازم جانبی بدون طلا). هر واژه‌ای را می‌توانید اضافه/کم کنید.
EXCLUDE_KEYWORDS = [
    # لوازم جانبی بدون ارزش بازیافت:
    "قاب", "گلس", "کاور", "هولدر", "شارژر", "کابل", "پاوربانک", "پاور بانک",
    "هندزفری", "هدست", "سیمکارت", "سیم کارت", "رنگرند", "رنگ رند", "گارد", "پوسته",
    "باطری", "باتری", "لمس", "قلم", "استیکر", "نصب", "تعمیرات", "شارژ کارتریج",
    "اجاره", "اکانت", "اقساط", "کنسول وسط",
    # کالای مجازی و غیرکالایی (فروش پیج/کانال/آموزش و...):
    "پیج", "اینستا", "اینستاگرام", "فالوور", "فالو", "لایک", "ممبر", "بازدید",
    "ادمین", "یوتیوب", "تلگرام", "سابسکرایب", "کانال تلگرام", "کانال یوتیوب",
    "ربات تلگرام", "آموزش", "دوره", "درآمد", "استخدام",
    # اسباب‌بازی و اقلام غیرالکترونیکی:
    "اسباب", "عروسک", "پاپیون",
    # فن‌های رایانه (ارزش بازیافت ناچیز):
    "فن کیس", "فن کامپیوتر", "فن پردازنده", "فن لپتاپ", "فن لپ تاپ",
    # مصالح ساختمانی که با جستجوی «بورد» قاطی می‌شوند:
    "سمنت", "وایت", "فایبر",
    # آگهی‌های «خریدار» (رقبا) نه فروشنده:
    "میخرم", "می خرم", "خریدار", "خرید برد", "خریدبرد",
]

# کلماتی که اگر در عنوان آگهی باشند، آگهی «پرارزش» است و با اولویت اضطراری
# (صدای زنگ بلند و مداوم در اندروید) ارسال می‌شود
HIGH_VALUE_KEYWORDS = [
    "مادربرد", "مادربورد", "برد", "پردازنده", "سی پی یو", "سیپیو", "cpu",
    "رم", "هارد", "ssd", "کارت گرافیک", "گرافیک", "گوشی", "موبایل", "آیفون",
    "آی فون", "سامسونگ", "شیائومی", "تبلت", "آیپد", "لپ تاپ", "لپتاپ",
    "پلی استیشن", "پلیستیشن", "ps3", "ps4", "ps5", "xbox", "ایکس باکس",
    "کنسول", "نینتندو", "مودم", "روتر", "سوئیچ", "سوییچ", "مداربسته",
    "دوربین", "تلویزیون", "مانیتور", "پروژکتور", "پرینتر", "تلفن", "فکس",
    "plc", "پی ال سی", "اینورتر", "کنتاکتور", "آسانسور",
]

# دسته‌های تحت پایش. هر خط = یک جستجوی جداگانه در هر دور بررسی.
#   category: شناسه دسته دیوار (الزامی — بدون آن فیلتر قیمت کار نمی‌کند)
#   query:    عبارت جستجو داخل آن دسته (اختیاری)
# برای غیرفعال کردن یک خط، آن را کامنت (#) کنید.
SEARCH_JOBS = [
    {"name": "کالای دیجیتال (کامل)", "category": "electronic-devices", "query": None},
    # موبایل و تبلت + رایانه + کنسول + صوتی و تصویری + تلفن رومیزی؛ همه با هم
    {"name": "ضبط و پخش خودرو", "category": "parts-accessories", "query": "ضبط"},
    # ضبط و سیستم صوتی خودرو در «قطعات یدکی و لوازم جانبی خودرو»
    {"name": "بورد صنعتی", "category": "tools-materials-equipment", "query": "بورد"},
    # بورد/برد صنعتی و کارت‌های صنعتی در «تجهیزات و صنعتی»
    {"name": "پی ال سی", "category": "tools-materials-equipment", "query": "plc"},
    # PLC و اتوماسیون صنعتی
    {"name": "ماژول صنعتی", "category": "tools-materials-equipment", "query": "ماژول"},
    # ماژول رله، ماژول آسانسور و ماژول‌های صنعتی
    # {"name": "لوازم خانگی برقی", "category": "appliance", "query": None},
    # ↑ اختیاری: جاروبرقی، آبمیوه‌گیری و... (طلا بسیار کم؛ پیش‌فرض خاموش)
]

# اولویت اعلان‌ها در ntfy: 4=بالا (صدای معمولی)، 5=اضطراری (زنگ مداوم اندروید)
PRIORITY_NORMAL = 4
PRIORITY_HIGH_VALUE = 5

# مسیر فایل‌ها — پیش‌فرض داخل پوشهٔ data کنار اسکریپت (در Docker به volume وصل است)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATE_FILE = os.path.join(DATA_DIR, "seen_ads.json")
LOG_FILE = os.path.join(DATA_DIR, "divar_monitor.log")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
STATE_TTL_DAYS = 21          # آگهی‌های دیده‌شده بعد از این مدت از حافظه پاک می‌شوند

# ════════════════════════════════════════════════════════════════════════════
#                          فایل تنظیمات (config.json)
# ════════════════════════════════════════════════════════════════════════════

def load_config(path):
    """خواندن config.json. اگر فایل نبود یا خراب بود، دیکشنری خالی برمی‌گردد
    (یعنی: ادامه با پیش‌فرض‌های داخلی همین فایل)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict):
            raise ValueError("ریشهٔ فایل باید یک شیء JSON (آکولاد) باشد")
        return cfg
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print("⚠ خواندن فایل تنظیمات ممکن نشد (%s: %s) — از پیش‌فرض‌های داخلی استفاده می‌شود."
              % (path, e), file=sys.stderr)
        return {}


def _as_int(value, lo=None, hi=None):
    """تبدیل به int با محدودهٔ اختیاری؛ نامعتبر/خارج از محدوده → None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    n = int(value)
    if lo is not None and n < lo:
        return None
    if hi is not None and n > hi:
        return None
    return n


def apply_config(cfg):
    """اعمال کلیدهای معتبرِ config.json روی تنظیمات جهانی برنامه.
    ساختار کامل کلیدها در README.md (بخش «فایل تنظیمات») مستند شده است."""
    global NTFY_SERVER, NTFY_TOPIC, RELAY_MODE, PRICE_MIN, PRICE_MAX, CITY_IDS
    global POLL_INTERVAL, MAX_AGE_MINUTES, MAX_PAGES_PER_JOB, REQUEST_JITTER
    global HEARTBEAT_HOURS, EXCLUDE_KEYWORDS, HIGH_VALUE_KEYWORDS, SEARCH_JOBS
    global PRIORITY_NORMAL, PRIORITY_HIGH_VALUE, STATE_FILE, LOG_FILE, STATE_TTL_DAYS
    if not cfg:
        return

    unknown = set(cfg) - {"ntfy", "scan", "filters", "jobs", "notifications", "storage"}
    if unknown:
        print("⚠ کلیدهای ناشناخته در config.json نادیده گرفته شدند: %s"
              % ", ".join(sorted(unknown)), file=sys.stderr)

    ntfy = cfg.get("ntfy") or {}
    if isinstance(ntfy.get("server"), str) and ntfy["server"].startswith("http"):
        NTFY_SERVER = ntfy["server"].rstrip("/")
    if isinstance(ntfy.get("topic"), str) and ntfy["topic"].strip():
        NTFY_TOPIC = ntfy["topic"].strip()
    if ntfy.get("relay_enabled") is True:
        RELAY_MODE = True

    scan = cfg.get("scan") or {}
    n = _as_int(scan.get("interval_seconds"), lo=30)
    if n:
        POLL_INTERVAL = n
    n = _as_int(scan.get("price_min_toman"), lo=0)
    if n is not None:
        PRICE_MIN = n
    n = _as_int(scan.get("price_max_toman"), lo=1)
    if n:
        PRICE_MAX = n
    if isinstance(scan.get("city_ids"), list) and scan["city_ids"]:
        CITY_IDS = [str(c) for c in scan["city_ids"]]
    n = _as_int(scan.get("max_ad_age_minutes"), lo=1)
    if n:
        MAX_AGE_MINUTES = n
    n = _as_int(scan.get("max_pages_per_job"), lo=1, hi=10)
    if n:
        MAX_PAGES_PER_JOB = n
    jitter = scan.get("request_jitter_seconds")
    if isinstance(jitter, list) and len(jitter) == 2:
        try:
            REQUEST_JITTER = tuple(sorted(float(x) for x in jitter))
        except (TypeError, ValueError):
            pass

    filters = cfg.get("filters") or {}
    if isinstance(filters.get("exclude_keywords"), list) and filters["exclude_keywords"]:
        EXCLUDE_KEYWORDS = [str(k).strip() for k in filters["exclude_keywords"] if str(k).strip()]
    if isinstance(filters.get("high_value_keywords"), list) and filters["high_value_keywords"]:
        HIGH_VALUE_KEYWORDS = [str(k).strip() for k in filters["high_value_keywords"] if str(k).strip()]

    jobs = cfg.get("jobs")
    if isinstance(jobs, list) and jobs:
        clean = []
        for j in jobs:
            if isinstance(j, dict) and str(j.get("category") or "").strip():
                q = j.get("query")
                clean.append({"name": str(j.get("name") or j["category"]),
                              "category": str(j["category"]).strip(),
                              "query": (str(q).strip() or None) if q else None})
        if clean:
            SEARCH_JOBS = clean
        else:
            print("⚠ لیست jobs در config.json معتبر نبود — دسته‌های داخلی استفاده می‌شوند.",
                  file=sys.stderr)

    notif = cfg.get("notifications") or {}
    n = _as_int(notif.get("heartbeat_hours"), lo=0)
    if n is not None:
        HEARTBEAT_HOURS = n
    n = _as_int(notif.get("priority_normal"), lo=1, hi=5)
    if n:
        PRIORITY_NORMAL = n
    n = _as_int(notif.get("priority_high_value"), lo=1, hi=5)
    if n:
        PRIORITY_HIGH_VALUE = n

    storage = cfg.get("storage") or {}
    v = storage.get("state_file")
    if isinstance(v, str) and v.strip():
        p = v.strip()
        STATE_FILE = p if os.path.isabs(p) else os.path.join(BASE_DIR, p)
    v = storage.get("log_file")
    if isinstance(v, str) and v.strip():
        p = v.strip()
        LOG_FILE = p if os.path.isabs(p) else os.path.join(BASE_DIR, p)
    n = _as_int(storage.get("seen_ttl_days"), lo=1)
    if n:
        STATE_TTL_DAYS = n

# ════════════════════════════════════════════════════════════════════════════
#                        تنظیمات فنی (نیازی به تغییر نیست)
# ════════════════════════════════════════════════════════════════════════════

API_SEARCH = "https://api.divar.ir/v8/postlist/w/search"
TIMEOUT = 25
HTTP_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8",
    "Content-Type": "application/json",
    "Origin": "https://divar.ir",
    "Referer": "https://divar.ir/",
}

TZ_TEHRAN = timezone(timedelta(hours=3, minutes=30))
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_TO_FA = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")

RUN_QUIET = False          # با --quiet فعال می‌شود
NO_NOTIFY = False          # با --no-notify فعال می‌شود
RELAY_MODE = False         # با --relay فعال می‌شود (ارسال اعلان از رلهٔ گوگل‌ترنسلیت)


class ApiException(Exception):
    """خطای تماس با سرور دیوار."""
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


# ════════════════════════════════════════════════════════════════════════════
#                                 ابزارها
# ════════════════════════════════════════════════════════════════════════════

def log(message):
    """ثبت پیام در کنسول و فایل لاگ با ساعت تهران."""
    line = "[%s] %s" % (datetime.now(TZ_TEHRAN).strftime("%Y-%m-%d %H:%M:%S"), message)
    if not RUN_QUIET:
        try:
            print(line, flush=True)
        except UnicodeEncodeError:
            print(line.encode("ascii", "replace").decode(), flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_FILE) or ".", exist_ok=True)
        # اگر لاگ از ۵ مگابایت گذشت، از نو شروع کن
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 5_000_000:
            with open(LOG_FILE, "w", encoding="utf-8"):
                pass
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def to_int(text):
    """«۴۹۰,۰۰۰ تومان» → 490000 ؛ اگر رقم نبود None."""
    digits = "".join(ch for ch in str(text).translate(_FA_DIGITS) if ch.isdigit())
    return int(digits) if digits else None


def to_fa(num):
    """تبدیل عدد به رقم فارسی."""
    return str(num).translate(_TO_FA)


def toman_short(price):
    """490000 → «۴۹۰ هزار تومان» ، 1000000 → «۱ میلیون تومان»."""
    if price >= 1_000_000:
        s = ("%.1f" % (price / 1_000_000)).rstrip("0").rstrip(".")
        return s.translate(_TO_FA) + " میلیون تومان"
    if price >= 1000 and price % 1000 == 0:
        return to_fa(price // 1000) + " هزار تومان"
    return to_fa(price) + " تومان"


def parse_sort_date(text):
    """«2026-11-27T18:26:07.55Z» → datetime یو‌تی‌سی یا None."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text)[:19] + "+00:00")
    except ValueError:
        return None


def parse_relative_minutes(text):
    """«یک ربع پیش» → 15 ، «۳ ساعت پیش» → 180 ؛ ناشناخته → None (پشتیبان sort_date)."""
    if not text:
        return None
    t = str(text)
    if "لحظه" in t or "همین حالا" in t:
        return 0
    n = to_int(t)
    if "نیم ساعت" in t:
        return 30
    if "ربع" in t:
        return (n * 15) if n else 15
    if n is not None:
        if "دقیقه" in t:
            return n
        if "ساعت" in t:
            return n * 60
        if "روز" in t:
            return n * 60 * 24
        if "هفته" in t:
            return n * 60 * 24 * 7
    if "دیروز" in t or "پریروز" in t:
        return 60 * 24
    if "هفته" in t:
        return 60 * 24 * 7
    return None


def fold_title(title):
    """ساده‌سازی عنوان برای مقایسه (حذف نیم‌فاصله و یکسان‌سازی ک/گ و...)."""
    t = str(title or "").replace("‌", " ").replace("ـ", "")
    return t.lower()


# ════════════════════════════════════════════════════════════════════════════
#                              لایهٔ HTTP
# ════════════════════════════════════════════════════════════════════════════

def http_json(url, payload=None, timeout=TIMEOUT, retries=2):
    """درخواست GET/POST و برگرداندن JSON. خطاهای موقتی را با فاصله دوباره می‌گیرد."""
    last_error = None
    for attempt in range(retries + 1):
        try:
            data = None
            if payload is not None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=data, headers=HTTP_HEADERS,
                                         method="POST" if data is not None else "GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
                return json.loads(body) if body.strip() else {}
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:180]
            except Exception:
                pass
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                wait = 6 * (attempt + 1) + random.uniform(1, 4)
                log("⏳ خطای موقت سرور (%s)؛ %.0f ثانیه صبر و تلاش مجدد..." % (e.code, wait))
                time.sleep(wait)
                last_error = ApiException("HTTP %s: %s" % (e.code, detail), e.code)
                continue
            if e.code == 403:
                raise ApiException("دسترسی به دیوار مسدود شد (403) — چک بات یا محدودیت IP", 403)
            raise ApiException("HTTP %s: %s" % (e.code, detail), e.code)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries:
                wait = 6 * (attempt + 1) + random.uniform(1, 4)
                log("⏳ خطای شبکه (%s)؛ %.0f ثانیه صبر و تلاش مجدد..." % (type(e).__name__, wait))
                time.sleep(wait)
                last_error = ApiException("خطای شبکه: %s" % e)
                continue
            raise ApiException("خطای شبکه: %s" % e)
    raise last_error or ApiException("خطای ناشناخته")


# ════════════════════════════════════════════════════════════════════════════
#                            جستجوی دیوار
# ════════════════════════════════════════════════════════════════════════════

def divar_search(category, query=None, pagination=None):
    """جستجوی آگهی‌ها در دیوار با فیلتر قیمت و مرتب‌سازی بر اساس تازه‌ترین.

    نکتهٔ مهم: فیلتر قیمت و مرتب‌سازی فقط وقتی اعمال می‌شود که «دسته» در
    پارامترها باشد؛ به همین دلیل همهٔ جستجوهای برنامه دسته دارند.
    """
    form_data = {
        "category": {"str": {"value": category}},
        "price": {"number_range": {"minimum": str(PRICE_MIN), "maximum": str(PRICE_MAX)}},
        "sort": {"str": {"value": "sort_date"}},
    }
    search_data = {"form_data": {"data": form_data}}
    if query:
        search_data["query"] = query
    body = {"city_ids": CITY_IDS, "search_data": search_data}
    if pagination:
        body["pagination_data"] = {
            "@type": "type.googleapis.com/post_list.PaginationData",
            "last_post_date": pagination.get("last_post_date"),
            "page": int(pagination.get("page", 1)) + 1,
            "layer_page": int(pagination.get("page", 1)) + 1,
        }
    return http_json(API_SEARCH, body)


def parse_widget(widget):
    """تبدیل یک سطر نتیجهٔ دیوار به دیکشنری آگهی؛ برای سطرهای غیرآگهی None."""
    if not isinstance(widget, dict) or widget.get("widget_type") != "POST_ROW":
        return None
    d = widget.get("data") or {}
    info = ((widget.get("action_log") or {}).get("server_side_info") or {}).get("info") or {}
    web = ((d.get("action") or {}).get("payload") or {}).get("web_info") or {}

    token = d.get("token") or info.get("post_token") or ""
    if not token:
        return None

    price_text = d.get("middle_description_text") or ""
    price = to_int(price_text) if "تومان" in price_text else None

    posted = parse_sort_date(info.get("sort_date"))
    age_min = None
    if posted:
        age_min = (datetime.now(timezone.utc) - posted).total_seconds() / 60.0
    else:
        rel = parse_relative_minutes(d.get("bottom_description_text") or "")
        if rel is not None:
            age_min = float(rel)

    city = web.get("city_persian") or ""
    district = web.get("district_persian") or ""
    place = "، ".join(x for x in (city, district) if x)

    return {
        "token": token,
        "title": (d.get("title") or "").strip(),
        "price": price,
        "price_text": price_text,
        "place": place,
        "city": city,
        "time_text": d.get("bottom_description_text") or "",
        "condition": d.get("top_description_text") or "",
        "promoted": bool(d.get("red_text")),
        "posted": posted,
        "age_min": age_min,
        "url": "https://divar.ir/v/" + token,
        "image": d.get("image_url") or "",
    }


# برای تطبیق مقاوم در برابر نیم‌فاصله: فاصله/نیم‌فاصله/کشیده/نشانه‌های جهت
_COMPACT_STRIP_RE = re.compile(r"[\s\u200c\u200e\u200f\u0640]+")


def compact_title(title):
    """فرم «فشرده» عنوان: بدون هیچ فاصله، نیم‌فاصله و کشیده‌ای.

    کاربرد: بعضی آگهی‌ها برای دور زدن فیلتر، کلمه را با نیم‌فاصله می‌نویسند
    (مثل «کا‌ور» به‌جای «کاور»)؛ مقایسهٔ فشرده این ترفند را خنثی می‌کند."""
    return _COMPACT_STRIP_RE.sub("", fold_title(title))


def keyword_hit(keywords, title):
    """آیا یکی از کلیدواژه‌ها در عنوان هست؟ (تطبیق دو سطحی)

    سطح ۱ (عادی): کلیدواژه در عنوانِ ساده‌شده.
    سطح ۲ (فشرده): کلیدواژهٔ بدون‌فاصله در عنوانِ بدون‌فاصله — فقط برای
    کلیدواژه‌های ۳ نویسه یا بیشتر (کلیدواژه‌های خیلی کوتاه مثل «رم» در
    سطح ۲ خطای مثبت کاذب می‌دهند و فقط در سطح ۱ بررسی می‌شوند)."""
    t = fold_title(title)
    tc = None
    for k in keywords:
        kf = fold_title(k)
        if kf and kf in t:
            return True
        kc = _COMPACT_STRIP_RE.sub("", kf)
        if len(kc) >= 3:
            if tc is None:
                tc = compact_title(title)
            if kc in tc:
                return True
    return False


def is_high_value(title):
    """آیا عنوان روی کالای پرارزش دلالت دارد؟ (اعلان با اولویت اضطراری)"""
    return keyword_hit(HIGH_VALUE_KEYWORDS, title)


def is_excluded(title):
    """آیا عنوان باید حذف شود؟ (لوازم جانبی، اسپم، کالای مجازی و...)"""
    return keyword_hit(EXCLUDE_KEYWORDS, title)


def ad_is_target(ad):
    """آیا این آگهی واجد شرایط اعلان است؟ (قیمت در بازه، تازه، بدون کلمهٔ حذفی)"""
    if ad["price"] is None or not (PRICE_MIN <= ad["price"] <= PRICE_MAX):
        return False, "خارج از بازه قیمت"
    if ad["age_min"] is None or ad["age_min"] > MAX_AGE_MINUTES:
        return False, "قدیمی یا زمان نامشخص"
    if is_excluded(ad["title"]):
        return False, "عنوان حذف‌شده (لوازم جانبی)"
    return True, ""


# ════════════════════════════════════════════════════════════════════════════
#                          حافظهٔ آگهی‌های دیده‌شده
# ════════════════════════════════════════════════════════════════════════════

def default_state():
    return {"seen": {}, "stats": {"notified": 0, "cycles": 0, "started": time.time()},
            "first_run_done": False, "last_heartbeat": 0.0}


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
        state.setdefault("seen", {})
        state.setdefault("stats", {"notified": 0, "cycles": 0, "started": time.time()})
        state.setdefault("first_run_done", False)
        state.setdefault("last_heartbeat", 0.0)
        return state
    except (OSError, ValueError):
        return default_state()


def save_state(state):
    """نوشتن اتمیکی وضعیت + پاک کردن آگهی‌های قدیمی‌تر از STATE_TTL_DAYS."""
    cutoff = time.time() - STATE_TTL_DAYS * 86400
    state["seen"] = {t: ts for t, ts in state["seen"].items() if ts >= cutoff}
    tmp = STATE_FILE + ".tmp"
    try:
        os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)
    except OSError as e:
        log("⚠ نتوانستم فایل وضعیت را بنویسم: %s" % e)


# ════════════════════════════════════════════════════════════════════════════
#                              اعلان ntfy
# ════════════════════════════════════════════════════════════════════════════

def ntfy_relay_publish(payload, timeout=15):
    """ارسال اعلان به ntfy از طریق رلهٔ گوگل‌ترنسلیت (حالت --relay).

    وقتی سرور ntfy مستقیماً در دسترس نیست، درخواست به‌صورت GET از پروکسی
    مترجم گوگل (translate.goog) عبور داده می‌شود: فیلدهای اعلان به‌صورت
    پارامترهای کوئری ارسال می‌شوند و پاسخ موفق، JSON اعلان ntfy است.
    """
    topic = payload.get("topic") or NTFY_TOPIC
    params = {}
    if payload.get("title"):
        params["title"] = payload["title"]
    if payload.get("message"):
        params["message"] = payload["message"]
    if payload.get("tags"):
        params["tags"] = ",".join(payload["tags"])
    if payload.get("priority"):
        params["priority"] = str(payload["priority"])
    if payload.get("click"):
        params["click"] = payload["click"]
    icon = payload.get("icon") or ""
    if icon.startswith("http"):
        params["icon"] = icon
    # میزبان ntfy به شکل رلهٔ گوگل‌ترنسلیت درمی‌آید: ntfy.sh → ntfy-sh.translate.goog
    host = urllib.parse.urlparse(NTFY_SERVER).hostname or "ntfy.sh"
    base = "https://" + host.replace(".", "-") + ".translate.goog"
    url = "%s/%s/publish?%s&_x_tr_sl=en&_x_tr_tl=es" % (
        base, topic, urllib.parse.urlencode(params))

    last_err = "علت نامشخص"
    for attempt in (1, 2):              # یک تلاش + حداکثر یک تکرار
        if attempt > 1:
            time.sleep(2)
        try:
            req = urllib.request.Request(url, method="GET",
                                         headers={"User-Agent": HTTP_HEADERS["User-Agent"]})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
            if '"event"' in body:       # پاسخ JSON خودِ ntfy دریافت شد
                return True
            last_err = "پاسخ رله JSON اعلان نبود (احتمالاً صفحهٔ کپچای گوگل)"
        except Exception as e:
            last_err = str(e)
    log("⚠ ارسال اعلان از طریق رلهٔ گوگل‌ترنسلیت ناموفق بود: %s" % last_err)
    return False


def ntfy_publish(title, message, priority=None, tags=None, click=None, icon=None):
    """ارسال اعلان به ntfy (روش JSON برای پشتیبانی کامل متن فارسی).
    در حالت --no-notify چیزی ارسال نمی‌شود ولی موفقیت فرض می‌گردد (حالت تست).
    در حالت --relay به‌جای POST مستقیم، از رلهٔ گوگل‌ترنسلیت استفاده می‌شود."""
    if NO_NOTIFY:
        log("🔕 (حالت بدون اعلان) ارسال فرضی: %s" % title)
        return True
    if priority is None:
        priority = PRIORITY_NORMAL
    payload = {
        "topic": NTFY_TOPIC,
        "title": title,
        "message": message,
        "priority": priority,
        "tags": tags or ["moneybag"],
    }
    if click:
        payload["click"] = click
    if icon and icon.startswith("http"):
        payload["icon"] = icon
    if RELAY_MODE:
        return ntfy_relay_publish(payload)
    try:
        http_json(NTFY_SERVER + "/", payload, timeout=15, retries=0)
        return True
    except ApiException as e:
        if e.status is None:
            # خطای شبکه: روش هدر هم بی‌فایده است؛ آگهی دیده‌نشده می‌ماند و دور بعدی دوباره تلاش می‌شود
            log("⚠ دسترسی به ntfy برقرار نشد (%s)؛ بعداً دوباره تلاش می‌شود." % e)
            return False
        # خطای HTTP از سرور (مثلاً نسخهٔ قدیمی ntfy) → روش هدر را امتحان کن
    except Exception:
        pass
    # روش پشتیبان: ارسال با هدر (عنوان فارسی به‌صورت بایت UTF-8)
    try:
        headers = {
            "Title": title.encode("utf-8").decode("latin-1"),
            "Priority": {3: "default", 4: "high", 5: "urgent"}.get(priority, "high"),
            "Tags": ",".join(tags or ["moneybag"]),
        }
        if click:
            headers["Click"] = click
        if icon and icon.startswith("http"):
            headers["Icon"] = icon
        req = urllib.request.Request(NTFY_SERVER + "/" + NTFY_TOPIC,
                                     data=message.encode("utf-8"), headers=headers,
                                     method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
        return True
    except Exception as e:
        log("⚠ ارسال اعلان ntfy ناموفق بود: %s" % e)
        return False


def notify_ad(ad):
    """اعلان یک آگهی جدید؛ پرارزش‌ها با اولویت اضطراری و ⭐."""
    high = is_high_value(ad["title"])
    star = "⭐ " if high else ""
    title = "%s%s | %s" % (star, ad["title"][:70], toman_short(ad["price"]))
    parts = []
    if ad["place"]:
        parts.append("📍 " + ad["place"])
    if ad["time_text"]:
        parts.append("🕐 " + ad["time_text"])
    if ad["condition"]:
        parts.append("🏷 " + ad["condition"])
    if ad["promoted"]:
        parts.append("🛒 آگهی تبلیغاتی (پله)")
    parts.append("🔗 " + ad["url"])
    message = "\n".join(parts)
    tags = ["moneybag", "fire"] if high else ["moneybag"]
    ok = ntfy_publish(title, message,
                      priority=PRIORITY_HIGH_VALUE if high else PRIORITY_NORMAL,
                      tags=tags, click=ad["url"], icon=ad["image"])
    if ok:
        log("🔔 اعلان ارسال شد: %s (%s)" % (ad["title"][:50], toman_short(ad["price"])))
    return ok


# ════════════════════════════════════════════════════════════════════════════
#                            حلقهٔ بررسی اصلی
# ════════════════════════════════════════════════════════════════════════════

class Monitor:
    def __init__(self, interval):
        self.interval = interval
        self.state = load_state()
        self.block_multiplier = 1.0          # ضریب کند شدن هنگام بلاک/خطا
        self.last_block_alert = 0.0
        self.last_error_alert = 0.0
        self.consecutive_errors = 0

    # ---------- مدیریت بلاک و خطا ----------
    def alert_once(self, key, title, message, min_gap):
        """ارسال هشدار به ntfy حداکثر یک‌بار در هر بازهٔ زمانی."""
        now = time.time()
        if now - getattr(self, key) < min_gap:
            return
        setattr(self, key, now)
        ntfy_publish(title, message, priority=4, tags=["rotating_light"])

    def handle_block(self, err, status=None):
        """کند شدن خودکار هنگام محدودیت شدن IP (403) یا محدودیت نرخ (429)."""
        self.block_multiplier = min(self.block_multiplier * 2.0, 8.0)
        log("🚫 محدودیت دسترسی (%s)؛ فاصلهٔ بررسی موقتاً %.0f برابر شد."
            % (status or "دلیل نامشخص", self.block_multiplier))
        self.alert_once("last_block_alert", "🚨 ربات طلادار: دسترسی به دیوار محدود شد!",
                        "سرور دیوار درخواست‌ها را نمی‌پذیرد (%s — %s).\n"
                        "برنامه خودش کند شده و ادامه می‌دهد. اگر تکرار شد:\n"
                        "• IP سرور را عوض کنید\n"
                        "• فاصلهٔ بررسی را بیشتر کنید (مثلاً --interval 300)"
                        % (status or "?", err),
                        min_gap=1800)

    # ---------- یک دور کامل بررسی ----------
    def run_cycle(self):
        first_cycle = not self.state["first_run_done"]
        now = time.time()
        notified_this_cycle = 0
        fresh_seen_first_run = 0
        total_new_tokens = 0
        had_error = False

        for job_idx, job in enumerate(SEARCH_JOBS):
            if job_idx:
                time.sleep(random.uniform(*REQUEST_JITTER))
            job_label = job["name"]
            job_new = 0
            job_ads = 0
            pagination = None
            for page in range(1, MAX_PAGES_PER_JOB + 1):
                try:
                    res = divar_search(job["category"], job.get("query"), pagination)
                except ApiException as e:
                    had_error = True
                    if e.status in (403, 429):
                        self.handle_block(e, e.status)
                    else:
                        log("⚠ خطا در جستجوی «%s»: %s" % (job_label, e))
                    break

                widgets = res.get("list_widgets") or []
                ads = [a for a in (parse_widget(w) for w in widgets) if a]
                job_ads += len(ads)
                if not ads:
                    break

                for ad in ads:
                    token = ad["token"]
                    if token in self.state["seen"]:
                        continue
                    total_new_tokens += 1
                    ok, reason = ad_is_target(ad)
                    if ok and first_cycle:
                        # دور اول: فقط ثبت، بدون اعلان (جلوگیری از بمباران پیام‌های قدیمی)
                        fresh_seen_first_run += 1
                        self.state["seen"][token] = now
                    elif ok:
                        if NO_NOTIFY or notify_ad(ad):
                            if not NO_NOTIFY:
                                notified_this_cycle += 1
                                job_new += 1
                                self.state["stats"]["notified"] += 1
                            self.state["seen"][token] = now
                        # اگر ارسال اعلان شکست بخورد، آگهی دیده‌نشده می‌ماند
                        # تا در دور بعدی دوباره تلاش شود.
                    else:
                        # خارج از معیارها (قدیمی / قیمت / عنوان حذفی) — فقط ثبت
                        self.state["seen"][token] = now

                # اگر آخرین آگهیِ صفحه هنوز تازه است و صفحهٔ بعدی وجود دارد، برو عمیق‌تر
                last_age = ads[-1]["age_min"]
                pag = res.get("pagination") or {}
                has_next = bool(pag.get("has_next_page")) and bool((pag.get("data") or {}).get("last_post_date"))
                if has_next and last_age is not None and last_age <= MAX_AGE_MINUTES \
                        and page < MAX_PAGES_PER_JOB:
                    pagination = pag.get("data")
                    time.sleep(random.uniform(*REQUEST_JITTER))
                    continue
                break

            status = ""
            if job_new:
                status = " | %d اعلان 🔔" % job_new
            log("• %s: %d آگهی بررسی شد%s" % (job_label, job_ads, status))

        # پایان دور
        self.state["stats"]["cycles"] += 1
        if had_error:
            self.consecutive_errors += 1
            if self.consecutive_errors >= 3:
                self.alert_once("last_error_alert", "⚠️ ربات طلادار: خطاهای پیاپی در دسترسی به دیوار",
                                "سه دور بررسی پشت‌سرهم با خطا تمام شد. لاگ را ببینید:\n"
                                "%s\nاتصال اینترنت و IP سرور را بررسی کنید." % LOG_FILE,
                                min_gap=3600)
        else:
            self.consecutive_errors = 0
            self.block_multiplier = max(1.0, self.block_multiplier * 0.85)

        if first_cycle:
            self.state["first_run_done"] = True
            self.state["last_heartbeat"] = now
            log("🏁 دور اول کامل شد: %d آگهی در حافظه ثبت شد (%d مورد واجد شرایط) — بدون اعلان."
                % (len(self.state["seen"]), fresh_seen_first_run))
            ntfy_publish("🟢 ربات شکار طلادار شروع به کار کرد",
                         "پایش دیوار فعال است:\n"
                         "• محدوده: %s\n"
                         "• قیمت: %s تا %s\n"
                         "• %d دستهٔ جستجو | هر %d ثانیه\n"
                         "• %d آگهی فعلی ثبت شد؛ از این به بعد فقط آگهی‌های جدید اطلاع‌رسانی می‌شوند."
                         % ("کل آذربایجان شرقی" if CITY_IDS == ["891"] else "شهرهای انتخابی",
                            toman_short(PRICE_MIN), toman_short(PRICE_MAX),
                            len(SEARCH_JOBS), self.interval, len(self.state["seen"])),
                         priority=3, tags=["white_check_mark"])

        # ضربان قلب دوره‌ای
        if HEARTBEAT_HOURS and now - self.state.get("last_heartbeat", 0) > HEARTBEAT_HOURS * 3600:
            self.state["last_heartbeat"] = now
            st = self.state["stats"]
            up_hours = (time.time() - st["started"]) / 3600
            ntfy_publish("💓 ربات طلادار فعال است",
                         "از شروع: %s اعلان ارسال شده | %d دور بررسی | %.1f ساعت فعالیت"
                         % (to_fa(st["notified"]), to_fa(st["cycles"]), up_hours),
                         priority=3, tags=["white_check_mark"])

        save_state(self.state)
        return notified_this_cycle, total_new_tokens

    # ---------- حلقهٔ بی‌نهایت ----------
    def run_forever(self):
        """اجرای دائمی با «زمان‌بند داخلی پایتون» (ماژول sched).

        برخلاف حلقهٔ while + sleep، زمان‌بندی با scheduler.enterabs انجام
        می‌شود و مدتِ طول کشیدهٔ هر دور هم در محاسبهٔ زمان دور بعد لحاظ
        می‌گردد؛ بدون هیچ نیازی به systemd یا cron."""
        scheduler = sched.scheduler(time.time, time.sleep)
        log("🥇 ربات شکار طلادار راه‌اندازی شد — استان آذربایجان شرقی | قیمت %s تا %s | هر %d ثانیه"
            % (toman_short(PRICE_MIN), toman_short(PRICE_MAX), self.interval))

        def run_scheduled_cycle():
            started = time.time()
            try:
                notified, _ = self.run_cycle()
                if notified:
                    log("✅ این دور: %d آگهی جدید اعلان شد." % notified)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                self.consecutive_errors += 1
                log("⚠ خطای غیرمنتظره در دور بررسی: %s" % e)
                if self.consecutive_errors >= 3:
                    self.alert_once("last_error_alert", "⚠️ ربات طلادار: خطاهای پیاپی",
                                    "بررسی لاگ لازم است: %s" % LOG_FILE, min_gap=3600)
            # زمان‌بندی دور بعدی؛ اگر این دور کند طول کشیده باشد فاصله کم می‌شود
            wait = max(20.0, self.interval * self.block_multiplier - (time.time() - started))
            log("😴 %.0f ثانیه تا دور بعدی..." % wait)
            scheduler.enterabs(time.time() + wait, 1, run_scheduled_cycle)

        scheduler.enter(0, 1, run_scheduled_cycle)   # اولین دور: بلافاصله
        try:
            scheduler.run()
        except KeyboardInterrupt:
            log("خروج با Ctrl+C — خداحافظ!")


# ════════════════════════════════════════════════════════════════════════════
#                                  main
# ════════════════════════════════════════════════════════════════════════════

def main():
    global RUN_QUIET, NO_NOTIFY, RELAY_MODE, NTFY_TOPIC, POLL_INTERVAL
    parser = argparse.ArgumentParser(
        description="ربات شکار طلادار — مانیتور لحظه‌ای آگهی‌های الکترونیکی دیوار در آذربایجان شرقی",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--once", action="store_true", help="فقط یک دور بررسی و خروج")
    parser.add_argument("--test-notify", action="store_true", help="ارسال یک پیام تست به ntfy")
    parser.add_argument("--status", action="store_true", help="نمایش وضعیت و آمار")
    parser.add_argument("--reset", action="store_true", help="پاک کردن حافظهٔ آگهی‌های دیده‌شده")
    parser.add_argument("--config", metavar="PATH",
                        help="مسیر فایل تنظیمات JSON (پیش‌فرض: config.json کنار اسکریپت)")
    parser.add_argument("--interval", type=int, metavar="SEC", help="فاصلهٔ بررسی بر حسب ثانیه")
    parser.add_argument("--topic", metavar="NAME", help="موضوع ntfy (پیش‌فرض: %s)" % NTFY_TOPIC)
    parser.add_argument("--no-notify", action="store_true", help="بدون ارسال اعلان (تست)")
    parser.add_argument("--relay", action="store_true",
                        help="ارسال اعلان‌ها از طریق رلهٔ گوگل‌ترنسلیت (برای وقتی ntfy.sh در دسترس نیست)")
    parser.add_argument("--quiet", action="store_true", help="خروجی کمتر در کنسول")
    args = parser.parse_args()

    RUN_QUIET = args.quiet
    NO_NOTIFY = args.no_notify

    # ─── اولویت تنظیمات: پیش‌فرض‌های داخلی ← config.json ← آرگومان‌های CLI ───
    cfg_path = os.path.abspath(args.config or CONFIG_FILE)
    if args.config and not os.path.isfile(cfg_path):
        sys.exit("⚠ فایل تنظیمات یافت نشد: %s" % cfg_path)
    apply_config(load_config(cfg_path))

    if args.relay:
        RELAY_MODE = True
    if args.topic:
        NTFY_TOPIC = args.topic
    if args.interval:
        POLL_INTERVAL = max(30, args.interval)

    if args.test_notify:
        ok = ntfy_publish("✅ تست ربات شکار طلادار",
                          "اگر این پیام را دیدید، اتصال ntfy سالم است.\n"
                          "موضوع: %s\nبه‌زودی آگهی‌های طلادار دیوار همین‌جا اطلاع‌رسانی می‌شوند!" % NTFY_TOPIC,
                          priority=4, tags=["white_check_mark", "moneybag"])
        print("ارسال تست: %s" % ("موفق ✓" if ok else "ناموفق ✗"))
        sys.exit(0 if ok else 1)

    if args.reset:
        for path in (STATE_FILE, STATE_FILE + ".tmp"):
            try:
                os.remove(path)
            except OSError:
                pass
        print("حافظهٔ آگهی‌های دیده‌شده پاک شد. دور بعدی مثل اولین دور عمل می‌کند.")
        return

    if args.status:
        state = load_state()
        st = state["stats"]
        print("وضعیت ربات شکار طلادار")
        print("─" * 52)
        print("آدرس ntfy                : %s/%s" % (NTFY_SERVER, NTFY_TOPIC))
        print("فایل تنظیمات            : %s" % cfg_path)
        if RELAY_MODE:
            print("روش ارسال اعلان           : رلهٔ گوگل‌ترنسلیت (--relay یا ntfy.relay_enabled)")
        print("محدوده جغرافیایی          : %s" %
              ("کل آذربایجان شرقی" if CITY_IDS == ["891"] else "، ".join(CITY_IDS)))
        print("بازه قیمت                : %s تا %s" % (toman_short(PRICE_MIN), toman_short(PRICE_MAX)))
        print("فاصله بررسی              : هر %s ثانیه" % to_fa(POLL_INTERVAL))
        print("دسته‌های فعال             : %s" % to_fa(len(SEARCH_JOBS)))
        print("─" * 52)
        print("آگهی‌های ثبت‌شده در حافظه : %s" % to_fa(len(state["seen"])))
        print("کل اعلان‌های ارسال‌شده   : %s" % to_fa(st["notified"]))
        print("دورهای بررسی             : %s" % to_fa(st["cycles"]))
        if st["cycles"]:
            print("زمان شروع                : %s" %
                  datetime.fromtimestamp(st["started"], TZ_TEHRAN).strftime("%Y-%m-%d %H:%M"))
        print("اولین دور انجام شده      : %s" % ("بله" if state["first_run_done"] else "نه"))
        print("فایل وضعیت               : %s" % STATE_FILE)
        return

    monitor = Monitor(POLL_INTERVAL)
    if args.once:
        notified, new_tokens = monitor.run_cycle()
        print("دور بررسی انجام شد: %s آگهی جدید دیده شد، %s اعلان ارسال شد."
              % (to_fa(new_tokens), to_fa(notified)))
        return

    try:
        monitor.run_forever()
    except KeyboardInterrupt:
        log("خروج با Ctrl+C — خداحافظ!")


if __name__ == "__main__":
    if sys.version_info < (3, 7):
        sys.exit("این اسکریپت به پایتون ۳.۷ یا بالاتر نیاز دارد.")
    main()
