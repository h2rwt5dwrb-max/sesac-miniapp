"""공식 자료를 문단 단위로 적재하고 근거 문단을 검색하는 RAG 유틸리티."""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from langchain_upstage import UpstageEmbeddings


ROOT = Path(__file__).resolve().parent
SOURCES_PATH = ROOT / "data" / "rag_sources.json"
COLLECTION_ID = "sesac_miniapp_planner_v3"
EMBEDDING_MODEL = "solar-embedding-2"
EMBEDDING_DIMENSIONS = 1024
MIN_SIMILARITY = 0.70
TOP_K = 4
NOT_FOUND_ANSWER = "문서에서 근거를 찾지 못했습니다. 원문에서 직접 확인해 주세요."


@dataclass(frozen=True)
class Paragraph:
    collection_id: str
    document_id: str
    document_title: str
    source_url: str
    paragraph_number: int
    content: str


@dataclass(frozen=True)
class Evidence:
    document_id: str
    document_title: str
    source_url: str
    paragraph_number: int
    content: str
    similarity: float


@dataclass(frozen=True)
class RagAnswer:
    answer: str
    evidence: tuple[Evidence, ...]
    found: bool


def load_source_paragraphs(sources_path: Path = SOURCES_PATH) -> list[Paragraph]:
    """공식 출처 텍스트를 빈 줄 기준으로 번호가 있는 문단으로 만든다."""
    sources = json.loads(sources_path.read_text(encoding="utf-8"))
    paragraphs: list[Paragraph] = []
    for source in sources:
        source_path = ROOT / source["path"]
        body = source_path.read_text(encoding="utf-8")
        blocks = [block.strip() for block in body.split("\n\n") if block.strip()]
        paragraph_number = 0
        for content in blocks:
            if content.startswith("출처:") or content.startswith("추가 출처:"):
                continue
            paragraph_number += 1
            paragraphs.append(
                Paragraph(
                    collection_id=COLLECTION_ID,
                    document_id=source["id"],
                    document_title=source["title"],
                    source_url=source["source_url"],
                    paragraph_number=paragraph_number,
                    content=content,
                )
            )
    return paragraphs


def _embedding_client():
    return UpstageEmbeddings(model=EMBEDDING_MODEL)


def _connect(db_url: str):
    import psycopg

    return psycopg.connect(db_url, connect_timeout=5)


def _vector_literal(values: list[float]) -> str:
    if len(values) != EMBEDDING_DIMENSIONS:
        raise ValueError("임베딩 차원이 설정과 일치하지 않습니다.")
    return "[" + ",".join(f"{value:.9g}" for value in values) + "]"


def ingest_sources(
    db_url: str,
    embedder=None,
    connect: Callable = _connect,
) -> int:
    """모든 문단을 임베딩해 Supabase PostgreSQL에 upsert한다."""
    paragraphs = load_source_paragraphs()
    if not paragraphs:
        return 0
    model = embedder or _embedding_client()
    vectors = model.embed_documents([paragraph.content for paragraph in paragraphs])
    if len(vectors) != len(paragraphs):
        raise ValueError("임베딩 결과 수가 문단 수와 다릅니다.")

    statement = """
        INSERT INTO public.rag_paragraphs (
            collection_id, document_id, document_title, source_url,
            paragraph_number, content, embedding
        ) VALUES (%s, %s, %s, %s, %s, %s, %s::public.vector)
        ON CONFLICT (collection_id, document_id, paragraph_number)
        DO UPDATE SET document_title = EXCLUDED.document_title,
            source_url = EXCLUDED.source_url, content = EXCLUDED.content,
            embedding = EXCLUDED.embedding
    """
    with connect(db_url) as connection:
        with connection.cursor() as cursor:
            for paragraph, vector in zip(paragraphs, vectors, strict=True):
                cursor.execute(
                    statement,
                    (
                        paragraph.collection_id,
                        paragraph.document_id,
                        paragraph.document_title,
                        paragraph.source_url,
                        paragraph.paragraph_number,
                        paragraph.content,
                        _vector_literal(vector),
                    ),
                )
    return len(paragraphs)


