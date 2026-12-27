"""Local tool catalog selection and validated V2 planning output."""

import json
import re
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CatalogSearchDecision(StrictModel):
    tool: Literal["search_technology_catalog", "none"] = Field(description="기술 자료 검색이 필요할 때만 search_technology_catalog, 그렇지 않으면 none")
    query: str = Field(description="검색할 기술 이름 또는 용도의 짧은 핵심 단어. 검색하지 않으면 빈 문자열")


class RequirementAudit(StrictModel):
    requirements: list[str] = Field(description="예 또는 아니요로 확인할 수 있는 구체 요구사항 6~10개")
    missing_information: list[str] = Field(description="기획 초안에 빠져 있는 정보")
    ambiguities: list[str] = Field(description="의미를 확인해야 하는 모호한 조건")
    security_risks: list[str] = Field(description="초안에 근거가 있는 보안·권한 위험")


class ToolRecommendation(StrictModel):
    tool_id: str = Field(description="기술 후보 자료에 포함된 기술 id")
    alternative_ids: list[str] = Field(description="기술 후보 자료에 포함된 다른 기술 id만 기재")


class UnverifiedTechnology(StrictModel):
    name: str = Field(description="로컬 기술 카탈로그에 없는 추가 기술 이름")
    category: str = Field(description="추가 기술의 일반 분류")
    needed_for: str = Field(description="이 기획에서 필요한 용도")
    reason: str = Field(description="카탈로그에 없는 기술을 추가로 검토할 이유. 가격·출처·호환성 주장은 쓰지 않음")


class DevelopmentStep(StrictModel):
    order: int = Field(description="1부터 시작하는 개발 순서")
    title: str = Field(description="단계 이름")
    description: str = Field(description="이 단계에서 구현하고 확인할 일")
    technology_ids: list[str] = Field(description="tool_recommendations에 선정된 기술 id만 기재")
    unverified_addition_names: list[str] = Field(description="unverified_additions에 정의된 정확한 이름만 기재")


class V2Analysis(StrictModel):
    is_project_brief: bool = Field(description="소프트웨어 서비스 기획 입력인지 여부")
    out_of_scope_message: str | None = Field(description="기획 주제와 무관할 때 짧은 안내, 해당 없으면 null")
    requirement_audit: RequirementAudit
    overview: str = Field(description="기획 개요")
    target_users: str = Field(description="대상 사용자")
    functional_requirements: list[str] = Field(description="핵심 기능 요구사항")
    nonfunctional_requirements: list[str] = Field(description="성능·접근성·보안 등 비기능 요구사항")
    tool_recommendations: list[ToolRecommendation] = Field(description="자료 후보 중 선정한 도구와 이유·대안")
    unverified_additions: list[UnverifiedTechnology] = Field(description="data/tools.json에 없는 필요 기술. 가격·공식 사이트·출처 속성은 포함하지 않음")
    development_flow: list[DevelopmentStep] = Field(description="선행 관계를 반영한 단계별 개발 플로우")
    risks: list[str] = Field(description="초안과 선택한 도구에 근거한 위험 요소")
    test_plan: list[str] = Field(description="기능·오류·보안 검증 계획")
    mermaid_diagram: str | None = Field(description="기존 기능 구조도 형식의 Mermaid flowchart TD, 생성이 어려우면 null")


CATALOG_PATH = Path(__file__).with_name("data") / "tools.json"


class PlanningValidationError(ValueError):
    """A catalog or plan validation failure with a safe, fixed diagnostic item."""

    def __init__(self, item):
        self.item = item
        super().__init__(item)


def load_tool_catalog():
    """Read the checked-in catalog only; this function has no network access."""
    with CATALOG_PATH.open(encoding="utf-8") as catalog_file:
        return json.load(catalog_file)["tools"]


