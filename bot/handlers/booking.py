
import uuid
import asyncio
import logging
from datetime import UTC, datetime, date, timedelta
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardRemove,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)
from aiogram.fsm.context import FSMContext

from states import Booking
from data import buildings, bookings
from keyboards import (
    create_keyboard,
    create_calendar,
    confirm_keyboard,
    main_keyboard,
    delete_confirm_keyboard
)
from config import USE_BACKEND
from services.laundry_service import laundry_service
from services.booking_service import booking_service
from services.user_service import user_service
from services.auth_service import auth_service
from services.session_service import get_access_token, save_session
from services.api_client import APIError

router = Router()
logger = logging.getLogger(__name__)

# Защита от повторного нажатия кнопки подтверждения
processed_confirmations = set()

def booking_error_message(error: APIError, *, creating=False):
    if error.status_code == 401:
        return "Сессия истекла. Нажми /start и попробуй снова."
    if error.status_code == 403:
        return "У тебя нет доступа к этому действию."
    if error.status_code == 404:
        return "Стиральная машина или бронирование не найдены."
    if error.status_code == 409:
        if creating:
            return ("Не удалось создать бронь: время занято, машина недоступна "
                    "или достигнут лимит будущих бронирований.")
        return "Бронь уже отменена или завершена."
    if error.status_code in (400, 422):
        return "Сервер отклонил параметры бронирования. Проверь дату и время."
    if creating:
        return ("Не удалось подтвердить результат на сервере. "
                "Проверь «Мои бронирования» перед повторной записью.")
    return "Не удалось выполнить действие. Попробуй позже."


async def booking_still_active(user_id, booking_id):
    if not USE_BACKEND:
        return any(
            booking["id"] == booking_id
            for intervals in bookings.values()
            for booking in intervals
        )

    # Перед уведомлением проверяем актуальное состояние брони на сервере.
    try:
        token = get_access_token(user_id)
        if token:
            try:
                booking = await booking_service.get_booking(booking_id, token)
                return booking["status"] == "ACTIVE"
            except APIError as error:
                if error.status_code != 401:
                    raise
        session = await auth_service.login(user_id)
        save_session(user_id, session)
        booking = await booking_service.get_booking(
            booking_id, session["access_token"]
        )
        return booking["status"] == "ACTIVE"
    except APIError as error:
        logger.warning("Не удалось проверить бронь %s: %s", booking_id, error)
        return False


async def send_booking_reminder(bot, user_id, booking_id, start_datetime):
    reminder_time = start_datetime.astimezone(UTC) - timedelta(minutes=10)
    delay = (reminder_time - datetime.now(UTC)).total_seconds()
    if delay > 0:
        await asyncio.sleep(delay)
    if start_datetime.astimezone(UTC) <= datetime.now(UTC):
        return
    if await booking_still_active(user_id, booking_id):
        await bot.send_message(
            user_id,
            "⏰ Напоминание!\n\n"
            f"Скоро начнётся твоя стирка.\n"
            f"Время начала: {start_datetime.strftime('%H:%M')}"
        )


async def send_booking_end_notification(bot, user_id, booking_id, end_datetime):
    delay = (end_datetime.astimezone(UTC) - datetime.now(UTC)).total_seconds()
    if delay > 0:
        await asyncio.sleep(delay)
    if await booking_still_active(user_id, booking_id):
        await bot.send_message(
            user_id,
            "🔔 Время бронирования подошло к концу!\n\n"
            f"Запланированное время окончания: {end_datetime.strftime('%H:%M')}.\n"
            "Пожалуйста, забери бельё.\n\n"
            "Уведомление основано на расписании, а не на показаниях датчика."
        )


