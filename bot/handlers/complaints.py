from datetime import datetime, UTC

from aiogram import Router
from aiogram.types import Message, CallbackQuery, ReplyKeyboardRemove
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from config import USE_BACKEND
from states import Complaint
from data import buildings, complaints
from keyboards import create_keyboard, main_keyboard
from services.api_client import APIError
from services.issue_service import issue_service
from services.laundry_service import laundry_service
from services.session_service import get_access_token

router = Router()

BACK = "⬅️ Главное меню"
PREVIOUS_PAGE = "⬅️ Предыдущая"
NEXT_PAGE = "Следующая ➡️"
PAGE_SIZE = 5
STATUS_LABELS = {
    "OPEN": "Открыта",
    "RESOLVED": "Решена",
    "REJECTED": "Отклонена",
}
processing = set()


async def back_to_menu(message, state):
    await state.clear()
    await message.answer("🏠 Главное меню", reply_markup=main_keyboard)


async def require_token(user_id, message, state):
    token = get_access_token(user_id)
    if not token:
        await state.clear()
        await message.answer(
            "Необходимо авторизоваться. Нажми /start.", reply_markup=main_keyboard
        )
    return token


async def show_error(message, state, error):
    if error.status_code == 401:
        await state.clear()
        await message.answer("Сессия истекла. Нажми /start.", reply_markup=main_keyboard)
    elif error.status_code == 403:
        await message.answer("У тебя нет доступа к этому действию.")
    elif error.status_code == 404:
        await message.answer("Запись не найдена. Вернись в главное меню.")
    else:
        await message.answer("Не удалось получить данные с сервера. Попробуй позже.")


@router.message(lambda message: message.text == "⚠️ Пожаловаться на машину")
async def start_complaint(message: Message, state: FSMContext):
    await state.clear()
    if USE_BACKEND:
        token = await require_token(message.from_user.id, message, state)
        if not token:
            return
        try:
            dormitories = await laundry_service.get_dormitories(token)
        except APIError as error:
            await show_error(message, state, error)
            return
        options = {
            f"{dormitory['name']} (ID: {dormitory['id']})": dormitory["id"]
            for dormitory in dormitories
        }
        if not options:
            await message.answer("В каталоге пока нет общежитий.", reply_markup=main_keyboard)
            return
        await state.update_data(complaint_buildings=options)
        labels = list(options)
    else:
        labels = list(buildings)

    await state.set_state(Complaint.choosing_building)
    await message.answer(
        "⚠️ Выбери общежитие, в котором находится стиральная машина:",
        reply_markup=create_keyboard([*labels, BACK])
    )


@router.message(Complaint.choosing_building)
async def choose_complaint_building(message: Message, state: FSMContext):
    if message.text == BACK:
        await back_to_menu(message, state)
        return
    building = message.text
    data = await state.get_data()

    if USE_BACKEND:
        token = await require_token(message.from_user.id, message, state)
        if not token:
            return
        options = data.get("complaint_buildings", {})
        if building not in options:
            await message.answer("Выбери общежитие с помощью кнопки.")
            return
        try:
            dormitory = await laundry_service.get_dormitory(options[building], token)
        except APIError as error:
            await show_error(message, state, error)
            return
        floor_options = {
            f"Этаж {floor['number']}": floor["id"]
            for floor in dormitory["floors"]
        }
        building = dormitory["name"]
        await state.update_data(complaint_floors=floor_options)
        floors = list(floor_options)
    else:
        if building not in buildings:
            await message.answer("Выбери корпус с помощью кнопки.")
            return
        floors = list(buildings[building])

    if not floors:
        await message.answer("В общежитии пока нет этажей.")
        return
    await state.update_data(building=building)
    await state.set_state(Complaint.choosing_floor)
    await message.answer("Выбери этаж:", reply_markup=create_keyboard([*floors, BACK]))


