"""V2 화면, 데이터 grounding, 구조화 출력과 오류 처리를 Mock으로 검증합니다."""

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx2
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_upstage import ChatUpstage
from openai import APIStatusError
from streamlit.testing.v1 import AppTest

from planner import (
    DevelopmentStep,
    RequirementAudit,
    ToolRecommendation,
    UnverifiedTechnology,
    V2Analysis,
    load_tool_catalog,
    select_tool_context,
)
from rag import Evidence, RagAnswer

APP_PATH = Path(__file__).with_name("app.py")
DEFAULT_CONDITIONS = {
    "development_purpose": "웹 서비스",
    "experience": "입문",
    "operating_system": "Windows",
    "service_platform": "웹",
    "budget": "미정",
    "target_timeline": "미정",
    "priorities": ["쉬운 학습"],
}


def make_analysis(**overrides):
    candidates = select_tool_context(DEFAULT_CONDITIONS)
    primary = candidates[0]
    alternative = next(tool for tool in candidates if tool["id"] != primary["id"])
    values = {
        "is_project_brief": True,
        "out_of_scope_message": None,
        "requirement_audit": RequirementAudit(
            requirements=[f"사용자는 {i}번 조건을 확인할 수 있어야 합니다." for i in range(1, 7)],
            missing_information=["로그인 방식이 정해지지 않았습니다."],
            ambiguities=["저비용의 기준을 확인해야 합니다."],
            security_risks=["사용자 정보 처리 범위가 초안에 명시되지 않았습니다."],
        ),
        "overview": "아이디어를 작은 기능 단위로 구현하는 서비스입니다.",
        "target_users": "초안에 적힌 주요 사용자입니다.",
        "functional_requirements": ["아이디어 입력", "분석 결과 표시"],
        "nonfunctional_requirements": ["비밀 키를 화면에 노출하지 않음"],
        "tool_recommendations": [
            ToolRecommendation(
                tool_id=primary["id"],
                alternative_ids=[alternative["id"]],
            )
        ],
        "development_flow": [
            DevelopmentStep(
                order=1,
                title="입력 흐름 구현",
                description="초안 입력과 검증을 먼저 만듭니다.",
                technology_ids=[primary["id"]],
                unverified_addition_names=[],
            )
        ],
        "unverified_additions": [],
        "risks": ["입력 검증과 권한 범위를 구현에서 확인합니다."],
        "test_plan": ["빈 입력과 정상 입력을 각각 확인합니다."],
        "mermaid_diagram": """flowchart TD
service["서비스"]
service --> feature
feature["주요 기능"]
feature --> detail
detail["하위 기능"]""",
    }
    values.update(overrides)
    return V2Analysis(**values)


def structured_result(parsed=None, finish_reason="stop", output_tokens=1200, parsing_error=None):
    raw = AIMessage(
        content="",
        response_metadata={"finish_reason": finish_reason},
        usage_metadata={"input_tokens": 100, "output_tokens": output_tokens, "total_tokens": 100 + output_tokens},
    )
    return {"raw": raw, "parsed": parsed, "parsing_error": parsing_error}


