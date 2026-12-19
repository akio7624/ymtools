import logging

from ymtools.src.asb._tables import (
    ASB_HEAD, ASB_INSN, ASB_LABEL, HEAD_SIZE, LABEL_SIZE, OP_CALL, OP_CALL_EXT, OP_CALL_EXT_N, OP_CALL_N, OP_JMP, OP_JNZ, OP_JZ, OP_SWITCH, REF_LABEL,
    REF_PUSH_IMM, StrRef,
)

__all__ = ["validate_head", "validate_label_list", "validate_code", "validate_strpool", "validate_str_refs"]
log = logging.getLogger(__name__)


def get_align4_size(n: int) -> int:
    return (n + 3) & ~3


def validate_head(head: ASB_HEAD, file_size: int) -> list[str]:
    violations: list[str] = []
    if head.unknown_1 != 0:
        log.warning("Value of HEAD.unknown_1 may be 0, current: %s", head.unknown_1)

    name_bytes = head.MODULE_NAME.split(b"\x00", 1)[0]
    if len(name_bytes) == len(head.MODULE_NAME):
        violations.append("HEAD.MODULE_NAME must have a null terminator")
    else:
        if not name_bytes:
            violations.append("HEAD.MODULE_NAME must not be empty")
        try:
            name_bytes.decode("utf-8")
        except UnicodeDecodeError:
            violations.append("HEAD.MODULE_NAME must be a utf-8 string")
        if any(head.MODULE_NAME[len(name_bytes) + 1:]):
            violations.append("All bytes of HEAD.MODULE_NAME after the null terminator must be 0")

    expected_code_ofs = head.LABEL_TABLE_OFS + (LABEL_SIZE * head.LABEL_COUNT)
    expected_pool_a_ofs = get_align4_size(head.CODE_OFS + head.CODE_SIZE)
    if head.LABEL_TABLE_OFS != HEAD_SIZE:
        violations.append(f"HEAD.LABEL_TABLE_OFS must be {HEAD_SIZE}, current: {head.LABEL_TABLE_OFS}")
    if head.CODE_OFS != expected_code_ofs:
        violations.append(f"HEAD.CODE_OFS must be {expected_code_ofs}, current: {head.CODE_OFS}")
    if head.STRPOOL_A_OFS != expected_pool_a_ofs:
        violations.append(f"HEAD.STRPOOL_A_OFS must be {expected_pool_a_ofs}, current: {head.STRPOOL_A_OFS}")
    if head.STRPOOL_B_OFS != head.STRPOOL_A_OFS + head.STRPOOL_A_SIZE:
        violations.append(f"HEAD.STRPOOL_B_OFS must be {head.STRPOOL_A_OFS + head.STRPOOL_A_SIZE}, current: {head.STRPOOL_B_OFS}")
    if head.STRPOOL_B_OFS + head.STRPOOL_B_SIZE != file_size:
        violations.append(f"The end of STRPOOL_B must be the end of the file {file_size}, current: {head.STRPOOL_B_OFS + head.STRPOOL_B_SIZE}")
    return violations


def validate_label_list(head: ASB_HEAD, label_list: list[ASB_LABEL]) -> list[str]:
    violations: list[str] = []
    if len(label_list) != head.LABEL_COUNT:
        violations.append(f"Length of LABEL_LIST must be {head.LABEL_COUNT}, current: {len(label_list)}")

    # the bodies are placed in the order of the labels without a gap
    expected_pos = 0
    for i, label in enumerate(label_list):
        if label.NAME_OFS >= head.STRPOOL_A_SIZE:
            violations.append(f"LABEL_LIST[{i}].NAME_OFS must be less than STRPOOL_A_SIZE {head.STRPOOL_A_SIZE}, current: {label.NAME_OFS}")
        if label.FLAGS not in (0, 1):
            log.warning("Value of LABEL_LIST[%d].FLAGS may be 0 or 1, current: %s", i, label.FLAGS)
        if label.ARG_COUNT < 0 or label.LOCAL_COUNT < label.ARG_COUNT:
            violations.append(f"LABEL_LIST[{i}].LOCAL_COUNT must be greater than or equal to ARG_COUNT, current: {label.LOCAL_COUNT}, {label.ARG_COUNT}")
        if label.CODE_POS != expected_pos:
            violations.append(f"LABEL_LIST[{i}].CODE_POS must be {expected_pos}, current: {label.CODE_POS}")
        expected_pos = label.CODE_POS + label.SIZE

    if expected_pos != head.CODE_SIZE:
        violations.append(f"The end of the last label body must be {head.CODE_SIZE}, current: {expected_pos}")
    return violations


