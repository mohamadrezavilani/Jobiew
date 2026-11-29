# جابیو — پیش‌نمایش امتیازهای واقعاً منتشرشده در staging جداگانه (v228)

این قابلیت **صرفاً آزمایش نسخهٔ جدید** است. هیچ تغییر خودکاری در سرور، انتشار عمومی، امتیازدهی AI یا رأی‌گیری انجام نمی‌دهد.

## مشکل رفع‌شده
پیش از این، guard پیش‌نمایش خصوصی به‌درستی روی هاست تولیدی `JOBIEW_DUAL6_PUBLICATION_ENABLED=0` می‌خواست. ولی همین شرط، دیدن حتی **امتیازهایی را که قبلاً حقوق و انتشارشان واقعاً تأیید شده** روی staging غیرممکن می‌کرد. پس از این تغییر، یک استثناء **بسیار محدود و پیش‌فرض خاموش** وجود دارد؛ تنها برای staging دارای پایگاه دادهٔ PostgreSQL جدا، هاست HTTPS جدا، کاربر staff و رأی‌دهی عمومی غیرفعال.

## شرط‌های قطعی
۱. `DEBUG=0`، تنها یک `ALLOWED_HOSTS` با نام دقیق staging، و `SESSION_COOKIE_SECURE=1`، `CSRF_COOKIE_SECURE=1`، `SECURE_SSL_REDIRECT=1`.
۲. `JOBIEW_HOMEPAGE_STAGING_HOST` دامنهٔ مجزای staging؛ `JOBIEW_HOMEPAGE_PUBLIC_HOST` دامنهٔ واقعی عمومی (باید متفاوت و خارج از allowlist باشد). راه‌اندازی سایت staging **پشت کنترل دسترسی لایهٔ وب‌سرور** ضروری است؛ hostname مخفی، به‌تنهایی حفاظت امنیتی نیست.
۳. دیتابیس واقعی staging مانند `jobiew_stage` و `JOBIEW_STAGING_DB_NAME` دقیقاً همان نام. **دیتابیس `jobiew` همیشه ممنوع است.** Stage نباید از credential دیتابیس production استفاده کند. توصیه: کل سرور/instance یا حداقل نقش و دیتابیس PostgreSQL جدا با permission فقط منابع staging.
۴. `JOBIEW_HOMEPAGE_PREVIEW_ENABLED=1`، `JOBIEW_HOMEPAGE_STAGING_ENABLED=1` و `JOBIEW_STAGING_RELEASED_AI_PREVIEW_ENABLED=1` به‌صورت صریح؛ `JOBIEW_HOME_V210_PREVIEW_ENABLED=1` و `JOBIEW_COMPANY_V210_PREVIEW_ENABLED=1` برای دیدن دو صفحهٔ جدید.
۵. `JOBIEW_DUAL6_PUBLICATION_ENABLED=1`، `JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED=1` و `JOBIEW_COMPANY_RELEASE_ONLY_ENABLED=1`. این کلیدها **به‌هیچ‌وجه** جای تأیید انسانی، منبع، هویت شرکت و receipt/مهر امتیاز نمی‌نشینند. دادهٔ فاقد همهٔ شواهد لازم همچنان بدون امتیاز است.
۶. `JOBIEW_HOMEPAGE_PUBLIC_ENABLED=0`، `JOBIEW_SIX_VOTING_WRITE_ENABLED=0` و `JOBIEW_IDENTITY_VOTE_PROVIDER_ENABLED=0`. مسیر ثبت رأی واقعی وجود ندارد و نباید باز شود.
۷. مراحل migration تا `criteria_v2.0008`، `experiences.0003` و `voting.0002` اجرا شده باشند.

## خط قرمز استفاده از داده
**کپی دیتابیس production به staging به‌طور پیش‌فرض مجاز نیست.** staging باید ابتدا با دادهٔ مصنوعی و/یا داده‌ای که حق انتقال و دسترسی محدودش اثبات شده ساخته شود؛ شامل تجارب شخصی، اطلاعات هویتی یا secretهای production نباشد. برای هر مورد واقعی، تصمیم انسانی، سطح دسترسی و حق پردازش در محیط staging جداگانه بررسی شود.

## فرمان ممیزی فقط‌خواندنی
پس از ساخت جداگانهٔ staging و اعمال migrationها، با EnvironmentFile *مخصوص staging* (نه production):

```bash
sudo systemd-run --unit="jobiew-staging-v228-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew-staging \
  --property=EnvironmentFile=/etc/jobiew/staging.env \
  --working-directory=/opt/jobiew-staging/backend \
  /opt/jobiew-staging/.venv/bin/python manage.py check_isolated_staging_v228 --assert-ready
```

خروجی JSON فقط نتیجهٔ gateها و migrationها را نشان می‌دهد، بدون چاپ نام دیتابیس، هاست، متن تجربه یا secret. وجود `ready_for_staff_preview=true` به معنی **آمادگی پیکربندی** است، نه اثبات حق انتشار حتی یک تحلیل، سلامت داده یا استقرار واقعی.

