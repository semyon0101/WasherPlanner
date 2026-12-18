from aiogram.fsm.state import State, StatesGroup


class Booking(StatesGroup):
    choosing_building = State()
    choosing_floor = State()
    choosing_washer = State()
    choosing_date = State()
    choosing_time = State()
    confirming_booking = State()


class SensorStatus(StatesGroup):
    choosing_building = State()
    choosing_floor = State()
    viewing_status = State()


class Complaint(StatesGroup):
    choosing_building = State()
    choosing_floor = State()
    choosing_washer = State()
    entering_description = State()
    confirming = State()
    viewing_issues = State()


class Registration(StatesGroup):
    choosing_dormitory = State()
    choosing_floor = State()