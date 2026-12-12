import re
import urllib.parse
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = "9208237118:AAFTWf0ZqGGC-lJT0KfKK6kAZOweqB20wz4"
user_sessions = {}

def extract_video_id(text):
    if not text:
        return None
    m = re.search(r'(?:youtu\.be/|v=|/shorts/|/embed/)([0-9A-Za-z_-]{11})', text)
    return m.group(1) if m else None

def format_size(bytes_val):
    if not bytes_val or int(bytes_val) <= 0:
        return "نامشخص"
    return f"{int(bytes_val) / (1024 * 1024):.2f} MB"

def clean_filename(name):
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()[:60]

def get_youtube_direct_data(vid):
    api_url = "https://youtube.com" + "/youtubei/v1/player"
    clients = [
        {
            "client": {
                "clientName": "ANDROID_VR",
                "clientVersion": "1.60.19",
                "deviceMake": "Oculus",
                "deviceModel": "Quest 3",
                "osName": "Android",
                "osVersion": "12L",
                "androidSdkVersion": 32
            },
            "ua": "com.google.android.apps.youtube.vr.oculus/1.60.19 (Linux; U; Android 12L) gzip"
        },
        {
            "client": {
                "clientName": "IOS",
                "clientVersion": "19.45.4",
                "deviceMake": "Apple",
                "deviceModel": "iPhone16,2",
                "osName": "iPhone",
                "osVersion": "18.1.0.22B83"
            },
            "ua": "com.google.ios.youtube/19.45.4 (iPhone16,2; U; CPU iOS 18_1_0 like Mac OS X)"
        }
    ]

    for item in clients:
        try:
            payload = {
                "context": {"client": item["client"]},
                "videoId": vid,
                "contentCheckOk": True,
                "racyCheckOk": True
            }
            headers = {
                "Content-Type": "application/json",
                "User-Agent": item["ua"]
            }
            res = requests.post(api_url, json=payload, headers=headers, timeout=12)
            data = res.json()
            streaming = data.get("streamingData", {})
            std_f = streaming.get("formats", [])
            adp_f = streaming.get("adaptiveFormats", [])
            if any(f.get("url") for f in std_f + adp_f):
                title = data.get("videoDetails", {}).get("title", "YouTube_Video")
                return title, std_f, adp_f
        except Exception:
            continue
    return None, [], []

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
        await query.edit_message_text("🚀 در حال اتصال مستقیم به یوتیوب (نسخه جدید)...", reply_markup=cancel_kb)

        title, std_formats, adp_formats = get_youtube_direct_data(session["vid"])
        if session.get("cancelled"):
            return

        if not title:
            await query.edit_message_text("❌ یوتیوب لینک مستقیم این ویدیو را مسدود کرده است؛ ویدیوی دیگری را تست کنید.")
            return

        session["title"] = title
        session["formats"] = {}
        buttons = []
        seen = set()

        if is_audio:
            for idx, f in enumerate(adp_formats):
                mime = f.get("mimeType", "")
                if "audio/mp4" in mime and f.get("url"):
                    abr = int(int(f.get("bitrate", 0)) / 1000)
                    if abr in seen or abr == 0:
                        continue
                    seen.add(abr)
                    sz = format_size(f.get("contentLength"))
                    fid = f"a{idx}"
                    session["formats"][fid] = {"label": f"{abr}kbps M4A", "url": f["url"], "ext": "m4a"}
                    buttons.append([InlineKeyboardButton(f"🎵 {abr}kbps ({sz})", callback_data=f"dl_{fid}")])
        else:
            for idx, f in enumerate(std_formats):
                mime = f.get("mimeType", "")
                if "video/mp4" in mime and f.get("url"):
                    q = f.get("qualityLabel", "MP4")
                    if q in seen:
                        continue
                    seen.add(q)
                    sz = format_size(f.get("contentLength"))
                    fid = f"v{idx}"
                    session["formats"][fid] = {"label": f"{q} MP4", "url": f["url"], "ext": "mp4"}
                    buttons.append([InlineKeyboardButton(f"🎬 {q} ({sz})", callback_data=f"dl_{fid}")])

        if not buttons:
            await query.edit_message_text("❌ فرمت MP4 آماده برای این ویدیو یافت نشد.")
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
        ext_type = "صوتی" if session.get("is_audio") else "MP4"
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
