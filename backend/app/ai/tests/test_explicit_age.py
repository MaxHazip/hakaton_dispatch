from backend.app.ai.triage_facts import ground_facts


def test_explicit_third_person_age_in_synthetic_transcript():
    assert ground_facts("Учебный участник возраста 23 года.")["age"] == [23]
    assert ground_facts("Участник в возрасте 30 лет.")["age"] == [30]


def test_age_not_inferred_from_unrelated_duration_or_uncertainty():
    assert "age" not in ground_facts("Документу 23 года.")
    assert "age" not in ground_facts("Возраст не знаю, возможно 23 года.")


def test_ambiguous_decimal_remains_unfilled():
    assert "blood_pressure" not in ground_facts("Учебное давление 156.23.")
    assert "blood_pressure" not in ground_facts("Возраст 52, давление 156,30.")


def test_labelled_age_without_unit():
    assert ground_facts("Тест-тест возраст 23, новое поле.")["age"] == [23]
    assert ground_facts("Возраст: 30.")["age"] == [30]
    for text in ("Возраст 23.5", "Возраст 23,5", "Возраст 23-25", "Возраст 23?", "Не возраст 23.", "Возможно возраст 23.", "Возраст 23, не уверен."):
        assert "age" not in ground_facts(text), text


def test_patient_age_phrasings_and_unrelated_durations():
    for phrase in ("Тут человек 23 года, давление 150 на 30.", "Человеку 23 года.", "Пациенту 23 года.", "Возраст пациента: 23 года.", "Тут человеку плохо возраст 23 года."):
        assert ground_facts(phrase)["age"] == [23], phrase
    for phrase in ("Ему 23 года назад сделали операцию.", "Документу 23 года.", "Возможно, ему 23 года.", "Возраст 23 года, не уверен.", "Мне сказали, работа длится 23 года."):
        assert "age" not in ground_facts(phrase), phrase


def test_instrumental_age_with_single_pressure_number():
    # Exact grammatical construction from the reported synthetic recording.
    facts = ground_facts("Мужчина возрастом 46 лет, давление 250, боль в груди присутствует, подозрение на инфаркт. Что делать?")
    assert facts["age"] == [46]
    assert "blood_pressure" not in facts
    assert "age" not in ground_facts("Возможно, мужчина возрастом 46 лет.")


def test_separate_reported_facts_and_unintelligible_recording():
    facts = ground_facts("Грудь болит, а одышки нету, давление 156 на 70.")
    assert facts["chest_pain"] == [True]
    assert facts["shortness_of_breath"] == [False]
    assert facts["blood_pressure"][0].diastolic == 70
    assert ground_facts("Возраст 2-3 года, вес 60 на 200 км. Больше людей присутствует поэсгенета инфаркт.") == {}
    assert ground_facts("Грудь не болит.")["chest_pain"] == [False]


def test_reported_symptom_before_separate_suspicion():
    assert ground_facts("Боль в груди есть, возможно, подозрение на инфаркт.")["chest_pain"] == [True]
    assert "chest_pain" not in ground_facts("Возможно боль в груди есть, подозрение на инфаркт.")
    assert "chest_pain" not in ground_facts("И сам будет в груди есть, возможно, подозрение на инфаркт.")
