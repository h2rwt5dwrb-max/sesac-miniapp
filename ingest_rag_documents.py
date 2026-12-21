"""공식 문단 자료를 Upstage 임베딩으로 Supabase에 적재하는 수동 명령."""

import os

from rag import ingest_sources


def main() -> None:
    db_url = os.environ.get("SUPABASE_INGEST_DB_URL")
    if not db_url:
        raise SystemExit("SUPABASE_INGEST_DB_URL 환경 변수가 필요합니다. 값은 출력하지 않습니다.")
    if not os.environ.get("UPSTAGE_API_KEY"):
        raise SystemExit("UPSTAGE_API_KEY 환경 변수가 필요합니다. 값은 출력하지 않습니다.")
    count = ingest_sources(db_url)
    print(f"문단 {count}개를 Supabase에 적재했습니다.")


if __name__ == "__main__":
    main()
