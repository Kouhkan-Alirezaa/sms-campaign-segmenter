# معماری نسخه دسکتاپ

## تصمیم معماری

نسخه جاری Local-first است. لایه API و Queue توزیع‌شده سند مرجع با Application Service و Worker محلی جایگزین شده‌اند تا برنامه بدون Docker، سرور، Port، TLS و دسترسی Administrator به یک EXE تبدیل شود. قواعد دامنه، Snapshot، Idempotency عملیاتی، Revision، Audit و موتور پردازش مستقل از UI نگه داشته شده‌اند و قابل انتقال به سرویس مرکزی هستند.

## لایه‌ها

- `ui`: صفحات RTL، Dialogها، Worker Thread و کنترل دسترسی نمایشی
- `repository`: Commandهای دامنه و انتقال وضعیت؛ UI مجاز به Patch مستقیم Status نیست
- `processing`: Run دیسک‌محور، Snapshot، Retry، Cancel، Chunk و QC
- `file_io`: تشخیص فرمت واقعی و Streaming CSV/XLSX
- `database`: SQLite Schema و قیود یکتایی
- `security`: PBKDF2-HMAC-SHA256 با ۶۰۰هزار iteration و RBAC
- `services`: Backup و Retention فایل موقت

## مسیر داده

1. فایل ورودی پس از تشخیص نوع واقعی و SHA-256 در Storage کپی می‌شود.
2. Snapshot شناسه فایل، هش، Sheet، ستون، ترتیب کمپین و تنظیمات را ثبت می‌کند.
3. Work DB موقت روی دیسک، مجموعه‌های `previous_sent`، `reserved` و `candidates` را نگه می‌دارد.
4. کمپین‌ها به‌ترتیب اولویت خوانده می‌شوند؛ `PRIMARY KEY`های SQLite یکتایی را تضمین می‌کنند.
5. خروجی ابتدا در Staging ساخته و پس از QC به مسیر نسخه نهایی Move می‌شود.
6. Run ناموفق یا متوقف‌شده هیچ OutputVersion معتبر تولید نمی‌کند.

## کنترل کیفیت

- عدم تکرار بین تمام فایل‌های خروجی
- نبود ارسال قبلی در خروجی
- رعایت سقف چانک
- Header و Encoding استاندارد
- تطبیق تعداد واقعی هر فایل با متادیتا
- تطبیق جمع چانک‌ها با `CampaignResult.output_count`

## قیود نسخه دسکتاپ

- هر نصب SQLite مستقل دارد و برای Multi-user هم‌زمان روی شبکه طراحی نشده است.
- External REST API/OpenAPI و TLS در این نسخه اجرا نمی‌شوند چون Surface شبکه‌ای وجود ندارد.
- Malware Scan سازمانی باید در مسیر ورود فایل یا EDR سیستم مقصد اعمال شود؛ برنامه Signature، ساختار XLSX، داده دودویی CSV و Formula Injection را کنترل می‌کند.
- رمزنگاری حالت سکون به BitLocker/EFS و مجوز NTFS واگذار شده است.

