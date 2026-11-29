# جابیو — ممیزی فقط‌خواندنی پیش از استقرار و انتشار (v220)
**وضعیت:** زیرساخت تشخیصی؛ نه مجوز انتشار و نه جایگزین تست staging.

## هدف
با یک فرمان مشخص شود نسخهٔ نصب‌شدهٔ Django آیا مهاجرت‌های افزایشی نسخهٔ جدید را دریافت کرده، چه تعداد تجربهٔ کاری/مصاحبه و تحلیل خصوصی در دیتابیس وجود دارد، آخرین تصمیم انتشار شرکت‌ها چه توزیعی دارد و طبقه‌بندی انسانیِ حوزه‌های شغلی واقعاً چه پوششی ایجاد کرده است.

این ابزار هیچ متن تجربه، نام شرکت، نام کاربر، شناسهٔ هویت، متن شاهد، کلید محرمانه یا شمارهٔ تماس چاپ نمی‌کند. هیچ رأی، امتیاز، snapshot، مجوز منبع یا تصمیم انتشار تولید/تغییر نمی‌دهد. از مدل‌های AI یا اینترنت استفاده نمی‌کند.

## استفاده روی سرور
قبل از اجرای فرمان، checkout و بکاپ را با راهنمای قبلی بررسی کنید؛ به‌ویژه وقتی migrate هنوز انجام نشده است. از اجرای دستی `manage.py` بدون EnvironmentFile خودداری کنید.

فرمان فقط برای گزارشِ ایمن:
```bash
sudo systemd-run --unit="jobiew-readiness-v220-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew \
  --property=EnvironmentFile=/etc/jobiew/jobiew.env \
  --working-directory=/opt/jobiew/backend \
  /opt/jobiew/.venv/bin/python manage.py audit_release_readiness_v220
```

در پایان خروجی JSON دارای `mode=READ_ONLY` و نشانهٔ `READ_ONLY_AUDIT_NO_PUBLICATION_OR_VOTE_WRITES` است.

پس از اعمال قانونی migrations و تستِ کد، کنترل سخت‌گیرانه‌تر:
```bash
sudo systemd-run --unit="jobiew-readiness-verified-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew \
  --property=EnvironmentFile=/etc/jobiew/jobiew.env \
  --working-directory=/opt/jobiew/backend \
  /opt/jobiew/.venv/bin/python manage.py audit_release_readiness_v220 \
  --assert-production-db --assert-migrations --live-sample 3
```
کنترل دوم تنها در محیط `DEBUG=0` با PostgreSQL به نام `jobiew` اجرا می‌شود. در صورت نبود migrationها یا خطای guard با exit غیرصفر متوقف می‌شود؛ هیچ کلیدی تغییر نمی‌کند. `--live-sample` به‌صورت پیش‌فرض **صفر** است. مقدار آن حداکثر ۱۰ است؛ فقط همان تعداد شرکت دارای *آخرین تصمیم انتشار published* را با کنترل زندهٔ مجوزها بررسی می‌کند. نتیجهٔ نمونه را **به کل شرکت‌ها تعمیم ندهید**.

## تفسیر شاخص‌های گزارش
- `schema`: نصب بودن سه migration `experiences.0003`، `criteria_v2.0007` و `voting.0002`. اگر کامل نباشد، فرمان عمداً از خواندن جداول دادهٔ جدید صرف‌نظر می‌کند.
- `experience_counts`: تعداد متن‌های کاری و مصاحبه بدون ادعای حق انتشار یا استقلال نویسندگان.
- `private_checkpoint_analysis_count`: تعداد تحلیل‌های خصوصی با engine مشخص؛ **نه** تعداد شرکت‌های قابل انتشار و نه کلِ تجربه‌های امتیازدار.
- `scored_axes_total_all_engines`: همهٔ محورهای عددی در همهٔ engineها؛ **نه** تعداد محورهای عمومی.
- `job_family_coverage`: تعداد متن‌های کاری دارای آخرین انتساب انسانی معتبر برای هر یک از شش گروه، به‌علاوهٔ `unknown`، `stale` و `never_reviewed`. تغییر عنوان شغلی یا هش منبع تأیید قبلی را بی‌اعتبار می‌کند؛ هیچ عنوانی از روی کلیدواژه حدس زده نمی‌شود.
- `listable_metadata_by_family`: تجربه‌هایی که صرفاً موانع حداقلیِ نمایش metadata را ندارند. این عدد تأیید حق استفاده از متن، ارزیابی AI، یا امتیاز قابل انتشار نیست.
- `latest_release_event_summary`: فقط تصمیم اخیر `published` / `held` / بدون تصمیم را می‌شمرد، نه اعتبار زندهٔ شواهد.
- `sample_of_live_publication_proofs`: بررسی محدود فقط‌خواندنی از همان تصمیم‌های `published`. پرچم `exhaustive=false` در همهٔ گزارش‌ها به عمد ثبت می‌شود.
- `real_identity_provider_integration_present=false`: تابع HMAC، در نبود adapter رسمی و امضا‌شده، احراز هویت واقعی محسوب نمی‌شود. `public_six_vote_endpoint_enabled=false` نشان می‌دهد رأی‌دهی هنوز عمومی نیست.

## مرز ایمنی
۱. برای افزایش شمارش، هیچ نسخهٔ آزمایشیِ `verified`، مدرک حقوق منبع یا حوزهٔ شغلی را جعل نکنید.  
۲. `JOBIEW_GPT6_APPROVED_PUBLICATION_ENABLED`، `JOBIEW_DUAL6_PUBLICATION_ENABLED` و سایر کلیدهای فعال را برای عبور از آزمون تغییر ندهید.  
۳. روی VPS اصلی ۱ vCPU / ۱GB مقدار `--live-sample` را ابتدا کوچک نگه دارید.  
۴. نتیجهٔ `AUDIT_COMPLETE_NOT_PUBLIC_LAUNCH_APPROVAL` صرفاً موفقیت ممیزی است و آمادگی عمومی یا تکمیل کل محصول را اعلام نمی‌کند.  
۵. هیچ تغییری از داخل GitHub به‌تنهایی به معنی اعمال migrations روی PostgreSQL سرور نیست.
