import logging
import uuid

from app.contracts.tracer import LogTracer

TENANT = uuid.uuid4()
CONVERSATION = uuid.uuid4()


async def test_log_tracer_emits_span_log_line(caplog) -> None:
    caplog.set_level(logging.INFO, logger="supportdesk.trace")
    tracer = LogTracer()
    async with tracer.trace(TENANT, CONVERSATION, "turn") as trace:
        assert trace.url is None
        async with trace.span("guard", input={"text": "hi"}) as span:
            span.set_output({"verdict": "allow"})

    joined = "\n".join(caplog.messages)
    assert '"span": "guard"' in joined
    assert '"status": "done"' in joined


async def test_log_tracer_masks_pii_before_logging(caplog) -> None:
    caplog.set_level(logging.INFO, logger="supportdesk.trace")
    tracer = LogTracer(mask=lambda text: text.replace("secret@example.com", "[REDACTED_EMAIL]"))
    async with (
        tracer.trace(TENANT, CONVERSATION, "turn") as trace,
        trace.span("guard", input={"text": "secret@example.com"}),
    ):
        pass

    joined = "\n".join(caplog.messages)
    assert "secret@example.com" not in joined
    assert "[REDACTED_EMAIL]" in joined


async def test_log_tracer_marks_failed_span_on_exception(caplog) -> None:
    caplog.set_level(logging.INFO, logger="supportdesk.trace")
    tracer = LogTracer()
    try:
        async with tracer.trace(TENANT, CONVERSATION, "turn") as trace, trace.span("tool"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass

    joined = "\n".join(caplog.messages)
    assert '"status": "failed"' in joined
    assert "boom" in joined
