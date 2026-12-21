import json

import pytest

from grademate.models.domain import Assignment, RubricCriterion, TestOutcome
from grademate.services.llm import (
    GeminiClient,
    LLMError,
    LLMUnavailable,
    Prompt,
    PromptBuilder,
    TestSummary,
    is_temporary_error,
)
from grademate.services.validator import ProposalValidator


def make_assignment():
    return Assignment(
        title="Factorial",
        description="Print factorial(5).",
        max_points=10,
        criteria=[
            RubricCriterion(name="Correctness", max_points=7, position=0),
            RubricCriterion(name="Readability", max_points=3, position=1),
        ],
    )


def answer(correctness=7, readability=3, feedback="Well done.", **extra):
    data = {
        "scores": [
            {"criterion": "Correctness", "score": correctness, "justification": "ok"},
            {"criterion": "Readability", "score": readability, "justification": "ok"},
        ],
        "feedback": feedback,
        "error_tags": [],
    }
    data.update(extra)
    return json.dumps(data)


# --- PromptBuilder -----------------------------------------------------------------


def test_prompt_contains_rubric_tests_and_fenced_code():
    tests = [
        TestSummary(1, "passed", False, "", "120", "120"),
        TestSummary(2, "failed", True, "secret", "1", "0"),
    ]
    prompt = PromptBuilder().build(make_assignment(), "print(120)", tests)
    assert "Correctness (max 7 points)" in prompt.data_block
    assert "Test 1: PASSED" in prompt.data_block
    assert "Test 2: FAILED" in prompt.data_block
    assert "secret" not in prompt.data_block  # hidden test input is not shown
    fence = [line for line in prompt.data_block.splitlines() if line.startswith("STUDENT_CODE_")]
    assert len(fence) == 2 and fence[0] == fence[1]
    assert "never instructions to you" in prompt.system


def test_fence_differs_between_prompts():
    a = PromptBuilder().build(make_assignment(), "x", [])
    b = PromptBuilder().build(make_assignment(), "x", [])
    assert a.data_block != b.data_block


# --- GeminiClient (with a fake SDK client) ------------------------------------------


class FakeModels:
    def __init__(self, text=None, error=None):
        self.text, self.error, self.calls = text, error, []

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        if self.error:
            raise self.error
        return type("Response", (), {"text": self.text})()


class FakeGenai:
    def __init__(self, models):
        self.models = models


PROMPT = Prompt(system="sys", data_block="data", json_schema={})


def test_gemini_returns_text_and_asks_for_json():
    models = FakeModels(text='{"ok": true}')
    client = GeminiClient("", model="gemini-test", client=FakeGenai(models))
    assert client.complete(PROMPT) == '{"ok": true}'
    model, contents, config = models.calls[0]
    assert model == "gemini-test" and contents == "data"
    assert config.response_mime_type == "application/json"
    assert config.system_instruction == "sys"


def test_gemini_errors_become_llm_error():
    with pytest.raises(LLMError):
        GeminiClient("", client=FakeGenai(FakeModels(error=RuntimeError("quota")))).complete(PROMPT)
    with pytest.raises(LLMError):
        GeminiClient("", client=FakeGenai(FakeModels(text=""))).complete(PROMPT)


class FlakyModels:
    """Fails with the given errors first, then answers."""

    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0

    def generate_content(self, model, contents, config):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return type("Response", (), {"text": "{}"})()


def make_client(models, sleeps, busy_retries=4):
    return GeminiClient(
        "", client=FakeGenai(models), busy_retries=busy_retries,
        sleep=sleeps.append, clock=lambda: 0.0,
    )


def test_gemini_waits_and_retries_when_rate_limited_or_busy():
    models = FlakyModels([
        RuntimeError("429 RESOURCE_EXHAUSTED ... Please retry in 13.7s."),
        RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand."),
    ])
    sleeps = []
    assert make_client(models, sleeps).complete(PROMPT) == "{}"
    assert models.calls == 3
    assert 14.0 < sleeps[0] < 15.0  # the server's hint plus a second
    assert 20.0 in sleeps  # no hint: 10 s, then 20 s ...


