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
ai.api_keys از config.json — فراخوانی‌ها به‌نوبت بین کلیدها پخش می‌شوند)
و قیمت روز طلا، سود خرید را برای استخراج طلا می‌سنجد (خریدار در تبریز است).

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
    "notifications": {"heartbeat_hours": int, "notify_on_error": bool},
    "ai": {"enabled": bool, "base_url": str, "api_keys": list, "model": str},
    "jobs": list,
}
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
    واقعیت آگهی خدمات/فروش خط‌اند نه کالای الکترونیکی — با AI روشن بدون
    فراخوانی AI رد می‌شوند (AI در لاگ واقعی همین کار را می‌کرد)."""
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
            "ai_keys": {"next": 0, "keys": []}}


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
        # شکست اعلان بی‌صدا نمی‌ماند (لاگ واقعی ۱۳ ساعتهٔ ۱۴۰۵-۱۰-۰۲:
        # ۱۰۱/۱۰۱ ارسال شکست، ۰ لاگ)؛ علت محتمل و راه‌حل هم در پیام هست
        log("❌ ارسال اعلان به %s شکست خورد (HTTP %s) — «%s». اگر پیوسته "
            "تکرار شد سرورِ شما به ntfy.sh دسترسی ندارد؛ relay_enabled=true "
            "در config.json رلهٔ translate.goog را فعال می‌کند"
            % (CFG["ntfy"]["server"], status, title[:60]))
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
    """اعلان یک آگهی؛ True اگر اعلان رسید. سود بالا (نمرهٔ AI ≥ AI_TOP_SCORE) → تاکید."""
    high = keyword_hit(ad["title"], CFG["filters"]["high_value_keywords"])
    broken = keyword_hit(ad["title"], CFG["filters"]["broken_keywords"])
    top = bool(ai_verdict and ai_verdict["score"] >= AI_TOP_SCORE)
    # 🤖 فقط وقتی این اعلان با نظر AI ساخته شده؛ اعلان‌های بدون ارزیابی
    # (خطا) نشانگر AI ندارند تا قابل تشخیص باشند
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
    """هر چند ساعت یک پیام «ربات فعاله» تا قطعی بی‌صدا گمراه‌تان نکند.
    وضعیت داخلی (دوره‌ها و اعلان‌های کل) هم در پیام می‌آید تا سکوت ربات از
    خرابی قابل تفکیک باشد — در لاگ واقعی ۲۴ ساعته heartbeat صفر بار اجرا
    شده بود و «یک روز بدون اعلان» از خرابی کامل تشخیص‌ناپذیر بود."""
    hours = CFG["notifications"]["heartbeat_hours"]
    if hours and time.time() - state.get("last_heartbeat", 0) >= hours * 3600:
        if send_notification(
                "🟢 ربات شکار طلادار فعال است",
                "آخرین بررسی: {:%H:%M:%S} | دوره‌ها: {} | اعلان‌ها: {}".format(
                    datetime.now(),
                    state.get("stats", {}).get("cycles", 0),
                    state.get("stats", {}).get("notified", 0)),
                priority=3):
            state["last_heartbeat"] = time.time()
            save_state(state)


# --------------------------- ماژول هوش مصنوعی ---------------------------
AI_COMPLETIONS_PATH = "/chat/completions"  # به انتهای ai.base_url چسبیده می‌شود
AI_MIN_INTERVAL = 8.0  # حداقل فاصلهٔ بین دو فراخوانی AI (ثانیه) — محافظه‌کارانه زیر سقف‌های نرخ (RPM) سرویس‌های AI
_ai_last_call = [0.0]
AI_TOP_SCORE = 40  # نمرهٔ AI بالاتر از این = سود بالا → اعلان با تاکید (اولویت ۵ و 💰) — هم‌راستا با نمرهٔ ~۱٫۲ برابر قاعدهٔ نمره‌گذاری
GOLD_PRICE_URL = "https://call1.tgju.org/ajax.json"  # قیمت روز طلا (ریال)
_gold_cache = [0.0, None]  # (زمان آخرین دریافت، قیمت هر گرم تومان یا None) — کش یک‌ساعته
# پرامپت از نسخهٔ ۶ انگلیسی است: ترجمهٔ کامل معیارهای نسخهٔ ۵ بدون کوتاه‌سازی —
# متن انگلیسی در توکنایزر مدل‌ها چند برابر توکن کمتری مصرف می‌کند و دستورها و اعداد
# ASCII دقیق‌تر اجرا می‌شوند؛ عنوان و توضیحات آگهی همان فارسی می‌ماند و reason طبق
# قاعدهٔ آخر باید فارسی نوشته شود (عبارت‌های فارسی داخل reason مثل «برند: نامشخص» همین‌طور مانده‌اند).
AI_PROMPT = """You are an expert buyer of electronic scrap for gold recovery. The buyer is in Tabriz. Evaluate this Divar ad for gold-recovery profit:

