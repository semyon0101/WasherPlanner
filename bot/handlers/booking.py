import uuid
import asyncio
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardRemove
)
from aiogram.fsm.context import FSMContext

from states import Booking
from data import buildings, bookings
from keyboards import (
    create_keyboard,
    create_calendar,
    confirm_keyboard,
    main_keyboard
)

router = Router()

# Защита от повторного нажатия кнопки подтверждения
processed_confirmations = set()

async def send_booking_reminder(bot, user_id, booking_id, start_datetime):
    # Напоминание должно прийти за 10 минут до начала
    reminder_time = start_datetime - timedelta(minutes=10)

    # Получаем текущее московское время
    now = datetime.now(ZoneInfo("Europe/Moscow"))

    # Вычисляем, сколько секунд осталось до напоминания
    delay = (reminder_time - now).total_seconds()

    # Если время ещё не наступило — ждём
    if delay > 0:
        await asyncio.sleep(delay)

    # Проверяем, существует ли ещё это бронирование
    for intervals in bookings.values():
        for booking in intervals:
            if booking["id"] == booking_id:

                await bot.send_message(
                    user_id,
                    "⏰ Напоминание!\n\n"
                    "Через 10 минут начнётся твоя стирка.\n"
                    f"Время начала: {start_datetime.strftime('%H:%M')}"
                )
                return


async def send_booking_end_notification(bot, user_id, booking_id, end_datetime):
    # Получаем текущее московское время
    now = datetime.now(ZoneInfo("Europe/Moscow"))

    # Вычисляем, сколько секунд осталось до окончания бронирования
    delay = (end_datetime - now).total_seconds()

    # Если время окончания ещё не наступило — ждём
    if delay > 0:
        await asyncio.sleep(delay)

    # Проверяем, существует ли ещё это бронирование
    for intervals in bookings.values():
        for booking in intervals:
            if booking["id"] == booking_id:

                await bot.send_message(
                    user_id,
                    "🔔 Время бронирования подошло к концу!\n\n"
                    "Запланированное время окончания стирки — "
                    f"{end_datetime.strftime('%H:%M')}.\n"
                    "Пожалуйста, забери бельё.\n\n"
                    "Это уведомление основано на расписании, "
                    "а не на показаниях датчика."
                )
                return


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


# Кнопка бронирования
@router.message(lambda message: message.text == "🧺 Забронировать стирку")
async def booking(message: Message, state: FSMContext):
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
    building = data["building"]

    if floor not in buildings[building]:
        await message.answer("Пожалуйста, выбери этаж с помощью кнопок.")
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
        f"📅 Выбери дату стирки в календаре "
        f"или введи её сообщением:",
        reply_markup=create_calendar(
            date.today().year,
            date.today().month
        )
    )


# Выбор даты
@router.message(Booking.choosing_date)
async def choose_date(message: Message, state: FSMContext):
    date_text = message.text.strip()

    try:
        try:
            selected_date = datetime.strptime(date_text, "%d.%m.%Y")
        except ValueError:
            selected_date = datetime.strptime(date_text, "%d.%m.%y")

    except ValueError:
        await message.answer(
            "Неверный формат даты. Введи дату так:\n"
            "08.12.2026 или 08.12.26"
        )
        return

    # Проверяем, не выбрана ли прошедшая дата
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()

    if selected_date.date() < today:
        await message.answer(
            "❌ Нельзя забронировать стиральную машину на прошедшую дату."
        )
        return

    date = selected_date.strftime("%d.%m.%Y")

    await state.update_data(date=date)

    data = await state.get_data()
    busy_intervals = get_busy_intervals(
    data["building"],
    data["floor"],
    data["washer"],
    data["date"]
    )

    if busy_intervals:
        intervals_text = "\n".join(busy_intervals)
    else:
        intervals_text = "Пока нет занятых интервалов."
        
    await state.set_state(Booking.choosing_time)
    await message.answer(
        f"📅 Дата: {date}\n\n"
        f"Занятое время:\n{intervals_text}\n\n"
        f"Теперь введи желаемый интервал стирки.\n"
        f"Формат: ЧЧ:ММ-ЧЧ:ММ\n"
        f"Например: 10:30-12:00"
    )    


# Переключение месяцев календаря
@router.callback_query(
    lambda callback: callback.data and
    (callback.data.startswith("prev_") or callback.data.startswith("next_"))
)
async def change_calendar(callback: CallbackQuery):
    action, year, month = callback.data.split("_")

    year = int(year)
    month = int(month)

    if action == "prev":
        month -= 1

        if month == 0:
            month = 12
            year -= 1

    else:
        month += 1

        if month == 13:
            month = 1
            year += 1

    current_date = date.today()

    if (year, month) < (current_date.year, current_date.month):
        await callback.answer("Нельзя выбрать прошедший месяц.")
        return

    await callback.message.edit_reply_markup(
        reply_markup=create_calendar(year, month)
    )

    await callback.answer()


