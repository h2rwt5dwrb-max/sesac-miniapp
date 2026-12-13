# 테스트 로그

## 자동화 테스트

- 실행 일시: 2026-12-08
- 실행 명령: `.venv/bin/python -m unittest -v test_app`
- 도구: Python 기본 `unittest`, Streamlit 기본 `AppTest`
- Solar 처리: `solar.chat`을 모의 함수로 대체했습니다. 실제 Solar API 호출은 0회입니다.
- `.env`: `load_dotenv`를 모의 처리해 열거나 읽지 않았습니다.

| 테스트 | 확인 기준 | 결과 |
|---|---|---|
| 빈 입력 | 입력 안내가 나오고 Solar 모의 함수가 호출되지 않음 | 통과 — 호출 0회 |
| 정상 입력 | 두 결과 텍스트가 표시되고 도식 생성·iframe 경로에 예외나 실패 안내가 없음 | 통과 — 모의 호출 1회 |
| 주제 외 입력 | 앱 사용 목적 안내가 표시되고 시스템 프롬프트에 주제 외 입력 지침이 포함됨 | 통과 — 모의 호출 1회 |
| 순환 도식 | 도식은 거부되고 두 텍스트 결과와 실패 안내가 유지되며 실행이 종료됨 | 통과 — 모의 호출 1회 |

결과: 4/4 자동화 테스트 통과. AppTest의 단독 실행 환경에서 `missing ScriptRunContext` 경고가 출력되었지만, 테스트는 예외 없이 종료 코드 0으로 완료했습니다.

## 요구사항 기준 및 남은 수동 확인

자동화 테스트는 UI 실행 흐름, 빈 입력 차단, 한 번 호출 경로(모의), 주제 외 지침, 순환 도식 실패 시 텍스트 유지에 초점을 둡니다. 실제 Solar 응답 품질, 화면의 SVG 시각 결과, 운영 환경의 네트워크 호출 수는 검증하지 않았습니다.

`requirements.md` 테스트 입력 4개를 실제 Solar로 실행한다면 예상 호출은 다음과 같습니다.

- 입력 1 보통 입력: 1회
- 입력 2 보통 입력: 1회
- 입력 3 빈 입력: 0회
- 입력 4 주제 외 입력: 1회
- 전체 실행 시 예상 합계: **3회**

위 실제 API 테스트는 아직 실행하지 않았습니다. 비어 있지 않은 입력 하나를 버튼으로 분석할 때마다 앱은 Solar를 한 번 호출합니다.

## ChatUpstage 전환 검증 (2026-12-14)

- 실행 명령: `uv run --locked python -m unittest -v test_app`
- ChatUpstage 생성과 `invoke()`를 Mock 처리했습니다. 실제 Solar API 호출은 0회입니다.
- `load_dotenv`를 Mock 처리해 `.env`를 열거나 읽지 않았습니다.

| 테스트 | 확인 기준 | 결과 |
|---|---|---|
| 빈 입력 | 입력 안내 후 ChatUpstage 생성·호출이 발생하지 않음 | 통과 |
| 정상 입력 | ChatUpstage 1회 호출, 모델·온도·토큰 설정 전달, 두 결과와 구조도 표시 | 통과 |
| 주제 외 입력 | 역할·배경·할 일·출력 형식 프롬프트가 전달되고 사용 목적 안내 표시 | 통과 |
| 순환 도식 | 구조도 거부 후 기존 텍스트 결과 보존 | 통과 |
| 401 오류 | 기존 한국어 인증 오류 안내 표시 | 통과 |

결과: 5/5 자동화 테스트 통과.

## 미니앱 V2 Mock 검증 (2026-12-14)

