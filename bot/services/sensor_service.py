from datetime import datetime


def get_sensor_status(building, floor, washer_number):
    # Тестовые состояния для демонстрации
    test_statuses = {
        1: {
            "status": "activity",
            "description": "Обнаружена вибрация"
        },
        2: {
            "status": "no_activity",
            "description": "Вибрация не обнаружена"
        },
        3: {
            "status": "no_data",
            "description": "Нет данных от датчика"
        }
    }

    # Для остальных машин пока нет данных
    return test_statuses.get(
        washer_number,
        {
            "status": "no_data",
            "description": "Нет данных от датчика"
        }
    )

# Статусы соответствуют WasherOperatingStatus в Backend.
OPERATING_STATUS_LABELS = {
    "idle": "🟢 Простаивает",
    "starting": "🟡 Запускается",
    "washing": "🔵 Стирка",
    "rinsing": "💧 Полоскание",
    "spinning": "🌀 Отжим",
    "completed": "✅ Стирка завершена",
    "working_unknown": "⚙️ Работает, этап неизвестен",
}


def format_operating_status(washer, timezone):
    updated_at = washer["running_updated_at"]
    if updated_at is None:
        return "⚪ Нет показаний датчика"

    label = OPERATING_STATUS_LABELS.get(
        washer["operating_status"], "⚪ Неизвестное состояние"
    )
    local_time = datetime.fromisoformat(updated_at).astimezone(timezone)
    timestamp = local_time.strftime("%d.%m.%Y %H:%M:%S")

    if washer["sensor_data_stale"]:
        return (
            "⚠️ Показания устарели. Текущее состояние неизвестно.\n"
            f"Последнее известное состояние: {label}\n"
            f"Последнее показание: {timestamp}"
        )

    return f"{label}\nПоследнее показание: {timestamp}"
