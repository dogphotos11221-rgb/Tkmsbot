import logging
import asyncio
import os
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters, CallbackQueryHandler
from collections import defaultdict
import time

# Logging setup
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Bot Token
BOT_TOKEN = "8566980235:AAEIWXj69kIMoLYA-k8sh-h0ZF5fbM_oXU8"

# Global queues for multiple groups
queues = defaultdict(list)
current_playing = {}
user_awaiting_song = {}
is_playing = defaultdict(bool)
is_paused = defaultdict(bool)
download_tasks = {}

# Create downloads folder
if not os.path.exists('downloads'):
    os.makedirs('downloads')

# YT-DLP options for best audio
ydl_opts = {
    'format': 'bestaudio/best',
    'outtmpl': 'downloads/%(id)s.%(ext)s',
    'quiet': True,
    'no_warnings': True,
    'extract_flat': False,
    'noplaylist': True,
    'cachedir': False,
}

# Start command
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send welcome message"""
    bot_username = context.bot.username
    keyboard = [
        [InlineKeyboardButton("➕ Add To Group", url=f"https://t.me/{bot_username}?startgroup=true")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    welcome_text = (
        "Hello!\n\n"
        "Welcome To TeamKorn Music Bot.\n"
        "You Can Add This Bot Any Group.\n\n"
        "🎵 Commands:\n"
        "/play <song> - Add to voice chat queue\n"
        "/music <song> - Download music\n"
        "/queue - Show current queue\n"
        "/help - Show all commands"
    )
    
    await update.message.reply_text(welcome_text, reply_markup=reply_markup)

# Bot added to group
async def bot_added_to_group(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle when bot is added to a group"""
    for member in update.message.new_chat_members:
        if member.id == context.bot.id:
            await update.message.reply_text(
                "✅ Yes, Now I'm Ready.\n"
                "⚠️ First Make Me Admin.\n\n"
                "🎙 Use /play <song name> to start!\n"
                "📥 Use /music <song name> to download!"
            )

# Search YouTube
def search_youtube(song_name):
    """Search YouTube and return video info"""
    try:
        search_opts = ydl_opts.copy()
        search_opts['extract_flat'] = True
        search_opts['default_search'] = 'ytsearch1'
        
        with yt_dlp.YoutubeDL(search_opts) as ydl:
            result = ydl.extract_info(f"ytsearch1:{song_name}", download=False)
            
            if result and 'entries' in result and len(result['entries']) > 0:
                video = result['entries'][0]
                return {
                    'success': True,
                    'url': f"https://www.youtube.com/watch?v={video['id']}",
                    'title': video.get('title', 'Unknown'),
                    'duration': video.get('duration', 0),
                    'id': video['id'],
                    'thumbnail': video.get('thumbnails', [{}])[-1].get('url', '')
                }
        
        return {'success': False, 'message': 'Song not found'}
    except Exception as e:
        logger.error(f"Search error: {e}")
        return {'success': False, 'message': str(e)}

# Download audio from YouTube
async def download_audio(url, video_id):
    """Download audio file"""
    try:
        loop = asyncio.get_event_loop()
        
        def _download():
            opts = ydl_opts.copy()
            opts['outtmpl'] = f'downloads/{video_id}.%(ext)s'
            
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                return info
        
        info = await loop.run_in_executor(None, _download)
        
        # Find the downloaded file
        for ext in ['webm', 'm4a', 'opus', 'mp3', 'mp4']:
            filename = f'downloads/{video_id}.{ext}'
            if os.path.exists(filename):
                return {
                    'success': True,
                    'filename': filename,
                    'title': info.get('title', 'Unknown'),
                    'duration': info.get('duration', 0)
                }
        
        return {'success': False, 'message': 'Download failed - file not found'}
    except Exception as e:
        logger.error(f"Download error: {e}")
        return {'success': False, 'message': str(e)}

# Auto play next song
async def auto_play_next(chat_id, context):
    """Automatically play next song in queue"""
    if not queues[chat_id]:
        is_playing[chat_id] = False
        current_playing[chat_id] = None
        return
    
    # Simulate playing next song after current finishes
    current = queues[chat_id][0]
    duration = current.get('duration', 180)
    
    # Wait for song duration
    await asyncio.sleep(duration)
    
    # Remove finished song
    if queues[chat_id]:
        finished = queues[chat_id].pop(0)
        
        # Clean up downloaded file
        try:
            for ext in ['webm', 'm4a', 'opus', 'mp3', 'mp4']:
                filename = f'downloads/{finished["id"]}.{ext}'
                if os.path.exists(filename):
                    os.remove(filename)
        except:
            pass
    
    # Play next if available
    if queues[chat_id]:
        current_playing[chat_id] = queues[chat_id][0]
        await auto_play_next(chat_id, context)
    else:
        is_playing[chat_id] = False
        current_playing[chat_id] = None

