from ymtools.src.abf._model import DEFAULT_GLYPH_CODEPOINT
from ymtools.src.abf.abf import ABF
from ymtools.src.abf.exceptions import AbfTxtException
from ymtools.src.apkidx.structure._validator import raise_if_invalid

__all__ = ["build_text", "parse_text"]


"""
txt 형식 정리
- 두 줄로 이루어진다
- 첫째 줄: 대체 문자(폰트에 없는 글자 대신 쓸 글자). abf-build가 이 글자의 영역을 기본 글리프(코드포인트 0xFFFFFFFF)로도 저장한다
    - 한 글자만 적는다. 이 글자가 둘째 줄에 없어도 abf-build가 글리프에 자동으로 포함한다
    - 비어 있으면 대체 문자를 따로 지정하지 않으며, 기본 글리프는 원본 abf와 같은 방식으로 처리한다(json에 기본 글리프가 있으면 그 값을 그대로 쓴다)
    - abf에는 대체 글자가 코드포인트가 아닌 아틀라스의 영역으로 저장되어 있으므로 abf-dump는 항상 비워둔다
- 둘째 줄: 폰트에 포함할 모든 글자를 이어서 적는다. 기본 글리프는 제외하며 abf에 저장된 순서와 같다
    - 중복된 글자는 경고 후 하나만 쓴다
- 한 줄뿐이면 그 줄을 글자 목록으로 보고 대체 문자는 비어 있는 것으로 본다
- 글자의 `\\`는 `\\\\`, 줄바꿈은 `\\n`, `\\r`, `\\t`, 그 외 제어문자와 줄바꿈으로 취급되는 문자는 `\\xNN`, `\\uNNNN`으로 쓴다
"""

_ESCAPES = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_UNESCAPES = {"\\": "\\", "n": "\n", "r": "\r", "t": "\t"}
_LINE_BREAKS = {0x85, 0x2028, 0x2029}


def build_text(abf: ABF) -> str:
    chars = [chr(glyph.CODEPOINT) for glyph in abf.get_glyph_list() if glyph.CODEPOINT != DEFAULT_GLYPH_CODEPOINT]
    return "\n".join(["", _escape("".join(chars))]) + "\n"


def parse_text(text: str) -> tuple[str, str]:
    """Returns the replacement character (an empty string if it is not specified) and the characters to put into the font."""
    # the file may be checked out with CRLF, and a CR in a value is always escaped
    lines = text.replace("\r\n", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()

    violations: list[str] = []
    if len(lines) > 2:
        violations.append(f"The txt file must have at most 2 lines (the replacement character and the characters), current: {len(lines)}")
        raise_if_invalid(violations, AbfTxtException)

    # a single line is the character list
    if len(lines) == 1:
        replacement_line, chars_line = "", lines[0]
    elif len(lines) == 2:
        replacement_line, chars_line = lines
    else:
        replacement_line, chars_line = "", ""

    try:
        replacement = _unescape(replacement_line)
    except ValueError as e:
        violations.append(f"line 1: {e}")
        replacement = ""
    try:
        chars = _unescape(chars_line)
    except ValueError as e:
        violations.append(f"line {len(lines)}: {e}")
        chars = ""

    if len(replacement) > 1:
        violations.append(f"line 1: the replacement character must be a single character, current: {len(replacement)} characters")
    if not chars and not replacement:
        violations.append("The txt file has no character")
    raise_if_invalid(violations, AbfTxtException)
    return replacement, chars


def _unescape(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue

        code = text[i + 1:i + 2]
        if code in _UNESCAPES:
            out.append(_UNESCAPES[code])
            i += 2
        elif code in ("x", "u"):
            width = 2 if code == "x" else 4
            digits = text[i + 2:i + 2 + width]
            if len(digits) != width or any(c not in "0123456789abcdefABCDEF" for c in digits):
                raise ValueError(f"invalid escape sequence '\\{code}{digits}'")
            out.append(chr(int(digits, 16)))
            i += 2 + width
        else:
            raise ValueError(f"invalid escape sequence '\\{code}'")
    return "".join(out)


def _escape(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ord(ch) < 0x20 or ch == "\x7f" or ord(ch) in _LINE_BREAKS:
            out.append(f"\\x{ord(ch):02x}" if ord(ch) < 0x100 else f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return "".join(out)
