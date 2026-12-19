from ymtools.src.apkidx.structure.exceptions import ValidationException

__all__ = ["GopException", "GopDumpException", "GopPatchException", "GopGenException"]


class GopException(ValidationException):
    LABEL = "GOP"


class GopDumpException(Exception):
    pass


class GopPatchException(ValidationException):
    LABEL = "GOP patch"


class GopGenException(ValidationException):
    LABEL = "GOP generate"
