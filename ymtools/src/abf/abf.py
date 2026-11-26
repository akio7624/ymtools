import logging
from pathlib import Path

from ymtools.src.abf._reader import (
    read_bfntcblk, read_bfnthcmn, read_bfnthdet, read_bfnthead, read_bfntpblk, read_bfntpinf, read_endibige, read_geneeof,
)
from ymtools.src.abf._tables import (
    ABF_BFNTCBLK, ABF_BFNTHCMN, ABF_BFNTHDET, ABF_BFNTHEAD, ABF_BFNTPBLK, ABF_BFNTPINF, ABF_ENDIBIGE, ABF_GENEEOF, ABF_GLYPH,
)
from ymtools.src.abf._validator import (
    validate_bfntcblk, validate_bfnthcmn, validate_bfnthdet, validate_bfnthead, validate_bfntpblk, validate_bfntpinf, validate_endibige,
    validate_geneeof,
)
from ymtools.src.abf.exceptions import AbfException
from ymtools.src.apkidx.structure._validator import raise_if_invalid
from ymtools.src.binutils.BinaryReader import BinaryReader

__all__ = ["ABF", "AbfException"]
log = logging.getLogger(__name__)


class ABF:
    def __init__(
        self,
        endibige: ABF_ENDIBIGE,
        bfnthead: ABF_BFNTHEAD,
        bfnthdet: ABF_BFNTHDET,
        bfnthcmn: ABF_BFNTHCMN,
        bfntpblk: ABF_BFNTPBLK,
        bfntpinf: ABF_BFNTPINF,
        bfntcblk: ABF_BFNTCBLK,
        geneeof: ABF_GENEEOF,
        trailing_size: int = 0,
    ) -> None:
        self._ENDIBIGE = endibige
        self._BFNTHEAD = bfnthead
        self._BFNTHDET = bfnthdet
        self._BFNTHCMN = bfnthcmn
        self._BFNTPBLK = bfntpblk
        self._BFNTPINF = bfntpinf
        self._BFNTCBLK = bfntcblk
        self._GENEEOF = geneeof
        self._trailing_size = trailing_size  # the size of the data after GENEEOF

    @classmethod
    def read_abf(cls, path: Path) -> "ABF":
        log.info(f"reading ABF: {path}")

        try:
            with BinaryReader(path) as br:
                # ====================== ENDIBIGE ======================
                signature = br.read_bytes(8)
                br.skip(-8)
                if signature == b"ENDILTLE":
                    raise_if_invalid(["Little endian abf file is not supported"], AbfException)
                log.info(f"Processing table ENDIBIGE")
                endibige = read_endibige(br)

                # ====================== BFNTHEAD ======================
                log.info(f"Processing table BFNTHEAD")
                bfnthead = read_bfnthead(br)

                # ====================== BFNTHDET ======================
                log.info(f"Processing table BFNTHDET")
                bfnthdet = read_bfnthdet(br)

                # ====================== BFNTHCMN ======================
                log.info(f"Processing table BFNTHCMN")
                bfnthcmn = read_bfnthcmn(br)

                # ====================== BFNTPBLK ======================
                log.info(f"Processing table BFNTPBLK")
                bfntpblk = read_bfntpblk(br)

                # ====================== BFNTPINF ======================
                log.info(f"Processing table BFNTPINF")
                bfntpinf = read_bfntpinf(br)

                # ====================== BFNTCBLK ======================
                log.info(f"Processing table BFNTCBLK")
                bfntcblk = read_bfntcblk(br)

                # ====================== GENEEOF ======================
                log.info(f"Processing table GENEEOF")
                geneeof = read_geneeof(br)

                trailing_size = path.stat().st_size - br.tell()
        except EOFError as e:
            raise_if_invalid([f"Unexpected end of file ({e})"], AbfException)

        abf = cls(
            endibige=endibige,
            bfnthead=bfnthead,
            bfnthdet=bfnthdet,
            bfnthcmn=bfnthcmn,
            bfntpblk=bfntpblk,
            bfntpinf=bfntpinf,
            bfntcblk=bfntcblk,
            geneeof=geneeof,
            trailing_size=trailing_size,
        )

        violations = abf.validate()
        raise_if_invalid(violations, AbfException)

        return abf

    def validate(self) -> list[str]:
        violations: list[str] = []

        # check for ENDIBIGE
        violations += validate_endibige(self._ENDIBIGE)

        # check for BFNTHEAD
        violations += validate_bfnthead(self._BFNTHEAD)

        # check for BFNTHDET
        violations += validate_bfnthdet(self._BFNTHDET)

        # check for BFNTHCMN
        violations += validate_bfnthcmn(self._BFNTHCMN, self._BFNTCBLK)

        # check for BFNTPBLK
        violations += validate_bfntpblk(self._BFNTPBLK)

        # check for BFNTPINF
        violations += validate_bfntpinf(self._BFNTPINF)

        # check for BFNTCBLK
        violations += validate_bfntcblk(self._BFNTCBLK, self._BFNTHCMN)

        # check for GENEEOF
        violations += validate_geneeof(self._GENEEOF)
        if self._trailing_size != 0:
            violations.append(f"There must be no data after the GENEEOF table, current: {self._trailing_size} byte(s)")

        return violations

    # ========= utils ==========
    def get_hdet(self) -> ABF_BFNTHDET:
        return self._BFNTHDET

    def get_hcmn(self) -> ABF_BFNTHCMN:
        return self._BFNTHCMN

    def get_pinf(self) -> ABF_BFNTPINF:
        return self._BFNTPINF

    def get_glyph_list(self) -> list[ABF_GLYPH]:
        return self._BFNTCBLK.GLYPH_LIST
