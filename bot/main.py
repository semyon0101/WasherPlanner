
import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

from config import TOKEN, USE_BACKEND
from keyboards import main_keyboard

from handlers.booking import router as booking_router
from handlers.sensors import router as sensors_router
from handlers.complaints import router as complaints_router
from handlers.registration import (
    router as registration_router,
    start_registration
)

from services.auth_service import auth_service
from services.user_service import user_service
from services.api_client import APIError
from services.session_service import (
    save_session,
    clear_session
)


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

dp.include_router(registration_router)
dp.include_router(booking_router)
dp.include_router(sensors_router)
dp.include_router(complaints_router)


# Команда /start
@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    print("Команда /start получена!")
    await state.clear()

    if USE_BACKEND:
        telegram_id = message.from_user.id
        clear_session(telegram_id)

        try:
            session = await auth_service.authenticate(
                telegram_id
            )

            save_session(telegram_id, session)

            access_token = session["access_token"]

            profile = await user_service.get_profile(
                access_token
            )

            if profile["floor_id"] is None:
                await start_registration(
                    message,
                    state,
                    access_token
                )
                return

        except APIError as error:
            clear_session(telegram_id)

            logger.warning(
                "Ошибка подключения к API: %s",
                error
            )

            await message.answer(
                "❌ Не удалось подключиться к сервису.\n"
                "Попробуй немного позже.",
                reply_markup=ReplyKeyboardRemove()
            )
            return

    await message.answer(
        "Привет! 👋\n"
        "Добро пожаловать в Laundry Booking!\n\n"
        "Выбери, что хочешь сделать:",
        reply_markup=main_keyboard
    )


# Команда /cancel
@dp.message(Command("cancel"))
async def cancel_booking(
    message: Message,
    state: FSMContext
):
    await state.clear()

    if USE_BACKEND:
        await start(message, state)
        return

    await message.answer(
        "Действие отменено. Возвращаемся в главное меню.",
        reply_markup=main_keyboard
    )


# Помощь
@dp.message(Command("help"))
@dp.message(F.text == "ℹ️ Помощь")
async def help_message(message: Message):
    await message.answer(
        "ℹ️ Laundry Booking — бот для бронирования "
        "стиральных машин.\n\n"
        "С помощью бота ты сможешь:\n"
        "• Смотреть свободное время;\n"
        "• Бронировать стиральные машины;\n"
        "• Отменять свои бронирования;\n"
        "• Получать напоминания;\n"
        "• Отправлять жалобы и следить за их статусом."
    )


# Команда /about
@dp.message(Command("about"))
async def about_command(message: Message):
    await message.answer(
        "Laundry Booking — сервис бронирования "
        "стиральных машин."
    )


# Запуск бота
async def main():
    print("Бот запущен!")

    if USE_BACKEND:
        print("Режим: Backend API")
    else:
        print("Режим: локальная разработка")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
