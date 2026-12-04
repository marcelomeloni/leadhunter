import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = "COLE_SEU_TOKEN_AQUI"
STAGE_ID = ""   # opcional: ID da etapa do funil
LIMITE = 1      # teste com 1 lead; depois troque para None

URL = "https://crm.rdstation.com/api/v1/deals"
LOG = Path.home() / ".rd_enviados.json"   # evita enviar o mesmo lead duas vezes


def enviados() -> set[str]:
    try:
        return set(json.loads(LOG.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return set()


def _payload(lead: dict) -> dict:
    nome = str(lead.get("nome") or "Sem nome")
    contato = {"name": nome}
    fone = lead.get("wpp_numero") or lead.get("tel")
    if fone:
        contato["phones"] = [{"phone": str(fone), "type": "cellphone"}]

    deal = {"name": f"{nome} - {lead.get('cidade') or ''}".strip(" -")}
    if STAGE_ID:
        deal["deal_stage_id"] = STAGE_ID
    return {"deal": deal, "contacts": [contato]}


def enviar(leads: list[dict]) -> tuple[int, list[str]]:
    if not TOKEN or TOKEN == "COLE_SEU_TOKEN_AQUI":
        return 0, ["Preencha o TOKEN em rd_station.py."]

    url = f"{URL}?{urllib.parse.urlencode({'token': TOKEN})}"
    feitos = enviados()
    pendentes = [l for l in leads if l["hash"] not in feitos][:LIMITE]
    ok, erros = 0, []

    for lead in pendentes:
        req = urllib.request.Request(
            url,
            data=json.dumps(_payload(lead)).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20):
                pass
        except urllib.error.HTTPError as e:
            detalhe = e.read().decode("utf-8", "replace")[:200]
            erros.append(f"{lead.get('nome')}: HTTP {e.code} {detalhe}")
            if e.code in (401, 403, 429):
                break
        except OSError as e:
            erros.append(f"{lead.get('nome')}: {e}")
            break
        else:
            ok += 1
            feitos.add(lead["hash"])
            LOG.write_text(json.dumps(sorted(feitos)), encoding="utf-8")
        time.sleep(0.6)   # fica abaixo de 120 requisições por minuto

    return ok, erros