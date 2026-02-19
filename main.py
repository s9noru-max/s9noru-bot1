import os
import logging
import asyncio
from starlette.applications import Starlette
from starlette.responses import Response, PlainTextResponse
from starlette.routing import Route
import uvicorn
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
import requests
from bs4 import BeautifulSoup

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Токен из переменных окружения
TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    logger.error("BOT_TOKEN not set!")
    # Для теста используем заглушку, но бот не будет работать без токена
    TOKEN = "dummy_token_for_testing"

# URL и порт
RENDER_URL = os.environ.get("RENDER_EXTERNAL_URL", "http://localhost")
PORT = int(os.environ.get("PORT", 10000))

logger.info(f"Starting bot on port {PORT}")
logger.info(f"Render URL: {RENDER_URL}")

# Словарь с учебниками
SUBJECTS = {
    "Русский язык": {
        "author": "Ладыженская",
        "url_template": "https://reshak.ru/ru/7/russkiy/ladyzhenskaya/nomer_{}.html"
    },
    "Алгебра": {
        "author": "Мордкович",
        "url_template": "https://reshak.ru/ru/7/algebra/mordkovich/nomer_{}.html"
    },
    "Химия": {
        "author": "Габриелян",
        "url_template": "https://reshak.ru/ru/7/chemistry/gabrielyan/nomer_{}.html"
    },
    "Геометрия": {
        "author": "Атанасян",
        "url_template": "https://reshak.ru/ru/7/geometry/atanasyan/nomer_{}.html"
    },
    "География": {
        "author": "Климанова",
        "url_template": "https://reshak.ru/ru/7/geography/klimanova/nomer_{}.html"
    }
}

# Хранилище выбранных предметов
user_subjects = {}

def get_subjects_keyboard():
    keyboard = [[subject] for subject in SUBJECTS.keys()]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_name = update.effective_user.first_name
    logger.info(f"User {user_name} started bot")
    await update.message.reply_text(
        f"👋 Привет, {user_name}!\n\nЯ бот с ГДЗ для 7 класса.\nВыбери предмет:",
        reply_markup=get_subjects_keyboard()
    )

async def handle_subject(update: Update, context: ContextTypes.DEFAULT_TYPE):
    subject = update.message.text
    if subject in SUBJECTS:
        user_id = update.effective_user.id
        user_subjects[user_id] = subject
        await update.message.reply_text(
            f"✅ Выбрано: {subject}\n"
            f"📚 Учебник: {SUBJECTS[subject]['author']}\n\n"
            f"🔢 Введи номер задания:"
        )
    else:
        await update.message.reply_text(
            "Пожалуйста, выбери предмет из списка:",
            reply_markup=get_subjects_keyboard()
        )

async def search_solution(url):
    """Функция поиска решения с использованием html.parser вместо lxml"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code == 200:
            # Используем встроенный html.parser вместо lxml
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Пробуем разные возможные классы для решения
            possible_classes = ['solution', 'answer', 'reshenie', 'otvet', 'gdz-answer', 'task-solution']
            solution_text = None
            
            for class_name in possible_classes:
                solution_div = soup.find('div', class_=class_name)
                if solution_div:
                    solution_text = solution_div.get_text(strip=True)
                    break
            
            # Если не нашли по классам, ищем по другим признакам
            if not solution_text:
                # Ищем любой div с большим количеством текста (возможно, это решение)
                all_divs = soup.find_all('div')
                for div in all_divs:
                    text = div.get_text(strip=True)
                    if len(text) > 100 and ('ответ' in text.lower() or 'решение' in text.lower()):
                        solution_text = text
                        break
            
            if solution_text:
                return solution_text[:4000]  # Ограничение Telegram
            else:
                return "❓ Решение не найдено на странице. Попробуй другой номер или проверь правильность ввода."
        else:
            return f"❌ Ошибка доступа к сайту (код: {response.status_code})"
            
    except requests.exceptions.Timeout:
        return "⏱️ Превышено время ожидания. Сайт может быть недоступен."
    except requests.exceptions.ConnectionError:
        return "🔌 Ошибка подключения. Проверь интернет."
    except Exception as e:
        logger.error(f"Ошибка парсинга: {e}")
        return f"⚠️ Произошла ошибка при поиске: {str(e)[:100]}"

async def handle_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in user_subjects:
        await update.message.reply_text(
            "Сначала выбери предмет!",
            reply_markup=get_subjects_keyboard()
        )
        return
    
    task_num = update.message.text.strip()
    if not task_num.isdigit():
        await update.message.reply_text("❌ Введи только цифры!")
        return
    
    subject = user_subjects[user_id]
    url = SUBJECTS[subject]["url_template"].format(task_num)
    
    progress = await update.message.reply_text("🔍 Ищу решение...")
    solution = await search_solution(url)
    
    await progress.delete()
    await update.message.reply_text(
        f"📚 **{subject}**\n🔢 **Номер:** {task_num}\n\n{solution}\n\nВыбери предмет:",
        reply_markup=get_subjects_keyboard(),
        parse_mode='Markdown'
    )

async def main():
    # Создаем приложение бота
    bot_app = Application.builder().token(TOKEN).updater(None).build()
    
    # Добавляем обработчики
    bot_app.add_handler(CommandHandler("start", start))
    bot_app.add_handler(MessageHandler(filters.Text(SUBJECTS.keys()), handle_subject))
    bot_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_number))
    
    # Устанавливаем webhook (только если есть RENDER_URL и это не локальный тест)
    if RENDER_URL and RENDER_URL != "http://localhost" and TOKEN != "dummy_token_for_testing":
        webhook_url = f"{RENDER_URL}/webhook"
        logger.info(f"Setting webhook to {webhook_url}")
        try:
            await bot_app.bot.set_webhook(url=webhook_url, allowed_updates=Update.ALL_TYPES)
            logger.info("Webhook set successfully")
        except Exception as e:
            logger.error(f"Failed to set webhook: {e}")
    
    # Создаем Starlette приложение
    async def webhook(request):
        try:
            data = await request.json()
            update = Update.de_json(data, bot_app.bot)
            await bot_app.process_update(update)
            return Response()
        except Exception as e:
            logger.error(f"Webhook error: {e}")
            return Response(status_code=500)
    
    async def health(request):
        return PlainTextResponse("Bot is running!")
    
    async def root(request):
        return PlainTextResponse("S9NORU Bot is alive! Use /health for status")
    
    starlette_app = Starlette(routes=[
        Route("/webhook", webhook, methods=["POST"]),
        Route("/health", health, methods=["GET"]),
        Route("/", root, methods=["GET"]),
    ])
    
    logger.info(f"Starting server on port {PORT}")
    config = uvicorn.Config(starlette_app, host="0.0.0.0", port=PORT, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise