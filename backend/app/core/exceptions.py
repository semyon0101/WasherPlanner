class TelegramTokenError(Exception):
    """The telegram's token error"""


class JWTCreateError(Exception):
    """General error with jwt creations"""


class JWTReadError(Exception):
    """General error with jwt reading"""


class JWTExpiredError(JWTReadError):
    """JWT was expired"""


class JWTInvalidError(JWTReadError):
    """JWT can't be decoded"""