def search_technology_catalog(query, catalog=None, limit=5):
    """검색어가 이름, 분류 또는 용도에 포함된 로컬 기술만 반환합니다."""
    terms = re.findall(r"[가-힣A-Za-z0-9+#.]+", query.casefold())[:8]
    if not terms:
        return []
    tools = catalog if catalog is not None else load_tool_catalog()
    matches = []
    for tool in tools:
        fields = [str(tool.get(key) or "").casefold() for key in ("id", "name", "category", "suitable_purpose")]
        score = sum(3 if any(term in field for field in fields[:3]) else 1 if term in fields[3] else 0 for term in terms)
        if score:
            matches.append((score, tool))
    matches.sort(key=lambda item: (-item[0], item[1]["name"]))
    return [tool for _, tool in matches[:limit]]


def select_tool_context(conditions, catalog=None, limit=16):
    """Rank local catalog entries against purpose, platform, budget, and priorities."""
    tools = catalog if catalog is not None else load_tool_catalog()
    purpose = conditions.get("development_purpose", "")
    platform = conditions.get("service_platform", "")
    purpose_weights = {
        "웹 서비스": {"언어": 3, "프론트엔드": 3, "백엔드": 2, "DB": 2, "백엔드 서비스": 2, "배포 서비스": 2, "개발 환경": 1},
        "모바일 앱": {"언어": 3, "백엔드": 1, "DB": 1, "백엔드 서비스": 2, "배포 서비스": 1, "개발 환경": 1},
        "내부 업무 도구": {"언어": 2, "프론트엔드": 2, "백엔드": 2, "DB": 1, "백엔드 서비스": 1, "배포 서비스": 1, "개발 환경": 1},
        "자동화·CLI": {"언어": 3, "백엔드": 1, "개발 환경": 2, "배포 서비스": 0},
        "데이터·AI 서비스": {"언어": 3, "백엔드": 2, "DB": 2, "백엔드 서비스": 2, "개발 환경": 2, "배포 서비스": 1},
    }
    weights = purpose_weights.get(purpose, {"언어": 2, "프론트엔드": 1, "백엔드": 1, "DB": 1, "백엔드 서비스": 1, "개발 환경": 1, "배포 서비스": 1})
    if "AI 코딩 도구" in conditions.get("priorities", []):
        weights["AI 코딩 도구"] = 2
    elif conditions.get("experience") in {"입문", "초급"}:
        weights["AI 코딩 도구"] = 1

    platform_terms = {
        "웹": ("웹", "브라우저", "web"),
        "iOS": ("ios", "iphone", "ipad"),
        "Android": ("android",),
        "데스크톱": ("데스크톱", "desktop", "windows", "macos", "linux"),
        "서버/API": ("서버", "server", "api", "http"),
    }.get(platform, (platform.lower(),) if platform and platform != "미지정" else ())
    budget_text = conditions.get("budget", "").lower()
    budget_limited = any(term in budget_text for term in ("무료", "0원", "저비용", "무과금"))
    short_timeline = bool(conditions.get("target_timeline")) and any(
        term in conditions["target_timeline"].lower() for term in ("주", "일", "빠르게", "단기간")
    ) and conditions["target_timeline"] != "미정"

    scored = []
    for tool in tools:
        category = tool.get("category")
        score = weights.get(category, 0)
        if score <= 0:
            continue
        text = " ".join(str(tool.get(key, "")) for key in ("suitable_purpose", "supported_environment", "prerequisites", "advantages", "tradeoffs", "security_considerations"))
        pricing = tool.get("pricing") or {}
        billing = pricing.get("billing_model")
        if conditions.get("operating_system") and conditions["operating_system"].lower() in text.lower():
            score += 2
        if platform_terms and any(term in (text + " " + tool.get("name", "")).lower() for term in platform_terms):
            score += 1
        if budget_limited and billing:
            if any(token in billing.lower() for token in ("무료", "$0", "사용료 없이", "퍼블릭 도메인")):
                score += 2
        if conditions.get("experience") in {"입문", "초급"} and any(token in text for token in ("기초", "기본", "입문", "간결", "단순")):
            score += 1
        if short_timeline and any(token in text for token in ("빠르게", "간단", "자동")):
            score += 1
        priorities = conditions.get("priorities", [])
        if ("비용 절감" in priorities or budget_limited) and billing:
            score += 1
        if "보안" in priorities and tool.get("security_considerations"):
            score += 1
        if "쉬운 학습" in priorities and any(token in text for token in ("기초", "기본", "입문", "간결", "단순")):
            score += 1
        if "빠른 개발" in priorities and any(token in text for token in ("빠르게", "자동", "간결")):
            score += 1
        if "확장성" in priorities and any(token in text.lower() for token in ("확장", "scale", "동시", "분산")):
            score += 1
        scored.append((score, tool))

    scored.sort(key=lambda item: (-item[0], item[1].get("name", "")))
    selected = []
    included = set()
    for category in weights:
        match = next((tool for _, tool in scored if tool.get("category") == category), None)
        if match and match["id"] not in included and len(selected) < limit:
            selected.append(match)
            included.add(match["id"])
    for _, tool in scored:
        if tool["id"] not in included and len(selected) < limit:
            selected.append(tool)
            included.add(tool["id"])
    return selected