def get_busy_intervals(building, floor, washer, selected_date):
    result = []

    selected = datetime.strptime(
        selected_date, "%d.%m.%Y"
    ).date()

    for booking_key, intervals in bookings.items():
        booked_building, booked_floor, booked_washer, booked_date = booking_key

        if (
            booked_building != building
            or booked_floor != floor
            or booked_washer != washer
        ):
            continue

        for booking in intervals:
            start_date = datetime.strptime(
                booked_date, "%d.%m.%Y"
            ).date()

            end_date = datetime.strptime(
                booking.get("end_date", booked_date), "%d.%m.%Y"
            ).date()

            # Показываем бронь, если она затрагивает выбранную дату
            if start_date <= selected <= end_date:
                if start_date < selected:
                    result.append(
                        f"• {booking['start_time']}–{booking['end_time']} "
                        f"(началась {booked_date})"
                    )
                else:
                    result.append(
                        f"• {booking['start_time']}–{booking['end_time']}"
                    )

    return result



@router.message(
    lambda message: message.text == "🧺 Забронировать стирку"
)
async def booking(message: Message, state: FSMContext):
    await state.clear()

    if USE_BACKEND:
        access_token = get_access_token(message.from_user.id)

        if not access_token:
            await message.answer(
                "Необходимо авторизоваться. Нажми /start."
            )
            return

        try:
            profile = await user_service.get_profile(
                access_token
            )

            if profile["floor_id"] is None:
                await message.answer(
                    "Сначала выбери место проживания. "
                    "Нажми /start."
                )
                return

            user_floor = await laundry_service.get_floor(
                profile["floor_id"],
                access_token
            )

            dormitory = await laundry_service.get_dormitory(
                user_floor["dormitory_id"],
                access_token
            )

            floors = dormitory["floors"]

            if not floors:
                await message.answer(
                    "В общежитии пока нет доступных этажей."
                )
                return

            floor_options = {
                f"Этаж {floor['number']}": floor["id"]
                for floor in floors
            }

            await state.update_data(
                building=dormitory["name"],
                dormitory_id=dormitory["id"],
                timezone=dormitory["timezone"],
                floor_options=floor_options
            )

            await state.set_state(Booking.choosing_floor)

            await message.answer(
                f"🏢 Твоё общежитие: {dormitory['name']}\n\n"
                "Выбери этаж:",
                reply_markup=create_keyboard(
                    floor_options.keys()
                )
            )

        except APIError:
            await state.clear()
            await message.answer(
                "Не удалось получить данные с сервера. "
                "Попробуй позже.",
                reply_markup=main_keyboard
            )

        return

    # Локальный режим
    await state.set_state(Booking.choosing_building)

    await message.answer(
        "🧺 Выберите корпус:",
        reply_markup=create_keyboard(buildings.keys())
    )



# Выбор корпуса
@router.message(Booking.choosing_building)
async def choose_building(message: Message, state: FSMContext):
    building = message.text

    if building not in buildings:
        await message.answer("Пожалуйста, выбери корпус с помощью кнопок.")
        return

    await state.update_data(building=building)
    await state.set_state(Booking.choosing_floor)

    floors = buildings[building].keys()

    await message.answer(
        f"Ты выбрал {building}.\nТеперь выбери этаж:",
        reply_markup=create_keyboard(floors)
    )


# Выбор этажа
@router.message(Booking.choosing_floor)
async def choose_floor(message: Message, state: FSMContext):
    floor = message.text
    data = await state.get_data()

    if USE_BACKEND:
        access_token = get_access_token(message.from_user.id)

        if not access_token:
            await state.clear()
            await message.answer(
                "Необходимо авторизоваться. Нажми /start."
            )
            return

        floor_options = data.get("floor_options", {})

        if floor not in floor_options:
            await message.answer(
                "Пожалуйста, выбери этаж с помощью кнопок."
            )
            return

        floor_id = floor_options[floor]

        try:
            floor_data = await laundry_service.get_floor(
                floor_id,
                access_token
            )

            washers = [
                washer
                for washer in floor_data["washers"]
                if washer["is_available"]
            ]

            if not washers:
                await message.answer(
                    "На этом этаже нет доступных машин. "
                    "Выбери другой этаж."
                )
                return

            washer_options = {
                f"{washer['name']} (ID: {washer['id']})":
                    washer["id"]
                for washer in washers
            }

            await state.update_data(
                floor=floor,
                floor_id=floor_id,
                washer_options=washer_options
            )

            await state.set_state(Booking.choosing_washer)

            await message.answer(
                "Выбери стиральную машину:",
                reply_markup=create_keyboard(
                    washer_options.keys()
                )
            )

        except APIError:
            await message.answer(
                "Не удалось загрузить стиральные машины. "
                "Попробуй ещё раз."
            )

        return

    # Локальный режим
    building = data["building"]

    if floor not in buildings[building]:
        await message.answer(
            "Пожалуйста, выбери этаж с помощью кнопок."
        )
        return

    await state.update_data(floor=floor)

    washer_count = buildings[building][floor]

    washers = [
        f"Стиральная машина {number}"
        for number in range(1, washer_count + 1)
    ]

    await state.set_state(Booking.choosing_washer)

    await message.answer(
        "Выберите стиральную машину:",
        reply_markup=create_keyboard(washers)
    )