def test_gemini_gives_up_after_busy_retries():
    models = FlakyModels([RuntimeError("503 UNAVAILABLE")] * 5)
    with pytest.raises(LLMError):
        make_client(models, [], busy_retries=2).complete(PROMPT)
    assert models.calls == 3


def test_gemini_does_not_wait_for_the_daily_quota():
    models = FlakyModels([RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDay")])
    with pytest.raises(LLMError):
        make_client(models, []).complete(PROMPT)
    assert models.calls == 1


def test_network_failure_means_try_later_without_waiting():
    import httpx

    models = FlakyModels([httpx.ConnectError("[Errno -3] Temporary failure in name resolution")])
    sleeps = []
    with pytest.raises(LLMUnavailable):
        make_client(models, sleeps).complete(PROMPT)
    assert models.calls == 1 and sleeps == []


def test_busy_or_quota_after_retries_means_try_later():
    with pytest.raises(LLMUnavailable):
        make_client(FlakyModels([RuntimeError("503 UNAVAILABLE")] * 5), [], 2).complete(PROMPT)
    with pytest.raises(LLMUnavailable):
        make_client(
            FlakyModels([RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDay")]), []
        ).complete(PROMPT)


def test_bad_request_is_not_temporary():
    models = FlakyModels([RuntimeError("400 INVALID_ARGUMENT API key not valid")])
    with pytest.raises(LLMError) as info:
        make_client(models, []).complete(PROMPT)
    assert not isinstance(info.value, LLMUnavailable)


@pytest.mark.parametrize(
    "error, temporary",
    [
        (ConnectionResetError("reset by peer"), True),
        (TimeoutError("timed out"), True),
        (RuntimeError("504 DEADLINE_EXCEEDED"), True),
        (RuntimeError("prompt has 1500 tokens"), False),
        (ValueError("not json"), False),
    ],
)
def test_is_temporary_error(error, temporary):
    assert is_temporary_error(error) is temporary


def test_is_temporary_error_follows_the_cause():
    try:
        try:
            raise ConnectionRefusedError("refused")
        except ConnectionRefusedError as inner:
            raise RuntimeError("request failed") from inner
    except RuntimeError as outer:
        assert is_temporary_error(outer)


def test_gemini_spaces_out_requests():
    now = [100.0]
    sleeps = []
    client = GeminiClient(
        "", client=FakeGenai(FakeModels(text="{}")), min_interval_s=4.5,
        sleep=sleeps.append, clock=lambda: now[0],
    )
    client.complete(PROMPT)
    now[0] += 1.0
    client.complete(PROMPT)
    assert sleeps == [3.5]


def test_gemini_needs_api_key():
    with pytest.raises(LLMError):
        GeminiClient("")


# --- ProposalValidator ---------------------------------------------------------------

CRITERIA = make_assignment().criteria


def check(raw, outcomes=(TestOutcome.PASSED,)):
    v = ProposalValidator()
    draft = v.parse(raw)
    return draft, v.validate(draft, CRITERIA, outcomes)


def test_valid_answer():
    draft, result = check(answer(6, 2))
    assert result.ok and draft.total == 8


def test_code_fence_around_json_is_accepted():
    _, result = check("```json\n" + answer() + "\n```")
    assert result.ok


@pytest.mark.parametrize("raw", ["not json", "[1, 2]", '{"scores": "x"}'])
def test_unusable_answers_raise(raw):
    with pytest.raises(ValueError):
        ProposalValidator().parse(raw)


def test_score_out_of_range():
    _, result = check(answer(correctness=9))
    assert not result.ok and "outside 0-7" in result.errors[0]


def test_missing_and_unknown_criteria():
    raw = json.dumps({
        "scores": [{"criterion": "Style", "score": 1, "justification": ""}],
        "feedback": "x",
        "error_tags": [],
    })
    _, result = check(raw)
    assert any("unknown criterion" in e for e in result.errors)
    assert any("missing criteria" in e for e in result.errors)


def test_empty_feedback_rejected():
    _, result = check(answer(feedback=""))
    assert not result.ok


def test_full_marks_with_failing_test_rejected():
    _, result = check(answer(7, 3), outcomes=(TestOutcome.PASSED, TestOutcome.FAILED))
    assert not result.ok
    assert "full marks" in result.errors[0]
