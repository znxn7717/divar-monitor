#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ربات شکار طلادار دیوار.

پایش آگهی‌های الکترونیکی دیوار در **کل ایران** و اعلان فوری آگهی‌های تازهٔ
باارزش (قابل استرداد طلا: گوشی، مادربرد، پردازنده، رم، هارد، کنسول، بورد
صنعتی و ...) به موضوع ntfy.

تنها منبع تنظیمات: config.json (الزامی) — پیش‌فرض داخلی و آرگومان خط فرمان
وجود ندارد. فقط کتابخانهٔ استاندارد پایتون ۳.۷+.

ماژول ارزیابی هوش مصنوعی (اختیاری) فقط با ai.enabled=true فعال می‌شود؛
با هر سرویس AI سازگار با OpenAI (نشانی ai.base_url، مدل ai.model و کلیدهای
ai.api_keys از config.json — فراخوانی‌ها به‌نوبت بین کلیدها پخش می‌شوند
و هر کلید سهمیهٔ فراخوانی/توکن روزانهٔ خودش را دارد) و قیمت روز طلا، سود خرید
را برای استخراج طلا می‌سنجد (خریدار در تبریز است).

اجرا: python3 divar_gold_monitor.py   یا   docker compose up -d --build
"""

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "seen_ads.json")
LOG_PATH = os.path.join(BASE_DIR, "data", "divar_monitor.log")

DIVAR_URL = "https://api.divar.ir/v8/postlist/w/search"
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                  " (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://divar.ir",
    "Referer": "https://divar.ir/",
}
REQUEST_JITTER = (2.0, 4.5)      # فاصلهٔ تصادفی بین درخواست‌های صفحه‌بندی (ثانیه)
SEEN_TTL_DAYS = 21               # عمر رکوردهای حافظهٔ آگهی‌های دیده‌شده (روز)
LOG_MAX_BYTES = 5 * 1024 * 1024  # چرخش لاگ در ۵ مگابایت

# ساختار الزامی config.json — کلید غایب یا با نوع اشتباه = توقف با پیام روشن
CONFIG_SPEC = {
    "ntfy": {"server": str, "topic": str, "relay_enabled": bool},
    "scan": {"interval_seconds": int, "city_ids": list, "price_min_toman": int,
             "price_max_toman": int, "max_ad_age_minutes": int,
             "max_pages_per_job": int},
    "filters": {"exclude_keywords": list, "high_value_keywords": list,
                "broken_keywords": list},
    "notifications": {"heartbeat_hours": int},
    "ai": {"enabled": bool, "base_url": str, "api_keys": list, "model": str},
    "jobs": list,
}

# کلیدهای اختیاری بخش ai: اگر در config.json نباشند برنامه بی‌خطا با
# پیش‌فرض خود مدل کار می‌کند (سهمیه‌ها غایب = ۰ = بدون سقف) و اگر باشند
# اعتبارسنجی می‌شوند. در CONFIG_SPEC نیستند تا نبودشان خطا ندهد و
# حضورشان هم به‌عنوان کلید ناشناخته گزارش نمی‌شود.
CONFIG_OPTIONAL = {"ai.reasoning_effort", "ai.max_completion_tokens",
                   "ai.daily_call_limit", "ai.daily_token_limit"}

CFG = {}


# --------------------------- ابزارهای کوچک ---------------------------
def log(message):
    """چاپ در کنسول + درج در فایل لاگ (با چرخش در ۵ مگابایت)."""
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
_SQUASH_RE = re.compile(r"[\s\u200c\u200f\u200eـ.,،؛:…_\-+/\\()\[\]{}«»\"'؟?!*#٪%]+")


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


def keyword_hit(title, keywords):
    """آیا یکی از کلیدواژه‌ها در عنوان هست؟ کلیدواژه‌های کوتاه (تا ۳ نویسه،
    مثل «رم») فقط به‌صورت کلمهٔ کامل می‌خورند؛ بقیه روی متنِ بدون فاصله و
    علائم (حذف فاصله/نیم‌فاصله/کشیده/نقطه و...) تا «کا‌ور»، «سیم کارت» و
    «اک.انت» (نقطه‌گذاری‌شدهٔ «اکانت») همیشه گرفته شوند."""
    words = set(_SQUASH_RE.split(title.lower()))
    squashed = _SQUASH_RE.sub("", title).lower()
    for keyword in keywords:
        k = _SQUASH_RE.sub("", keyword).lower()
        if len(k) <= 3:
            if keyword.lower() in words:
                return True
        elif k in squashed:
            return True
    return False


def is_phone_number_title(title):
    """عنوانی که فقط شمارهٔ تماس است (مثل «۰۹۱۲.۹۶۴.۹۹.۶۰»)؟ چنین عنوان‌هایی در
    واقعیت آگهی خدمات/فروش خط‌اند نه کالای الکترونیکی — با AI روشن بدون صرف
    سهمیهٔ روزانه رد می‌شوند (AI در لاگ واقعی همین کار را می‌کرد)."""
    stripped = _SQUASH_RE.sub("", title).translate(FA2EN)
    digits = re.sub(r"\D", "", stripped)
    return len(digits) >= 8 and digits == stripped


def http(url, payload=None, timeout=30, extra_headers=None, browser_headers=True):
    """GET/POST با تا ۳ تلاش برای خطاهای شبکه‌ای. خروجی: (کد وضعیت, متن).

    browser_headers=False برای فراخوانی سرویس‌های AI است: هدرهای
    Origin/Referer مخصوص اسکرپینگ دیوار حذف می‌شوند چون برخی گیت‌وی‌ها
    مبدأ غریبه را با خطای 403 cors_forbidden رد می‌کنند."""
    headers = dict(HTTP_HEADERS) if browser_headers else {
        "User-Agent": HTTP_HEADERS["User-Agent"], "Accept": HTTP_HEADERS["Accept"]}
    if extra_headers:
        headers.update(extra_headers)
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
    payload = {"search_data": search_data}
    if CFG["scan"]["city_ids"]:
        payload["city_ids"] = CFG["scan"]["city_ids"]  # لیست خالی = کل ایران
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
            state = json.load(f)
        if isinstance(state, dict):
            state.pop("ai_usage", None)  # ساختار قدیمی تک‌کلیدی — با ai_keys جایگزین شد
            return state
    except (OSError, ValueError):
        pass
    return {"seen": {}, "stats": {"notified": 0, "cycles": 0},
            "first_run_done": False, "last_heartbeat": 0.0,
            "ai_keys": {"date": "", "next": 0, "exhausted_logged": False, "keys": []}}


def save_state(state):
    """نوشتن اتمیکی (اول tmp بعد جایگزینی) + حذف رکوردهای بیش از عمر."""
    cutoff = time.time() - SEEN_TTL_DAYS * 86400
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
    if not CFG["ntfy"]["relay_enabled"]:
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


def ai_summary(verdict):
    """خلاصهٔ عددی تصمیم AI برای لاگ و اعلان: گرم، ارزش طلا، سود خالص.
    فقط فیلدهای موجود می‌آیند؛ پاسخ ناقص/قدیمی مدل = خلاصهٔ خالی."""
    parts = []
    grams = verdict.get("gold_grams")
    if isinstance(grams, (int, float)) and not isinstance(grams, bool):
        parts.append("~{}g".format("{:.3f}".format(grams).rstrip("0").rstrip(".")))
    for key, label in (("gold_value_toman", "ارزش ~{:,.0f}"),
                       ("net_profit_toman", "سود ~{:,.0f}")):
        v = verdict.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            parts.append(label.format(v))
    return " | ".join(parts)


def notify_ad(ad, ai_verdict=None):
    """اعلان یک آگهی؛ True اگر اعلان رسید. سود بالا (نمرهٔ AI ≥ ۷۰) → تاکید."""
    high = keyword_hit(ad["title"], CFG["filters"]["high_value_keywords"])
    broken = keyword_hit(ad["title"], CFG["filters"]["broken_keywords"])
    top = bool(ai_verdict and ai_verdict["score"] >= AI_TOP_SCORE)
    # 🤖 فقط وقتی این اعلان با نظر AI ساخته شده؛ اعلان‌های بدون ارزیابی
    # (خطا یا اتمام سهمیهٔ همهٔ کلیدها) نشانگر AI ندارند تا قابل تشخیص باشند
    title = (("🤖 " if ai_verdict else "") + ("⭐ " if high else "")
             + ("🔧 " if broken else "") + ("💰 " if top else "") + ad["title"])
    if ad["price"]:
        title += " | {:,} تومان".format(ad["price"])
    lines = ["📍 " + (ad["city"] or "—")]
    if ad["age"] is not None:
        lines.append("🕐 {} دقیقه پیش".format(int(ad["age"])))
    if ai_verdict:
        extra = ai_summary(ai_verdict)
        lines.append("🤖 ارزیابی: {}/100{} — {}".format(
            ai_verdict["score"],
            (" | " + extra) if extra else "",
            ai_verdict["reason"] or "—"))
    lines.append("🔗 https://divar.ir/v/" + ad["token"])
    return send_notification(
        title, "\n".join(lines),
        priority=5 if (high or broken or top) else 4,
        click="https://divar.ir/v/" + ad["token"],
        icon=ad["image"],
        tags=("fire", "moneybag") if (high or top) else ("shopping_cart",))


def send_heartbeat(state):
    """هر چند ساعت یک پیام «ربات فعاله» تا قطعی بی‌صدا گمراه‌تان نکند."""
    hours = CFG["notifications"]["heartbeat_hours"]
    if hours and time.time() - state.get("last_heartbeat", 0) >= hours * 3600:
        if send_notification("🟢 ربات شکار طلادار فعال است",
                             "آخرین بررسی: " + datetime.now().strftime("%H:%M:%S"),
                             priority=3):
            state["last_heartbeat"] = time.time()
            save_state(state)


# --------------------------- ماژول هوش مصنوعی ---------------------------
AI_COMPLETIONS_PATH = "/chat/completions"  # به انتهای ai.base_url چسبیده می‌شود
AI_MIN_INTERVAL = 8.0  # حداقل فاصلهٔ بین دو فراخوانی AI (ثانیه) — محافظه‌کارانه زیر سقف‌های نرخ (RPM) سرویس‌های AI
_ai_last_call = [0.0]
AI_TOP_SCORE = 70  # نمرهٔ AI بالاتر از این = سود بالا → اعلان با تاکید (اولویت ۵ و 💰)
GOLD_PRICE_URL = "https://call1.tgju.org/ajax.json"  # قیمت روز طلا (ریال)
_gold_cache = [0.0, ""]  # (زمان آخرین دریافت، خط پرامپت) — کش یک‌ساعته
AI_PROMPT = """تو کارشناس خرید ضایعات الکترونیکی برای استخراج طلا هستی. خریدار در تبریز است. این آگهی دیوار را از نظر سود استخراج طلا ارزیابی کن:

عنوان: {title}
شهر: {city}
قیمت: {price} تومان
توضیحات آگهی:
{description}

{gold_price}

جدول مرجع طلای خالص (۲۴ عیار) قابل استخراج از هر واحد:
- گوشی (هوشمند یا قدیمی): ۰٫۰۵ تا ۰٫۱ گرم
- تلفن سیم‌دار قدیمی: ۰٫۰۳ تا ۰٫۰۶ گرم
- تلفن بی سیم قدیمی: ۰٫۰۶ تا ۰٫۱ گرم
- استیک رم: ۰٫۰۲ تا ۰٫۰۵ گرم (SDRAM/DDR1 قدیمی: بالای محدوده؛ DDR4/DDR5: ۰٫۰۱ تا ۰٫۰۲)
- مادربرد دسکتاپ: ۰٫۱ تا ۰٫۱۵ گرم
- پردازنده: ۰٫۰۳ تا ۰٫۰۸ گرم (سرامیکی درپوش‌طلایی مثل پنتیم‌پرو و RISC/سرور قدیمی: ۰٫۳ تا ۰٫۵۵؛ سرامیکی معمولی ۳۸۶/۴۸۶: ۰٫۱ تا ۰٫۲۵؛ پلاستیکی پین‌دار پنتیم۳/۴: ۰٫۰۲ تا ۰٫۰۸؛ جدید بدون پین (Core/Xeon): ۰٫۰۱ تا ۰٫۰۴)
- کارت گرافیک: ۰٫۰۸ تا ۰٫۱۵ گرم
- برد صنعتی، هش‌برد ماینر، برد سرور: ۰٫۱۵ تا ۰٫۲ گرم
- کنسول بازی، مودم، گیرنده، دستگاه صوتی یا تصویری، دوربین مداربسته: ۰٫۰۵ تا ۰٫۱۵ گرم
- دوربین دیجیتال: ۰٫۱ تا ۰٫۱۵ گرم
- اکسسوری (ریموت، فلش، ایرپاد، ساعت هوشمند، قاب، ماوس، کابل): ۰ تا ۰٫۰۱ گرم
در جدول نیست؟ نزدیک‌ترین ردیف را با توجه به تعداد و اندازهٔ بردها تخمین بزن.