# Выбор конкретного дня
@router.callback_query(
    lambda callback: callback.data and callback.data.startswith("day_")
)
async def choose_calendar_date(callback: CallbackQuery, state: FSMContext):
    _, year, month, day = callback.data.split("_")

    selected_date = date(int(year), int(month), int(day))

    if selected_date < date.today():
        await callback.answer("Нельзя выбрать прошедшую дату.")
        return

    date_text = selected_date.strftime("%d.%m.%Y")

    await state.update_data(date=date_text)

    data = await state.get_data()

    busy_intervals = get_busy_intervals(
    data["building"],
    data["floor"],
    data["washer"],
    date_text
    )   

    if busy_intervals:
        intervals_text = "\n".join(busy_intervals)
    else:
        intervals_text = "Пока нет занятых интервалов."

    await state.set_state(Booking.choosing_time)

    await callback.message.answer(
        f"📅 Выбрана дата: {date_text}\n\n"
        f"Занятое время:\n{intervals_text}\n\n"
        f"Теперь введи желаемый интервал стирки.\n"
        f"Формат: ЧЧ:ММ-ЧЧ:ММ\n"
        f"Например: 10:30-12:00"
    )

    await callback.answer()


# Выбор времени бронирования
@router.message(Booking.choosing_time)
async def choose_time(message: Message, state: FSMContext):
    time_text = message.text.strip()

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

    # Переводим время начала и окончания в минуты
    start_hours, start_minutes = map(int, start_time.split(":"))
    end_hours, end_minutes = map(int, end_time.split(":"))
    start_total = start_hours * 60 + start_minutes
    end_total = end_hours * 60 + end_minutes

    # Вычисляем дату окончания бронирования

    data = await state.get_data()

    booking_date = datetime.strptime(data["date"], "%d.%m.%Y").date()

    # Проверяем, не пытаемся ли забронировать время в прошлом
    now = datetime.now(ZoneInfo("Europe/Moscow"))

    start_datetime = datetime.combine(
        booking_date,
        datetime.strptime(start_time, "%H:%M").time()
    ).replace(tzinfo=ZoneInfo("Europe/Moscow"))

    if start_datetime <= now:
        await message.answer(
            "❌ Нельзя забронировать время, которое уже прошло.\n"
            "Выбери более позднее время."
        )
        return

    if end_total < start_total:
        end_date = booking_date + timedelta(days=1)
        duration = 24 * 60 - start_total + end_total
    else:
        end_date = booking_date
        duration = end_total - start_total

    end_date = end_date.strftime("%d.%m.%Y")

    # Вычисляем продолжительность бронирования
    if duration <= 0:
        await message.answer(
            "Время окончания должно быть позже времени начала. Попробуй ещё раз."
        )
        return
    if duration < 30:
        await message.answer(
            "Минимальная продолжительность бронирования — 30 минут."
        )
        return
    if duration > 180:
        await message.answer(
            "Максимальная продолжительность бронирования — 3 часа."
        )
        return
    
    # Получаем данные о выбранной машине и дате
    data = await state.get_data()

    booking_date = datetime.strptime(
        data["date"], "%d.%m.%Y"
    ).date()

    # Формируем полный интервал новой брони
    new_start = datetime.combine(
        booking_date,
        datetime.strptime(start_time, "%H:%M").time()
    )

    new_end = datetime.combine(
        booking_date,
        datetime.strptime(end_time, "%H:%M").time()
    )

    # Если окончание раньше начала — переходим на следующие сутки
    if new_end <= new_start:
        new_end += timedelta(days=1)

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

    await message.answer(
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


# Подтверждение бронирования
@router.callback_query(lambda callback: callback.data == "confirm_booking")
async def confirm_booking(callback: CallbackQuery, state: FSMContext):

    confirmation_key = (
        callback.from_user.id,
        callback.message.message_id
    )

    # Если это подтверждение уже обрабатывалось — останавливаемся
    if confirmation_key in processed_confirmations:
        await callback.answer("Эта бронь уже подтверждена.")
        return

    # Запоминаем подтверждение до выполнения дальнейших действий
    processed_confirmations.add(confirmation_key)

    data = await state.get_data()

    # Формируем ключ для словаря бронирований
    booking_key = (
        data["building"],
        data["floor"],
        data["washer"],
        data["date"]
    )

    bookings.setdefault(booking_key, []).append({
    "id": uuid.uuid4().hex[:8],
    "start_time": data["start_time"],
    "end_time": data["end_time"],
    "end_date": data["end_date"],
    "user_id": callback.from_user.id
    })

    # Формируем дату и время начала бронирования
    start_datetime = datetime.strptime(
        f"{data['date']} {data['start_time']}",
        "%d.%m.%Y %H:%M"
    ).replace(tzinfo=ZoneInfo("Europe/Moscow"))

    # Запускаем напоминание за 10 минут
    asyncio.create_task(
        send_booking_reminder(
            callback.bot,
            callback.from_user.id,
            bookings[booking_key][-1]["id"],
            start_datetime
        )
    )

    # Формируем дату и время окончания бронирования
    end_datetime = datetime.strptime(
        f"{data['end_date']} {data['end_time']}",
        "%d.%m.%Y %H:%M"
    ).replace(tzinfo=ZoneInfo("Europe/Moscow"))

    # Запускаем уведомление о запланированном окончании
    asyncio.create_task(
        send_booking_end_notification(
            callback.bot,
            callback.from_user.id,
            bookings[booking_key][-1]["id"],
            end_datetime
        )
    )

    await callback.message.answer(
        "✅ Бронирование успешно создано!\n\n"
        f"Корпус: {data['building']}\n"
        f"Этаж: {data['floor']}\n"
        f"Машина: {data['washer']}\n"
        f"Дата: {data['date']}\n"
        f"Время: {data['start_time']}–{data['end_time']}",
        reply_markup=main_keyboard
    )

    await state.clear()
    await callback.answer()