# Выбор стиральной машины
@router.message(Booking.choosing_washer)
async def choose_washer(message: Message, state: FSMContext):
    washer = message.text
    data = await state.get_data()

    if USE_BACKEND:
        washer_options = data.get("washer_options", {})

        if washer not in washer_options:
            await message.answer(
                "Пожалуйста, выбери машину с помощью кнопок."
            )
            return

        await state.update_data(
            washer=washer,
            washer_id=washer_options[washer]
        )

    else:
        building = data["building"]
        floor = data["floor"]

        washer_count = buildings[building][floor]

        washers = [
            f"Стиральная машина {number}"
            for number in range(1, washer_count + 1)
        ]

        if washer not in washers:
            await message.answer(
                "Пожалуйста, выбери машину с помощью кнопок."
            )
            return

        await state.update_data(washer=washer)

    data = await state.get_data()

    timezone = ZoneInfo(
        data.get("timezone", "Europe/Moscow")
    )

    today = datetime.now(timezone).date()

    await state.set_state(Booking.choosing_date)

    await message.answer(
        "Переходим к выбору даты.",
        reply_markup=ReplyKeyboardRemove()
    )

    await message.answer(
        f"Ваш выбор:\n"
        f"Корпус: {data['building']}\n"
        f"Этаж: {data['floor']}\n"
        f"Машина: {data['washer']}\n\n"
        "📅 Выбери дату стирки в календаре "
        "или введи её сообщением:",
        reply_markup=create_calendar(
            today.year,
            today.month
        )
    )



async def process_selected_date(
    message: Message,
    state: FSMContext,
    selected_date: date,
    user_id: int
):
    data = await state.get_data()

    timezone = ZoneInfo(
        data.get("timezone", "Europe/Moscow")
    )

    today = datetime.now(timezone).date()

    if selected_date < today:
        await message.answer(
            "❌ Нельзя выбрать прошедшую дату."
        )
        return False

    date_text = selected_date.strftime("%d.%m.%Y")

    if USE_BACKEND:
        access_token = get_access_token(user_id)

        if not access_token:
            await state.clear()
            await message.answer(
                "Сессия завершена. Нажми /start."
            )
            return False

        try:
            availability = await laundry_service.get_availability(
                data["washer_id"],
                selected_date,
                access_token
            )

            windows = availability["windows"]

            if not windows:
                await message.answer(
                    "❌ На эту дату нет свободного времени.\n"
                    "Выбери другую дату."
                )
                return False

            intervals = []

            for window in windows:
                start = datetime.fromisoformat(
                    window["start_time"]
                ).astimezone(timezone)

                end = datetime.fromisoformat(
                    window["end_time"]
                ).astimezone(timezone)

                intervals.append(
                    f"• {start.strftime('%d.%m %H:%M')}"
                    f" — {end.strftime('%d.%m %H:%M')}"
                )

            intervals_text = "\n".join(intervals)

            await state.update_data(
                availability=availability
            )

            schedule_text = (
                f"🟢 Свободные интервалы:\n"
                f"{intervals_text}\n\n"
                f"Минимальная продолжительность: "
                f"{availability['min_duration_minutes']} мин.\n"
                f"Максимальная продолжительность: "
                f"{availability['max_duration_minutes']} мин."
            )

        except APIError:
            await message.answer(
                "Не удалось получить расписание с сервера. "
                "Попробуй ещё раз."
            )
            return False

    else:
        busy_intervals = get_busy_intervals(
            data["building"],
            data["floor"],
            data["washer"],
            date_text
        )

        intervals_text = (
            "\n".join(busy_intervals)
            if busy_intervals
            else "Пока нет занятых интервалов."
        )

        schedule_text = (
            f"Занятое время:\n{intervals_text}"
        )

    await state.update_data(date=date_text)
    await state.set_state(Booking.choosing_time)

    await message.answer(
        f"📅 Дата: {date_text}\n\n"
        f"{schedule_text}\n\n"
        "Теперь введи желаемый интервал стирки.\n"
        "Формат: ЧЧ:ММ-ЧЧ:ММ\n"
        "Например: 10:30-12:00"
    )

    return True


