import json
from pathlib import Path

from ymtools.src import const
from ymtools.src.apkidx.structure._validator import raise_if_invalid
from ymtools.src.asb._tables import AsbStrModel, StrItem
from ymtools.src.asb.asb import ASB
from ymtools.src.asb.exceptions import AsbStrJsonException

__all__ = ["build_json", "make_model", "dump_model", "read_model"]


"""
json 형식 정리
- file: asb의 모듈 이름(HEAD.MODULE_NAME). asb-str-patch는 입력 asb의 모듈 이름과 같은지 확인한다
- strings: 번역 대상 문자열을 코드에 나오는 순서대로 한 줄씩 적는다
    - id: 번역 대상 문자열 참조에 코드 순서대로 붙인 0부터의 번호. asb-str-patch는 이 번호로 대상을 찾는다
    - label: 문자열이 들어 있는 라벨의 이름. 보기 위한 값이며 asb-str-patch는 읽지 않는다
    - orig: asb에 있는 원문. asb-str-patch는 입력 asb의 문자열과 같은지 확인한다
    - text: 번역문. 빈 문자열이거나 orig와 같으면 원문을 그대로 쓴다
- 번역 대상은 대사(message), 선택지(select, rselect, talkselect, talkselect_auto), 안내문(playstarttalk, playstarttouch)이다
"""

# characters that are written as a unicode escape even if they are valid in json, because they can break the lines of an editor
_ESCAPED_CHARS = "".join(chr(c) for c in (0x7F, 0x85, 0x2028, 0x2029))


def build_json(asb: ASB) -> str:
    return dump_model(make_model(asb))


def make_model(asb: ASB) -> AsbStrModel:
    return AsbStrModel(
        file=asb.get_head().module_name,
        strings=[StrItem(
            id=ref.TEXT_ID,  # type: ignore[arg-type]
            label=asb.get_label_name(ref.LABEL_IDX),
            orig=asb.get_str_a(ref.OFS),
            text="",
        ) for ref in asb.get_text_ref_list()],
    )


def dump_model(model: AsbStrModel) -> str:
    head = json.dumps({
        "version": 1,
        "tool_version": const.VERSION,
        "file": model.file,
    }, indent=2, ensure_ascii=False)

    # one line for a string, because there are thousands of them in total
    lines: list[str] = []
    for item in model.strings:
        line = json.dumps({
            "id": item.id,
            "label": item.label,
            "orig": item.orig,
            "text": item.text,
        }, ensure_ascii=False)
        for ch in _ESCAPED_CHARS:
            line = line.replace(ch, f"\\u{ord(ch):04x}")
        lines.append("    " + line)

    # insert the string list before the closing brace
    if not lines:
        return head[:-2] + ',\n  "strings": []\n}\n'
    return head[:-2] + ',\n  "strings": [\n' + ",\n".join(lines) + "\n  ]\n}\n"


def read_model(path: Path) -> AsbStrModel:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # an editor may add a BOM
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise_if_invalid([f"Failed to read the json file '{path}' ({type(e).__name__}: {e})"], AsbStrJsonException)
        raise  # unreachable, raise_if_invalid() always raises here

    violations: list[str] = []

    version = data.get("version") if isinstance(data, dict) else None
    if version != 1:
        raise_if_invalid([f"version must be 1, current: {version!r}"], AsbStrJsonException)

    file = data.get("file")
    if not isinstance(file, str):
        violations.append(f"file must be a string, current: {file!r}")
        file = ""

    strings: list[StrItem] = []
    string_list = data.get("strings")
    if not isinstance(string_list, list):
        violations.append("strings must be an array")
        string_list = []
    ids: set[int] = set()
    for i, obj in enumerate(string_list):
        label = f"strings[{i}]"
        if not isinstance(obj, dict):
            violations.append(f"{label} must be an object")
            continue

        item_id = obj.get("id")
        if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 0:
            violations.append(f"{label}.id must be an integer greater than or equal to 0, current: {item_id!r}")
            item_id = -1
        elif item_id in ids:
            violations.append(f"{label}.id is duplicated: {item_id}")
        ids.add(item_id)

        orig = obj.get("orig")
        if not isinstance(orig, str):
            violations.append(f"{label}.orig must be a string, current: {orig!r}")
            orig = ""
        text = obj.get("text")
        if not isinstance(text, str):
            violations.append(f"{label}.text must be a string, current: {text!r}")
            text = ""
        item_label = obj.get("label")
        strings.append(StrItem(id=item_id, label=item_label if isinstance(item_label, str) else "", orig=orig, text=text))
        if len(violations) > 50:  # do not flood the log
            violations.append("Too many violations, the rest are omitted")
            break

    if violations:
        raise_if_invalid(violations, AsbStrJsonException)
    return AsbStrModel(file=file, strings=strings)
