# Relatório de Melhorias — Drone Hospitality Lead System (`leadhunter`)

> Complemento ao *Relatório Técnico: Mecanismo de Busca e Captação de Leads*.
> Foco: **menos buscas por lead útil**, **leads mais qualificados (com WhatsApp)**, **robustez** e **base sustentável** para evoluir.
> Os trechos de código são **esboços de referência** baseados na documentação do projeto; adapte nomes e assinaturas ao código real.

---

## Sumário

0. [Resumo executivo e prioridades](#0-resumo-executivo-e-prioridades)
1. [Filtro de WhatsApp (sugestão do projeto)](#1-filtro-de-whatsapp)
2. [Correções de bugs e fragilidades](#2-correções-de-bugs-e-fragilidades)
3. [Motor de busca: menos consultas, mais cobertura](#3-motor-de-busca)
4. [Enriquecimento mais barato e mais inteligente](#4-enriquecimento)
5. [Persistência: de JSON para SQLite](#5-persistência-sqlite)
6. [Robustez e prevenção de bloqueio](#6-robustez-e-prevenção-de-bloqueio)
7. [Qualidade do lead: categoria e score](#7-qualidade-do-lead)
8. [Geografia: polígono municipal e geocoding](#8-geografia)
9. [Arquitetura híbrida com Places API](#9-places-api-híbrida)
10. [UI/UX e fluxo comercial](#10-uiux-e-fluxo-comercial)
11. [Testes e observabilidade](#11-testes-e-observabilidade)
12. [Conformidade: LGPD, ToS e WhatsApp](#12-conformidade)
13. [Estrutura de pastas proposta](#13-estrutura-de-pastas-proposta)
14. [Roadmap por sprints](#14-roadmap-por-sprints)

---

## 0. Resumo executivo e prioridades

| # | Melhoria | Impacto | Esforço | Seção |
|---|---|---|---|---|
| 1 | Corrigir parser de avaliações `4.9 (2.3 mil)` | 🔴 Alto | Baixo | 2.1 |
| 2 | Validar `_extract_place_id` (par `0x..:0x..`) | 🔴 Alto | Baixo | 2.2 |
| 3 | Classificar telefone (móvel/fixo/inválido) + filtro WhatsApp | 🔴 Alto | Médio | 1 |
| 4 | Pular detalhe de lugares já conhecidos | 🔴 Alto | Baixo | 4.1 |
| 5 | Saturação por novidade + parada por retorno decrescente | 🔴 Alto | Médio | 3.2–3.4 |
| 6 | Busca em duas fases (tipos → combinados) | 🟠 Médio-alto | Médio | 3.1 |
| 7 | SQLite + cache de cards brutos + checkpoint | 🟠 Médio-alto | Médio | 5 |
| 8 | Score de lead + filtro por categoria | 🟠 Médio-alto | Médio | 7 |
| 9 | Detecção de bloqueio, backoff e concorrência adaptativa | 🟠 Médio | Médio | 6 |
| 10 | Polígono municipal (IBGE) | 🟡 Médio | Médio | 8 |
| 11 | Places API como fonte principal | 🟡 Estratégico | Alto | 9 |
| 12 | Testes + telemetria | 🟠 Fundação | Médio | 11 |

**Princípio guia:** o custo do sistema está em (a) navegações de busca e (b) abas de detalhe. Quase tudo abaixo reduz uma das duas ou aumenta a fração de leads realmente contactáveis.

---

## 1. Filtro de WhatsApp

### 1.1 A realidade técnica (importante)

O Google Maps mostra **telefone**, não "tem WhatsApp". Portanto "descartar quem não tem WhatsApp" precisa de **inferência por níveis de evidência**:

| Nível | Evidência | Confiança | Custo |
|---|---|---|---|
| **A** | Link `wa.me/...` / `api.whatsapp.com/send?phone=` no **site** do lead | Muito alta | 1 requisição HTTP |
| **B** | Telefone **móvel** brasileiro (DDD + `9` + 8 dígitos) | Alta (maioria usa WhatsApp) | Zero |
| **C** | Telefone **fixo** (DDD + `2–5`...) | Baixa (pode ter WhatsApp Business no fixo) | Zero |
| **D** | Sem telefone | Nenhuma | Zero |
| **E** | Verificação ativa (consultar se o número está registrado) | Certeza | **Alto risco** (ver 1.5) |

### 1.2 Recomendação de política

**Não descartar fixos imediatamente.** Hotéis e pousadas costumam publicar só o fixo no Maps e atender WhatsApp no mesmo número ou em outro listado no site. Descartar tudo que não é móvel perde bons leads.

Modos configuráveis na UI (checkbox/combobox "WhatsApp"):

| Modo | Mantém | Descarta |
|---|---|---|
| **Estrito** | Nível A (site com wa.me) + Nível B (móvel) | Fixo sem WhatsApp no site, sem telefone |
| **Equilibrado** *(padrão sugerido)* | A + B + fixos **depois** de tentar achar WhatsApp no site; se nada achado, descarta | Sem telefone |
| **Permissivo** | Todos com qualquer telefone | Sem telefone |

### 1.3 Classificação de telefone brasileiro

```python
# app/services/phone.py
import re
from dataclasses import dataclass

DDDS = {
    11,12,13,14,15,16,17,18,19, 21,22,24,27,28,
    31,32,33,34,35,37,38, 41,42,43,44,45,46,47,48,49,
    51,53,54,55, 61,62,63,64,65,66,67,68,69,
    71,73,74,75,77,79, 81,82,83,84,85,86,87,88,89,
    91,92,93,94,95,96,97,98,99,
}

@dataclass(frozen=True)
class PhoneInfo:
    e164: str | None     # +5512987654321
    kind: str            # "mobile" | "landline" | "service" | "invalid"
    ddd: int | None
    corrected: bool = False   # True se adicionamos o 9º dígito

def classify_br_phone(raw: str | None) -> PhoneInfo:
    if not raw:
        return PhoneInfo(None, "invalid", None)
    digits = re.sub(r"\D", "", raw)

    # 0800 / 0300 / 4004 etc. não são contato direto de WhatsApp
    if digits.startswith(("0800", "0300", "0900")) or digits.startswith(("4003", "4004", "4020")):
        return PhoneInfo(None, "service", None)

    if digits.startswith("55") and len(digits) in (12, 13):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) in (11, 12):
        digits = digits[1:]                      # prefixo de tronco

    if len(digits) not in (10, 11):
        return PhoneInfo(None, "invalid", None)

    ddd = int(digits[:2])
    if ddd not in DDDS:
        return PhoneInfo(None, "invalid", None)
    rest = digits[2:]

    if len(rest) == 9 and rest[0] == "9":
        return PhoneInfo(f"+55{digits}", "mobile", ddd)

    if len(rest) == 8 and rest[0] in "6789":
        # móvel legado (antes do 9º dígito): corrige adicionando o 9
        fixed = f"{ddd}9{rest}"
        return PhoneInfo(f"+55{fixed}", "mobile", ddd, corrected=True)

    if len(rest) == 8 and rest[0] in "2345":
        return PhoneInfo(f"+55{digits}", "landline", ddd)

    return PhoneInfo(None, "invalid", None)
```

> Isso substitui/estende `to_e164_br`. Detalhe relevante: o `to_e164_br` atual aceita 10 dígitos sem distinguir fixo de móvel e **não corrige móvel legado de 8 dígitos**. Como `lead_hash` usa o telefone E.164 como 2ª chave, o mesmo número escrito de dois jeitos pode gerar hashes diferentes.

### 1.4 Detectar WhatsApp no site do lead (Nível A)

O site (`a[data-item-id="authority"]`) já é capturado no enriquecimento. Basta buscar links de WhatsApp na home e em 1–2 páginas de contato.

```python
# app/services/whatsapp_probe.py
import re, asyncio
import httpx

WA_NUMBER_RE = re.compile(
    r"(?:wa\.me/|api\.whatsapp\.com/send/?\?(?:[^\"'\s>]*&)?phone=|"
    r"web\.whatsapp\.com/send\?(?:[^\"'\s>]*&)?phone=|whatsapp://send\?phone=)\+?(\d{10,15})",
    re.I,
)
WA_SHORTLINK_RE = re.compile(r"wa\.me/message/[A-Z0-9]+", re.I)   # sem número visível
CONTACT_PATHS = ("", "/contato", "/contact", "/fale-conosco")

async def find_whatsapp_on_site(client: httpx.AsyncClient, site: str) -> dict:
    """Retorna {'numbers': [...], 'shortlink': bool} com no máx. 3 requisições."""
    found, short = set(), False
    base = site.rstrip("/")
    for path in CONTACT_PATHS[:3]:
        try:
            r = await client.get(base + path, timeout=8, follow_redirects=True)
            if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
                continue
            html = r.text[:400_000]                     # limita tamanho
        except Exception:
            continue
        found.update(WA_NUMBER_RE.findall(html))
        short = short or bool(WA_SHORTLINK_RE.search(html))
        if found:
            break                                       # achou, não precisa continuar
    return {"numbers": sorted(found), "shortlink": short}
```

Observações:
- Usa HTTP simples (não Playwright): mais rápido, não gasta aba.
- Sites de pousadas costumam ter botão flutuante de WhatsApp no HTML estático; sites 100% JS podem não ter. Aceite falsos negativos.
- Se `numbers` trouxer um número diferente do telefone do Maps, **guarde ambos** e prefira o do site para o link `wa.me` (é o número que a empresa escolheu divulgar para WhatsApp).

### 1.5 Verificação ativa (Nível E) — por que **não** recomendo no v1

| Abordagem | Problema |
|---|---|
| Bibliotecas não oficiais (Web/Baileys) para checar "número registrado" | Viola os termos do WhatsApp; risco real de **banimento do seu número**; frágil |
| Abrir `wa.me/<n>` e inspecionar a página | Retorna a mesma página para qualquer número; não é um sinal confiável |
| API oficial (WhatsApp Business Cloud) | Não há endpoint público de "checagem em massa"; a falha aparece **no primeiro envio** |

Melhor alternativa: tratar o **primeiro envio** como verificação e gravar `wpp_status = "invalido"` quando falhar, removendo o lead da fila de abordagem sem apagar o histórico.

### 1.6 Novos campos do lead

```json
{
  "tel": "+5512987654321",
  "tel_tipo": "mobile",
  "tel_corrigido": false,
  "wpp_numero": "+5512987654321",
  "wpp_status": "provavel",
  "wpp_fonte": "telefone_movel",
  "wpp_numeros_site": ["5512987654321"],
  "contactavel": true
}
```

| `wpp_status` | Significado |
|---|---|
| `confirmado_site` | Achado `wa.me` no site (nível A) |
| `provavel` | Telefone móvel (nível B) |
| `incerto` | Fixo sem evidência no site (nível C) |
| `ausente` | Sem telefone utilizável |
| `invalido` | Falhou no envio real (preenchido depois) |

### 1.7 Onde encaixar no funil

O telefone só aparece de forma confiável no **detalhe** (`_enrich`). Então o filtro de WhatsApp fica **depois** do enriquecimento, mas dá para economizar aberturas de aba:

```
cards brutos
  → dedupe (place_id)
  → raio
  → pré-filtro nota/avaliações
  → [NOVO] pular lugares já conhecidos e recentes (seção 4.1)
  → [NOVO] extrair telefone do texto do card quando existir (4.3)
  → enrich (aba de detalhe)
  → [NOVO] classify_br_phone
  → [NOVO] find_whatsapp_on_site (se fixo, ou se quiser confirmar móvel)
  → [NOVO] aplicar política (estrito/equilibrado/permissivo)
  → [NOVO] dedupe por telefone/domínio
  → upsert
```

Novos contadores de descarte (aparecem no funil da UI):

```python
discarded = {
    ...,
    "sem_telefone": 0,
    "telefone_invalido": 0,
    "fixo_sem_whatsapp": 0,     # modos estrito/equilibrado
}
```

```python
def apply_whatsapp_policy(lead: dict, mode: str, site_probe: dict | None) -> str | None:
    """Retorna o motivo de descarte, ou None se o lead fica."""
    info = classify_br_phone(lead.get("tel"))
    lead["tel"], lead["tel_tipo"] = info.e164, info.kind

    site_numbers = (site_probe or {}).get("numbers", [])
    if site_numbers:
        lead["wpp_numero"] = f"+{site_numbers[0]}"
        lead["wpp_status"], lead["wpp_fonte"] = "confirmado_site", "site"
        return None

    if info.kind == "mobile":
        lead["wpp_numero"] = info.e164
        lead["wpp_status"], lead["wpp_fonte"] = "provavel", "telefone_movel"
        return None

    if info.kind in ("invalid", "service") and not lead.get("tel"):
        return "sem_telefone"
    if info.kind in ("invalid", "service"):
        return "telefone_invalido"

    # fixo
    lead["wpp_status"] = "incerto"
    if mode == "permissivo":
        return None
    return "fixo_sem_whatsapp"                 # estrito e equilibrado
```

> No modo **equilibrado**, a diferença para o estrito é que a sonda do site **sempre roda para fixos** (o estrito pode pular a sonda para economizar tempo).

### 1.8 Efeitos colaterais a tratar

- **`lead_hash`**: passe a priorizar `place_id` e só usar telefone como 2ª chave **após normalizar** com `classify_br_phone`.
- **Redes de hotéis**: vários place_ids com o mesmo telefone/WhatsApp. Marque `grupo_id` (hash do número) e mostre "N unidades" na tela de leads para não abordar a mesma central N vezes.
- **Leads antigos** sem `wpp_status`: rotina de migração que classifica o que já está no `leads.json`.
- **UI** (`search_screen.py`): adicionar `CTkSegmentedButton` "WhatsApp: Estrito | Equilibrado | Permissivo" e incluir `whatsapp_mode` em `collect_params()`.
- **Link de WhatsApp** (`whatsapp_link`): usar `wpp_numero` em vez de `tel`.

---

## 2. Correções de bugs e fragilidades

### 2.1 Parser de avaliações com parênteses (bug confirmado no relatório)

O relatório mostra `"4.9 (2.3 mil)"` → `aval = 0`. Esse formato (`4,7(1,2 mil)`) é típico dos cards. Esses leads viram `avaliacoes_ausentes` — e geralmente são os **mais populares**.

```python
PAREN_RE = re.compile(r"\(\s*([\d.,]+)\s*(mil|k)?\s*\)", re.I)

def parse_reviews_paren(text: str) -> int:
    m = PAREN_RE.search(text)
    if not m:
        return 0
    num, suffix = m.groups()
    if suffix:                                    # "2,3 mil" → decimal
        return int(round(float(num.replace(",", ".")) * 1000))
    return int(re.sub(r"[.,]", "", num))          # "1.200" → milhar
```

Tabela de casos para virar teste:

| Entrada | Esperado |
|---|---|
| `"4,9(2,3 mil)"` | `(4.9, 2300)` |
| `"4,7 (1.200)"` | `(4.7, 1200)` |
| `"4.5 (87)"` | `(4.5, 87)` |
| `"3,2k reviews"` | `(0, 3200)` |
| `"4,7 estrelas 1,2 mil avaliações"` | `(4.7, 1200)` |
| `"Sem avaliações"` | `(0, 0)` |

### 2.2 `_extract_place_id` possivelmente truncado

Se a extração para em `0x94cc0a` (antes do `:`), IDs distintos colidem. O identificador estável é o par:

```python
PLACE_ID_RE = re.compile(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", re.I)
```

Teste com URLs reais; se colidir no dedupe, o número de "únicos" fica **artificialmente baixo** e leads são perdidos sem aviso.

### 2.3 Coordenadas direto do `href`

O `href` do card normalmente contém `!3d<lat>!4d<lng>`. Extraia no `_parse_card` com `parse_place_coords` (já existe). Isso reduz `no_coords` e aplica o corte de raio a **todos**, não só a quem tem coordenada.

### 2.4 Dedupe de segundo nível

`key = place_id or url` falha quando um card tem place_id e outro não. Após o enriquecimento, unifique por:

1. mesmo `wpp_numero`/`tel` E.164;
2. mesmo domínio do site (ignorando `www.`, e redes sociais/Booking/Airbnb);
3. nome normalizado + distância < 50 m.

```python
from urllib.parse import urlparse

SOCIAL = {"instagram.com","facebook.com","booking.com","airbnb.com.br","tripadvisor.com.br","linktr.ee"}

def site_domain(url: str | None) -> str | None:
    if not url: return None
    host = urlparse(url if "//" in url else "//" + url).netloc.lower().removeprefix("www.")
    return None if host in SOCIAL else host
```

### 2.5 Outras fragilidades menores

| Ponto | Sugestão |
|---|---|
| `RATING_RE` exige "estrelas/stars" | Fallback `\b([1-5][.,]\d)\b` apenas dentro do aria-label do card |
| `END_TEXTS` só pt/en | Normalizar `casefold()` e `strip()` do texto do feed antes de comparar |
| `_clean_name` com `·` | Remover sufixos de categoria depois de `·` e `-` apenas quando a parte final casar com lista de categorias |
| Consentimento | Já tratado; adicionar a variante "Rejeitar tudo" como alternativa (mais rápido, menos cookies) |

---

## 3. Motor de busca

### 3.1 Busca em duas fases

Hoje: `termos × células` = 168 consultas iniciais, em grande parte redundantes (`pousada` ≈ `pousada romântica` em 80–90% dos resultados).

**Fase 1 — descoberta:** só os **tipos** (`pousada`, `hotel`) em todas as células.
**Fase 2 — aprofundamento:** termos combinados (`tipo + keyword`) **apenas** nas células em que a fase 1 saturou (≥ 40 cards ou `capped`).

Estimativa com os números do relatório:

```
Antes:  21 células × 8 termos        = 168 consultas
Depois: 21 × 2 (fase 1)              =  42
        + ~9 células saturadas × 6   =  54      (fase 2)
        --------------------------------------
        ≈ 96 consultas (-43%), com cobertura semelhante
```

```python
def plan_phases(types, keywords):
    phase1 = dedupe_terms(types)
    phase2 = dedupe_terms(keywords + [f"{t} {k}" for t in types for k in keywords])
    return phase1, phase2
```

### 3.2 Saturação baseada em novidade

Hoje se subdivide por contagem (`capped` ou `>= 40`). Problema: células cujos 40 resultados **já eram conhecidos** são subdivididas à toa.

```python
def should_subdivide(result, seen_ids: set[str], depth: int,
                     min_new_ratio: float = 0.15, max_depth: int = 4) -> bool:
    if result.exhausted or depth >= max_depth:
        return False
    ids = {c.get("place_id") or c.get("url") for c in result.cards}
    if not ids:
        return False
    new_ratio = len(ids - seen_ids) / len(ids)
    saturated = result.capped or len(ids) >= SATURATION
    return saturated and new_ratio >= min_new_ratio
```

- `max_depth` evita descer indefinidamente em áreas ultradensas (centro de cidades).
- Atualize `seen_ids` **depois** de decidir (senão `new_ratio` sempre dá 0).

### 3.3 Fila com prioridade (heap) em vez de BFS

BFS trata todas as células igual. Com heap, o que é processado primeiro é o mais promissor — e o **resultado parcial após cancelamento é o melhor possível**.

```python
import heapq, itertools

class PriorityFrontier:
    def __init__(self):
        self._heap, self._seen, self._n = [], set(), itertools.count()

    def push(self, query, priority: float):
        key = (query.term.casefold(), query.cell.key)
        if key in self._seen:
            return
        self._seen.add(key)
        heapq.heappush(self._heap, (-priority, next(self._n), query))

    def pop(self):
        return heapq.heappop(self._heap)[2]

    def __len__(self):
        return len(self._heap)
```

Prioridade sugerida:

```python
def cell_priority(parent_new_ratio, depth, dist_km, radius_km):
    centrality = 1 - min(dist_km / radius_km, 1)         # perto do centro vale mais
    return 0.6 * parent_new_ratio + 0.3 * centrality - 0.05 * depth
```

Filhos herdam a prioridade do `new_ratio` do pai: **regiões que estão rendendo lugares novos são exploradas primeiro**.

### 3.4 Parada global por retorno decrescente

```python
from collections import deque

class YieldMonitor:
    def __init__(self, window=12, min_ratio=0.02, min_queries=20):
        self.win = deque(maxlen=window)
        self.min_ratio, self.min_queries, self.total = min_ratio, min_queries, 0

    def record(self, new_ids: int, total_ids: int):
        self.win.append((new_ids, max(total_ids, 1)))
        self.total += 1

    def should_stop(self) -> bool:
        if self.total < self.min_queries or len(self.win) < self.win.maxlen:
            return False
        new = sum(n for n, _ in self.win)
        tot = sum(t for _, t in self.win)
        return (new / tot) < self.min_ratio
```

Quando dispara, passe direto para o enriquecimento e registre no log: *"Retorno decrescente: últimas 12 consultas trouxeram 1,4% de lugares novos."*

### 3.5 Rendimento por termo

```python
class TermStats:
    def __init__(self): self.s = {}              # term -> [queries, new, total]

    def record(self, term, new, total):
        a = self.s.setdefault(term.casefold(), [0, 0, 0])
        a[0] += 1; a[1] += new; a[2] += total

    def is_dead(self, term, min_queries=6, min_ratio=0.05) -> bool:
        q, new, tot = self.s.get(term.casefold(), (0, 0, 0))
        return q >= min_queries and tot > 0 and (new / tot) < min_ratio
```

Antes de enfileirar uma consulta: `if stats.is_dead(term): continue`. Termos que não acrescentam nada são descartados **durante** a execução.

### 3.6 Células frias

Se um tipo retorna **0 resultados** numa célula (zona rural, mata, represa), os termos relacionados também retornarão. Marque `cold[(cell.key, tipo)]` e pule os termos derivados dessa célula.

### 3.7 Termos melhores (gramática e semântica)

`hotel romântica` e `hotel vista` são combinações fracas (gênero e preposição). Use templates por tipo:

```python
TEMPLATES = {
  "pousada": ["pousada {k}", "pousada com {k}", "pousada boutique"],
  "hotel":   ["hotel {k}", "hotel com {k}", "hotel boutique", "hotel fazenda"],
}
SYNONYMS_HIGH_END = ["chalé", "resort", "hotel boutique", "hotel fazenda", "spa hotel", "lodge", "refúgio"]
```

E ofereça um **preset "Alto padrão"** na UI que já preenche esses termos.

### 3.8 Espera condicional na rolagem

Os `sleep(0.5–1.1)` fixos por rodada são caros (até 40 rodadas × ~0,8 s por consulta). Troque por espera de mudança:

```python
async def wait_for_growth(page, before: int, timeout: float = 1.6) -> int:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.12 + random.random() * 0.1)
        now = await page.locator('a[href*="/maps/place/"]').count()
        if now > before:
            return now
    return before
```

Feeds rápidos avançam em ~0,2 s por rodada; lentos ainda têm até 1,6 s. Mantenha jitter para não criar padrão regular.

---

## 4. Enriquecimento

### 4.1 Pular lugares já conhecidos

O `_enrich` abre uma aba por candidato e é a etapa mais lenta e mais exposta a bloqueio.

```python
def needs_detail(card, store, max_age_days=30) -> bool:
    lead = store.get_by_place_id(card["place_id"])
    if not lead:
        return True
    age = (now_utc() - parse_iso(lead["last_seen"])).days
    has_contact = bool(lead.get("tel")) and bool(lead.get("wpp_status"))
    return age > max_age_days or not has_contact
```

Se `needs_detail` é falso: só atualize `nota/aval/last_seen` com os dados do card. Em re-execuções, isso pode **cortar 70–90% das abas**.

### 4.2 Ordenar candidatos por potencial antes do detalhe

Se o usuário cancelar (ou o `YieldMonitor` parar), os melhores já terão sido enriquecidos:

```python
candidates.sort(key=lambda c: prelim_score(c), reverse=True)
```

com `prelim_score = nota * log10(aval + 10)` usando só dados do card.

### 4.3 Telefone no texto do card

Alguns cards já trazem o telefone no texto (`"· (12) 3663-1234"`). Extraia com regex no `_parse_card`:

```python
PHONE_IN_CARD_RE = re.compile(r"(?:\+?55\s*)?\(?\d{2}\)?\s*9?\d{4}[-\s]?\d{4}")
```

Usos:
- **Móvel** no card: pode **dispensar a aba** quando você só precisa de telefone (modo estrito).
- Ainda abra o detalhe quando faltar site/endereço, ou para a sonda de WhatsApp.

### 4.4 Esperas e seletores mais resilientes

```python
await page.wait_for_selector("h1", timeout=6000)
```

- Use `wait_for_selector` de **qualquer um** de vários seletores (`h1`, `[role="main"]`) com `asyncio.wait(FIRST_COMPLETED)`.
- Fallback do telefone: procurar `a[href^="tel:"]` e botões com `aria-label` contendo "Telefone"/"Phone".
- Registre cada falha com **qual campo faltou**, para saber qual seletor quebrou (seção 11).

### 4.5 Concorrência adaptativa

Em vez de 2 workers fixos: comece com 2; se `N` detalhes seguidos tiverem sucesso e latência baixa, suba para 3; se houver timeouts ou página vazia, desça para 1 e aplique backoff (seção 6).

---

## 5. Persistência (SQLite)

JSON com `relê o disco → altera → grava` não escala quando há milhares de lugares e vários filtros. SQLite é arquivo único, transacional e está na biblioteca padrão.

### 5.1 Esquema

```sql
PRAGMA journal_mode = WAL;

CREATE TABLE places_raw (                 -- cache de TUDO que foi raspado (pré-filtro)
  place_id    TEXT PRIMARY KEY,
  url         TEXT,
  nome        TEXT,
  lat REAL, lng REAL,
  nota REAL, aval INTEGER,
  categoria   TEXT,
  card_text   TEXT,
  first_seen  TEXT, last_seen TEXT
);

CREATE TABLE leads (
  hash        TEXT PRIMARY KEY,
  place_id    TEXT UNIQUE,
  nome TEXT, cidade TEXT, endereco TEXT,
  nota REAL, aval INTEGER, categoria TEXT, nivel_preco INTEGER,
  tel TEXT, tel_tipo TEXT, wpp_numero TEXT, wpp_status TEXT, wpp_fonte TEXT,
  site TEXT, site_dominio TEXT, url TEXT,
  score REAL, grupo_id TEXT,
  status TEXT DEFAULT 'novo',
  created_at TEXT, last_seen TEXT, last_detail_at TEXT
);
CREATE INDEX idx_leads_status ON leads(status);
CREATE INDEX idx_leads_cidade ON leads(cidade);
CREATE INDEX idx_leads_score  ON leads(score DESC);
CREATE INDEX idx_leads_grupo  ON leads(grupo_id);

CREATE TABLE captures (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT, finished_at TEXT,
  params_json TEXT, stats_json TEXT, stopped INTEGER
);

CREATE TABLE cell_runs (                  -- checkpoint e aprendizado
  capture_id INTEGER, term TEXT, cell_key TEXT,
  n_cards INTEGER, n_new INTEGER, exhausted INTEGER, capped INTEGER, error TEXT,
  PRIMARY KEY (capture_id, term, cell_key)
);

CREATE TABLE outreach (                   -- histórico comercial (seção 10)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_hash TEXT, channel TEXT, pacote TEXT, sent_at TEXT, resultado TEXT, obs TEXT
);
```

### 5.2 O que isso destrava

| Benefício | Como |
|---|---|
| **Refiltrar sem raspar** | Mudar `min_rating` de 4.5 para 4.3 = `SELECT` em `places_raw` |
| **Checkpoint/retomada** | `cell_runs` registra células feitas; ao reabrir, pule as que já têm linha |
| **Consultas da tela de Leads** | Filtros/ordenação por índice, não por varredura em memória |
| **Histórico de contatos** | Tabela `outreach` em vez de campos soltos |
| **Concorrência segura** | Transações no lugar de lock manual + `os.replace` |

### 5.3 Migração

1. Detectar `leads.json` no startup.
2. Importar para SQLite em uma transação, classificando telefones (seção 1) e calculando `grupo_id`.
3. Renomear o original para `leads.json.bak` (nunca apagar).

### 5.4 Checkpoint de captura

```python
def resume_plan(db, capture_id_prev):
    done = {(r.term, r.cell_key) for r in db.execute(
        "SELECT term, cell_key FROM cell_runs WHERE capture_id=? AND error IS NULL", (capture_id_prev,))}
    return done          # ao montar a fila, pule qualquer (term, cell.key) em `done`
```

Na UI: botão **"Retomar captação anterior"** quando a última foi interrompida.

---

## 6. Robustez e prevenção de bloqueio

> O objetivo aqui é **reduzir a chance de ser limitado** e **degradar com elegância** — não contornar CAPTCHA.

### 6.1 Detectar bloqueio de forma explícita

Hoje célula bloqueada e célula sem resultados são tratadas parecido ("sem resultados ou bloqueio"). Diferencie:

```python
async def detect_block(page) -> str | None:
    url = page.url
    if "/sorry/" in url or "consent.google" in url:
        return "captcha_ou_consent"
    text = (await page.inner_text("body"))[:3000].casefold()
    if any(s in text for s in ("tráfego incomum", "unusual traffic", "não sou um robô", "i'm not a robot")):
        return "captcha"
    return None
```

### 6.2 Disjuntor (circuit breaker) e backoff

```python
class Backoff:
    def __init__(self, base=20, cap=600):
        self.base, self.cap, self.fails = base, cap, 0
    def failure(self) -> float:
        self.fails += 1
        return min(self.cap, self.base * 2 ** (self.fails - 1)) * (0.8 + random.random() * 0.4)
    def success(self): self.fails = 0
```

Política:
- 1 bloqueio → pausa com backoff, reduz workers para 1, reinsere a célula na fila (não descarta).
- 3 bloqueios seguidos → **encerra a captação** com resumo parcial e mensagem clara: *"Google limitou as consultas. Tente novamente mais tarde ou use a Places API."*

### 6.3 Ritmo e padrão

- Pausa maior entre **consultas** (não só entre rolagens): 2–5 s com jitter.
- Limite de consultas por hora configurável (padrão conservador).
- Reaproveitar o contexto do navegador por sessão (já feito); não abrir/fechar Chromium a cada célula.
- Manter o bloqueio de imagem/mídia/fonte (`_install_blocker`) — reduz banda e tempo.

### 6.4 Falhas com contexto

Salve, além do screenshot final, um **HTML parcial** e o **URL** da célula que falhou em `debug/`. Hoje só há PNG em exceção fatal; falhas por célula somem sem diagnóstico.

### 6.5 Timeouts por etapa

| Etapa | Timeout sugerido | Ao estourar |
|---|---|---|
| `goto` célula | 30 s | 1 retry, depois `CellResult(error)` |
| Aparecer `div[role="feed"]` | 8 s | Verificar `detect_block`, verificar página de lugar único |
| Detalhe `h1` | 6 s | Manter card original, contar falha |
| Sonda de site | 8 s total | Seguir sem sonda |

---

## 7. Qualidade do lead

### 7.1 Categoria

Extrair a categoria do card/detalhe (ex.: "Pousada", "Hotel fazenda", "Hostel", "Restaurante") e aplicar listas:

```python
INCLUDE = {"pousada","hotel","resort","hotel fazenda","hotel boutique","chalé","spa","lodge","cabana","refúgio","bangalô"}
EXCLUDE = {"hostel","motel","camping","restaurante","bar","mirante","agência de viagens",
           "loja","padaria","cafeteria","parque","igreja"}

def category_ok(cat: str | None) -> bool:
    if not cat: return True                       # sem categoria: não descartar
    c = cat.casefold()
    if any(x in c for x in EXCLUDE): return False
    return any(x in c for x in INCLUDE) or True   # INCLUDE só pontua, não exclui
```

Novo motivo no funil: `categoria_excluida`. Termos como `vista` e `romântica` atraem restaurantes e mirantes; este filtro corta o ruído **antes** de abrir a aba.

### 7.2 Score de priorização

```python
import math

def lead_score(l: dict) -> float:
    s  = 25 * (l["nota"] - 4.0)                         # 4.0→0 ... 5.0→25
    s += 20 * min(math.log10(l["aval"] + 1) / 3.5, 1)   # saturação ~3000 avaliações
    s += 15 if l.get("wpp_status") == "confirmado_site" else \
         10 if l.get("wpp_status") == "provavel" else 2
    s += 10 if l.get("site") else 0
    s += 10 * min((l.get("nivel_preco") or 2) / 4, 1)
    s += 10 if any(w in l["nome"].casefold() for w in
                   ("boutique","spa","resort","fazenda","chalé","vila","villa","refúgio")) else 0
    s -= 15 if l.get("grupo_unidades", 1) > 3 else 0    # redes grandes: decisão centralizada
    return round(max(0, min(100, s)), 1)
```

Ordenar a tela de Leads por `score` por padrão; mostrar a nota como **faixa** (🔥 ≥ 75, ⭐ 55–74, • < 55).

### 7.3 Sinais extras de "alto padrão"

| Sinal | Fonte |
|---|---|
| Faixa de preço `$$$`/`$$$$` | Detalhe do Maps, quando exibida |
| Estrelas oficiais do hotel | Texto "Hotel de 4 estrelas" |
| Instagram no site | Link `instagram.com/<user>` → útil para Reels (seu produto) |
| Presença em Booking/Airbnb | Link no site/Maps |

O **Instagram** merece destaque: o seu serviço é conteúdo em vídeo; saber o perfil do lead permite personalizar a abordagem.

---

## 8. Geografia

### 8.1 Raio → polígono municipal

Um círculo de 30 km em Campos do Jordão invade Pindamonhangaba, Santo Antônio do Pinhal etc. Se o alvo é a cidade, isso vira `fora_raio` — mas **depois** de gastar busca e aba.

- Obter o limite do município pela API de malhas do IBGE (GeoJSON) ou Nominatim (`polygon_geojson=1`).
- Usar `shapely` (ou ponto-em-polígono simples) para:
  1. **descartar células** cuja caixa não intersecta o polígono antes de buscar;
  2. aplicar o corte final por polígono, não por haversine.

```python
from shapely.geometry import shape, box, Point

def cell_intersects(poly, cell) -> bool:
    dlat = (cell.size_km / 2) / 110.574
    dlng = (cell.size_km / 2) / km_per_deg_lng(cell.lat)
    return poly.intersects(box(cell.lng - dlng, cell.lat - dlat, cell.lng + dlng, cell.lat + dlat))
```

Oferecer na UI: **"Limitar ao município"** (padrão) vs **"Raio em km"**.

### 8.2 Geocoding fora do Maps

`_resolve_center` navega no Maps e lê URL/canonical/og:url (até 30 tentativas × 0,5 s). Alternativas mais estáveis e rápidas:
- **Nominatim** (respeite a política de uso: 1 req/s e `User-Agent` identificado) ou IBGE (centroide do município).
- Manter o geocoding do Maps como **fallback**.
- Cachear `location → (lat, lng, polígono)` em SQLite.

### 8.3 Múltiplas regiões

Aceitar lista de cidades (`Campos do Jordão; Gramado; Monte Verde`), compartilhando cache, dedupe e `TermStats` entre elas. O aprendizado por termo da primeira cidade acelera as seguintes.

### 8.4 Estimativa de cobertura na prévia

`estimate_cell_count` calcula em latitude 0. Use a latitude real quando o centro estiver em cache, e mostre na UI: *"~96 consultas · ~25 min · ~60 leads esperados"* com base em histórico de capturas anteriores (`captures.stats_json`).

---

## 9. Places API híbrida

Os maiores riscos do relatório (DOM volátil, CAPTCHA, ToS) desaparecem com a **Places API (New)**.

| Aspecto | Scraper atual | Places API |
|---|---|---|
| Estabilidade | Quebra com mudança de DOM | Contrato versionado |
| Bloqueio/CAPTCHA | Risco constante | Não se aplica (limites de cota) |
| Conformidade com ToS | Zona cinzenta | Uso previsto |
| Custo | Tempo + risco | Por requisição (verifique a tabela atual de preços e *field masks*) |
| Dados | Depende de seletores | `id`, `location`, `rating`, `userRatingCount`, `nationalPhoneNumber`, `websiteUri`, `types`, `priceLevel` |

### 9.1 Arquitetura sugerida

```
            ┌────────────────────┐
params ───▶ │ SourceRouter       │
            └───┬────────────┬───┘
                │            │
        ┌───────▼───┐   ┌────▼────────┐
        │ PlacesAPI │   │ MapsScraper │   (fallback / campos faltantes)
        └───────┬───┘   └────┬────────┘
                └─────┬──────┘
                 normalização → funil → SQLite
```

- Reaproveitar o **quadtree** e a lógica de saturação: cada célula vira um `locationRestriction` (retângulo) em Text Search / Nearby Search.
- Usar **field mask** mínimo (cobra por campo): peça só o que usa.
- O scraper vira **plano B** quando a cota acaba ou para campos que a API não entrega.
- Configuração da chave em `storage.py`, sem expor em log.

> Confirme limites, preços e termos atuais na documentação oficial do Google antes de decidir; eles mudam.

---

## 10. UI/UX e fluxo comercial

### 10.1 Tela de busca

| Melhoria | Detalhe |
|---|---|
| **Presets** | "Alto padrão", "Pousadas", "Hotéis fazenda" preenchem tipos/keywords/nota |
| **Estimativa antes de iniciar** | Consultas, tempo e leads esperados |
| **Modo WhatsApp** | Segmented button (seção 1) |
| **Retomar captação** | Se a última foi interrompida |
| **Funil visual** | Barras do funil (bruto → únicos → no raio → qualificados → com WhatsApp) |
| **Log filtrável** | Alternar "só avisos/erros" |

### 10.2 Tela de leads

- Ordenação padrão por **score**; coluna **WhatsApp** com ícone por `wpp_status` (✅ site, 🟢 provável, ⚠️ incerto).
- Filtros: score mínimo, `wpp_status`, categoria, "só com site", "só com Instagram", "ocultar redes".
- **Exportar CSV/XLSX** respeitando os filtros atuais.
- Ações em massa: marcar status, arquivar, copiar números.
- Mostrar **"N unidades"** quando houver `grupo_id` repetido.

### 10.3 Funil comercial (status do lead)

Substituir `novo / transferido` por um ciclo real:

```
novo → contatado → respondeu → proposta → fechado
                          ↘ sem_interesse | numero_invalido | nao_perturbe
```

- `numero_invalido` alimenta `wpp_status = "invalido"` (seção 1.5).
- `nao_perturbe` bloqueia novos contatos e é respeitado em re-captações (**importante para LGPD**, seção 12).
- Tabela `outreach` guarda quando, por qual pacote e com que resultado.

### 10.4 Mensagens

- Variáveis extras: `{primeiro_nome_contato}` (se achar no site), `{instagram}`, `{diferencial}`.
- **Variantes A/B** de template com contagem de resposta por variante.
- Pacote sugerido automaticamente por faixa de score/preço.
- Intervalo mínimo entre aberturas de `wa.me` e **limite diário** exibido na UI (evita o padrão de spam).

### 10.5 Integração com RD Station

Hoje é stub local (`mark_all_novo_as_transferido`). Para virar real:
- Criar/atualizar contato por **e-mail ou telefone** via API do RD Station (OAuth), mapeando `score`, `wpp_status`, `categoria`, `site` como campos customizados.
- Idempotência por `hash` do lead (guardar `rd_id` retornado).
- Marcar `transferido` **somente** após resposta 2xx; registrar falhas para reenvio.
- Confira a versão e os endpoints atuais da API deles na documentação oficial.

---

## 11. Testes e observabilidade

### 11.1 Testes unitários prioritários (`pytest`)

`search_strategy.py` é puro — ótimo ponto de partida.

```python
# tests/test_search_strategy.py
from app.services.search_strategy import generate_cells, Cell, haversine_km, zoom_for_cell

def test_cells_cover_circle():
    lat, lng, r = -22.7395, -45.5910, 30
    cells = generate_cells(lat, lng, r)
    # pontos na borda do círculo precisam cair dentro de alguma célula
    for bearing in range(0, 360, 15):
        p = point_at(lat, lng, r * 0.98, bearing)
        assert any(cell_contains(c, p) for c in cells)

def test_children_tile_parent():
    parent = Cell(-22.7395, -45.5910, 15.0, 0)
    kids = parent.children()
    assert len(kids) == 4 and all(k.size_km == 7.5 and k.depth == 1 for k in kids)

def test_zoom_increases_with_depth():
    assert zoom_for_cell(-22.7, 15) < zoom_for_cell(-22.7, 7.5) < zoom_for_cell(-22.7, 3.75)
```

Outras suítes:

| Suíte | Casos |
|---|---|
| `test_phone.py` | `classify_br_phone` (móvel, fixo, legado 8 dígitos, 0800, DDD inválido, `+55`, com `0`) |
| `test_parsers.py` | Tabela da seção 2.1; `_extract_place_id` com URLs reais |
| `test_filters.py` | `_discard_reason`, `apply_whatsapp_policy` nos 3 modos |
| `test_store.py` | `upsert`, dedupe por telefone/domínio, migração JSON→SQLite |
| `test_frontier.py` | Prioridade do heap, dedupe por `(term, cell.key)`, `YieldMonitor` |

### 11.2 Fixtures de HTML

Salve 5–10 páginas reais (lista de resultados, card único, detalhe, bloqueio, consentimento) em `tests/fixtures/` e rode `_parse_card`/`_read_detail` contra elas **sem rede**. Quando o Maps mudar o DOM, o teste que falha mostra exatamente qual seletor quebrou.

### 11.3 Telemetria local (JSONL)

Uma linha por consulta em `%APPDATA%/DroneLeads/telemetry/captacao-<ts>.jsonl`:

```json
{"t":"cell","term":"pousada","cell":"-22.7395,-45.591,15.0","cards":40,"new":38,"exhausted":false,"capped":true,"ms":18420,"blocked":null}
{"t":"detail","place_id":"0x..:0x..","ok":true,"missing":["site"],"ms":2310}
{"t":"yield","window_new_ratio":0.31}
```

Permite responder: **qual termo rende mais? quanto tempo gasta cada etapa? qual campo falha mais?** — base para ajustar parâmetros com dados, não com palpite.

### 11.4 Logging

Substituir `print`/logs soltos por `logging` com níveis e arquivo rotativo (`RotatingFileHandler`), mantendo os eventos de UI separados dos logs técnicos.

---

## 12. Conformidade

> Não substitui orientação jurídica; vale validar com um advogado.

| Tema | Ponto de atenção | Sugestão |
|---|---|---|
| **Google Maps ToS** | Raspagem automatizada é restrita pelos termos | Preferir Places API (seção 9); manter aviso claro na UI |
| **LGPD** | Dados de contato de pessoas jurídicas são menos sensíveis, mas telefone de sócio/proprietário pode ser dado pessoal | Registrar a base legal (legítimo interesse), guardar só o necessário, permitir exclusão |
| **Opt-out** | Quem pedir para não ser contatado precisa ser respeitado | Status `nao_perturbe` permanente, consultado antes de qualquer contato e em re-captações |
| **WhatsApp** | Envio em massa e abordagem fria geram denúncias e banimento | Contato manual com `wa.me` já é mais seguro; evite automação de envio; respeite limite diário; use a API oficial com *templates* aprovados se automatizar |
| **Retenção** | Dados antigos viram risco | Política de expurgo (ex.: leads sem interação > 12 meses) |

---

## 13. Estrutura de pastas proposta

A árvore atual mistura responsabilidades em `services/` e não tem testes. Sugestão incremental (não precisa migrar tudo de uma vez):

```
leadhunter/
 ┣ app/
 ┃ ┣ core/                      # lógica pura, sem I/O, sem UI, sem Playwright
 ┃ ┃ ┣ geometry.py              # Cell, haversine, zoom (ex-search_strategy)
 ┃ ┃ ┣ frontier.py              # PriorityFrontier, YieldMonitor, TermStats
 ┃ ┃ ┣ phone.py                 # classify_br_phone
 ┃ ┃ ┣ parsing.py               # regex de nota/avaliações/place_id/coords
 ┃ ┃ ┣ filters.py               # funil, políticas (nota, categoria, WhatsApp)
 ┃ ┃ ┗ scoring.py               # lead_score
 ┃ ┣ sources/
 ┃ ┃ ┣ base.py                  # interface Source
 ┃ ┃ ┣ maps_scraper.py          # Playwright
 ┃ ┃ ┗ places_api.py            # Places API
 ┃ ┣ services/
 ┃ ┃ ┣ capture.py               # orquestração (ex-capture do maps_scraper)
 ┃ ┃ ┣ whatsapp_probe.py
 ┃ ┃ ┣ geocoding.py             # Nominatim/IBGE + cache
 ┃ ┃ ┣ runner.py
 ┃ ┃ ┗ rd_station.py
 ┃ ┣ data/
 ┃ ┃ ┣ db.py                    # conexão SQLite, migrações
 ┃ ┃ ┣ leads_repo.py
 ┃ ┃ ┗ migrate_json.py
 ┃ ┣ screens/ …                 # igual
 ┃ ┗ main_window.py, theme.py, widgets.py, storage.py
 ┣ tests/
 ┃ ┣ fixtures/                  # HTML salvo
 ┃ ┗ test_*.py
 ┣ requirements.txt             # versões fixadas
 ┣ requirements-dev.txt         # pytest, ruff
 ┣ pyproject.toml               # ruff/pytest config
 ┣ .gitignore                   # __pycache__/, *.pyc, debug/, leads.json
 ┗ main.py
```

Higiene imediata:
- Adicionar `.gitignore` com `__pycache__/` e `*.pyc` (a árvore mostra `.pyc` do Python 3.13 junto do código).
- Fixar versões em `requirements.txt` (`playwright==x.y.z`) — o `>=` atual permite que um update quebre o scraper.
- `ruff` + `ruff format` para consistência.
- Type hints nos dicts trocando por `dataclass`/`TypedDict` (`Lead`, `Card`, `CaptureParams`) — reduz bugs de chave errada.

---

## 14. Roadmap por sprints

### Sprint 1 — Correções e filtro WhatsApp (1 semana)
- [x] Parser de avaliações com parênteses (2.1) + testes
- [x] `_extract_place_id` com par completo (2.2) + testes
- [x] Coordenadas do `href` (2.3)
- [x] `phone.py` + `classify_br_phone` (1.3) + migração dos leads atuais
- [x] Sonda de site para `wa.me` (1.4) e política de 3 modos (1.7)
- [x] Controle "WhatsApp" na UI, novos contadores no funil
- [x] `.gitignore`, versões fixadas, `pytest` inicial

### Sprint 2 — Menos custo por lead (1–2 semanas)
- [x] Pular detalhe de lugares conhecidos (4.1)
- [x] Saturação por novidade + `max_depth` (3.2)
- [x] `YieldMonitor` e parada global (3.4)
- [x] Rolagem com espera condicional (3.8)
- [x] Ordenação de candidatos por potencial (4.2)

### Sprint 3 — Base sólida (2 semanas)
- [x] SQLite + migração do JSON (5)
- [x] Cache `places_raw` e refiltragem sem raspagem
- [x] Checkpoint/retomada (`cell_runs`)
- [x] Telemetria JSONL (11.3)
- [x] Fixtures de HTML + testes de parser

### Sprint 4 — Inteligência de busca (1–2 semanas)
- [x] Busca em duas fases (3.1)
- [x] Heap de prioridade (3.3), `TermStats` (3.5), células frias (3.6)
- [x] Templates de termos e preset "Alto padrão" (3.7)
- [x] Categoria + score (7)
- [x] Sonda de relevância (< 30% hospedagem nos primeiros ~20 cards) + teto de rolagem (120 base / 60 combinados)
- [x] Modos com orçamento (Rápido ~40 / Padrão ~120 / Completo) + cache entre execuções (14 dias)
- [ ] Pipeline produtor/consumidor (enriquecer enquanto busca)

### Sprint 5 — Robustez e geografia (1–2 semanas)
- [x] `detect_block`, backoff, disjuntor, concorrência adaptativa (6)
- [ ] Polígono municipal + geocoding externo + cache (8)
- [ ] Estimativa de consultas/tempo na prévia

### Sprint 6 — Operação comercial e estratégia (2+ semanas)
- [ ] Funil comercial, `outreach`, `nao_perturbe` (10.3)
- [ ] Exportação, filtros avançados, agrupamento por rede (10.2)
- [ ] RD Station real (10.5)
- [ ] Prova de conceito da Places API como fonte (9)

---

### Métricas para saber se melhorou

| Métrica | Como medir | Meta inicial |
|---|---|---|
| Consultas por lead qualificado | `consultas / leads com WhatsApp` | −40% vs. hoje |
| Abas de detalhe por execução (re-execução) | contador em `done.stats` | −70% |
| % de leads com `wpp_status` ≥ provável | `COUNT` em `leads` | > 85% |
| Taxa de `avaliacoes_ausentes` | funil | < 3% (após fix do parser) |
| Taxa de bloqueio | `blocked` / consultas | < 1% |
| Tempo até 50 leads | telemetria | −30% |
| Cobertura (recall) | comparar com execução "força bruta" numa cidade de teste | ≥ 95% |

> **Dica de validação:** escolha uma cidade pequena, rode a versão atual em modo "força bruta" (todos os termos × todas as células, sem parada) e use o resultado como **gabarito**. Cada otimização de busca deve manter o recall ≥ 95% desse gabarito com bem menos consultas.