# 미니 앱: Streamlit 화면 하나에 Solar 호출을 이은 앱입니다.
# 실행: uv run streamlit run app.py
# "바꿀 자리" 주석 세 곳을 내 주제에 맞게 바꿉니다.
import json
import logging
import os
import re
from html import escape

import streamlit as st
from dotenv import load_dotenv
from openai import APIError, APIStatusError
from pydantic import ValidationError

from solar import StructuredChatResult, chat
from catalog_search import CatalogSearchDecision, search_technology_catalog
from planner import (
    PlanningValidationError,
    V2Analysis,
    load_tool_catalog,
    render_analysis_markdown,
    select_tool_context,
    validate_catalog_references,
)
from rag import answer_question, get_secret

# 바꿀 자리: SYSTEM_PROMPT 와 생성 파라미터
SYSTEM_PROMPT = """## 역할
너는 입문자와 1인 개발자를 돕는 소프트웨어 기획 설계 도우미다.

## 배경
사용자는 아이디어와 개발 목적, 경험, 운영체제, 플랫폼, 예산, 목표 기간, 우선순위를 제공한다. 기술 후보는 함께 전달되는 로컬 JSON 자료뿐이다.

## 할 일
1. 기획 입력에 근거해 예/아니요로 확인 가능한 요구사항 6~10개, 누락 정보, 모호한 조건, 근거가 있는 보안·권한 위험을 작성한다.
2. 기획안 개요, 대상 사용자, 기능 요구사항, 비기능 요구사항, 기술 구성, 개발 계획, 비용, 위험 요소, 테스트 계획, 출처에 필요한 정보를 구조화한다.
3. tool_recommendations의 기술 id와 대안 id는 반드시 전달된 기술 후보 자료의 id만 사용한다. development_flow의 technology_ids는 그중 실제 추천한 기본 기술 id만 사용한다. 적합한 후보가 없으면 억지로 추천하지 않는다.
4. 전체 로컬 카탈로그에도 없는 필요 기술은 unverified_additions에만 이름·분류·필요 용도·추가 검토 이유를 적는다. 단계에 넣을 때는 unverified_addition_names에 해당 이름을 그대로 적는다. 미검증 추가 제안에는 가격, 과금, URL, 출처, 호환성 주장을 절대 넣지 않는다. 앱은 미검증 상태와 가격·공식 사이트·출처·호환성을 확인하지 않았다는 안내를 표시한다.
5. 가격, 과금, 장단점, 공식 사이트와 문서 주소는 전달된 후보 자료의 값만 사용한다. 앱이 자료에서 직접 붙인다. 통화 변환이나 전체 비용 합산을 하지 않는다. 자료를 조사한 것처럼 말하지 않는다.
6. 구조도는 전체 개발 기능을 서비스-주요 기능-하위 기능으로 나타내는 Mermaid flowchart TD를 만든다. 첫 줄은 flowchart TD이고, 각 노드는 반드시 별도 줄에 A["서비스"]처럼 큰따옴표로 정의한다. 연결은 별도 줄에 A --> B처럼 ID만 쓴다. 한 줄에 노드 정의와 연결을 함께 쓰지 않고, 각 노드는 한 번만 정의한다.
7. 실제 기술 목록 검색 결과가 있으면 해당 자료를 기획에 활용한다. 검색 결과가 비어 있으면 없다고 표시하고 검색 결과를 지어내지 않는다.

## 출력 형식
반드시 전달된 Pydantic 구조화 출력 스키마를 따른다. 내용과 설명은 한국어로 쓴다. 프로젝트 기획과 무관한 입력은 is_project_brief=false로 표시하고 짧은 안내만 작성한다.

## 작성 원칙
초안에 없는 사용자, 숫자, 정책, 호환성, 비용, 보안 사실을 만들지 않는다. 부족한 정보는 누락 또는 모호한 조건으로 둔다. 구조도에 문제가 있어도 나머지 기획 결과를 유지한다. 보안 위험은 초안에 근거가 있을 때만 제시한다."""
MODEL = "solar-mini-4-5"
TEMPERATURE = 0.3  # 낮을수록 같은 입력에 비슷한 답이 나옵니다
MAX_TOKENS = 5000  # 구조화된 V2 기획안과 단계별 자료를 담을 답 길이 상한
DIAGNOSTICS_LOGGER = logging.getLogger("miniapp.analysis")


