"""Framework-independent application error contract."""

from __future__ import annotations

import re

_ERROR_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class ApplicationError(Exception):
    """A controlled, user-safe error mapped at the HTTP boundary."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        title: str,
        detail: str,
    ) -> None:
        if not 400 <= status_code <= 599:
            raise ValueError("application errors require a 4xx or 5xx status")
        if _ERROR_CODE_PATTERN.fullmatch(code) is None:
            raise ValueError("application error code must be stable snake_case")
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.title = title
        self.detail = detail