@router.message(Complaint.choosing_floor)
async def choose_complaint_floor(message: Message, state: FSMContext):
    if message.text == BACK:
        await back_to_menu(message, state)
        return
    data = await state.get_data()
    floor = message.text

    if USE_BACKEND:
        token = await require_token(message.from_user.id, message, state)
        if not token:
            return
        options = data.get("complaint_floors", {})
        if floor not in options:
            await message.answer("Выбери этаж с помощью кнопки.")
            return
        try:
            floor_data = await laundry_service.get_floor(options[floor], token)
        except APIError as error:
            await show_error(message, state, error)
            return
        washer_options = {
            f"{washer['name']} (ID: {washer['id']})": washer["id"]
            for washer in floor_data["washers"]
        }
        await state.update_data(complaint_washers=washer_options)
        washers = list(washer_options)
    else:
        floors = buildings.get(data["building"], {})
        if floor not in floors:
            await message.answer("Выбери этаж с помощью кнопки.")
            return
        washers = [
            f"Стиральная машина {number}"
            for number in range(1, floors[floor] + 1)
        ]

    if not washers:
        await message.answer("На этом этаже пока нет стиральных машин.")
        return

    await state.update_data(floor=floor, complaint_washer_labels=washers)
    await state.set_state(Complaint.choosing_washer)
    await message.answer(
        "Выбери стиральную машину:",
        reply_markup=create_keyboard([*washers, BACK])
    )


@router.message(Complaint.choosing_washer)
async def choose_complaint_washer(message: Message, state: FSMContext):
    if message.text == BACK:
        await back_to_menu(message, state)
        return
    data = await state.get_data()
    washer = message.text
    if washer not in data.get("complaint_washer_labels", []):
        await message.answer("Выбери стиральную машину с помощью кнопки.")
        return

    if USE_BACKEND:
        await state.update_data(washer_id=data["complaint_washers"][washer])
    await state.update_data(washer=washer)
    await state.set_state(Complaint.entering_description)
    await message.answer(
        "Опиши проблему текстовым сообщением (до 4000 символов).\n"
        "Например, машина не запускается или не сливает воду.\n\n"
        "В текущей версии фотографию прикрепить нельзя.",
        reply_markup=create_keyboard([BACK])
    )


@router.message(Complaint.entering_description)
async def receive_complaint_description(message: Message, state: FSMContext):
    if message.text == BACK:
        await back_to_menu(message, state)
        return
    description = (message.text or "").strip()
    if not description or len(description) > 4000 or "\x00" in description:
        await message.answer("Введи непустое описание длиной до 4000 символов.")
        return

    await state.update_data(description=description)
    data = await state.get_data()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Отправить", callback_data="issue_confirm"),
        InlineKeyboardButton(text="❌ Отменить", callback_data="issue_cancel"),
    ]])
    # Сначала показываем объект жалобы, затем весь текст отдельными сообщениями.
    await message.answer(
        f"Корпус: {data['building']}\nЭтаж: {data['floor']}\nМашина: {data['washer']}\n\n"
        "Проверь описание жалобы:",
        reply_markup=ReplyKeyboardRemove()
    )
    for offset in range(0, len(description), 1800):
        await message.answer(description[offset:offset + 1800])
    confirmation = await message.answer("Отправить жалобу?", reply_markup=keyboard)
    await state.update_data(complaint_confirmation_id=confirmation.message_id)
    await state.set_state(Complaint.confirming)


@router.callback_query(Complaint.confirming, lambda callback: callback.data == "issue_confirm")
async def confirm_complaint(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("complaint_confirmation_id") != callback.message.message_id:
        await callback.answer("Эта кнопка больше не активна.", show_alert=True)
        return

    key = (callback.from_user.id, callback.message.message_id)
    if key in processing:
        await callback.answer("Жалоба уже отправляется.")
        return
    processing.add(key)

    try:
        if USE_BACKEND:
            token = await require_token(callback.from_user.id, callback.message, state)
            if not token:
                await callback.answer()
                return
            try:
                issue = await issue_service.create_washer_issue(
                    data["washer_id"], data["description"], token
                )
            except APIError as error:
                await state.clear()
                await callback.message.edit_reply_markup(reply_markup=None)
                if error.status_code == 401:
                    text = "Сессия истекла. Нажми /start."
                elif error.status_code == 404:
                    text = "Стиральная машина не найдена."
                elif error.status_code in (400, 403, 422):
                    text = "Сервер отклонил жалобу. Проверь описание и выбранную машину."
                else:
                    text = (
                        "Не удалось подтвердить отправку. "
                        "Проверь «Мои жалобы» перед повторной отправкой."
                    )
                await callback.message.answer(text, reply_markup=main_keyboard)
                await callback.answer()
                return
            prefix = ""
        else:
            issue = {
                "id": len(complaints) + 1,
                "reporter_id": callback.from_user.id,
                "target_type": "WASHER",
                "target_id": data["washer"],
                "text": data["description"],
                "status": "OPEN",
                "created_at": datetime.now(UTC).isoformat(),
            }
            complaints.append(issue)
            prefix = "Демонстрационный режим.\n"

        await state.clear()
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"{prefix}✅ Жалоба №{issue['id']} принята.\n"
            f"Статус: {STATUS_LABELS.get(issue['status'], issue['status'])}.\n"
            "Следить за её состоянием можно в разделе «Мои жалобы».",
            reply_markup=main_keyboard
        )
        await callback.answer()
    finally:
        processing.discard(key)


