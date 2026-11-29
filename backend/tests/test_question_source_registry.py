from scripts.generate_question_sources import OUTPUT, render


def test_question_source_registry_matches_backend_version():
    assert OUTPUT.read_text(encoding="utf-8") == render()
