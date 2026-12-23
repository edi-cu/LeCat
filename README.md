<div align="center">

<img src="assets/logo.png" width="170" alt="LeCat logo" />

# 🐈‍⬛ LeCat

**یاد بگیر، باهوش بمان.**

دستیار مطالعه‌ی فارسی، منبع‌محور و دسکتاپ — کتاب‌ها و جزوه‌هایت را به گفتگو، خلاصه، فلش‌کارت، آزمون و ارائه تبدیل می‌کند.

[![Version](https://img.shields.io/badge/version-1.0.0-f5b82e?style=for-the-badge)](https://github.com/edi-cu/LeCat/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Windows](https://img.shields.io/badge/Windows-10%2F11-0078D4?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/edi-cu/LeCat/releases)
[![Offline TTS](https://img.shields.io/badge/Offline_TTS-tiny--ava-35a06b?style=for-the-badge)](https://github.com/edi-cu/LeCat)
[![License](https://img.shields.io/badge/License-MIT-1f1633?style=for-the-badge)](LICENSE)

</div>

---

## ✨ LeCat چیست؟

**LeCat** یک برنامه‌ی دسکتاپ محلی برای مطالعه‌ی هوشمند است. منابع درسی‌ات را اضافه می‌کنی و LeCat از همان‌ها برایت سوال می‌پرسد، خلاصه و ترجمه می‌سازد، فلش‌کارت و آزمون می‌دهد و حتی پاورپوینت آماده می‌کند.

رابط کاربری کاملاً **فارسی و راست‌به‌چپ** است، با تم روشن و تاریک، صدای فارسی و حریم خصوصی کامل — داده‌ها و کلیدهای API فقط روی سیستم خودت می‌مانند.

## 🚀 امکانات

| | |
| --- | --- |
| 📚 **کتابخانه منابع** | PDF، Word، PowerPoint، Markdown، HTML، متن، CSV و JSON با گزارش صفحات ناخوانا |
| 💬 **گفتگوی تدریسی** | پاسخ مرحله‌به‌مرحله از روی منابع انتخابی، یادگیری تعاملی و خلاصه‌سازی گفتگو |
| 📝 **خلاصه و ترجمه** | خلاصه‌ی ساخت‌یافته و ترجمه به ۷ زبان با خروجی PDF، Word، HTML و PowerPoint |
| 🃏 **فلش‌کارت حرفه‌ای** | مرور فاصله‌دار SM-2، کارت‌های سررسید، گروه‌بندی و خروجی Anki و PDF |
| 🧪 **آزمون و سنجش** | آزمون زمان‌دار با تصحیح آنی، توضیح پاسخ، تاریخچه و بانک سوالات غلط |
| 📊 **ارائه و کمک‌آموزشی** | ساخت کمک آموزشی کامل و پاورپوینت راست‌به‌چپ، همراه با اتصال به Gamma.app |
| 🔊 **خواندن با صدا** | Edge-TTS، صدای کاملاً آفلاین tiny-ava و صدای هوش مصنوعی |
| 🤖 **انتخاب سرویس‌دهنده** | ۱۳ سرویس‌دهنده آنلاین + Ollama محلی، دریافت خودکار مدل‌ها و کلید جدا برای هر سرویس |
| 📅 **برنامه مطالعه** | برنامه‌ریزی امتحان، برنامه‌ی روزانه و هفتگی، یادآور مرور و تایمر پومودورو |
| 🎨 **رابط فارسی و باحال** | RTL کامل، فونت آفلاین Vazirmatn، تم روشن/تاریک، صداهای رابط کاربری و آیکون اختصاصی |

## ⚡ شروع سریع

### استفاده از نسخه آماده

آخرین نسخه را از صفحه‌ی [Releases](https://github.com/edi-cu/LeCat/releases/latest) دانلود کن و فایل `LeCat.exe` را اجرا کن. نیازی به نصب پایتون یا ابزار اضافه نیست.

### اجرا از سورس

```bash
pip install -r requirements.txt
python run.py
```

### ساخت نسخه اجرایی (اختیاری)

```bash
python build.py
```

خروجی در `dist/LeCat/` ساخته می‌شود.

## 🗂️ ساختار پروژه

```text
backend/      منطق برنامه، پایگاه‌داده، سرویس‌دهنده‌ها و خروجی‌ها
web/          رابط کاربری HTML/CSS/JS، فونت‌ها و مدل‌ها
assets/       لوگو و آیکون برنامه
tests/        تست‌های خودکار
run.py        اجرای برنامه
build.py      ساخت فایل اجرایی
```

## 🔐 حریم خصوصی و داده‌ها

- منابع، فلش‌کارت‌ها، گفتگوها و تنظیمات در `%APPDATA%\LeCat` (یا مسیر دلخواه `LECAT_DATA_DIR`) ذخیره می‌شوند.
- کلیدهای API فقط روی دستگاه خودت می‌مانند و در پشتیبان ZIP قرار نمی‌گیرند.
- خروجی‌ها در پوشه‌ی خروجی و زیرپوشه‌ی هر بخش ذخیره می‌شوند.
- برای استفاده از سرویس‌های آنلاین به اینترنت نیاز است؛ مدل آفلاین tiny-ava اختیاری است و فقط با درخواست خودت دانلود می‌شود.

## 📄 لایسنس و اعتبارها

- کد این پروژه تحت لایسنس **[MIT](LICENSE)** منتشر شده است.
- فونت **[Vazirmatn](https://github.com/rastikerdar/vazirmatn)** تحت لایسنس OFL.
- مدل صوتی **[tiny-ava](https://github.com/mallahyari/tiny-ava)** ساخته‌ی Mehdi Allahyari / OncillaAI تحت لایسنس CC BY 4.0 (مدل همراه برنامه نیست و در صورت نیاز دانلود می‌شود).
- موتور **[ONNX Runtime Web](https://onnxruntime.ai/)** تحت لایسنس MIT.
- کتابخانه‌های جانبی (از جمله `edge-tts` تحت LGPL-3.0 و سایر وابستگی‌ها) لایسنس خودشان را دارند.

> LeCat یک پروژه‌ی مستقل است و وابسته به هیچ‌کدام از سرویس‌دهنده‌های هوش مصنوعی نیست. مسئولیت محتوای آپلودشده و رعایت حقوق نشر آن با کاربر است.

## 📬 ارتباط با من

<div align="center">

[![GitHub](https://img.shields.io/badge/GitHub-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/edi-cu)
[![Telegram](https://img.shields.io/badge/Telegram-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/Edi_cu)
[![Email](https://img.shields.io/badge/Email-D14836?style=for-the-badge&logo=gmail&logoColor=white)](mailto:edicore.official@gmail.com)
[![X](https://img.shields.io/badge/X-000000?style=for-the-badge&logo=x&logoColor=white)](https://x.com/_mobinz_)
[![Discord](https://img.shields.io/badge/Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.gg/pbYJfBNGqv)

</div>

---

<div align="center">
<sub>ساخته‌شده با ❤️ برای مطالعه‌ی بهتر — LeCat v1.0.0</sub>
</div>
