# 미니 앱: Streamlit 화면 하나에 Solar 호출을 이은 앱입니다.
# 실행: uv run streamlit run app.py
# "바꿀 자리" 주석 세 곳을 내 주제에 맞게 바꿉니다.
import os
import re
from html import escape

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

### 전체 개발 기능 구조도
- 같은 응답 끝에 Mermaid 코드 블록 하나를 추가해 입력한 아이디어에 맞는 전체 서비스 구조를 표현한다.
- 상자 노드는 서비스, 주요 기능, 하위 기능의 세 단계로 구성하고 연결선으로 부모와 하위 기능의 관계를 나타낸다.
- 아래 형식처럼 `flowchart TD`, `id["상자 이름"]`, `부모 --> 자식`만 사용한다. 노드 이름은 한국어로 쓰고, HTML·링크·클릭 동작·스타일 선언은 넣지 않는다.
```mermaid
flowchart TD
  service["서비스"]
  service --> feature1
  feature1["주요 기능"]
  feature1 --> sub1
  sub1["하위 기능"]
```
- 구조도는 추천 기획안의 전체 기능 목차를 반영하고, 기존 두 핵심 기능의 텍스트 분석 결과는 그대로 제공한다.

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


MERMAID_BLOCK = re.compile(r"```mermaid\s*\n(.*?)```", re.IGNORECASE | re.DOTALL)
MERMAID_HEADER = re.compile(r"^flowchart\s+TD$", re.IGNORECASE)
MERMAID_NODE = re.compile(r'^([A-Za-z][A-Za-z0-9_]*)\["([^\[\]"<>`{}\r\n]{1,80})"\]$')
MERMAID_EDGE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\s+-->\s+([A-Za-z][A-Za-z0-9_]*)$")
ANALYSIS_TITLES = (
    "아이디어 분석 및 요구사항 정의",
    "초기 추천 기획안 및 개발 구조 설계",
)


def extract_feature_diagram(answer):
    # 제한된 Mermaid 문법만 렌더링하고, 그 외 응답은 텍스트 결과만 남깁니다.
    match = MERMAID_BLOCK.search(answer)
    if not match:
        return answer.strip(), None

    text_answer = (answer[:match.start()] + answer[match.end():]).strip()
    diagram = match.group(1).strip()
    lines = [line.strip() for line in diagram.splitlines() if line.strip()]
    if len(diagram) > 6000 or len(lines) < 4 or len(lines) > 140:
        return text_answer, None
    if not MERMAID_HEADER.fullmatch(lines[0]):
        return text_answer, None

    nodes = {}
    edges = []
    for line in lines[1:]:
        node_match = MERMAID_NODE.fullmatch(line)
        if node_match:
            node_id = node_match.group(1)
            if node_id in nodes or len(nodes) >= 60:
                return text_answer, None
            nodes[node_id] = node_match.group(2)
            continue

        edge_match = MERMAID_EDGE.fullmatch(line)
        if edge_match:
            edges.append((edge_match.group(1), edge_match.group(2)))
            if len(edges) > 80:
                return text_answer, None
            continue

        return text_answer, None

    if not nodes or not edges or any(parent not in nodes or child not in nodes for parent, child in edges):
        return text_answer, None

    parents = {node_id: [] for node_id in nodes}
    children = {node_id: [] for node_id in nodes}
    for parent, child in edges:
        if parent == child:
            return text_answer, None
        parents[child].append(parent)
        children[parent].append(child)
    roots = [node_id for node_id, node_parents in parents.items() if not node_parents]
    if len(roots) != 1 or any(len(node_parents) > 1 for node_parents in parents.values()):
        return text_answer, None

    levels = [[roots[0]]]
    visited = {roots[0]}
    while levels[-1]:
        next_level = []
        for parent in levels[-1]:
            for child in children[parent]:
                if child in visited:  # 순환되거나 이미 방문한 노드는 도식을 거부합니다.
                    return text_answer, None
                visited.add(child)
                next_level.append(child)
        if not next_level:
            break
        levels.append(next_level)
    if len(visited) != len(nodes):
        return text_answer, None
    return text_answer, {"nodes": nodes, "edges": edges, "levels": levels}


