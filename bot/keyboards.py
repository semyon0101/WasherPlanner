import calendar

from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)


def create_calendar(year, month):
    calendar_rows = []

    month_name = calendar.month_name[month]

    calendar_rows.append([
        InlineKeyboardButton(
            text="⬅️",
            callback_data=f"prev_{year}_{month}"
        ),
        InlineKeyboardButton(
            text=f"{month_name} {year}",
            callback_data="ignore"
        ),
        InlineKeyboardButton(
            text="➡️",
            callback_data=f"next_{year}_{month}"
        )
    ])

    calendar_rows.append([
        InlineKeyboardButton(text=day, callback_data="ignore")
        for day in ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    ])

    month_days = calendar.monthcalendar(year, month)

    for week in month_days:
        row = []

        for day in week:
            if day == 0:
                row.append(
                    InlineKeyboardButton(
                        text=" ",
                        callback_data="ignore"
                    )
                )
            else:
                row.append(
                    InlineKeyboardButton(
                        text=str(day),
                        callback_data=f"day_{year}_{month}_{day}"
                    )
                )

        calendar_rows.append(row)

    return InlineKeyboardMarkup(inline_keyboard=calendar_rows)


def create_keyboard(buttons):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=button)]
            for button in buttons
        ],
        resize_keyboard=True
    )


def confirm_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить",
                    callback_data="confirm_booking"
                ),
                InlineKeyboardButton(
                    text="❌ Отменить",
                    callback_data="cancel_booking"
                )
            ]
        ]
    )


def delete_confirm_keyboard(booking_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, отменить",
                    callback_data=f"confirm_delete_{booking_id}"
                ),
                InlineKeyboardButton(
                    text="↩️ Назад",
                    callback_data="back_to_bookings"
                )
            ]
        ]
    )


main_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🧺 Забронировать стирку")],
        [KeyboardButton(text="📅 Мои бронирования")],
        [KeyboardButton(text="📡 Состояние стиральных машин")],
        [KeyboardButton(text="⚠️ Пожаловаться на машину")],
        [KeyboardButton(text="📋 Мои жалобы")],
        [KeyboardButton(text="ℹ️ Помощь")]
    ],
    resize_keyboard=True
)


korpus_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Корпус 1")],
        [KeyboardButton(text="Корпус 2")],
        [KeyboardButton(text="Корпус 8")]
    ],
    resize_keyboard=True
)



def registration_dormitory_keyboard(dormitories):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=dormitory["name"],
                    callback_data=f"reg_dorm_{dormitory['id']}"
                )
            ]
            for dormitory in dormitories
        ]
    )


def registration_floor_keyboard(floors):
    rows = [
        [
            InlineKeyboardButton(
                text=f"Этаж {floor['number']}",
                callback_data=f"reg_floor_{floor['id']}"
            )
        ]
        for floor in floors
    ]

    rows.append([
        InlineKeyboardButton(
            text="⬅️ Назад",
            callback_data="reg_back"
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)