@router.callback_query(Complaint.confirming, lambda callback: callback.data == "issue_cancel")
async def cancel_complaint(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("complaint_confirmation_id") != callback.message.message_id:
        await callback.answer("Эта кнопка больше не активна.", show_alert=True)
        return
    if (callback.from_user.id, callback.message.message_id) in processing:
        await callback.answer("Отправка уже началась.")
        return
    await state.clear()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("Жалоба отменена.", reply_markup=main_keyboard)
    await callback.answer()


@router.callback_query(lambda callback: callback.data in ("issue_confirm", "issue_cancel"))
async def expired_complaint(callback: CallbackQuery):
    await callback.answer("Эта кнопка больше не активна.", show_alert=True)


async def show_my_issues_page(message, state, page):
    if USE_BACKEND:
        token = await require_token(message.from_user.id, message, state)
        if not token:
            return
        try:
            result = await issue_service.get_my_issues(token, page=page, page_size=PAGE_SIZE)
        except APIError as error:
            await show_error(message, state, error)
            return
        items, total_pages = result["items"], result["total_pages"]
        if page > total_pages:
            await show_my_issues_page(message, state, total_pages)
            return
    else:
        items = [issue for issue in reversed(complaints) if issue["reporter_id"] == message.from_user.id]
        total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, total_pages)
        items = items[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]

    if not items:
        await state.clear()
        await message.answer("У тебя пока нет жалоб.", reply_markup=main_keyboard)
        return

    for issue in items:
        status = STATUS_LABELS.get(issue["status"], issue["status"])
        target_type = {
            "WASHER": "Стиральная машина", "BOOKING": "Бронирование", "USER": "Пользователь"
        }.get(issue["target_type"], "Объект")
        await message.answer(
            f"Жалоба №{issue['id']}\n"
            f"Объект: {target_type} ({issue['target_id']})\n"
            f"Статус: {status}"
        )
        for offset in range(0, len(issue["text"]), 1800):
            await message.answer(issue["text"][offset:offset + 1800])
    buttons = []
    if page > 1:
        buttons.append(PREVIOUS_PAGE)
    if page < total_pages:
        buttons.append(NEXT_PAGE)
    buttons.append(BACK)
    await state.update_data(issue_page=page, issue_total_pages=total_pages)
    await state.set_state(Complaint.viewing_issues)
    label = "" if USE_BACKEND else "Демонстрационный режим.\n"
    await message.answer(
        f"{label}Страница {page} из {total_pages}",
        reply_markup=create_keyboard(buttons)
    )


@router.message(lambda message: message.text == "📋 Мои жалобы")
async def my_issues(message: Message, state: FSMContext):
    await state.clear()
    await show_my_issues_page(message, state, 1)


@router.message(Complaint.viewing_issues)
async def navigate_issues(message: Message, state: FSMContext):
    if message.text == BACK:
        await back_to_menu(message, state)
        return
    data = await state.get_data()
    page, total_pages = data["issue_page"], data["issue_total_pages"]
    if message.text == PREVIOUS_PAGE and page > 1:
        await show_my_issues_page(message, state, page - 1)
    elif message.text == NEXT_PAGE and page < total_pages:
        await show_my_issues_page(message, state, page + 1)
    else:
        await message.answer("Воспользуйся кнопками меню.")