Title: {title}
City: {city}
Price: {price} toman (the Divar ad field price — this is the reference price; if the description explicitly states a different total price for the whole lot, use that one and report both)
Ad description:
{description}

{gold_price}

Reference table of pure gold (24 karat) recoverable per unit:
- Mobile phone (smartphone or old): 0.05 to 0.15 g
- Old landline (corded) telephone: 0.03 to 0.06 g
- Old cordless telephone: 0.06 to 0.1 g
- RAM stick: 0.02 to 0.05 g (old SDRAM/DDR1: upper end of the range; DDR4/DDR5: 0.01 to 0.02)
- Desktop motherboard: 0.1 to 0.15 g
- CPU: 0.03 to 0.08 g (gold-lidded ceramic such as Pentium Pro and old RISC/server chips: 0.3 to 0.55; common ceramic 386/486: 0.1 to 0.25; plastic pin-grid Pentium 3/4: 0.02 to 0.08; modern pinless (Core/Xeon): 0.01 to 0.04)
- Graphics card: 0.08 to 0.15 g
- Industrial board, miner hashboard, server board: 0.15 to 0.2 g
- Game console: 0.15 to 0.2 g
- Modem, receiver: 0.05 to 0.1 g
- Car player or recorder, audio or video device, CCTV camera: 0.1 to 0.15 g
- Digital camcorder: 0.1 to 0.2 g
- Digital photo camera: 0.1 to 0.15 g
- Accessory (remote, USB flash drive, earbuds, smartwatch, mouse): 0 to 0.01 g
Not in the table? Estimate with the closest row, considering the number and size of the boards.

Brand multiplier (multiply it into the grams from the table and write it down):
- Japan and premium Europe (Germany, Finland, Netherlands and the like): ×1 (the reference table is based on these)
- USA and Canada: ×1.2
- South Korea, Taiwan, Philippines and the rest of East Asia: ×0.75
- China, India and Iran: ×0.4
Brand rules:
- Find the brand from the title and description — in Persian or English (e.g. «سونی» = «Sony» (Japan), «Aiwa» (Japan); «مارشال» = «Marshall» (made in China)). Brand not clear? Use multiplier 0.8 and write «برند: نامشخص» in reason. Take a sub-brand from its real owner (JBL → Harley-Davidson USA ×1.2; Xiaomi/Redmi/Poco → China ×0.4).

- CPUs, RAM sticks and motherboards are judged by their chip maker, separate from the device brand (Intel and AMD, USA: ×1.2; Samsung, Korea: ×0.75; Hynix, Korea: ×0.75; Kingston/Micron, USA/Taiwan: ×1–1.2; unknown board maker: ×0.8) — because the gold carrier is the chips themselves, not the device brand.
- Category boundary: brand-driven accessories (small speaker, headset, mouse, keyboard, PSU) are usually sold under a «luxury» brand (JBL, Corsair, Logitech) but have only one small board — for these, do NOT apply the brand multiplier and use the bottom of the table; the brand multiplier is only for the main device itself (console, telephone, camera, phone, laptop).
- Write the device brand in reason so I can verify it (e.g. «برند: Aiwa ژاپنی ×۱»).

