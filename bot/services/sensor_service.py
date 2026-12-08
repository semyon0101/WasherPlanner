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