# ثبت محدود و واقعی نقاط تاریخی AI در جابیو — نسخهٔ v221

**هدف:** ایجاد snapshot فقط از وضعیت **همین لحظه**ٔ امتیازهای ۶+۶ که قبلاً مستقل از این فرمان اجازهٔ انتشار گرفته‌اند. این فرمان امتیاز جدید تولید نمی‌کند، هیچ محتوای قدیمی را به گذشته نسبت نمی‌دهد و هیچ نمودار یا API تاریخچهٔ عمومی فعال نمی‌کند.

## رفتار و مرزهای امنیتی
- پیش‌فرض مطلق `DRY_RUN_READ_ONLY`؛ هیچ ثبت، ویرایش یا انتشار انجام نمی‌شود.
- فقط شرکت‌هایی نامزد هستند که **آخرین رویداد انتشارشان** `published` باشد؛ تصمیم `held` جدید شرکت را همان ابتدا حذف می‌کند.
- انتخاب اولیه مجوز انتشار نیست: برای تک‌تک نوع‌ها و شرکت‌ها، همان سرویس `capture_current_ai_snapshot` قبل از هر ثبت، وضعیت زندهٔ حقوق و مالکیت منبع، شواهد، هش‌ها و تصمیم انتشار را دوباره بررسی می‌کند. اگر شرایط برقرار نباشد، هیچ نقطه‌ای ثبت نمی‌شود.
- یک اجرا حداکثر **۱۰ شرکت** را کنترل می‌کند، به‌طور پیش‌فرض ۳ شرکت. برای سرور ۱GB خروجی را ابتدا با limit=1 بررسی کنید. هر نوع کار و مصاحبه مستقل است.
- `--after-id` و `next_after_id` برای ادامهٔ نوبت استفاده می‌شوند؛ نتیجهٔ امتیازهای سابق دوباره با همان fingerprint ثبت نمی‌شود. اگر فرمان به خطا خورد، نوبت فعلی را دوباره اجرا کنید: ثبت تک‌شرکت در تراکنش انجام شده و capture تکراری، idempotent است.
- `--apply` فقط با `--acknowledge-real-capture` و فلگ موقت `JOBIEW_PUBLIC_SNAPSHOT_BATCH_CAPTURE_ENABLED=1` مجاز است. برای dry-run این فلگ لازم نیست.
- خروجی فقط شمارش وضعیت‌ها و cursor را گزارش می‌دهد؛ نام شرکت، متن تجربه، جزئیات شاهد، هویت رأی‌دهندگان و کلید API چاپ نمی‌شوند.
- **هیچ گاه** برای دور زدن نتیجهٔ `ineligible_or_unpublished` پرچم‌های انتشار، حقوق منبع یا امتیازهای خصوصی را تغییر ندهید.

## اجرای آزمایشی بعد از deploy، backup و migrations
روی سرور با EnvironmentFile واقعی:

```bash
sudo systemd-run --unit="jobiew-snapshot-batch-dry-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew --property=EnvironmentFile=/etc/jobiew/jobiew.env \
  --working-directory=/opt/jobiew/backend \
  /opt/jobiew/.venv/bin/python manage.py capture_public_snapshot_batch_v221 \
  --kind both --limit 1
```

اگر خروجی `has_more_candidates=true` بود، مقدار `next_after_id` را به `--after-id` در دستور بعدی بدهید و نوبت‌های کوچک را ادامه دهید. فقط وضعیت‌هایی با `would_insert` واقعاً واجد ثبت snapshot هستند. این عدد به‌معنی آماده‌بودن API تاریخچه نیست.

## ثبت واقعی — فقط پس از بازبینی dry-run و وضعیت publication
```bash
sudo systemd-run --unit="jobiew-snapshot-batch-apply-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew --property=EnvironmentFile=/etc/jobiew/jobiew.env \
  --property=Environment=JOBIEW_PUBLIC_SNAPSHOT_BATCH_CAPTURE_ENABLED=1 \
  --working-directory=/opt/jobiew/backend \
  /opt/jobiew/.venv/bin/python manage.py capture_public_snapshot_batch_v221 \
  --kind both --limit 1 --apply --acknowledge-real-capture
```

این کار فقط در صورت وجود دادهٔ **از قبل منتشرشدهٔ معتبر**، نقطهٔ جدید در جدول خصوصی `CriteriaPublicScoreSnapshot` ذخیره می‌کند. در حالت بدون داده یا `held`، تعداد درج صفر است. نیازی به کلید دائمی جدید در env نیست و نباید زمان‌های قدیمی از checkpoint ساخته شوند.

**هشدار:** پیش از این گام باید با `audit_release_readiness_v220 --assert-production-db --assert-migrations` وضعیت مهاجرت‌ها، محیط و مجوزها را کنترل کنید. GitHub روی سرور برنامه و migrationها را اجرا نکرده است.

## هنوز برای تاریخچهٔ عمومی مانع وجود دارد
هر نقطهٔ ذخیره‌شده به نسخهٔ release روز capture متصل است. برای رسم timeline عمومی باید حقوق تک‌تک تجربه‌های منبع و احراز اعتبار تاریخی هر نقطه در زمان نمایش کنترل شود، نه فقط آخرین امتیاز شرکت. تا تکمیل این قرارداد، API/نمودار تاریخچهٔ عمومی **غیرفعال** باقی می‌ماند. هیچ داده‌ای صرفاً به دلیل داشتن snapshot به مردم نمایش داده نمی‌شود.
