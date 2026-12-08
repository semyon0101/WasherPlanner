from aiogram import Router
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from states import Complaint
from data import buildings, bookings, complaints
from keyboards import create_keyboard, main_keyboard

router = Router()

@router.message(lambda message: message.text == "⚠️ Пожаловаться на машину")
async def start_complaint(message: Message, state: FSMContext):
    await state.set_state(Complaint.choosing_building)

    await message.answer(
        "⚠️ На какую стиральную машину хочешь пожаловаться?\n\n"
        "Сначала выбери корпус:",
        reply_markup=create_keyboard(list(buildings.keys()))
    )


@router.message(Complaint.choosing_building)
async def choose_complaint_building(message: Message, state: FSMContext):
    if message.text not in buildings:
        await message.answer("Пожалуйста, выбери корпус с помощью кнопки.")
        return

    await state.update_data(building=message.text)

    floors = list(buildings[message.text].keys())

    await state.set_state(Complaint.choosing_floor)

    await message.answer(
        "Выбери этаж:",
        reply_markup=create_keyboard(floors)
    )


@router.message(Complaint.choosing_floor)
async def choose_complaint_floor(message: Message, state: FSMContext):
    data = await state.get_data()
    building = data["building"]

    floors = buildings[building]

    if message.text not in floors:
        await message.answer("Пожалуйста, выбери этаж с помощью кнопки.")
        return

    await state.update_data(floor=message.text)

    washer_count = floors[message.text]

    washers = [
        f"Стиральная машина {number}"
        for number in range(1, washer_count + 1)
    ]

    await state.set_state(Complaint.choosing_washer)

    await message.answer(
        "Выбери стиральную машину:",
        reply_markup=create_keyboard(washers)
    )


@router.message(Complaint.choosing_washer)
async def choose_complaint_washer(message: Message, state: FSMContext):
    data = await state.get_data()

    building = data["building"]
    floor = data["floor"]
    washer = message.text

    washer_count = buildings[building][floor]
    washers = [
        f"Стиральная машина {number}"
        for number in range(1, washer_count + 1)
    ]

    if washer not in washers:
        await message.answer("Пожалуйста, выбери машину с помощью кнопки.")
        return

    now = datetime.now(ZoneInfo("Europe/Moscow"))
    eligible_bookings = []

    for key, intervals in bookings.items():
        key_building, key_floor, key_washer, booking_date = key

        if (key_building, key_floor, key_washer) != (building, floor, washer):
            continue

        start_date = datetime.strptime(booking_date, "%d.%m.%Y").date()

        for interval in intervals:
            start = datetime.combine(
                start_date,
                interval["start_time"],
                tzinfo=ZoneInfo("Europe/Moscow")
            )

            end_date = datetime.strptime(
                interval["end_date"], "%d.%m.%Y"
            ).date()

            end = datetime.combine(
                end_date,
                interval["end_time"],
                tzinfo=ZoneInfo("Europe/Moscow")
            )

            if (
                interval["user_id"] != message.from_user.id
                and start <= now - timedelta(minutes=10)
                and now < end
            ):
                eligible_bookings.append(interval)

    if not eligible_bookings:
        await message.answer(
            "На эту машину сейчас нет подходящей активной брони, "
            "на которую можно подать жалобу.",
            reply_markup=main_keyboard
        )
        await state.clear()
        return

    await state.update_data(
        washer=washer,
        booking_id=eligible_bookings[0]["id"]
    )

    await state.set_state(Complaint.sending_photo)

    await message.answer(
        "Пришли фотографию стиральной машины, "
        "чтобы подтвердить жалобу."
    )


@router.message(Complaint.sending_photo)
async def receive_complaint_photo(message: Message, state: FSMContext):
    if not message.photo:
        await message.answer("Пожалуйста, отправь именно фотографию.")
        return

    photo_id = message.photo[-1].file_id

    await state.update_data(photo_id=photo_id)
    await state.set_state(Complaint.entering_description)

    await message.answer(
        "Можешь добавить описание жалобы или нажать «Пропустить».",
        reply_markup=create_keyboard(["Пропустить"])
    )


@router.message(Complaint.entering_description)
async def receive_complaint_description(message: Message, state: FSMContext):
    description = "" if message.text == "Пропустить" else message.text

    if not description:
        description = "Описание не указано"

    await state.update_data(description=description)
    await state.set_state(Complaint.confirming)

    data = await state.get_data()

    await message.answer(
        f"Проверь жалобу:\n\n"
        f"Корпус: {data['building']}\n"
        f"Этаж: {data['floor']}\n"
        f"Машина: {data['washer']}\n"
        f"Описание: {description}\n\n"
        f"Отправить жалобу?",
        reply_markup=create_keyboard([
            "✅ Отправить жалобу",
            "❌ Отменить"
        ])
    )