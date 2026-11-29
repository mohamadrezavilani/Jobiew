# جابیو — چک‌لیست پذیرش و انتشار طراحی v2.1 (v238)

## مرز مسئولیت

کد GitHub با استقرار VPS یا تأیید محصول یکسان نیست. فعال‌سازی طراحی عمومی فقط با تأیید مالک، backup قابل بازیابی، تست واقعی staging و ارزیابی ظرفیت production انجام شود. انتشار امتیاز یا رأی واقعی با تغییر فلگ طراحی مجاز نمی‌شود.

## وضعیت و گیت‌ها

| مورد | راه بررسی | معیار گذر |
|---|---|---|
| نسخه و تغییرات محلی | git status و git rev-parse HEAD | checkout پاک، commit تأییدشده |
| بکاپ | pg_dump -Fc و pg_restore --list، آزمون restore روی DB جدا | قابل بازیابی، بدون بازنویسی production |
| staging | check_isolated_staging_v228 --assert-ready | PostgreSQL و هاست مستقل، فقط staff |
| ایندکس staging | check_isolated_staging_v228 --assert-index-ready | نسل کامل و triggerها فعال |
| حقوق منبع | audit_release_readiness_v220 --live-sample 5 | نمونهٔ زندهٔ قابل بررسی؛ مجوز جامع نیست |
| چهار صفحه | Chromium و بررسی دستی در staging | desktop/mobile، بدون داده، محدود، کافی، فیلتر و نقشه |
| پیکربندی production | check_public_design_v238 --assert-ready | گزارش فقط‌خواندنی، schema حاضر، staging و رأی خاموش |
| ظرفیت production | check_public_design_v238 --scenario ... | هر سناریو کامل، در بودجهٔ مصوب |
| احراز هویت و رأی | پذیرش رسمی provider مستقل | فعلاً غیرفعال؛ بدون رأی آزمایشی در DB زنده |
| تاریخچه | حق نمایش مستقل هر snapshot | عمومی فعلاً غیرفعال |

## فرمان‌ها روی سرویس فعلی (فقط پس از هماهنگی)

نمونهٔ اجرای preflight، نه دستور خودکار انتشار:

```bash
sudo systemd-run --unit="jobiew-v238-preflight-$(date +%s)" --wait --pipe --collect \
  --uid=jobiew --property=EnvironmentFile=/etc/jobiew/jobiew.env \
  --working-directory=/opt/jobiew/backend \
  /opt/jobiew/.venv/bin/python manage.py check_public_design_v238 --assert-ready
```

برای آزمون ظرفیت، ابتدا بودجهٔ زمان و تعداد SQL را براساس منابع VPS تعیین کنید. هر بار فقط یک سناریو و یک نوع تجربه را با افزودن گزینه‌های `--kind work --scenario directory --max-ms 1500 --max-queries 100` اجرا کنید. اعداد ۱۵۰۰ و ۱۰۰ صرفاً مثال‌اند، نه آستانهٔ تأییدشده برای سرور. سپس work/interview و scenarioهای score_sort، count_sort، min_eight و coverage_none را جداگانه در زمان کم‌بار ارزیابی کنید. در صورت SAFETY_GUARD_STOPPED، timeout یا عبور از بودجه، انتشار متوقف شود؛ سقف‌ها را صرفاً برای گذر از تست بالا نبرید. اندازه‌گیری یک درخواست جای آزمون بار هم‌زمان را نمی‌گیرد.

## ترتیب انتشار و بازگشت

۱. نسخه و backup را بررسی کنید. با checkout پاک، فقط pull --ff-only. با محیط درست manage.py check، migrate --plan، سپس migrate --noinput و collectstatic --noinput طبق گیت‌های قبلی. هیچ reset --hard یا حذف دیتابیس.
۲. تمام فلگ‌های رأی، ایندکس staging و پیش‌نمایش staging روی production خاموش باشند. preflight را با فلگ طراحی جدید خاموش اجرا کنید. پیکربندی host واقعی و CSRF origin را بدون چاپ secret بررسی کنید.
۳. بعد از پذیرش دستی staging، ظرفیت، حقوق و تأیید مالک، فقط فلگ JOBIEW_PUBLIC_DESIGN_V236_ENABLED و در صورت نیاز JOBIEW_HOMEPAGE_PUBLIC_ENABLED را در فایل محافظت‌شدهٔ محیط تنظیم کنید. تغییر سایر فلگ‌های انتشار در این مرحله لازم نیست.
۴. restart jobiew-web، کنترل is-active، لاگ بدون secret، مرورگر ناشناس روی HTTPS، بررسی مسیرهای /، /companies/، /compare/، /evaluation-guide/ و /how-it-works/ و یک پروفایل واقعی مجاز. بررسی نبود لینک داخلی، history خصوصی، دادهٔ مصنوعی و هرگونه ثبت رأی.
۵. در صورت خطا، فلگ طراحی جدید را خاموش و سرویس را restart کنید؛ به‌صورت پیش‌فرض نمای قبلی بازمی‌گردد. rollback داده یا migration صرفاً با برنامهٔ مستقل و بکاپ معتبر.

**هیچ‌یک از این فرمان‌های VPS در این PR اجرا نشده است.** اگر دسترسی SSH، staging یا مشخصات رسمی provider وجود ندارد، آن مرحله را «مسدود» ثبت کنید، نه «تکمیل».
