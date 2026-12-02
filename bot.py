import os
import yt_dlp
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("سلام")

async def get_mp4_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("لطفاً یک لینک معتبر یوتیوب بفرست.")
        return

    wait_msg = await update.message.reply_text("⏳ در حال پردازش لینک...")

    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'quiet': True,
        'no_warnings': True,
        'cookiefile': 'cookies.txt' if os.path.exists('cookies.txt') else None
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            direct_url = info.get('url')
            title = info.get('title', 'ویدیو')

        if direct_url:
            await wait_msg.edit_text(
                f"🎬 {title}\n\n"
                f"🔗 لینک مستقیم MP4:\n{direct_url}",
                disable_web_page_preview=True
            )
        else:
            await wait_msg.edit_text("❌ لینک مستقیم MP4 پیدا نشد.")
    except Exception as e:
        await wait_msg.edit_text(f"❌ خطا:\n{str(e)[:250]}")

if __name__ == '__main__':
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, get_mp4_link))
    print("Bot is running...")
    app.run_polling()







