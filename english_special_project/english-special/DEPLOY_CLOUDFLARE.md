# دليل النشر على Cloudflare (الخطة المجانية)

تم تصميم منصة **English Special** لتعمل بالكامل على البنية السحابية المجانية من Cloudflare (Workers + Static Assets + D1 SQLite):

## 1. المتطلبات
- حساب Cloudflare مجاني.
- تثبيت أداة `wrangler` (`npm install -g wrangler`) وتسجيل الدخول (`wrangler login`).

## 2. إنشاء قاعدة البيانات D1 وتعبئتها
```bash
cd english-special
wrangler d1 create english-special-db
```
انسخ `database_id` الناتج وضعه في ملف `wrangler.toml` مكان `REPLACE_WITH_YOUR_D1_DATABASE_ID`.

ثم نفذ ملف الجداول وملف البيانات الأولية (1,209 سؤالًا + الوحدات + الامتحانات):
```bash
wrangler d1 execute english-special-db --remote --file=./schema.sql
wrangler d1 execute english-special-db --remote --file=./seed.sql
```

## 3. النشر (عند موافقتك فقط)
```bash
wrangler deploy
```
ملاحظة: لا تقم بتنفيذ `wrangler deploy` قبل مراجعة المنصة محليًا والموافقة النهائية.
