import bisect
import struct

from ymtools.src.apkidx.structure._validator import raise_if_invalid
from ymtools.src.asb._tables import (
    ASB_HEAD, ASB_INSN, ASB_LABEL, LABEL_SIZE, NATIVE_OTHER_STR_ARGS, NATIVE_TEXT_ARGS, OP_ADD, OP_CALL_EXT, OP_CALL_EXT_N, OP_CALL_N, OP_GE, OP_JNZ,
    OP_JZ, OP_NATIVE, OP_NEG, OP_NOT, OP_POP, OP_PUSH_FLAG, OP_PUSH_IMM, OP_PUSH_LOCAL, OP_PUSH_RET, OP_PUSH_VAR, OP_STORE_FLAG, OP_STORE_LOCAL,
    OP_STORE_VAR, OP_SWAP, OP_SWITCH, OPERAND_STRUCTS, REF_CALL_EXT, REF_LABEL, REF_PUSH_IMM, StrRef,
)
from ymtools.src.asb.exceptions import AsbException
from ymtools.src.binutils.BinaryReader import BinaryReader

__all__ = ["read_head", "read_label_list", "read_code", "find_str_refs"]


"""
asb 파일의 값은 리틀 엔디안이다.
파일은 HEAD, LABEL_LIST, CODE, (패딩), STRPOOL_A, STRPOOL_B가 빈틈없이 이어진다. 각 위치는 HEAD에 있다.
CODE는 명령어 목록으로 해석한다. 해석할 수 없는 코드(알 수 없는 opcode, 잘린 명령어)가 있으면 그 뒤를 읽을 수 없으므로 바로 예외를 낸다.

문자열 풀 A를 가리키는 참조를 모두 찾는다
- label: 라벨 테이블의 NAME_OFS
- call_ext: call_ext, call_ext_n 명령어의 라벨 이름(strA)
- push_imm: 네이티브 함수의 문자열 인자로 쓰이는 push_imm 명령어의 값

push_imm은 라벨 안에서 가상 스택을 따라가며 찾는다
1. 라벨의 시작마다 빈 스택으로 시작한다
2. push_imm은 (값, 명령어 위치)를 쌓고, 값을 알 수 없는 push는 None을 쌓는다
3. 다른 명령어는 스택에서 꺼내고 쌓는 개수만 같게 맞춘다
4. native는 인자 개수(argc)만큼 꺼내서 문자열 인자 위치를 확인한다
    - 번역 대상(NATIVE_TEXT_ARGS)이면 text_id를 붙인다. text_id는 push_imm의 위치 순서대로 0부터 센다
    - 번역 대상은 아니지만 풀 A를 가리키는 인자(NATIVE_OTHER_STR_ARGS)도 참조로 기록한다. 풀 A를 다시 만들 때 위치를 옮겨야 하기 때문이다
"""

_HEAD = struct.Struct("<I32s8I")
_LABEL = struct.Struct("<IIhhII")


def read_head(br: BinaryReader) -> ASB_HEAD:
    unknown_1, MODULE_NAME, LABEL_TABLE_OFS, LABEL_COUNT, CODE_OFS, CODE_SIZE, STRPOOL_A_OFS, STRPOOL_A_SIZE, STRPOOL_B_OFS, STRPOOL_B_SIZE = br.read_struct(_HEAD)
    return ASB_HEAD(
        unknown_1=unknown_1,
        MODULE_NAME=MODULE_NAME,
        LABEL_TABLE_OFS=LABEL_TABLE_OFS,
        LABEL_COUNT=LABEL_COUNT,
        CODE_OFS=CODE_OFS,
        CODE_SIZE=CODE_SIZE,
        STRPOOL_A_OFS=STRPOOL_A_OFS,
        STRPOOL_A_SIZE=STRPOOL_A_SIZE,
        STRPOOL_B_OFS=STRPOOL_B_OFS,
        STRPOOL_B_SIZE=STRPOOL_B_SIZE,
    )


def read_label_list(br: BinaryReader, label_count: int) -> list[ASB_LABEL]:
    assert _LABEL.size == LABEL_SIZE

    label_list: list[ASB_LABEL] = []
    for tp in br.iter_struct(_LABEL, label_count):
        NAME_OFS, FLAGS, LOCAL_COUNT, ARG_COUNT, CODE_POS, SIZE = tp
        label_list.append(ASB_LABEL(
            NAME_OFS=NAME_OFS,
            FLAGS=FLAGS,
            LOCAL_COUNT=LOCAL_COUNT,
            ARG_COUNT=ARG_COUNT,
            CODE_POS=CODE_POS,
            SIZE=SIZE,
        ))
    return label_list


