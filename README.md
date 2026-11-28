# ربات شکار طلادار دیوار

پایش آگهی‌های کالای دیجیتال **دیوار در استان آذربایجان شرقی** و اعلان فوریِ اقلام ارزان اما باارزش (قابل استرداد طلا: گوشی، مادربرد، پردازنده، رم، هارد، کارت گرافیک، کنسول، بورد و ماژول صنعتی و...) به موضوع ntfy شما — تا زودتر از بقیهٔ خریدارها خبردار شوید.

تک‌فایل، فقط کتابخانهٔ استاندارد پایتون (۳.۷+)، زمان‌بند داخلی `sched` (بدون cron/systemd)، همهٔ تنظیمات در `config.json`.

> **English (for contributors):** stdlib-only single-file Python bot; polls the unofficial Divar search API for fresh electronics ads in East Azerbaijan province within a price range, filters junk (whitespace-squash keyword matching), deduplicates via a JSON state file, pushes ntfy notifications (priority 5 + ⭐ for high-value items). If ntfy.sh is blocked, publishing relays through the Google Translate proxy (`ntfy-sh.translate.goog`, `_x_tr_sl=en&_x_tr_tl=es`). Rest of this file is Persian.

## راه‌اندازی

**۱)** در اپ ntfy (اندروید/iOS یا ntfy.sh در مرورگر) موضوع `znxn8585` را subscribe کنید.

**۲) سرور —** فقط Dockerfile + docker-compose.yml، بدون هیچ رجیستری ایمیج:

```bash
git clone https://github.com/znxn7717/divar-monitor && cd divar-monitor
docker compose up -d --build
docker compose logs -f
```

**پنل 1Panel:** ریپو را روی سرور بگذارید → **Container → Compose → CreateCompose → From Path** → انتخاب پوشهٔ ریپو → تأیید. دو نکته:

- در compose عمداً `image:` نیست؛ با `image:` پنل به‌جای build دنبال کشیدن ایمیج از Docker Hub می‌رود و خطای «pull access denied» می‌گیرد.
- CreateCompose همیشه با **From Path** (نه چسباندن محتوا)، وگرنه `./config.json` و `./data` پیدا نمی‌شوند.

**۳) بدون Docker —** `python3 divar_gold_monitor.py --test-notify` (باید «موفق ✓» بدهد) و بعد `python3 divar_gold_monitor.py` برای اجرای دائمی.

> سرور داخل ایران و ntfy.sh در دسترس نیست؟ در config.json مقدار `ntfy.relay_enabled` را `true` کنید (یا فلگ `--relay`) تا اعلان‌ها از رلهٔ گوگل‌ترنسلیت بروند.

## تنظیمات — config.json

اولویت: پیش‌فرض‌های داخلی اسکریپت ← config.json ← آرگومان‌های خط فرمان. کلید حذف‌شده = پیش‌فرض؛ کلید ناشناخته = هشدار (شکار غلط تایپی).

| کلید | پیش‌فرض | توضیح |
|---|---|---|
| `ntfy.server` / `ntfy.topic` | `https://ntfy.sh` / `znxn8585` | سرور و موضوع اعلان‌ها |
| `ntfy.relay_enabled` | `false` | ارسال از رلهٔ گوگل‌ترنسلیت وقتی ntfy.sh فیلتر است |
| `scan.interval_seconds` | `120` | فاصلهٔ دوره‌ها؛ کمتر از ۶۰ توصیه نمی‌شود |
| `scan.city_ids` | `["891"]` | `891` = کل آذربایجان شرقی، تبریز = `5` |
| `scan.price_min_toman` / `price_max_toman` | `100000` / `1000000` | بازهٔ قیمت (تومان) |
| `scan.max_ad_age_minutes` | `60` | آگهی قدیمی‌تر فقط ثبت می‌شود، اعلان نمی‌گیرد |
| `scan.max_pages_per_job` | `3` | عمق صفحه‌بندی هر جستجو (هر صفحه ~۲۵ آگهی) |
| `scan.request_jitter_seconds` | `[2.0, 4.5]` | فاصلهٔ تصادفی بین درخواست‌ها |
| `filters.exclude_keywords` | ۴۸ مورد | در عنوان باشد → بدون اعلان (لوازم جانبی، کالای مجازی، «می‌خرم»ها و...) |
| `filters.high_value_keywords` | ۴۰ مورد | در عنوان باشد → اولویت اضطراری ۵ + ⭐ |
| `jobs` | ۵ جستجو | هر عضو: `{"name", "category", "query"}` — `category` الزامی است؛ `query: null` یعنی کل دسته |
| `notifications.heartbeat_hours` | `6` | هر چند ساعت پیام «ربات فعاله»؛ `0` = خاموش |
| `notifications.priority_normal` / `priority_high_value` | `4` / `5` | اولویت اعلان‌ها |
| `storage.state_file` / `log_file` | `data/seen_ads.json` / `data/divar_monitor.log` | مسیر حافظه و لاگ (نسبی = کنار اسکریپت) |
| `storage.seen_ttl_days` | `21` | عمر رکوردهای حافظه |

