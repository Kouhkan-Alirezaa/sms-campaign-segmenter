# ردیابی معیارهای پذیرش

| معیار | پیاده‌سازی | آزمون/شاهد |
|---|---|---|
| AC-01 چند کمپین و چند فایل | `Repository.add_campaign`, `add_file`, صفحه برنامه‌ها | `test_full_processing...` |
| AC-02 پیشنهاد Sheet/ستون | `file_io.inspect_file`, `FileSelectionDialog` | `test_xlsx_sheet_and_column_detection` |
| AC-03 گزارش داده نامعتبر | جدول Work `exclusions` و CSV حذف‌شده‌ها | `test_full_processing...` |
| AC-04 مالکیت با اولویت | `reserved` و `overlap_counts` | `test_full_processing...` |
| AC-05 حذف ارسال قبلی | `previous_sent` و QC | `test_full_processing...` |
| AC-06 OUTDATED پس از تغییر | `_status_after_effective_change` و حفظ OutputVersion | تست‌های جریان افزایشی |
| AC-07 استقلال دانلود و ارسال | `register_download` مستقل از `mark_output_sent` | `test_download_is_audited_but_does_not_mark_sent` |
| AC-08 قفل و سابقه ارسال | `mark_output_sent`, `_load_registered_sent_outputs` | `test_registered_send_is_automatic_history_for_same_day` |
| AC-09 Revision Conflict | `update_plan(revision_expected)` | `test_revision_conflict_prevents_silent_overwrite` |
| AC-10 عدم نمایش/Log شماره | Mask در Audit و نبود جدول شماره در UI | `security.py`, بازبینی ساختاری |

## معیارهای فنی نسخه دسکتاپ

- Migration اولیه و Index/Constraintها: `database.py`
- تست نرمال‌سازی و اولویت: ۱۱ تست `unittest`
- Retry و Cancel: `test_cancel_and_retry_reuses_snapshot`
- خروجی ناقص: Staging و Commit پس از QC
- Manifest و Snapshot: `processing.py`
- API/OpenAPI، TLS، Queue افقی و لینک کوتاه‌عمر: در نسخه Local-first کاربرد ندارد و در مهاجرت Client/Server باید اضافه شود.

