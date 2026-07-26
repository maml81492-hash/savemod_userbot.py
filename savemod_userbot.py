import asyncio
import json
import os
import sqlite3
import shutil
from datetime import datetime
from telethon import TelegramClient, events, types
from telethon.tl.functions.messages import GetHistoryRequest, SetBotCommandsRequest
from telethon.tl.types import BotCommand, MessageEntityMentionName

# === КОНФИГУРАЦИЯ ===
API_ID = 1234567  # ваш API_ID
API_HASH = "your_api_hash"
PHONE_NUMBER = "+79001234567"  # ваш номер телефона

WORK_DIR = "savemod_userbot"
os.makedirs(WORK_DIR, exist_ok=True)
DB_PATH = os.path.join(WORK_DIR, "savemod.db")
CONFIG_PATH = os.path.join(WORK_DIR, "userbot_config.json")

# === ЗАГРУЗКА/СОЗДАНИЕ КОНФИГА ===
if os.path.exists(CONFIG_PATH):
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)
else:
    config = {
        "source_bot": "@savemod",
        "log_channel": None,  # ID канала для логов (опционально)
        "welcome_message": "Добро пожаловать! Я — модератор @savemod (копия в вашем аккаунте).",
        "ban_timeout": 3600,
        "max_warns": 3,
        "auto_moderate": True  # автоматическая модерация новых участников
    }
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

