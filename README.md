# WasherPlanner

Backend для бронирования стиральных машин в общежитиях. Клиент — Telegram-бот, который ходит в REST API от имени пользователя. Стек: FastAPI, SQLAlchemy (синхронный), PostgreSQL.

## Что нужно сделать

- [ ] **1. Фундамент**
  - [ ] дописать зависимости в `requirements.txt`: `sqlalchemy`, `psycopg[binary]`, `pydantic-settings`, `pyjwt`, `uvicorn`
  - [ ] в `core/config.py` сменить драйвер `asyncpg` на `psycopg`
  - [ ] PostgreSQL в `docker-compose.yaml`
  - [ ] `Dockerfile` для backend и второй сервис в `docker-compose.yaml` (можно в конце, когда приложение уже работает локально)
  - [ ] `.env` из `.env.example`
  - [ ] удалить `modules/dormitories/`, модель `Dormitory` перенести в `infrastructure`
  - [ ] `main.py`: подключить роутеры под `/api/v1`, вызвать `Base.metadata.create_all`
- [ ] **2. Модели** всех восьми таблиц
  - [x] `User`, `Admin`, `DormitoryAdmin` (остались правки)
  - [ ] `Dormitory`, `Floor`, `Washer`
  - [ ] `Booking`
  - [ ] `Issue`
- [ ] **3. Пользователи и вход**: `users/dependencies.py`, модуль `auth`, модуль `users`
- [ ] **4. Общежития, этажи, машины** — только чтение
- [ ] **5. Брони** — создание с проверками, список с фильтрами, отмена
- [ ] **6. Жалобы**

Не входит в MVP, будет позже: создание и изменение общежитий, этажей, машин и назначение админов через API; заметка и контакт в брони; репутация; журнал действий; фото к жалобам; Alembic и pytest.

## Структура

```
backend/
├── main.py                 # приложение, подключение роутеров, создание таблиц
├── core/                   # без чего приложение не запустится
│   ├── config.py           # настройки из .env
│   ├── database.py         # движок, сессия, Base, get_db
│   ├── security.py         # JWT, проверка секрета бота
│   └── exceptions.py       # HTTP-исключения
├── common/                 # полезное, но не критичное
│   └── pagination.py       # параметры страницы, обёртка ответа
└── modules/
    ├── __init__.py         # импорт всех models.py
    ├── infrastructure/     # models, repository, schemas, router
    ├── users/              # models, repository, schemas, router, dependencies
    ├── auth/               # schemas, router, service
    ├── bookings/           # models, repository, schemas, router, service
    └── issues/             # models, repository, schemas, router, service
```

### Слои внутри модуля

| Файл            | Отвечает за                                                   |
| --------------- | ------------------------------------------------------------- |
| `router.py`     | адреса, аргументы, коды ответов                               |
| `service.py`    | бизнес-правила и `commit` (есть только там, где есть правила) |
| `repository.py` | запросы к базе, только `flush`                                |
| `models.py`     | таблицы                                                       |
| `schemas.py`    | вид JSON на входе и выходе                                    |

### Зависимости между модулями

| Модуль           | Зависит от                                              |
| ---------------- | ------------------------------------------------------- |
| `infrastructure` | `core`                                                  |
| `users`          | `core`, `infrastructure`                                |
| `auth`           | `core`, `users`                                         |
| `bookings`       | `core`, `common`, `users`, `infrastructure`             |
| `issues`         | `core`, `common`, `users`, `infrastructure`, `bookings` |

## Таблицы

| Таблица            | Поля                                                                                                                   |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------- |
| `users`            | id, telegram_id (уникальный), floor_id (может быть пустым), created_at                                                 |
| `admins`           | id, user_id (уникальный), created_at                                                                                   |
| `dormitory_admins` | id, user_id, dormitory_id, created_at; пара (user_id, dormitory_id) уникальна                                          |
| `dormitories`      | id, name, address, timezone                                                                                            |
| `floors`           | id, number, dormitory_id; пара (dormitory_id, number) уникальна                                                        |
| `washers`          | id, name, description, floor_id, is_available, is_running, running_updated_at                                          |
| `bookings`         | id, washer_id, user_id, start_time, end_time, status: ACTIVE / CANCELLED, created_at, cancelled_at                     |
| `issues`           | id, reporter_id, target_type: WASHER / BOOKING / USER, target_id, text, status: OPEN / RESOLVED / REJECTED, created_at |

Время хранится в UTC. Общежитие пользователя определяется через `user.floor_id -> floor.dormitory_id`. Статус «завершена» у брони не хранится, а вычисляется: конец брони уже прошёл.