def read_code(br: BinaryReader, code_size: int) -> tuple[bytes, list[ASB_INSN]]:
    code = br.read_bytes(code_size)

    insn_list: list[ASB_INSN] = []
    pc = 0
    while pc < code_size:
        opcode = code[pc]
        if opcode == OP_SWITCH:
            if pc + 2 > code_size:
                break
            count = code[pc + 1]
            operand_struct = struct.Struct(f"<{count}I")
            operand_ofs = pc + 2
        elif opcode in OPERAND_STRUCTS:
            operand_struct = OPERAND_STRUCTS[opcode]
            operand_ofs = pc + 1
        else:
            raise_if_invalid([f"Unknown opcode 0x{opcode:02X} at CODE+0x{pc:X}"], AsbException)
            raise  # unreachable, raise_if_invalid() always raises here

        size = (operand_ofs - pc) + operand_struct.size
        if pc + size > code_size:
            break
        insn_list.append(ASB_INSN(PC=pc, OPCODE=opcode, SIZE=size, OPERANDS=operand_struct.unpack_from(code, operand_ofs)))
        pc += size

    if pc < code_size:
        raise_if_invalid([f"The instruction at CODE+0x{pc:X} (opcode 0x{code[pc]:02X}) is cut off by the end of CODE"], AsbException)
    return code, insn_list


def find_str_refs(label_list: list[ASB_LABEL], insn_list: list[ASB_INSN]) -> list[StrRef]:
    refs: list[StrRef] = [StrRef(KIND=REF_LABEL, OFS=label.NAME_OFS, POS=i, LABEL_IDX=i) for i, label in enumerate(label_list)]
    text_refs: list[StrRef] = []

    label_starts = [label.CODE_POS for label in label_list]
    label_start_set = set(label_starts)
    stack: list[tuple[int, int] | None] = []  # (value, PC of the push_imm) or None if the value is not known
    label_idx = -1

    for insn in insn_list:
        if insn.PC in label_start_set:
            stack = []
            label_idx = bisect.bisect_right(label_starts, insn.PC) - 1

        op = insn.OPCODE
        if op == OP_PUSH_IMM:
            stack.append((insn.OPERANDS[0], insn.PC))
        elif op in (OP_PUSH_LOCAL, OP_PUSH_VAR, OP_PUSH_FLAG, OP_PUSH_RET):
            stack.append(None)
        elif op in (OP_POP, OP_STORE_LOCAL, OP_STORE_VAR, OP_STORE_FLAG, OP_JZ, OP_JNZ, OP_SWITCH):
            _pop(stack, 1)
        elif op in (OP_NEG, OP_NOT):
            _pop(stack, 1)
            stack.append(None)
        elif OP_ADD <= op <= OP_GE:
            _pop(stack, 2)
            stack.append(None)
        elif op == OP_SWAP:
            if len(stack) >= 2:
                stack[-1], stack[-2] = stack[-2], stack[-1]
        elif op in (OP_CALL_EXT, OP_CALL_EXT_N):
            refs.append(StrRef(KIND=REF_CALL_EXT, OFS=insn.OPERANDS[1], POS=insn.PC, LABEL_IDX=label_idx))

        if op in (OP_CALL_N, OP_CALL_EXT_N, OP_NATIVE):
            argc = insn.OPERANDS[-1]
            args = _pop(stack, argc)
            if op == OP_NATIVE:
                native_id = insn.OPERANDS[0]
                for arg_idx, is_text in _str_arg_list(native_id, argc):
                    arg = args[arg_idx]
                    if arg is None:
                        continue
                    ref = StrRef(KIND=REF_PUSH_IMM, OFS=arg[0], POS=arg[1], LABEL_IDX=label_idx)
                    refs.append(ref)
                    if is_text:
                        text_refs.append(ref)

    for text_id, ref in enumerate(sorted(text_refs, key=lambda r: r.POS)):
        ref.TEXT_ID = text_id
    return refs


def _pop(stack: list[tuple[int, int] | None], count: int) -> list[tuple[int, int] | None]:
    # the first item of the result is the deepest one (arg0). If the stack is short, the missing ones are None
    popped = stack[max(0, len(stack) - count):] if count else []
    del stack[len(stack) - len(popped):]
    return [None] * (count - len(popped)) + popped


def _str_arg_list(native_id: int, argc: int) -> list[tuple[int, bool]]:
    """Returns the (index, is translation target) of the string arguments of the native function."""
    if native_id in NATIVE_TEXT_ARGS:
        first, only_first = NATIVE_TEXT_ARGS[native_id]
        last = first + 1 if only_first else argc
        return [(i, True) for i in range(first, min(last, argc))]
    if native_id in NATIVE_OTHER_STR_ARGS:
        idx, min_argc, max_argc = NATIVE_OTHER_STR_ARGS[native_id]
        if min_argc <= argc <= max_argc:
            return [(idx, False)]
    return []
