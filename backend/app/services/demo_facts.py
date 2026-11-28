"""Typed fields from the agreed demo DTO examples. No clinical rules or priority inference."""
from backend.app.core.errors import AppError
from backend.app.schemas.models import ErrorItem, FactEdit, Pressure

# This is a data-entry catalogue, not a clinical protocol or a required-field list.
FIELDS = {"age": (int, "years"), "chest_pain": (bool, None),
          "shortness_of_breath": (bool, None), "blood_pressure": (Pressure, "mmHg")}


def invalid_field(path: str, message: str) -> AppError:
    return AppError(422, "VALIDATION_ERROR", "Некорректные данные запроса",
                    details=[ErrorItem(path=path, message=message)])


def validate_fact(code: str, body: FactEdit):
    if code not in FIELDS:
        raise invalid_field("code", "Неизвестный код поля учебного каталога")
    value_type, unit = FIELDS[code]
    if body.status == "known" and type(body.value) is not value_type:
        raise invalid_field("value", "Тип значения не соответствует полю")
    if body.unit is not None and body.unit != unit:
        raise invalid_field("unit", "Единица измерения не соответствует полю")
    if not body.reason.strip():
        raise invalid_field("reason", "Укажите причину изменения")
    value = body.value.model_dump(mode="json") if isinstance(body.value, Pressure) else body.value
    return value, unit
