#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ربات شکار طلادار دیوار.

پایش آگهی‌های الکترونیکی دیوار در **کل ایران** و اعلان فوری آگهی‌های تازهٔ
باارزش (قابل استرداد طلا: گوشی، مادربرد، پردازنده، رم، هارد، کنسول، بورد
صنعتی و ...) به موضوع ntfy.

تنها منبع تنظیمات: config.json (الزامی) — پیش‌فرض داخلی و آرگومان خط فرمان
وجود ندارد. فقط کتابخانهٔ استاندارد پایتون ۳.۷+.

ماژول ارزیابی هوش مصنوعی (اختیاری: Pollinations بدون کلید / Groq /
Gemini با سهمیهٔ رایگان) فقط با ai.enabled=true فعال می‌شود؛ با قیمت روز
طلا سودمندی خرید را برای استخراج طلا می‌سنجد (خریدار در تبریز است).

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
    "ai": {"enabled": bool, "provider": str, "api_key": str},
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


def keyword_hit(title, keywords):
    """آیا یکی از کلیدواژه‌ها در عنوان هست؟ کلیدواژه‌های کوتاه (تا ۳ نویسه،
    مثل «رم») فقط به‌صورت کلمهٔ کامل می‌خورند؛ بقیه روی متنِ بدون فاصله
    (حذف فاصله/نیم‌فاصله/کشیده) تا «کا‌ور» و «سیم کارت» همیشه گرفته شوند."""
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


def http(url, payload=None, timeout=30, extra_headers=None):
    """GET/POST با تا ۳ تلاش برای خطاهای شبکه‌ای. خروجی: (کد وضعیت, متن)."""
    headers = dict(HTTP_HEADERS)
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
            return json.load(f)
    except (OSError, ValueError):
        return {"seen": {}, "stats": {"notified": 0, "cycles": 0},
                "first_run_done": False, "last_heartbeat": 0.0}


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


def notify_ad(ad, ai_verdict=None):
    """اعلان یک آگهی؛ True اگر اعلان رسید. سود بالا (نمرهٔ AI ≥ ۷۰) → تاکید."""
    high = keyword_hit(ad["title"], CFG["filters"]["high_value_keywords"])
    broken = keyword_hit(ad["title"], CFG["filters"]["broken_keywords"])
    top = bool(ai_verdict and ai_verdict["score"] >= AI_TOP_SCORE)
    title = (("⭐ " if high else "") + ("🔧 " if broken else "")
             + ("💰 " if top else "") + ad["title"])
    if ad["price"]:
        title += " | {:,} تومان".format(ad["price"])
    lines = ["📍 " + (ad["city"] or "—")]
    if ad["age"] is not None:
        lines.append("🕐 {} دقیقه پیش".format(int(ad["age"])))
    if ai_verdict:
        lines.append("🤖 ارزیابی: {}/100 — {}".format(
            ai_verdict["score"], ai_verdict["reason"] or "—"))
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
AI_MODELS = {"pollinations": "openai", "groq": "llama-3.3-70b-versatile",
             "gemini": "gemini-3.5-flash-lite"}
AI_MIN_INTERVAL = {"pollinations": 46.0, "groq": 4.0, "gemini": 4.0}
# حداقل فاصلهٔ بین دو فراخوانی AI (ثانیه) — pollinationsِ بدون کلید: سقف ۱ پاسخ در ۴۵ ثانیه برای هر IP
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

معیارها:
- طلای قابل استخراج را به گرم تخمین بزن — بعد از استخراج، طلا خالص (۲۴ عیار) است؛ دوربین دیجیتال، موبایل، هارد کامپیوتر، پروژکتور، مادربرد، پردازنده، رم، کارت گرافیک و برد صنعتی معمولاً طلادارترند.
- دستگاه اصل ساخت ژاپن یا اروپا ارزش بیشتری دارد؛ ساخت چین/هند کم‌ارزش‌تر است.
- آگهی تبریز بهترین است (خریدار همان‌جاست، هزینه ارسال ندارد)؛ شهرهای دورتر با هزینه ارسال سود را کم می‌کنند.
- دستگاه خراب یا معیوب اشکالی ندارد — معمولاً ارزان‌تر و بهتر است.
- قاب، گلس، شارژر، خدمات، نصب و کالای مجازی طلا ندارند.
- سود = ارزش طلای قابل استخراج (با قیمت روز) منهای قیمت آگهی؛ buy فقط وقتی true که سود واقعی و قابل‌توجه باشد.
- score با سود بالا و پایین می‌رود: هرچه ارزش طلا نسبت به قیمت آگهی بیشتر، نمرهٔ بالاتر — مثلاً دو برابر خیلی بهتر از ۱.۲ برابر است.