# Выбор даты
@router.message(Booking.choosing_date)
async def choose_date(message: Message, state: FSMContext):
    date_text = (message.text or "").strip()

    try:
        try:
            selected_date = datetime.strptime(
                date_text, "%d.%m.%Y"
            ).date()

        except ValueError:
            selected_date = datetime.strptime(
                date_text, "%d.%m.%y"
            ).date()

    except ValueError:
        await message.answer(
            "Неверный формат даты.\n"
            "Введи дату в формате ДД.ММ.ГГГГ."
        )
        return

    await process_selected_date(
        message,
        state,
        selected_date,
        message.from_user.id
    )


# Переключение месяцев календаря.
@router.callback_query(
    Booking.choosing_date,
    lambda callback: callback.data and callback.data.startswith(("prev_", "next_"))
)
async def change_calendar_month(callback: CallbackQuery):
    direction, year, month = callback.data.split("_")
    index = int(year) * 12 + int(month) - 1
    index += -1 if direction == "prev" else 1
    year, month = divmod(index, 12)
    if not 1 <= year <= 9999:
        await callback.answer("Дата вне допустимого диапазона.")
        return
    await callback.message.edit_reply_markup(
        reply_markup=create_calendar(year, month + 1)
    )
    await callback.answer()


@router.callback_query(lambda callback: callback.data == "ignore")
async def ignore_calendar_button(callback: CallbackQuery):
    await callback.answer()


# Выбор конкретного дня
@router.callback_query(
    Booking.choosing_date,
    lambda callback: callback.data
    and callback.data.startswith("day_")
)
async def choose_calendar_date(
    callback: CallbackQuery,
    state: FSMContext
):
    await callback.answer()

    _, year, month, day = callback.data.split("_")

    selected_date = date(
        int(year),
        int(month),
        int(day)
    )

    success = await process_selected_date(
        callback.message,
        state,
        selected_date,
        callback.from_user.id
    )

    if success:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )


@router.callback_query(
    lambda callback: callback.data and callback.data.startswith(("day_", "prev_", "next_"))
)
async def expired_calendar(callback: CallbackQuery):
    await callback.answer("Календарь больше не активен.", show_alert=True)