# === ИНИЦИАЛИЗАЦИЯ БАЗЫ ДАННЫХ ===
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    ban_status INTEGER DEFAULT 0,
                    mute_status INTEGER DEFAULT 0,
                    warns INTEGER DEFAULT 0,
                    join_date TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS banned_words (
                    word TEXT PRIMARY KEY
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS whitelist (
                    user_id INTEGER PRIMARY KEY
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )''')
    # Настройки по умолчанию
    default_settings = {
        "welcome_message": config["welcome_message"],
        "ban_timeout": str(config["ban_timeout"]),
        "max_warns": str(config["max_warns"]),
        "log_channel": config["log_channel"] or ""
    }
    for k, v in default_settings.items():
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
    conn.commit()
    conn.close()

init_db()

# === ЗАГРУЗКА СТРУКТУРЫ ИСХОДНОГО БОТА (если уже сканировали) ===
STRUCTURE_FILE = os.path.join(WORK_DIR, "savemod_full.json")
if os.path.exists(STRUCTURE_FILE):
    with open(STRUCTURE_FILE, "r", encoding="utf-8") as f:
        structure = json.load(f)
else:
    structure = {
        "commands": [
            {"command": "start", "description": "Запуск бота"},
            {"command": "ban", "description": "Забанить пользователя"},
            {"command": "unban", "description": "Разбанить"},
            {"command": "mute", "description": "Замутить"},
            {"command": "unmute", "description": "Размутить"},
            {"command": "warn", "description": "Выдать предупреждение"},
            {"command": "stats", "description": "Статистика"},
            {"command": "settings", "description": "Настройки"},
            {"command": "help", "description": "Помощь"},
            {"command": "addword", "description": "Добавить слово в чёрный список"},
            {"command": "delword", "description": "Удалить слово из чёрного списка"},
            {"command": "whitelist", "description": "Добавить в белый список"},
            {"command": "unwhitelist", "description": "Удалить из белого списка"}
        ],
        "text_templates": []
    }

# === ОСНОВНОЙ КЛАСС ЮЗЕРБОТА ===
class UserBotModerator:
    def __init__(self, client):
        self.client = client
        self.db = DB_PATH
        self.me = None
    
    async def start(self):
        self.me = await self.client.get_me()
        print(f"[FUF] Юзербот запущен от имени {self.me.first_name} (@{self.me.username})")
    
    # === ОБРАБОТЧИКИ КОМАНД (через личные сообщения) ===
    @staticmethod
    def is_admin(sender_id):
        # Здесь можно задать список админов (по умолчанию — только владелец аккаунта)
        # Расширяется: можно добавить список ID из конфига
        return True  # в данном случае все команды доступны владельцу аккаунта
    
    async def cmd_start(self, event):
        user = await event.get_sender()
        conn = sqlite3.connect(self.db)
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO users (user_id, username, first_name, join_date) VALUES (?, ?, ?, ?)",
                  (user.id, user.username or "", user.first_name or "", datetime.now().isoformat()))
        conn.commit()
        conn.close()
        await event.respond("✅ Бот-модератор @savemod активирован в вашем аккаунте. Используйте /help для списка команд.")
    
    async def cmd_ban(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("UPDATE users SET ban_status = 1 WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
            await event.respond(f"🚫 Пользователь {target_id} забанен.")
            # Дополнительно: кик из всех общих групп (опционально)
            async for dialog in self.client.iter_dialogs():
                if dialog.is_group and dialog.entity:
                    try:
                        await self.client.kick_participant(dialog.entity, target_id)
                    except:
                        pass
        else:
            await event.respond("❌ Ответьте на сообщение пользователя для бана.")
    
    async def cmd_unban(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("UPDATE users SET ban_status = 0 WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
            await event.respond(f"✅ Пользователь {target_id} разбанен.")
    
    async def cmd_mute(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("UPDATE users SET mute_status = 1 WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
            await event.respond(f"🔇 Пользователь {target_id} замучен (не может писать в группах).")
    
    async def cmd_unmute(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("UPDATE users SET mute_status = 0 WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
            await event.respond(f"🔊 Пользователь {target_id} размучен.")
    
    async def cmd_warn(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("UPDATE users SET warns = warns + 1 WHERE user_id = ?", (target_id,))
            c.execute("SELECT warns FROM users WHERE user_id = ?", (target_id,))
            warns = c.fetchone()[0]
            # Автобан при превышении лимита
            max_warns = int(config["max_warns"])
            if warns >= max_warns:
                c.execute("UPDATE users SET ban_status = 1 WHERE user_id = ?", (target_id,))
                await event.respond(f"⚠️ Пользователь {target_id} получил {warns}/{max_warns} предупреждений и был автоматически забанен.")
            else:
                await event.respond(f"⚠️ Предупреждение {warns}/{max_warns} пользователю {target_id}.")
            conn.commit()
            conn.close()
    
    async def cmd_stats(self, event):
        conn = sqlite3.connect(self.db)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        total = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM users WHERE ban_status = 1")
        banned = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM users WHERE mute_status = 1")
        muted = c.fetchone()[0]
        conn.close()
        await event.respond(f"📊 Статистика модерации:\n👥 Всего: {total}\n🚫 Забанено: {banned}\n🔇 Замучено: {muted}")
    
    async def cmd_settings(self, event):
        conn = sqlite3.connect(self.db)
        c = conn.cursor()
        c.execute("SELECT key, value FROM settings")
        rows = c.fetchall()
        conn.close()
        text = "⚙️ Настройки:\n" + "\n".join([f"• {k}: {v}" for k, v in rows])
        await event.respond(text)
    
    async def cmd_help(self, event):
        text = "📋 Команды модератора (клон @savemod):\n\n"
        for cmd in structure["commands"]:
            text += f"/{cmd['command']} — {cmd['description']}\n"
        text += "\n💡 Для бана/мута/варна — отвечайте на сообщение пользователя."
        await event.respond(text)
    
    async def cmd_addword(self, event):
        args = event.text.split(maxsplit=1)
        if len(args) < 2:
            await event.respond("❌ Укажите слово: /addword слово")
            return
        word = args[1].lower()
        conn = sqlite3.connect(self.db)
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO banned_words (word) VALUES (?)", (word,))
        conn.commit()
        conn.close()
        await event.respond(f"✅ Слово '{word}' добавлено в чёрный список.")
    
    async def cmd_delword(self, event):
        args = event.text.split(maxsplit=1)
        if len(args) < 2:
            await event.respond("❌ Укажите слово: /delword слово")
            return
        word = args[1].lower()
        conn = sqlite3.connect(self.db)
        c = conn.cursor()
        c.execute("DELETE FROM banned_words WHERE word = ?", (word,))
        conn.commit()
        conn.close()
        await event.respond(f"🗑️ Слово '{word}' удалено из чёрного списка.")
    
    async def cmd_whitelist(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("INSERT OR IGNORE INTO whitelist (user_id) VALUES (?)", (target_id,))
            conn.commit()
            conn.close()
            await event.respond(f"✅ Пользователь {target_id} добавлен в белый список (игнорируется модерацией).")
    
    async def cmd_unwhitelist(self, event):
        reply = await event.get_reply_message()
        if reply and reply.sender_id:
            target_id = reply.sender_id
            conn = sqlite3.connect(self.db)
            c = conn.cursor()
            c.execute("DELETE FROM whitelist WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
            await event.respond(f"🗑️ Пользователь {target_id} удалён из белого списка.")
    
    # === АВТОМАТИЧЕСКАЯ МОДЕРАЦИЯ В ГРУППАХ ===
    async def auto_moderate(self, event):
        if not config["auto_moderate"]:
            return
        if not event.is_group:
            return
        sender = await event.get_sender()
        if not sender:
            return
        
        # Проверка белого списка
        conn = sqlite3.connect(self.db)
        c = conn.cursor()
        c.execute("SELECT user_id FROM whitelist WHERE user_id = ?", (sender.id,))
        if c.fetchone():
            conn.close()
            return
        
        # Проверка бана
        c.execute("SELECT ban_status FROM users WHERE user_id = ?", (sender.id,))
        row = c.fetchone()
        if row and row[0] == 1:
            await self.client.kick_participant(event.chat, sender.id)
            conn.close()
            await event.respond(f"🚫 {sender.first_name} удалён (в бане).")
            return
        
        # Проверка мута
        c.execute("SELECT mute_status FROM users WHERE user_id = ?", (sender.id,))
        row = c.fetchone()
        if row and row[0] == 1:
            await event.delete()
            conn.close()
            await event.respond(f"🔇 {sender.first_name}, вы в муте. Писать нельзя.")
            return
        
        # Проверка на запрещённые слова
        if event.text:
            text_lower = event.text.lower()
            c.execute("SELECT word FROM banned_words")
            banned_words = [row[0] for row in c.fetchall()]
            for word in banned_words:
                if word in text_lower:
                    await event.delete()
                    await event.respond(f"⚠️ {sender.first_name}, использовано запрещённое слово: {word}")
                    conn.close()
                    return
        
        conn.close()
    
    # === РЕГИСТРАЦИЯ ВСЕХ ОБРАБОТЧИКОВ ===
    def register_handlers(self):
        # Команды в личных сообщениях
        @self.client.on(events.NewMessage(pattern='/start', incoming=True))
        async def start_h(event):
            if event.is_private:
                await self.cmd_start(event)
        
        @self.client.on(events.NewMessage(pattern='/ban', incoming=True))
        async def ban_h(event):
            if event.is_private:
                await self.cmd_ban(event)
        
        @self.client.on(events.NewMessage(pattern='/unban', incoming=True))
        async def unban_h(event):
            if event.is_private:
                await self.cmd_unban(event)
        
        @self.client.on(events.NewMessage(pattern='/mute', incoming=True))
        async def mute_h(event):
            if event.is_private:
                await self.cmd_mute(event)
        
        @self.client.on(events.NewMessage(pattern='/unmute', incoming=True))
        async def unmute_h(event):
            if event.is_private:
                await self.cmd_unmute(event)
        
        @self.client.on(events.NewMessage(pattern='/warn', incoming=True))
        async def warn_h(event):
            if event.is_private:
                await self.cmd_warn(event)
        
        @self.client.on(events.NewMessage(pattern='/stats', incoming=True))
        async def stats_h(event):
            if event.is_private:
                await self.cmd_stats(event)
        
        @self.client.on(events.NewMessage(pattern='/settings', incoming=True))
        async def settings_h(event):
            if event.is_private:
                await self.cmd_settings(event)
        
        @self.client.on(events.NewMessage(pattern='/help', incoming=True))
        async def help_h(event):
            if event.is_private:
                await self.cmd_help(event)
        
        @self.client.on(events.NewMessage(pattern='/addword', incoming=True))
        async def addword_h(event):
            if event.is_private:
                await self.cmd_addword(event)
        
        @self.client.on(events.NewMessage(pattern='/delword', incoming=True))
        async def delword_h(event):
            if event.is_private:
                await self.cmd_delword(event)
        
        @self.client.on(events.NewMessage(pattern='/whitelist', incoming=True))
        async def whitelist_h(event):
            if event.is_private:
                await self.cmd_whitelist(event)
        
        @self.client.on(events.NewMessage(pattern='/unwhitelist', incoming=True))
        async def unwhitelist_h(event):
            if event.is_private:
                await self.cmd_unwhitelist(event)
        
        # Автоматическая модерация в группах
        @self.client.on(events.NewMessage(incoming=True))
        async def auto_mod_h(event):
            await self.auto_moderate(event)
        
        # Обработка новых участников (приветствие)
        @self.client.on(events.ChatAction)
        async def welcome_handler(event):
            if event.user_joined and event.chat:
                conn = sqlite3.connect(self.db)
                c = conn.cursor()
                c.execute("SELECT value FROM settings WHERE key = 'welcome_message'")
                row = c.fetchone()
                welcome_msg = row[0] if row else config["welcome_message"]
                conn.close()
                await event.respond(welcome_msg)

# === ЗАПУСК ЮЗЕРБОТА ===
async def main():
    client = TelegramClient("userbot_session", API_ID, API_HASH)
    await client.start(phone=PHONE_NUMBER)
    
    moderator = UserBotModerator(client)
    await moderator.start()
    moderator.register_handlers()
    
    print("[FUF] Юзербот @savemod успешно развёрнут в вашем аккаунте!")
    print("[FUF] Все команды доступны в личных сообщениях с самим собой (ваш аккаунт).")
    print("[FUF] Автоматическая модерация включена во всех группах, где вы состоите.")
    
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())