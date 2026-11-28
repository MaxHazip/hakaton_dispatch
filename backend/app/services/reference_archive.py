"""Read the team's educational Markdown scenarios as a separate review-only corpus."""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from backend.app.schemas.knowledge import ReferenceImport, ReferenceQuery
from backend.app.services.scenario_index import DIMENSIONS, MODEL

SOURCE = "demo://draft-smp-reference"
SECTIONS = (
    "Ключевые фразы для поиска",
    "Первичные вопросы — не откладывать",
    "Скрипт разговора — ключевые вопросы",
    "Ответы диспетчера и ветвление",
    "Признаки для немедленного внимания оператора",
    "Карточка вызова",
    "Пример для проверки RAG",
    "Завершение",
    "Источники общего подхода",
)
EVALUATION = "Пример для проверки RAG"
MAX_MD_BYTES = 100_000


@dataclass(frozen=True)
class Draft:
    id: str
    title: str
    filename: str
    sha256: str
    sections: dict[str, str]

    @property
    def retrieval_text(self):
        return self.title + "\n" + self.sections[SECTIONS[0]]

    def payload(self):
        return json.dumps({
            "id": self.id, "title": self.title, "filename": self.filename,
            "source_sha256": self.sha256, "status": "educational_mvp",
            "human_review_required": True,
            "sections": {key: value for key, value in self.sections.items() if key != EVALUATION},
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parse_draft(filename: str, raw: bytes) -> Draft:
    if len(raw) > MAX_MD_BYTES:
        raise ValueError("Markdown file exceeds limit")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    header = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not header:
        raise ValueError(f"{filename}: missing metadata")
    metadata = {}
    for line in header[1].splitlines():
        key, sep, value = line.partition(":")
        if not sep or key in metadata:
            raise ValueError(f"{filename}: invalid metadata")
        metadata[key] = value.strip()
    if set(metadata) != {"id", "title", "status", "human_review_required"}:
        raise ValueError(f"{filename}: unexpected metadata fields")
    if metadata["status"] != "educational_mvp" or metadata["human_review_required"] != "true":
        raise ValueError(f"{filename}: only educational drafts accepted")
    ident = metadata["id"]
    if not re.fullmatch(r"smp_[0-9]{2}", ident) or not filename.startswith(ident[4:] + "_"):
        raise ValueError(f"{filename}: scenario ID mismatch")
    title = json.loads(metadata["title"])
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{filename}: invalid title")
    body = text[header.end():]
    if not re.search(r"^# " + re.escape(title) + r"\s*$", body, re.M):
        raise ValueError(f"{filename}: title mismatch")
    parts = re.split(r"^## ([^\n]+)\n", body, flags=re.M)
    headings = parts[1::2]
    if tuple(headings) != SECTIONS:
        raise ValueError(f"{filename}: missing, duplicate or reordered sections")
    sections = {key: value.strip() for key, value in zip(headings, parts[2::2], strict=True)}
    if not all(sections.values()):
        raise ValueError(f"{filename}: empty section")
    return Draft(ident, title, filename, hashlib.sha256(raw).hexdigest(), sections)


def load_archive(path: Path) -> list[Draft]:
    result = []
    with ZipFile(path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = PurePosixPath(info.filename).name
            if not name.lower().endswith(".md"):
                continue  # PDF files are not synthetic reference data.
            if info.file_size > MAX_MD_BYTES or len(result) >= 100:
                raise ValueError("Archive Markdown limit exceeded")
            with archive.open(info) as stream:
                raw = stream.read(MAX_MD_BYTES + 1)
            result.append(parse_draft(name, raw))
    result.sort(key=lambda item: item.id)
    if not result or len({item.id for item in result}) != len(result):
        raise ValueError("Empty archive or duplicate scenario IDs")
    return result


def version(drafts: list[Draft]) -> str:
    payload = "\n".join(draft.payload() for draft in drafts)
    return "review-v1:" + hashlib.sha256(payload.encode()).hexdigest()


def build_index(drafts: list[Draft], encode) -> ReferenceImport:
    return ReferenceImport(synthetic=True, source_url=SOURCE,
        title="Сценарии СМП: черновики для экспертизы", version=version(drafts),
        model_name=MODEL, dimensions=DIMENSIONS,
        chunks=[{"position": index, "section": draft.id, "content": draft.payload(),
                 "embedding": list(encode("passage: " + draft.retrieval_text))}
                for index, draft in enumerate(drafts)])


def build_query(drafts: list[Draft], vector) -> ReferenceQuery:
    return ReferenceQuery(source_url=SOURCE, version=version(drafts), model_name=MODEL,
                          dimensions=DIMENSIONS, embedding=list(vector), limit=min(20, len(drafts)))
