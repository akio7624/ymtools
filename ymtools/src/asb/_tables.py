import struct
from dataclasses import dataclass

from ymtools.src.typealias.ctype import uint32

HEAD_SIZE = 0x44
LABEL_SIZE = 20

OP_PUSH_IMM = 0x01
OP_PUSH_LOCAL = 0x02
OP_PUSH_VAR = 0x03
OP_PUSH_FLAG = 0x04
OP_PUSH_RET = 0x05
OP_POP = 0x06
OP_STORE_LOCAL = 0x07
OP_STORE_VAR = 0x08
OP_STORE_FLAG = 0x09
OP_SWAP = 0x11
OP_NEG = 0x12
OP_ADD = 0x13
OP_GE = 0x20
OP_JMP = 0x21
OP_JZ = 0x22
OP_JNZ = 0x23
OP_SWITCH = 0x24
OP_CALL = 0x25
OP_CALL_EXT = 0x26
OP_CALL_N = 0x27
OP_CALL_EXT_N = 0x28
OP_NATIVE = 0x29
OP_NOT = 0x1A

# opcode -> operands of the instruction (little endian). The operands are described in the comment as `(index: meaning)`.
# OP_SWITCH is variable length (u8 count + u32 * count), so it is not in this table.
OPERAND_STRUCTS: dict[int, struct.Struct] = {
    0x00: struct.Struct("<"),  # nop
    0x01: struct.Struct("<i"),  # push_imm (0: imm)
    0x02: struct.Struct("<B"),  # push_local (0: local)
    0x03: struct.Struct("<I"),  # push_var (0: var)
    0x04: struct.Struct("<I"),  # push_flag (0: flag)
    0x05: struct.Struct("<"),  # push_ret
    0x06: struct.Struct("<"),  # pop
    0x07: struct.Struct("<B"),  # store_local (0: local)
    0x08: struct.Struct("<I"),  # store_var (0: var)
    0x09: struct.Struct("<I"),  # store_flag (0: flag)
    0x0A: struct.Struct("<Bi"),  # set_local (0: local, 1: imm)
    0x0B: struct.Struct("<Ii"),  # set_var (0: var, 1: imm)
    0x0C: struct.Struct("<Ii"),  # set_flag (0: flag, 1: imm)
    0x0D: struct.Struct("<B"),  # inc_local (0: local)
    0x0E: struct.Struct("<B"),  # dec_local (0: local)
    0x0F: struct.Struct("<I"),  # inc_var (0: var)
    0x10: struct.Struct("<I"),  # dec_var (0: var)
    0x11: struct.Struct("<"),  # swap
    0x12: struct.Struct("<"),  # neg
    0x13: struct.Struct("<"),  # add
    0x14: struct.Struct("<"),  # sub
    0x15: struct.Struct("<"),  # mul
    0x16: struct.Struct("<"),  # div
    0x17: struct.Struct("<"),  # mod
    0x18: struct.Struct("<"),  # and
    0x19: struct.Struct("<"),  # or
    0x1A: struct.Struct("<"),  # not
    0x1B: struct.Struct("<"),  # eq
    0x1C: struct.Struct("<"),  # ne
    0x1D: struct.Struct("<"),  # lt
    0x1E: struct.Struct("<"),  # gt
    0x1F: struct.Struct("<"),  # le
    0x20: struct.Struct("<"),  # ge
    0x21: struct.Struct("<I"),  # jmp (0: target)
    0x22: struct.Struct("<I"),  # jz (0: target)
    0x23: struct.Struct("<I"),  # jnz (0: target)
    0x25: struct.Struct("<I"),  # call (0: label index)
    0x26: struct.Struct("<II"),  # call_ext (0: strB, 1: strA)
    0x27: struct.Struct("<IB"),  # call_n (0: label index, 1: argc)
    0x28: struct.Struct("<IIB"),  # call_ext_n (0: strB, 1: strA, 2: argc)
    0x29: struct.Struct("<IB"),  # native (0: id, 1: argc)
    0x2A: struct.Struct("<"),  # ret
    0x2B: struct.Struct("<"),  # ret_void
    0x2C: struct.Struct("<"),  # end
}

# native id -> (index of the first string argument, whether only that argument is a string)
# These arguments are the text that is shown to the player (message, select ...). All of them are translation targets
NATIVE_TEXT_ARGS: dict[int, tuple[int, bool]] = {
    0: (0, True),  # message
    1: (0, False),  # select
    2: (0, False),  # rselect
    906: (0, True),  # playstarttalk
    926: (0, True),  # playstarttouch
    930: (1, False),  # talkselect
    931: (2, False),  # talkselect_auto
}

# native id -> (index of the string argument, min argc, max argc)
# These arguments also point to STRPOOL_A, but they are not translation targets
NATIVE_OTHER_STR_ARGS: dict[int, tuple[int, int, int]] = {
    100: (0, 1, 255),  # scriptversion
    180: (1, 2, 2),  # callgamepart
    331: (2, 3, 255),  # speak (voice id)
}


@dataclass(slots=True)
class ASB_HEAD:
    unknown_1: uint32
    MODULE_NAME: bytes
    LABEL_TABLE_OFS: uint32
    LABEL_COUNT: uint32
    CODE_OFS: uint32
    CODE_SIZE: uint32
    STRPOOL_A_OFS: uint32
    STRPOOL_A_SIZE: uint32
    STRPOOL_B_OFS: uint32
    STRPOOL_B_SIZE: uint32

    @property
    def module_name(self) -> str:
        return self.MODULE_NAME.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


@dataclass(slots=True)
class ASB_LABEL:
    NAME_OFS: uint32
    FLAGS: uint32
    LOCAL_COUNT: int
    ARG_COUNT: int
    CODE_POS: uint32
    SIZE: uint32


@dataclass(slots=True)
class ASB_INSN:
    PC: int  # CODE relative offset
    OPCODE: int
    SIZE: int
    OPERANDS: tuple[int, ...]  # for OP_SWITCH, the target list


REF_LABEL = "label"
REF_CALL_EXT = "call_ext"
REF_PUSH_IMM = "push_imm"


@dataclass(slots=True)
class StrRef:
    KIND: str
    OFS: int  # STRPOOL_A relative offset
    POS: int  # label index if KIND is REF_LABEL, otherwise CODE relative offset of the instruction
    LABEL_IDX: int  # the label that has the reference, -1 if no label has it
    TEXT_ID: int | None = None  # only for the translation targets


@dataclass(slots=True)
class StrItem:
    id: int
    label: str
    orig: str
    text: str


@dataclass(slots=True)
class AsbStrModel:
    file: str
    strings: list[StrItem]