def validate_code(head: ASB_HEAD, label_list: list[ASB_LABEL], insn_list: list[ASB_INSN]) -> list[str]:
    violations: list[str] = []

    # a label or a jump must land on the start of an instruction (or the end of the code)
    boundaries = {insn.PC for insn in insn_list}
    boundaries.add(head.CODE_SIZE)
    for i, label in enumerate(label_list):
        if label.CODE_POS not in boundaries:
            violations.append(f"LABEL_LIST[{i}].CODE_POS must be the start of an instruction, current: 0x{label.CODE_POS:X}")

    for insn in insn_list:
        op = insn.OPCODE
        if op in (OP_JMP, OP_JZ, OP_JNZ, OP_SWITCH):
            for target in insn.OPERANDS:
                if target not in boundaries:
                    violations.append(f"The jump target of the instruction at CODE+0x{insn.PC:X} must be the start of an instruction, current: 0x{target:X}")
        elif op in (OP_CALL, OP_CALL_N):
            if insn.OPERANDS[0] >= head.LABEL_COUNT:
                violations.append(f"The label index of the instruction at CODE+0x{insn.PC:X} must be less than LABEL_COUNT {head.LABEL_COUNT}, current: {insn.OPERANDS[0]}")
        elif op in (OP_CALL_EXT, OP_CALL_EXT_N):
            if insn.OPERANDS[0] >= head.STRPOOL_B_SIZE:
                violations.append(f"The module name offset of the instruction at CODE+0x{insn.PC:X} must be less than STRPOOL_B_SIZE {head.STRPOOL_B_SIZE}, current: {insn.OPERANDS[0]}")
    return violations


def validate_strpool(head: ASB_HEAD, code_pad: bytes, pool_a: bytes, pool_b: bytes) -> list[str]:
    violations: list[str] = []
    if any(code_pad):
        violations.append("All bytes of CODE_PAD must be 0")
    # the engine does not check the terminator, so the last string must be terminated in the file
    if pool_a and pool_a[-1] != 0:
        violations.append("The last byte of STRPOOL_A must be 0")
    if pool_b and pool_b[-1] != 0:
        violations.append("The last byte of STRPOOL_B must be 0")
    return violations


def validate_str_refs(head: ASB_HEAD, pool_a: bytes, ref_list: list[StrRef]) -> list[str]:
    violations: list[str] = []
    for ref in ref_list:
        if ref.KIND == REF_LABEL:
            continue  # NAME_OFS is checked by validate_label_list
        if ref.OFS >= head.STRPOOL_A_SIZE:
            violations.append(f"The string offset of the {ref.KIND} at CODE+0x{ref.POS:X} must be less than STRPOOL_A_SIZE {head.STRPOOL_A_SIZE}, current: {ref.OFS}")
            continue
        if ref.OFS > 0 and pool_a[ref.OFS - 1] != 0:
            log.warning("The string offset of the %s at CODE+0x%X points to the middle of a string: %d", ref.KIND, ref.POS, ref.OFS)
        if ref.KIND == REF_PUSH_IMM and ref.TEXT_ID is not None:
            try:
                pool_a[ref.OFS:pool_a.index(b"\x00", ref.OFS)].decode("utf-8")
            except UnicodeDecodeError:
                violations.append(f"The string of the text #{ref.TEXT_ID} must be a utf-8 string")
    return violations
