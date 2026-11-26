from ymtools.src.abf._validator import DEFAULT_GLYPH_CODEPOINT
from ymtools.src.abf.abf import ABF

__all__ = ["build_text"]


"""
txt 형식 정리
- 두 줄로 이루어진다
- 첫째 줄: 대체 문자(폰트에 없는 글자 대신 쓸 글자). abf-build가 이 글자의 영역을 기본 글리프(코드포인트 0xFFFFFFFF)로도 저장한다
    - 한 글자만 적는다. 이 글자가 둘째 줄에 없어도 abf-build가 글리프에 자동으로 포함한다
    - 비어 있으면 대체 문자를 따로 지정하지 않으며, 기본 글리프는 원본 abf와 같은 방식으로 처리한다(json에 기본 글리프가 있으면 그 값을 그대로 쓴다)
    - abf에는 대체 글자가 코드포인트가 아닌 아틀라스의 영역으로 저장되어 있으므로 abf-dump는 항상 비워둔다
- 둘째 줄: 폰트에 포함할 모든 글자를 이어서 적는다. 기본 글리프는 제외하며 abf에 저장된 순서와 같다
- 글자의 `\\`는 `\\\\`, 줄바꿈은 `\\n`, `\\r`, `\\t`, 그 외 제어문자와 줄바꿈으로 취급되는 문자는 `\\xNN`, `\\uNNNN`으로 쓴다
"""

_ESCAPES = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_LINE_BREAKS = {0x85, 0x2028, 0x2029}


def build_text(abf: ABF) -> str:
    chars = [chr(glyph.CODEPOINT) for glyph in abf.get_glyph_list() if glyph.CODEPOINT != DEFAULT_GLYPH_CODEPOINT]
    return "\n".join(["", _escape("".join(chars))]) + "\n"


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
