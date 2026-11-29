"""Conservative evidence checks for facts in the current training corpus."""

import re

from backend.app.schemas.models import Pressure


Value = bool | int | Pressure

_UNITS = dict(zip(
    "ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать "
    "четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать".split(), range(20), strict=True,
))
_TENS = dict(zip(
    "двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split(),
    range(20, 100, 10), strict=True,
))
_HUNDREDS = dict(zip(
    "сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split(),
    range(100, 1000, 100), strict=True,
))
_NUMBER_WORDS = {**_UNITS, **_TENS, **_HUNDREDS, "одна": 1, "две": 2, "десяти": 10}
_WORD = "(?:" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")\b"
_NUMBER = rf"(?<!\w)(?:[0-9]{{1,4}}\b|{_WORD}(?:\s+{_WORD}){{0,2}})"
_AGE = re.compile(rf"({_NUMBER})\s+(?:лет|год(?:а)?)\b")
_AGE_CONTEXT = re.compile(r"\b(?:мне|ему|ей|человек[у]?|пациент[у]?|пострадавш(?:ий|ему|ая|ей)|мужчин[ае]|женщин[ае]|ребен(?:ок|ку)|возраст(?:а|ом)|возраст(?:\s+(?:пациента|человека))?|в возрасте)\s*[:—–-]?\s*$")
_AGE_QUALIFIER = re.compile(r"\b(?:возможно|наверное|примерно|около|не уверен\w*|не знаю|не помню)\s*,\s*$")
_ONSET_AGO = re.compile(rf"({_NUMBER})\s+минут(?:ы|у)?\s+назад\b")
_ONSET_INVERTED = re.compile(rf"\bминут\s+({_NUMBER})\s+назад\b")
_ONSET_DURATION = re.compile(rf"\bпоследние\s+({_NUMBER})\s+минут(?:ы|у)?\b")
_PRESSURE = re.compile(rf"({_NUMBER})\s*(?:на\s+|/)\s*({_NUMBER})")
_UNCERTAIN = re.compile(r"\b(?:если|возможно|не уверен\w*|не знаю|не помню|уточнить|ли)\b")
_NEGATED = re.compile(r"\b(?:нет|не было|не было бы|не испытывал[аи]?|не наблюдал[аи]?)\b")


def _number(text: str) -> int | None:
    if text.isdecimal():
        return int(text)
    tokens = [_NUMBER_WORDS[word] for word in text.split()]
    places = [len(str(value)) for value in tokens]
    if places != sorted(set(places), reverse=True) or (len(tokens) > 1 and tokens[-1] == 0):
        return None
    return sum(tokens)


_SYMPTOMS = {
    "dizziness": (
        r"\b(?:головокружени\w*|кружится голова|голова кружится|закружилась голова|голова закружилась)\b",
        r"\bголова не кружится\b|\bне кружится голова\b|\bголовокружени\w* нет(?:у)?\b|\bнет головокружени\w*\b",
    ),
    "chest_pain": (
        r"\b(?:бол(?:ь|и) в груди|болит в груди|в груди болит|болит грудь|грудь болит)\b",
        r"\bбол(?:ь|и) в груди нет(?:у)?\b|\bнет боли в груди\b|\bв груди не болит\b|\bгрудь не болит\b|\bне болит грудь\b|\bне болит в груди\b",
    ),
    "shortness_of_breath": (
        r"\b(?:одышк[аиу]|тяжело дышать|трудно дышать)\b",
        r"\bодышки нет(?:у)?\b|\bнет одышки\b|\b(?:не тяжело|не трудно) дышать\b|\bдышать не (?:тяжело|трудно)\b",
    ),
    "loss_of_consciousness": (
        r"\b(?:(?:по)?терял[аи]? сознание|сознание (?:(?:я|он|она) )?(?:по)?терял[аи]?)\b",
        r"\bне (?:по)?терял[аи]? сознание\b|\bсознание (?:(?:я|он|она) )?не (?:по)?терял[аи]?\b",
    ),
}
_SYMPTOMS = {code: (re.compile(positive), re.compile(negative)) for code, (positive, negative) in _SYMPTOMS.items()}

# Explicit labelled answers only. Do not infer these observations from other symptoms.
_OPTIONAL_LABELS = {
    "can_speak_full_sentences": "может говорить целыми фразами",
    "regained_consciousness": "сознание восстановилось",
    "head_impact": "удар головой",
}