# Выбор времени бронирования
@router.message(Booking.choosing_time)
async def choose_time(message: Message, state: FSMContext):
    time_text = (message.text or "").strip()

    try:
        start_text, end_text = time_text.split("-")

        def parse_time(value):
            parts = value.strip().split(":")

            if len(parts) == 1:
                hours = int(parts[0])
                minutes = 0

            elif len(parts) == 2:
                hours = int(parts[0])
                minutes = int(parts[1])

            else:
                raise ValueError

            if not (0 <= hours <= 23 and 0 <= minutes <= 59):
                raise ValueError

            return f"{hours:02d}:{minutes:02d}"

        start_time = parse_time(start_text)
        end_time = parse_time(end_text)

    except ValueError:
        await message.answer(
            "Неверный формат времени!\n\n"
            "Введи интервал, например:\n"
            "12-14\n"
            "10:30-12:00\n"
            "9-11"
        )
        return

    data = await state.get_data()
    booking_date = datetime.strptime(data["date"], "%d.%m.%Y").date()
    timezone = ZoneInfo(data.get("timezone", "Europe/Moscow"))

    new_start = datetime.combine(
        booking_date, datetime.strptime(start_time, "%H:%M").time(), timezone
    )
    new_end = datetime.combine(
        booking_date, datetime.strptime(end_time, "%H:%M").time(), timezone
    )
    if end_time < start_time:
        new_end += timedelta(days=1)

    start_utc = new_start.astimezone(UTC)
    end_utc = new_end.astimezone(UTC)
    duration = (end_utc - start_utc).total_seconds() / 60
    if start_utc <= datetime.now(UTC):
        await message.answer("❌ Нельзя забронировать время в прошлом.")
        return
    if duration <= 0:
        await message.answer("Время окончания должно быть позже начала.")
        return

    if USE_BACKEND:
        access_token = get_access_token(message.from_user.id)
        if not access_token:
            await message.answer("Сессия завершена. Нажми /start.")
            return
        try:
            # Получаем актуальные интервалы непосредственно перед подтверждением.
            availability = await laundry_service.get_availability(
                data["washer_id"], booking_date, access_token
            )
        except APIError as error:
            await message.answer(booking_error_message(error))
            return
        minimum = availability["min_duration_minutes"]
        maximum = availability["max_duration_minutes"]
        if not minimum <= duration <= maximum:
            await message.answer(f"Продолжительность должна быть от {minimum} до {maximum} мин.")
            return

        latest = availability["latest_start"]
        if not latest or start_utc > datetime.fromisoformat(latest) or not any(
            datetime.fromisoformat(window["start_time"]) <= start_utc
            and end_utc <= datetime.fromisoformat(window["end_time"])
            for window in availability["windows"]
        ):
            await message.answer("❌ Это время недоступно. Выбери другой интервал или начни запись заново.")
            return
    else:
        if not 30 <= duration <= 180:
            await message.answer("Продолжительность должна быть от 30 до 180 мин.")
            return

    end_date = new_end.strftime("%d.%m.%Y")
    if not USE_BACKEND:
        new_start = new_start.replace(tzinfo=None)
        new_end = new_end.replace(tzinfo=None)
        # Проверяем все бронирования этой стиральной машины,
        # включая брони, начавшиеся в предыдущий день
        for booking_key, intervals in bookings.items():

            building, floor, washer, booked_date_text = booking_key

            if (
                building != data["building"]
                or floor != data["floor"]
                or washer != data["washer"]
            ):
                continue

            booked_date = datetime.strptime(
                booked_date_text, "%d.%m.%Y"
            ).date()

            for booking in intervals:

                booked_start = datetime.combine(
                    booked_date,
                    datetime.strptime(
                        booking["start_time"], "%H:%M"
                    ).time()
                )

                booked_end = datetime.combine(
                    booked_date,
                    datetime.strptime(
                        booking["end_time"], "%H:%M"
                    ).time()
                )

                # Учитываем переход существующей брони через полночь
                if booked_end <= booked_start:
                    booked_end += timedelta(days=1)

                # Проверяем пересечение двух временных интервалов
                if new_start < booked_end and new_end > booked_start:
                    await message.answer(
                        "❌ Это время уже занято!\n\n"
                        f"Занятый интервал: "
                        f"{booking['start_time']}–{booking['end_time']}\n"
                        f"Дата начала: {booked_date_text}\n\n"
                        "Выбери другое время."
                    )
                    return

    # Сохраняем выбранный интервал и дату окончания
    await state.update_data(
        start_time=start_time,
        end_time=end_time,
        end_date=end_date
    )

    # Получаем обновлённые данные
    data = await state.get_data()

    # Переходим к подтверждению
    await state.set_state(Booking.confirming_booking)

    confirmation = await message.answer(
        f"Проверь свою бронь:\n\n"
        f"Корпус: {data['building']}\n"
        f"Этаж: {data['floor']}\n"
        f"Машина: {data['washer']}\n"
        f"Дата: {data['date']}\n"
        f"Начало: {data['start_time']}\n"
        f"Окончание: {data['end_time']}\n"
        f"Дата окончания: {end_date}\n\n"
        f"Подтверждаешь бронирование?",
        reply_markup=confirm_keyboard()
    )
    await state.update_data(confirmation_message_id=confirmation.message_id)