Calculation rules — step by step, with explicit numbers:
1. Count the devices from the title and description; wholesale lot = grams per unit × count. But "hallucinated counting" is forbidden: a count is reliable only if the ad explicitly says the devices exist and are for sale. A per-device price within a lot > $75 (≈ >8,000,000 toman) means a healthy, expensive device, not scrap — halve the grams for that category. Count not explicit? Count only the one unit that is certainly there and write «تعداد نامشخص» in reason. Words like «یکجا / عمده / تکی» (wholesale/together) with no number mean at least 3 units — estimate conservatively and write «تعداد تقریبی» in reason.
2. Pick the base grams from the table, apply the brand multiplier (final grams = table grams × brand multiplier), and compute the gold value = final grams × price per gram (above) exactly, and write it.
3. The only allowed deduction: the actual shipping cost (1405 express-post tariff), based on the estimated weight of the lot: light, up to 1 kg (a few CPUs, RAM sticks, phones) ≈ 120,000; 2 to 5 kg (motherboard/console/case lot) ≈ 200,000 to 330,000 toman. City of Tabriz = 100,000. Apply no "risk", "processing cost" or any other unquantified deduction.
4. Net profit = gold value − ad price − this shipping cost — always subtract the shipping, even when the gold value is 0 (then net profit is negative: −ad price − shipping).
5. State the comparison explicitly and prove its direction with the numbers themselves: if the gold value is greater than the ad price, the profit is positive — never read it the other way around, and never call a multi-fold profit «small».
6. A broken device is fine — it is usually cheaper and better. Cases, screen protectors, chargers, services, installation, accounts and virtual goods contain no gold.

Non-buyable ads — these have no profit and their gold value must be ≈ 0 (all with buy=false, score ≤ 10):
- Services, installation and repair (console mod-chip, jailbreak, cartridge refilling, fiber-optic splicing, specialized repair, camera/burglar-alarm service and installation).
- Installment/cheque/conditional sales (down payment, promissory note, online registration, «شرایط خرید», «نیکارت»): the ad price is a down payment, not the device price; there is no device either — only application registration.
- Rent/hire and «می‌خرم» ("I buy" — scrap-buyer ads).
- «قیمت توافقی» (negotiable) or no firm price: compute the gold value only with the certain minimum (1 device) and judge the profit from that — it will usually be negative.
- Parts with no board: PSU/fan/cooling pad/adapter/cartridge/ATM roller/photographic film/patch cable/remote/keyboard/battery and cover — they have no main board; grams ≈ 0.0 (PSU up to 0.01).
- Online shop/stock listings that sell only «ثبت درخواست» (application registration).

Decision rule:
- buy = true only when net profit ≥ 150,000 toman, or gold value ≥ 1.2 × the ad price.
- score moves up and down with the ratio of gold value to ad price: ~1× ≈ 20, ~1.2× ≈ 40, ~1.5× ≈ 60, ~2× ≈ 75, ~3× or more ≈ 95.
- reason is one sentence only: grams, toman value, and an explicit comparison with the ad price. Write reason in Persian.

