import bisect
import dataclasses
import logging
import struct
from pathlib import Path

from ymtools.src.apkidx.structure._validator import raise_if_invalid
from ymtools.src.asb._json import read_model
from ymtools.src.asb._tables import ASB_HEAD, ASB_LABEL, REF_CALL_EXT, REF_LABEL, REF_PUSH_IMM, AsbStrModel, StrRef
from ymtools.src.asb.asb import ASB
from ymtools.src.asb.exceptions import AsbStrJsonException, AsbStrPatchException

log = logging.getLogger(__name__)


"""
asb 문자열 패치 과정 정리
1. json을 읽는다(형식을 검증하며 위반이 있으면 예외)
2. 원본 asb 파일을 읽는다(구조를 검증하며 위반이 있으면 예외)
3. json의 file이 asb의 모듈 이름과 같은지, json의 id가 모두 asb에 있는지, orig가 asb의 문자열과 같은지 확인한다
4. 바꿀 문자열을 정한다. text가 비어 있거나 orig와 같으면 바꾸지 않는다
5. 문자열 풀 A를 다시 만든다. 원래 순서를 유지하고 문자열 단위로 다룬다
    - 그 문자열을 가리키는 참조가 모두 같은 번역 대상이고 같은 문자열로 바꾸면 그 자리에서 바꾼다
    - 그렇지 않으면(다른 곳도 가리키거나, 바꾸는 문자열이 서로 다르면) 새 문자열을 풀 끝에 추가하고 바꾸는 참조만 새 위치로 옮긴다
6. 풀 A를 가리키는 모든 참조(라벨 이름, call_ext의 라벨 이름, 네이티브의 문자열 인자)를 새 오프셋으로 고친다
    - 풀 A의 크기만 바뀌므로 HEAD의 STRPOOL_A_SIZE, STRPOOL_B_OFS만 바꾼다. 코드 길이는 그대로이므로 점프 주소는 고치지 않는다
7. 임시 파일에 저장한다
8. 임시 파일을 다시 읽어 구조를 검증하고, 문자열 외에는 원본과 같은지 확인한다
9. 임시파일을 출력 파일로 이름 바꾼다(중간에 실패하면 지워져야함)
10. 끝
"""

MAX_VIOLATIONS = 50  # do not flood the log

_HEAD = struct.Struct("<I32s8I")
_LABEL = struct.Struct("<IIhhII")


def _make_asb(head: ASB_HEAD, label_list: list[ASB_LABEL], code: bytes, code_pad: bytes, pool_a: bytes, pool_b: bytes) -> bytes:
    """Makes the binary of the asb file. The values that depend on the pools (sizes and offsets) must be already calculated."""
    assert head.CODE_SIZE == len(code)
    assert head.STRPOOL_A_SIZE == len(pool_a)
    assert head.STRPOOL_B_SIZE == len(pool_b)
    assert len(head.MODULE_NAME) == 32

    table = _HEAD.pack(
        head.unknown_1, head.MODULE_NAME, head.LABEL_TABLE_OFS, head.LABEL_COUNT, head.CODE_OFS, head.CODE_SIZE,
        head.STRPOOL_A_OFS, head.STRPOOL_A_SIZE, head.STRPOOL_B_OFS, head.STRPOOL_B_SIZE,
    )
    table += b"".join(_LABEL.pack(label.NAME_OFS, label.FLAGS, label.LOCAL_COUNT, label.ARG_COUNT, label.CODE_POS, label.SIZE) for label in label_list)
    return table + code + code_pad + pool_a + pool_b


