-- 전제: vector 확장이 public 스키마에 이미 설치되어 있습니다.
-- 기존 확장을 이동하거나 삭제하지 않습니다.
-- 이 파일은 사용자가 검토 후 실행할 SQL 초안이며 아직 실행하지 않았습니다.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sesac_miniapp_rag_reader') THEN
        EXECUTE 'CREATE ROLE sesac_miniapp_rag_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS';
    ELSIF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'sesac_miniapp_rag_reader'
          AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolinherit OR rolbypassrls OR NOT rolcanlogin)
    ) OR EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.member
        WHERE r.rolname = 'sesac_miniapp_rag_reader'
    ) OR EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.roleid
        JOIN pg_roles member ON member.oid = m.member
        WHERE r.rolname = 'sesac_miniapp_rag_reader'
          AND member.rolname <> current_user
    ) THEN
        RAISE EXCEPTION 'Existing sesac_miniapp_rag_reader role has unexpected privileges; inspect it before setup';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sesac_miniapp_rag_ingest') THEN
        EXECUTE 'CREATE ROLE sesac_miniapp_rag_ingest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS';
    ELSIF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'sesac_miniapp_rag_ingest'
          AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolinherit OR rolbypassrls OR NOT rolcanlogin)
    ) OR EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.member
        WHERE r.rolname = 'sesac_miniapp_rag_ingest'
    ) OR EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.roleid
        JOIN pg_roles member ON member.oid = m.member
        WHERE r.rolname = 'sesac_miniapp_rag_ingest'
          AND member.rolname <> current_user
    ) THEN
        RAISE EXCEPTION 'Existing sesac_miniapp_rag_ingest role has unexpected privileges; inspect it before setup';
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS public.rag_paragraphs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    collection_id text NOT NULL,
    document_id text NOT NULL,
    document_title text NOT NULL,
    source_url text NOT NULL,
    paragraph_number integer NOT NULL CHECK (paragraph_number > 0),
    content text NOT NULL,
    embedding public.vector(1024) NOT NULL,
    UNIQUE (collection_id, document_id, paragraph_number)
);

CREATE INDEX IF NOT EXISTS rag_paragraphs_embedding_hnsw
    ON public.rag_paragraphs
    USING hnsw (embedding public.vector_cosine_ops);

CREATE INDEX IF NOT EXISTS rag_paragraphs_collection_idx
    ON public.rag_paragraphs (collection_id, document_id);

-- Streamlit 런타임은 SELECT만, 로컬 적재 역할은 SELECT/INSERT/UPDATE만 허용합니다.
-- 두 LOGIN 역할의 비밀번호는 SQL에 넣지 말고 별도로 설정합니다.
ALTER TABLE public.rag_paragraphs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rag_paragraphs FORCE ROW LEVEL SECURITY;

GRANT USAGE ON SCHEMA public TO sesac_miniapp_rag_reader, sesac_miniapp_rag_ingest;
GRANT USAGE ON TYPE public.vector TO sesac_miniapp_rag_reader, sesac_miniapp_rag_ingest;
REVOKE ALL PRIVILEGES ON public.rag_paragraphs FROM PUBLIC, anon, authenticated;

-- 이 역할이 기존 수업용 테이블에 직접 권한을 갖지 않도록 제한합니다.
DO $$
BEGIN
    IF to_regclass('public.chunks') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL PRIVILEGES ON TABLE public.chunks FROM sesac_miniapp_rag_reader, sesac_miniapp_rag_ingest';
    END IF;
    IF to_regclass('public.drug_docs') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL PRIVILEGES ON TABLE public.drug_docs FROM sesac_miniapp_rag_reader, sesac_miniapp_rag_ingest';
    END IF;
    IF to_regclass('public.movie_documents') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL PRIVILEGES ON TABLE public.movie_documents FROM sesac_miniapp_rag_reader, sesac_miniapp_rag_ingest';
    END IF;
END $$;

GRANT SELECT ON public.rag_paragraphs TO sesac_miniapp_rag_reader;
GRANT SELECT, INSERT, UPDATE ON public.rag_paragraphs TO sesac_miniapp_rag_ingest;

DROP POLICY IF EXISTS sesac_miniapp_rag_reader_select ON public.rag_paragraphs;
CREATE POLICY sesac_miniapp_rag_reader_select
    ON public.rag_paragraphs FOR SELECT TO sesac_miniapp_rag_reader
    USING (collection_id = 'sesac_miniapp_planner_v3');

DROP POLICY IF EXISTS sesac_miniapp_rag_ingest_select ON public.rag_paragraphs;
CREATE POLICY sesac_miniapp_rag_ingest_select
    ON public.rag_paragraphs FOR SELECT TO sesac_miniapp_rag_ingest
    USING (collection_id = 'sesac_miniapp_planner_v3');

DROP POLICY IF EXISTS sesac_miniapp_rag_ingest_insert ON public.rag_paragraphs;
CREATE POLICY sesac_miniapp_rag_ingest_insert
    ON public.rag_paragraphs FOR INSERT TO sesac_miniapp_rag_ingest
    WITH CHECK (collection_id = 'sesac_miniapp_planner_v3');

DROP POLICY IF EXISTS sesac_miniapp_rag_ingest_update ON public.rag_paragraphs;
CREATE POLICY sesac_miniapp_rag_ingest_update
    ON public.rag_paragraphs FOR UPDATE TO sesac_miniapp_rag_ingest
    USING (collection_id = 'sesac_miniapp_planner_v3')
    WITH CHECK (collection_id = 'sesac_miniapp_planner_v3');
