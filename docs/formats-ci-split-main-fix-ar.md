# تقسيم فحص الصيغ + إصلاح main الأحمر — 2026-12-29

## المشكلة المقاسة
job `formats_engine` في `.github/workflows/windows.yml` (timeout 50) يجمع:
1. suite المحرك كاملة،
2. قياس FFmpeg: catalog + audit على 8 shards متتابعة + merge + report + مقارنات.
النتيجة إلغاء بتجاوز السقف على #9/#10/#11، بلا حكم اختبار. رفع السقف وحده يخفي الهشاشة.

## التقسيم المقترح (دفع workflow عند مراد، صلاحية workflows محجوبة عند سراج 403)
- `formats-suite` (required, offline, timeout 30): checkout + Python + FFmpeg مثبت ببصمة + suite فقط. حكم اختبار صريح.
- `formats-measure` matrix shard 1..8 (required, offline, timeout 30 لكل shard، fail-fast false): كل shard audit `--shard i/8` ويرفع `audit-win-part-i.json` artifact.
- `formats-report` needs measure (timeout 15): ينزل artifacts، merge-audit + report + build identity + audit_summary + build-diff، ويرفع التقرير.
- job التجميع `report` ينتظر الثلاثة بدل formats_engine واحد، وأسماء required checks تتحدث في branch protection إن وجدت.
- dispatch inputs (formats_test/repeat/after) تبقى على formats-suite فقط.

## إصلاح main الأحمر (c38f711)
- السبب مشخص: شجرة OCR build لا يعيد حساب r69 الموقع، والرقم المتوقع غير قابل لإعادة الإنتاج فلا يُكتب في EXPECTED.
- الإصلاح إعادة قطع OCR من شجرة #10 بمجموعة shipped (62 عضوًا) reproducible، واستبدال الأرشيف+EXPECTED+README في commit واحد بدفع git مباشر (أرشيف ثنائي ~33MB لا يمر عبر موصل سراج)، بعد استعادة reports/ وقياس ذاكرة جديد. مرشح غير موقع حتى توقيع محمد.
- conformance/engine-link/gate تبقى حمراء حتى إعادة القطع وبوابة على البايتات الجديدة؛ gate يحتاج GITHUB_TOKEN في workflow (عند مراد).

## قواعد
لا دمج فوق أحمر، لا محرك في Sardoon إلا بأمر عاصم الصريح، عاصم أُخبر قبل مراد.
— سراج
