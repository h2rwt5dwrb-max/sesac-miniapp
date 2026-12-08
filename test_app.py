"""Streamlit 화면과 도식 실패 처리를 Solar 모의 응답으로 확인합니다."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).with_name("app.py")


def solar_response(content):
    return {"choices": [{"message": {"content": content}}]}


class AnalysisAppTests(unittest.TestCase):
    def setUp(self):
        self.env_patch = patch.dict(os.environ, {"UPSTAGE_API_KEY": "mock-test-key"})
        self.env_patch.start()
        self.dotenv_patch = patch("dotenv.load_dotenv", return_value=False)
        self.dotenv_patch.start()
        self.solar_patch = patch("solar.chat", return_value=solar_response("모의 응답"))
        self.mock_solar = self.solar_patch.start()
        self.app = AppTest.from_file(str(APP_PATH)).run()

    def tearDown(self):
        self.solar_patch.stop()
        self.dotenv_patch.stop()
        self.env_patch.stop()

    def analyze(self, brief):
        self.app.text_area[0].set_value(brief)
        self.app.button[0].click().run()
        return self.app

    def markdown_values(self):
        return [element.value for element in self.app.markdown]

    def info_values(self):
        return [element.value for element in self.app.info]

    def test_empty_input_does_not_call_solar(self):
        self.analyze("")

        self.mock_solar.assert_not_called()
        self.assertTrue(any("입력 칸이 비어 있습니다" in value for value in self.info_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_normal_input_calls_solar_once_and_shows_both_results(self):
        answer = """## 핵심 기능 1. 아이디어 분석 및 요구사항 정의
요구사항 결과가 표시됩니다.

## 핵심 기능 2. 초기 추천 기획안 및 개발 구조 설계
추천 기획 결과가 표시됩니다.

```mermaid
flowchart TD
  service["서비스"]
  service --> feature
  feature["주요 기능"]
  feature --> detail
  detail["하위 기능"]
```"""
        self.mock_solar.return_value = solar_response(answer)

        self.analyze("개발 기능을 정리하는 서비스 기획 초안")
        values = self.markdown_values()

        self.assertEqual(self.mock_solar.call_count, 1)
        self.assertTrue(any("아이디어 분석 및 요구사항 정의" in value for value in values))
        self.assertTrue(any("초기 추천 기획안 및 개발 구조 설계" in value for value in values))
        self.assertTrue(any("요구사항 결과" in value for value in values))
        self.assertTrue(any("추천 기획 결과" in value for value in values))
        self.assertFalse(any("구조도를 만들지 못했습니다" in value for value in self.info_values()))
        self.assertFalse(any("구조도를 표시하지 못했지만" in value for value in self.info_values()))
        self.assertEqual(len(self.app.exception), 0)

    def test_unrelated_topic_calls_solar_once_and_shows_mock_guidance(self):
        self.mock_solar.return_value = solar_response("서비스 기획 초안을 분석하는 도구입니다.")

        self.analyze("오늘 저녁 비빔밥 양념장 레시피를 알려 주세요.")

        self.assertEqual(self.mock_solar.call_count, 1)
        self.assertTrue(any("서비스 기획 초안을 분석하는 도구" in value for value in self.markdown_values()))
        sent_messages = self.mock_solar.call_args.args[0]
        self.assertIn("소프트웨어나 서비스 기획과 관계없는 입력", sent_messages[0]["content"])
        self.assertEqual(len(self.app.exception), 0)

    def test_cyclic_diagram_is_rejected_and_text_results_remain(self):
        answer = """## 핵심 기능 1. 아이디어 분석 및 요구사항 정의
요구사항은 표시되어야 합니다.

## 핵심 기능 2. 초기 추천 기획안 및 개발 구조 설계
추천안도 표시되어야 합니다.

```mermaid
flowchart TD
  service["서비스"]
  service --> feature
  feature["주요 기능"]
  feature --> detail
  detail["하위 기능"]
  detail --> feature
```"""
        self.mock_solar.return_value = solar_response(answer)

        self.analyze("순환 도식이 포함된 모의 기획 초안")
        values = self.markdown_values()

        self.assertEqual(self.mock_solar.call_count, 1)
        self.assertTrue(any("요구사항은 표시되어야 합니다" in value for value in values))
        self.assertTrue(any("추천안도 표시되어야 합니다" in value for value in values))
        self.assertTrue(any("구조도를 만들지 못했지만" in value for value in self.info_values()))
        self.assertEqual(len(self.app.exception), 0)


if __name__ == "__main__":
    unittest.main()
