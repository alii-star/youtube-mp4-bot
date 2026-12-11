import os
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN")
def format_size(bytes_size):
    if not bytes_size:
        return "نامشخص"
    mb = bytes_size / (1024 * 1024)
    return f"{mb:.1f} MB"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 سلام! لینک ویدیوی یوتیوب را بفرست تا لینک‌های مستقیم MP4 را با کیفیت و حجم دقیق تحویل بگیری."
    )

async def get_mp4_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("⚠️ لطفاً یک لینک معتبر یوتیوب بفرست.")
        return

    wait_msg = await update.message.reply_text("⏳ در حال استخراج کیفیت‌ها و محاسبه حجم...")

    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'cookiefile': 'cookies.txt' if os.path.exists('cookies.txt') else None
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            title = info.get('title', 'ویدیو')
            formats = info.get('formats', [])

            buttons = []
            seen_heights = set()

            for f in formats:
                if (
                    f.get('ext') == 'mp4'
                    and f.get('acodec') != 'none'
                    and f.get('vcodec') != 'none'
                    and f.get('url')
                ):
                    height = f.get('height') or 0
                    if height in seen_heights:
                        continue
                    seen_heights.add(height)

                    size_str = format_size(f.get('filesize') or f.get('filesize_approx'))
                    quality_label = f"{height}p" if height else "MP4"

                    btn_text = f"📥 دانلود {quality_label} — ({size_str})"
                    buttons.append([InlineKeyboardButton(text=btn_text, url=f['url'])])

            if not buttons and info.get('url'):
                size_str = format_size(info.get('filesize') or info.get('filesize_approx'))
                buttons.append([
                    InlineKeyboardButton(text=f"📥 دانلود مستقیم MP4 — ({size_str})", url=info['url'])
                ])

        if buttons:
            reply_markup = InlineKeyboardMarkup(buttons)
            await wait_msg.edit_text(
                f"🎬 **{title}**\n\n👇 کیفیت مورد نظر را انتخاب کنید (دانلود مستقیم):",
                reply_markup=reply_markup,
                parse_mode="Markdown"
            )
        else:
            await wait_msg.edit_text("❌ لینک مستقیم MP4 برای این ویدیو پیدا نشد.")

    except Exception as e:
        await wait_msg.edit_text(f"❌ خطا در پردازش لینک:\n{str(e)[:250]}")

if __name__ == '__main__':
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, get_mp4_link))
    print("YouTube MP4 Bot is running 24/7...")
    app.run_polling()