# Подтверждение бронирования
@router.callback_query(
    Booking.confirming_booking,
    lambda callback: callback.data == "confirm_booking"
)
async def confirm_booking(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("confirmation_message_id") != callback.message.message_id:
        await callback.answer("Эта кнопка больше не активна.", show_alert=True)
        return

    confirmation_key = (callback.from_user.id, callback.message.message_id)
    if confirmation_key in processed_confirmations:
        await callback.answer("Запрос уже обрабатывается.")
        return
    processed_confirmations.add(confirmation_key)

    try:
        timezone = ZoneInfo(data.get("timezone", "Europe/Moscow"))
        start_datetime = datetime.strptime(
            f"{data['date']} {data['start_time']}", "%d.%m.%Y %H:%M"
        ).replace(tzinfo=timezone)
        end_datetime = datetime.strptime(
            f"{data['end_date']} {data['end_time']}", "%d.%m.%Y %H:%M"
        ).replace(tzinfo=timezone)

        if USE_BACKEND:
            access_token = get_access_token(callback.from_user.id)
            if not access_token:
                await callback.answer("Сессия завершена. Нажми /start.", show_alert=True)
                return
            try:
                result = await booking_service.create_booking(
                    data["washer_id"], start_datetime, end_datetime, access_token
                )
            except APIError as error:
                # После неопределённого результата нельзя повторять POST вслепую.
                await state.clear()
                await callback.message.edit_reply_markup(reply_markup=None)
                await callback.message.answer(
                    booking_error_message(error, creating=True), reply_markup=main_keyboard
                )
                await callback.answer()
                return
            booking_id = result["id"]
            start_datetime = datetime.fromisoformat(result["start_time"]).astimezone(timezone)
            end_datetime = datetime.fromisoformat(result["end_time"]).astimezone(timezone)
        else:
            booking_key = (data["building"], data["floor"], data["washer"], data["date"])
            booking_id = uuid.uuid4().hex[:8]
            bookings.setdefault(booking_key, []).append({
                "id": booking_id,
                "start_time": data["start_time"],
                "end_time": data["end_time"],
                "end_date": data["end_date"],
                "user_id": callback.from_user.id
            })

        # Состояние сбрасываем сразу после успешной записи.
        await state.clear()
        asyncio.create_task(send_booking_reminder(
            callback.bot, callback.from_user.id, booking_id, start_datetime
        ))
        asyncio.create_task(send_booking_end_notification(
            callback.bot, callback.from_user.id, booking_id, end_datetime
        ))
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            "✅ Бронирование успешно создано!\n\n"
            f"Корпус: {data['building']}\n"
            f"Этаж: {data['floor']}\n"
            f"Машина: {data['washer']}\n"
            f"Начало: {start_datetime.strftime('%d.%m.%Y %H:%M')}\n"
            f"Окончание: {end_datetime.strftime('%d.%m.%Y %H:%M')}",
            reply_markup=main_keyboard
        )
        await callback.answer()
    finally:
        processed_confirmations.discard(confirmation_key)


@router.callback_query(lambda callback: callback.data == "confirm_booking")
async def expired_confirmation(callback: CallbackQuery):
    await callback.answer("Эта кнопка больше не активна.", show_alert=True)