دسته‌های مفید برای `jobs`: `electronic-devices`، `parts-accessories`، `tools-materials-equipment`، `appliance`.

گزینه‌های خط فرمان: `--once` · `--test-notify` · `--status` · `--reset` · `--config PATH` · `--interval SEC` · `--topic NAME` · `--no-notify` · `--relay`

## چطور کار می‌کند

- هر دوره همهٔ `jobs` به API دیوار زده می‌شود و برای هر آگهی (اولین رد = خروج): **قیمت در بازه ← سن ≤ سقف ← کلیدواژهٔ حذفی در عنوان نباشد ← قبلاً دیده نشده ← اعلان** (عکس + قیمت + لینک + شهر) و ثبت در حافظه.
- **دور اول** (بعد از هر `--reset` یا پاک شدن حافظه) فقط حافظه را پر می‌کند و اعلان نمی‌دهد تا بمباران نشوید.
- اگر ارسال اعلان شکست بخورد، آگهی ثبت نمی‌شود و دورهٔ بعد دوباره تلاش می‌کند.
- ۴۰۳/۴۲۹: فاصلهٔ دوره‌ها تا ۸ برابر زیاد می‌شود و بعد از موفقیت‌های پیاپی برمی‌گردد.
- تطبیق کلیدواژه‌ها روی متنِ **بدون فاصله** است، پس «کا‌ور» (با نیم‌فاصله) و «سیم کارت» هم گرفته می‌شوند؛ کلیدواژه‌های کوتاه (≤ ۳ نویسه مثل «رم») فقط به‌صورت کلمهٔ کامل می‌خورند تا داخل کلمات دیگر خطا ندهند.

## نکات فنی API دیوار (غیررسمی)

- `POST https://api.divar.ir/v8/postlist/w/search` — API غیررسمی وب‌سایت دیوار است و ممکن است هر زمان تغییر کند (قدیمی‌ترین نقطهٔ شکست پروژه).
- فیلتر `price` و `sort` فقط وقتی اعمال می‌شوند که `category` در درخواست باشد — به همین دلیل همهٔ `jobs` دسته دارند.
- زمان دقیق انتشار: `action_log.server_side_info.info.sort_date` (ISO-8601 UTC)؛ پشتیبانش زمان نسبی (`bottom_description_text`).
- صفحه‌بندی: `pagination.has_next_page` + `pagination.data.last_post_date`.
- هدرهای درخواست باید شبیه مرورگر باشند (ثابت `HTTP_HEADERS` در کد).

## عیب‌یابی

| نشانه | راه‌حل |
|---|---|
| هیچ اعلانی نمی‌آید | معمولاً دور اول baseline است یا آگهی‌ها قدیمی/دیده‌شده‌اند؛ `--status` و انتهای لاگ را ببینید |
| «دسترسی به ntfy برقرار نشد» | `ntfy.relay_enabled: true` یا فلگ `--relay` |
| 403/429 مکرر در لاگ | `interval_seconds` را بیشتر کنید؛ برنامه خودش هم خودکار کند می‌شود |
| اعلان رله دیر می‌رسد | سهمیهٔ مشترک IPهای پروکسی گوگل نزد ntfy؛ چند دقیقه بعد دوباره |
| آگهی مزاحم می‌آید | عنوانش را به `filters.exclude_keywords` اضافه کنید و ری‌استارت کنید |
| کانتینر exit می‌کند | `docker compose logs` — معمولاً config.json نامعتبر یا غایب است |
| بعد از CreateCompose تنظیمات خوانده نمی‌شود | compose را با **From Path** بسازید (پوشهٔ ریپو)، نه با چسباندن محتوا |
| بعد از تغییر کد، رفتار عوض نشد | ایمیج قدیمی است؛ `docker compose up -d --build` یا حذف/ساخت مجدد compose در پنل |

## توسعه

نقشهٔ کد (به ترتیب در `divar_gold_monitor.py`): پیش‌فرض‌ها ← ابزارها (`log`، `parse_price`، `parse_age_minutes`، `keyword_hit`) ← لایهٔ HTTP (`http`) ← جستجو (`search_ads`) ← حافظه (`load_state`/`save_state`) ← اعلان (`send_notification`، `notify_ad`، `send_heartbeat`) ← منطق (`consider_ad`، `run_cycle`، `run_forever`) ← تنظیمات و CLI (`load_config`، `main`).

چک‌لیست بعد از هر تغییر:

```bash
python3 -m py_compile divar_gold_monitor.py
python3 divar_gold_monitor.py --status
python3 divar_gold_monitor.py --once --no-notify
python3 divar_gold_monitor.py --test-notify
```

قواعد: فقط کتابخانهٔ استاندارد و ساختار تک‌فایل حفظ شود؛ زمان‌بندی فقط با `sched`؛ پیام‌های برنامه فارسی؛ **هر تغییر کد/رفتار/تنظیمات باید هم‌زمان همین README و config.json را هم به‌روز کند.**
