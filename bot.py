import telebot
import sqlite3
import time
from datetime import datetime
from collections import defaultdict, deque
import openai
from flask import Flask
from threading import Thread

# 🔑 مفاتيح
BOT_TOKEN = "8271245164:AAEiIgufDalGGs7mvtX3tx7lo55cMVXJ_hk"
OPENAI_API_KEY = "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"
ADMIN_ID = 8496168986

bot = telebot.TeleBot(BOT_TOKEN)
openai.api_key = OPENAI_API_KEY

# 📦 DB
conn = sqlite3.connect("bot.db", check_same_thread=False)
c = conn.cursor()

c.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    password TEXT,
    registered INTEGER DEFAULT 0
)
""")

c.execute("""
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    text TEXT,
    time TEXT
)
""")

c.execute("""
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    filename TEXT,
    content TEXT
)
""")

conn.commit()

# 🧠 Memory
memory = defaultdict(lambda: deque(maxlen=10))
logged_in = {}
last_time = {}

# ⛔ Anti spam
def is_spam(uid):
    now = time.time()
    if uid in last_time and now - last_time[uid] < 2:
        return True
    last_time[uid] = now
    return False

# 💾 حفظ رسائل
def save(uid, text):
    c.execute("INSERT INTO messages (user_id, text, time) VALUES (?, ?, ?)",
              (uid, text, datetime.now().isoformat()))
    conn.commit()

# 👤 تسجيل مستخدم
def register(uid, username, password):
    c.execute("INSERT OR REPLACE INTO users (user_id, username, password, registered) VALUES (?, ?, ?, 1)",
              (uid, username, password))
    conn.commit()

def is_logged(uid):
    return logged_in.get(uid, False)

# 📁 RAG (ملفات)
def search_files(uid, question):
    c.execute("SELECT content FROM files WHERE user_id=?", (uid,))
    files = c.fetchall()

    if not files:
        return ""

    context = "\n\n".join([f[0] for f in files])

    res = openai.ChatCompletion.create(
        model="gpt-3.5-turbo",
        messages=[
            {"role": "system", "content": "استخدم المعلومات للإجابة بدقة"},
            {"role": "user", "content": f"{context}\n\nسؤال: {question}"}
        ]
    )

    return res["choices"][0]["message"]["content"]

# 🧠 AI
def ask_ai(uid, text):

    file_ans = search_files(uid, text)
    if file_ans:
        return file_ans

    msgs = [{"role": "system", "content": "أنت مساعد ذكي جداً"}]

    for m in memory[uid]:
        msgs.append({"role": "user", "content": m})

    msgs.append({"role": "user", "content": text})

    res = openai.ChatCompletion.create(
        model="gpt-3.5-turbo",
        messages=msgs,
        temperature=0.7
    )

    return res["choices"][0]["message"]["content"]

# 🖼️ صورة AI
def make_image(prompt):
    img = openai.Image.create(
        prompt=prompt,
        n=1,
        size="1024x1024"
    )
    return img["data"][0]["url"]

# 👤 تسجيل
@bot.message_handler(commands=["register"])
def reg(m):
    uid = m.from_user.id
    bot.reply_to(m, "👤 اسم المستخدم:")
    bot.register_next_step_handler(m, get_pass, uid)

def get_pass(m, uid):
    username = m.text
    bot.reply_to(m, "🔐 كلمة المرور:")
    bot.register_next_step_handler(m, save_user, uid, username)

def save_user(m, uid, username):
    password = m.text
    register(uid, username, password)
    bot.reply_to(m, "✅ تم التسجيل")

# 🔑 Login
@bot.message_handler(commands=["login"])
def login(m):
    uid = m.from_user.id
    bot.reply_to(m, "👤 اسم المستخدم:")
    bot.register_next_step_handler(m, check, uid)

def check(m, uid):
    username = m.text
    bot.reply_to(m, "🔐 كلمة المرور:")
    bot.register_next_step_handler(m, verify, uid, username)

def verify(m, uid, username):
    password = m.text
    c.execute("SELECT * FROM users WHERE user_id=? AND username=? AND password=?",
              (uid, username, password))

    if c.fetchone():
        logged_in[uid] = True
        bot.reply_to(m, "✅ دخول ناجح")
    else:
        bot.reply_to(m, "❌ خطأ")

# 📁 رفع ملفات
@bot.message_handler(content_types=['document'])
def file(m):
    file_info = bot.get_file(m.document.file_id)
    data = bot.download_file(file_info.file_path)

    content = data.decode("utf-8", errors="ignore")

    c.execute("INSERT INTO files (user_id, filename, content) VALUES (?, ?, ?)",
              (m.from_user.id, m.document.file_name, content))
    conn.commit()

    bot.reply_to(m, "📁 تم حفظ الملف")

# 🖼️ صورة
@bot.message_handler(func=lambda m: m.text and m.text.startswith("/image"))
def image(m):
    if not is_logged(m.from_user.id):
        bot.reply_to(m, "🔐 سجل دخول")
        return

    url = make_image(m.text.replace("/image", ""))
    bot.reply_to(m, "🖼️ " + url)

# 👑 Admin
@bot.message_handler(commands=["admin"])
def admin(m):
    if m.from_user.id != ADMIN_ID:
        return

    c.execute("SELECT COUNT(*) FROM messages")
    msgs = c.fetchone()[0]

    c.execute("SELECT COUNT(DISTINCT user_id) FROM messages")
    users = c.fetchone()[0]

    bot.reply_to(m, f"""
👑 Admin Panel

👤 Users: {users}
💬 Messages: {msgs}
""")

# 🌐 Dashboard
app = Flask(__name__)

@app.route("/")
def home():
    c.execute("SELECT COUNT(*) FROM users")
    users = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM messages")
    msgs = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM files")
    files = c.fetchone()[0]

    return f"""
    <h1>🤖 AI BOT</h1>
    <p>Users: {users}</p>
    <p>Messages: {msgs}</p>
    <p>Files: {files}</p>
    """

def run_web():
    app.run(host="0.0.0.0", port=5000)

# 🤖 Main
@bot.message_handler(func=lambda m: True)
def handle(m):
    uid = m.from_user.id
    text = m.text

    if is_spam(uid):
        bot.reply_to(m, "⛔ سبام")
        return

    if not is_logged(uid):
        bot.reply_to(m, "🔐 سجل دخول /login")
        return

    memory[uid].append(text)

    try:
        reply = ask_ai(uid, text)
        memory[uid].append(reply)
        bot.reply_to(m, reply)
    except:
        bot.reply_to(m, "❌ خطأ")

# 🚀 تشغيل
print("BOT RUNNING")

Thread(target=run_web).start()
bot.infinity_polling()