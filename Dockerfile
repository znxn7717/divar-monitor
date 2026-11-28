# ربات شکار طلادار دیوار — فقط پایتون کتابخانهٔ استاندارد؛ بدون pip
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 TZ=Asia/Tehran
WORKDIR /app
COPY divar_gold_monitor.py config.json ./
RUN mkdir -p /app/data
VOLUME /app/data
CMD ["python3", "divar_gold_monitor.py"]