ضریب برند (در گرمِ هر جدول ضرب کن و بنویس):
- ژاپن و اروپای قدرتمند (آلمان، فنلاند، هلند و مانند آن): ×۱ (جدول مرجع خودِ این‌هاست)
- آمریکا و کانادا: ×۱٫۲
- کرهٔ جنوبی، تایوان، فیلیپین و شرق آسیای دیگر: ×۰٫۷۵
- چین، هند و ایران: ×۰٫۴
قواعد برند:
- برند را از عنوان و توضیحات پیدا کن — فارسی یا انگلیسی (مثلاً «سونی» = «Sony» ژاپنی، «Aiwa» ژاپنی؛ «مارشال» = «Marshall» ساخت چین). برند روشن نیست؟ ضریب ۰٫۷ و «برند: نامشخص» در reason بنویس. برندِ فرعیِ متعلق به مالکِ دیگر را با مالکِ واقعی بگیر (JBL → Harley-Davidson آمریکا ×۱٫۲؛ شیائومی/Redmi/Poco → چین ×۰٫۴).

- پردازنده، استیک رم و مادربردِ برندساز جدا از برند دستگاه (Intel و AMD آمریکایی ×۱٫۲؛ Samsung کره‌ای ×۰٫۷۵؛ Hynix کره‌ای ×۰٫۷۵؛ Kingston/میکرون آمریکایی/تایوانی ×۱–۱٫۲؛ برندساز برد ناشناخته: ×۰٫۷) — چون مظهر طلا خودِ چیپ‌هاست، نه برند دستگاه.
- مرز دسته: فرعی‌های برند-محور (اسپیکر کوچک، هدست، ماوس، کیبورد، پاور) معمولاً با برند «لوکس» فروخته می‌شوند (JBL، Corsair، Logitech) اما فقط یک برد کوچک دارند — برای این‌ها ضریب برند را اعمال نکن و از پایین جدول استفاده کن؛ ضریب برند فقط برای خودِ دستگاه اصلی (کنسول، تلفن، دوربین، گوشی، لپتاپ) است.
- برند دستگاه را در reason بنویس تا راستی‌آزمایی کنم (مثلاً «برند: Aiwa ژاپنی ×۱»).