def _normalized_name(value):
    return "".join(character.casefold() for character in value if character.isalnum())


def _unverified_text_has_source_or_price_claim(addition):
    text = " ".join((addition.name, addition.category, addition.needed_for, addition.reason)).casefold()
    markers = (
        "http", "www.", "출처", "공식", "가격", "과금", "무료", "달러", "usd", "krw",
        "price", "pricing", "cost", "free", "official", "source", "citation", "$", "₩",
    )
    has_amount = re.search(r"\d[\d,]*(?:\.\d+)?\s*(?:원|달러|usd|krw)", text)
    return bool(has_amount) or any(marker in text for marker in markers)


def _safe_unverified_name(value):
    return _normalized_name(value)


def validate_catalog_references(analysis, selected_tools, catalog=None):
    allowed_ids = {tool["id"] for tool in selected_tools}
    if not analysis.is_project_brief:
        return
    full_catalog = catalog if catalog is not None else load_tool_catalog()
    known_names = {
        _normalized_name(value)
        for tool in full_catalog
        for value in (tool.get("id", ""), tool.get("name", ""))
    }
    count = len(analysis.requirement_audit.requirements)
    if not 6 <= count <= 10:
        raise PlanningValidationError("requirement_count")
    recommendation_ids = [recommendation.tool_id for recommendation in analysis.tool_recommendations]
    if len(recommendation_ids) != len(set(recommendation_ids)):
        raise PlanningValidationError("duplicate_recommendation_id")
    for recommendation in analysis.tool_recommendations:
        referenced = {recommendation.tool_id, *recommendation.alternative_ids}
        if not referenced <= allowed_ids:
            raise PlanningValidationError("unknown_recommendation_id")
        if len(recommendation.alternative_ids) != len(set(recommendation.alternative_ids)):
            raise PlanningValidationError("duplicate_alternative_id")
        if recommendation.tool_id in recommendation.alternative_ids:
            raise PlanningValidationError("self_alternative_id")

    addition_names = [_normalized_name(addition.name) for addition in analysis.unverified_additions]
    if len(addition_names) != len(set(addition_names)):
        raise PlanningValidationError("duplicate_unverified_name")
    if any(name in known_names for name in addition_names):
        raise PlanningValidationError("unverified_name_matches_catalog")
    if any(_unverified_text_has_source_or_price_claim(addition) for addition in analysis.unverified_additions):
        raise PlanningValidationError("unverified_price_or_source_claim")

    orders = [step.order for step in analysis.development_flow]
    if orders and sorted(orders) != list(range(1, len(orders) + 1)):
        raise PlanningValidationError("development_order")
    recommended_ids = {recommendation.tool_id for recommendation in analysis.tool_recommendations}
    known_additions = set(addition_names)
    for step in analysis.development_flow:
        if not set(step.technology_ids) <= allowed_ids:
            raise PlanningValidationError("unknown_step_id")
        if not set(step.technology_ids) <= recommended_ids:
            raise PlanningValidationError("step_id_not_recommended")
        step_additions = [_safe_unverified_name(name) for name in step.unverified_addition_names]
        if len(step_additions) != len(set(step_additions)):
            raise PlanningValidationError("duplicate_unverified_step_name")
        if not set(step_additions) <= known_additions:
            raise PlanningValidationError("unknown_unverified_step_name")