# Отображение бронирований пользователя
async def show_my_bookings(message: Message, user_id: int):
    found_bookings = []
    if USE_BACKEND:
        token = get_access_token(user_id)
        if not token:
            await message.answer("Сессия завершена. Нажми /start.")
            return
        washers, floors, dormitories = {}, {}, {}
        try:
            page = 1
            while True:
                result = await booking_service.get_my_bookings(token, page=page, page_size=100)
                for booking in result["items"]:
                    washer_id = booking["washer_id"]
                    if washer_id not in washers:
                        washers[washer_id] = await laundry_service.get_washer(washer_id, token)
                    washer = washers[washer_id]
                    floor_id = washer["floor_id"]
                    if floor_id not in floors:
                        floors[floor_id] = await laundry_service.get_floor(floor_id, token)
                    floor = floors[floor_id]
                    dorm_id = floor["dormitory_id"]
                    if dorm_id not in dormitories:
                        dormitories[dorm_id] = await laundry_service.get_dormitory(dorm_id, token)
                    dorm = dormitories[dorm_id]
                    timezone = ZoneInfo(dorm["timezone"])
                    start = datetime.fromisoformat(booking["start_time"]).astimezone(timezone)
                    end = datetime.fromisoformat(booking["end_time"]).astimezone(timezone)
                    cancelled = booking["status"] == "CANCELLED"
                    completed = booking["is_completed"] or end.astimezone(UTC) <= datetime.now(UTC)
                    status = "Отменено" if cancelled else "Завершено" if completed else "Активно"
                    found_bookings.append({
                        "id": booking["id"],
                        "can_cancel": not cancelled and not completed,
                        "text": (
                            f"🏢 {dorm['name']}\n"
                            f"Этаж: {floor['number']}\n"
                            f"Машина: {washer['name']}\n"
                            f"Начало: {start.strftime('%d.%m.%Y %H:%M')}\n"
                            f"Окончание: {end.strftime('%d.%m.%Y %H:%M')}\n"
                            f"Статус: {status}"
                        )
                    })
                if page >= result["total_pages"]:
                    break
                page += 1
        except APIError as error:
            await message.answer(booking_error_message(error))
            return
    else:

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
            reply_markup=keyboard if booking.get("can_cancel", True) else None
        )


# Кнопка «Мои бронирования»
@router.message(lambda message: message.text == "📅 Мои бронирования")
async def my_bookings(message: Message):
    await show_my_bookings(message, message.from_user.id)


# Запрос подтверждения отмены
@router.callback_query(
    lambda callback: callback.data.startswith("delete_booking_")
)
async def ask_delete_booking(callback: CallbackQuery):
    booking_id = callback.data.replace("delete_booking_", "")

    await callback.message.edit_reply_markup(
        reply_markup=delete_confirm_keyboard(booking_id)
    )

    await callback.answer()


# Подтверждение отмены
@router.callback_query(
    lambda callback: callback.data and callback.data.startswith("confirm_delete_")
)
async def confirm_delete_booking(callback: CallbackQuery):
    booking_id = callback.data.removeprefix("confirm_delete_")

    if USE_BACKEND:
        token = get_access_token(callback.from_user.id)
        if not token:
            await callback.answer("Сессия завершена. Нажми /start.", show_alert=True)
            return
        if not booking_id.isdigit() or not 1 <= int(booking_id) <= 2**31 - 1:
            await callback.answer("Неверный номер бронирования.", show_alert=True)
            return
        try:
            await booking_service.cancel_booking(int(booking_id), token)
        except APIError as error:
            await callback.answer(booking_error_message(error), show_alert=True)
            return
        await callback.message.edit_text("✅ Бронирование успешно отменено.")
        await callback.answer()
        return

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
@router.callback_query(
    lambda callback: callback.data == "back_to_bookings"
)
async def back_to_bookings(callback: CallbackQuery):
    await callback.message.delete()

    await callback.answer()

    await show_my_bookings(
        callback.message,
        callback.from_user.id
    )


# Отмена создания бронирования
@router.callback_query(
    Booking.confirming_booking,
    lambda callback: callback.data == "cancel_booking"
)
async def cancel_booking_callback(
    callback: CallbackQuery,
    state: FSMContext
):
    data = await state.get_data()
    if data.get("confirmation_message_id") != callback.message.message_id:
        await callback.answer("Эта кнопка больше не активна.", show_alert=True)
        return
    await state.clear()

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "❌ Создание бронирования отменено.",
        reply_markup=main_keyboard
    )

    await callback.answer()



