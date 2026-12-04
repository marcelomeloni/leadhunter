"""Serviço responsável pela exportação e geração da planilha enxuta de Oportunidades."""
from __future__ import annotations

import csv
import re
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Iterable

OUTPUT_DIR = Path(__file__).resolve().parent.parent.parent / "output"
SEM_CIDADE_LABEL = "(Sem cidade)"


def _slugify(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_text).strip("_").lower()
    return slug[:40] or "selecao"


def summarize_cities(leads: Iterable[dict]) -> list[tuple[str, int]]:
    """Retorna lista ordenada de ``(cidade, quantidade)`` para os leads informados."""
    counts: Counter[str] = Counter()
    display_names: dict[str, str] = {}
    for lead in leads:
        raw = str(lead.get("cidade") or "").strip()
        key = raw.casefold() if raw else ""
        if key and key not in display_names:
            display_names[key] = raw
        counts[key] += 1

    items: list[tuple[str, int]] = []
    for key, count in counts.items():
        label = display_names[key] if key else SEM_CIDADE_LABEL
        items.append((label, count))

    items.sort(key=lambda item: (item[0] == SEM_CIDADE_LABEL, item[0].casefold()))
    return items


def filter_leads_by_cities(
    leads: Iterable[dict],
    cidades: Iterable[str] | None,
) -> list[dict]:
    """Filtra leads pelas cidades selecionadas (case-insensitive).

    Se ``cidades`` for ``None``, retorna todos os leads sem filtrar.
    """
    lead_list = list(leads)
    if cidades is None:
        return lead_list

    wanted = {str(c).strip().casefold() for c in cidades}
    include_empty = (
        "" in wanted or SEM_CIDADE_LABEL.casefold() in wanted
    )

    filtered: list[dict] = []
    for lead in lead_list:
        cidade = str(lead.get("cidade") or "").strip()
        if not cidade:
            if include_empty:
                filtered.append(lead)
        elif cidade.casefold() in wanted:
            filtered.append(lead)
    return filtered


def gerar(
    leads: list[dict],
    cidades: Iterable[str] | None = None,
    output_path: Path | str | None = None,
) -> Path:
    """Gera um arquivo CSV UTF-8 com os campos essenciais do lead, incluindo Cidade."""
    filtered = filter_leads_by_cities(leads, cidades)
    if not filtered:
        raise ValueError("Nenhum lead encontrado para exportar com os filtros selecionados.")

    if output_path is not None:
        file_path = Path(output_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        cidades_list = [str(c).strip() for c in (cidades or []) if str(c).strip()]
        if len(cidades_list) == 1:
            city_slug = _slugify(cidades_list[0])
            filename = f"oportunidades_{city_slug}_{timestamp}.csv"
        else:
            filename = f"oportunidades_rdstation_{timestamp}.csv"
        file_path = OUTPUT_DIR / filename

    dados_processados = [_preparar_oportunidade_rd_station(lead) for lead in filtered]
    headers = list(dados_processados[0].keys())

    with open(file_path, mode="w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=headers)
        writer.writeheader()
        writer.writerows(dados_processados)

    return file_path


def _preparar_oportunidade_rd_station(lead: dict) -> dict:
    """Mapeia os dados mantendo apenas as colunas essenciais para o CRM."""
    nome_estabelecimento = lead.get("nome") or "Lead sem nome"
    phone = lead.get("wpp_numero") or lead.get("tel") or ""
    cidade = str(lead.get("cidade") or "").strip()
    score = round(float(lead.get("score") or 0.0), 1)
    nota = lead.get("nota") or 0
    aval = lead.get("aval") or 0

    anotacao_partes = []
    if score:
        anotacao_partes.append(f"Score: {score}")
    if nota:
        anotacao_partes.append(f"Nota: {nota} ({aval} avaliações)")
    if cidade:
        anotacao_partes.append(f"Cidade: {cidade}")
    if lead.get("endereco"):
        anotacao_partes.append(f"Endereço: {lead.get('endereco')}")
    if lead.get("site"):
        anotacao_partes.append(f"Site: {lead.get('site')}")
    if lead.get("url"):
        anotacao_partes.append(f"Maps: {lead.get('url')}")

    anotacao = " | ".join(anotacao_partes)

    return {
        "Nome da Organização": nome_estabelecimento,
        "Nome do contato": nome_estabelecimento,
        "Telefone do contato": phone,
        "E-mail do contato": lead.get("email") or "",
        "Segmento do cliente": lead.get("categoria") or "",
        "Cidade": cidade,
        "Anotação": anotacao,
    }
