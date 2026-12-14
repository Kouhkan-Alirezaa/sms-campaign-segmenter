# سامانه سگمنت و آماده‌سازی فایل‌های پیامکی

Prepare non-overlapping SMS audience lists on Windows. The app removes duplicates, filters previously contacted recipients, and assigns overlaps to the higher-priority campaign.

### Example (synthetic contact IDs)

| Input | Contacts |
| --- | --- |
| High-priority campaign | A, B, B, C |
| Low-priority campaign | A, D |
| Previously contacted | C |

**Output:** High priority retains **A, B**; low priority retains **D**. The second B is dropped as a duplicate, A goes to the higher-priority campaign, and C is excluded as previously contacted. See the [synthetic sample files](sample_data/).

نسخه ۱.۰ یک برنامه دسکتاپ فارسی و راست‌به‌چپ برای Windows 10/11 است که بدون Docker، سرور و دسترسی Administrator اجرا می‌شود. خروجی انتشار، یک فایل Self-contained با نام `SmsCampaignSegmenter.exe` است؛ Python و کتابخانه‌ها داخل آن بسته‌بندی می‌شوند.

## قابلیت‌های پیاده‌سازی‌شده

- برنامه روزانه، چند کمپین و چند فایل برای هر کمپین
- ورودی CSV و XLSX، انتخاب Sheet و ستون موبایل و پیشنهاد خودکار ستون محتمل
- نرمال‌سازی ارقام فارسی/عربی و پیشوندهای `+98`، `0098`، `98` و شماره ۱۰ رقمی
- خروجی استاندارد یازده‌رقمی `09...`
- حذف رکورد نامعتبر، تکرار داخلی، ارسال قبلی و هم‌پوشانی بین کمپین‌ها
- تخصیص شماره مشترک به کمپین دارای اولویت بالاتر
- پردازش کامل و افزایشی با lineage و رزرو خروجی مبنا
- پردازش دیسک‌محور برای فایل‌های چندصدهزارردیفی و مصرف کنترل‌شده RAM
- تقسیم خروجی به چانک، CSV با UTF-8 BOM، هش SHA-256 و Manifest
- فایل حذف‌شده‌ها برای هر کمپین با `reason_code`
- کنترل کیفیت خودکار قبل از انتشار خروجی
- Snapshot تغییرناپذیر، Retry از همان Snapshot و توقف در Checkpoint امن
- تفکیک دانلود از ثبت ارسال؛ ثبت ارسال به‌صورت خودکار در سابقه همان روز لحاظ می‌شود
- SQLite داخلی، Revision Conflict، Audit Log، RBAC و Mask شماره در رابط و Log
- نسخه پشتیبان از دیتابیس، ورودی‌ها و خروجی‌ها

## ساختار پروژه

```text
src/sms_segmenter/
  app.py               راه‌اندازی برنامه و دیتابیس
  database.py          Schema کامل SQLite
  repository.py        قواعد دامنه، Revision و Audit
  file_io.py           خواندن Streaming فایل‌های CSV/XLSX
  normalization.py     نرمال‌سازی شماره موبایل
  processing.py        موتور Dedup/Previous/Overlap/Chunk/QC
  security.py          PBKDF2 و کنترل مجوز
  services.py          Backup و پاک‌سازی فایل موقت
  ui/                   رابط WPF-like با PySide6 و RTL
tests/                  تست‌های واحد و یکپارچه
docs/                   راهنمای کاربر، استقرار، معماری و امنیت
```

## اجرای سورس برای توسعه

نیازمندی: Python 3.12 x64. نصب در حساب کاربر کافی است و Administrator لازم نیست.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
python main.py
```

در اجرای اول، برنامه از شما می‌خواهد مدیر اولیه را بسازید. داده‌ها به‌صورت پیش‌فرض در مسیر زیر قرار می‌گیرند:

```text
%LOCALAPPDATA%\SetarehAvval\SmsCampaignSegmenter
```

برای تغییر مسیر داده، متغیر محیطی `SMS_SEGMENTER_DATA_DIR` را پیش از اجرا تنظیم کنید. از قرار دادن دیتابیس SQLite روی Share شبکه‌ای خودداری کنید.

## ساخت EXE ویندوز

روی Windows، یکی از فایل‌های زیر را اجرا کنید:

```text
build_exe.bat
build_exe.ps1
```

فرایند ساخت ابتدا تمام تست‌ها را اجرا می‌کند و فقط در صورت موفقیت فایل‌های زیر را می‌سازد:

```text
dist\SmsCampaignSegmenter.exe
release\SmsCampaignSegmenter-win-x64-v1.0.0.zip
release\SmsCampaignSegmenter-win-x64-v1.0.0.sha256.txt
```

اگر روی لپ‌تاپ سازمانی امکان نصب ابزار ساخت ندارید، Workflow آماده `.github/workflows/build-windows.yml` را روی GitHub اجرا و Artifact ویندوزی را دریافت کنید؛ سپس فقط ZIP را روی سیستم مقصد Extract و EXE را اجرا کنید.

## تست

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -v
```

۱۱ تست خودکار نرمال‌سازی، CSV/XLSX، پردازش کامل، پردازش افزایشی، سابقه ارسال، Retry، Cancel، Revision Conflict و استقلال دانلود از ثبت ارسال را پوشش می‌دهند.

## نکات استقرار سازمانی

- نسخه عمومی PyInstaller امضای دیجیتال ندارد. برای توزیع رسمی، EXE با Code-signing Certificate سازمان امضا شود.
- رمزنگاری حالت سکون باید توسط BitLocker/EFS و مجوز NTFS مسیر داده اعمال شود.
- هر نصب، دیتابیس مستقل دارد. برای کار هم‌زمان چند سیستم روی یک دیتابیس مشترک، نسخه Client/Server و سرویس مرکزی لازم است؛ SQLite روی Share شبکه راهکار قابل اتکا نیست.
- دستورالعمل کامل در [راهنمای استقرار](docs/DEPLOYMENT_FA.md) و [راهنمای کاربر](docs/USER_GUIDE_FA.md) آمده است.

