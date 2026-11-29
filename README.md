# ربات شکار طلادار دیوار

پایش آگهی‌های الکترونیکی **دیوار در کل ایران** و اعلان فوری اقلام ارزان اما باارزش (قابل استرداد طلا: گوشی، مادربرد، پردازنده، رم، هارد، کنسول، بورد صنعتی و...) به موضوع ntfy شما — تا زودتر از بقیهٔ خریدارها خبردار شوید.

تک‌فایل، فقط کتابخانهٔ استاندارد پایتون ۳.۷+، زمان‌بند داخلی `sched` (بدون cron/systemd). **تنها منبع تنظیمات `config.json` است** — پیش‌فرض داخلی و آرگومان خط فرمان وجود ندارد.

> **English:** stdlib-only single-file Python bot polling the unofficial Divar search API for fresh electronics ads **Iran-wide** (omitting `city_ids` from the request = all of Iran, verified against the live API), junk-filtering via whitespace-squashed keyword matching, deduplicating via a JSON state file, pushing ntfy notifications (priority 5 + ⭐ for high-value items). If ntfy.sh is blocked, publishing relays through the Google-Translate proxy. No CLI flags — `config.json` is the single source of truth. Deploying with `docker compose up --watch` auto-rebuilds and restarts on any code/config change. Rest of this file is Persian.

## راه‌اندازی

**۱)** در اپ ntfy (اندروید/iOS یا ntfy.sh در مرورگر) موضوع `znxn8585` را subscribe کنید.

**۲) سرور —**

```bash
git clone https://github.com/znxn7717/divar-monitor && cd divar-monitor
docker compose up --watch
```

با `--watch` تا وقتی همین دستور باز است، هر تغییری در کد یا `config.json` خودکار build و اجرای دوباره می‌شود — نیازی به دستور دیگری نیست (نیازمند Docker Compose ≥ ۲.۲.۲). واچر باید در یک ترمینال باز (یا tmux/screen) بماند؛ اگر بسته شود ربات کارش را ادامه می‌دهد و فقط دوباره `docker compose watch` بزنید. بدون واچر هم همان `docker compose up -d --build` همیشه کار می‌کند.

**پنل 1Panel:** Container → Compose → CreateCompose → **From Path** (نه چسباندن محتوا) → پوشهٔ ریپو. (compose عمداً `image:` ندارد؛ با `image:` پنل دنبال pull از Docker Hub می‌رود و خطا می‌گیرد.) در 1Panel واچر فعال نمی‌شود (پنل compose را بدون watch بالا می‌آورد)؛ برای واچر، `docker compose watch` را جدا در یک ترمینال باز اجرا کنید.

**۳) بدون Docker —** `python3 divar_gold_monitor.py` برای اجرای دائمی.

> سرور داخل ایران و ntfy.sh در دسترس نیست؟ `ntfy.relay_enabled` را `true` کنید تا اعلان‌ها از رلهٔ گوگل‌ترنسلیت ارسال شوند.

## تنظیمات — config.json

| کلید | توضیح |
|---|---|
| `ntfy.server` / `ntfy.topic` | سرور و موضوع اعلان‌ها |
| `ntfy.relay_enabled` | ارسال از رلهٔ گوگل‌ترنسلیت وقتی ntfy.sh فیلتر است |
| `scan.interval_seconds` | فاصلهٔ دوره‌ها؛ کمتر از ۶۰ توصیه نمی‌شود (حداقل ۳۰) |
| `scan.city_ids` | لیست شهرها — **خالی = کل ایران**؛ مثال: `["5"]` تبریز، `["891"]` آذربایجان شرقی |
| `scan.price_min_toman` / `scan.price_max_toman` | بازهٔ قیمت (تومان) |
| `scan.max_ad_age_minutes` | آگهی قدیمی‌تر فقط ثبت می‌شود، اعلان نمی‌گیرد |
| `scan.max_pages_per_job` | عمق صفحه‌بندی هر جستجو، ۱ تا ۱۰ (هر صفحه ~۲۵ آگهی) |
| `filters.exclude_keywords` | در عنوان باشد → بدون اعلان (لوازم جانبی، کالای مجازی، «می‌خرم»ها و...) |
| `filters.high_value_keywords` | در عنوان باشد → اولویت اضطراری ۵ + ⭐ |
| `filters.broken_keywords` | در عنوان باشد (خراب، معیوب، نیاز به تعمیر) → نشان 🔧 + اولویت ۵ — دستگاه خراب معمولاً ارزان‌تر است |
| `jobs` | هر عضو: `{"name", "category", "query"}` — `category` الزامی؛ `query: null` = کل دسته. جستجو همیشه **کل ایران** است |
| `notifications.heartbeat_hours` | هر چند ساعت پیام «ربات فعاله»؛ `0` = خاموش |

دسته‌های مفید برای `jobs`: `electronic-devices`، `parts-accessories`، `tools-materials-equipment`، `appliance`.

مقادیر ثابت داخل کد (عمداً تنظیم‌پذیر نیستند): فاصلهٔ تصادفی بین درخواست‌ها ۲ تا ۴.۵ ثانیه، اولویت اعلان ۴ (عادی) و ۵ (پرارزش)، عمر حافظهٔ آگهی‌ها ۲۱ روز، مسیر حافظه و لاگ `data/`.

