import logging
from pathlib import Path

from ymtools.src.apkidx.structure._validator import raise_if_invalid
from ymtools.src.asb._reader import find_str_refs, read_code, read_head, read_label_list
from ymtools.src.asb._tables import ASB_HEAD, ASB_INSN, ASB_LABEL, StrRef
from ymtools.src.asb._validator import validate_code, validate_head, validate_label_list, validate_str_refs, validate_strpool
from ymtools.src.asb.exceptions import AsbException
from ymtools.src.binutils.BinaryReader import BinaryReader

__all__ = ["ASB", "AsbException"]
log = logging.getLogger(__name__)


class ASB:
    def __init__(
        self,
        head: ASB_HEAD,
        label_list: list[ASB_LABEL],
        code: bytes,
        insn_list: list[ASB_INSN],
        code_pad: bytes,
        pool_a: bytes,
        pool_b: bytes,
        file_size: int,
    ) -> None:
        self._HEAD = head
        self._LABEL_LIST = label_list
        self._CODE = code
        self._INSN_LIST = insn_list
        self._CODE_PAD = code_pad  # the padding between CODE and STRPOOL_A
        self._STRPOOL_A = pool_a
        self._STRPOOL_B = pool_b
        self._file_size = file_size
        self._ref_list: list[StrRef] | None = None

    @classmethod
    def read_asb(cls, path: Path) -> "ASB":
        log.info(f"reading ASB: {path}")

        file_size = path.stat().st_size
        try:
            with BinaryReader(path) as br:
                # ====================== HEAD ======================
                log.info(f"Processing table HEAD")
                head = read_head(br)

                # the positions in HEAD are used for reading the rest, so check them first
                violations = validate_head(head, file_size)
                if violations:
                    raise_if_invalid(violations, AsbException)

                # ====================== LABEL_LIST ======================
                log.info(f"Processing table LABEL_LIST")
                label_list = read_label_list(br, head.LABEL_COUNT)

                # ====================== CODE ======================
                log.info(f"Processing table CODE")
                code, insn_list = read_code(br, head.CODE_SIZE)
                code_pad = br.read_bytes(head.STRPOOL_A_OFS - br.tell())

                # ====================== STRPOOL ======================
                log.info(f"Processing table STRPOOL_A, STRPOOL_B")
                pool_a = br.read_bytes(head.STRPOOL_A_SIZE)
                pool_b = br.read_bytes(head.STRPOOL_B_SIZE)
        except EOFError as e:
            raise_if_invalid([f"Unexpected end of file ({e})"], AsbException)

        asb = cls(
            head=head,
            label_list=label_list,
            code=code,
            insn_list=insn_list,
            code_pad=code_pad,
            pool_a=pool_a,
            pool_b=pool_b,
            file_size=file_size,
        )

        violations = asb.validate()
        raise_if_invalid(violations, AsbException)

        return asb

    def validate(self) -> list[str]:
        violations: list[str] = []

        # check for HEAD
        violations += validate_head(self._HEAD, self._file_size)

        # check for LABEL_LIST
        violations += validate_label_list(self._HEAD, self._LABEL_LIST)

        # check for CODE
        violations += validate_code(self._HEAD, self._LABEL_LIST, self._INSN_LIST)

        # check for CODE_PAD, STRPOOL_A, STRPOOL_B
        violations += validate_strpool(self._HEAD, self._CODE_PAD, self._STRPOOL_A, self._STRPOOL_B)

        # check for the string references. They need the label list and the code to be valid
        if not violations:
            violations += validate_str_refs(self._HEAD, self._STRPOOL_A, self.get_str_ref_list())

        return violations

    # ========= utils ==========
    def get_head(self) -> ASB_HEAD:
        return self._HEAD

    def get_label_list(self) -> list[ASB_LABEL]:
        return self._LABEL_LIST

    def get_code(self) -> bytes:
        return self._CODE

    def get_code_pad(self) -> bytes:
        return self._CODE_PAD

    def get_strpool_a(self) -> bytes:
        return self._STRPOOL_A

    def get_strpool_b(self) -> bytes:
        return self._STRPOOL_B

    def get_str_ref_list(self) -> list[StrRef]:
        if self._ref_list is None:
            self._ref_list = find_str_refs(self._LABEL_LIST, self._INSN_LIST)
        return self._ref_list

    def get_text_ref_list(self) -> list[StrRef]:
        """The references of the translation targets in the order of TEXT_ID."""
        text_list = [ref for ref in self.get_str_ref_list() if ref.TEXT_ID is not None]
        text_list.sort(key=lambda ref: ref.TEXT_ID)  # type: ignore[arg-type, return-value]
        return text_list

    def get_str_a(self, ofs: int) -> str:
        return self._STRPOOL_A[ofs:self._STRPOOL_A.index(b"\x00", ofs)].decode("utf-8", errors="replace")

    def get_label_name(self, label_idx: int) -> str:
        return self.get_str_a(self._LABEL_LIST[label_idx].NAME_OFS) if 0 <= label_idx < len(self._LABEL_LIST) else ""
