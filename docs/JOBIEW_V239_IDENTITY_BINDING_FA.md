# v239 — قرارداد داخلی اتصال و ابطال هویت (هنوز بدون ارائه‌دهنده)

تابع bind_verified_subject تنها پس از دریافت پاسخ واقعاً امضاشده و معتبر از adapter اختصاصی ارائه‌دهنده قابل استفاده است. این PR هیچ callback، ثبت‌نام، OTP، شاهکار یا endpoint رأی ایجاد نمی‌کند و هیچ ارائه‌دهنده‌ای را تأیید نمی‌کند. فلگ JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED پیش‌فرض خاموش است؛ حتی با روشن‌شدن آن، فلگ provider، allowlist و HMAC مستقل لازم‌اند.

- ورودی canonical subject فقط در حافظه تابع برای HMAC استفاده می‌شود؛ دیتابیس فقط digest یکتا، نام provider و زمان تأیید را نگه می‌دارد.
- اتصال جدید و تکرار دقیق اتمیک هستند؛ تغییر هویت حساب، حساب دوم برای همان digest، یا فعال‌سازی مجدد هویت ابطال‌شده رد می‌شود. پنجرهٔ پنج‌دقیقه‌ای برای پذیرش نتیجهٔ تازه، جایگزین nonce و replay protection اختصاصی provider نیست.
- ابطال فقط وضعیت را rejected می‌کند و digest را آزاد نمی‌کند؛ سابقه رأی تغییر نمی‌کند و aggregation فعلی رأی هویت rejected را کنار می‌گذارد. حذف و تغییر دستی از Django admin غیرفعال است.
- تست هم‌زمان واقعی PostgreSQL تضمین constraint یکتا را می‌سنجد. کلید و subjectهای تست کاملاً مصنوعی‌اند.

برای اتصال واقعی، مستندات رسمی و قرارداد پردازش ارائه‌دهنده، ثبت و مصرف nonce، audience/issuer/signature validation، session binding، rate limit، recovery/revocation policy و تست sandbox رسمی لازم است. بدون آنها فلگ‌ها خاموش و public voting غیرفعال می‌مانند. کلید واقعی در Git یا گفتگو ذخیره نشود.
