"""Shared data-entry catalogue for the seven fields in the synthetic demo.

No required-field rules, diagnostic interpretation or priority computation.
"""
from backend.app.schemas.models import Pressure

FACT_FIELDS = {
    "age": (int, "years"),
    "chest_pain": (bool, None),
    "shortness_of_breath": (bool, None),
    "blood_pressure": (Pressure, "mmHg"),
    "dizziness": (bool, None),
    "onset_minutes": (int, "minutes"),
    "loss_of_consciousness": (bool, None),
}


def valid_fact_value(code, value):
    value_type, _ = FACT_FIELDS[code]
    return type(value) is value_type and (value_type is not str or bool(value.strip()) and len(value) <= 500)
