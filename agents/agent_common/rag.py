"""Retrieval-augmented generation: ingestion (extract, chunk, embed, index) and hybrid retrieval with
role-based access filters and source citations.

Backends
* LocalIndex  - BM25 keyword ranking fused (reciprocal rank fusion) with cosine similarity when
                embeddings are available. Used for local development and tests.
* AzureSearch - Azure AI Search hybrid query (keyword + vector) with an OData audience filter.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from .config import settings
from .guardrails import screen_injection

log = logging.getLogger(__name__)

AUDIENCE_BY_ROLE = {
    "patient": {"public"},
    "receptionist": {"public", "staff"},
    "doctor": {"public", "staff", "clinical"},
    "nurse": {"public", "staff", "clinical"},
    "pharmacist": {"public", "staff", "clinical"},
    "lab_technician": {"public", "staff", "clinical"},
    "billing_officer": {"public", "staff", "billing"},
    "admin": {"public", "staff", "billing"},
    "service": {"public", "staff", "clinical", "billing"},
}


@dataclass
class Chunk:
    id: str
    doc_id: str
    title: str
    section: str
    text: str
    audience: str
    doc_type: str
    source: str
    version: str = "1"
    embedding: list[float] | None = field(default=None, repr=False)


# --- extraction and chunking ---------------------------------------------------------------------
def extract_text(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        import io

        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)
        return {"title": path.stem.replace("_", " ").title()}, text
    text = raw.decode("utf-8")
    meta: dict = {}
    if text.startswith("---"):
        _, fm, text = text.split("---", 2)
        meta = yaml.safe_load(fm) or {}
    return meta, text.strip()


def chunk_text(text: str, max_chars: int = 900, overlap: int = 120) -> list[tuple[str, str]]:
    """Split on markdown headings first, then by size with overlap. Returns (section, text)."""
    out: list[tuple[str, str]] = []
    section = "Overview"
    buf: list[str] = []

    def flush():
        body = "\n".join(buf).strip()
        if not body:
            return
        start = 0
        while start < len(body):
            out.append((section, body[start:start + max_chars]))
            if start + max_chars >= len(body):
                break
            start += max_chars - overlap

    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.*)", line)
        if m:
            flush()
            buf, section = [], m.group(1).strip()
        else:
            buf.append(line)
    flush()
    return out


def build_chunks(path: Path) -> tuple[list[Chunk], list[str]]:
    meta, text = extract_text(path)
    doc_id = meta.get("id") or path.stem
    chunks, quarantined = [], []
    for i, (section, body) in enumerate(chunk_text(text)):
        flagged = screen_injection(body)
        cid = hashlib.sha1(f"{doc_id}:{i}".encode()).hexdigest()[:16]
        if flagged:
            # Documents are data: chunks that try to instruct the model are kept out of the index.
            quarantined.append(f"{doc_id}#{section}: {flagged}")
            log.warning("rag.chunk_quarantined", extra={"doc_id": doc_id, "rules": flagged})
            continue
        chunks.append(Chunk(id=cid, doc_id=doc_id, title=meta.get("title", doc_id), section=section, text=body,
                            audience=meta.get("audience", "staff"), doc_type=meta.get("doc_type", "policy"),
                            source=f"{path.name}#{section}", version=str(meta.get("version", "1"))))
    return chunks, quarantined


# --- embeddings ----------------------------------------------------------------------------------
def embedder():
    if settings.llm_provider == "azure" and settings.aoai_endpoint:
        from langchain_openai import AzureOpenAIEmbeddings

        kw = dict(azure_endpoint=settings.aoai_endpoint, azure_deployment=settings.embed_deployment,
                  api_version=settings.aoai_api_version)
        if settings.aoai_api_key:
            kw["api_key"] = settings.aoai_api_key
        else:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider

            kw["azure_ad_token_provider"] = get_bearer_token_provider(
                DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default")
        return AzureOpenAIEmbeddings(**kw)
    return None


# --- retrieval -----------------------------------------------------------------------------------
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "and", "or", "to", "in", "is", "are", "for", "on", "at", "with", "my", "i", "me",
         "what", "when", "how", "can", "do", "does", "be", "it", "this", "that", "your", "you", "will", "if"}


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class Retriever:
    def search(self, query: str, role: str, k: int = 4, doc_type: str | None = None) -> list[dict]:
        raise NotImplementedError


class LocalIndex(Retriever):
    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self.docs = [tokens(f"{c.title} {c.section} {c.section} {c.text}") for c in chunks]  # section weighted
        self.avgdl = sum(map(len, self.docs)) / max(len(self.docs), 1)
        self.df: dict[str, int] = {}
        for d in self.docs:
            for t in set(d):
                self.df[t] = self.df.get(t, 0) + 1
        self._embedder = None

    def _bm25(self, q: list[str], i: int, k1: float = 1.4, b: float = 0.75) -> float:
        d = self.docs[i]
        score = 0.0
        for t in q:
            if t not in self.df:
                continue
            tf = d.count(t)
            idf = math.log(1 + (len(self.docs) - self.df[t] + 0.5) / (self.df[t] + 0.5))
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(d) / self.avgdl))
        return score

    def search(self, query: str, role: str, k: int = 4, doc_type: str | None = None) -> list[dict]:
        allowed = AUDIENCE_BY_ROLE.get(role, {"public"})
        idx = [i for i, c in enumerate(self.chunks) if c.audience in allowed and (doc_type is None or
                                                                                   c.doc_type == doc_type)]
        q = tokens(query)
        keyword = sorted(((self._bm25(q, i), i) for i in idx), reverse=True)
        ranks: dict[int, float] = {}
        for r, (s, i) in enumerate(keyword):
            if s > 0:
                ranks[i] = ranks.get(i, 0) + 1 / (60 + r)
        if any(c.embedding for c in self.chunks):
            emb = embedder()
            if emb is not None:
                qv = emb.embed_query(query)
                vec = sorted(((_cos(qv, self.chunks[i].embedding), i) for i in idx if self.chunks[i].embedding),
                             reverse=True)
                for r, (_, i) in enumerate(vec[:20]):
                    ranks[i] = ranks.get(i, 0) + 1 / (60 + r)
        best = sorted(ranks.items(), key=lambda x: -x[1])[:k]
        return [{"source": self.chunks[i].source, "title": self.chunks[i].title, "section": self.chunks[i].section,
                 "text": self.chunks[i].text, "doc_type": self.chunks[i].doc_type, "score": round(s, 4)}
                for i, s in best]


def _cos(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)) or 1)


class AzureSearch(Retriever):
    def __init__(self) -> None:
        from azure.identity import DefaultAzureCredential
        from azure.search.documents import SearchClient

        self.client = SearchClient(settings.search_endpoint, settings.search_index, _search_credential())
        self.emb = embedder()

    def search(self, query: str, role: str, k: int = 4, doc_type: str | None = None) -> list[dict]:
        from azure.search.documents.models import VectorizedQuery

        allowed = AUDIENCE_BY_ROLE.get(role, {"public"})
        flt = "search.in(audience, '" + ",".join(sorted(allowed)) + "', ',')"
        if doc_type:
            flt += f" and doc_type eq '{doc_type}'"
        vq = [VectorizedQuery(vector=self.emb.embed_query(query), k_nearest_neighbors=20, fields="embedding")] \
            if self.emb else None
        results = self.client.search(search_text=query, vector_queries=vq, filter=flt, top=k,
                                     select=["source", "title", "section", "text", "doc_type"])
        return [{**{f: r[f] for f in ("source", "title", "section", "text", "doc_type")},
                 "score": r["@search.score"]} for r in results]


_index_cache: Retriever | None = None


def local_index_path() -> Path:
    return Path(settings.knowledge_dir).parent / "knowledge_index.json"


def ingest_directory(directory: Path | None = None, embed: bool = True) -> dict:
    directory = directory or Path(settings.knowledge_dir)
    chunks, quarantined = [], []
    for path in sorted(directory.glob("*")):
        if path.suffix.lower() in (".md", ".txt", ".pdf"):
            c, q = build_chunks(path)
            chunks += c
            quarantined += q
    emb = embedder() if embed else None
    if emb is not None:
        vectors = emb.embed_documents([f"{c.title}\n{c.section}\n{c.text}" for c in chunks])
        for c, v in zip(chunks, vectors):
            c.embedding = v
    if settings.rag_backend == "azure":
        ensure_search_index(len(chunks[0].embedding) if chunks and chunks[0].embedding else None)
        push_to_azure_search(chunks)
    else:
        local_index_path().write_text(json.dumps([asdict(c) for c in chunks]))
    global _index_cache
    _index_cache = None
    return {"documents": len({c.doc_id for c in chunks}), "chunks": len(chunks), "quarantined": quarantined,
            "embedded": emb is not None}


def _search_credential():
    """API key when configured (e.g. a VM without managed identity), otherwise Entra ID / managed identity."""
    if settings.search_api_key:
        from azure.core.credentials import AzureKeyCredential

        return AzureKeyCredential(settings.search_api_key)
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


def ensure_search_index(dimensions: int | None) -> None:
    """Create or update the knowledge index. The vector field is sized to the embedding model in use, so the
    deployment can switch between text-embedding-3-small/large or ada-002 without code changes."""
    from azure.identity import DefaultAzureCredential
    from azure.search.documents.indexes import SearchIndexClient
    from azure.search.documents.indexes.models import (HnswAlgorithmConfiguration, SearchableField, SearchField,
                                                       SearchFieldDataType, SearchIndex, SimpleField,
                                                       VectorSearch, VectorSearchProfile)

    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SimpleField(name="doc_id", type=SearchFieldDataType.String, filterable=True),
        SearchableField(name="title", type=SearchFieldDataType.String),
        SearchableField(name="section", type=SearchFieldDataType.String),
        SearchableField(name="text", type=SearchFieldDataType.String),
        SimpleField(name="audience", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="doc_type", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="source", type=SearchFieldDataType.String),
        SimpleField(name="version", type=SearchFieldDataType.String),
    ]
    vector = None
    if dimensions:
        fields.append(SearchField(name="embedding", type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
                                  searchable=True, vector_search_dimensions=dimensions,
                                  vector_search_profile_name="kb-vector"))
        vector = VectorSearch(algorithms=[HnswAlgorithmConfiguration(name="kb-hnsw")],
                              profiles=[VectorSearchProfile(name="kb-vector", algorithm_configuration_name="kb-hnsw")])
    client = SearchIndexClient(settings.search_endpoint, _search_credential())
    client.create_or_update_index(SearchIndex(name=settings.search_index, fields=fields, vector_search=vector))
    log.info("rag.index_ready", extra={"index": settings.search_index, "dimensions": dimensions})


def push_to_azure_search(chunks: list[Chunk]) -> None:
    from azure.identity import DefaultAzureCredential
    from azure.search.documents import SearchClient

    client = SearchClient(settings.search_endpoint, settings.search_index, _search_credential())
    client.merge_or_upload_documents([{k: v for k, v in asdict(c).items() if v is not None} for c in chunks])


def get_retriever() -> Retriever:
    global _index_cache
    if _index_cache is None:
        if settings.rag_backend == "azure" and settings.search_endpoint:
            _index_cache = AzureSearch()
        else:
            path = local_index_path()
            if not path.exists():
                ingest_directory(embed=False)
            _index_cache = LocalIndex([Chunk(**c) for c in json.loads(path.read_text())])
    return _index_cache
