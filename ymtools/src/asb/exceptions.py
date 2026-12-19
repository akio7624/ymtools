from ymtools.src.apkidx.structure.exceptions import ValidationException

__all__ = ["AsbException", "AsbStrDumpException", "AsbStrPatchException", "AsbStrJsonException"]


class AsbException(ValidationException):
    LABEL = "ASB"


class AsbStrDumpException(Exception):
    pass


class AsbStrPatchException(Exception):
    pass


class AsbStrJsonException(ValidationException):
    LABEL = "ASB json"
