# LangChain ChatUpstage를 통해 Solar 대화를 호출합니다.
from dataclasses import dataclass

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_upstage import ChatUpstage


@dataclass
class StructuredChatResult:
    """구조화 응답과 민감 내용을 제외한 진단 메타데이터."""

    parsed: object
    finish_reason: str | None
    output_tokens: int | None
    parsing_error: Exception | None


def _response_metadata(raw):
    metadata = getattr(raw, "response_metadata", {}) or {}
    finish_reason = metadata.get("finish_reason")
    usage = getattr(raw, "usage_metadata", {}) or {}
    output_tokens = usage.get("output_tokens")
    if not isinstance(output_tokens, int):
        output_tokens = None
    return finish_reason, output_tokens


def _to_langchain_messages(messages):
    message_types = {
        "system": SystemMessage,
        "user": HumanMessage,
        "assistant": AIMessage,
    }
    converted = []
    for message in messages:
        role = message.get("role")
        message_type = message_types.get(role)
        if message_type is None:
            raise ValueError(f"지원하지 않는 메시지 역할입니다: {role}")
        converted.append(message_type(content=message["content"]))
    return converted


def chat(messages, model="solar-mini-4", output_schema=None, **settings):
    """LangChain ChatUpstage로 Solar를 호출하고 선택한 Pydantic 스키마로 검증합니다."""
    model_client = ChatUpstage(model=model, **settings)
    if output_schema is not None:
        model_client = model_client.with_structured_output(
            output_schema,
            method="json_schema",
            strict=True,
            include_raw=True,
        )
        result = model_client.invoke(_to_langchain_messages(messages))
        raw = result.get("raw")
        finish_reason, output_tokens = _response_metadata(raw)
        return StructuredChatResult(
            parsed=result.get("parsed"),
            finish_reason=finish_reason,
            output_tokens=output_tokens,
            parsing_error=result.get("parsing_error"),
        )
    return model_client.invoke(_to_langchain_messages(messages))
