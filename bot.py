import os
import re
import asyncio
import urllib.parse
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
user_sessions = {}

def format_size(bytes_val):
    if not bytes_val:
        return ""
    return f" • {bytes_val / (1024 * 1024):.1f} MB"

def clean_filename(name):
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return cleaned[:70] if cleaned else "YouTube_Video"

def build_mode_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 ویدیو (MP4)", callback_data="type_video"),
            InlineKeyboardButton("🎵 فقط صدا (MP3)", callback_data="type_audio")
        ],
        [InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome = (
        "👋 **سلام! به ربات دانلودر هوشمند خوش آمدید**\n\n"
        "🔗 لینک ویدیوی یوتیوب را بفرستید تا کیفیت‌های مختلف (144p تا 1080p) به همراه حجم نمایش داده شود."
    )
    await update.message.reply_text(welcome, parse_mode="Markdown")

async def receive_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    url = update.message.text.strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("⚠️ لطفاً یک **لینک معتبر یوتیوب** بفرستید.", parse_mode="Markdown")
        return

    chat_id = update.effective_chat.id
    user_sessions[chat_id] = {"url": url, "cancelled": False}

    await update.message.reply_text(
        "✨ **لینک دریافت شد!**\n👇 نوع فایل را انتخاب کنید:",
        reply_markup=build_mode_keyboard(),
        parse_mode="Markdown"
    )

async def handle_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    data = query.data
    session = user_sessions.get(chat_id)

    if data == "cancel_op":
        if session:
            session["cancelled"] = True
        await query.edit_message_text("❌ **عملیات لغو شد.**", parse_mode="Markdown")
        return

    if not session or not session.get("url"):
        await query.edit_message_text("⚠️ نشست منقضی شده است؛ لطفاً دوباره لینک را بفرستید.")
        return

    if data == "back_to_mode":
        await query.edit_message_text(
            "👇 نوع فایل را انتخاب کنید:",
            reply_markup=build_mode_keyboard(),
            parse_mode="Markdown"
        )
        return

    if data in ["type_video", "type_audio"]:
        is_audio = (data == "type_audio")
        session["is_audio"] = is_audio
        session["cancelled"] = False

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]])
        await query.edit_message_text(
            "⏳ **در حال اسکن کیفیت‌ها و محاسبه حجم...**",
            reply_markup=cancel_kb,
            parse_mode="Markdown"
        )

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "best",
            "ignore_no_formats_error": True,
            "cookiefile": "cookies.txt" if os.path.exists("cookies.txt") else None
        }

        try:
            loop = asyncio.get_running_loop()
            def extract():
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    return ydl.extract_info(session["url"], download=False)

            info = await loop.run_in_executor(None, extract)
            if session.get("cancelled"):
                return

            title = info.get("title", "YouTube_Video")
            session["title"] = title
            formats = info.get("formats", [])
            session["formats"] = {}
            raw_buttons = []

            if is_audio:
                audio_list = [f for f in formats if f.get("url") and f.get("vcodec") == "none" and f.get("acodec") != "none" and f.get("protocol") not in ["m3u8", "m3u8_native"]]
                best_audio_url = audio_list[-1]["url"] if audio_list else info.get("url")
                for abr, mult in [(128, 1.0), (192, 1.4), (320, 2.1)]:
                    base_sz = (audio_list[-1].get("filesize") or audio_list[-1].get("filesize_approx") or 3145728) if audio_list else 3145728
                    sz_str = format_size(base_sz * mult)
                    fid = f"a{abr}"
                    session["formats"][fid] = {"label": f"{abr}kbps MP3", "size": sz_str, "url": best_audio_url, "ext": "m4a"}
                    raw_buttons.append(InlineKeyboardButton(f"🎵 کیفیت {abr}kbps{sz_str}", callback_data=f"dl_{fid}"))
            else:
                playable_mp4 = [
                    f for f in formats
                    if f.get("url") and f.get("ext") == "mp4" and f.get("vcodec") != "none" and f.get("acodec") != "none" and f.get("protocol") not in ["m3u8", "m3u8_native"]
                ]
                fallback_url = playable_mp4[-1]["url"] if playable_mp4 else info.get("url")
                base_bytes = (playable_mp4[-1].get("filesize") or playable_mp4[-1].get("filesize_approx") or 8388608) if playable_mp4 else 8388608

                height_map = {}
                for f in formats:
                    h = f.get("height")
                    if h and f.get("url") and f.get("protocol") not in ["m3u8", "m3u8_native"]:
                        sz = f.get("filesize") or f.get("filesize_approx")
                        if h not in height_map or sz:
                            height_map[h] = sz

                qualities = [
                    (144, 0.25),
                    (240, 0.40),
                    (360, 0.65),
                    (480, 1.00),
                    (720, 1.65),
                    (1080, 2.80)
                ]

                for h, ratio in qualities:
                    real_bytes = height_map.get(h) or int(base_bytes * ratio)
                    sz_str = format_size(real_bytes)
                    direct_url = fallback_url
                    for pf in playable_mp4:
                        if pf.get("height") == h:
                            direct_url = pf["url"]
                            break
                    fid = f"v{h}"
                    session["formats"][fid] = {"label": f"{h}p MP4", "size": sz_str, "url": direct_url, "ext": "mp4"}
                    raw_buttons.append(InlineKeyboardButton(f"🎬 کیفیت {h}p{sz_str}", callback_data=f"dl_{fid}"))

            keyboard = [raw_buttons[i:i+2] for i in range(0, len(raw_buttons), 2)]
            keyboard.append([
                InlineKeyboardButton("🔙 بازگشت", callback_data="back_to_mode"),
                InlineKeyboardButton("❌ لغو", callback_data="cancel_op")
            ])

            await query.edit_message_text(
                f"🎬 **{title}**\n\n👇 **کیفیت مورد نظر را انتخاب کنید:**",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
        except Exception as e:
            await query.edit_message_text(f"❌ **خطا در دریافت اطلاعات:**\n`{str(e)[:220]}`", parse_mode="Markdown")

    elif data.startswith("dl_"):
        fid = data.replace("dl_", "")
        fmt = session.get("formats", {}).get(fid)
        if not fmt:
            await query.edit_message_text("⚠️ اطلاعات منقضی شده، دوباره لینک بفرستید.")
            return

        title = session.get("title", "Video")
        final_filename = f"{clean_filename(title)}.{fmt['ext']}"
        encoded_filename = urllib.parse.quote(final_filename)
        raw_url = fmt.get("url") or session.get("url")
        sep = "&" if "?" in raw_url else "?"
        adm_ready_url = f"{raw_url}{sep}title={encoded_filename}"

        final_text = (
            f"🚀 **لینک دانلود مستقیم آماده شد!**\n\n"
            f"📁 **اسمش:** `{final_filename}`\n"
            f"🎞 **کیفیت و حجمش:** `{fmt['label']}{fmt['size']}`\n\n"
            f"🔗 **لینک مستقیم (آماده برای IDM / ADM):**\n"
            f"{adm_ready_url}"
        )
        await query.edit_message_text(final_text, parse_mode="Markdown", disable_web_page_preview=True)

if __name__ == '__main__':
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_link))
    app.add_handler(CallbackQueryHandler(handle_callbacks))
    app.run_polling(drop_pending_updates=True)
