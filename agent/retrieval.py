"""Find KPI definitions and their schema context using glossary keywords."""

import re
from dataclasses import dataclass
from pathlib import Path


KNOWLEDGE_DIR = Path(__file__).resolve().parents[1] / "knowledge"


@dataclass(frozen=True)
class KnowledgeDocument:
    id: str
    title: str
    text: str
    aliases: tuple[tuple[str, ...], ...]
    views: tuple[str, ...]

    @property
    def planning_text(self) -> str:
        heading, _, metadata_and_body = self.text.partition("\n\n")
        _, _, body = metadata_and_body.partition("\n\n")
        if not body:
            return self.text
        definition = body.partition("```")[0].strip()
        return f"{heading}\n\n{definition}"


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", text.casefold()))


def load_documents() -> dict[str, KnowledgeDocument]:
    documents = {}
    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8").strip()
        heading, _, remainder = text.partition("\n\n")
        tags, _, body = remainder.partition("\n\n")
        metadata = dict(line.split(": ", 1) for line in tags.splitlines() if ": " in line)
        document_id = metadata.get("ID", "")
        if not heading.startswith("# ") or not body or not document_id.startswith(("kpi.", "view.")):
            raise ValueError(f"Invalid knowledge document: {path.name}")
        if document_id in documents:
            raise ValueError(f"Duplicate knowledge document ID: {document_id}")

        title = heading.removeprefix("# ")
        aliases = (title, *metadata.get("Aliases", "").split("|"))
        tokenized_aliases = tuple(dict.fromkeys(words for alias in aliases if (words := _tokens(alias))))
        views = tuple(view.strip() for view in metadata["Views"].split("|")) if "Views" in metadata else ()
        documents[document_id] = KnowledgeDocument(document_id, title, text, tokenized_aliases, views)

    schema_ids = {document_id for document_id in documents if document_id.startswith("view.")}
    for document in documents.values():
        if document.id.startswith("kpi.") and (not document.views or not schema_ids.issuperset(document.views)):
            raise ValueError(f"{document.id} needs valid schema document IDs in its Views field.")
    return documents


def _rank_matches(
    words: tuple[str, ...], documents: dict[str, KnowledgeDocument]
) -> list[str]:
    matches = []
    for document in documents.values():
        for phrase in document.aliases:
            width = len(phrase)
            for start in range(len(words) - width + 1):
                if words[start:start + width] == phrase:
                    matches.append((-width, start, document.id))

    # A longer match takes precedence when it contains a more general phrase.
    claimed = set()
    ranked = {}
    for negative_width, start, document_id in sorted(matches):
        span = range(start, start - negative_width)
        if claimed.isdisjoint(span):
            claimed.update(span)
            ranked[document_id] = None
    return list(ranked)


def retrieve(question: str, *, include_schema: bool = False) -> tuple[KnowledgeDocument, ...]:
    """Find matching definitions and the relevant or complete approved schema."""
    words = _tokens(question)
    if not words:
        return ()

    documents = load_documents()
    ranked = _rank_matches(words, documents)
    metrics = [documents[document_id] for document_id in ranked if document_id.startswith("kpi.")]
    if include_schema:
        schema = tuple(document for document in documents.values() if document.id.startswith("view."))
        return (*schema, *metrics)
    if not metrics:
        return tuple(documents[document_id] for document_id in ranked)

    selected = {}
    for metric in metrics:
        selected[metric.id] = metric
        # The glossary lists the default view first and more specific views after it.
        view_id = next((view for view in reversed(metric.views) if view in ranked), metric.views[0])
        selected[view_id] = documents[view_id]
    return tuple(selected.values())
