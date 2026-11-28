# ربات شکار طلادار دیوار — تصویر Docker
# فقط کتابخانهٔ استاندارد پایتون؛ هیچ pip install لازم نیست.
FROM python:3.12-slim

# tzdata برای TZ=Asia/Tehran (ساعتِ لاگ‌ها و زمان‌های نسبی)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Tehran

# اسکریپت + تنظیمات پیش‌فرض
# (در docker-compose فایل config.json هاست به‌صورت read-only روی آن سوار می‌شود)
COPY divar_gold_monitor.py config.json ./

# پوشهٔ وضعیت و لاگ — در compose به ./data هاست وصل است
RUN mkdir -p /app/data
VOLUME ["/app/data"]

# زمان‌بندی دوره‌ها با زمان‌بند داخلی خود پایتون است (ماژول sched)؛
# کانتینر فقط همین یک پروسه را اجرا می‌کند.
CMD ["python3", "divar_gold_monitor.py"]

# سلامت: اگر --status بدون خطا اجرا شود یعنی برنامه و تنظیمات سالم‌اند
HEALTHCHECK --interval=5m --timeout=30s --start-period=1m --retries=2 \
    CMD ["python3", "divar_gold_monitor.py", "--status"]
