"""Classificação de telefones brasileiros (lógica pura, sem I/O)."""

import re
from dataclasses import dataclass

DDDS = {
    11, 12, 13, 14, 15, 16, 17, 18, 19,
    21, 22, 24, 27, 28,
    31, 32, 33, 34, 35, 37, 38,
    41, 42, 43, 44, 45, 46, 47, 48, 49,
    51, 53, 54, 55,
    61, 62, 63, 64, 65, 66, 67, 68, 69,
    71, 73, 74, 75, 77, 79,
    81, 82, 83, 84, 85, 86, 87, 88, 89,
    91, 92, 93, 94, 95, 96, 97, 98, 99,
}

SERVICE_PREFIXES = ("0800", "0300", "0900", "4003", "4004", "4020")


@dataclass(frozen=True)
class PhoneInfo:
    e164: str | None
    kind: str
    ddd: int | None
    corrected: bool = False


def classify_br_phone(raw) -> PhoneInfo:
    """Classifica um telefone brasileiro como móvel, fixo, serviço ou inválido.

    Corrige o nono dígito de móveis legados (8 dígitos iniciados por 6–9),
    aceita prefixo ``+55`` e ``0`` de tronco, e rejeita números de serviço.
    """
    if not raw:
        return PhoneInfo(None, "invalid", None)
    digits = re.sub(r"\D", "", str(raw))
    if not digits:
        return PhoneInfo(None, "invalid", None)

    if digits.startswith(SERVICE_PREFIXES):
        return PhoneInfo(None, "service", None)

    if digits.startswith("55") and len(digits) in (12, 13):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) in (11, 12):
        digits = digits[1:]

    if len(digits) not in (10, 11):
        return PhoneInfo(None, "invalid", None)

    ddd = int(digits[:2])
    if ddd not in DDDS:
        return PhoneInfo(None, "invalid", None)
    rest = digits[2:]

    if len(rest) == 9 and rest[0] == "9":
        return PhoneInfo(f"+55{digits}", "mobile", ddd)

    if len(rest) == 8 and rest[0] in "6789":
        fixed = f"{ddd}9{rest}"
        return PhoneInfo(f"+55{fixed}", "mobile", ddd, corrected=True)

    if len(rest) == 8 and rest[0] in "2345":
        return PhoneInfo(f"+55{digits}", "landline", ddd)

    return PhoneInfo(None, "invalid", None)


def whatsapp_digits(raw) -> str | None:
    """Retorna apenas dígitos prontos para ``wa.me``, com DDI 55 quando faltar.

    Remove símbolos, aceita ``+55`` já presente e descarta números de serviço
    (0800/0300/etc.). Retorna ``None`` quando não há um número copiável.
    """
    info = classify_br_phone(raw)
    if info.e164:
        return info.e164.lstrip("+")
    if info.kind == "service":
        return None

    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return None
    if digits.startswith("55") and len(digits) in (12, 13):
        return digits
    if len(digits) in (10, 11):
        return f"55{digits}"
    return None
