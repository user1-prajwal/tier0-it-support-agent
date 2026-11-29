from app.config import Settings
from app.llm.fake import FakeLLM
from app.llm.privacy import RedactingLLM, plan_providers, question_message

MESSAGES = [{"role": "user", "content": "Hi"}]


def stub(provider, trust_class):
    fake = FakeLLM(["ok", "ok"])
    fake.provider, fake.trust_class = provider, trust_class
    return fake


def test_providers_are_filtered_by_trust_class_and_the_two_switches():
    local = stub("ollama", "local")
    external = stub("groq", "external")
    may_train = stub("gemini", "external_may_train")
    clients = [may_train, external, local]

    default = plan_providers(clients, local_only=False, allow_training=False)
    assert [c.provider for c in default.chain] == ["groq", "ollama"]
    assert [name for name, _ in default.dropped] == ["gemini"]

    allowed = plan_providers(clients, local_only=False, allow_training=True)
    assert [c.provider for c in allowed.chain] == ["gemini", "groq", "ollama"]

    # Local-only wins over every other switch.
    local_only = plan_providers(clients, local_only=True, allow_training=True)
    assert [c.provider for c in local_only.chain] == ["ollama"]
    local_only.chain[0].chat(MESSAGES)
    assert len(local.calls) == 1 and external.calls == [] and may_train.calls == []


def test_only_the_users_own_words_are_redacted_and_only_for_external_providers():
    secret = "token=" + "abcd1234" * 4
    messages = [
        {"role": "system", "content": f"Instructions. Example: {secret}"},
        {"role": "user", "content": f"CONTEXT: the guide says {secret}"},
        question_message(f"why does this fail? {secret} from alice@demo.local"),
    ]

    external = stub("groq", "external")
    RedactingLLM(external).chat(messages)
    system, context, question = external.calls[0]["messages"]

    assert system["content"] == messages[0]["content"]
    assert context["content"] == messages[1]["content"]
    assert "abcd1234" not in question["content"] and "[REDACTED]" in question["content"]
    assert "alice@demo.local" in question["content"]
    assert secret in messages[2]["content"]  # the caller's original is not mutated

    local = stub("ollama", "local")
    RedactingLLM(local).chat(messages)
    assert local.calls[0]["messages"] == messages


def test_training_capable_providers_are_off_by_default(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.delenv("ALLOW_TRAINING_PROVIDERS", raising=False)
    assert Settings(_env_file=None).allow_training_providers is False
