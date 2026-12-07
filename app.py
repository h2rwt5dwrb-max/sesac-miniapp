# 미니 앱: Streamlit 화면 하나에 Solar 호출을 이은 앱입니다.
# 실행: uv run streamlit run app.py
# "바꿀 자리" 주석 세 곳을 내 주제에 맞게 바꿉니다.
import os

import requests
import streamlit as st
from dotenv import load_dotenv

from solar import chat

# 바꿀 자리: SYSTEM_PROMPT 와 생성 파라미터
SYSTEM_PROMPT = """너는 개발 경험과 기획 지식이 부족한 바이브 코딩 입문자와 1인 개발자를 돕는 AI 개발 기획 설계 도우미다.
사용자가 입력한 서비스 기획 초안을 바탕으로 아래 두 영역을 간결한 일반 텍스트와 Markdown 제목으로 한국어로 작성한다.
소프트웨어나 서비스 기획과 관계없는 입력이면 다른 주제의 답을 하지 말고, 이 앱이 서비스 기획과 개발 범위를 설계하는 도구라고 짧게 안내한다.

## 핵심 기능 1. 아이디어 분석 및 요구사항 정의
### 구체적인 요구사항
- 기획 초안에 근거한 요구사항을 6~10개 작성한다.
- 각 요구사항은 서로 독립된 완전한 한 문장으로 작성하고, 번호를 1부터 빠짐없이 순서대로 붙인다.
- 각 문장은 관찰하거나 확인할 수 있는 조건 하나만 담아 예 또는 아니요로 판정할 수 있게 명확히 쓴다. 여러 조건을 한 문장에 묶거나 모호한 표현을 쓰지 않는다.
### 누락 사항과 모호한 조건
- 개발 범위나 사용 흐름에서 확인이 필요한 누락과 모호함을 짚는다.
### 보안 및 권한 관련 위험
- 입력과 관련된 위험만 설명한다. 해당 위험을 뒷받침할 내용이 없으면 억지로 만들지 말고 확인되지 않았다고 쓴다.

## 핵심 기능 2. 초기 추천 기획안 및 개발 구조 설계
### 추천 기획안
- 기존 기획의 확인된 문제를 보완한 일관된 기획안 하나만 제시한다. 여러 규모나 대안을 비교하지 않는다.
### 전체 개발 기능 목차
- 필요한 개발 기능 전체를 빠짐없이 번호가 있는 목차로 적는다.
- 각 목차 항목에는 기능을 쉽게 알아볼 수 있는 짧은 이름을 붙인다.
### 권장 개발 순서
- 목차의 번호와 기능명을 함께 적어 개발 순서를 설명한다.
- 각 기능을 그 순서에 만드는 이유를 초보자도 이해할 수 있는 쉬운 말로 덧붙인다.
- 목차 번호만 나열하지 말고, 먼저 필요한 기능이 무엇을 준비해 주는지 설명한다.

초안에 없는 사용자, 수치, 정책이나 사실을 만들어내지 않는다. 확인이 필요한 정보는 질문으로 구분한다. 외부 자료를 조사하거나 검증했다고 주장하지 않는다. 규모별 기획안 비교, 목차별 심화 분석, 외부 데이터 연동, RAG는 이 V1 범위에 포함하지 않는다.
작성 원칙:
- 불필요한 설명과 중복 표현을 최소화한다.
- 핵심 내용을 중심으로 간결하고 명확하게 작성한다.
- 모든 필수 항목이 누락되지 않도록 답변 분량을 적절히 배분한다.
- 간결성을 유지하되 초보자의 이해에 필요한 설명은 생략하지 않는다.
결과는 짧고 명확한 한국어로 작성한다."""
MODEL = "solar-mini-4-5"
TEMPERATURE = 0.3  # 낮을수록 같은 입력에 비슷한 답이 나옵니다
MAX_TOKENS = 1500  # 답 길이의 상한(토큰 수)

KEY_HELP = ".env 파일에 UPSTAGE_API_KEY=키 한 줄을 적고 저장합니다. 배포한 앱은 Streamlit Secrets 에 같은 이름으로 넣습니다."


# 바꿀 자리: 통합 분석 기능 함수. 한 번의 호출로 기획 분석과 추천안을 만듭니다
def analyze_brief(text):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text},
    ]
    result = chat(messages, model=MODEL, temperature=TEMPERATURE, max_tokens=MAX_TOKENS)
    return result["choices"][0]["message"]["content"]


def error_text(error):
    # 호출 실패를 상태 코드별 한글 안내로 바꿉니다
    if isinstance(error, requests.HTTPError):
        code = error.response.status_code
        if code == 401:
            return "키가 맞지 않습니다(401). .env 의 UPSTAGE_API_KEY 를 확인합니다. 배포한 앱은 Streamlit Secrets 를 확인합니다."
        if code == 403:
            return "이 키로는 호출할 수 없습니다(403). Upstage Console 에서 크레딧을 확인합니다."
        if code == 429:
            return "요청이 많아 잠시 막혔습니다(429). 잠시 뒤 다시 누릅니다."
        return f"Solar 가 답하지 못했습니다(상태 코드 {code}). 잠시 뒤 다시 누릅니다."
    return "Solar 에 연결하지 못했습니다. 인터넷 연결을 확인하고 다시 누릅니다."


def run_feature(feature, *inputs):
    # 키를 확인하고 기능 함수를 호출합니다. 실패하면 한글 안내를 보이고 None 을 돌려줍니다
    # inputs 에는 기능 함수에 넘길 입력이 차례로 들어갑니다(예: run_feature(analyze_brief, brief))
    if not os.getenv("UPSTAGE_API_KEY"):
        st.warning("API 키가 없어 호출하지 않았습니다. " + KEY_HELP)
        return None
    try:
        with st.spinner("Solar 가 답을 쓰고 있습니다"):
            return feature(*inputs)
    except (KeyError, IndexError, ValueError):  # 답이 예상과 다른 모양일 때
        st.error("Solar 가 예상과 다른 응답을 돌려줬습니다. 잠시 뒤 다시 누릅니다.")
    except requests.RequestException as error:
        st.error(error_text(error))
    return None


load_dotenv(".env", override=True)  # 화면을 다시 그릴 때마다 .env 를 다시 읽습니다

# 바꿀 자리: 화면 글(탭 제목, 제목, 설명, 입력 칸 이름, 버튼 글자, 안내 문장)
st.set_page_config(page_title="AI 개발 기획 설계 도우미")
st.title("AI 개발 기획 설계 도우미")
st.write("아이디어를 분석해 구체적인 요구사항을 정의하고 누락·모호한 조건과 관련 보안·권한 위험을 살펴봅니다. 이어 기존 아이디어를 보완한 초기 추천 기획안과 전체 개발 구조 및 권장 개발 순서를 설계합니다.")
st.caption("AI가 제안한 내용이며 외부 자료로 사실 여부를 검증하지 않았습니다.")
if not os.getenv("UPSTAGE_API_KEY"):
    st.warning("API 키가 없습니다. " + KEY_HELP)

brief = st.text_area("기획 초안", height=220)
if st.button("요구사항 분석", type="primary"):
    if not brief.strip():
        st.info("입력 칸이 비어 있습니다. 내용을 적은 뒤 다시 누릅니다.")  # 빈 입력은 호출하지 않습니다
    else:
        answer = run_feature(analyze_brief, brief)
        if answer:
            st.markdown(answer)