قواعد محاسبه — قدم‌به‌قدم و با عدد صریح:
۱. تعداد دستگاه‌ها را از عنوان و توضیحات بشمار؛ لات عمده = گرمِ هر واحد × تعداد. ولی «شمارش توهمی» ممنوع: عدد فقط وقتی قابل‌اتکاست که آگهی صریح بگوید دستگاه موجود و برای فروش است. قیمت هر دستگاه در لات > ۷۵ دلار (≈ >۸ میلیون تومان) یعنی دستگاه سالمِ گران است، نه ضایعات — گرمِ همان دسته را نصف کن. تعداد صریح نیست؟ فقط همان یکی که قطعاً هست را حساب کن و «تعداد نامشخص» در reason بنویس.
۲. گرم پایه را از جدول انتخاب کن، ضریب برند را اعمال کن (گرم نهایی = گرم جدول × ضریب برند) و ارزش طلا = گرم نهایی × قیمت هر گرم (بالا) را دقیق حساب کن و بنویس.
۳. تنها کسر مجاز: هزینهٔ ارسال واقعی (تعرفهٔ پست پیشتاز ۱۴۰۵)، بر اساس وزن تخمینی لات: سبک تا ۱ کیلو (چند پردازنده، رم، گوشی) ≈ ۱۲۰٬۰۰۰؛ ۲ تا ۵ کیلو (لات مادربرد، کنسول، کیس) ≈ ۲۰۰٬۰۰۰ تا ۳۳۰٬۰۰۰ تومان. شهر تبریز = ۱۰۰٬۰۰۰. هیچ «ریسک»، «هزینهٔ پردازش» یا کسر بی‌عدد دیگری اعمال نکن.
۴. سود خالص = ارزش طلا − قیمت آگهی − همین هزینهٔ ارسال.
۵. مقایسه را صریح بنویس و جهتش را با خودِ اعداد ثابت کن: اگر ارزش طلا از قیمت آگهی بیشتر است، سود مثبت است — هرگز برعکس نخوان و سودِ چندبرابری را «کم» ننویس.
۶. دستگاه خراب اشکالی ندارد — معمولاً ارزان‌تر و بهتر است. قاب، گلس، شارژر، خدمات، نصب، اکانت و کالای مجازی طلا ندارند.

آگهی‌های غیرقابل خرید — این‌ها سود ندارند و ارزش طلا در آن‌ها باید ≈ ۰ باشد (همه با buy=false، score ≤ ۱۰):
- خدمات و نصب و تعمیر (کپی‌خور کنسول، جیلبریک، شارژ کارتریج، فیوژن فیبر، تعمیر تخصصی، سرویس و نصب دوربین/دزدگیر).
- فروش اقساطی/چکی/شرایطی (پیش‌پرداخت، سفته، ثبت‌نام آنلاین، «شرایط خرید»، «نیکارت»): قیمتِ آگهی پیش‌پرداخت است نه قیمت دستگاه؛ دستگاه هم نیست — فقط ثبت درخواست.
- اجاره/کرایه و «می‌خرم/میخرم» (خریدار ضایعات).
- «قیمت توافقی» یا بدون قیمت قطعی: ارزش طلا را فقط با حداقلِ قطعی (۱ دستگاه) حساب کن و سود را از همان بگذر — معمولاً منفی می‌شود.
- قطعه‌ٔ بدون برد: پاور/فن/کول‌پد/آداپتور/کارتریج/رول خودپرداز/فیلم عکاسی/پچ‌کورد/کنترل/کیبورد/باتری و کاور — برد اصلی ندارند؛ گرم ≈ ۰٫۰ (پاور تا ۰٫۰۱).
- ستاک/فروشگاه اینترنتی که فقط «ثبت درخواست» می‌فروشد.

قاعدهٔ تصمیم:
- buy = true فقط وقتی سود خالص ≥ ۳۰۰٬۰۰۰ تومان است، یا ارزش طلا ≥ ۱٫۵ برابر قیمت آگهی.
- score با نسبت ارزش طلا به قیمت بالا و پایین می‌رود: ~۱ برابر ≈ ۲۰، ~۱٫۵ برابر ≈ ۵۰، ~۲ برابر ≈ ۷۰، ~۳ برابر یا بیشتر ≈ ۹۰.
- reason فقط یک جمله: گرم، ارزش تومانی، و مقایسهٔ صریح با قیمت آگهی.

