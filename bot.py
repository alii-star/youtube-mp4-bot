git pull origin main
cat << 'EOF' > bot.py
import os
import re
import urllib.parse
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = "9208237118:AAFTWf0ZqGGC-lJT0KfKK6kAZOweqB20wz4"
user_sessions = {}

def format_size(bytes_val):
    if not bytes_val:
        return "نامشخص"
    return f"{bytes_val / (1024 * 1024):.2f} MB"

def clean_filename(name):
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()[:60]

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👋 سلام! لینک ویدیوی یوتیوب را بفرست:")

async def receive_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    url = update.message.text.strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("⚠️ لطفاً یک لینک معتبر یوتیوب بفرست.")
        return

    chat_id = update.effective_chat.id
    user_sessions[chat_id] = {"url": url, "cancelled": False}

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 صدا + تصویر (MP4)", callback_data="type_video"),
            InlineKeyboardButton("🎵 فقط صدا (MP3)", callback_data="type_audio")
        ]
    ])
    await update.message.reply_text("👇 نوع دانلود را انتخاب کنید:", reply_markup=kb)

async def handle_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    data = query.data
    session = user_sessions.get(chat_id)

    if data == "cancel_op":
        if session:
            session["cancelled"] = True
        await query.edit_message_text("❌ عملیات لغو شد.")
        return

    if not session or not session.get("url"):
        await query.edit_message_text("⚠️ لطفاً دوباره لینک بفرستید.")
        return

    if data in ["type_video", "type_audio"]:
        is_audio = (data == "type_audio")
        session["is_audio"] = is_audio
        session["cancelled"] = False

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]])
        await query.edit_message_text("⏳ در حال استخراج کیفیت‌ها و محاسبه حجم...", reply_markup=cancel_kb)

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "cookiefile": "cookies.txt" if os.path.exists("cookies.txt") else None
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(session["url"], download=False)
                if session.get("cancelled"):
                    return

                title = info.get("title", "YouTube_Video")
                session["title"] = title
                formats = info.get("formats", [])
                session["formats"] = {}
                buttons = []
                seen = set()

                for f in formats:
                    f_url = f.get("url")
                    if not f_url:
                        continue
                    sz = format_size(f.get("filesize") or f.get("filesize_approx"))

                    if is_audio:
                        if f.get("vcodec") == "none" and f.get("acodec") != "none":
                            abr = int(f.get("abr") or 0)
                            if abr in seen or abr == 0:
                                continue
                            seen.add(abr)
                            fid = f"a{len(seen)}"
                            session["formats"][fid] = {"label": f"{abr}kbps MP3", "url": f_url, "ext": "mp3"}
                            buttons.append([InlineKeyboardButton(f"🎵 {abr}kbps ({sz})", callback_data=f"dl_{fid}")])
                    else:
                        if f.get("ext") == "mp4" and f.get("vcodec") != "none" and f.get("acodec") != "none":
                            h = f.get("height") or 0
                            if h in seen or h == 0:
                                continue
                            seen.add(h)
                            fid = f"v{len(seen)}"
                            session["formats"][fid] = {"label": f"{h}p MP4", "url": f_url, "ext": "mp4"}
                            buttons.append([InlineKeyboardButton(f"🎬 {h}p ({sz})", callback_data=f"dl_{fid}")])

                if not buttons and info.get("url"):
                    sz = format_size(info.get("filesize") or info.get("filesize_approx"))
                    ext = "mp3" if is_audio else "mp4"
                    session["formats"]["best"] = {"label": f"کیفیت اصلی ({ext.upper()})", "url": info["url"], "ext": ext}
                    buttons.append([InlineKeyboardButton(f"📥 دانلود کیفیت اصلی ({sz})", callback_data="dl_best")])

                if not buttons:
                    await query.edit_message_text("❌ لینک مستقیمی پیدا نشد.")
                    return

                buttons.append([InlineKeyboardButton("❌ لغو", callback_data="cancel_op")])
                await query.edit_message_text(
                    f"🎬 **{title}**\n\n👇 کیفیت مورد نظر را انتخاب کنید:",
                    reply_markup=InlineKeyboardMarkup(buttons),
                    parse_mode="Markdown"
                )
        except Exception as e:
            await query.edit_message_text(f"❌ خطای یوتیوب:\n{str(e)[:220]}")

    elif data.startswith("dl_"):
        fid = data.replace("dl_", "")
        fmt = session.get("formats", {}).get(fid)
        if not fmt:
            await query.edit_message_text("⚠️ اطلاعات منقضی شده، دوباره لینک بفرستید.")
            return

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]])
        ext_type = "MP3" if session.get("is_audio") else "MP4"
        await query.edit_message_text(f"⏳ در حال ساخت لینک {ext_type}...", reply_markup=cancel_kb)

        if session.get("cancelled"):
            return

        title = session.get("title", "Video")
        safe_name = urllib.parse.quote(f"{clean_filename(title)}.{fmt['ext']}")
        raw_url = fmt["url"]
        sep = "&" if "?" in raw_url else "?"
        adm_ready_url = f"{raw_url}{sep}title={safe_name}"

        final_text = (
            f"✅ **لینک مستقیم آماده دانلود شد!**\n\n"
            f"📌 **نام ویدیو:** {title}\n"
            f"🎞 **کیفیت انتخابی:** {fmt['label']}\n\n"
            f"🔗 **لینک مستقیم (آماده کپی در ADM / IDM):**\n"
            f"`{adm_ready_url}`"
        )
        await query.edit_message_text(final_text, parse_mode="Markdown", disable_web_page_preview=True)

if __name__ == '__main__':
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, receive_link))
    app.add_handler(CallbackQueryHandler(handle_callbacks))
    app.run_polling(drop_pending_updates=True)
EOF
git add bot.py && git commit -m "Save yt-dlp bot" && git push -f