## چطور کار می‌کند

- هر دوره همهٔ `jobs` به API دیوار زده می‌شود و برای هر آگهی (اولین رد = خروج): **قیمت در بازه ← سن ≤ سقف ← کلیدواژهٔ حذفی در عنوان نباشد ← قبلاً دیده نشده ← اعلان** (قیمت + شهر + لینک) و ثبت در حافظه.
- **دور اول** (بعد از پاک شدن حافظه) فقط حافظه را پر می‌کند و اعلان نمی‌دهد تا بمباران نشوید.
- اگر ارسال اعلان شکست بخورد، آگهی ثبت نمی‌شود و دورهٔ بعد دوباره تلاش می‌کند.
- ۴۰۳/۴۲۹: فاصلهٔ دوره‌ها تا ۸ برابر زیاد می‌شود و بعد از موفقیت‌های پیاپی برمی‌گردد.
- تطبیق کلیدواژه‌ها روی متن **بدون فاصله** است، پس «کا‌ور» (با نیم‌فاصله) و «سیم کارت» با هر فاصله‌گذاری‌ای گرفته می‌شوند؛ کلیدواژه‌های ≤ ۳ نویسه (مثل «رم») فقط به‌صورت کلمهٔ کامل.
- عنوان دارای کلیدواژهٔ خرابی (`broken_keywords`: خراب، معیوب، تعمیر) → اعلان با نشان 🔧 و اولویت اضطراری می‌رسد.
- **پاک کردن حافظه / شروع از نو:** فایل `data/seen_ads.json` را حذف و ری‌استارت کنید (دور بعدی دوباره دور اول است).

## نکات فنی API دیوار (غیررسمی)

- `POST https://api.divar.ir/v8/postlist/w/search` — API غیررسمی وب‌سایت دیوار است و ممکن است هر زمان بدون اطلاع تغییر کند (قدیمی‌ترین نقطهٔ شکست پروژه).
- **`city_ids` خالی = کل ایران** — با آزمون واقعی تأیید شده (نتایج از تهران، مشهد، اهواز، شیراز، ارومیه، قشم و... برمی‌گردد)؛ در `scan.city_ids` قابل تنظیم است.
- فیلتر `price` و `sort` فقط وقتی اعمال می‌شوند که `category` در درخواست باشد — به همین دلیل همهٔ `jobs` دسته دارند.
- زمان دقیق انتشار: `action_log.server_side_info.info.sort_date` (ISO-8601 UTC)؛ پشتیبان: زمان نسبی `bottom_description_text`.
- صفحه‌بندی: `pagination.has_next_page` + `pagination.data.last_post_date`.
- هدرهای درخواست باید شبیه مرورگر باشند (ثابت `HTTP_HEADERS` در کد).

## عیب‌یابی

| نشانه | راه‌حل |
|---|---|
| هیچ اعلانی نمی‌آید | معمولاً دور اول baseline است یا آگهی‌ها قدیمی/دیده‌شده‌اند؛ لاگ `data/divar_monitor.log` را ببینید |
| اعلان‌ها نمی‌رسند (خطای ntfy در لاگ) | `ntfy.relay_enabled: true` کنید |
| 403/429 مکرر در لاگ | `interval_seconds` را بیشتر کنید؛ برنامه خودش هم خودکار کند می‌شود |
| آگهی مزاحم می‌آید | عنوانش را به `filters.exclude_keywords` اضافه و ذخیره کنید (با واچر روشن، خودکار اعمال می‌شود) |
| ویبرهٔ اعلان‌ها آزاردهنده است | از سمت config.json/API ممکن نیست — ntfy برای هر پیام فقط «اولویت» دارد (۴/۵ ویبرهٔ طولانی، ۳ کوتاه، ۱/۲ بی‌صدا). در اندروید: تنظیمات → اپ ntfy → Notifications (یا در خود اپ: Settings → Channel settings) → برای کانال‌های اولویت، Vibration را خاموش کنید؛ صدای زنگ باقی می‌ماند |
| کانتینر exit می‌کند | `docker compose logs` — معمولاً کلید غایب/نامعتبر در config.json (پیام خطا کلید را می‌گوید) |
| بعد از CreateCompose تنظیمات خوانده نمی‌شود | compose را با **From Path** بسازید، نه با چسباندن محتوا |
| بعد از تغییر کد، رفتار عوض نشد | ایمیج قدیمی است؛ `docker compose up -d --build` |

## توسعه

چک‌لیست بعد از هر تغییر: `python3 -m py_compile divar_gold_monitor.py` و یک دور اجرا و بررسی لاگ.

قواعد: تک‌فایل و فقط کتابخانهٔ استاندارد؛ زمان‌بندی فقط با `sched`؛ پیام‌های برنامه فارسی؛ **بدون آرگومان خط فرمان و بدون پیش‌فرض داخلی — همهٔ تنظیمات در config.json**؛ هر تغییر کد/رفتار/تنظیمات باید هم‌زمان همین README و config.json را به‌روز کند.