فقط همین JSON را برگردان، هیچ متن دیگری ننویس:
{{"buy": true, "score": 75, "reason": "یک جملهٔ کوتاه: گرم طلای تخمینی، ارزش تومانی و دلیل"}}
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


def ai_evaluate(ad):
    """ارزیابی تناسب قیمت با طلای قابل استخراج — تنها با ai.enabled=true فعال است.

    خروجی: {"buy", "score", "reason}" یا None. None یعنی ماژول خاموش است یا
    AI خطا داد — در هر دو حالت مثل قبل اعلان ارسال می‌شود (fail-open) تا
    هیچ فرصتی از دست نرود."""
    cfg = CFG["ai"]
    if not cfg["enabled"]:
        return None
    wait = AI_MIN_INTERVAL[cfg["provider"]] - (time.time() - _ai_last_call[0])
    if wait > 0:
        time.sleep(wait)
    _ai_last_call[0] = time.time()
    prompt = AI_PROMPT.format(
        title=ad["title"], price=ad["price"], city=ad["city"] or "—",
        description=(fetch_ad_description(ad["token"]) or "—")[:2000],
        gold_price=gold_price_line())
    if cfg["provider"] == "gemini":
        status, text = http(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + AI_MODELS["gemini"] + ":generateContent",
            {"contents": [{"parts": [{"text": prompt}]}],
             "generationConfig": {"temperature": 0.2,
                                  "responseMimeType": "application/json"}},
            extra_headers={"x-goog-api-key": cfg["api_key"]})
        if status != 200:
            log("⚠ خطای Gemini (HTTP %s) — اعلان بدون ارزیابی AI ارسال می‌شود" % status)
            return None
        try:
            raw = json.loads(text)["candidates"][0]["content"]["parts"][0]["text"]
        except (ValueError, KeyError, IndexError):
            log("⚠ پاسخ نامعتبر Gemini — اعلان بدون ارزیابی AI ارسال می‌شود")
            return None
    else:
        if cfg["provider"] == "pollinations":  # رایگان و بدون کلید
            url, headers = "https://text.pollinations.ai/openai", None
        else:  # groq
            url, headers = ("https://api.groq.com/openai/v1/chat/completions",
                            {"Authorization": "Bearer " + cfg["api_key"]})
        status, text = http(url,
            {"model": AI_MODELS[cfg["provider"]], "temperature": 0.2,
             "response_format": {"type": "json_object"},
             "messages": [{"role": "user", "content": prompt}]},
            extra_headers=headers)
        if status != 200:
            log("⚠ خطای %s (HTTP %s) — اعلان بدون ارزیابی AI ارسال می‌شود"
                % (cfg["provider"], status))
            return None
        try:
            raw = json.loads(text)["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError):
            log("⚠ پاسخ نامعتبر %s — اعلان بدون ارزیابی AI ارسال می‌شود"
                % cfg["provider"])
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
    return {"buy": data["buy"],
            "score": data["score"] if isinstance(data.get("score"), int) else 0,
            "reason": str(data.get("reason") or "")[:200]}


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
    verdict = ai_evaluate(ad)
    if verdict is not None and not verdict["buy"]:
        state["seen"][token] = time.time()
        log("🤖 AI رد کرد: %s | %s" % (ad["title"], verdict["reason"] or "به‌صرفه نیست"))
        return False
    if not notify_ad(ad, verdict):
        return False
    state["stats"]["notified"] += 1
    state["seen"][token] = time.time()
    return True


def run_cycle(state):
    """یک دور کامل: همهٔ جستجوها → فیلتر → اعلان. خروجی: IP محدود شد؟"""
    scan = CFG["scan"]
    stats = {"new": 0, "sent": 0}
    blocked = False
    was_first = not state["first_run_done"]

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
    if cfg["ai"]["enabled"]:
        if cfg["ai"]["provider"] not in AI_MODELS:
            raise SystemExit("⛔ ai.provider باید pollinations، groq یا gemini باشد")
        if cfg["ai"]["provider"] != "pollinations" and not cfg["ai"]["api_key"].strip():
            raise SystemExit("⛔ برای gemini/groq وقتی ai.enabled روشن است، ai.api_key الزامی است")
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
