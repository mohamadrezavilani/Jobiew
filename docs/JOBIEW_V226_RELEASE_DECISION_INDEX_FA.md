# جابیو — ایندکس افزایشی آخرین تصمیم انتشار (v226)

**وضعیت:** تغییر ساختاری کوچک و بدون دستکاری متن تجربه‌ها، امتیازها، تحلیل‌های خصوصی یا رأی‌ها. مستقرشدن GitHub در VPS به صورت خودکار اتفاق نمی‌افتد.

## علت
در فیلترهای شش‌محوری و پروفایل‌ها، تصمیم نهایی یک شرکت از **آخرین** رکورد `CriteriaCompanyReleaseEvent` محاسبه می‌شود. یک تصمیم جدید `held` باید امتیازهای منتشرشدهٔ قبلی را فوراً از نمایش خارج کند. بنابراین ایندکس فقط برای تصمیم `published` ممنوع است؛ چنین فیلتری یک انتشار قدیمی را بعد از توقف به‌اشتباه بازیابی می‌کند.

ایندکس جدید:
`wi_release_company_latest` روی `(company_id, created_at DESC, id DESC)`.

این کلیدها همان ترتیب خواندن زندهٔ کد هستند. ایندکس فقط سرعت انتخاب آخرین تصمیم را بهبود می‌دهد؛ حقوق انتشار و صحت شواهد همچنان در خواندن زنده اعتبارسنجی می‌شوند. هیچ کش امتیاز یا مجوز جدید تولید نمی‌شود.

## مهاجرت
`criteria_v2.0008_release_latest_decision_idx_v226` فقط `AddIndex` دارد، بدون `RunPython`، بارگذاری داده، تغییر score یا حذف رکورد.

پیش از استقرار روی PostgreSQL اصلی جابیو:
۱. نسخهٔ کد و `git status --short` را بررسی کنید. هیچ تغییر محلی را با `reset --hard` حذف نکنید.  
۲. از دیتابیس `jobiew` با `pg_dump -Fc` بکاپ بگیرید و با `pg_restore --list` قابلیت خواندن آن را تأیید کنید.  
۳. از `systemd-run` با کاربر `jobiew` و `EnvironmentFile=/etc/jobiew/jobiew.env` استفاده کنید.  
۴. ابتدا `python manage.py check`، `makemigrations --check --dry-run` و `migrate --plan` را اجرا و بررسی کنید.  
۵. فقط پس از تأیید برنامهٔ migration، `python manage.py migrate --noinput` را در بازهٔ نگهداری اجرا کنید. در PostgreSQL، ساخت ایندکس معمولی ممکن است برای مدت کوتاهی قفل روی جدول release بگیرد؛ روی جدول بزرگ ابتدا زمان/قفل را اندازه بگیرید.  
۶. پس از استقرار، با `showmigrations criteria_v2` اعمال شدن 0008 و با `audit_release_readiness_v220` صحت داده و تصمیم‌های انتشار را بررسی کنید.

### فرمان فقط‌خواندنی بررسی قبل از migrate
```bash
sudo systemd-run --unit="jobiew-v226-index-preflight-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew --property=EnvironmentFile=/etc/jobiew/jobiew.env \
  --working-directory=/opt/jobiew/backend /bin/bash -e -c '
    /opt/jobiew/.venv/bin/python manage.py check
    /opt/jobiew/.venv/bin/python manage.py makemigrations --check --dry-run
    /opt/jobiew/.venv/bin/python manage.py showmigrations criteria_v2
    /opt/jobiew/.venv/bin/python manage.py migrate --plan
  '
```

**هشدار:** تا وقتی pull روی سرور انجام نشده، این migration در مسیر VPS وجود ندارد. موفقیت CI روی دیتابیس آزمایشی معادل اجرای migrations روی `jobiew` نیست. فلگ‌های انتشار و رأی‌دهی عمومی را برای عبور از تست تغییر ندهید.

## معیار پذیرش
- query انتخاب آخرین تصمیم، `held` بعد از `published` را نادیده نگیرد.
- وقتی `created_at` برابر است، `id` بزرگ‌تر برنده باشد.
- `makemigrations --check --dry-run` تغییری نخواهد داشت.
- CI SQLite و PostgreSQL سبز باشند.
- اجرای تغییر ساختاری، هیچ تصمیم منتشرشده، خلاصهٔ امتیاز یا منبع جدیدی نسازد.

این ایندکس به‌تنهایی مشکل مقیاس کامل فیلترهای پرترافیک را حل نمی‌کند. برای آن در آینده به projection به‌روز و قابل ابطال با کنترل حقوق زنده نیاز است.
