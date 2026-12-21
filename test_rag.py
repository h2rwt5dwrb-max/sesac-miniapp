"""외부 API와 Supabase 접속 없이 실행하는 RAG 단위 검증."""

import unittest
from unittest.mock import MagicMock
from pathlib import Path

from langchain_core.messages import AIMessage

from rag import (
    COLLECTION_ID,
    MIN_SIMILARITY,
    NOT_FOUND_ANSWER,
    Evidence,
    answer_from_evidence,
    get_secret,
    ingest_sources,
    load_source_paragraphs,
    search_paragraphs,
)


class FakeEmbeddings:
    def __init__(self, query=None):
        self.query = query or [0.001] * 1024
        self.document_inputs = None

    def embed_documents(self, texts):
        self.document_inputs = texts
        return [[0.001] * 1024 for _ in texts]

    def embed_query(self, text):
        self.query_text = text
        return self.query


def evidence(score=0.82):
    return Evidence(
        document_id="flutter_architecture",
        document_title="Flutter 공식 아키텍처 개요",
        source_url="https://docs.flutter.dev/app-architecture",
        paragraph_number=2,
        content="Repository가 데이터 계층의 단일 진실 공급원 역할을 합니다.",
        similarity=score,
    )


class RagTests(unittest.TestCase):
    def test_sources_are_split_into_sequential_numbered_paragraphs(self):
        paragraphs = load_source_paragraphs()
        self.assertGreater(len(paragraphs), 3)
        self.assertEqual({item.collection_id for item in paragraphs}, {COLLECTION_ID})
        self.assertEqual(
            {item.document_id for item in paragraphs},
            {"flutter_architecture", "firebase_security", "supabase_vectors"},
        )
        for document_id in {item.document_id for item in paragraphs}:
            numbers = [item.paragraph_number for item in paragraphs if item.document_id == document_id]
            self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
            self.assertTrue(all(item.content for item in paragraphs if item.document_id == document_id))

    def test_ingestion_prepares_paragraph_upserts_without_real_api_or_database(self):
        embeddings = FakeEmbeddings()
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor

        count = ingest_sources("postgresql://offline-mock", embedder=embeddings, connect=MagicMock(return_value=connection))

        self.assertEqual(count, len(load_source_paragraphs()))
        self.assertEqual(len(embeddings.document_inputs), count)
        self.assertEqual(cursor.execute.call_count, count)
        first_call = cursor.execute.call_args_list[0]
        self.assertIn("ON CONFLICT", first_call.args[0])
        self.assertEqual(first_call.args[1][0], COLLECTION_ID)
        self.assertEqual(first_call.args[1][4], 1)

    def test_search_uses_pgvector_distance_and_filters_collection_and_threshold(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            ("flutter_architecture", "Flutter 공식 아키텍처 개요", "https://docs.flutter.dev/app-architecture", 2, "Repository 안내", 0.81)
        ]
        connection.cursor.return_value.__enter__.return_value = cursor
        embedder = FakeEmbeddings()

        found = search_paragraphs("Repository가 맡는 역할은 무엇인가요?", "postgresql://offline-mock", embedder=embedder, connect=MagicMock(return_value=connection))

        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].paragraph_number, 2)
        self.assertEqual(found[0].similarity, 0.81)
        self.assertEqual(embedder.query_text, "Repository가 맡는 역할은 무엇인가요?")
        sql, params = cursor.execute.call_args.args
        self.assertIn("OPERATOR(public.<=>)", sql)
        self.assertIn("collection_id = %s", sql)
        self.assertEqual(params[1], COLLECTION_ID)
        self.assertEqual(params[3], MIN_SIMILARITY)

    def test_setup_sql_uses_existing_public_vector_and_limits_table_access(self):
        sql = (Path(__file__).parent / "supabase" / "rag_setup.sql").read_text(encoding="utf-8")
        self.assertIn("embedding public.vector(1024)", sql)
        self.assertIn("public.vector_cosine_ops", sql)
        self.assertNotIn("extensions.vector", sql)
        self.assertNotIn("DROP EXTENSION", sql.upper())
        self.assertIn("ENABLE ROW LEVEL SECURITY", sql)
        self.assertIn("FORCE ROW LEVEL SECURITY", sql)
        self.assertIn("REVOKE ALL PRIVILEGES ON public.rag_paragraphs FROM PUBLIC, anon, authenticated", sql)
        for table_name in ("chunks", "drug_docs", "movie_documents"):
            self.assertIn(f"REVOKE ALL PRIVILEGES ON TABLE public.{table_name} FROM", sql)
        self.assertIn("sesac_miniapp_rag_reader_select", sql)
        self.assertIn("sesac_miniapp_rag_ingest_insert", sql)
        self.assertIn("sesac_miniapp_rag_ingest_update", sql)
        self.assertIn("NOBYPASSRLS", sql)
        self.assertIn("member.rolname <> current_user", sql)
        self.assertIn("FORCE ROW LEVEL SECURITY", sql)
        self.assertIn("GRANT SELECT ON public.rag_paragraphs TO sesac_miniapp_rag_reader", sql)
        self.assertIn("GRANT SELECT, INSERT, UPDATE ON public.rag_paragraphs TO sesac_miniapp_rag_ingest", sql)
        self.assertNotIn("GRANT DELETE", sql)
        self.assertNotIn("CREATE FUNCTION", sql.upper())

    def test_ingest_cli_uses_a_separate_connection_variable(self):
        script = (Path(__file__).parent / "ingest_rag_documents.py").read_text(encoding="utf-8")
        self.assertIn('os.environ.get("SUPABASE_INGEST_DB_URL")', script)
        self.assertNotIn('os.environ.get("SUPABASE_DB_URL")', script)

    def test_insufficient_evidence_skips_solar_call_and_shows_not_found(self):
        chat_fn = MagicMock()

        result = answer_from_evidence("근거 없는 질문", [evidence(MIN_SIMILARITY - 0.01)], chat_fn=chat_fn)

        self.assertFalse(result.found)
        self.assertEqual(result.answer, NOT_FOUND_ANSWER)
        self.assertEqual(result.evidence, ())
        chat_fn.assert_not_called()

    def test_supported_answer_passes_exact_evidence_to_solar_and_returns_citation(self):
        chat_fn = MagicMock(return_value=AIMessage(content="Repository는 데이터 계층의 단일 진실 공급원입니다. (문단 2)"))

        result = answer_from_evidence("Repository의 역할은 무엇인가요?", [evidence()], chat_fn=chat_fn)

        self.assertTrue(result.found)
        self.assertIn("문단 2", result.answer)
        self.assertEqual(result.evidence[0].content, evidence().content)
        sent = chat_fn.call_args.args[0][1]["content"]
        self.assertIn(evidence().content, sent)
        self.assertIn("문단 2", sent)

    def test_three_assignment_questions_cover_two_supported_and_one_missing(self):
        chat_fn = MagicMock(return_value=AIMessage(content="공식 문서 근거를 확인했습니다. (문단 2)"))
        scenarios = [
            ("Flutter Repository는 무슨 역할인가요?", [evidence()], True),
            ("Flutter 데이터 계층을 나누는 이유는 무엇인가요?", [evidence(0.77)], True),
            ("이 문서에 적힌 Flutter 개발자 연봉은 얼마인가요?", [], False),
        ]

        results = [answer_from_evidence(question, items, chat_fn=chat_fn) for question, items, _ in scenarios]

        self.assertEqual([result.found for result in results], [True, True, False])
        self.assertEqual(chat_fn.call_count, 2)
        self.assertEqual(results[2].answer, NOT_FOUND_ANSWER)
        self.assertTrue(all(result.evidence for result in results[:2]))
        self.assertFalse(results[2].evidence)

    def test_streamlit_secret_takes_priority_and_environment_is_fallback(self):
        self.assertEqual(
            get_secret("SUPABASE_DB_URL", {"SUPABASE_DB_URL": "secret-value"}, {"SUPABASE_DB_URL": "env-value"}),
            "secret-value",
        )
        self.assertEqual(get_secret("SUPABASE_DB_URL", {}, {"SUPABASE_DB_URL": "env-value"}), "env-value")
        self.assertIsNone(get_secret("SUPABASE_DB_URL", {}, {}))


if __name__ == "__main__":
    unittest.main()