def build_feature_diagram_html(graph):
    # 고정 배율의 SVG를 그려 부모 영역에 맞춰 글자가 축소되지 않게 합니다.
    nodes = graph["nodes"]
    edges = graph["edges"]
    levels = graph["levels"]
    box_width = 340
    horizontal_gap = 96
    vertical_gap = 104
    margin_x = 64
    margin_y = 48
    font_size = 18
    line_height = 25
    chars_per_line = 16

    def wrap_label(label):
        return [label[index:index + chars_per_line] for index in range(0, len(label), chars_per_line)] or [""]

    wrapped = {node_id: wrap_label(label) for node_id, label in nodes.items()}
    box_heights = {
        node_id: max(112, len(label_lines) * line_height + 48)
        for node_id, label_lines in wrapped.items()
    }
    level_heights = [max(box_heights[node_id] for node_id in level) for level in levels]
    widest_level = max(len(level) * box_width + max(0, len(level) - 1) * horizontal_gap for level in levels)
    svg_width = max(1200, widest_level + margin_x * 2)
    level_tops = []
    next_top = margin_y
    for level_height in level_heights:
        level_tops.append(next_top)
        next_top += level_height + vertical_gap
    svg_height = next_top - vertical_gap + margin_y

    positions = {}
    for level_index, level in enumerate(levels):
        row_width = len(level) * box_width + max(0, len(level) - 1) * horizontal_gap
        start_x = (svg_width - row_width) / 2
        for item_index, node_id in enumerate(level):
            positions[node_id] = {
                "x": start_x + item_index * (box_width + horizontal_gap),
                "y": level_tops[level_index],
                "height": box_heights[node_id],
            }

    edge_svg = []
    for parent, child in edges:
        parent_pos = positions[parent]
        child_pos = positions[child]
        x1 = parent_pos["x"] + box_width / 2
        y1 = parent_pos["y"] + parent_pos["height"]
        x2 = child_pos["x"] + box_width / 2
        y2 = child_pos["y"]
        mid_y = (y1 + y2) / 2
        edge_svg.append(
            f'<path d="M {x1:g} {y1:g} V {mid_y:g} H {x2:g} V {y2:g}" '
            'fill="none" stroke="#2563EB" stroke-width="3" marker-end="url(#arrow)" />'
        )

    node_svg = []
    for node_id, label_lines in wrapped.items():
        pos = positions[node_id]
        x, y, height = pos["x"], pos["y"], pos["height"]
        node_svg.append(
            f'<rect x="{x:g}" y="{y:g}" width="{box_width}" height="{height}" rx="16" '
            'fill="#EAF2FF" stroke="#3478D4" stroke-width="2.5" />'
        )
        first_y = y + height / 2 - (len(label_lines) - 1) * line_height / 2 + font_size * 0.35
        for line_index, label_line in enumerate(label_lines):
            node_svg.append(
                f'<text x="{x + box_width / 2:g}" y="{first_y + line_index * line_height:g}" '
                f'text-anchor="middle" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif" '
                f'font-size="{font_size}px" font-weight="600" fill="#102A56">{escape(label_line)}</text>'
            )

    svg = (
        f'<svg id="featureGraph" xmlns="http://www.w3.org/2000/svg" '
        f'width="{svg_width}" height="{svg_height}" viewBox="0 0 {svg_width} {svg_height}" '
        'role="img" aria-label="전체 개발 기능 구조도">'
        '<defs><marker id="arrow" markerWidth="12" markerHeight="12" refX="10" refY="6" '
        'orient="auto" markerUnits="strokeWidth"><path d="M 0 0 L 12 6 L 0 12 z" fill="#2563EB" /></marker></defs>'
        + "".join(edge_svg)
        + "".join(node_svg)
        + "</svg>"
    )
    iframe_height = 720
    page = f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; padding: 8px; background: #f7faff; color: #102a56; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
