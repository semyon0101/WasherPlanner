### it will be, may be soon, may not:

```
WasherPlanner/
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
├── .env.example
└── backend/
    ├── main.py                  # Application entry point, middleware, routers
    │
    ├── core/
    │   ├── config.py            # Pydantic BaseSettings
    │   ├── database.py          # SQLAlchemy async engine, sessionmaker, Base
    │   ├── exceptions.py        # Exception handlers and HTTP classes
    │   └── security.py          # PyJWT encode/decode logic
    │
    ├── common/
    │   └── pagination.py        # Generic PageParams & PageResponse
    │
    └── modules/
        ├── auth/
        │   ├── router.py        # POST /auth/telegram
        │   ├── schemas.py       # BotAuthRequest, TokenResponse
        │   └── service.py       # User lookup/creation and JWT issuance
        │
        ├── users/
        │   ├── models.py        # User, Admin, DormitoryAdmin models
        │   ├── repository.py    # Database queries for users and role profiles
        │   ├── router.py        # /users endpoints
        │   └── schemas.py       # UserResponse, FloorUpdate
        │
        ├── infrastructure/
        │   ├── models.py        # Dormitory, Floor, Washer models
        │   ├── repository.py    # Queries for dormitories, floors, washers
        │   ├── router.py        # /dormitories, /floors, /washers
        │   └── schemas.py       # Infrastructure schemas
        │
        ├── bookings/
        │   ├── models.py        # Booking model & BookingStatus Enum
        │   ├── repository.py    # Locking queries (SELECT FOR UPDATE)
        │   ├── router.py        # /bookings endpoints
        │   ├── schemas.py       # BookingCreate, BookingPublicSlot, BookingAdminView
        │   └── service.py       # Overlap verification and business rules
        │
        └── issues/              # Жалобы, неисправности и обращения
            ├── models.py        # Issue model & IssueStatus / IssueTargetType Enums
            ├── repository.py    # Filtered queries for reports
            ├── router.py        # POST /issues, GET /issues, PATCH /issues/{id}/status
            ├── schemas.py       # IssueCreate, IssueResponse, IssueStatusUpdate
            └── service.py       # Access checks and status mutations
```

---

### Метод URL Назначение Доступ Request / Query

```
POST /api/v1/auth/telegram Авторизация/регистрация бота Header: X-Bot-Api-Secret Body: {"telegram_id": int}
GET /api/v1/users/me Данные текущего профиля Bearer <JWT> —
PATCH /api/v1/users/me/floor Изменить этаж Bearer <JWT> Body: {"floor_id": int}
GET /api/v1/users/me/bookings Мои бронирования Bearer <JWT> Query: ?page=1&page_size=10
GET /api/v1/users/{user_id} Профиль пользователя Admin, DormAdmin —
GET /api/v1/users/{user_id}/bookings Брони конкретного пользователя Admin, DormAdmin Query: ?page=1&page_size=10
GET /api/v1/dormitories Список общежитий Публичный / Bearer —
GET /api/v1/dormitories/{id} Инфо об общежитии и этажах Публичный / Bearer —
GET /api/v1/floors/{id} Инфо об этаже и машинах Публичный / Bearer —
GET /api/v1/washers/{id} Инфо о машине Публичный / Bearer —
GET /api/v1/washers/{id}/bookings Расписание машины на дату Bearer <JWT> Query: ?date=YYYY-MM-DD
POST /api/v1/bookings Создать бронь Bearer <JWT> Body: {"washer_id": int, "start_time": "...", "end_time": "..."}
GET /api/v1/bookings/{id} Информация о бронировании Владелец / Админ —
DELETE /api/v1/bookings/{id} Отменить бронь Владелец / Админ —
POST /api/v1/issues Отправить жалобу/проблему Bearer <JWT> Body: IssueCreate
GET /api/v1/issues Список жалоб для коменданта Admin, DormAdmin Query: ?status=OPEN&page=1
PATCH /api/v1/issues/{id}/status Сменить статус жалобы Admin, DormAdmin Body: {"status": "RESOLVED"}
```

---

### the divine prompt

```
Я думаю что бд будет состоять из нескольких таблиц:
1. User: primary int: id, BigInt: telegram_id, foreign key Floor | None: floor
2. Admin: primary int: id, foreign key User: user_id
3. Dormitory_Admin: primary int id, foreign key Dormitory: dormitory_id,  foreign key User: user_id
4. Dormitory: primary int: id, string: name, string: address
5. Floor: primary int: id, int: floor, foreign key Dormitory: dormitory_id
6. Washer: primary int: id, string: name, foreign key Floor: floor_id
7. Booking: primary int: id, foreign key Washer: washer_id, foreign key User: user_id, DateTime: start_time, DateTime: end_time,  enum('ACTIVE', 'CANCELLED', 'COMPLETED'): status
8. Issue: primary int: id, foreign key User: reporter_id, string: problem_link ( тип + ид), string: text, enum('OPEN', 'RESOLVED', 'REJECTED'): status, datetime: created_at

будет особенная логика проверки на start_time end_time
(при расширении будет сделана аутентификация через telegram widget)

В fastapi я бы хотел сделать несколько endpoints:
1. POST /api/v1/auth/telegram header (telegram bot secret key) body (telegram_id) response [JWT, user_id] 
2. PATCH /api/v1/users/me/floor изменить этаж header (JWT) body (floor_id)
3. GET /api/v1/users/{user_id}/bookings?page=[int]&page_size=[int] - page_size брони по результату response[<=page_size броней]
4. GET /api/v1/users/{user_id} информация об пользователе
5. GET /api/v1/dormitories информация об всех общежитиях
6. GET /api/v1/dormitories/{dormitory_id} информация об общежитии 
7. GET /api/v1/floors/{floor_id} информация об  этаже
8. GET /api/v1/washers/{washer_id} информация об машине
9. GET /api/v1/washers/{washer_id}/bookings&day=[date]&page=[int|None]&page_size=[int] page_size(или все) броней день в том числе с личной информацией response [<=page_size (все) брони на день]
10. GET /api/v1/bookings/{booking_id} информация об бронировании
11. POST /api/v1/bookings сделать бронь header (JWT) body (washer_id=[int] ,start_time=[DateTime],end_time=[DateTime])response [booking_id]
12. DELETE /api/v1/bookings/{id} отменить бронь header (JWT)

(при расширении будет сделана новые аргументы в /api/v1/usesr/auth
также можно добавить коментарии/жалобы к записи)

Можешь опять написать совое мнение по поводу данной структуры и написать структуру проекта
```

---
