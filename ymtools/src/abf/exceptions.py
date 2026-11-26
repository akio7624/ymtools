from ymtools.src.apkidx.structure.exceptions import ValidationException

__all__ = ["AbfException", "AbfDumpException"]


class AbfException(ValidationException):
    LABEL = "ABF"


class AbfDumpException(Exception):
    pass
