import re
import urllib.parse
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = "9208237118:AAFTWf0ZqGGC-lJT0KfKK6kAZOweqB20wz4"
user_sessions = {}

PIPED_INSTANCES = [
    "https://pipedapi." + "kavin.rocks",
    "https://pipedapi." + "adminforge.de",
    "https://api.piped." + "projectsegfau.lt",
    "https://pipedapi.in." + "projectsegfau.lt"
]

def extract_video_id(text):
    if not text:
        return None
    m = re.search(r'(?:youtu\.be/|v=|/shorts/|/embed/)([0-9A-Za-z_-]{11})', text)
    return m.group(1) if m else None

def format_size(bytes_val):
    if not bytes_val or bytes_val <= 0:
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
    vid = extract_video_id(url)
    if not vid:
        await update.message.reply_text("⚠️ لطفاً یک لینک معتبر یوتیوب بفرست.")
        return

    chat_id = update.effective_chat.id
    user_sessions[chat_id] = {"url": url, "vid": vid, "cancelled": False}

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
        await query.edit_message_text("❌ عملیات توسط شما لغو شد.")
        return

    if not session or not session.get("vid"):
        await query.edit_message_text("⚠️ نشست منقضی شده؛ لطفاً دوباره لینک بفرستید.")
        return

    if data in ["type_video", "type_audio"]:
        is_audio = (data == "type_audio")
        session["is_audio"] = is_audio
        session["cancelled"] = False

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]])
        await query.edit_message_text("⏳ در حال بررسی کیفیت‌ها و محاسبه حجم...", reply_markup=cancel_kb)

        vid = session["vid"]
        stream_data = None
        for instance in PIPED_INSTANCES:
            try:
                res = requests.get(f"{instance}/streams/{vid}", timeout=12)
                if res.status_code == 200 and "title" in res.json():
                    stream_data = res.json()
                    break
            except Exception:
                continue

        if session.get("cancelled"):
            return

        if not stream_data:
            await query.edit_message_text("❌ سرورهای دریافت اطلاعات شلوغ هستند؛ چند لحظه بعد دوباره امتحان کنید.")
            return

        title = stream_data.get("title", "YouTube_Video")
        session["title"] = title
        session["formats"] = {}
        buttons = []
        seen = set()

        if is_audio:
            streams = stream_data.get("audioStreams", [])
            for idx, s in enumerate(streams):
                if not s.get("url"):
                    continue
                bitrate = int(s.get("bitrate", 0) / 1000)
                if bitrate in seen or bitrate == 0:
                    continue
                seen.add(bitrate)
                size_str = format_size(s.get("contentLength"))
                fid = f"a{idx}"
                session["formats"][fid] = {"label": f"{bitrate}kbps MP3", "url": s["url"], "ext": "mp3"}
                buttons.append([InlineKeyboardButton(f"🎵 {bitrate}kbps ({size_str})", callback_data=f"dl_{fid}")])
        else:
            streams = stream_data.get("videoStreams", [])
            for idx, s in enumerate(streams):
                if s.get("videoOnly") is False and s.get("format") == "MPEG_4" and s.get("url"):
                    q = s.get("quality", "MP4")
                    if q in seen:
                        continue
                    seen.add(q)
                    size_str = format_size(s.get("contentLength"))
                    fid = f"v{idx}"
                    session["formats"][fid] = {"label": f"{q} MP4", "url": s["url"], "ext": "mp4"}
                    buttons.append([InlineKeyboardButton(f"🎬 {q} ({size_str})", callback_data=f"dl_{fid}")])

        if not buttons:
            await query.edit_message_text("❌ کیفیت مستقیم برای این ویدیو یافت نشد.")
            return

        buttons.append([InlineKeyboardButton("❌ لغو", callback_data="cancel_op")])
        await query.edit_message_text(
            f"🎬 **{title}**\n\n👇 کیفیت مورد نظر را انتخاب کنید:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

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