У машины два независимых признака. `is_available` хранится в таблице: машину можно бронировать (админ выключает его при поломке). `is_running` тоже хранится: машина работает прямо сейчас. Его будет выставлять датчик на машине, вместе с временем последнего обновления `running_updated_at`; до появления датчика поле остаётся `false`. На возможность бронирования `is_running` не влияет.

## API

Общий префикс — `/api/v1`. «JWT» означает заголовок `Authorization: Bearer <токен>`; такой эндпоинт доступен любому вошедшему пользователю, если не указано иное. Без токена доступен только вход.

### Вход

| Эндпоинт              | Аргументы           | Доступ                       | Ответ                                                       |
| --------------------- | ------------------- | ---------------------------- | ----------------------------------------------------------- |
| `POST /auth/telegram` | тело: `telegram_id` | заголовок `X-Bot-Api-Secret` | токен и `user_id`; пользователь создаётся, если его не было |

### Пользователи

| Эндпоинт                | Аргументы        | Доступ | Ответ                                      |
| ----------------------- | ---------------- | ------ | ------------------------------------------ |
| `GET /users/me`         | —                | JWT    | свой профиль с `telegram_id`               |
| `PATCH /users/me/floor` | тело: `floor_id` | JWT    | свой профиль                               |
| `GET /users/{user_id}`  | путь: `user_id`  | JWT    | профиль без `telegram_id` (админу — с ним) |

### Общежития, этажи, машины

| Эндпоинт                          | Аргументы            | Доступ | Ответ               |
| --------------------------------- | -------------------- | ------ | ------------------- |
| `GET /dormitories`                | —                    | JWT    | список общежитий    |
| `GET /dormitories/{dormitory_id}` | путь: `dormitory_id` | JWT    | общежитие с этажами |
| `GET /floors/{floor_id}`          | путь: `floor_id`     | JWT    | этаж с машинами     |
| `GET /washers/{washer_id}`        | путь: `washer_id`    | JWT    | машина: доступна ли, работает ли сейчас |

### Брони

| Эндпоинт                        | Аргументы                                                                                | Доступ                  | Ответ                                   |
| ------------------------------- | ---------------------------------------------------------------------------------------- | ----------------------- | --------------------------------------- |
| `GET /bookings`                 | запрос, все необязательные: `user_id`, `washer_id`, `date`, `hours`, `page`, `page_size` | JWT                     | страница броней                         |
| `POST /bookings`                | тело: `washer_id`, `start_time`, `end_time`                                              | JWT                     | созданная бронь; 409, если время занято |
| `GET /bookings/{booking_id}`    | путь: `booking_id`                                                                       | JWT                     | бронь                                   |
| `DELETE /bookings/{booking_id}` | путь: `booking_id`                                                                       | JWT, владелец или админ | бронь отменена                          |

Фильтры `GET /bookings`:

- `user_id` — брони одного пользователя (свои — со своим id);
- `washer_id` + `date` — расписание машины на день по часовому поясу общежития;
- `hours` — только неотменённые брони, которые ещё не закончились и начинаются не позже чем через `hours` часов (для напоминаний бота).

В ответе у брони видны время и `user_id` владельца.

### Жалобы

| Эндпоинт                          | Аргументы                                              | Доступ     | Ответ            |
| --------------------------------- | ------------------------------------------------------ | ---------- | ---------------- |
| `POST /issues`                    | тело: `target_type`, `target_id`, `text`               | JWT        | созданная жалоба |
| `GET /issues`                     | запрос: `status` (необязательный), `page`, `page_size` | JWT, админ | страница жалоб   |
| `PATCH /issues/{issue_id}/status` | путь: `issue_id`; тело: `status`                       | JWT, админ | жалоба           |

Админ общежития видит жалобы только своего общежития.

## Правила бронирования

- Бронь задаётся двумя точками: начало и конец, с точностью до минуты.
- Конец позже начала; длительность от 30 минут до 3 часов.
- Нельзя бронировать в прошлом и дальше 14 дней вперёд.
- Не более 3 будущих броней у одного пользователя.
- Бронировать можно только доступную машину (`is_available`).
- Брони одной машины не пересекаются; проверка идёт в транзакции с блокировкой строки машины.
- Отменить можно будущую или идущую бронь.

## Запуск

Заработает после шага 1. В итоге одна команда поднимает и базу, и backend:

```
cp .env.example .env          # заполнить секреты
docker compose up --build
```

Во время разработки удобнее держать в Docker только базу, а приложение запускать локально с перезагрузкой при изменениях:

```
docker compose up -d db
uvicorn backend.main:app --reload
```

Документация API: `http://localhost:8000/docs`.
