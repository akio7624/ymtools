from ymtools.src.apkidx.structure.exceptions import ValidationException

__all__ = ["AbfException", "AbfDumpException", "AbfBuildException", "AbfJsonException", "AbfTxtException"]


class AbfException(ValidationException):
    LABEL = "ABF"


class AbfDumpException(Exception):
    pass


class AbfBuildException(Exception):
    pass


class AbfJsonException(ValidationException):
    LABEL = "ABF json"


class AbfTxtException(ValidationException):
    LABEL = "ABF txt"
