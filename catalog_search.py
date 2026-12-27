"""기획 요청에 따라 로컬 기술 카탈로그를 검색합니다."""

import re
from typing import Literal

from pydantic import Field

from planner import StrictModel, load_tool_catalog


class CatalogSearchDecision(StrictModel):
    tool: Literal["search_technology_catalog", "none"] = Field(description="기술 자료 검색이 필요할 때만 search_technology_catalog, 그렇지 않으면 none")
    query: str = Field(description="검색할 기술 이름 또는 용도의 짧은 핵심 단어. 검색하지 않으면 빈 문자열")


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