- 실행 명령: `.venv/bin/python -m py_compile app.py planner.py solar.py test_app.py` 및 `.venv/bin/python -m unittest -v test_app`
- AppTest에서는 ChatUpstage를 Mock 처리했습니다. 별도 확인은 설치된 ChatUpstage에 가짜 자리표시자 키를 넘겨 Pydantic runnable만 구성하고 invoke하지 않았습니다. 실제 Solar API 호출은 0회입니다.
- `.env` 읽기를 막기 위해 `load_dotenv`를 Mock 처리했습니다. 테스트와 스키마 runnable 생성은 실제 API 키를 사용하지 않았습니다.
- 설치된 ChatUpstage에 Pydantic V2Analysis 스키마와 `json_schema` 모드를 연결하는 runnable을 로컬에서 구성했습니다.

| 테스트 | 확인 기준 | 결과 |
|---|---|---|
| 입력 및 빈 초안 | 입력 일곱 항목이 표시되고 빈 초안에서는 모델 호출을 생략 | 통과 |
| 정상 입력 | 조건·로컬 후보가 전달되고 기획 10개 섹션, 기술 근거·비용·출처·개발 단계 표시 | 통과 |
| 주제 외 입력 | 서비스 기획 안내만 표시 | 통과 |
| 카탈로그 선택 | 추천 후보가 로컬 자료에 한정되고 ID 중복 없음 | 통과 |
| ChatUpstage 지원 | 설치된 ChatUpstage가 Pydantic JSON Schema runnable 구성 | 통과 — invoke 및 네트워크 호출 없음 |
| 출력 검증 | 6개 미만 요구사항과 미등록 기술 ID를 거부 | 통과 |
| 구조화 오류 | Pydantic 응답 오류를 기존 한국어 오류 안내로 변환 | 통과 |
| Mermaid 오류 | 도식은 표시하지 않고 나머지 기획 텍스트 보존 | 통과 |
| 401 오류 | 한국어 인증 오류 안내 표시 | 통과 |

결과: 10/10 자동화 테스트 통과. Streamlit AppTest의 단독 실행 경고는 있었지만 테스트는 종료 코드 0으로 완료했습니다. 실제 Solar 응답 동작과 품질은 API 호출 금지 조건에 따라 검증하지 않았습니다.

## 구조화 응답 검증 및 안전 진단 Mock 검증 (2026-12-14)

- 실행 명령: `.venv/bin/python -m py_compile app.py planner.py solar.py test_app.py` 및 `.venv/bin/python -m unittest -v test_app`
- ChatUpstage 응답은 Mock 처리했습니다. `.env` 로딩도 Mock 처리했고 실제 API 호출은 0회입니다.
- 오류 로그 검증에서는 가짜 사용자 입력, 응답 원문, 테스트 키 문자열이 로그에 포함되지 않는지 확인했습니다.

| 테스트 | 확인 기준 | 결과 |
|---|---|---|
| 기존 기능 회귀 | 입력, 빈 입력, 정상 기획안, 주제 외 입력, Mermaid, 인증 오류와 로컬 후보 선택 | 통과 |
| 구조화 응답 스키마 | ChatUpstage가 Pydantic JSON Schema `include_raw` runnable을 네트워크 없이 구성 | 통과 |
| 기술 ID 일치 | 추천 ID·대안은 후보에 포함되고, 단계 기술 ID는 실제 추천 ID에 한정 | 통과 |
| 미검증 기술 제안 | 카탈로그 밖 기술을 별도 표기하고 확인되지 않은 가격·출처는 표시하지 않음 | 통과 |
| 미검증 주장 거부 | 추가 제안에 가격·공식 출처 주장이 들어오면 고정 검증 항목으로 거부 | 통과 |
| 출력 토큰 진단 | `finish_reason=length`를 `max_tokens` 원인으로 구분하고 토큰 수를 기록 | 통과 |
| 민감정보 없는 진단 | 오류 유형·검증 항목·finish_reason을 기록하며 사용자 입력·응답 원문·키 제외 | 통과 |

결과: 14/14 자동화 테스트 통과. Streamlit AppTest의 단독 실행 경고 외 오류는 없었습니다. 실제 Solar 응답은 API 호출 금지 조건에 따라 검증하지 않았습니다.
