from context_reasoning.capture_adapter import (
    CaptureConfig,
    MockVisionAdapter,
    OptInCaptureAdapter,
)
from context_reasoning.context_builder import ContextBuilder
from context_reasoning.llm_adapter import LLMAdapter
from context_reasoning.schemas import ReasoningRequest
from context_reasoning.session import ConsentRevokedError


def main():
    print("\n=== WEEK 4 PRIVACY AND REASONING DEMO ===")

    capture = OptInCaptureAdapter(
        MockVisionAdapter("Synthetic screen shows a Submit button"),
        CaptureConfig(enabled=True, sample_interval_seconds=1.0),
    )

    # Normal path: explicit consent and grounded reasoning
    print("\n[1] NORMAL CONSENT AND REASONING")
    capture.opt_in()

    context = capture.process_frame(
        frame_data=b"synthetic-week4-frame",
        frame_id="week4-frame-001",
        timestamp=0.0,
    )

    if context is None:
        raise RuntimeError("Synthetic frame was not processed.")

    bounded = ContextBuilder().build(
        context,
        question="What button is shown?",
        session=capture.session,
    )

    request = ReasoningRequest(
        request_id="week4-demo-001",
        question="What button is shown?",
        context=bounded,
    )

    result = LLMAdapter().complete(request, session=capture.session)
    print("Answer:", result.answer)
    print("Grounded IDs:", result.grounded_item_ids)

    # Failure path: revoke consent and reject further reasoning
    print("\n[2] CONSENT REVOCATION FAILURE TEST")
    capture.opt_out()

    try:
        capture.session.require_consent()
        print("ERROR: Revoked consent was accepted.")
    except ConsentRevokedError:
        print("PASS: Reasoning blocked because consent was revoked.")

    print("\nWEEK 4 DEMO COMPLETED")


if __name__ == "__main__":
    main()