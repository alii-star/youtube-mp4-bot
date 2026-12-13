import os
import re
import time
import uuid
import asyncio
import subprocess
import urllib.parse
import yt_dlp
from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

user_sessions = {}
file_registry = {}
TUNNEL_URL = ""

def format_size(bytes_val):
    if not bytes_val:
        return "نامشخص"
    return f"{bytes_val / (1024 * 1024):.1f} MB"

def clean_filename(name):
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return cleaned[:70] if cleaned else "YouTube_Video"

def get_quality_badge(height):
    if height >= 1080:
        return f"💎 {height}p FHD"
    elif height >= 720:
        return f"🔥 {height}p HD"
    elif height >= 480:
        return f"💻 {height}p"
    else:
        return f"📱 {height}p"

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
            print(f"Tunnel Ready: {TUNNEL_URL}")
            break

async def serve_download(request):
    file_id = request.match_info.get("file_id")
    info = file_registry.get(file_id)
    if not info or not os.path.exists(info["path"]):
        return web.Response(status=404, text="File expired or not found.")

    filename = info["filename"]
    encoded_name = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"
    }
    return web.FileResponse(path=info["path"], headers=headers)

async def start_web_server():
    app = web.Application()
    app.router.add_get("/dl/{file_id}/{filename}", serve_download)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 8080)
    await site.start()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome = (
        "👋 **سلام! به ربات دانلودر حرفه‌ای خوش آمدید**\n\n"
        "🔗 کافیست **لینک ویدیوی یوتیوب** خود را ارسال کنید تا فایل با FFmpeg پردازش شده و لینک مستقیم پرسرعت (سازگار با IDM / ADM) تحویل بگیرید."
    )
    await update.message.reply_text(welcome, parse_mode="Markdown")