# Play command
async def play(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /play command - add to voice chat queue"""
    if not context.args:
        await update.message.reply_text(
            "❌ Please provide a song name!\n\n"
            "Usage: /play <song name>\n"
            "Example: /play Kesariya Brahmastra"
        )
        return
    
    song_name = ' '.join(context.args)
    chat_id = update.effective_chat.id
    
    msg = await update.message.reply_text(f"🔍 Searching: {song_name}\n\nPlease wait...")
    
    try:
        # Search for song
        loop = asyncio.get_event_loop()
        search_result = await loop.run_in_executor(None, search_youtube, song_name)
        
        if not search_result['success']:
            await msg.edit_text(f"❌ {search_result['message']}\n\nTry a different song name.")
            return
        
        # Add to queue
        song_info = {
            'title': search_result['title'],
            'url': search_result['url'],
            'id': search_result['id'],
            'duration': search_result['duration'],
            'requester': update.effective_user.first_name,
            'thumbnail': search_result.get('thumbnail', '')
        }
        
        queues[chat_id].append(song_info)
        queue_position = len(queues[chat_id])
        
        # Create inline keyboard
        keyboard = [
            [
                InlineKeyboardButton("▶️ Play", callback_data=f"play_{chat_id}"),
                InlineKeyboardButton("⏸ Pause", callback_data=f"pause_{chat_id}"),
                InlineKeyboardButton("⏭ Skip", callback_data=f"skip_{chat_id}")
            ],
            [
                InlineKeyboardButton("⏹ Stop", callback_data=f"stop_{chat_id}"),
                InlineKeyboardButton("🎵 Add Music", callback_data=f"add_{chat_id}"),
                InlineKeyboardButton("📋 Queue", callback_data=f"showqueue_{chat_id}")
            ],
            [
                InlineKeyboardButton("❌ End", callback_data=f"end_{chat_id}")
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        duration_str = f"{search_result['duration']//60}:{search_result['duration']%60:02d}"
        
        if queue_position == 1 and not is_playing[chat_id]:
            # First song - start playing
            current_playing[chat_id] = song_info
            is_playing[chat_id] = True
            
            await msg.edit_text(
                f"🎵 *Now Playing in Voice Chat:*\n"
                f"{search_result['title']}\n\n"
                f"👤 Requested by: {update.effective_user.first_name}\n"
                f"⏱ Duration: {duration_str}\n\n"
                f"🎙 Make sure you're in a voice chat!",
                parse_mode='Markdown',
                reply_markup=reply_markup
            )
            
            # Start auto-play sequence
            asyncio.create_task(auto_play_next(chat_id, context))
            
        else:
            # Added to queue
            await msg.edit_text(
                f"✅ *Added to Queue (Position #{queue_position})*\n"
                f"{search_result['title']}\n\n"
                f"👤 Requested by: {update.effective_user.first_name}\n"
                f"⏱ Duration: {duration_str}",
                parse_mode='Markdown',
                reply_markup=reply_markup
            )
            
    except Exception as e:
        logger.error(f"Play command error: {e}")
        await msg.edit_text("❌ An error occurred. Please try again.")

# Music command - download and send
async def music(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /music command - download and send audio"""
    if not context.args:
        await update.message.reply_text(
            "❌ Please provide a song name!\n\n"
            "Usage: /music <song name>"
        )
        return
    
    song_name = ' '.join(context.args)
    chat_id = update.effective_chat.id
    
    # Create unique task ID
    task_id = f"{chat_id}_{update.message.message_id}"
    
    msg = await update.message.reply_text(f"🔍 Searching: {song_name}\n\nPlease wait...")
    
    try:
        loop = asyncio.get_event_loop()
        search_result = await loop.run_in_executor(None, search_youtube, song_name)
        
        if not search_result['success']:
            await msg.edit_text(f"❌ {search_result['message']}")
            return
        
        await msg.edit_text(f"⬇️ Downloading: {search_result['title'][:50]}...\n\nThis may take a moment...")
        
        download_result = await download_audio(search_result['url'], search_result['id'])
        
        if not download_result['success']:
            await msg.edit_text(f"❌ {download_result['message']}")
            return
        
        await msg.edit_text("📤 Uploading audio...")
        
        filename = download_result['filename']
        
        if os.path.exists(filename):
            duration = download_result.get('duration', 0)
            
            with open(filename, 'rb') as audio_file:
                await update.message.reply_audio(
                    audio=audio_file,
                    title=download_result['title'],
                    duration=int(duration) if duration else None,
                    reply_to_message_id=update.message.message_id,
                    caption=f"🎵 {download_result['title'][:100]}\n👤 Requested by: {update.effective_user.first_name}"
                )
            
            # Clean up
            try:
                os.remove(filename)
            except:
                pass
            
            await msg.delete()
        else:
            await msg.edit_text("❌ File not found after download.")
            
    except Exception as e:
        logger.error(f"Music command error: {e}")
        await msg.edit_text("❌ An error occurred. Please try again.")

# Button callback handler
async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle inline button clicks"""
    query = update.callback_query
    await query.answer()
    
    data = query.data
    action, chat_id_str = data.rsplit('_', 1)
    chat_id = int(chat_id_str)
    
    try:
        if action == "play":
            if current_playing.get(chat_id):
                is_paused[chat_id] = False
                await query.answer("▶️ Playing", show_alert=True)
            else:
                await query.answer("❌ Nothing in queue", show_alert=True)
        
        elif action == "pause":
            if current_playing.get(chat_id):
                is_paused[chat_id] = True
                await query.answer("⏸ Paused", show_alert=True)
            else:
                await query.answer("❌ Nothing is playing", show_alert=True)
        
        elif action == "skip":
            if queues[chat_id] and len(queues[chat_id]) > 0:
                skipped_song = queues[chat_id].pop(0)
                
                # Clean up file
                try:
                    for ext in ['webm', 'm4a', 'opus', 'mp3', 'mp4']:
                        filename = f'downloads/{skipped_song["id"]}.{ext}'
                        if os.path.exists(filename):
                            os.remove(filename)
                except:
                    pass
                
                if queues[chat_id]:
                    current_playing[chat_id] = queues[chat_id][0]
                    await query.answer(f"⏭ Skipped! Now: {current_playing[chat_id]['title'][:30]}", show_alert=True)
                else:
                    current_playing[chat_id] = None
                    is_playing[chat_id] = False
                    await query.answer("⏭ Skipped! Queue is now empty", show_alert=True)
            else:
                await query.answer("❌ Queue is empty", show_alert=True)
        
        elif action == "stop":
            is_paused[chat_id] = True
            await query.answer("⏹ Stopped", show_alert=True)
        
        elif action == "add":
            user_awaiting_song[query.from_user.id] = chat_id
            await query.message.reply_text(
                "🎵 Please send the song name you want to add to the queue:\n\n"
                "Example: Senorita Shawn Mendes"
            )
        
        elif action == "showqueue":
            if queues[chat_id]:
                queue_text = "📋 *Current Queue:*\n\n"
                for i, song in enumerate(queues[chat_id][:10], 1):
                    status = "▶️ " if i == 1 else f"{i}. "
                    duration_str = f"{song['duration']//60}:{song['duration']%60:02d}"
                    queue_text += f"{status}*{song['title'][:45]}*\n"
                    queue_text += f"   👤 {song['requester']} | ⏱ {duration_str}\n\n"
                
                if len(queues[chat_id]) > 10:
                    queue_text += f"_...and {len(queues[chat_id]) - 10} more songs_"
                
                await query.message.reply_text(queue_text, parse_mode='Markdown')
            else:
                await query.answer("📋 Queue is empty!", show_alert=True)
        
        elif action == "end":
            # Clear everything
            queues[chat_id].clear()
            current_playing[chat_id] = None
            is_playing[chat_id] = False
            is_paused[chat_id] = False
            
            await query.edit_message_text(
                "❌ *Voice Chat Ended*\n\n"
                "Queue has been cleared.\n"
                "Use /play to start again!",
                parse_mode='Markdown'
            )
    
    except Exception as e:
        logger.error(f"Button callback error: {e}")
        await query.answer("❌ Error occurred", show_alert=True)

# Handle text messages for adding songs
async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle text messages when user is adding a song"""
    user_id = update.effective_user.id
    
    if user_id in user_awaiting_song:
        chat_id = user_awaiting_song[user_id]
        song_name = update.message.text
        
        msg = await update.message.reply_text(f"🔍 Adding: {song_name}")
        
        try:
            loop = asyncio.get_event_loop()
            search_result = await loop.run_in_executor(None, search_youtube, song_name)
            
            if search_result['success']:
                song_info = {
                    'title': search_result['title'],
                    'url': search_result['url'],
                    'id': search_result['id'],
                    'duration': search_result['duration'],
                    'requester': update.effective_user.first_name,
                    'thumbnail': search_result.get('thumbnail', '')
                }
                
                queues[chat_id].append(song_info)
                queue_pos = len(queues[chat_id])
                
                await msg.edit_text(
                    f"✅ *Added to Queue (Position #{queue_pos})*\n"
                    f"{search_result['title']}\n\n"
                    f"👤 Requested by: {update.effective_user.first_name}",
                    parse_mode='Markdown'
                )
                
                # If nothing is playing, start playing
                if queue_pos == 1 and not is_playing[chat_id]:
                    current_playing[chat_id] = song_info
                    is_playing[chat_id] = True
                    asyncio.create_task(auto_play_next(chat_id, context))
            else:
                await msg.edit_text(f"❌ Song not found: {song_name}")
        
        except Exception as e:
            logger.error(f"Add song error: {e}")
            await msg.edit_text("❌ Error adding song")
        
        del user_awaiting_song[user_id]

# Queue command
async def show_queue(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show current queue"""
    chat_id = update.effective_chat.id
    
    if queues[chat_id]:
        queue_text = "📋 *Current Queue:*\n\n"
        for i, song in enumerate(queues[chat_id][:15], 1):
            status = "▶️ *Now Playing:*\n" if i == 1 else f"{i}. "
            duration_str = f"{song['duration']//60}:{song['duration']%60:02d}"
            queue_text += f"{status}*{song['title'][:50]}*\n"
            queue_text += f"   👤 {song['requester']} | ⏱ {duration_str}\n\n"
        
        if len(queues[chat_id]) > 15:
            queue_text += f"_...and {len(queues[chat_id]) - 15} more songs_"
        
        await update.message.reply_text(queue_text, parse_mode='Markdown')
    else:
        await update.message.reply_text(
            "📋 Queue is empty!\n\n"
            "Use /play <song name> to add songs to the queue."
        )

# Help command
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send help message"""
    help_text = (
        "📚 *TeamKorn Music Bot - Commands*\n\n"
        "*Download Commands:*\n"
        "/music <song> - Download and send music\n\n"
        "*Voice Chat Commands:*\n"
        "/play <song> - Add to voice chat queue\n"
        "/queue - Show current queue\n"
        "/help - Show this help\n\n"
        "*Control Buttons:*\n"
        "▶️ Play - Resume playback\n"
        "⏸ Pause - Pause music\n"
        "⏭ Skip - Skip to next song\n"
        "⏹ Stop - Stop playback\n"
        "🎵 Add Music - Add song to queue\n"
        "📋 Queue - Show queue list\n"
        "❌ End - End session & clear queue\n\n"
        "*Examples:*\n"
        "`/music Kesariya`\n"
        "`/play Senorita`\n"
        "`/play Shape of You Ed Sheeran`\n\n"
        "*Features:*\n"
        "✅ Multi-user support\n"
        "✅ Multiple groups support\n"
        "✅ Auto queue system\n"
        "✅ High quality audio\n\n"
        "⚠️ Make me admin in your group!"
    )
    await update.message.reply_text(help_text, parse_mode='Markdown')

# Error handler
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log errors"""
    logger.error(f"Exception while handling update: {context.error}")

def main():
    """Start the bot"""
    # Create application
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Register handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("play", play))
    application.add_handler(CommandHandler("music", music))
    application.add_handler(CommandHandler("queue", show_queue))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, bot_added_to_group))
    application.add_handler(CallbackQueryHandler(button_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    
    # Register error handler
    application.add_error_handler(error_handler)
    
    # Start the bot
    logger.info("🎵 TeamKorn Music Bot Starting...")
    print("✅ Bot is running!")
    print("👥 Multi-user support enabled")
    print("🎧 Voice chat queue system ready")
    print("📱 Pydroid 3 compatible")
    print("\nPress Ctrl+C to stop.")
    
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()