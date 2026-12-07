"""The app API's error type, in its own module so that route mixins (public_data_api) raise the very class AppApi.handle
catches. The server runs as `python -m food_trends.app_api`, where that module is __main__: a class defined there is a
second copy of food_trends.app_api.ApiError, and an error raised with the other copy became a 500 (FS-ORACLE-1, production)."""
from . import app_contract as contract


class ApiError(Exception):
    def __init__(self, code, details=(), headers=None):
        super().__init__(code)
        self.code, self.details, self.headers = code, list(details), headers or {}
        self.status, self.message = contract.ERRORS[code]


def detail(parameter, reason, allowed=None):
    return {'parameter': parameter, 'reason': reason, 'allowed': list(allowed) if allowed is not None else None}