class AnalysisFailure(ValueError):
    """분석 실패를 민감한 입력이나 원문 없이 표시하기 위한 예외."""

    def __init__(self, error_type, validation_item, finish_reason=None, output_tokens=None):
        self.error_type = error_type
        self.validation_item = validation_item
        self.finish_reason = finish_reason
        self.output_tokens = output_tokens
        super().__init__(validation_item)


def _safe_validation_item(error):
    if isinstance(error, PlanningValidationError):
        return error.item
    if isinstance(error, ValidationError):
        allowed = {
            "is_project_brief", "out_of_scope_message", "requirement_audit", "requirements",
            "missing_information", "ambiguities", "security_risks", "overview", "target_users",
            "functional_requirements", "nonfunctional_requirements", "tool_recommendations",
            "tool_id", "alternative_ids", "unverified_additions", "name", "category",
            "needed_for", "reason", "development_flow", "order", "title", "description",
            "technology_ids", "unverified_addition_names", "risks", "test_plan", "mermaid_diagram",
        }
        for issue in error.errors(include_input=False):
            path = [part for part in issue.get("loc", ()) if isinstance(part, str)]
            safe_path = [part for part in path if part in allowed]
            if safe_path:
                return ".".join(safe_path)
        return "structured_output_schema"
    return "structured_output_parse"


def _safe_finish_reason(value):
    allowed = {"stop", "length", "tool_calls", "function_call", "content_filter"}
    return value if isinstance(value, str) and value in allowed else "unavailable"

KEY_HELP = ".env 파일에 UPSTAGE_API_KEY=키 한 줄을 적고 저장합니다. 배포한 앱은 Streamlit Secrets 에 같은 이름으로 넣습니다."


# 바꿀 자리: 통합 분석 기능 함수. 검색 여부를 판단하고 기술 자료와 기획안을 만듭니다
def analyze_brief(text, conditions):
    decision_result = chat(
        [
            {"role": "system", "content": "너는 기획 요청의 기술 자료 검색 필요성을 판단한다. 사용자가 특정 기술, 기술 선택, 구현 방법 또는 개발 도구 관련 자료를 필요로 할 때만 search_technology_catalog를 선택한다. 일반 기획 정리나 주제 밖 요청에는 none을 선택한다. 검색어는 기술 이름 또는 로컬 목록에서 찾을 핵심 단어 1~3개로 쓰고, 검색하지 않으면 빈 문자열을 쓴다."},
            {"role": "user", "content": json.dumps({"기획 초안": text, "사용자 조건": conditions}, ensure_ascii=False)},
        ],
        model=MODEL, temperature=TEMPERATURE, max_tokens=500, output_schema=CatalogSearchDecision,
    )
    if not isinstance(decision_result, StructuredChatResult) or decision_result.finish_reason == "length" or decision_result.parsing_error is not None or not isinstance(decision_result.parsed, CatalogSearchDecision):
        raise AnalysisFailure("InvalidToolDecision", "tool_decision", getattr(decision_result, "finish_reason", None), getattr(decision_result, "output_tokens", None))
    decision = decision_result.parsed
    tool_call = None
    if decision.tool == "search_technology_catalog":
        query = decision.query.strip()[:100]
        if not query:
            raise AnalysisFailure("InvalidToolDecision", "tool_query")
        found = search_technology_catalog(query)
        tool_call = {"name": "search_technology_catalog", "query": query, "results": found}
    selected_tools = select_tool_context(conditions)
    if tool_call:
        selected_tools = (tool_call["results"] + [tool for tool in selected_tools if tool["id"] not in {item["id"] for item in tool_call["results"]}])[:16]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": json.dumps(
                {"기획 초안": text, "사용자 조건": conditions, "기술 후보 자료": selected_tools, "전체 카탈로그 기술 이름": [tool["name"] for tool in load_tool_catalog()], "실제 기술 목록 검색 결과": tool_call},
                ensure_ascii=False,
            ),
        },
    ]
    result = chat(
        messages,
        model=MODEL,
        temperature=TEMPERATURE,
        max_tokens=MAX_TOKENS,
        output_schema=V2Analysis,
    )
    response_metadata = result if isinstance(result, StructuredChatResult) else None
    if response_metadata is not None:
        if response_metadata.finish_reason == "length":
            raise AnalysisFailure("OutputTruncated", "max_tokens", response_metadata.finish_reason, response_metadata.output_tokens)
        if response_metadata.parsing_error is not None:
            raise AnalysisFailure(type(response_metadata.parsing_error).__name__, _safe_validation_item(response_metadata.parsing_error), response_metadata.finish_reason, response_metadata.output_tokens)
        result = response_metadata.parsed
    if not isinstance(result, V2Analysis):
        raise AnalysisFailure("UnexpectedResponseType", "parsed_response_type", getattr(response_metadata, "finish_reason", None), getattr(response_metadata, "output_tokens", None))
    try:
        validate_catalog_references(result, selected_tools)
    except PlanningValidationError as error:
        raise AnalysisFailure(type(error).__name__, error.item, getattr(response_metadata, "finish_reason", None), getattr(response_metadata, "output_tokens", None)) from None
    return render_analysis_markdown(result, selected_tools, conditions), tool_call