سپس در همان staging محدودشده، با حساب staff دارای `companies.view_company`، صفحات `/internal/home-v210-preview/` و `/internal/companies/<id>/profile-v210/` را بررسی کنید؛ تنها امتیازهای حائز شرایط قانونی/کیفی باید دیده شوند. نتیجه را با `audit_release_readiness_v220` و `profile_discovery_v225` (کوئری‌های فقط‌خواندنی و محدود) مقایسه کنید. نسخهٔ پیش‌نمایش رأی هم **بدون دکمهٔ ثبت فعال** می‌ماند.

## جلوگیری از انتشار ناخواسته
- پنل staging را از طریق Nginx/Reverse proxy با HTTPS و احراز هویت شبکه/BasicAuth یا allowlist VPN محافظت کنید؛ مخصوصاً endpointهای public scorecard که مستقل از صفحهٔ پیش‌نمایش هستند.
- هیچ دامنهٔ عمومی تولیدی نباید در `ALLOWED_HOSTS` همین process پذیرفته شود و هیچ Nginx location نباید آن را به فرآیند staging هدایت کند.
- فلگ‌های مخصوص staging را روی `/etc/jobiew/jobiew.env` واقعی ننویسید؛ staging باید فایل secrets و UNIX user جدا داشته باشد.
- اگر ممیزی یا تست واقعی رد شد، نمایش staging را خاموش کنید؛ هرگز با تغییر rights flags یا جعل evidence از آن عبور نکنید.
- استقرار واقعی روی VPS در این PR انجام نشده است. پیش از هر migrate ابتدا backup معتبر و بررسی `migrate --plan` الزامی است.

## کارهایی که این نسخه انجام نمی‌دهد
- ایجاد دیتابیس staging، انتقال داده، نصب DNS/TLS، کلیدهای secrets، تغییر Nginx یا deploy production بدون دسترسی SSH
- فعال‌کردن رأی‌دهی عمومی/شاهکار، پاک‌کردن محدودیت‌های حقوق منبع، انتشار تاریخچهٔ خصوصی
- تضمین ظرفیت برای هزاران شرکت بدون ارزیابی با `profile_discovery_v225` و indexing/سیاست ابطال امن

نکتهٔ عملی: پس از راه‌اندازی staging، تست GitHub Actions روی دادهٔ مصنوعی به‌تنهایی جایگزین تست مرورگر/مجوز با دادهٔ واقعیِ تأییدشده نیست.


## تکمیل ممیزی ایندکس v229 در نسخهٔ v2.1

پیش از `--assert-ready`، migration افزایشی `criteria_v2.0009_discovery_index_epoch_v229` نیز باید روی staging مستقل اجرا شده باشد. پس از ساخت کامل نسل ایندکس مطابق سند v229، در همان محیط staging و با همان کاربر و فایل env جدا، گزینهٔ `--assert-index-ready` را به فرمان `check_isolated_staging_v228` اضافه کنید.

این گزینه علاوه بر ایزوله‌بودن، ثبت migration، وجود و فعال‌بودن تمام triggerهای statement-level ابطال PostgreSQL روی جدول‌های موردانتظار و معتبر بودن نسل فعلی با تنظیمات حاضر را بررسی می‌کند. اگر فلگ خواندن ایندکس خاموش، نسل نامعتبر یا trigger غیرفعال باشد، خروجی nonzero خواهد بود. این بررسی فقط خواندنی است و هیچ trigger یا داده‌ای را ایجاد یا فعال نمی‌کند.

این نتیجه جایگزین آزمون تغییر واقعی حقوق منبع، benchmark، تست شبکه/مرورگر و تأیید حق انتقال داده نیست. ساخت ایندکس باید در staging طبق دستورالعمل v229 صورت گیرد؛ ابتدا با دادهٔ مصنوعی و سپس فقط دادهٔ مجاز. هرگونه انتشار عمومی و رأی واقعی خارج از دامنهٔ این پذیرش است.


## حفاظت تکمیلی همهٔ مسیرهای Django (v235)

با روشن بودن فلگ staging امتیاز واقعی در پیکربندی غیر DEBUG، تمام مسیرهای Django، از جمله API امتیاز، GeoJSON، پروفایل قدیمی و مقایسه، به کاربر staff فعال دارای مجوز companies.view_company محدود می‌شوند. فقط فرم استاندارد ورود ادمین برای ورود اولیه استثنا است؛ این فرم همچنان کنترل CSRF و ورود Django را دارد. تنظیمات دیتابیس یا هاست نامعتبر حتی برای staff با 404 رد می‌شود. پاسخ‌ها no-store و noindex هستند.

در محیط production با فلگ خاموش رفتار قبلی حفظ می‌شود. DEBUG مخصوص تست مصنوعی است و در staging واقعی مطلقاً مجاز نیست. این لایه جایگزین محدودیت دسترسی reverse proxy یا حفاظت فایل‌های static و secretها نیست.
