import logging
from pathlib import Path

from ymtools.src.asb._json import build_json
from ymtools.src.asb.asb import ASB
from ymtools.src.asb.exceptions import AsbStrDumpException

log = logging.getLogger(__name__)


"""
asb 문자열 덤프 과정 정리
1. asb 파일을 읽는다(구조를 검증하며 위반이 있으면 예외)
2. 문자열 풀 A를 가리키는 참조를 모두 찾는다. 가상 스택으로 네이티브 함수의 인자를 따라가며 찾는다. 자세한 것은 _refs.py 참고
3. 그 중 번역 대상(대사, 선택지, 안내문)의 문자열을 json 형식에 맞게 만든다. 형식은 _json.py 참고
4. 임시 파일에 저장한다
5. 임시파일을 출력 파일로 이름 바꾼다(중간에 실패하면 지워져야함)
6. 끝

출력 경로
- 출력 경로는 json 파일이다
"""


class AsbStrDumper:
    def __init__(self, input_path: Path, output_path: Path) -> None:
        if not input_path.name.lower().endswith(".asb"):
            raise AsbStrDumpException(f"This is not asb file: {input_path}")
        if output_path.is_dir():
            raise AsbStrDumpException(f"The output path must be a file: {output_path}")

        self.INPUT_PATH = input_path
        self.OUTPUT_PATH = output_path
        self.TEMP_PATH = output_path.with_name(output_path.name + ".tmp")

    def run(self) -> int:
        log.info("AsbStrDumper starting")

        if self.INPUT_PATH.resolve() == self.OUTPUT_PATH.resolve():
            raise AsbStrDumpException(f"The output path must not be the same as the input path: {self.INPUT_PATH}")

        asb = ASB.read_asb(self.INPUT_PATH)
        log.info(f"Module: {asb.get_head().module_name}, Labels: {len(asb.get_label_list())}, Texts: {len(asb.get_text_ref_list())}")

        log.info(f"Make json: {self.OUTPUT_PATH}")
        self.OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.TEMP_PATH.write_text(build_json(asb), encoding="utf-8", newline="\n")
            self.TEMP_PATH.replace(self.OUTPUT_PATH)
        except BaseException:
            self.TEMP_PATH.unlink(missing_ok=True)
            raise

        log.info("AsbStrDumper finished")
        return 0