.toolbar {{ display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }}
.toolbar button {{ border: 1px solid #9bb8dc; border-radius: 8px; background: #fff; color: #173a68; padding: 7px 12px; font-size: 15px; font-weight: 650; cursor: pointer; }}
.toolbar button:hover {{ background: #eaf2ff; }}
#zoomValue {{ min-width: 52px; text-align: center; font-size: 14px; font-weight: 650; }}
#viewport {{ width: 100%; height: 660px; overflow: auto; border: 1px solid #c9d9ed; border-radius: 12px; background: #fff; }}
#zoomSurface {{ position: relative; width: {svg_width}px; height: {svg_height}px; }}
#canvas {{ position: absolute; top: 0; left: 0; width: {svg_width}px; height: {svg_height}px; transform-origin: top left; }}
svg {{ display: block; max-width: none; }}
</style></head><body>
<div class="toolbar" aria-label="도식 확대/축소">
  <button type="button" id="zoomOut" aria-label="축소">−</button>
  <span id="zoomValue">100%</span>
  <button type="button" id="zoomIn" aria-label="확대">+</button>
  <button type="button" id="zoomReset">원래 크기</button>
</div>
<div id="viewport"><div id="zoomSurface"><div id="canvas">{svg}</div></div></div>
<script>
const canvas = document.getElementById("canvas");
const zoomSurface = document.getElementById("zoomSurface");
const zoomValue = document.getElementById("zoomValue");
const baseWidth = {svg_width};
const baseHeight = {svg_height};
let scale = 1;
function setScale(next) {{
  scale = Math.max(0.9, Math.min(2, next));
  canvas.style.transform = `scale(${{scale}})`;
  zoomSurface.style.width = `${{baseWidth * scale}}px`;
  zoomSurface.style.height = `${{baseHeight * scale}}px`;
  zoomValue.textContent = `${{Math.round(scale * 100)}}%`;
}}
document.getElementById("zoomIn").addEventListener("click", () => setScale(scale + 0.1));
document.getElementById("zoomOut").addEventListener("click", () => setScale(scale - 0.1));
document.getElementById("zoomReset").addEventListener("click", () => setScale(1));
</script></body></html>'''
    return page, iframe_height


def split_analysis_sections(text):
    # 화면에서는 기능명만 제목으로 쓰고 기능 번호 접두어와 중복 구조도 제목은 숨깁니다.
    sections = []
    current_title = None
    current_lines = []

    def save_section():
        content = "\n".join(current_lines).strip()
        if content:
            sections.append((current_title, content))

    for line in text.splitlines():
        if re.fullmatch(r"\s*(?:#{1,6}\s*)?전체 개발 기능 구조도\s*", line):
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            title = re.sub(r"^핵심\s*기능\s*[12]\s*[.．:：-]\s*", "", heading.group(2).strip())
            if title in ANALYSIS_TITLES:
                save_section()
                current_title = title
                current_lines = []
                continue

        cleaned_line = re.sub(r"핵심\s*기능\s*[12]\s*[.．:：-]\s*", "", line)
        current_lines.append(cleaned_line)

    save_section()
    return sections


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
st.set_page_config(page_title="AI 개발 기획 설계 도우미", layout="wide")
st.markdown(
    """
    <style>
    :root { color-scheme: light; }
    [data-testid="stAppViewContainer"] {
        background: linear-gradient(145deg, #f4f8ff 0%, #eef4fc 54%, #f8faff 100%);
        color: #172b4d;
    }
    [data-testid="stHeader"] { background: rgba(244, 248, 255, 0.88); }
    [data-testid="stMainBlockContainer"] { max-width: 1440px; padding-top: 2rem; padding-bottom: 3rem; }
    h1, h2, h3 { color: #102a56; letter-spacing: -0.025em; }
    h1 { margin-bottom: 0.45rem; }
    [data-testid="stMarkdownContainer"] p,
    [data-testid="stMarkdownContainer"] li { color: #243b5a; line-height: 1.72; }
    [data-testid="stVerticalBlockBorderWrapper"] {
        background: rgba(255, 255, 255, 0.94);
        border: 1px solid #d7e3f4;
        border-radius: 18px;
        box-shadow: 0 8px 24px rgba(25, 55, 99, 0.055);
        padding: 1rem 1.2rem;
    }
    [data-testid="stTextArea"] textarea {
        background: #ffffff;
        border: 1px solid #b9cbe3;
        border-radius: 12px;
        color: #172b4d;
        line-height: 1.65;
    }
    [data-testid="stTextArea"] textarea:focus {
        border-color: #3478d4;
        box-shadow: 0 0 0 2px rgba(52, 120, 212, 0.16);
    }
    button[kind="primary"] {
        background: #1d5fbf;
        border: 1px solid #1d5fbf;
        border-radius: 10px;
        min-height: 2.75rem;
        font-weight: 650;
        color: #FFFFFF !important;
    }
    button[kind="primary"]:hover,
    button[kind="primary"]:active,
    button[kind="primary"]:focus,
    button[kind="primary"]:focus-visible {
        color: #FFFFFF !important;
    }
    button[kind="primary"] p { color: #FFFFFF !important; }
    button[kind="primary"]:hover { background: #164f9f; border-color: #164f9f; }
    button[kind="primary"]:active { background: #164f9f; border-color: #164f9f; }
    hr { border-color: #d7e3f4; }
    </style>
    """,
    unsafe_allow_html=True,
)
st.title("AI 개발 기획 설계 도우미")
st.write("아이디어를 분석해 구체적인 요구사항을 정의하고 누락·모호한 조건과 관련 보안·권한 위험을 살펴봅니다. 이어 기존 아이디어를 보완한 초기 추천 기획안과 전체 개발 구조 및 권장 개발 순서를 설계합니다.")
st.caption("AI가 제안한 내용이며 외부 자료로 사실 여부를 검증하지 않았습니다.")
if not os.getenv("UPSTAGE_API_KEY"):
    st.warning("API 키가 없습니다. " + KEY_HELP)

with st.container(border=True):
    st.subheader("기획 초안 입력")
    brief = st.text_area("기획 초안", height=220, placeholder="만들고 싶은 서비스 아이디어와 떠올린 기능을 적어 주세요.")
    analyze_clicked = st.button("요구사항 분석", type="primary")

if analyze_clicked:
    if not brief.strip():
        st.info("입력 칸이 비어 있습니다. 내용을 적은 뒤 다시 누릅니다.")  # 빈 입력은 호출하지 않습니다
    else:
        answer = run_feature(analyze_brief, brief)
        if answer:
            try:
                text_answer, diagram = extract_feature_diagram(answer)
            except Exception:
                text_answer = MERMAID_BLOCK.sub("", answer, count=1).strip()
                diagram = None
            sections = split_analysis_sections(text_answer)
            st.markdown("## 분석 결과")
            if sections:
                for title, content in sections:
                    with st.container(border=True):
                        if title:
                            st.markdown(f"### {title}")
                        st.markdown(content)
            else:
                with st.container(border=True):
                    st.markdown(text_answer)

            with st.container(border=True):
                st.markdown("### 전체 개발 기능 구조도")
                if diagram:
                    try:
                        diagram_html, diagram_height = build_feature_diagram_html(diagram)
                        st.iframe(diagram_html, height=diagram_height)
                    except Exception:
                        st.info("구조도를 표시하지 못했지만 기존 텍스트 분석 결과는 위에 표시했습니다.")
                else:
                    st.info("구조도를 만들지 못했지만 기존 텍스트 분석 결과는 위에 표시했습니다.")