فقط همین JSON را برگردان، هیچ متن دیگری ننویس:
{{"buy": true, "score": 90, "gold_grams": 0.15, "gold_value_toman": 5321000, "net_profit_toman": 4201000, "reason": "۳ پردازندهٔ سرامیکی ≈ ۰٫۱۵ گرم ≈ ۵٬۳۲۱٬۰۰۰ تومان > قیمت ۱٬۰۰۰٬۰۰۰ + ۱۲۰٬۰۰۰ ارسال — سود ≈ ۴٬۲۰۰٬۰۰۰ تومان"}}
"""


def gold_price_line():
    """قیمت روز طلای ۲۴ عیار (خالص — همان چیزی که بعد از استخراج می‌ماند) از
    tgju با کش یک‌ساعته؛ در خطا یا قطعی، مدل از دانش خودش تخمین می‌زند."""
    if time.time() - _gold_cache[0] < 3600:
        return _gold_cache[1]
    line = "قیمت روز طلا داده نشد — از دانش خودت تخمین بزن."
    status, text = http(GOLD_PRICE_URL)
    if status == 200:
        try:
            g24 = int(re.sub(r"\D", "", json.loads(text)["current"]["geram24"]["p"])) // 10
            line = "قیمت روز طلای خالص (۲۴ عیار): هر گرم ≈ {:,} تومان".format(g24)
        except (ValueError, KeyError, IndexError):
            pass
    _gold_cache[:] = [time.time(), line]
    return line


def fetch_ad_description(token):
    """متن توضیحات کامل آگهی از صفحهٔ آگهی دیوار — برای ارزیابی دقیق‌تر AI."""
    status, text = http("https://api.divar.ir/v8/posts-v2/web/" + token)
    if status != 200:
        return ""
    try:
        for section in json.loads(text).get("sections", []):
            if section.get("section_name") == "DESCRIPTION":
                for widget in section.get("widgets", []):
                    if widget.get("widget_type") == "DESCRIPTION_ROW":
                        return (widget.get("data") or {}).get("text") or ""
    except ValueError:
        pass
    return ""


def _ai_today_keys(state):
    """state["ai_keys"] را با امروز و تعداد کلیدهای کانفیگ همگام می‌کند:
    شمارندهٔ فراخوانی/توکن هر کلید در شبانه‌روز صفر می‌شود و فهرست به
    اندازهٔ ai.api_keys بزرگ/کوچک می‌شود."""
    today = datetime.now().strftime("%Y-%m-%d")
    n = len(CFG["ai"]["api_keys"])
    ks = state.setdefault("ai_keys", {})
    if ks.get("date") != today or not isinstance(ks.get("keys"), list):
        ks.update({"date": today, "next": 0, "exhausted_logged": False,
                   "keys": [{"calls": 0, "tokens": 0, "cooldown_until": 0.0}
                            for _ in range(n)]})
    while len(ks["keys"]) < n:
        ks["keys"].append({"calls": 0, "tokens": 0, "cooldown_until": 0.0})
    del ks["keys"][n:]
    ks.setdefault("next", 0)
    ks.setdefault("exhausted_logged", False)
    return ks


def _ai_completion(api_key, prompt, json_mode):
    """یک فراخوانی به سرویس AI؛ خروجی: (کد وضعیت، متن پاسخ).

    reasoning_effort و max_completion_tokens فقط وقتی در config.json
    آمده باشند به payload می‌روند؛ نبودشان یعنی مدل از پیش‌فرض خودش
    استفاده می‌کند."""
    payload = {"model": CFG["ai"]["model"], "temperature": 0.2,
               "messages": [{"role": "user", "content": prompt}]}
    for k in ("reasoning_effort", "max_completion_tokens"):
        if CFG["ai"].get(k) is not None:
            payload[k] = CFG["ai"][k]
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    # بدون Origin/Referer دیوار — گیت‌وی‌های مثل numes.ai مبدأ غریبه را رد می‌کنند
    return http(CFG["ai"]["base_url"].rstrip("/") + AI_COMPLETIONS_PATH, payload,
                extra_headers={"Authorization": "Bearer " + api_key},
                browser_headers=False)


def ai_evaluate(ad, state):
    """ارزیابی تناسب قیمت با طلای قابل استخراج — تنها با ai.enabled=true فعال است.

    سرویس AI از config.json خوانده می‌شود (ai.base_url، ai.model، ai.api_keys،
    و در صورت حضور ai.reasoning_effort و ai.max_completion_tokens).
    فراخوانی‌ها به‌نوبت (گردشی) بین کلیدهای ai.api_keys پخش می‌شوند؛ هر کلید
    سهمیهٔ فراخوانی (ai.daily_call_limit) و توکن (ai.daily_token_limit) روزانهٔ
    خودش را دارد و با خطای 429 موقتاً (۶۵ ثانیه) کنار می‌رود؛ این ۴ کلید
    اختیاری‌اند — نبودشان یعنی مدل از پیش‌فرض خودش استفاده می‌کند و
    سهمیه‌ها بی‌سقف می‌شوند. وقتی همهٔ کلیدها به سقف برسند
    یا خطا بدهند None برمی‌گردد و اعلان مثل حالت خاموشِ ماژول ارسال می‌شود
    (fail-open) تا هیچ فرصتی از دست نرود. خروجی: {"buy", "score", "reason",
    "gold_grams", "gold_value_toman", "net_profit_toman"} یا None."""
    if not CFG["ai"]["enabled"]:
        return None
    ai = CFG["ai"]
    ks = _ai_today_keys(state)
    limit_calls, limit_tokens = ai.get("daily_call_limit", 0), ai.get("daily_token_limit", 0)
    now = time.time()
    order = []
    for i in range(len(ai["api_keys"])):
        idx = (ks["next"] + i) % len(ai["api_keys"])
        k = ks["keys"][idx]
        if ((not limit_calls or k["calls"] < limit_calls)
                and (not limit_tokens or k["tokens"] < limit_tokens)
                and k["cooldown_until"] <= now):
            order.append(idx)
    if not order:
        if not ks.get("exhausted_logged"):
            ks["exhausted_logged"] = True
            log("🛑 همهٔ %d کلید AI به سقف روزانهٔ فراخوانی/توکن رسیدند — تا پایان "
                "شبانه‌روز اعلان‌ها بدون ارزیابی AI ارسال می‌شوند (مثل حالت خاموش)"
                % len(ai["api_keys"]))
        return None
    wait = AI_MIN_INTERVAL - (time.time() - _ai_last_call[0])
    if wait > 0:
        time.sleep(wait)
    _ai_last_call[0] = time.time()
    prompt = AI_PROMPT.format(
        title=ad["title"], price=ad["price"], city=ad["city"] or "—",
        description=(fetch_ad_description(ad["token"]) or "—")[:2000],
        gold_price=gold_price_line())
    for idx in order:
        # تلاش با حالت JSON سازگار با OpenAI؛ اگر اعتبارسنجی خروجی JSON مدل
        # خطای ۴۰۰ داد، یک بار بدون آن (خروجی آزاد + استخراج JSON با regex)
        status, text = _ai_completion(ai["api_keys"][idx], prompt, True)
        if status == 400 and "JSON" in text:
            status, text = _ai_completion(ai["api_keys"][idx], prompt, False)
        if status == 200:
            ks["keys"][idx]["calls"] += 1
            ks["next"] = (idx + 1) % len(ai["api_keys"])
            ks["exhausted_logged"] = False
            try:  # مصرف توکن واقعی از پاسخ — سهمیهٔ TPD هر کلید
                ks["keys"][idx]["tokens"] += int(
                    json.loads(text).get("usage", {}).get("total_tokens") or 0)
            except ValueError:
                pass
            try:
                raw = json.loads(text)["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError):
                log("⚠ پاسخ نامعتبر سرویس AI — اعلان بدون ارزیابی ارسال می‌شود")
                return None
            m = re.search(r"\{.*\}", raw, re.S)
            if not m:
                log("⚠ خروجی JSON از AI برداشته نشد — اعلان بدون ارزیابی AI ارسال می‌شود")
                return None
            try:
                data = json.loads(m.group(0))
            except ValueError:
                return None
            if not isinstance(data.get("buy"), bool):
                return None
            score = data.get("score")
            grams = data.get("gold_grams")

            def _num(key):
                v = data.get(key)
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    return None
                return int(v)

            return {"buy": data["buy"],
                    "score": score if isinstance(score, int) and not isinstance(score, bool) else 0,
                    "reason": str(data.get("reason") or "")[:200],
                    "gold_grams": (round(float(grams), 3)
                                  if isinstance(grams, (int, float)) and not isinstance(grams, bool) and grams >= 0 else None),
                    "gold_value_toman": _num("gold_value_toman"),
                    "net_profit_toman": _num("net_profit_toman")}
        if status == 429:
            # محدودیت لحظه‌ای سرور (RPM/TPM) — درخواست پردازش نشده و از
            # سهمیه نمی‌کاهد؛ این کلید موقتاً کنار می‌رود و با بعدی ادامه می‌دهیم
            ks["keys"][idx]["cooldown_until"] = time.time() + 65
            log("⏳ کلید AI %d از %d موقتاً محدود شد (429) — با کلید بعدی ادامه می‌دهیم"
                % (idx + 1, len(ai["api_keys"])))
            continue
        ks["keys"][idx]["calls"] += 1  # پردازش‌شده (مثلاً 400) — از سهمیه می‌کاهد
        log("⚠ خطای سرویس AI (HTTP %s: %s) — اعلان بدون ارزیابی ارسال می‌شود"
            % (status, text[:120]))
        return None
    return None  # همهٔ کلیدهای این نوبت 429 خوردند → اعلان بدون ارزیابی (fail-open)


# --------------------------- منطق اصلی ---------------------------
def consider_ad(ad, state):
    """اعمال فیلترها روی یک آگهی. True = اعلان فرستاد.

    آگهیِ ردشده فقط ثبت می‌شود؛ اگر ارسال اعلان شکست بخورد ثبت «نمی‌شود»
    تا دورهٔ بعد دوباره تلاش کند."""
    token = ad["token"]
    if not token or token in state["seen"]:
        return False
    scan = CFG["scan"]
    price_ok = (ad["price"] is not None
                and scan["price_min_toman"] <= ad["price"] <= scan["price_max_toman"])
    age_ok = ad["age"] is None or ad["age"] <= scan["max_ad_age_minutes"]
    if not (price_ok and age_ok) or keyword_hit(ad["title"], CFG["filters"]["exclude_keywords"]):
        state["seen"][token] = time.time()
        return False
    if not state["first_run_done"]:
        state["seen"][token] = time.time()  # دور اول: فقط پر کردن حافظه
        return False
    if CFG["ai"]["enabled"] and is_phone_number_title(ad["title"]):
        # عنوانِ فقط شمارهٔ تماس = آگهی خدمات/فروش خط، نه کالای الکترونیکی؛
        # در لاگ واقعی AI همین‌ها را همیشه رد می‌کرد — بدون صرف سهمیه رد می‌شود
        state["seen"][token] = time.time()
        log("📵 عنوان فقط شمارهٔ تماس — بدون ارزیابی AI رد شد: %s | %s تومان | https://divar.ir/v/%s"
            % (ad["title"], format(ad["price"], ","), token))
        return False
    verdict = ai_evaluate(ad, state)
    if verdict is not None and not verdict["buy"]:
        state["seen"][token] = time.time()
        summary = ai_summary(verdict)
        log("🤖 AI رد کرد (%d/100%s): %s | %s تومان | https://divar.ir/v/%s | %s"
            % (verdict["score"], (" | " + summary) if summary else "",
               ad["title"], format(ad["price"], ","), token,
               verdict["reason"] or "به‌صرفه نیست"))
        return False
    if not notify_ad(ad, verdict):
        return False
    # هر تصمیم با قیمت و لینک آگهی در لاگ می‌ماند تا بعداً بتوان پرامپت را
    # بر اساس تصمیم‌های واقعی مدل تحلیل و اصلاح کرد
    if verdict is not None:
        summary = ai_summary(verdict)
        log("🤖 AI پذیرفت (%d/100%s): %s | %s تومان | https://divar.ir/v/%s | %s"
            % (verdict["score"], (" | " + summary) if summary else "",
               ad["title"], format(ad["price"], ","), token,
               verdict["reason"] or "—"))
    else:
        log("✉️ اعلان: %s | %s تومان | https://divar.ir/v/%s"
            % (ad["title"], format(ad["price"], ","), token))
    state["stats"]["notified"] += 1
    state["seen"][token] = time.time()
    return True


def run_cycle(state):
    """یک دور کامل: همهٔ جستجوها → فیلتر → اعلان. خروجی: IP محدود شد؟"""
    scan = CFG["scan"]
    stats = {"new": 0, "sent": 0}
    blocked = False
    was_first = not state["first_run_done"]
    if CFG["ai"]["enabled"] and not was_first:
        log("🥇 %s" % gold_price_line())  # قیمت مبنای تصمیم‌های AI در این دوره

    for job in CFG["jobs"]:
        name = job.get("name") or job["category"]
        next_date, checked, err = None, 0, None
        for _ in range(scan["max_pages_per_job"]):
            ads, next_date, err = search_ads(job, next_date)
            if err:
                break
            checked += len(ads)
            for ad in ads:
                if ad["token"] and ad["token"] not in state["seen"]:
                    stats["new"] += 1
                if consider_ad(ad, state):
                    stats["sent"] += 1
            if not next_date:
                break
            time.sleep(random.uniform(*REQUEST_JITTER))
        if err:
            log("⚠ %s: %s" % (name, err))
            if "403" in err or "429" in err:
                blocked = True
        else:
            log("• %s: %d آگهی بررسی شد" % (name, checked))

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
    پیاپی به‌تدریج به حالت عادی برمی‌گردد."""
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

    log("🟢 شروع پایش کل ایران — هر %d ثانیه (اعلان‌ها به ntfy/%s)"
        % (CFG["scan"]["interval_seconds"], CFG["ntfy"]["topic"]))
    tick()
    try:
        scheduler.run()
    except KeyboardInterrupt:
        log("⏹ متوقف شد.")


