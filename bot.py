import math
import re
import os
import subprocess
from datetime import datetime
from gtts import gTTS
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

BENFORD_EXPECTED = {str(d): math.log10(1 + 1/d) * 100 for d in range(1, 10)}
study_log = {}

async def send_voice_alert(bot, chat_id, text_to_speak, caption_text):
    tts = gTTS(text=text_to_speak, lang='ar')
    audio_file = f"alert_{chat_id}.mp3"
    tts.save(audio_file)
    with open(audio_file, 'rb') as audio:
        await bot.send_voice(chat_id=chat_id, voice=audio, caption=caption_text)
    if os.path.exists(audio_file):
        os.remove(audio_file)

def compress_pdf_file(input_path, output_path, quality="ebook"):
    gs_command = [
        "gs", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.4",
        f"-dPDFSETTINGS=/{quality}", "-dNOPAUSE", "-dQUIET", "-dBATCH",
        f"-sOutputFile={output_path}", input_path
    ]
    subprocess.run(gs_command, check=True)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = (
        "🤖 **أهلاً بك في مساعدك الشخصي المتكامل (يعمل 24/7)**\n\n"
        "1️⃣ **ضغط ملفات PDF:** أرسل لي أي ملف PDF مباشرة وسأخفض حجمه.\n"
        "2️⃣ **مؤقت الدراسة (50/10):** أرسل `/study` لبدء جلسة تركيز صوتية، أو `/stats` لإحصائيات اليوم.\n"
        "3️⃣ **التدقيق الجنائي (بنفورد):** أرسل أي قائمة أرقام لفحص التلاعب."
    )
    await update.message.reply_text(msg, parse_mode="Markdown")

async def handle_pdf(update: Update, context: ContextTypes.DEFAULT_TYPE):
    document = update.message.document
    if document.mime_type != "application/pdf":
        await update.message.reply_text("⚠️ يرجى إرسال ملف بصيغة PDF فقط.")
        return
    if document.file_size > 20 * 1024 * 1024:
        await update.message.reply_text("⚠️ حجم الملف أكبر من 20 ميجابايت (الحد الأقصى للبوتات).")
        return

    status_msg = await update.message.reply_text("⏳ جاري تحميل الملف وضغطه...")
    input_file = f"orig_{document.file_unique_id}.pdf"
    output_file = f"compressed_{document.file_name}"

    try:
        tg_file = await context.bot.get_file(document.file_id)
        await tg_file.download_to_drive(input_file)
        orig_size_mb = os.path.getsize(input_file) / (1024 * 1024)
        
        compress_pdf_file(input_file, output_file, quality="ebook")
        comp_size_mb = os.path.getsize(output_file) / (1024 * 1024)
        saved_pct = ((orig_size_mb - comp_size_mb) / orig_size_mb) * 100

        caption = (
            f"✅ **تم ضغط الملف بنجاح!**\n"
            f"📉 الحجم الأصلي: `{orig_size_mb:.2f} MB`\n"
            f"📦 الحجم الجديد: `{comp_size_mb:.2f} MB`\n"
            f"💡 نسبة التوفير: **{saved_pct:.1f}%**"
        )
        with open(output_file, 'rb') as f:
            await update.message.reply_document(document=f, filename=f"مضغوط_{document.file_name}", caption=caption, parse_mode="Markdown")
        await status_msg.delete()
    except Exception as e:
        await status_msg.edit_text(f"❌ خطأ: {str(e)}")
    finally:
        if os.path.exists(input_file): os.remove(input_file)
        if os.path.exists(output_file): os.remove(output_file)

async def break_finished(context: ContextTypes.DEFAULT_TYPE):
    await send_voice_alert(
        context.bot, context.job.chat_id,
        "انتهت فترة الاستراحة. هل أنت مستعد لجلسة تركيز جديدة؟",
        "⏰ **انتهت الـ 10 دقائق!** أرسل `/study` لبدء جولة جديدة."
    )

async def study_finished(context: ContextTypes.DEFAULT_TYPE):
    chat_id = context.job.chat_id
    today = datetime.now().strftime("%Y-%m-%d")
    study_log[today] = study_log.get(today, 0) + 50
    await send_voice_alert(
        context.bot, chat_id,
        "انتهى وقت التركيز. أحسنت، خذ استراحة لمدة عشر دقائق.",
        "🎉 **انتهت 50 دقيقة من التركيز العميق!** خذ استراحة 10 دقائق الآن."
    )
    context.job_queue.run_once(break_finished, when=600, chat_id=chat_id)

async def start_study(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    for job in context.job_queue.get_jobs_by_name(str(chat_id)):
        job.schedule_removal()
    await update.message.reply_text("⏱️ **بدأت جلسة التركيز الآن (50 دقيقة)!**")
    context.job_queue.run_once(study_finished, when=3000, chat_id=chat_id, name=str(chat_id))

async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    today = datetime.now().strftime("%Y-%m-%d")
    total_minutes = study_log.get(today, 0)
    await update.message.reply_text(
        f"📈 **إنجازك اليوم ({today}):** {total_minutes // 60} ساعة و {total_minutes % 60} دقيقة ({total_minutes // 50} جلسات).",
        parse_mode="Markdown"
    )

async def analyze_numbers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.replace(',', '')
    numbers = re.findall(r'\d+(?:\.\d+)?', text)
    first_digits = [num.lstrip('0.')[0] for num in numbers if num.lstrip('0.') and num.lstrip('0.')[0] in BENFORD_EXPECTED]
    total = len(first_digits)
    if total < 10:
        await update.message.reply_text("💡 أرسل ملف PDF لضغطه، أو `/study` للمؤقت، أو 10 أرقام على الأقل لفحص بنفورد.")
        return

    lines = [f"📊 *تقرير بنفورد* (العينة: `{total}`)\n", "`الرقم | الفعلي | بنفورد | الفارق`", "`------------------------------`"]
    for d in [str(i) for i in range(1, 10)]:
        actual_pct = (first_digits.count(d) / total) * 100
        expected_pct = BENFORD_EXPECTED[d]
        diff = actual_pct - expected_pct
        flag = "🚨" if diff >= 5.0 else ("📉" if diff <= -5.0 else "✅")
        lines.append(f"`  {d}   | {actual_pct:5.1f}% | {expected_pct:5.1f}% | {diff:+5.1f}%` {flag}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

if __name__ == "__main__":
    # قراءة التوكن بأمان من إعدادات السيرفر
    TOKEN = os.environ.get("BOT_TOKEN")
    app = Application.builder().token(TOKEN).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("study", start_study))
    app.add_handler(CommandHandler("stats", show_stats))
    app.add_handler(MessageHandler(filters.Document.PDF, handle_pdf))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, analyze_numbers))
    
    print("البوت يعمل الآن على السيرفر الدائم...")
    app.run_polling()
