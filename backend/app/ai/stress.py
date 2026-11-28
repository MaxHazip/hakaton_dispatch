"""Experimental dispatcher workload scoring for the existing StressPort."""

from backend.app.ai.acoustics import MIN_VOICED_SECONDS, WINDOW_MS
from backend.app.schemas.models import StressFactor, StressInput, StressResult, Zone


METHOD_VERSION = "demo-workload-v1"
MIN_SHIFT_SECONDS = 15 * 60
MIN_BASELINE_SECONDS = 60


def _factor(code: str, explanation: str, value: float, full_scale: float, weight: int) -> StressFactor:
    contribution = round(weight * min(1.0, max(0.0, value / full_scale)), 2)
    return StressFactor(code=code, contribution=contribution, explanation=explanation)


def _voice_factors(data: StressInput) -> list[StressFactor]:
    acoustic = data.acoustics
    baseline = data.baseline
    if (
        data.workload.active_call_seconds * 1000 < WINDOW_MS
        or acoustic is None
        or acoustic.quality != "good"
        or acoustic.window_end_ms - acoustic.window_start_ms < WINDOW_MS
        or acoustic.voiced_seconds < MIN_VOICED_SECONDS
        or baseline is None
        or baseline.sample_seconds < MIN_BASELINE_SECONDS
    ):
        return []

    factors = []
    if acoustic.speech_rate_wpm is not None and baseline.speech_rate_wpm is not None:
        factors.append(_factor(
            "speech_rate_above_baseline", "Темп речи выше индивидуального фона.",
            acoustic.speech_rate_wpm / baseline.speech_rate_wpm - 1, 0.50, 9,
        ))
    if acoustic.pitch_median_hz is not None and baseline.pitch_median_hz is not None:
        factors.append(_factor(
            "pitch_above_baseline", "Медианная высота голоса выше индивидуального фона.",
            acoustic.pitch_median_hz / baseline.pitch_median_hz - 1, 0.35, 8,
        ))
    if acoustic.pause_ratio is not None and baseline.pause_ratio is not None:
        factors.append(_factor(
            "pause_ratio_above_baseline", "Доля пауз выше индивидуального фона.",
            acoustic.pause_ratio - baseline.pause_ratio, 0.25, 8,
        ))
    return factors


class ExperimentalStress:
    """Score the supplied workload and acoustic window without retaining personal data."""

    async def analyze(self, data: StressInput) -> StressResult:
        workload = data.workload
        voice = _voice_factors(data)
        if voice:
            quality = "good"
        elif data.acoustics is not None and data.acoustics.quality != "unavailable":
            quality = "low"
        else:
            quality = "unavailable"

        if workload.shift_elapsed_seconds < MIN_SHIFT_SECONDS and not voice:
            return StressResult(
                status="insufficient_data", score=None, zone="unknown", factors=[],
                method_version=METHOD_VERSION, quality=quality,
            )

        factors = [
            _factor("recent_calls", "Вызовы за последние 60 минут.", workload.calls_last_60m, 12, 30),
            _factor("recent_high_priority_calls", "Подтверждённые красные вызовы за последние 60 минут.",
                    workload.high_priority_calls_last_60m, 4, 10),
            _factor("shift_calls", "Количество вызовов за смену.", workload.calls_this_shift, 40, 10),
            _factor("shift_duration", "Продолжительность смены.", workload.shift_elapsed_seconds, 8 * 3600, 15),
            _factor("active_call_duration", "Продолжительность текущего вызова.",
                    workload.active_call_seconds, 15 * 60, 10),
            *voice,
        ]
        reasons = [factor for factor in factors if factor.contribution > 0]
        if not voice:
            reasons.append(StressFactor(
                code="workload_only", contribution=0,
                explanation="Оценка основана на нагрузке смены. Для сравнения речи недостаточно данных.",
            ))

        score = round(sum(factor.contribution for factor in reasons), 2)
        zone: Zone = "red" if score >= 70 else "yellow" if score >= 40 else "green"
        return StressResult(
            status="ready", score=score, zone=zone, factors=reasons,
            method_version=METHOD_VERSION, quality=quality,
        )