class AnalysisAppTests(unittest.TestCase):
    def setUp(self):
        self.env_patch = patch.dict(os.environ, {"UPSTAGE_API_KEY": "mock-test-key"})
        self.env_patch.start()
        self.dotenv_patch = patch("dotenv.load_dotenv", return_value=False)
        self.dotenv_patch.start()
        self.chat_model_patch = patch("solar.ChatUpstage")
        self.mock_chat_model_class = self.chat_model_patch.start()
        self.mock_chat_model = self.mock_chat_model_class.return_value
        self.mock_structured_model = self.mock_chat_model.with_structured_output.return_value
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis())
        self.app = AppTest.from_file(str(APP_PATH)).run()

    def tearDown(self):
        self.chat_model_patch.stop()
        self.dotenv_patch.stop()
        self.env_patch.stop()

    def analyze(self, brief="개발 기능을 정리하는 웹 서비스 기획 초안"):
        self.app.text_area[0].set_value(brief)
        self.app.button[0].click().run()
        return self.app

    def markdown_values(self):
        return [element.value for element in self.app.markdown]

    def info_values(self):
        return [element.value for element in self.app.info]

    def error_values(self):
        return [element.value for element in self.app.error]

    def test_input_fields_are_present_and_empty_brief_skips_model(self):
        labels = {element.label for element in self.app.selectbox}
        self.assertTrue({"개발 목적", "개발 경험", "운영체제", "서비스 플랫폼"} <= labels)
        self.assertTrue(any(element.label == "예산" for element in self.app.text_input))
        self.assertTrue(any(element.label == "목표 기간" for element in self.app.text_input))
        self.assertTrue(any(element.label == "우선순위" for element in self.app.multiselect))
        self.analyze("")
        self.mock_chat_model_class.assert_not_called()
        self.mock_structured_model.invoke.assert_not_called()
        self.assertTrue(any("입력 칸이 비어 있습니다" in value for value in self.info_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_normal_input_sends_conditions_and_catalog_and_renders_v2_sections(self):
        self.analyze()
        self.mock_chat_model_class.assert_called_once_with(
            model="solar-mini-4-5", temperature=0.3, max_tokens=5000
        )
        self.mock_chat_model.with_structured_output.assert_called_once_with(
            V2Analysis, method="json_schema", strict=True, include_raw=True
        )
        self.assertEqual(self.mock_structured_model.invoke.call_count, 1)
        sent_messages = self.mock_structured_model.invoke.call_args.args[0]
        self.assertIsInstance(sent_messages[0], SystemMessage)
        self.assertIsInstance(sent_messages[1], HumanMessage)
        payload = json.loads(sent_messages[1].content)
        self.assertEqual(payload["기획 초안"], "개발 기능을 정리하는 웹 서비스 기획 초안")
        self.assertEqual(payload["사용자 조건"]["development_purpose"], "웹 서비스")
        self.assertEqual(payload["사용자 조건"]["experience"], "입문")
        self.assertTrue(payload["기술 후보 자료"])
        self.assertTrue(all("documentation_sources" in item for item in payload["기술 후보 자료"]))
        text = "\n".join(self.markdown_values())
        for heading in ("개요", "대상 사용자", "기능 요구사항", "비기능 요구사항", "기술 구성", "개발 계획", "비용", "위험 요소", "테스트 계획", "출처"):
            self.assertIn(heading, text)
        self.assertIn("선정 이유", text)
        self.assertIn("대안", text)
        self.assertIn("장점", text)
        self.assertIn("공식 사이트", text)
        self.assertIn("확인일", text)
        self.assertIn("입력 흐름 구현", text)
        recommended = make_analysis().tool_recommendations[0].tool_id
        source_record = next(tool for tool in load_tool_catalog() if tool["id"] == recommended)
        expected_billing = (source_record.get("pricing") or {}).get("billing_model") or "미확인"
        self.assertIn(expected_billing, text)
        self.assertIn(source_record["suitable_purpose"], text)
        self.assertIn(source_record["security_considerations"], text)
        self.assertEqual(len(self.app.exception), 0)

    def test_out_of_scope_input_keeps_guidance_without_project_sections(self):
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(
            is_project_brief=False,
            out_of_scope_message="소프트웨어 서비스 기획 초안을 입력해 주세요.",
            tool_recommendations=[],
            development_flow=[],
            mermaid_diagram=None,
        ))
        self.analyze("저녁 반찬 추천")
        self.assertTrue(any("소프트웨어 서비스 기획 초안" in value for value in self.markdown_values()))
        self.assertFalse(any("기능 요구사항" in value for value in self.markdown_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_unknown_catalog_ids_are_rejected(self):
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(
            tool_recommendations=[ToolRecommendation(tool_id="not-in-catalog", alternative_ids=[])],
            development_flow=[],
        ))
        self.analyze()
        self.assertTrue(any("예상과 다른 응답" in value for value in self.error_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_unverified_addition_is_rendered_without_invented_price_or_source(self):
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(
            unverified_additions=[UnverifiedTechnology(
                name="미수집 기술", category="백엔드", needed_for="파일 처리",
                reason="로컬 자료에 없어 별도 검토가 필요합니다.",
            )],
            development_flow=[DevelopmentStep(
                order=1, title="파일 처리", description="파일을 정리합니다.",
                technology_ids=[], unverified_addition_names=["미수집 기술"],
            )],
        ))
        self.analyze()
        text = "\n".join(self.markdown_values())
        self.assertIn("미검증 추가 제안", text)
        self.assertIn("가격·공식 사이트·출처·호환성을 확인하지 않았습니다", text)
        self.assertIn("미수집 기술", text)
        self.assertNotIn("가격:", text)
        self.assertNotIn("https://미수집", text)

    def test_unverified_addition_cannot_claim_price_or_source(self):
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(
            unverified_additions=[UnverifiedTechnology(
                name="미수집 기술", category="백엔드", needed_for="파일 처리",
                reason="공식 문서 기준 무료로 제공됩니다.",
            )]
        ))
        with patch("app.DIAGNOSTICS_LOGGER.warning") as warning:
            self.analyze()
        self.assertTrue(any("예상과 다른 응답" in value for value in self.error_values()))
        diagnostic = " ".join(str(arg) for call in warning.call_args_list for arg in call.args)
        self.assertIn("unverified_price_or_source_claim", diagnostic)
        self.assertNotIn("공식 문서 기준 무료", diagnostic)
        self.assertEqual(len(self.app.exception), 0)

    def test_step_ids_must_match_recommended_ids_and_log_safe_validation_item(self):
        candidates = select_tool_context(DEFAULT_CONDITIONS)
        unselected = next(tool for tool in candidates if tool["id"] not in {
            make_analysis().tool_recommendations[0].tool_id
        })
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(
            development_flow=[DevelopmentStep(
                order=1, title="불일치", description="검증 규칙 불일치",
                technology_ids=[unselected["id"]], unverified_addition_names=[],
            )]
        ))
        with patch("app.DIAGNOSTICS_LOGGER.warning") as warning:
            self.analyze("민감한 사용자 입력 문자열")
        self.assertTrue(any("예상과 다른 응답" in value for value in self.error_values()))
        diagnostic = " ".join(str(arg) for call in warning.call_args_list for arg in call.args)
        self.assertIn("PlanningValidationError", diagnostic)
        self.assertIn("step_id_not_recommended", diagnostic)
        self.assertIn("finish_reason=%s", diagnostic)
        self.assertNotIn("민감한 사용자 입력 문자열", diagnostic)
        self.assertNotIn("mock-test-key", diagnostic)
        self.assertEqual(len(self.app.exception), 0)

    def test_output_token_limit_is_diagnosed_without_logging_raw_content(self):
        self.mock_structured_model.invoke.return_value = structured_result(
            parsing_error=ValueError("private response raw content"),
            finish_reason="length",
            output_tokens=5000,
        )
        with patch("app.DIAGNOSTICS_LOGGER.warning") as warning:
            self.analyze("private user input")
        diagnostic = " ".join(str(arg) for call in warning.call_args_list for arg in call.args)
        self.assertIn("OutputTruncated", diagnostic)
        self.assertIn("max_tokens", diagnostic)
        self.assertIn("output_tokens=%s", diagnostic)
        self.assertNotIn("private user input", diagnostic)
        self.assertNotIn("private response raw content", diagnostic)
        self.assertNotIn("mock-test-key", diagnostic)
        self.assertTrue(any("예상과 다른 응답" in value for value in self.error_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_requirement_count_outside_six_to_ten_is_rejected(self):
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(
            requirement_audit=RequirementAudit(
                requirements=["요구사항 하나만 있습니다."],
                missing_information=[],
                ambiguities=[],
                security_risks=[],
            )
        ))
        self.analyze()
        self.assertTrue(any("예상과 다른 응답" in value for value in self.error_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_invalid_mermaid_keeps_planning_text(self):
        self.mock_structured_model.invoke.return_value = structured_result(make_analysis(mermaid_diagram="flowchart LR\na --> b"))
        self.analyze()
        text = "\n".join(self.markdown_values())
        self.assertIn("아이디어를 작은 기능 단위로 구현하는 서비스입니다.", text)
        self.assertTrue(any("구조도를 만들지 못했지만" in value for value in self.info_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_pydantic_schema_validation_failure_shows_existing_korean_error(self):
        self.mock_structured_model.invoke.return_value = structured_result(
            parsing_error=ValueError("private user text and response body must not be logged")
        )
        with patch("app.DIAGNOSTICS_LOGGER.warning") as warning:
            self.analyze()
        self.assertTrue(any("예상과 다른 응답" in value for value in self.error_values()))
        diagnostic = " ".join(str(arg) for call in warning.call_args_list for arg in call.args)
        self.assertIn("ValueError", diagnostic)
        self.assertIn("structured_output_parse", diagnostic)
        self.assertNotIn("private user text", diagnostic)
        self.assertNotIn("response body", diagnostic)
        self.assertEqual(len(self.app.exception), 0)

    def test_upstage_auth_error_keeps_korean_status_guidance(self):
        response = httpx2.Response(401, request=httpx2.Request("POST", "https://example.invalid"))
        self.mock_structured_model.invoke.side_effect = APIStatusError("unauthorized", response=response, body=None)
        self.analyze()
        self.assertTrue(any("키가 맞지 않습니다(401)" in value for value in self.error_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_catalog_selection_returns_only_local_unique_entries(self):
        catalog = load_tool_catalog()
        selected = select_tool_context(DEFAULT_CONDITIONS, catalog)
        catalog_ids = {tool["id"] for tool in catalog}
        selected_ids = [tool["id"] for tool in selected]
        self.assertLessEqual(set(selected_ids), catalog_ids)
        self.assertEqual(len(selected_ids), len(set(selected_ids)))
        self.assertLessEqual(len(selected), 16)

    def test_installed_chatupstage_builds_pydantic_json_schema_runnable_without_request(self):
        model = ChatUpstage(model="solar-mini-4-5", api_key="local-test-placeholder")
        runnable = model.with_structured_output(V2Analysis, method="json_schema", strict=True, include_raw=True)
        self.assertEqual(type(runnable).__name__, "RunnableSequence")
        self.assertEqual(len(runnable.steps), 2)

    def test_rag_question_ui_has_separate_controls_and_empty_question_skips_search(self):
        question_input = next(element for element in self.app.text_input if element.label == "질문")
        question_button = next(element for element in self.app.button if element.label == "문서에 질문하기")
        self.assertEqual(question_input.value, "")

        with patch("rag.answer_question") as answer_question:
            question_button.click().run()

        answer_question.assert_not_called()
        self.assertTrue(any("질문을 입력해 주세요" in value for value in self.info_values()))
        self.assertEqual(self.mock_chat_model_class.call_count, 0)
        self.assertEqual(len(self.app.exception), 0)

    def test_rag_question_ui_displays_answer_and_exact_source_paragraph(self):
        item = Evidence(
            document_id="supabase_vectors",
            document_title="Supabase 공식 pgvector와 유사도 검색",
            source_url="https://supabase.com/docs/guides/ai/vector-columns",
            paragraph_number=3,
            content="코사인 거리는 pgvector의 <=> 연산자로 구할 수 있습니다.",
            similarity=0.84,
        )
        question_input = next(element for element in self.app.text_input if element.label == "질문")
        question_input.set_value("Supabase 코사인 거리는 어떻게 검색하나요?")
        self.app.run()
        question_button = next(element for element in self.app.button if element.label == "문서에 질문하기")

        with patch("rag.get_secret", side_effect=lambda name: "mock-secret" if name in {"UPSTAGE_API_KEY", "SUPABASE_DB_URL"} else None), patch(
            "rag.answer_question",
            return_value=RagAnswer("pgvector의 코사인 거리를 기준으로 검색합니다. (문단 3)", (item,), True),
        ) as answer_question:
            question_button.click().run()

        answer_question.assert_called_once_with("Supabase 코사인 거리는 어떻게 검색하나요?", "mock-secret")
        rendered = "\n".join(self.markdown_values())
        self.assertIn("문단 3", rendered)
        self.assertIn(item.content, rendered)
        self.assertIn(item.source_url, rendered)
        self.assertIn("0.840", rendered)
        self.assertEqual(self.mock_chat_model_class.call_count, 0)
        self.assertEqual(len(self.app.exception), 0)


if __name__ == "__main__":
    unittest.main()
