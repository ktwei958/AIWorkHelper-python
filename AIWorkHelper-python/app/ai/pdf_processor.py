from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader


@dataclass
class DocumentChunk:
    content: str
    source: str
    chunk_index: int


class PDFProcessor:
    def extract_text_from_pdf(self, file_path: str) -> str:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"file does not exist: {file_path}")

        reader = PdfReader(str(path))
        text_parts: list[str] = []
        for page in reader.pages:
            # pypdf 某些页面可能返回 None，这里统一兜底为空串。
            text_parts.append(page.extract_text() or "")

        text = "\n".join(text_parts).strip()
        if not text:
            raise ValueError("no text extracted from pdf")
        return self._clean_text(text)

    def load_and_split_pdf(self, file_path: str, chunk_size: int = 500, chunk_overlap: int = 50) -> list[DocumentChunk]:
        # 提供给向量库的标准入口：抽取文本 -> 清洗 -> 切块。
        text = self.extract_text_from_pdf(file_path)
        pieces = self._split_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        return [DocumentChunk(content=piece, source=file_path, chunk_index=i) for i, piece in enumerate(pieces)]

    def _clean_text(self, text: str) -> str:
        lines = text.splitlines()
        cleaned: list[str] = []
        prev_empty = False
        for line in lines:
            line = line.strip()
            if not line:
                if not prev_empty:
                    cleaned.append("")
                    prev_empty = True
            else:
                cleaned.append(line)
                prev_empty = False
        return "\n".join(cleaned)

    def _split_text(self, text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
        if chunk_size <= 0:
            chunk_size = 1000
        if chunk_overlap < 0:
            chunk_overlap = 0

        chunks: list[str] = []
        start = 0
        text_len = len(text)

        while start < text_len:
            end = min(start + chunk_size, text_len)
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= text_len:
                break
            start = max(0, end - chunk_overlap)

        return chunks