def search_paragraphs(
    question: str,
    db_url: str,
    embedder=None,
    connect: Callable = _connect,
    top_k: int = TOP_K,
    min_similarity: float = MIN_SIMILARITY,
) -> list[Evidence]:
    """질문과 가까운 같은 컬렉션 문단만 유사도 순으로 반환한다."""
    if not question.strip():
        return []
    model = embedder or _embedding_client()
    query_vector = _vector_literal(model.embed_query(question.strip()))
    statement = """
        SELECT document_id, document_title, source_url, paragraph_number,
               content,
               1 - (embedding OPERATOR(public.<=>)
                    %s::public.vector) AS similarity
        FROM public.rag_paragraphs
        WHERE collection_id = %s
          AND 1 - (embedding OPERATOR(public.<=>)
                   %s::public.vector) >= %s
        ORDER BY embedding OPERATOR(public.<=>) %s::public.vector
        LIMIT %s
    """
    with connect(db_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                statement,
                (query_vector, COLLECTION_ID, query_vector, min_similarity, query_vector, top_k),
            )
            rows = cursor.fetchall()
    return [
        Evidence(
            document_id=row[0],
            document_title=row[1],
            source_url=row[2],
            paragraph_number=row[3],
            content=row[4],
            similarity=float(row[5]),
        )
        for row in rows
    ]


def answer_from_evidence(
    question: str,
    evidence: list[Evidence],
    chat_fn=None,
) -> RagAnswer:
    """검색 근거가 기준을 넘을 때만 Solar에 문맥을 전달한다."""
    relevant = tuple(item for item in evidence if item.similarity >= MIN_SIMILARITY)
    if not relevant:
        return RagAnswer(NOT_FOUND_ANSWER, (), False)

    if chat_fn is None:
        from solar import chat

        chat_fn = chat
    context = "\n\n".join(
        f"[{item.document_title} / 문단 {item.paragraph_number}]\n{item.content}"
        for item in relevant
    )
    result = chat_fn(
        [
            {
                "role": "system",
                "content": (
                    "제공된 공식 문서 발췌만 근거로 한국어로 답한다. 근거에 없는 사실은 추측하지 않는다. "
                    "답을 뒷받침하는 문단 번호를 문장에 붙인다. 충분한 근거가 없으면 찾지 못했다고 말한다."
                ),
            },
            {"role": "user", "content": f"질문: {question.strip()}\n\n문서 근거:\n{context}"},
        ],
        model="solar-mini-4-5",
        temperature=0.1,
        max_tokens=700,
    )
    answer = getattr(result, "content", result)
    if isinstance(answer, list):
        answer = "".join(str(item.get("text", "")) for item in answer if isinstance(item, dict))
    answer = str(answer).strip()
    if not answer:
        return RagAnswer(NOT_FOUND_ANSWER, (), False)
    return RagAnswer(answer, relevant, True)


def answer_question(question: str, db_url: str, embedder=None, connect: Callable = _connect, chat_fn=None) -> RagAnswer:
    evidence = search_paragraphs(question, db_url, embedder=embedder, connect=connect)
    return answer_from_evidence(question, evidence, chat_fn=chat_fn)


def get_secret(name: str, secrets_mapping=None, environment=None) -> str | None:
    """Streamlit Secrets를 우선 읽고 환경 변수를 로컬 대체 경로로 사용한다."""
    if secrets_mapping is None:
        try:
            import streamlit as st

            secrets_mapping = st.secrets
        except Exception:
            secrets_mapping = None
    if secrets_mapping is not None:
        try:
            value = secrets_mapping.get(name)
        except Exception:
            value = None
        if value:
            return str(value)
    values = environment if environment is not None else os.environ
    value = values.get(name)
    return str(value) if value else None