async def receive_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    url = update.message.text.strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("⚠️ لطفاً یک **لینک معتبر یوتیوب** ارسال کنید.", parse_mode="Markdown")
        return

    chat_id = update.effective_chat.id
    user_sessions[chat_id] = {"url": url, "cancelled": False}

    await update.message.reply_text(
        "✨ **لینک دریافت شد!**\n👇 فرمت مورد نظر خود را انتخاب کنید:",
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
        await query.edit_message_text("❌ **عملیات توسط شما لغو شد.**", parse_mode="Markdown")
        return

    if not session or not session.get("url"):
        await query.edit_message_text("⚠️ نشست منقضی شده است؛ لطفاً دوباره لینک را بفرستید.")
        return

    if data == "back_to_mode":
        await query.edit_message_text(
            "👇 فرمت مورد نظر خود را انتخاب کنید:",
            reply_markup=build_mode_keyboard(),
            parse_mode="Markdown"
        )
        return

    if data in ["type_video", "type_audio"]:
        is_audio = (data == "type_audio")
        session["is_audio"] = is_audio
        session["cancelled"] = False

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو عملیات", callback_data="cancel_op")]])
        await query.edit_message_text(
            "⏳ **در حال اسکن کیفیت‌ها و محاسبه حجم...**\nلطفاً چند لحظه صبر کنید.",
            reply_markup=cancel_kb,
            parse_mode="Markdown"
        )

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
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
            seen = set()

            if is_audio:
                for abr, label in [(128, "128kbps MP3"), (192, "192kbps MP3"), (320, "320kbps MP3")]:
                    fid = f"a{abr}"
                    session["formats"][fid] = {"label": label, "height": abr, "ext": "mp3"}
                    raw_buttons.append(InlineKeyboardButton(f"🎧 {label}", callback_data=f"dl_{fid}"))
            else:
                heights = sorted(list({f.get("height") for f in formats if f.get("height") and f.get("vcodec") != "none"}))
                valid_heights = [h for h in heights if h in (144, 240, 360, 480, 720, 1080)]
                if not valid_heights:
                    valid_heights = [360, 720]

                if not valid_heights:
                    valid_heights = [360, 720]

                for h in valid_heights:
                    approx_sz = "نامشخص"
                    for f in formats:
                        if f.get("height") == h and (f.get("filesize") or f.get("filesize_approx")):
                            approx_sz = format_size(f.get("filesize") or f.get("filesize_approx"))
                            break
                    fid = f"v{h}"
                    badge = get_quality_badge(h)
                    session["formats"][fid] = {"label": f"{h}p MP4", "height": h, "ext": "mp4"}
                    btn_text = f"{badge} • {approx_sz}" if approx_sz != "نامشخص" else badge
                    raw_buttons.append(InlineKeyboardButton(btn_text, callback_data=f"dl_{fid}"))

            keyboard = [raw_buttons[i:i+2] for i in range(0, len(raw_buttons), 2)]
            keyboard.append([
                InlineKeyboardButton("🔙 بازگشت", callback_data="back_to_mode"),
                InlineKeyboardButton("❌ لغو", callback_data="cancel_op")
            ])

            await query.edit_message_text(
                f"🎬 **{title}**\n\n📊 **کیفیت مورد نظر خود را انتخاب کنید:**",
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

        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ لغو", callback_data="cancel_op")]])
        ext_type = fmt["ext"].upper()
        await query.edit_message_text(
            f"⚙️ **در حال دانلود، ترکیب با FFmpeg و ساخت لینک {ext_type}...**\nلطفاً چند لحظه صبر کنید.",
            reply_markup=cancel_kb,
            parse_mode="Markdown"
        )

        file_id = uuid.uuid4().hex[:10]
        clean_title = clean_filename(session.get("title", "Video"))
        final_filename = f"{clean_title}.{fmt['ext']}"
        out_template = os.path.join(DOWNLOAD_DIR, f"{file_id}.%(ext)s")
        final_path = os.path.join(DOWNLOAD_DIR, f"{file_id}.{fmt['ext']}")

        if session.get("is_audio"):
            ydl_dl_opts = {
                "format": "bestaudio/best",
                "outtmpl": out_template,
                "cookiefile": "cookies.txt" if os.path.exists("cookies.txt") else None,
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": str(fmt["height"]),
                }],
                "quiet": True
            }
        else:
            h = fmt["height"]
            ydl_dl_opts = {
                "format": f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best",
                "merge_output_format": "mp4",
                "outtmpl": out_template,
                "cookiefile": "cookies.txt" if os.path.exists("cookies.txt") else None,
                "quiet": True
            }

        try:
            loop = asyncio.get_running_loop()
            def download_and_merge():
                with yt_dlp.YoutubeDL(ydl_dl_opts) as ydl:
                    ydl.download([session["url"]])

            await loop.run_in_executor(None, download_and_merge)

                  if session.get("cancelled"):
                if os.path.exists(final_path):
                    os.remove(final_path)
                return

            if not os.path.exists(final_path):
                await query.edit_message_text("❌ خطا در پردازش فایل نهایی با FFmpeg.")
                return

            real_size = format_size(os.path.getsize(final_path))
            file_registry[file_id] = {"path": final_path, "filename": final_filename}

            encoded_filename = urllib.parse.quote(final_filename)
            base_tunnel = TUNNEL_URL if TUNNEL_URL else "https://trycloudflare.com"
            direct_link = f"{base_tunnel}/dl/{file_id}/{encoded_filename}"

            final_text = (
                f"🚀 **لینک دانلود مستقیم آماده شد!**\n\n"
                f"📁 **اسمش:** `{final_filename}`\n"
                f"🎞 **کیفیت و حجمش:** `{fmt['label']} ({real_size})`\n\n"
                f"🔗 **لینک مستقیم (آماده برای IDM / ADM):**\n"
                f"{direct_link}"
            )
            await query.edit_message_text(final_text, parse_mode="Markdown", disable_web_page_preview=True)

        except Exception as e:
            await query.edit_message_text(f"❌ **خطا هنگام دانلود و پردازش:**\n`{str(e)[:220]}`", parse_mode="Markdown")

async def post_init(application):
    await start_web_server()
    asyncio.create_task(start_cloudflare_tunnel())

if __name__ == '__main__':
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_link))
    app.add_handler(CallbackQueryHandler(handle_callbacks))
    app.run_polling(drop_pending_updates=True)


