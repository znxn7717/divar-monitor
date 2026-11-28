# 🏆 ربات شکار طلادار دیوار (Divar Gold Monitor)

پایش لحظه‌ای آگهی‌های الکترونیکی سایت دیوار در **کل استان آذربایجان شرقی** و اعلان فوریِ اقلام ارزان‌قیمتی که ارزش بازیافت طلا دارند (موبایل، مادربرد، پردازنده، رم، هارد، کارت گرافیک، کنسول، تجهیزات شبکه، بورد و ماژول صنعتی و...) — تا شما زودتر از بقیه خریدارها خبردار شوید.

ربات هر دوره، دسته‌های تعریف‌شده را با فیلتر قیمت ۱۰۰ هزار تا ۱ میلیون تومان جستجو می‌کند، آگهی‌های تازه را از قدیمی‌ها جدا می‌کند، اسپم و لوازم جانبی بی‌ارزش را حذف می‌کند و برای هر آگهی جدید یک اعلان غنی (عکس + قیمت + لینک مستقیم + شهر) به موضوع ntfy شما می‌فرستد؛ کالاهای پرارزش با **اولویت اضطراری** (زنگ مداوم) اطلاع‌رسانی می‌شوند.

---

## 🇬🇧 English TL;DR (for AI agents & new contributors)

**Divar Gold Monitor** — a single-file, **stdlib-only** Python 3.7+ bot that polls the unofficial Divar (Iranian classifieds) search API every N seconds for fresh electronics ads in East Azerbaijan province (Tabriz area), within a configurable Toman price range. It filters junk (accessories, virtual goods like Instagram pages, toys — using **ZWNJ-safe two-level keyword matching**), deduplicates ads across restarts via a JSON state file, and pushes rich notifications (image, price, deep link, priority 4/5) to an **ntfy.sh** topic. If ntfy.sh is unreachable (e.g. Iran-hosted servers), notifications can be relayed through the **Google Translate web proxy** (`<host>.translate.goog`, GET-based publish with `_x_tr_sl=en&_x_tr_tl=es`).

- **Scheduling** uses Python's built-in `sched` module (no systemd unit, no cron).
- **All settings** live in `config.json` (CLI args override it; built-in defaults are the fallback). The shipped `config.json` is byte-identical in meaning to the built-in defaults.
- **Deployment**: `docker compose up -d --build` (state/logs persist in `./data/`).
- Everything else in this README is in **Persian**. Before changing any code, read «پروتکل نگهداری» (maintenance protocol) and «نقشهٔ کد» (code map) below — this README **must be updated together with every code/config/behavior change**.

---

## جدول محتوا