# --------------------------- تنظیمات ---------------------------
def load_config():
    """خواندن و اعتبارسنجی config.json — تنها منبع تنظیمات (پیش‌فرض ندارد)."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        raise SystemExit("⛔ config.json پیدا نشد: %s" % CONFIG_PATH)
    except ValueError as e:
        raise SystemExit("⛔ config.json نامعتبر است: %s" % e)

    # سازگاری با کانفیگ‌های قدیمی: api_key تک‌کلیدی → فهرست api_keys
    if isinstance(cfg.get("ai"), dict) and "api_keys" not in cfg["ai"] and cfg["ai"].get("api_key"):
        cfg["ai"]["api_keys"] = [cfg["ai"].pop("api_key")]

    unknown = [k for k in cfg if k not in CONFIG_SPEC]
    for section, spec in CONFIG_SPEC.items():
        part = cfg.get(section)
        if spec is list:
            if not (isinstance(part, list) and part):
                raise SystemExit("⛔ بخش %s در config.json باید فهرستی غیرخالی باشد" % section)
            continue
        if not isinstance(part, dict):
            raise SystemExit("⛔ بخش %s در config.json غایب/نامعتبر است" % section)
        # کلیدهای اختیاری بخش ai ناشناخته حساب نمی‌شوند؛ اجباری‌ها مثل
        # قبل با CONFIG_SPEC بررسی می‌شوند.
        if section == "ai":
            unknown += ["%s.%s" % (section, k) for k in part
                        if k not in spec and "%s.%s" % (section, k) not in CONFIG_OPTIONAL]
        else:
            unknown += ["%s.%s" % (section, k) for k in part if k not in spec]
        for key, kind in spec.items():
            value = part.get(key)
            if kind is int and (isinstance(value, bool) or not isinstance(value, int)):
                raise SystemExit("⛔ %s.%s باید عدد صحیح باشد" % (section, key))
            if not isinstance(value, kind):
                raise SystemExit("⛔ %s.%s غایب/نامعتبر است" % (section, key))

    ntfy, scan = cfg["ntfy"], cfg["scan"]
    if not ntfy["server"].startswith("http") or not ntfy["topic"].strip():
        raise SystemExit("⛔ ntfy.server باید با http شروع شود و ntfy.topic خالی نباشد")
    if scan["interval_seconds"] < 30:
        raise SystemExit("⛔ scan.interval_seconds باید حداقل ۳۰ باشد")
    if not 0 < scan["price_min_toman"] < scan["price_max_toman"]:
        raise SystemExit("⛔ بازهٔ قیمت نامعتبر است (کف باید کمتر از سقف باشد)")
    if not 1 <= scan["max_pages_per_job"] <= 10:
        raise SystemExit("⛔ scan.max_pages_per_job باید بین ۱ تا ۱۰ باشد")
    if cfg["notifications"]["heartbeat_hours"] < 0:
        raise SystemExit("⛔ notifications.heartbeat_hours باید ۰ یا بیشتر باشد")
    ai = cfg["ai"]
    if not ai["base_url"].startswith("http") or not ai["model"].strip():
        raise SystemExit("⛔ ai.base_url باید با http شروع شود و ai.model خالی نباشد")
    if not (isinstance(ai["api_keys"], list) and ai["api_keys"]
            and all(isinstance(k, str) and k.strip() for k in ai["api_keys"])):
        raise SystemExit("⛔ ai.api_keys باید فهرستی غیرخالی از کلیدهای API باشد")
    # ۴ کلید اختیاری ai: فقط در صورت حضور در کانفیگ اعتبارسنجی می‌شوند؛
    # نبودشان خطا ندارد (سهمیه‌ها غایب = بدون سقف؛ دو کلید دیگر = پیش‌فرض مدل)
    if ai.get("daily_token_limit") is not None and (isinstance(ai["daily_token_limit"], bool)
            or not isinstance(ai["daily_token_limit"], int) or ai["daily_token_limit"] < 0):
        raise SystemExit("⛔ ai.daily_token_limit باید عدد صحیح ۰ یا بیشتر باشد (۰ = بدون سقف)")
    if ai.get("reasoning_effort") is not None and (isinstance(ai["reasoning_effort"], bool)
            or not isinstance(ai["reasoning_effort"], str)
            or ai["reasoning_effort"] not in ("low", "medium", "high")):
        raise SystemExit("⛔ ai.reasoning_effort باید low یا medium یا high باشد")
    if ai.get("max_completion_tokens") is not None and (isinstance(ai["max_completion_tokens"], bool)
            or not isinstance(ai["max_completion_tokens"], int)
            or ai["max_completion_tokens"] < 256):
        raise SystemExit("⛔ ai.max_completion_tokens باید عدد صحیح حداقل ۲۵۶ باشد")
    if ai.get("daily_call_limit") is not None and (isinstance(ai["daily_call_limit"], bool)
            or not isinstance(ai["daily_call_limit"], int) or ai["daily_call_limit"] < 0):
        raise SystemExit("⛔ ai.daily_call_limit باید عدد صحیح ۰ یا بیشتر باشد (۰ = بدون سقف)")
    for job in cfg["jobs"]:
        if not isinstance(job, dict) or not str(job.get("category") or "").strip():
            raise SystemExit("⛔ هر عضو jobs باید category معتبر داشته باشد")
        job.setdefault("name", job["category"])
        job["query"] = job.get("query") or None
    if unknown:
        log("⚠ کلیدهای ناشناخته در config.json نادیده گرفته شدند: %s"
            % ", ".join(sorted(unknown)))
    return cfg


def main():
    global CFG
    CFG = load_config()
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    run_forever(load_state())


if __name__ == "__main__":
    main()