MERMAID_BLOCK = re.compile(r"```mermaid\s*\n(.*?)```", re.IGNORECASE | re.DOTALL)
MERMAID_HEADER = re.compile(r"^flowchart\s+TD$", re.IGNORECASE)
MERMAID_NODE = re.compile(r'^([A-Za-z][A-Za-z0-9_]*)\["([^\[\]"<>`{}\r\n]{1,80})"\]$')
MERMAID_EDGE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\s+-->\s+([A-Za-z][A-Za-z0-9_]*)$")
MERMAID_INLINE_EDGE = re.compile(r'^([A-Za-z][A-Za-z0-9_]*)(?:\[(?:"([^\[\]"<>`{}\r\n]{1,80})"|([^\[\]"<>`{}\r\n]{1,80}))\])?\s*-->\s*([A-Za-z][A-Za-z0-9_]*)(?:\[(?:"([^\[\]"<>`{}\r\n]{1,80})"|([^\[\]"<>`{}\r\n]{1,80}))\])?$')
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

        inline_match = MERMAID_INLINE_EDGE.fullmatch(line)
        if inline_match:
            parent, parent_quoted, parent_plain, child, child_quoted, child_plain = inline_match.groups()
            for node_id, label in ((parent, parent_quoted or parent_plain), (child, child_quoted or child_plain)):
                if label is not None:
                    if (node_id in nodes and nodes[node_id] != label) or (node_id not in nodes and len(nodes) >= 60):
                        return text_answer, None
                    nodes[node_id] = label
            edges.append((parent, child))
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
    if isinstance(error, APIStatusError):
        code = error.status_code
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
    if not get_secret("UPSTAGE_API_KEY"):
        st.warning("API 키가 없어 호출하지 않았습니다. " + KEY_HELP)
        return None
    try:
        with st.spinner("Solar 가 답을 쓰고 있습니다"):
            return feature(*inputs)
    except AnalysisFailure as error:
        DIAGNOSTICS_LOGGER.warning(
            "analysis_failed error_type=%s validation_item=%s finish_reason=%s max_tokens=%d output_tokens=%s",
            error.error_type,
            error.validation_item,
            _safe_finish_reason(error.finish_reason),
            MAX_TOKENS,
            error.output_tokens if isinstance(error.output_tokens, int) else "unavailable",
        )
        st.error("Solar 가 예상과 다른 응답을 돌려줬습니다. 잠시 뒤 다시 누릅니다.")
    except (KeyError, IndexError, ValueError) as error:  # 답이 예상과 다른 모양일 때
        DIAGNOSTICS_LOGGER.warning(
            "analysis_failed error_type=%s validation_item=%s finish_reason=%s max_tokens=%d output_tokens=%s",
            type(error).__name__, "application_validation", "unavailable", MAX_TOKENS, "unavailable",
        )
        st.error("Solar 가 예상과 다른 응답을 돌려줬습니다. 잠시 뒤 다시 누릅니다.")
    except APIError as error:
        status = error.status_code if isinstance(error, APIStatusError) else "unavailable"
        DIAGNOSTICS_LOGGER.warning(
            "analysis_failed error_type=%s validation_item=%s finish_reason=%s max_tokens=%d output_tokens=%s",
            type(error).__name__, f"api_status_{status}", "unavailable", MAX_TOKENS, "unavailable",
        )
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
st.caption("기획 내용은 AI가 만든 초기 제안입니다. 기술 정보와 출처는 저장된 공식 자료와 확인 날짜를 함께 표시합니다.")
if not get_secret("UPSTAGE_API_KEY"):
    st.warning("API 키가 없습니다. " + KEY_HELP)

