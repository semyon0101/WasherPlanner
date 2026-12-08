from aiogram import Router
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from datetime import datetime
from zoneinfo import ZoneInfo

from data import buildings, bookings
from keyboards import create_keyboard, main_keyboard
from states import SensorStatus
from services.sensor_service import get_sensor_status

router = Router()


def get_booking_status(building, floor, washer_number):
    now = datetime.now(ZoneInfo("Europe/Moscow"))

    for booking_key, intervals in bookings.items():
        booked_building, booked_floor, booked_washer, booking_date = booking_key

        if (
            booked_building != building
            or booked_floor != floor
            or booked_washer != f"Стиральная машина {washer_number}"
        ):
            continue

        start_date = datetime.strptime(
            booking_date, "%d.%m.%Y"
        ).date()

        for booking in intervals:
            end_date = datetime.strptime(
                booking.get("end_date", booking_date), "%d.%m.%Y"
            ).date()

            start_time = datetime.strptime(
                booking["start_time"], "%H:%M"
            ).time()

            end_time = datetime.strptime(
                booking["end_time"], "%H:%M"
            ).time()

            start = datetime.combine(
                start_date, start_time, tzinfo=ZoneInfo("Europe/Moscow")
            )

            end = datetime.combine(
                end_date, end_time, tzinfo=ZoneInfo("Europe/Moscow")
            )

            if start <= now < end:
                return "🔴 Сейчас занята"

    return "🟢 Сейчас свободна"


@router.message(lambda message: message.text == "📡 Состояние стиральных машин")
async def show_sensor_menu(message: Message, state: FSMContext):
    await state.set_state(SensorStatus.choosing_building)

    await message.answer(
        "📡 Выбери корпус:",
        reply_markup=create_keyboard(list(buildings.keys()))
    )


@router.message(SensorStatus.choosing_building)
async def choose_sensor_building(message: Message, state: FSMContext):
    building = message.text

    if building not in buildings:
        await message.answer("Пожалуйста, выбери корпус из списка.")
        return

    await state.update_data(sensor_building=building)
    await state.set_state(SensorStatus.choosing_floor)

    floors = list(buildings[building].keys())

    await message.answer(
        f"🏢 {building}\nВыбери этаж:",
        reply_markup=create_keyboard(floors)
    )


@router.message(SensorStatus.choosing_floor)
async def choose_sensor_floor(message: Message, state: FSMContext):
    floor = message.text

    # Получаем ранее выбранный корпус
    data = await state.get_data()
    building = data.get("sensor_building")

    if not building or floor not in buildings[building]:
        await message.answer("Пожалуйста, выбери этаж из списка.")
        return

    # Получаем количество машин на выбранном этаже
    washer_count = buildings[building][floor]

    # Формируем список состояний машин
    response = f"🏢 {building}\n📍 {floor}\n\n"

    for washer_number in range(1, washer_count + 1):
        sensor = get_sensor_status(building, floor, washer_number)

        booking_status = get_booking_status(
        building, floor, washer_number
        )

        response += (
            f"🧺 Стиральная машина №{washer_number}\n"
            f"📡 Датчик: {sensor['description']}\n"
            f"📅 Бронирование: {booking_status}\n\n"
            )

    await state.update_data(
        sensor_building=building,
        sensor_floor=floor
    )
    
    await state.set_state(SensorStatus.viewing_status)
    
    await message.answer(
        response,
        reply_markup=create_keyboard(["🔄 Обновить", "⬅️ Главное меню"])
    )


@router.message(SensorStatus.viewing_status)
async def refresh_sensor_status(message: Message, state: FSMContext):
    if message.text == "⬅️ Главное меню":
        await state.clear()
        await message.answer(
            "🏠 Главное меню",
            reply_markup=main_keyboard
        )
        return

    if message.text != "🔄 Обновить":
        await message.answer("Нажми кнопку «🔄 Обновить».")
        return

    data = await state.get_data()

    building = data["sensor_building"]
    floor = data["sensor_floor"]

    washer_count = buildings[building][floor]

    response = f"🏢 {building}\n📍 {floor}\n\n"

    for washer_number in range(1, washer_count + 1):
        sensor = get_sensor_status(building, floor, washer_number)

        booking_status = get_booking_status(
            building, floor, washer_number
        )

        response += (
            f"🧺 Стиральная машина №{washer_number}\n"
            f"📡 Датчик: {sensor['description']}\n"
            f"📅 Бронирование: {booking_status}\n\n"
        )

    await message.answer(
    response,
    reply_markup=create_keyboard(["🔄 Обновить", "⬅️ Главное меню"])
    )