1. [معماری — چگونه کار می‌کند](#معماری--چگونه-کار-می-کند)
2. [راه‌اندازی سریع](#راهاندازی-سریع)
3. [فایل تنظیمات config.json](#فایل-تنظیمات-configjson)
4. [مرجع خط فرمان](#مرجع-خط-فرمان)
5. [دانش فنی: API غیررسمی دیوار](#دانش-فنی-api-غیررسمی-دیوار)
6. [خط لولهٔ فیلترها](#خط-لولهٔ-فیلترها)
7. [زمان‌بندی با ماژول sched](#زمانبندی-با-ماژول-sched)
8. [اعلان‌ها و رلهٔ گوگل‌ترنسلیت](#اعلانها-و-رله-گوگلترنسلیت)
9. [ساختار پروژه و فایل وضعیت](#ساختار-پروژه-و-فایل-وضعیت)
10. [تست و توسعه](#تست-و-توسعه)
11. [نقشهٔ کد](#نقشه-کد)
12. [پروتکل نگهداری (الزامی)](#پروتکل-نگهداری-الزامی)
13. [عیب‌یابی](#عیبیابی)
14. [محدودیت‌ها و ملاحظات](#محدودیتها-و-ملاحظات)

---

## معماری — چگونه کار می‌کند

```mermaid
flowchart TD
    S["زمان‌بند sched — هر interval ثانیه"] --> C["run_cycle — یک دور بررسی"]
    C --> J["divar_search برای هر job از jobs"]
    J --> P["parse_widget — ساخت شیء آگهی"]
    P --> F1{"قیمت در بازه؟"}
    F1 -- "نه" --> MEM["ثبت در seen"]
    F1 --> F2{"سن آگهی ≤ max_ad_age_minutes؟"}
    F2 -- "نه" --> MEM
    F2 --> F3{"کلیدواژهٔ حذفی در عنوان؟"}
    F3 -- "بله" --> MEM
    F3 --> F4{"قبلاً دیده شده؟"}
    F4 -- "بله" --> SKIP["رد بی‌صدا"]
    F4 -- "نه" --> N["notify_ad → ntfy"]
    N --> HV{"کالای پرارزش؟"}
    HV -- "بله" --> P5["اولویت ۵ + ⭐"]
    HV -- "نه" --> P4["اولویت ۴"]
    P5 --> MEM
    P4 --> MEM
```

نکات کلیدی رفتار:

- **دور اول (baseline):** اولین دورهٔ کامل پس از هر `--reset` یا پاک شدن فایل وضعیت، فقط آگهی‌ها را در حافظه ثبت می‌کند و **اعلان نمی‌فرستد** (تا با انبوه آگهی‌های موجود بمباران نشوید). از دور دوم به بعد فقط آگهی‌های جدید اعلان می‌گیرند.
- **اگر ارسال اعلان شکست بخورد** (مثلاً قطعی شبکه)، آگهی «دیده‌شده» ثبت نمی‌شود و دور بعدی دوباره تلاش می‌کند.
- **محدود شدن IP (403/429):** فاصلهٔ دوره‌ها به‌صورت خودکار تا ۸ برابر زیاد می‌شود و یک هشدار به ntfy می‌رود؛ بعد از موفقیت‌های پیاپی به‌تدریج به حالت عادی برمی‌گردد.

## راه‌اندازی سریع

### ۱) گوشی خود را وصل کنید (یک‌بار برای همیشه)

در اپلیکیشن **ntfy** (اندروید/iOS یا ntfy.sh در مرورگر) موضوع `znxn8585` را subscribe کنید. همهٔ اعلان‌ها همان‌جا می‌رسد.

### ۲) اجرا روی سرور با Docker (روش پیشنهادی)

```bash
git clone <آدرس-ریپازیتوری> divar-gold-monitor && cd divar-gold-monitor
docker compose up -d --build        # ساخت و اجرای دائمی
docker compose logs -f              # دیدن لاگ زنده
```

- تنظیمات را در `config.json` تغییر دادید؟ فقط `docker compose restart` (نیازی به build مجدد نیست چون config.json از هاست سوار می‌شود).
- وضعیت و لاگ‌ها در پوشهٔ `./data/` هاست ذخیره می‌شوند و بین ری‌استارت‌ها حفظ می‌وند.

### ۳) اجرای مستقیم با پایتون (بدون Docker)

```bash
python3 divar_gold_monitor.py --test-notify   # باید «موفق ✓» چاپ کند
python3 divar_gold_monitor.py                 # اجرای دائمی (زمان‌بند داخلی)
```

> **سرور داخل ایران؟** اگر سرورتان داخل ایران است و ntfy.sh فیلتر است، در `config.json` مقدار `ntfy.relay_enabled` را `true` کنید تا اعلان‌ها از رلهٔ گوگل‌ترنسلیت ارسال شوند (توضیح کامل در بخش [اعلان‌ها](#اعلانها-و-رله-گوگلترنسلیت)).

## فایل تنظیمات config.json

**اولویت تنظیمات:** پیش‌فرض‌های داخلی اسکریپت ← `config.json` ← آرگومان‌های خط فرمان (چپ به راست، هر مرحله قبلی را بازنویسی می‌کند).

فایل پیش‌فرض دقیقاً همان مقدارهای داخلی اسکریپت را دارد؛ هر کلیدی را که از فایل حذف کنید، مقدار داخلی همان کلید استفاده می‌شود. کلیدهای ناشناخته فقط هشدار می‌گیرند (برای شکار اشتباه تایپی).

| بخش | کلید | نوع | پیش‌فرض | توضیح |
|---|---|---|---|---|
| `ntfy` | `server` | string | `https://ntfy.sh` | سرور ntfy (قابل تغییر به سرور شخصی) |
| `ntfy` | `topic` | string | `znxn8585` | موضوع اعلان‌ها — همین را در اپ subscribe کنید |
| `ntfy` | `relay_enabled` | bool | `false` | ارسال اعلان‌ها از رلهٔ گوگل‌ترنسلیت (وقتی ntfy.sh در دسترس نیست) |
| `scan` | `interval_seconds` | int ≥ ۳۰ | `120` | فاصلهٔ دوره‌های بررسی؛ کمتر از ۶۰ توصیه نمی‌شود |
| `scan` | `city_ids` | [string] | `["891"]` | `891` = کل آذربایجان شرقی؛ جدول شهرها پایین‌تر |
| `scan` | `price_min_toman` | int | `100000` | کف قیمت (تومان) |
| `scan` | `price_max_toman` | int | `1000000` | سقف قیمت (تومان) |
| `scan` | `max_ad_age_minutes` | int | `60` | آگهی قدیمی‌تر از این فقط ثبت می‌شود، اعلان نمی‌گیرد |
| `scan` | `max_pages_per_job` | int ۱ تا ۱۰ | `3` | عمق صفحه‌بندی هر جستجو (هر صفحه ~۲۵ آگهی) |
| `scan` | `request_jitter_seconds` | [float, float] | `[2.0, 4.5]` | فاصلهٔ تصادفی بین درخواست‌های پشت‌سرهم |
| `filters` | `exclude_keywords` | [string] | ۶۳ کلیدواژه | اگر در عنوان باشد → بدون اعلان (لوازم جانبی، اسپم، کالای مجازی...) |
| `filters` | `high_value_keywords` | [string] | ۴۸ کلیدواژه | اگر در عنوان باشد → اولویت اضطراری (۵) + ⭐ |
| `jobs` | (آرایه) | list | ۵ دسته | هر عضو: `{"name", "category", "query"}` — توضیح پایین‌تر |
| `notifications` | `heartbeat_hours` | int ≥ ۰ | `6` | هر چند ساعت یک‌بار پیام «ربات فعاله»؛ `0` = خاموش |
| `notifications` | `priority_normal` | int ۱ تا ۵ | `4` | اولویت اعلان عادی |
| `notifications` | `priority_high_value` | int ۱ تا ۵ | `5` | اولویت اعلان کالای پرارزش |
| `storage` | `state_file` | string | `data/seen_ads.json` | مسیر فایل حافظه (نسبی = کنار اسکریپت) |
| `storage` | `log_file` | string | `data/divar_monitor.log` | مسیر فایل لاگ |
| `storage` | `seen_ttl_days` | int | `21` | عمر آگهی‌های ثبت‌شده در حافظه |

**ساختار `jobs`** — هر عضو یک جستجوی جداگانه در هر دوره است:

```json
{"name": "نام نمایشی", "category": "شناسه-دسته-دیوار", "query": "عبارت-جستجو-یا-null"}
```

- `category` **الزامی** است؛ بدون آن فیلتر قیمت و مرتب‌سازی دیوار اعمال نمی‌شود (توضیح در بخش API).
- `query` اختیاری است؛ `null` یعنی کل دسته.
- مقدارهای مفید دسته: `electronic-devices` (کالای دیجیتال)، `parts-accessories` (قطعات خودرو)، `tools-materials-equipment` (تجهیزات و صنعتی)، `appliance` (لوازم خانگی).

**کد شهرهای آذربایجان شرقی** (برای `scan.city_ids`):

| کد | شهر | کد | شهر |
|---|---|---|---|
| `891` | کل استان آذربایجان شرقی | `762` | مراغه |
| `5` | تبریز | `763` | مرند |
| `759` | اهر | `764` | میانه |
| `760` | بناب | `852` | سراب |
| `761` | سهند | `853` | آذرشهر |
| `3503` | شبستر | `3518` | اسکو |
| `3506` | جلفا | | |

## مرجع خط فرمان

| گزینه | توضیح |
|---|---|
| `--once` | فقط یک دور بررسی و خروج (مناسب تست و cron شخصی) |
| `--test-notify` | ارسال یک پیام تست به ntfy و خروج (کد خروج: ۰=موفق) |
| `--status` | نمایش تنظیمات فعال و آمار (تعداد آگهی‌های حافظه، اعلان‌ها و...) |
| `--reset` | پاک کردن حافظهٔ آگهی‌های دیده‌شده (دور بعدی = دور اول baseline) |
| `--config PATH` | مسیر فایل تنظیمات (پیش‌فرض: `config.json` کنار اسکریپت) |
| `--interval SEC` | بازنویسی `scan.interval_seconds` (حداقل ۳۰) |
| `--topic NAME` | بازنویسی `ntfy.topic` |
| `--no-notify` | بررسی کامل بدون ارسال اعلان (تست خط لوله) |
| `--relay` | روشن کردن رلهٔ گوگل‌ترنسلیت برای این اجرا |
| `--quiet` | خروجی کمتر در کنسول (لاگ فایل کامل می‌ماند) |

## دانش فنی: API غیررسمی دیوار

> ⚠️ این API **غیررسمی** است (همان API وب‌سایت divar.ir) و ممکن است هر زمان بدون اطلاع قبلی تغییر کند. قدیمی‌ترین نقطهٔ شکست احتمالی همین‌جاست.

**نقطهٔ پایانی:**

```
POST https://api.divar.ir/v8/postlist/w/search
Content-Type: application/json
```

**بدنهٔ درخواست:**

```json
{
  "city_ids": ["891"],
  "search_data": {
    "form_data": {
      "data": {
        "category": {"str": {"value": "electronic-devices"}},
        "price": {"number_range": {"minimum": "100000", "maximum": "1000000"}},
        "sort": {"str": {"value": "sort_date"}}
      }
    },
    "query": "بورد"
  },
  "pagination_data": {
    "@type": "type.googleapis.com/post_list.PaginationData",
    "last_post_date": "<از پاسخ صفحهٔ قبل>",
    "page": 2,
    "layer_page": 2
  }
}
```

**یافته‌های حیاتی (با آزمون واقعی به دست آمده):**

1. **فیلتر `price` و `sort` فقط وقتی اعمال می‌شوند که `category` در درخواست باشد.** به همین دلیل هر job باید دسته داشته باشد — این محدودیت سرور است نه انتخاب طراحی.
2. **زمان دقیق انتشار** هر آگهی در `action_log.server_side_info.info.sort_date` (ISO-8601 یو‌تی‌سی) می‌آید — مبنای اصلی محاسبهٔ سن آگهی. متن نسبی («یک ربع پیش») در `bottom_description_text` فقط پشتیبان است.
3. **صفحه‌بندی:** پاسخ کلید `pagination` دارد؛ اگر `pagination.has_next_page` و `pagination.data.last_post_date` موجود باشد می‌توان صفحهٔ بعد را با `pagination_data` خواست. برنامه حداکثر تا `max_pages_per_job` صفحه جلو می‌رود و فقط وقتی عمیق‌تر می‌رود که آخرین آگهیِ صفحه هنوز تازه باشد.
4. هدرهای درخواست باید شبیه مرورگر باشند (`User-Agent`, `Origin: https://divar.ir` و...) — در ثابت `HTTP_HEADERS`.

**نگاشت فیلدهای پاسخ** (هر سطرِ `list_widgets` وقتی `widget_type == "POST_ROW"`):

| فیلد پاسخ دیوار | استفاده در برنامه |
|---|---|
| `data.token` | شناسهٔ یکتای آگهی + ساخت لینک `https://divar.ir/v/<token>` |
| `data.title` | عنوان (ورودی فیلتر کلیدواژه‌ها) |
| `data.middle_description_text` | متن قیمت («۴۹۰,۰۰۰ تومان») |
| `data.bottom_description_text` | زمان نسبی («۳ دقیقه پیش») — پشتیبان sort_date |
| `data.top_description_text` | وضعیت («کارکرده» / «نو») |
| `data.image_url` | عکس بندانگشتی → آیکون اعلان |
| `data.red_text` | موجود = آگهی تبلیغاتی (پله) |
| `action_log.server_side_info.info.sort_date` | زمان دقیق انتشار (UTC) |
| `action.payload.web_info.city_persian` / `district_persian` | شهر و محله |

## خط لولهٔ فیلترها

ترتیب ارزیابی در `ad_is_target()` (اولین رد = خروج):

1. **قیمت** در بازهٔ [min, max] تومان — هم سمت سرور فیلتر می‌شود و هم دوباره در برنامه بازبینی می‌شود (دفاع دو لایه).
2. **سن آگهی** ≤ `max_ad_age_minutes` — محاسبه از `sort_date` دقیق.
3. **کلیدواژه‌های حذفی** (`filters.exclude_keywords`) در عنوان.
4. **تکراری نبودن** — توکن در `data/seen_ads.json` نباشد.

**تطبیق دو سطحی کلیدواژه‌ها (تابع `keyword_hit`):**

- **سطح ۱ (عادی):** کلیدواژه در عنوانِ ساده‌شده (`fold_title`: نیم‌فاصله→فاصله، حروف کوچک).
- **سطح ۲ (فشرده):** برای کلیدواژه‌های ≥ ۳ نویسه، هر دو طرف از هر فاصله/نیم‌فاصله/کشیده خالی می‌شوند (`compact_title`) و بعد مقایسه می‌شوند. این ترفند «کا‌ور» (با نیم‌فاصله وسط کلمه) برای دور زدن فیلتر را خنثی می‌کند. کلیدواژه‌های خیلی کوتاه (مثل «رم») فقط سطح ۱ می‌گیرند تا خطای مثبت کاذب ندهند.

**دسته‌بندی لیست حذفی‌ها** (در `config.json` کامنت‌گذاری نشده — JSON کامنت ندارد؛ اینجا توضیح می‌دهیم):

- لوازم جانبی بدون طلا: قاب، گلس، کاور، شارژر، کابل، هندزفری، باتری و...
- کالای مجازی/غیرکالایی: پیج، اینستاگرام، فالوور، ممبر، کانال تلگرام، آموزش و...
- اسباب‌بازی: اسباب، عروسک، پاپیون
- فن‌های رایانه (ارزش بازیافت ناچیز): فن کیس، فن کامپیوتر و...
- مصالح ساختمانی (که با جستجوی «بورد» قاطی می‌شوند): سمنت، وایت، فایبر
- آگهی‌های «خریدار» (رقبا): میخرم، خریدار و...

اگر آگهی نامرتبطی باز هم رد شد، عنوانش را به `filters.exclude_keywords` اضافه کنید و ری‌استارت کنید.

## زمان‌بندی با ماژول sched

اجرای دائمی (`run_forever`) از **زمان‌بند داخلی پایتون** (`sched.scheduler`) استفاده می‌کند — نه systemd، نه cron، نه حلقهٔ خام `while + sleep`:

- هر دور پس از پایان، زمان دور بعدی را با `scheduler.enterabs` رزرو می‌کند؛ فاصلهٔ واقعی = `interval × block_multiplier − مدتِ طول کشیدهٔ خودِ دور` (حداقل ۲۰ ثانیه).
- `block_multiplier` هنگام 403/429 تا ۸ برابر زیاد می‌شود و با موفقیت‌های پیاپی به‌تدریج برمی‌گردد به ۱.
- خروج تمیز با `Ctrl+C` (یا `docker compose stop`).

## اعلان‌ها و رلهٔ گوگل‌ترنسلیت

**مسیر عادی:** POST به‌صورت JSON به ریشهٔ سرور ntfy (`https://ntfy.sh/`) با این payload (روش JSON برای پشتیبانی کامل متن فارسی):

```json
{
  "topic": "znxn8585",
  "title": "⭐ خریدوفروش تلویزیون قدیمی و مانیتور | ۱ میلیون تومان",
  "message": "📍 تبریز\n🕐 یک ربع پیش\n🏷 کارکرده\n🔗 https://divar.ir/v/waJYdYd5",
  "priority": 5,
  "tags": ["moneybag", "fire"],
  "click": "https://divar.ir/v/waJYdYd5",
  "icon": "https://s100.divarcdn.com/..."
}
```

اگر سرور ntfy خطای HTTP بدهد، روش پشتیبانِ «ارسال با هدر» امتحان می‌شود (عنوان فارسی به‌صورت بایت UTF-8 در هدر `Title`).

**اولویت‌ها:** `4` = بالا (صدای معمولی) برای همهٔ آگهی‌ها؛ `5` = اضطراری (زنگ بلند و مداوم در اندروید) برای کالاهای پرارزش (فهرست `filters.high_value_keywords`) — این آگهی‌ها پیشوند ⭐ هم می‌گیرند.

**رلهٔ گوگل‌ترنسلیت (`ntfy.relay_enabled` یا `--relay`):** وقتی سرور شما به ntfy.sh دسترسی مستقیم ندارد (فیلترینگ ایران)، اعلان از پروکسی وب مترجم گوگل عبور می‌کند:

```
GET https://ntfy-sh.translate.goog/<topic>/publish?title=...&message=...&tags=...&priority=...&click=...&_x_tr_sl=en&_x_tr_tl=es
```

- قاعدهٔ ساختن میزبان: `ntfy.sh` ← `ntfy-sh.translate.goog` (نقطه‌ها ← خط تیره + `.translate.goog`).
- پارامترهای `_x_tr_sl=en&_x_tr_tl=es` **الزامی‌اند** (بدون آن‌ها 400؛ `sl=auto` صفحهٔ کپچا می‌دهد).
- پاسخ موفق = HTTP 200 با JSON خودِ ntfy (شامل `"event"`). اگر صفحهٔ کپچای گوگل بیاید، یک‌بار تلاش مجدد می‌شود و بعد رها.
- محدودیت: این رله فقط برای publish است؛ خواندن (subscribe) از آن ممکن نیست. سهمیهٔ IPهای پروکسی گوگل نزد ntfy هم مشترک است — اگر اشباع شد، پیام‌ها با تأخیر یا ناکام می‌روند.

## ساختار پروژه و فایل وضعیت

```
.
├── divar_gold_monitor.py   # کل برنامه (تک‌فایل، فقط کتابخانهٔ استاندارد)
├── config.json             # تنظیمات (کلیدها در جدول بالا)
├── Dockerfile              # تصویر python:3.12-slim + tzdata
├── docker-compose.yml      # اجرای دائمی + volume های data و config
├── .dockerignore / .gitignore
├── README.md               # همین فایل — با هر تغییر باید به‌روز شود
└── data/                   # موقع اجرا ساخته می‌شود (gitignore است)
    ├── seen_ads.json       # حافظهٔ آگهی‌های دیده‌شده + آمار
    └── divar_monitor.log   # لاگ کامل (روشنایی: اگر از ۵MB بگذرد چرخیده می‌شود)
```

**قالب `seen_ads.json`:**

```json
{
  "seen": {"<توکن-آگهی>": <unix-timestamp-دیدن>, ...},
  "stats": {"notified": 3, "cycles": 2, "started": 1795808000},
  "first_run_done": true,
  "last_heartbeat": 1795808000
}
```

نوشتن اتمیکی است (اول `.tmp` بعد `os.replace`)؛ رکوردهای قدیمی‌تر از `storage.seen_ttl_days` موقع ذخیره پاک می‌شوند.

## تست و توسعه

**چک‌لیست تست (بعد از هر تغییر اجرا کنید):**

```bash
python3 -m py_compile divar_gold_monitor.py          # ۱) سلامت ساختار
python3 divar_gold_monitor.py --status               # ۲) تنظیمات و config.json
python3 divar_gold_monitor.py --once --no-notify     # ۳) اسکن واقعی بدون اعلان
python3 divar_gold_monitor.py --test-notify          # ۴) تحویل اعلان (در صورت نیاز --relay)
```

**تست واحد فیلترها (سریع و بدون شبکه):**

```bash
python3 - <<'EOF'
import sys; sys.path.insert(0, ".")
import divar_gold_monitor as d
cases = [  # (عنوان, انتظار is_excluded)
    ("پیج اینستا گرام بازدید بالا", True),
    ("کا\u200cور s25 Fe و A55", True),          # کاور با نیم‌فاصله — ترفند دور زدن
    ("فن\u200cکامپیوتر", True),
    ("گوشی موبایل وبردارباکس گل های گل پاپیون راجستوجوکن", True),
    ("مادربرد asus سالم", False),
    ("ایرپاد گیمینگ", False),
    ("دوربین مداربسته", False),
    ("گیرنده دیجیتال با ۶۰۰ کانال", False),      # «کانال» تنها حذف نمی‌کند
]
bad = [(t, e, d.is_excluded(t)) for t, e in cases if d.is_excluded(t) != e]
print("ALL PASS" if not bad else "FAIL: %r" % bad)
assert d.is_high_value("مادربرد asus") and not d.is_high_value("یخچال")
print("high_value PASS")
EOF
```

**کارهای رایج توسعه:**

- **افزودن دستهٔ جدید:** یک عضو به `jobs` در `config.json` اضافه کنید (مثلاً `{"name": "لوازم خانگی", "category": "appliance", "query": null}`) و ری‌استارت کنید.
- **حذف آگهی‌های مزاحم:** کلیدواژه به `filters.exclude_keywords` اضافه کنید.
- **تغییر محدوده جغرافیایی/قیمتی:** `scan.city_ids` / `scan.price_*_toman`.

## نقشهٔ کد

همه‌چیز در `divar_gold_monitor.py` (تک‌فایل) — به ترتیب از بالا:

| بخش | توابع/ثابت‌ها | مسئولیت |
|---|---|---|
| docstring و imports | — | فقط کتابخانهٔ استاندارد؛ `sched` برای زمان‌بندی |
| تنظیمات (پیش‌فرض‌های داخلی) | `NTFY_*`, `PRICE_*`, `CITY_IDS`, `POLL_INTERVAL`, `MAX_*`, `EXCLUDE_KEYWORDS`, `HIGH_VALUE_KEYWORDS`, `SEARCH_JOBS`, مسیرهای `data/` | مقادیر fallback وقتی config.json کلیدی ندارد |
| فایل تنظیمات | `load_config()`, `_as_int()`, `apply_config()` | خواندن/اعتبارسنجی/اعمال config.json روی گلوبال‌ها |
| ابزارها | `log()`, `to_int()`, `to_fa()`, `toman_short()`, `parse_sort_date()`, `parse_relative_minutes()`, `fold_title()`, `compact_title()`, `keyword_hit()` | لاگ، اعداد فارسی، زمان نسبی، تطبیق کلیدواژه دو سطحی |
| لایهٔ HTTP | `http_json()` | GET/POST + retry خطاهای موقتی + تفکیک 403/429 |
| جستجوی دیوار | `divar_search()`, `parse_widget()`, `is_high_value()`, `is_excluded()`, `ad_is_target()` | ساخت درخواست، پارس پاسخ، فیلترها |
| حافظه | `load_state()`, `save_state()`, `default_state()` | seen_ads.json اتمیکی + TTL |
| اعلان | `ntfy_publish()`, `ntfy_relay_publish()`, `notify_ad()` | سه مسیر: JSON POST، هدر POST، رلهٔ GET |
| هستهٔ اجرا | کلاس `Monitor`: `run_cycle()`, `run_forever()`, `handle_block()`, `alert_once()` | یک دور بررسی، زمان‌بند sched، عقب‌نشینی 403/429، هشدارها |
| CLI | `main()` | argparse، بارگذاری config، test-notify/reset/status/once/forever |

## پروتکل نگهداری (الزامی)

این بخش برای **انسان و هوش مصنوعی** که می‌خواهند پروژه را تغییر دهند:

1. **قاعدهٔ طلایی:** هیچ تغییری در کد/رفتار/تنظیمات کامل نیست مگر اینکه بخش مرتبطِ همین README **در همان تغییر** به‌روز شود (مثلاً کلید جدید config → جدول «فایل تنظیمات» + فایل `config.json`؛ تابع جدید → «نقشهٔ کد»؛ رفتار جدید فیلتر → «خط لولهٔ فیلترها»).
2. **محدودیت‌های فنی باید حفظ شود:** فقط کتابخانهٔ استاندارد پایتون (بدون pip)؛ تک‌فایل ماندن `divar_gold_monitor.py`؛ پیام‌های کاربر به فارسی؛ زمان‌بندی فقط با `sched` (نه systemd/cron/حلقهٔ خام).
3. **قبل از تحویل هر تغییر** چک‌لیست «تست و توسعه» باید پاس شود (چهار دستور بالای همین بخش).
4. **اعداد و ادعاها:** اگر رفتاری با آزمون واقعی تأیید نشده، در README ننویسید که «کار می‌کند» — بنویسید فرض/حدس است.
5. **API دیوار غیررسمی است:** اگر پاسخ API تغییر کرد، اول `--once --no-notify` را با لاگ بگیرید، ساختار پاسخ جدید را مستند کنید، بعد `parse_widget`/`divar_search` را اصلاح کنید.

## عیب‌یابی

| نشانه | علت احتمالی | راه‌حل |
|---|---|---|
| هیچ اعلانی نمی‌آید | دور اول baseline است / همهٔ آگهی‌ها دیده‌شده‌اند / آگهی‌ها قدیمی‌تر از سقف سن‌اند | `--status` و انتهای لاگ را ببینید؛ کمی صبر کنید تا آگهی تازه بیاید |
| «دسترسی به ntfy برقرار نشد» در لاگ | سرور به ntfy.sh دسترسی ندارد | `ntfy.relay_enabled: true` یا `--relay` |
| 403/429 مکرر در لاگ | IP محدود شده | فاصله را بیشتر کنید (`interval_seconds`)، IP سرور را عوض کنید؛ برنامه خودش هم کند می‌شود |
| اعلان رله می‌رود ولی دیر/نمی‌رسد | اشباع سهمیهٔ IP پروکسی گوگل نزد ntfy | چند دقیقه بعد دوباره؛ یا سرور خارج از ایران |
| `⚠ کلیدهای ناشناخته در config.json` | غلط تایپی در نام کلید | با جدول «فایل تنظیمات» چک کنید |
| آگهی مزاحم هنوز می‌آید | کلیدواژه‌اش در لیست حذفی نیست | عنوان را به `filters.exclude_keywords` اضافه کنید + ری‌استارت |
| بعد از `docker compose up` کانتینر exit می‌کند | config.json معتبر نیست یا `./config.json` وجود ندارد | `docker compose logs` ببینید؛ فایل باید کنار compose باشد |

## محدودیت‌ها و ملاحظات

- API دیوار **غیررسمی** است؛ مسئولیت رعایت قوانین و شرایط استفادهٔ دیوار با کاربر است و ممکن است هر زمان بدون اطلاع بشکند.
- فاصلهٔ بررسی را **کمتر از ۶۰ ثانیه** نگذارید (خطر محدود شدن IP).
- برای دیدن کامل آگهی‌ها (بعضی آگهی‌ها فقط به IP ایران نمایش داده می‌شوند) اجرا روی **سرور داخل ایران** بهتر است — که آن‌جا هم رلهٔ گوگل برای ntfy لازم می‌شود.
- سهمیهٔ رایگان ntfy.sh: حدود ۲۵۰ پیام در روز به ازای هر IP؛ برای مصرف بالا سرور ntfy شخصی بگذارید و `ntfy.server` را عوض کنید.
- سن آگهی‌ها فقط از لحظهٔ «دیدن» توسط رات محاسبه می‌شود؛ آگهی‌ای که در فاصلهٔ دو دور منتشر و حذف شده باشد دیده نمی‌شود (محدودیت ذاتی polling).