Return only this JSON and write no other text:
{{"buy": true, "score": 90, "gold_grams": 0.15, "gold_value_toman": 5321000, "net_profit_toman": 4201000, "reason": "۳ پردازندهٔ سرامیکی ≈ ۰٫۱۵ گرم ≈ ۵٬۳۲۱٬۰۰۰ تومان > قیمت ۱٬۰۰۰٬۰۰۰ + ۱۲۰٬۰۰۰ ارسال — سود ≈ ۴٬۲۰۰٬۰۰۰ تومان"}}
"""


def gold_price_toman():
    """قیمت روز طلای ۲۴ عیار (خالص — همان چیزی که بعد از استخراج می‌ماند) از
    tgju با کش یک‌ساعته؛ در خطا یا قطعی None برمی‌گردد و مدل از دانش خودش
    تخمین می‌زند."""
    if time.time() - _gold_cache[0] < 3600:
        return _gold_cache[1]
    price = None
    status, text = http(GOLD_PRICE_URL)
    if status == 200:
        try:
            price = int(re.sub(r"\D", "", json.loads(text)["current"]["geram24"]["p"])) // 10
        except (ValueError, KeyError, IndexError):
            pass
    _gold_cache[:] = [time.time(), price]
    return price


def gold_price_line():
    """خط قیمت طلا به فارسی — برای لاگِ هر دوره (🥇)."""
    g24 = gold_price_toman()
    if g24:
        return "قیمت روز طلای خالص (۲۴ عیار): هر گرم ≈ {:,} تومان".format(g24)
    return "قیمت روز طلا داده نشد"


def gold_price_prompt_en():
    """همان خط به انگلیسی — برای داخل پرامپت AI؛ توکن کمتری مصرف می‌کند."""
    g24 = gold_price_toman()
    if g24:
        return "Today's pure gold (24 karat) price: ≈ {:,} toman per gram".format(g24)
    return "Today's gold price was not provided — estimate it from your own knowledge."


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


def _ai_key_state(state):
    """state["ai_keys"] را با تعداد کلیدهای کانفیگ همگام می‌کند: فهرست وضعیت
    کلیدها (زمان پایان مهلت 429) به اندازهٔ ai.api_keys بزرگ/کوچک می‌شود."""
    n = len(CFG["ai"]["api_keys"])
    ks = state.setdefault("ai_keys", {})
    if not isinstance(ks.get("keys"), list):
        ks.update({"next": 0, "keys": [{"cooldown_until": 0.0} for _ in range(n)]})
    while len(ks["keys"]) < n:
        ks["keys"].append({"cooldown_until": 0.0})
    del ks["keys"][n:]
    ks.setdefault("next", 0)
    return ks


def _ai_completion(api_key, prompt, json_mode):
    """یک فراخوانی به سرویس AI؛ خروجی: (کد وضعیت، متن پاسخ)."""
    payload = {"model": CFG["ai"]["model"], "temperature": 0.2,
               "messages": [{"role": "user", "content": prompt}]}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    # بدون Origin/Referer دیوار — گیت‌وی‌های مثل numes.ai مبدأ غریبه را رد می‌کنند
    return http(CFG["ai"]["base_url"].rstrip("/") + AI_COMPLETIONS_PATH, payload,
                extra_headers={"Authorization": "Bearer " + api_key},
                browser_headers=False)


def ai_evaluate(ad, state):
    """ارزیابی تناسب قیمت با طلای قابل استخراج — تنها با ai.enabled=true فعال است.

    سرویس AI از config.json خوانده می‌شود (ai.base_url، ai.model، ai.api_keys).
    فراخوانی‌ها به‌نوبت (گردشی) بین کلیدهای ai.api_keys پخش می‌شوند و هر کلید
    با خطای 429 موقتاً (۶۵ ثانیه) کنار می‌رود. وقتی همهٔ کلیدها خطا بدهند
    None برمی‌گردد و اعلان مثل حالت خاموشِ ماژول ارسال می‌شود
    (fail-open — رفتار پیش‌فرض) تا هیچ فرصتی از دست نرود؛ با
    notifications.notify_on_error=false در config.json در خطا هیچ
    اعلانِ بدون ارزیابی نمی‌رود (خبر بی‌اعتبار). خروجی: {"buy", "score",
    "reason", "gold_grams", "gold_value_toman", "net_profit_toman"} یا None."""
    if not CFG["ai"]["enabled"]:
        return None
    ai = CFG["ai"]
    ks = _ai_key_state(state)
    now = time.time()
    order = []
    for i in range(len(ai["api_keys"])):
        idx = (ks["next"] + i) % len(ai["api_keys"])
        if ks["keys"][idx]["cooldown_until"] <= now:
            order.append(idx)
    if not order:
        log("⏳ همهٔ %d کلید AI موقتاً محدودند (429)" % len(ai["api_keys"]))
        if CFG["notifications"]["notify_on_error"]:
            log("   اعلان بدون ارزیابی AI ارسال می‌شود (مثل حالت خاموش)")
            return None
        log("   notify_on_error=false — اعلان بدون ارزیابی نمی‌رود")
        return {"buy": False, "score": 0,
                "reason": "سرویس AI موقتاً محدود بود (429) — بدون ارزیابی اعلان نمی‌رود",
                "gold_grams": None, "gold_value_toman": None,
                "net_profit_toman": None, "error": True}
    wait = AI_MIN_INTERVAL - (time.time() - _ai_last_call[0])
    if wait > 0:
        time.sleep(wait)
    _ai_last_call[0] = time.time()
    prompt = AI_PROMPT.format(
        title=ad["title"], price=ad["price"], city=ad["city"] or "—",
        description=(fetch_ad_description(ad["token"]) or "—")[:2000],
        gold_price=gold_price_prompt_en())
    for idx in order:
        # تلاش با حالت JSON سازگار با OpenAI؛ اگر اعتبارسنجی خروجی JSON مدل
        # خطای ۴۰۰ داد، یک بار بدون آن (خروجی آزاد + استخراج JSON با regex)
        status, text = _ai_completion(ai["api_keys"][idx], prompt, True)
        if status == 400 and "JSON" in text:
            status, text = _ai_completion(ai["api_keys"][idx], prompt, False)
        if status == 200:
            ks["next"] = (idx + 1) % len(ai["api_keys"])
            try:
                raw = json.loads(text)["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError):
                log("⚠ پاسخ نامعتبر سرویس AI")
                break
            m = re.search(r"\{.*\}", raw, re.S)
            if not m:
                log("⚠ خروجی JSON از AI برداشته نشد")
                break
            try:
                data = json.loads(m.group(0))
            except ValueError:
                log("⚠ JSON خروجی AI قابل خواندن نبود")
                break
            if not isinstance(data.get("buy"), bool):
                log("⚠ JSON خروجی AI فیلد buy معتبر ندارد")
                break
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
                    "net_profit_toman": _num("net_profit_toman"),
                    "error": False}
        if status == 429:
            # محدودیت لحظه‌ای سرور (RPM/TPM) — این کلید موقتاً کنار می‌رود و
            # با کلید بعدی ادامه می‌دهیم
            ks["keys"][idx]["cooldown_until"] = time.time() + 65
            log("⏳ کلید AI %d از %d موقتاً محدود شد (429) — با کلید بعدی ادامه می‌دهیم"
                % (idx + 1, len(ai["api_keys"])))
            continue
        log("⚠ خطای سرویس AI (HTTP %s: %s)" % (status, text[:120]))
        break
    # شکست سرویس (شبکه/پاسخ نامعتبر/همهٔ کلیدها 429) — طبق notifications.notify_on_error:
    # true (پیش‌فرض) = fail-open یعنی None → اعلان بدون ارزیابی مثل حالت خاموش؛
    # false = ردِ قابل تشخیص با error=true → اعلان نمی‌رود
    if CFG["notifications"]["notify_on_error"]:
        log("   اعلان بدون ارزیابی AI ارسال می‌شود (fail-open)")
        return None
    log("   notify_on_error=false — اعلان بدون ارزیابی نمی‌رود")
    return {"buy": False, "score": 0,
            "reason": "سرویس AI پاسخ نداد — بدون ارزیابی اعلان نمی‌رود",
            "gold_grams": None, "gold_value_toman": None,
            "net_profit_toman": None, "error": True}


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
        # در لاگ واقعی AI همین‌ها را همیشه رد می‌کرد — بدون فراخوانی AI رد می‌شود
        state["seen"][token] = time.time()
        log("📵 عنوان فقط شمارهٔ تماس — بدون ارزیابی AI رد شد: %s | %s تومان | https://divar.ir/v/%s"
            % (ad["title"], format(ad["price"], ","), token))
        return False
    verdict = ai_evaluate(ad, state)
    if verdict is not None and not verdict["buy"]:
        state["seen"][token] = time.time()
        summary = ai_summary(verdict)
        # ردِ سرویس‌نشده (⚠ و error=true) از ردِ واقعی مدل (🤖) جدا می‌شود تا
        # آمار تصمیم‌های واقعی مدل در لاگ آلوده نگردد
        mark = ("⚠ AI در دسترس نبود و اعلان نفرستاد"
                if verdict.get("error") else "🤖 AI رد کرد")
        log("%s (%d/100%s): %s | %s تومان | https://divar.ir/v/%s | %s"
            % (mark, verdict["score"], (" | " + summary) if summary else "",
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
        unknown += ["%s.%s" % (section, k) for k in part if k not in spec]
        for key, kind in spec.items():
            # notify_on_error اختیاری است: غایب = مجاز (پیش‌فرستش را پایین‌تر می‌گذاریم)
            if section == "notifications" and key == "notify_on_error" and key not in part:
                continue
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
    # notify_on_error اختیاری است: غایب = true (رفتار همیشگی fail-open)؛
    # false یعنی در خطای سرویس AI هیچ اعلانِ بدون ارزیابی ارسال نشود
    cfg["notifications"].setdefault("notify_on_error", True)
    ai = cfg["ai"]
    if not ai["base_url"].startswith("http") or not ai["model"].strip():
        raise SystemExit("⛔ ai.base_url باید با http شروع شود و ai.model خالی نباشد")
    if not (isinstance(ai["api_keys"], list) and ai["api_keys"]
            and all(isinstance(k, str) and k.strip() for k in ai["api_keys"])):
        raise SystemExit("⛔ ai.api_keys باید فهرستی غیرخالی از کلیدهای API باشد")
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
