import logging
from pathlib import Path

from ymtools.src.abf._json import build_json
from ymtools.src.abf._txt import build_text
from ymtools.src.abf.abf import ABF
from ymtools.src.abf.exceptions import AbfDumpException

log = logging.getLogger(__name__)


"""
abf 덤프 과정 정리
1. abf 파일을 읽는다(구조를 검증하며 위반이 있으면 예외). 같은 폴더의 아틀라스(gxt)는 읽지 않는다
2. 폰트 정보, 아틀라스 정보, 글자 목록을 해석해서 출력 형식에 맞게 만든다
    - json: abf의 내부 구조를 담는다. 형식은 _json.py 참고
    - txt: 폰트에 포함된 모든 글자를 나열한다. 형식은 _txt.py 참고
3. 임시 파일에 저장한다
4. 임시파일을 출력 파일로 이름 바꾼다(중간에 실패하면 지워져야함)
5. 끝

출력 경로
- 출력 경로는 디렉터리이고 파일 이름은 abf 파일과 같다(확장자만 다름)
"""


class AbfDumper:
    def __init__(self, input_path: Path, output_path: Path) -> None:
        if not input_path.name.lower().endswith(".abf"):
            raise AbfDumpException(f"This is not abf file: {input_path}")
        if output_path.exists() and not output_path.is_dir():
            raise AbfDumpException(f"The output path must be a directory: {output_path}")

        self.INPUT_PATH = input_path
        self.OUTPUT_PATHS = {fmt: output_path / f"{input_path.stem}.{fmt}" for fmt in ("json", "txt")}

    def run(self) -> int:
        log.info("AbfDumper starting")

        if self.INPUT_PATH.resolve() in {path.resolve() for path in self.OUTPUT_PATHS.values()}:
            raise AbfDumpException(f"The output path must not be the same as the input path: {self.INPUT_PATH}")

        abf = ABF.read_abf(self.INPUT_PATH)
        log.info(f"Font: {abf.get_hdet().font_name}, Glyphs: {len(abf.get_glyph_list())}")

        temp_paths = {fmt: path.with_name(path.name + ".tmp") for fmt, path in self.OUTPUT_PATHS.items()}
        try:
            for fmt, path in self.OUTPUT_PATHS.items():
                log.info(f"Make {fmt}: {path}")
                path.parent.mkdir(parents=True, exist_ok=True)
                text = build_json(abf) if fmt == "json" else build_text(abf)
                temp_paths[fmt].write_text(text, encoding="utf-8", newline="\n")
            for fmt, path in self.OUTPUT_PATHS.items():
                temp_paths[fmt].replace(path)
        except BaseException:
            for temp_path in temp_paths.values():
                temp_path.unlink(missing_ok=True)
            raise

        log.info("AbfDumper finished")
        return 0
