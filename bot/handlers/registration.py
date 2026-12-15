
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext

from config import USE_BACKEND
from states import Registration
from keyboards import (
    main_keyboard,
    registration_dormitory_keyboard,
    registration_floor_keyboard
)
from services.laundry_service import laundry_service
from services.user_service import user_service
from services.session_service import get_access_token
from services.api_client import APIError


router = Router()


# Начало регистрации
async def start_registration(
    message: Message,
    state: FSMContext,
    access_token: str
):
    dormitories = await laundry_service.get_dormitories(
        access_token
    )

    if not dormitories:
        await state.clear()
        await message.answer(
            "Общежития пока не добавлены в систему.",
            reply_markup=ReplyKeyboardRemove()
        )
        return

    await state.set_state(Registration.choosing_dormitory)

    await state.update_data(
        dormitory_ids=[d["id"] for d in dormitories]
    )

    await message.answer(
        "Для начала работы выбери общежитие, "
        "в котором ты проживаешь.",
        reply_markup=ReplyKeyboardRemove()
    )

    await message.answer(
        "Выбери общежитие:",
        reply_markup=registration_dormitory_keyboard(
            dormitories
        )
    )


# Выбор общежития
@router.callback_query(
    Registration.choosing_dormitory,
    F.data.startswith("reg_dorm_")
)
async def choose_dormitory(
    callback: CallbackQuery,
    state: FSMContext
):
    if not USE_BACKEND:
        await callback.answer()
        return

    await callback.answer()

    access_token = get_access_token(callback.from_user.id)

    if not access_token:
        await state.clear()
        await callback.message.answer(
            "Сессия завершена. Нажми /start."
        )
        return

    dormitory_id = int(callback.data.split("_")[-1])
    data = await state.get_data()

    if dormitory_id not in data.get("dormitory_ids", []):
        await callback.message.answer(
            "Выбери общежитие из списка."
        )
        return

    try:
        dormitory = await laundry_service.get_dormitory(
            dormitory_id,
            access_token
        )

        floors = dormitory["floors"]

        if not floors:
            await callback.message.answer(
                "В этом общежитии пока нет этажей. "
                "Выбери другое общежитие."
            )
            return

        await state.update_data(
            dormitory_id=dormitory_id,
            dormitory_name=dormitory["name"],
            floors=floors
        )

        await state.set_state(Registration.choosing_floor)

        await callback.message.edit_text(
            f"Общежитие: {dormitory['name']}\n\n"
            "Выбери этаж проживания:",
            reply_markup=registration_floor_keyboard(floors)
        )

    except APIError:
        await callback.message.answer(
            "Не удалось загрузить этажи. Попробуй ещё раз."
        )


# Выбор этажа
@router.callback_query(
    Registration.choosing_floor,
    F.data.startswith("reg_floor_")
)
async def choose_floor(
    callback: CallbackQuery,
    state: FSMContext
):
    if not USE_BACKEND:
        await callback.answer()
        return

    await callback.answer()

    access_token = get_access_token(callback.from_user.id)

    if not access_token:
        await state.clear()
        await callback.message.answer(
            "Сессия завершена. Нажми /start."
        )
        return

    floor_id = int(callback.data.split("_")[-1])
    data = await state.get_data()

    floor = next(
        (
            f for f in data.get("floors", [])
            if f["id"] == floor_id
        ),
        None
    )

    if floor is None:
        await callback.message.answer(
            "Выбери этаж из списка."
        )
        return

    try:
        await user_service.change_floor(
            floor_id,
            access_token
        )

        await state.clear()

        await callback.message.edit_text(
            "✅ Регистрация завершена!\n\n"
            f"Общежитие: {data['dormitory_name']}\n"
            f"Этаж: {floor['number']}"
        )

        await callback.message.answer(
            "Добро пожаловать в Laundry Booking!",
            reply_markup=main_keyboard
        )

    except APIError:
        await callback.message.answer(
            "Не удалось сохранить этаж. Попробуй ещё раз."
        )


# Возвращение к выбору общежития
@router.callback_query(
    Registration.choosing_floor,
    F.data == "reg_back"
)
async def back_to_dormitories(
    callback: CallbackQuery,
    state: FSMContext
):
    await callback.answer()

    if not USE_BACKEND:
        return

    access_token = get_access_token(callback.from_user.id)

    if not access_token:
        await state.clear()
        await callback.message.answer(
            "Сессия завершена. Нажми /start."
        )
        return

    try:
        await start_registration(
            callback.message,
            state,
            access_token
        )

        await callback.message.edit_reply_markup(
            reply_markup=None
        )

    except APIError:
        await callback.message.answer(
            "Не удалось загрузить общежития."
        )