class AsbStrPatcher:
    def __init__(self, input_path: Path, json_path: Path, output_path: Path) -> None:
        if not input_path.name.lower().endswith(".asb"):
            raise AsbStrPatchException(f"This is not asb file: {input_path}")
        if not json_path.is_file():
            raise AsbStrPatchException(f"The json file is not found: {json_path}")
        if output_path.is_dir():
            raise AsbStrPatchException(f"The output path must be a file: {output_path}")

        self.INPUT_PATH = input_path
        self.JSON_PATH = json_path
        self.OUTPUT_PATH = output_path
        self.TEMP_PATH = output_path.with_name(output_path.name + ".tmp")

    def run(self) -> int:
        log.info("AsbStrPatcher starting")

        if self.INPUT_PATH.resolve() == self.OUTPUT_PATH.resolve():
            raise AsbStrPatchException(f"The output path must not be the same as the input path: {self.INPUT_PATH}")

        model = read_model(self.JSON_PATH)
        asb = ASB.read_asb(self.INPUT_PATH)
        module_name = asb.get_head().module_name
        if model.file != module_name:
            raise AsbStrPatchException(f"The json is for '{model.file}', but the module name of the asb file is '{module_name}'")

        new_texts = self._collect_texts(asb, model)
        log.info(f"Texts: {len(asb.get_text_ref_list())}, Changed: {len(new_texts)}")

        data, moved_count = self._patch(asb, new_texts)
        log.info(f"STRPOOL_A: {asb.get_head().STRPOOL_A_SIZE} -> {len(data) - asb.get_head().STRPOOL_B_SIZE - asb.get_head().STRPOOL_A_OFS} byte(s), Added: {moved_count}")

        self.OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.TEMP_PATH.write_bytes(data)
            self._verify(asb, new_texts)
            self.TEMP_PATH.replace(self.OUTPUT_PATH)
        except BaseException:
            self.TEMP_PATH.unlink(missing_ok=True)
            raise

        log.info("AsbStrPatcher finished: %s", self.OUTPUT_PATH)
        return 0

    @staticmethod
    def _collect_texts(asb: ASB, model: AsbStrModel) -> dict[int, bytes]:
        """Checks the json against the asb and returns the new strings by id. The strings that are not changed are not included."""
        ref_by_id = {ref.TEXT_ID: ref for ref in asb.get_text_ref_list()}

        violations: list[str] = []
        new_texts: dict[int, bytes] = {}
        for i, item in enumerate(model.strings):
            ref = ref_by_id.get(item.id)
            if ref is None:
                violations.append(f"strings[{i}].id does not exist in the asb file: {item.id}")
            elif item.orig != asb.get_str_a(ref.OFS):
                violations.append(f"strings[{i}].orig is not the same as the string of the asb file (id {item.id})\n    json: {item.orig!r}\n    asb : {asb.get_str_a(ref.OFS)!r}")
            elif item.text and item.text != item.orig:
                if "\x00" in item.text:
                    violations.append(f"strings[{i}].text must not contain a null character (id {item.id})")
                    continue
                control_chars = sorted({ch for ch in item.text if (ord(ch) < 0x20 and ch != "\n") or 0x7F <= ord(ch) <= 0x9F})
                if control_chars:
                    log.warning("strings[%d].text (id %d) has control character(s) other than a line feed, the game may not handle them: %s", i, item.id, ", ".join(f"U+{ord(ch):04X}" for ch in control_chars))
                try:
                    new_texts[item.id] = item.text.encode("utf-8")
                except UnicodeEncodeError:
                    violations.append(f"strings[{i}].text must be encodable as utf-8 (id {item.id})")
            if len(violations) > MAX_VIOLATIONS:
                violations.append("Too many violations, the rest are omitted")
                break

        if violations:
            raise_if_invalid(violations, AsbStrJsonException)
        return new_texts

    @staticmethod
    def _patch(asb: ASB, new_texts: dict[int, bytes]) -> tuple[bytes, int]:
        """Makes the patched asb file. Returns the bytes and the number of the strings that are added to the end of STRPOOL_A."""
        head = asb.get_head()
        label_list = asb.get_label_list()
        ref_list = asb.get_str_ref_list()
        pool_a = asb.get_strpool_a()

        # split the pool into the strings
        segments = pool_a.split(b"\x00")[:-1]
        seg_starts: list[int] = []
        pos = 0
        for seg in segments:
            seg_starts.append(pos)
            pos += len(seg) + 1

        refs_by_seg: dict[int, list[StrRef]] = {}
        for ref in ref_list:
            refs_by_seg.setdefault(bisect.bisect_right(seg_starts, ref.OFS) - 1, []).append(ref)

        # decide whether to replace in place or to add a new string
        new_segments = list(segments)
        moved: dict[tuple[str, int], bytes] = {}  # (KIND, POS) of the reference -> the new string it points to
        for seg_idx, refs in refs_by_seg.items():
            changed = [ref for ref in refs if ref.TEXT_ID in new_texts]
            if not changed:
                continue
            for ref in changed:
                if ref.OFS != seg_starts[seg_idx]:
                    raise AsbStrPatchException(f"The text #{ref.TEXT_ID} points to the middle of a string: {ref.OFS}")

            texts = {new_texts[ref.TEXT_ID] for ref in changed}  # type: ignore[index]
            if len(changed) == len(refs) and len(texts) == 1:
                new_segments[seg_idx] = texts.pop()
            else:
                for ref in changed:
                    moved[(ref.KIND, ref.POS)] = new_texts[ref.TEXT_ID]  # type: ignore[index]

        # make the new pool
        new_starts: list[int] = []
        pos = 0
        for seg in new_segments:
            new_starts.append(pos)
            pos += len(seg) + 1
        added_ofs: dict[bytes, int] = {}
        for text in moved.values():
            if text not in added_ofs:
                added_ofs[text] = pos
                pos += len(text) + 1
        if pos >= 2 ** 31:
            raise AsbStrPatchException(f"The size of the string pool is too large: {pos}")
        new_pool_a = b"".join(seg + b"\x00" for seg in new_segments) + b"".join(text + b"\x00" for text in added_ofs)

        def new_ofs(ref: StrRef) -> int:
            if (ref.KIND, ref.POS) in moved:
                return added_ofs[moved[(ref.KIND, ref.POS)]]
            k = bisect.bisect_right(seg_starts, ref.OFS) - 1
            return new_starts[k] + (ref.OFS - seg_starts[k])

        # fix the references
        new_label_list = list(label_list)
        new_code = bytearray(asb.get_code())
        for ref in ref_list:
            ofs = new_ofs(ref)
            if ref.KIND == REF_LABEL:
                new_label_list[ref.POS] = dataclasses.replace(label_list[ref.POS], NAME_OFS=ofs)
            elif ref.KIND == REF_CALL_EXT:
                struct.pack_into("<I", new_code, ref.POS + 5, ofs)  # opcode(1) + strB(4)
            else:
                struct.pack_into("<i", new_code, ref.POS + 1, ofs)  # opcode(1)

        new_head = dataclasses.replace(head, STRPOOL_A_SIZE=len(new_pool_a), STRPOOL_B_OFS=head.STRPOOL_A_OFS + len(new_pool_a))
        data = _make_asb(new_head, new_label_list, bytes(new_code), asb.get_code_pad(), new_pool_a, asb.get_strpool_b())
        return data, len(added_ofs)

    def _verify(self, old: ASB, new_texts: dict[int, bytes]) -> None:
        """Reads the written file again. Only the strings that are decided to be changed must be different from the original."""
        log.info("Verify the patched file")
        new = ASB.read_asb(self.TEMP_PATH)

        old_refs = old.get_str_ref_list()
        new_refs = new.get_str_ref_list()
        if [(r.KIND, r.POS, r.TEXT_ID) for r in old_refs] != [(r.KIND, r.POS, r.TEXT_ID) for r in new_refs]:
            raise AsbStrPatchException("The string references of the patched file are different from the original")
        for old_ref, new_ref in zip(old_refs, new_refs):
            expected = new_texts[old_ref.TEXT_ID].decode("utf-8") if old_ref.TEXT_ID in new_texts else old.get_str_a(old_ref.OFS)  # type: ignore[index]
            if new.get_str_a(new_ref.OFS) != expected:
                raise AsbStrPatchException(f"The string of the {old_ref.KIND} at {old_ref.POS} is not the expected one: {new.get_str_a(new_ref.OFS)!r}")

        # everything except the references and the pool sizes must be the same
        old_head, new_head = old.get_head(), new.get_head()
        same_head = dataclasses.replace(new_head, STRPOOL_A_SIZE=old_head.STRPOOL_A_SIZE, STRPOOL_B_OFS=old_head.STRPOOL_B_OFS)
        if old_head != same_head:
            raise AsbStrPatchException("The HEAD of the patched file is different from the original")
        if [dataclasses.replace(label, NAME_OFS=0) for label in old.get_label_list()] != [dataclasses.replace(label, NAME_OFS=0) for label in new.get_label_list()]:
            raise AsbStrPatchException("The LABEL_LIST of the patched file is different from the original")
        if self._mask_code(old, old_refs) != self._mask_code(new, new_refs):
            raise AsbStrPatchException("The CODE of the patched file is different from the original")
        if old.get_code_pad() != new.get_code_pad() or old.get_strpool_b() != new.get_strpool_b():
            raise AsbStrPatchException("The CODE_PAD or STRPOOL_B of the patched file is different from the original")

    @staticmethod
    def _mask_code(asb: ASB, ref_list: list[StrRef]) -> bytes:
        code = bytearray(asb.get_code())
        for ref in ref_list:
            if ref.KIND == REF_CALL_EXT:
                code[ref.POS + 5:ref.POS + 9] = bytes(4)
            elif ref.KIND == REF_PUSH_IMM:
                code[ref.POS + 1:ref.POS + 5] = bytes(4)
        return bytes(code)