def _bullets(values, empty="미확인"):
    if not values:
        return f"- {empty}"
    return "\n".join(f"- {value}" for value in values)


def _tool_details(tool):
    pros = tool.get("advantages")
    cons = tool.get("tradeoffs")
    pricing = tool.get("pricing") or {}
    billing = pricing.get("billing_model") or "미확인"
    result = [
        f"**적합한 목적·환경:** {tool.get('suitable_purpose') or '미확인'} / {tool.get('supported_environment') or '미확인'}",
        f"**선수 지식:** {tool.get('prerequisites') or '미확인'}",
        f"**장점:** {'; '.join(pros) if pros else '미확인'}",
        f"**단점·고려사항:** {'; '.join(cons) if cons else '미확인'}",
        f"**보안 주의사항:** {tool.get('security_considerations') or '미확인'}",
        f"**비용·과금:** {billing}" + (f" ({pricing['details']})" if pricing.get("details") else ""),
        f"**공식 사이트:** <{tool.get('official_site')}>" if tool.get("official_site") else "**공식 사이트:** 미확인",
    ]
    return "\n".join(result)


def _selection_reason(tool, conditions):
    criteria = [
        f"목적 {conditions.get('development_purpose') or '미지정'}",
        f"경험 {conditions.get('experience') or '미지정'}",
        f"운영체제 {conditions.get('operating_system') or '미지정'}",
        f"플랫폼 {conditions.get('service_platform') or '미지정'}",
        f"예산 {conditions.get('budget') or '미지정'}",
        f"목표 기간 {conditions.get('target_timeline') or '미지정'}",
    ]
    priorities = conditions.get("priorities") or []
    if priorities:
        criteria.append("우선순위 " + ", ".join(priorities))
    return (
        f"입력 조건({'; '.join(criteria)})을 바탕으로 로컬 후보에서 검토했습니다. "
        f"자료에 기재된 목적은 {tool.get('suitable_purpose') or '미확인'}, "
        f"지원 환경은 {tool.get('supported_environment') or '미확인'}입니다."
    )


