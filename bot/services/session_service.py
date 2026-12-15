user_sessions = {}


def save_session(telegram_id: int, session: dict):
    user_sessions[telegram_id] = session


def get_access_token(telegram_id: int):
    session = user_sessions.get(telegram_id)

    if session is None:
        return None

    return session.get("access_token")


def clear_session(telegram_id: int):
    user_sessions.pop(telegram_id, None)