with st.container(border=True):
    st.subheader("기획 초안 입력")
    brief = st.text_area("기획 초안", height=220, placeholder="만들고 싶은 서비스 아이디어와 떠올린 기능을 적어 주세요.")
    st.selectbox("개발 목적", ["웹 서비스", "모바일 앱", "내부 업무 도구", "자동화·CLI", "데이터·AI 서비스", "기타"], key="development_purpose")
    st.selectbox("개발 경험", ["입문", "초급", "중급", "고급", "미지정"], key="experience")
    st.selectbox("운영체제", ["Windows", "macOS", "Linux", "기타", "미지정"], key="operating_system")
    st.selectbox("서비스 플랫폼", ["웹", "iOS", "Android", "데스크톱", "서버/API", "기타", "미지정"], key="service_platform")
    st.text_input("예산", value="미정", placeholder="예: 무료 중심, 월 3만 원 이내", key="budget")
    st.text_input("목표 기간", value="미정", placeholder="예: 2주, 한 달", key="target_timeline")
    st.multiselect("우선순위", ["빠른 개발", "비용 절감", "쉬운 학습", "보안", "확장성", "AI 코딩 도구"], default=["쉬운 학습"], key="priorities")
    analyze_clicked = st.button("요구사항 분석", type="primary")

if analyze_clicked:
    if not brief.strip():
        st.info("입력 칸이 비어 있습니다. 내용을 적은 뒤 다시 누릅니다.")  # 빈 입력은 호출하지 않습니다
    else:
        conditions = {
            "development_purpose": st.session_state.development_purpose,
            "experience": st.session_state.experience,
            "operating_system": st.session_state.operating_system,
            "service_platform": st.session_state.service_platform,
            "budget": st.session_state.budget.strip() or "미지정",
            "target_timeline": st.session_state.target_timeline.strip() or "미지정",
            "priorities": st.session_state.priorities,
        }
        analysis_result = run_feature(analyze_brief, brief, conditions)
        if analysis_result:
            answer, tool_call = analysis_result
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

            if tool_call:
                with st.container(border=True):
                    st.markdown("### 호출한 도구와 결과")
                    st.write("도구: 기술 목록 검색 (search_technology_catalog)")
                    st.write("검색어:", tool_call["query"])
                    if tool_call["results"]:
                        st.json(tool_call["results"])
                    else:
                        st.info("일치하는 기술을 찾지 못했습니다.")

with st.container(border=True):
    st.subheader("공식 문서에 질문")
    st.caption("Flutter·Firebase·Supabase 공식 자료의 문단을 검색합니다. 답과 함께 검색된 원문을 표시합니다.")
    rag_question = st.text_input("질문", key="rag_question", placeholder="예: Supabase에서 벡터 유사도는 어떻게 검색하나요?")
    rag_clicked = st.button("문서에 질문하기", key="rag_ask", type="primary")

if rag_clicked:
    if not rag_question.strip():
        st.info("질문을 입력해 주세요.")
    elif not get_secret("UPSTAGE_API_KEY"):
        st.warning("Upstage 키가 없어 질문을 처리하지 않았습니다. " + KEY_HELP)
    else:
        db_url = get_secret("SUPABASE_DB_URL")
        if not db_url:
            st.warning("Supabase 연결 정보가 없습니다. Streamlit Secrets에 SUPABASE_DB_URL을 설정해 주세요.")
        else:
            try:
                with st.spinner("공식 문서 문단을 검색하고 있습니다"):
                    rag_result = answer_question(rag_question, db_url)
            except Exception as error:
                DIAGNOSTICS_LOGGER.warning("rag_question_failed error_type=%s", type(error).__name__)
                st.error("문서 검색을 완료하지 못했습니다. Supabase 설정과 연결 상태를 확인해 주세요.")
            else:
                st.markdown("### 답변")
                if rag_result.found:
                    st.markdown(rag_result.answer)
                    st.markdown("### 근거 원문")
                    for item in rag_result.evidence:
                        with st.container(border=True):
                            st.markdown(
                                f"**문단 {item.paragraph_number} · {item.document_title} · "
                                f"유사도 {item.similarity:.3f}**\n\n"
                                f"{item.content}\n\n[공식 문서]({item.source_url})"
                            )
                else:
                    st.info(rag_result.answer)
