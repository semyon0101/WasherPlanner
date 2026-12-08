import asyncio
from datetime import datetime, date, time, timedelta
import uuid


from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardRemove,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from config import TOKEN
from states import Booking
from keyboards import (
    create_calendar,
    create_keyboard,
    confirm_keyboard,
    delete_confirm_keyboard,
    main_keyboard,
    korpus_keyboard
)
from handlers.booking import router as booking_router
from handlers.sensors import router as sensors_router
from data import buildings, bookings

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
dp.include_router(booking_router)
dp.include_router(sensors_router)

# Команда /start
@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Привет! 👋\n"
        "Добро пожаловать в Laundry Booking!\n\n"
        "Выбери, что хочешь сделать:",
        reply_markup=main_keyboard
    )


# Команда /cancel
@dp.message(Command("cancel"))
async def cancel_booking(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Действие отменено. Возвращаемся в главное меню.",
        reply_markup=main_keyboard
    )


# Отображение бронирований пользователя
async def show_my_bookings(message: Message, user_id: int):
    found_bookings = []

    for booking_key, intervals in bookings.items():
        building, floor, washer, booking_date = booking_key

        for booking in intervals:
            if booking["user_id"] == user_id:
                found_bookings.append({
                    "id": booking["id"],
                    "text": (
                        f"🏢 {building}\n"
                        f"Этаж: {floor}\n"
                        f"Машина: {washer}\n"
                        f"Дата: {booking_date}\n"
                        f"Время: {booking['start_time']}–{booking['end_time']}"
                    )
                })

    if not found_bookings:
        await message.answer("📭 У тебя пока нет бронирований.")
        return

    for number, booking in enumerate(found_bookings, start=1):
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="❌ Отменить",
                        callback_data=f"delete_booking_{booking['id']}"
                    )
                ]
            ]
        )

        await message.answer(
            f"📅 Бронирование №{number}\n\n{booking['text']}",
            reply_markup=keyboard
        )


# Кнопка «Мои бронирования»
@dp.message(lambda message: message.text == "📅 Мои бронирования")
async def my_bookings(message: Message):
    await show_my_bookings(message, message.from_user.id)


# Запрос подтверждения отмены
@dp.callback_query(
    lambda callback: callback.data.startswith("delete_booking_")
)
async def ask_delete_booking(callback: CallbackQuery):
    booking_id = callback.data.replace("delete_booking_", "")

    await callback.message.edit_reply_markup(
        reply_markup=delete_confirm_keyboard(booking_id)
    )

    await callback.answer()


# Подтверждение отмены
@dp.callback_query(
    lambda callback: callback.data.startswith("confirm_delete_")
)
async def confirm_delete_booking(callback: CallbackQuery):
    booking_id = callback.data.replace("confirm_delete_", "")

    for booking_key, intervals in list(bookings.items()):
        for booking in intervals:
            if booking["id"] == booking_id:
                if booking["user_id"] != callback.from_user.id:
                    await callback.answer(
                        "Это не твоя бронь!",
                        show_alert=True
                    )
                    return

                intervals.remove(booking)

                if not intervals:
                    del bookings[booking_key]

                await callback.message.edit_text(
                    "✅ Бронирование успешно отменено."
                )

                await callback.answer()
                return

    await callback.answer(
        "Бронирование не найдено.",
        show_alert=True
    )


# Возврат к списку бронирований
@dp.callback_query(
    lambda callback: callback.data == "back_to_bookings"
)
async def back_to_bookings(callback: CallbackQuery):
    await callback.message.delete()

    await callback.answer()

    await show_my_bookings(
        callback.message,
        callback.from_user.id
    )


# Кнопка помощи
@dp.message(lambda message: message.text == "ℹ️ Помощь")
async def help_message(message: Message):
    await message.answer(
        "ℹ️ Laundry Booking — бот для бронирования стиральных машин.\n\n"
        "С помощью бота ты сможешь:\n"
        "• Смотреть свободное время;\n"
        "• Бронировать стиральные машины;\n"
        "• Отменять свои бронирования."
    )


# Отмена создания бронирования
@dp.callback_query(lambda callback: callback.data == "cancel_booking")
async def cancel_booking_callback(callback: CallbackQuery, state: FSMContext):
    await state.clear()

    await callback.message.answer(
        "❌ Создание бронирования отменено.",
        reply_markup=main_keyboard
    )

    await callback.answer()

# Команда помощи
@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer("Здесь будет инструкция по использованию бота")


# Команда информации
@dp.message(Command("about"))
async def about_command(message: Message):
    await message.answer("Laundry Booking — сервис бронирования стиральных машин")


async def main():
    print("Бот запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

