# راهنمای ساخت و استقرار ویندوز

## سناریوی پیشنهادی برای لپ‌تاپ سازمانی بدون Administrator

فایل EXE را روی یک سیستم Build یا GitHub Actions بسازید و فقط ZIP نهایی را به سیستم‌های مقصد منتقل کنید. سیستم مقصد به Python، Docker، WSL، دیتابیس جدا یا نصب‌کننده نیاز ندارد.

### نصب روی سیستم مقصد

1. فایل `SmsCampaignSegmenter-win-x64-v1.0.0.zip` را دریافت کنید.
2. SHA-256 را با فایل همراه یا مقدار اعلام‌شده تیم زیرساخت تطبیق دهید:

```powershell
Get-FileHash .\SmsCampaignSegmenter.exe -Algorithm SHA256
```

3. ZIP را در یک مسیر قابل‌نوشتن کاربر مانند `Documents\Apps\SmsCampaignSegmenter` باز کنید.
4. `SmsCampaignSegmenter.exe` را اجرا کنید.
5. مدیر اولیه را بسازید و محل داده را کنترل کنید.

هیچ مرحله‌ای به `Run as administrator` نیاز ندارد. اگر AppLocker یا Windows Defender اجرای فایل بدون امضا را مسدود کند، دورزدن کنترل مجاز نیست؛ تیم IT باید EXE را Code-sign یا Allowlist کند.

## ساخت محلی روی Windows

پیش‌نیاز ساخت، Python 3.12 x64 است. نصب `Just for me` کافی است.

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\build_exe.ps1
```

یا:

```cmd
build_exe.bat
```

اسکریپت یک Virtual Environment محلی می‌سازد، وابستگی‌ها را نصب، ۱۱ تست را اجرا و سپس PyInstaller را اجرا می‌کند. Build با خطای تست متوقف می‌شود.

## ساخت بدون نصب ابزار روی لپ‌تاپ مقصد

Workflow فایل `.github/workflows/build-windows.yml` را در یک Repository اجرا کنید:

1. کد را Push کنید.
2. از تب Actions، Workflow «Build Windows EXE» را Run کنید.
3. Artifact با نام `SmsCampaignSegmenter-win-x64` را دانلود کنید.
4. قبل از توزیع، EXE را در Pipeline سازمانی اسکن و امضا کنید.

## امضای دیجیتال پیشنهادی

```powershell
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a .\dist\SmsCampaignSegmenter.exe
signtool verify /pa /v .\dist\SmsCampaignSegmenter.exe
```

Certificate و Timestamp Server باید مطابق سیاست سازمان جایگزین شوند.

## مسیر داده و جابه‌جایی

مسیر پیش‌فرض:

```text
%LOCALAPPDATA%\SetarehAvval\SmsCampaignSegmenter
```

زیرپوشه‌ها:

- `segmenter.sqlite3`: متادیتا، کاربران و Audit
- `files`: نسخه کنترل‌شده ورودی‌ها
- `outputs`: نسخه‌های خروجی و Manifest
- `temp`: Work DB و فایل‌های موقت Run
- `backups`: نسخه‌های پشتیبان
- `logs`: Log فنی بدون شماره کامل

برای مسیر سفارشی:

```powershell
$env:SMS_SEGMENTER_DATA_DIR = "D:\SecureData\SmsSegmenter"
.\SmsCampaignSegmenter.exe
```

SQLite روی SMB/Share شبکه‌ای برای چند کاربر هم‌زمان پشتیبانی نمی‌شود. هر سیستم باید داده مستقل داشته باشد. برای دیتابیس و تاریخچه مشترک، معماری Client/Server لازم است.

## کنترل‌های سازمانی قبل از بهره‌برداری

- فعال‌بودن BitLocker یا EFS روی Volume مسیر داده
- مجوز NTFS فقط برای کاربران مجاز
- امضای دیجیتال EXE و Allowlist در AppLocker/EDR
- Backup دوره‌ای و آزمون Restore
- تعیین Retention نهایی توسط امنیت، حقوقی و مالک کسب‌وکار
- Benchmark با فایل واقعی ۲۰۰هزارردیفی و فضای دیسک کافی
- عدم استفاده از پوشه‌های Sync عمومی برای فایل‌های خروجی

## سازگاری

- Windows 10/11 x64
- RAM پیشنهادی: 8 GB یا بیشتر
- فضای آزاد: حداقل سه برابر مجموع حجم ورودی‌های Run
- رزولوشن پیشنهادی: 1366×768 یا بیشتر

