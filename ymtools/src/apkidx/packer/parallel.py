import os
import zlib
from collections import deque
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from typing import Iterable, Iterator, Protocol, TypeVar

from ymtools.src.binutils.BinaryReader import BinaryReader

READ_THREADS = 16
MAX_COMPRESS_WORKERS = 32  # ProcessPoolExecutor allows up to 61 on Windows
MAX_PENDING_BYTES = 256 * 1024 * 1024  # limits the memory usage, uncompressed size
MAX_PENDING_FILES = 2048


class FileNode(Protocol):
    src_path: Path | None
    size: int
    compress: bool


T = TypeVar("T", bound=FileNode)


def read_file(path: Path, size: int) -> bytes:
    with BinaryReader(path) as br:
        return br.read_bytes(size)


def compress_file(path: Path, size: int) -> bytes:
    # must use the same level and chunk size as Packer._make_file_chunks()
    compressor = zlib.compressobj(9)
    with BinaryReader(path) as br:
        chunks = [compressor.compress(chunk) for chunk in br.read_chunks(size)]
    chunks.append(compressor.flush())
    return b"".join(chunks)


class ParallelLoader:
    """
    Loads the data to store in the apk in advance, using threads for reading and processes for compression.
    The results are returned in the order of the input, so the writer does not need to know about it.
    """

    def __init__(self) -> None:
        workers = max(1, min((os.cpu_count() or 1) - 2, MAX_COMPRESS_WORKERS))
        self._readers = ThreadPoolExecutor(READ_THREADS)
        self._compressors = ProcessPoolExecutor(workers)  # processes are started when the first file is submitted

    def __enter__(self) -> "ParallelLoader":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._readers.shutdown(cancel_futures=True)
        self._compressors.shutdown(cancel_futures=True)

    def load(self, nodes: Iterable[T]) -> Iterator[tuple[T, bytes]]:
        pending: deque[tuple[T, Future[bytes]]] = deque()
        pending_bytes = 0

        for node in nodes:
            while pending and (pending_bytes + node.size > MAX_PENDING_BYTES or len(pending) >= MAX_PENDING_FILES):
                done, future = pending.popleft()
                yield done, future.result()
                pending_bytes -= done.size

            assert node.src_path is not None
            if node.compress:
                future = self._compressors.submit(compress_file, node.src_path, node.size)
            else:
                future = self._readers.submit(read_file, node.src_path, node.size)
            pending.append((node, future))
            pending_bytes += node.size

        while pending:
            done, future = pending.popleft()
            yield done, future.result()