def ground_facts(text: str, *, asked_pressure: bool = False) -> dict[str, list[Value]]:
    """Return values backed by literal patterns, including multiple conflicting values."""
    grounded: dict[str, list[Value]] = {}
    normalized = " ".join(text.casefold().replace("ё", "е").split())
    # A narrowly labelled integer form is accepted without an implicit unit word.
    # Read the original punctuation so decimals and ranges cannot become integers.
    for match in re.finditer(r"\bвозраст\s*:?\s*([0-9]{1,3})(?!\d|[.,]\d)(?=\s*(?:[,;.!]|$))", normalized):
        before = re.split(r"[.!?;,]", normalized[:match.start()])[-1]
        after = normalized[match.end():]
        if not _UNCERTAIN.search(before) and not re.search(r"\bне\s*$", before) and not re.match(r"\s*,\s*(?:возможно|не уверен\w*|не знаю|не помню)\b", after):
            grounded.setdefault("age", []).append(int(match[1]))
    # Whisper can join an explicit symptom statement to the next field label.
    normalized = re.sub(r"(\bболь в груди (?:есть|присутствует|нет))\s+(давление\s*\?)", r"\1. \2", normalized)
    statements = []
    for sentence in re.findall(r"[^.!?;\n]+\??", normalized):
        if sentence.endswith("?"):
            continue
        reported = re.split(r",\s*(?=(?:возможно,?\s+)?подозрение\s+на\b)", sentence, maxsplit=1)
        if len(reported) == 2 and re.search(r"\b(?:есть|присутствует|болит)\s*$", reported[0]):
            statements.extend(reported)
        elif _UNCERTAIN.search(sentence):
            statements.append(sentence)
        else:
            statements.extend(re.split(r",\s*а\s+", sentence))
    for clause in statements:
        for code, label in _OPTIONAL_LABELS.items():
            match = re.fullmatch(rf"\s*{label}(?:\s*:\s*|\s+)(да|нет)\s*", clause)
            if match:
                grounded.setdefault(code, []).append(match[1] == "да")
        # Accept literal standalone replies in either common word order.
        speech = re.fullmatch(
            r"\s*(?:(?:он|она|человек|пациент)\s+)?"
            r"(?:(?P<front>не\s+)?может\s+говорить\s+(?:целыми|цельными)\s+фразами"
            r"|говорить\s+(?:целыми|цельными)\s+фразами\s+(?P<back>не\s+)?может"
            r"|говорить\s+фразами\s+(?:целыми|цельными)\s+(?P<inverted>не\s+)?может)\s*",
            clause,
        )
        if speech:
            grounded.setdefault("can_speak_full_sentences", []).append(
                not any(speech.group(name) for name in ("front", "back", "inverted"))
            )
        for code, (positive, negative) in _SYMPTOMS.items():
            if _UNCERTAIN.search(clause):
                continue
            if negative.search(clause):
                # Remove the negative span before looking for independent positives in the same clause.
                grounded.setdefault(code, []).append(False)
                local = negative.sub("", clause)
            else:
                local = clause
            if not _NEGATED.search(local) and any(
                not re.search(r"\bне\s*$", local[:match.start()]) for match in positive.finditer(local)
            ):
                grounded.setdefault(code, []).append(True)

        for code, pattern in (("age", _AGE), ("onset_minutes", _ONSET_AGO),
                              ("onset_minutes", _ONSET_INVERTED), ("onset_minutes", _ONSET_DURATION)):
            for match in pattern.finditer(clause):
                # Uncertainty about a different fact in another sentence must not erase a stated number.
                before = clause[:match.start()].rsplit(",", 1)[-1]
                value = _number(match[1])
                if value is None or _UNCERTAIN.search(before) or re.search(r"\bне\s*$", before):
                    continue
                if code == "age":
                    prefix = clause[:match.start()]
                    previous = prefix.rsplit(",", 1)[0] + "," if "," in prefix else ""
                    suffix = clause[match.end():]
                    if not (not before.strip() or _AGE_CONTEXT.search(before)):
                        continue
                    if (_AGE_QUALIFIER.search(previous) or re.match(r"\s+назад\b", suffix)
                            or re.match(r"\s*,\s*(?:возможно|не уверен\w*|не знаю|не помню)\b", suffix)):
                        continue
                if code == "onset_minutes" and not re.search(r"начал|появил|голов|груд|\bстало\s+(?:трудно|тяжело)\s+дышать\b|\bдышать\s+стало\s+(?:трудно|тяжело)\b", clause):
                    continue
                grounded.setdefault(code, []).append(value)

        if asked_pressure or "давлен" in clause:
            for match in _PRESSURE.finditer(clause):
                systolic, diastolic = _number(match[1]), _number(match[2])
                if systolic and diastolic and not _UNCERTAIN.search(clause):
                    grounded.setdefault("blood_pressure", []).append(Pressure(systolic=systolic, diastolic=diastolic))
    return grounded