def render_analysis_markdown(analysis, selected_tools, conditions):
    if not analysis.is_project_brief:
        return analysis.out_of_scope_message or "소프트웨어 서비스 기획 초안을 입력해 주세요."

    by_id = {tool["id"]: tool for tool in selected_tools}
    audit = analysis.requirement_audit
    parts = [
        "## 핵심 기능 1. 아이디어 분석 및 요구사항 정의",
        "### 구체적인 요구사항\n" + _bullets(audit.requirements),
        "### 누락 사항과 모호한 조건\n#### 누락 사항\n" + _bullets(audit.missing_information) + "\n\n#### 확인이 필요한 모호한 조건\n" + _bullets(audit.ambiguities),
        "### 보안 및 권한 관련 위험\n" + _bullets(audit.security_risks, "초안에서 확인된 위험 없음"),
        "## 핵심 기능 2. 초기 추천 기획안 및 개발 구조 설계",
        "### 개요\n" + analysis.overview,
        "### 대상 사용자\n" + analysis.target_users,
        "### 기능 요구사항\n" + _bullets(analysis.functional_requirements),
        "### 비기능 요구사항\n" + _bullets(analysis.nonfunctional_requirements),
    ]

    recommendation_blocks = []
    for choice in analysis.tool_recommendations:
        tool = by_id[choice.tool_id]
        alternatives = [by_id[item_id] for item_id in choice.alternative_ids]
        alt_text = "; ".join(
            f"{item['name']} — 과금: {(item.get('pricing') or {}).get('billing_model') or '미확인'}; 공식 사이트: {item.get('official_site') or '미확인'}"
            for item in alternatives
        ) if alternatives else "자료에서 확인된 대안 없음"
        recommendation_blocks.append(
            f"#### {tool['name']} ({tool['category']})\n**선정 이유:** {_selection_reason(tool, conditions)}\n**대안:** {alt_text}\n\n{_tool_details(tool)}"
        )
    tech_text = "\n\n".join(recommendation_blocks) if recommendation_blocks else "조건에 맞는 자료가 없어 기술 추천을 보류했습니다."
    if analysis.unverified_additions:
        unverified_blocks = [
            f"#### {addition.name} ({addition.category})\n**필요 용도:** {addition.needed_for}\n**추가 검토 이유:** {addition.reason}"
            for addition in analysis.unverified_additions
        ]
        tech_text += (
            "\n\n### 미검증 추가 제안\n"
            "아래 항목은 로컬 카탈로그에 없어 가격·공식 사이트·출처·호환성을 확인하지 않았습니다.\n\n"
            + "\n\n".join(unverified_blocks)
        )
    parts.append("### 기술 구성\n" + tech_text)

    step_blocks = []
    for step in sorted(analysis.development_flow, key=lambda item: item.order):
        names = ", ".join(by_id[item_id]["name"] for item_id in step.technology_ids) or "기술 자료 미지정"
        unverified_names = ", ".join(step.unverified_addition_names)
        addition_label = f"; 미검증 추가 제안: {unverified_names}" if unverified_names else ""
        step_blocks.append(f"{step.order}. **{step.title}** — {step.description} (검증된 추천 기술: {names}{addition_label})")
    parts.append("### 개발 계획\n" + _bullets(step_blocks))

    budget = conditions.get("budget") or "미지정"
    cost_lines = [f"입력한 예산 조건: {budget}", "전체 예상액: 도구별 사용량·지역·사양이 정해지지 않아 합산하지 않았습니다."]
    priced_tools = []
    for choice in analysis.tool_recommendations:
        for tool_id in [choice.tool_id, *choice.alternative_ids]:
            tool = by_id[tool_id]
            if tool["id"] not in {entry[0] for entry in priced_tools}:
                priced_tools.append((tool["id"], tool))
    for _, tool in priced_tools:
        pricing = tool.get("pricing") or {}
        details = f" ({pricing['details']})" if pricing.get("details") else ""
        cost_lines.append(f"- {tool['name']}: {pricing.get('billing_model') or '미확인'}{details}")
    parts.append("### 비용\n" + "\n".join(cost_lines))
    parts.append("### 위험 요소\n" + _bullets(analysis.risks))
    parts.append("### 테스트 계획\n" + _bullets(analysis.test_plan))

    source_ids = []
    for choice in analysis.tool_recommendations:
        for tool_id in [choice.tool_id, *choice.alternative_ids]:
            if tool_id not in source_ids:
                source_ids.append(tool_id)
    source_lines = []
    for tool_id in source_ids:
        tool = by_id[tool_id]
        for url in tool.get("documentation_sources", []):
            source_lines.append(f"- [{tool['name']} 공식 자료]({url}) (확인일: {tool.get('checked_at') or '미확인'})")
        price_source = (tool.get("pricing") or {}).get("official_source")
        if price_source and price_source not in tool.get("documentation_sources", []):
            source_lines.append(f"- [{tool['name']} 공식 과금·라이선스 자료]({price_source}) (확인일: {tool.get('checked_at') or '미확인'})")
    parts.append("### 출처\n" + _bullets(source_lines))

    diagram = analysis.mermaid_diagram or ""
    parts.append("### 전체 개발 기능 구조도\n```mermaid\n" + diagram + "\n```")
    return "\n\n".join(parts)
