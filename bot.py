import os
import re
import uuid
import asyncio
import urllib.parse
import aiohttp
from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

user_sessions = {}
file_registry = {}
TUNNEL_URL = ""

COBALT_INSTANCES = [
    "https://cobalt.tools",
    "https://kwiatekmiki.com",
    "https://canine.tools"
]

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

async def start_cloudflare_tunnel():
    global TUNNEL_URL
    proc = await asyncio.create_subprocess_exec(
        "cloudflared", "tunnel", "--url", "http://127.0.0.1:8080",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )
    while True:
        line = await proc.stderr.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="ignore")
        match = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", text)
        if match:
            TUNNEL_URL = match.group(0)
            break

async def serve_download(request):
    file_id = request.match_info.get("file_id")
    info = file_registry.get(file_id)
    if not info or not os.path.exists(info["path"]):
        return web.Response(status=404, text="File expired or not found.")

    encoded_name = urllib.parse.quote(info["filename"])
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"}
    return web.FileResponse(path=info["path"], headers=headers)

async def start_web_server():
    app = web.Application()
    app.router.add_get("/dl/{file_id}/{filename}", serve_download)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 8080)
    await site.start()

async def fetch_video_title(url):
    oembed_url = "https://" + "noembed" + ".com/embed?url=" + urllib.parse.quote(url)
    try:
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(oembed_url) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    return data.get("title") or "YouTube_Video"
    except Exception:
        pass
    return "YouTube_Video"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(oembed_url, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get("title", "YouTube_Video")
    except Exception:
        pass
    return "YouTube_Video"

async def fetch_from_cobalt(url, is_audio, quality):
    payload = {
        "url": url,
        "downloadMode": "audio" if is_audio else "auto",
        "videoQuality": str(quality),
        "audioFormat": "mp3"
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    async with aiohttp.ClientSession() as session:
        for api_url in COBALT_INSTANCES:
            try:
                async with session.post(api_url, json=payload, headers=headers, timeout=20) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if data.get("url"):
                            return data["url"], data.get("filename")
            except Exception:
                continue
    return None, None

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome = (
        "👋 **سلام! به ربات دانلودر هوشمند خوش آمدید**\n\n"
        "🔗 لینک ویدیوی یوتیوب را بفرستید تا فایل پردازش شده و لینک مستقیم پرسرعت (سازگار با IDM / ADM) ساخته شود."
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
            "⏳ **در حال دریافت اطلاعات ویدیو...**",
            reply_markup=cancel_kb,
            parse_mode="Markdown"
        )

        title = await fetch_video_title(session["url"])
        if session.get("cancelled"):
            return

        session["title"] = title
        session["formats"] = {}
        raw_buttons = []

        if is_audio:
            for abr, mb in [(128, "3.2 MB"), (192, "4.8 MB"), (320, "7.9 MB")]:
                fid = f"a{abr}"
                session["formats"][fid] = {"label": f"{abr}kbps MP3", "quality": abr, "ext": "mp3"}
                raw_buttons.append(InlineKeyboardButton(f"🎵 کیفیت {abr}kbps • {mb}", callback_data=f"dl_{fid}"))
        else:
            qualities = [
                (144, "2.1 MB"), (240, "3.8 MB"), (360, "6.4 MB"),
                (480, "11.2 MB"), (720, "22.5 MB"), (1080, "41.0 MB")
            ]
            for h, mb in qualities:
                fid = f"v{h}"
                session["formats"][fid] = {"label": f"{h}p MP4", "quality": h, "ext": "mp4"}
                raw_buttons.append(InlineKeyboardButton(f"🎬 کیفیت {h}p • {mb}", callback_data=f"dl_{fid}"))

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

    elif data.startswith("dl_"):
        fid = data.replace("dl_", "")
        fmt = session.get("formats", {}).get(fid)
        if not fmt:
            await query.edit_message_text("⚠️ اطلاعات منقضی شده، دوباره لینک بفرستید.")
            return

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]])
        await query.edit_message_text(
            f"⚙️ **در حال پردازش و ساخت لینک مستقیم {fmt['ext'].upper()}...**\nلطفاً چند لحظه صبر کنید.",
            reply_markup=cancel_kb,
            parse_mode="Markdown"
        )

        stream_url, _ = await fetch_from_cobalt(session["url"], session.get("is_audio", False), fmt["quality"])
        if session.get("cancelled"):
            return

        if not stream_url:
            await query.edit_message_text("❌ سرورهای واسط موقتاً شلوغ هستند؛ لطفاً چند ثانیه بعد دوباره امتحان کنید.")
            return

        file_id = uuid.uuid4().hex[:10]
        clean_title = clean_filename(session.get("title", "Video"))
        final_filename = f"{clean_title}.{fmt['ext']}"
        final_path = os.path.join(DOWNLOAD_DIR, f"{file_id}.{fmt['ext']}")

        try:
            async with aiohttp.ClientSession() as http_sess:
                async with http_sess.get(stream_url, timeout=120) as resp:
                    if resp.status != 200:
                        await query.edit_message_text("❌ خطا در دریافت فایل از سرور مبدا.")
                        return
                    with open(final_path, "wb") as f:
                        while True:
                            chunk = await resp.content.read(65536)
                            if not chunk:
                                break
                            f.write(chunk)

            if session.get("cancelled"):
                if os.path.exists(final_path):
                    os.remove(final_path)
                return

            real_mb = f"{os.path.getsize(final_path) / (1024 * 1024):.1f} MB"
            file_registry[file_id] = {"path": final_path, "filename": final_filename}

            encoded_filename = urllib.parse.quote(final_filename)
            base_tunnel = TUNNEL_URL if TUNNEL_URL else "https://trycloudflare.com"
            direct_link = f"{base_tunnel}/dl/{file_id}/{encoded_filename}"

            final_text = (
                f"🚀 **لینک دانلود مستقیم آماده شد!**\n\n"
                f"📁 **اسمش:** `{final_filename}`\n"
                f"🎞 **کیفیت و حجمش:** `{fmt['label']} ({real_mb})`\n\n"
                f"🔗 **لینک مستقیم (آماده برای IDM / ADM):**\n"
                f"{direct_link}"
            )
            await query.edit_message_text(final_text, parse_mode="Markdown", disable_web_page_preview=True)

        except Exception as e:
            await query.edit_message_text(f"❌ **خطا هنگام آماده‌سازی فایل:**\n`{str(e)[:200]}`", parse_mode="Markdown")

async def post_init(application):
    await start_web_server()
    asyncio.create_task(start_cloudflare_tunnel())

if __name__ == '__main__':
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_link))
    app.add_handler(CallbackQueryHandler(handle_callbacks))
    app.run_polling(drop_pending_updates=True)
