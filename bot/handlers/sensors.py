from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.types import Message
from aiogram.fsm.context import FSMContext

from config import USE_BACKEND
from data import buildings, bookings
from keyboards import create_keyboard, main_keyboard
from states import SensorStatus
from services.sensor_service import get_sensor_status, format_operating_status
from services.laundry_service import laundry_service
from services.session_service import get_access_token
from services.api_client import APIError

router = Router()

BACK = "⬅️ Главное меню"
REFRESH = "🔄 Обновить"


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


async def return_to_menu(message, state):
    await state.clear()
    await message.answer("🏠 Главное меню", reply_markup=main_keyboard)


async def report_api_error(message, state, error):
    if error.status_code == 401:
        await state.clear()
        await message.answer(
            "Сессия истекла. Нажми /start.", reply_markup=main_keyboard
        )
    else:
        await message.answer("Не удалось получить данные с сервера. Попробуй ещё раз.")


async def require_token(message, state):
    access_token = get_access_token(message.from_user.id)
    if not access_token:
        await state.clear()
        await message.answer(
            "Необходимо авторизоваться. Нажми /start.", reply_markup=main_keyboard
        )
    return access_token


async def send_status_blocks(message, header, blocks):
    # Telegram ограничивает длину одного текстового сообщения.
    text = header
    for block in blocks:
        if len(text) + len(block) > 3500:
            await message.answer(text)
            text = header
        text += block
    await message.answer(text, reply_markup=create_keyboard([REFRESH, BACK]))


async def format_booking_availability(washer, timezone, token):
    if not washer["is_available"]:
        return "⛔ Машина недоступна для бронирования"

    try:
        # API не выдаёт чужие интервалы бронирований с точными временами.
        # Показываем ближайшее начало новой брони из свободных интервалов.
        today = datetime.now(timezone).date()
        availability = await laundry_service.get_availability(washer["id"], today, token)
    except APIError as error:
        if error.status_code == 401:
            raise
        return "⚪ Не удалось получить свободные интервалы"

    if not availability["windows"] or not availability["latest_start"]:
        return "Сегодня нет доступного времени для новой брони"

    start = min(
        datetime.fromisoformat(window["start_time"])
        for window in availability["windows"]
    ).astimezone(timezone)
    return f"Ближайшее доступное начало: {start.strftime('%d.%m %H:%M')}"


async def show_floor_status(message, state, data):
    building = data["sensor_building"]
    floor = data["sensor_floor"]
    header = f"🏢 {building}\n📍 {floor}\n\n"
    blocks = []

    if USE_BACKEND:
        token = await require_token(message, state)
        if not token:
            return False
        timezone = ZoneInfo(data["sensor_timezone"])
        try:
            floor_data = await laundry_service.get_floor(data["sensor_floor_id"], token)
            for washer in floor_data["washers"]:
                sensor_text = format_operating_status(washer, timezone)
                booking_text = await format_booking_availability(washer, timezone, token)
                blocks.append(
                    f"🧺 {washer['name']}\n"
                    f"📡 {sensor_text}\n"
                    f"📅 {booking_text}\n\n"
                )
        except APIError as error:
            await report_api_error(message, state, error)
            return False
    else:
        header += "Демонстрационный режим. Показания датчиков тестовые.\n\n"
        for washer_number in range(1, buildings[building][floor] + 1):
            sensor = get_sensor_status(building, floor, washer_number)
            status = get_booking_status(building, floor, washer_number)
            blocks.append(
                f"🧺 Стиральная машина №{washer_number}\n"
                f"📡 Датчик: {sensor['description']}\n"
                f"📅 Бронирование: {status}\n\n"
            )

    if not blocks:
        blocks.append("На этом этаже пока нет стиральных машин.")
    await send_status_blocks(message, header, blocks)
    return True


@router.message(lambda message: message.text == "📡 Состояние стиральных машин")
async def show_sensor_menu(message: Message, state: FSMContext):
    await state.clear()

    if USE_BACKEND:
        token = await require_token(message, state)
        if not token:
            return
        try:
            dormitories = await laundry_service.get_dormitories(token)
        except APIError as error:
            await report_api_error(message, state, error)
            return

        options = {
            f"{dormitory['name']} (ID: {dormitory['id']})": dormitory["id"]
            for dormitory in dormitories
        }
        if not options:
            await message.answer("В каталоге пока нет общежитий.", reply_markup=main_keyboard)
            return
        await state.update_data(sensor_building_options=options)
        labels = list(options)
    else:
        labels = list(buildings)

    await state.set_state(SensorStatus.choosing_building)
    await message.answer(
        "📡 Выбери общежитие:",
        reply_markup=create_keyboard([*labels, BACK])
    )


@router.message(SensorStatus.choosing_building)
async def choose_sensor_building(message: Message, state: FSMContext):
    if message.text == BACK:
        await return_to_menu(message, state)
        return

    building = message.text
    data = await state.get_data()

    if USE_BACKEND:
        token = await require_token(message, state)
        if not token:
            return
        options = data.get("sensor_building_options", {})
        if building not in options:
            await message.answer("Пожалуйста, выбери общежитие из списка.")
            return

        try:
            dormitory = await laundry_service.get_dormitory(options[building], token)
        except APIError as error:
            await report_api_error(message, state, error)
            return
        floor_options = {
            f"Этаж {floor['number']}": floor["id"]
            for floor in dormitory["floors"]
        }
        if not floor_options:
            await message.answer("В этом общежитии пока нет этажей.")
            return

        building = dormitory["name"]
        await state.update_data(
            sensor_building=building,
            sensor_timezone=dormitory["timezone"],
            sensor_floor_options=floor_options,
        )
        floors = list(floor_options)
    else:
        if building not in buildings:
            await message.answer("Пожалуйста, выбери корпус из списка.")
            return
        await state.update_data(sensor_building=building)
        floors = list(buildings[building])

    await state.set_state(SensorStatus.choosing_floor)
    await message.answer(
        f"🏢 {building}\nВыбери этаж:",
        reply_markup=create_keyboard([*floors, BACK])
    )


@router.message(SensorStatus.choosing_floor)
async def choose_sensor_floor(message: Message, state: FSMContext):
    if message.text == BACK:
        await return_to_menu(message, state)
        return

    floor = message.text
    data = await state.get_data()

    if USE_BACKEND:
        options = data.get("sensor_floor_options", {})
        if floor not in options:
            await message.answer("Пожалуйста, выбери этаж из списка.")
            return
        data["sensor_floor_id"] = options[floor]
    elif floor not in buildings.get(data.get("sensor_building"), {}):
        await message.answer("Пожалуйста, выбери этаж из списка.")
        return

    data["sensor_floor"] = floor
    if await show_floor_status(message, state, data):
        await state.update_data(data)
        await state.set_state(SensorStatus.viewing_status)


@router.message(SensorStatus.viewing_status)
async def refresh_sensor_status(message: Message, state: FSMContext):
    if message.text == BACK:
        await return_to_menu(message, state)
        return

    if message.text != REFRESH:
        await message.answer("Нажми кнопку «🔄 Обновить».")
        return

    await show_floor_status(message, state, await state.get_data())
