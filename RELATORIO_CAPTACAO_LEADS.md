# Relatório Técnico: Mecanismo de Busca e Captação de Leads

> Projeto: **Drone Hospitality Lead System** (`leadhunter`)
> Base: leitura integral do código-fonte (`app/services/*`, `app/screens/*`).
> Objetivo: documentar **como o sistema caça leads** no Google Maps, do formulário à persistência, com **exemplos reais** gerados a partir das próprias funções do projeto.

---

## Sumário

1. [Visão geral](#1-visão-geral)
2. [Arquitetura e fluxo de dados](#2-arquitetura-e-fluxo-de-dados)
3. [Entrada de parâmetros e geração de termos](#3-entrada-de-parâmetros-e-geração-de-termos)
4. [Geocodificação da região](#4-geocodificação-da-região)
5. [Cobertura geográfica com quadtree](#5-cobertura-geográfica-com-quadtree)
6. [Ciclo de raspagem por célula](#6-ciclo-de-raspagem-por-célula)
7. [Parsing e normalização](#7-parsing-e-normalização)
8. [Funil de filtragem](#8-funil-de-filtragem)
9. [Enriquecimento de detalhe](#9-enriquecimento-de-detalhe)
10. [Persistência e deduplicação](#10-persistência-e-deduplicação)
11. [Progresso, cancelamento e erros](#11-progresso-cancelamento-e-erros)
12. [Exemplo executado de ponta a ponta](#12-exemplo-executado-de-ponta-a-ponta)
13. [Pós-captação (UI)](#13-pós-captação-ui)
14. [Limitações e riscos](#14-limitações-e-riscos)
15. [Mapa de arquivos e símbolos](#15-mapa-de-arquivos-e-símbolos)

---

## 1. Visão geral

Aplicação **desktop** em Python (interface `customtkinter`) que capta **leads de hospedagem de alto padrão** a partir do **Google Maps**, automatizando o Chromium via **Playwright** em modo *headless*.

O sistema produz um lead enriquecido pronto para abordagem:

```json
{
  "nome": "Pousada Vale das Brumas",
  "cidade": "Campos do Jordão",
  "endereco": "Rua das Araucárias, 123 - Capivari, Campos do Jordão - SP",
  "nota": 4.7,
  "aval": 1200,
  "tel": "+5512987654321",
  "site": "https://pousadavaledasbrumas.com.br",
  "url": "https://www.google.com/maps/place/...",
  "place_id": "0x94cc0a...!1s...",
  "status": "novo"
}
```

Stack:

| Dependência | Versão | Papel |
|---|---|---|
| `customtkinter` | ≥ 5.2.2 | UI desktop |
| `playwright` | ≥ 1.40 | Automação do Chromium |

Ponto de entrada: `main.py` → `MainWindow().mainloop()`.

---

## 2. Arquitetura e fluxo de dados

Três camadas com fronteiras explícitas (a UI nunca importa Playwright; o scraper nunca importa Tkinter):

```
┌────────────────────┐   params (dict)     ┌──────────────────────────────┐
│  UI (Tk/Ctk)       │ ──────────────────▶ │  ScraperRunner               │
│  SearchScreen      │                     │  (thread própria + asyncio)  │
│  _CaptureModal     │ ◀──── queue.Queue ── │  Event(kind,payload)         │
└────────────────────┘      Event          └──────────────┬───────────────┘
                                                          │ capture()
                                          ┌───────────────▼───────────────┐
                                          │  maps_scraper (Playwright)    │
                                          │  geocode → células → scroll   │
                                          │  → extração JS → funil        │
                                          └───────┬───────────────┬───────┘
                                                  │               │
                            ┌─────────────────────▼──┐   ┌────────▼─────────────┐
                            │ search_strategy (puro) │   │ LeadStore (JSON)     │
                            │ células/zoom/haversine │   │ %APPDATA%/DroneLeads │
                            └────────────────────────┘   └──────────────────────┘
```

### 2.1 Por que uma thread separada

`app/services/runner.py:16` — `ScraperRunner` isola o loop assíncrono da thread do Tk:

```python
def _run(self, params):                 # roda na thread dedicada
    stats = asyncio.run(self._main(params))
    self.events.put(Event("done", stats))

async def _main(self, params):
    self._loop = asyncio.get_running_loop()
    self._stop = asyncio.Event()
    from app.services.maps_scraper import capture
    return await capture(params, self.events, self._stop)
```

Parada cooperativa *thread-safe* (`runner.py:47`):

```python
def stop(self):
    self._stop_requested = True
    loop, stop = self._loop, self._stop
    if loop and stop and not loop.is_closed():
        loop.call_soon_threadsafe(stop.set)   # seta o Event no loop correto
```

### 2.2 Contrato de eventos

`Event(kind, payload)` transita por `queue.Queue`. A UI drena a cada 120 ms (`search_screen.py:324`):

| `kind` | `payload` | Efeito na UI |
|---|---|---|
| `log` | `str` | Insere linha no log (mantém ≤ 200 linhas) |
| `progress` | `float 0..1` | Barra + percentual |
| `stats` | `dict` | Atualiza os 4 `StatCard` |
| `lead` | `dict` | Loga "Novo lead: ..." |
| `error` | `str` | Mostra tela de falha |
| `done` | `dict` | Monta resumo/funil |

Exemplo real de fluxo de eventos:

```text
log      → "Plano com 8 termo(s), raio de 30 km, para Campos do Jordão, SP."
progress → 0.01
log      → "Localizando a região: Campos do Jordão, SP."
log      → "Centro da região: -22.739500, -45.591000."
log      → "Centro em -22.739500,-45.591000; 21 célula(s) inicial(is) × 8 termo(s) = 168 busca(s)."
log      → "Busca 1 (fila 167): «pousada»."
log      → "Célula 15 km (nível 0) — «pousada» @ -22.73950,-45.59100: https://www.google.com/maps/search/pousada/@-22.739500,-45.591000,13z?hl=pt-BR"
log      → "40 resultado(s) na célula; 40 bruto(s) no total."
log      → "Célula saturada (40); subdividida em 4."
```

---

## 3. Entrada de parâmetros e geração de termos

`SearchScreen.collect_params()` (`search_screen.py:167`) monta o dicionário de execução:

```python
{
  "location": "Campos do Jordão, SP",
  "keywords": ["romântica", "vista"],
  "types": ["pousada", "hotel"],
  "radius_km": 30.0,
  "min_rating": 4.5,
  "min_reviews": 30,
}
```

### 3.1 `build_terms` — matriz de termos

`search_plan.py:41` gera, nesta ordem: tipos isolados → keywords isoladas → produto cartesiano. Exemplo executado:

```python
build_terms(["romântica", "vista"], ["pousada", "hotel"])
# → ['pousada', 'hotel', 'romântica', 'vista',
#    'pousada romântica', 'pousada vista',
#    'hotel romântica', 'hotel vista']
```

`dedupe_terms` normaliza espaços e deduplica por `casefold`, preservando a primeira grafia. O **custo combinatório** é:

```
termos = |tipos| + |keywords| + (|tipos| × |keywords|)   (menos colisões)
```

Com 2 tipos e 2 keywords → **8 termos**. É esse `len(terms)` que multiplica as células.

### 3.2 URLs de consulta textual (prévia)

`search_url` (`search_plan.py:36`) une termo + localização e percent-encoda:

```python
search_url("pousada", "Campos do Jordão, SP")
# → https://www.google.com/maps/search/pousada%20Campos%20do%20Jord%C3%A3o%2C%20SP?hl=pt-BR
```

> A execução real **não** usa essa URL textual: ela usa URLs por **célula geográfica** (seção 5.3), com o centro já enquadrado.

---

## 4. Geocodificação da região

`_resolve_center` (`maps_scraper.py:358`) converte o texto da localização em `(lat, lng)` usando o próprio Maps como geocoder:

1. `goto("https://www.google.com/maps/search/<location>?hl=pt-BR")`, `domcontentloaded`;
2. `_handle_consent` clica em "Aceitar tudo"/"Accept all" se presente;
3. por até 30 tentativas (0,5 s), tenta `_center_from_page` que lê, em ordem:
   - `page.url` e `window.location.href`;
   - `<link rel="canonical" href>`;
   - `<meta property="og:url" content>`;
4. em cada string aplica `parse_place_coords` (`search_strategy.py:141`).

### 4.1 Regex de coordenadas

```python
_RE_PLACE_COORD = re.compile(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)")
_RE_URL_CENTER  = re.compile(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")
```

Exemplos de entrada → saída:

| URL | Captura | Resultado |
|---|---|---|
| `...!3d-22.7395!4d-45.5910...` | grupo 1/2 | `(-22.7395, -45.5910)` |
| `.../@-22.75,-45.60,13z` | `@lat,lng` | `(-22.75, -45.60)` |
| `.../place/Foo` | nenhum | `(None, None)` |

`!3d/!4d` tem prioridade porque representa a coordenada **do lugar**; `@lat,lng` é o **centro do mapa**.

---

## 5. Cobertura geográfica com quadtree

O módulo `search_strategy.py` é **puro** (sem Playwright) — geometria testável.

### 5.1 Constantes e conversões

```python
KM_PER_DEG_LAT = 110.574
SATURATION     = 40
DEFAULT_RADIUS_KM = 30.0
```

```python
def km_per_deg_lng(lat):
    return 111.320 * max(abs(cos(radians(lat))), 1e-6)  # longitude encolhe com a latitude
```

`haversine_km` mede a distância real entre dois pontos:

```python
haversine_km(-22.7395, -45.5910, -22.75, -45.60)  # → 1.488 km
```

### 5.2 Célula inicial e grade

```python
def initial_cell_km(radius_km):
    return min(max(radius_km / 2, 4.0), 25.0)
```

Para `radius = 30 km` → `cell_km = 15.0`. `generate_cells` (`search_strategy.py:94`):

```python
n = ceil(radius / cell_km)                    # 30/15 → n = 2
for i, j in [-2..2]:
    clat = lat + (i*cell_km)/110.574
    clng = lng + (j*cell_km)/km_per_deg_lng(lat)
    if haversine_km(lat,lng,clat,clng) <= radius + cell_km*0.7071:  # + meia diagonal
        cells.append(Cell(clat, clng, cell_km))
cells.sort(key=lambda c: haversine_km(lat,lng,c.lat,c.lng))        # miolo primeiro
```

**Execução real** (centro Campos do Jordão `-22.7395, -45.5910`, 30 km):

```text
initial_cell_km(30) = 15.0
nº de células        = 21

[(-22.7395, -45.5910, 15.0, depth=0),   # centro
 (-22.7395, -45.7371, 15.0, depth=0),   # oeste
 (-22.7395, -45.4449, 15.0, depth=0),   # leste
 (-22.8752, -45.5910, 15.0, depth=0),   # sul
 (-22.6038, -45.5910, 15.0, depth=0)]   # norte
```

`estimate_cell_count(30)` retorna **21** (usado na prévia da UI, calculado em lat 0).

### 5.3 URL por célula e zoom

`cell_search_url` (`search_strategy.py:124`) enquadra a busca no centro da célula; `zoom_for_cell` escolhe o zoom para a célula ocupar ~900 px:

```python
width_m = size_km*1000*1.1
zoom = log2(156543.03392 * cos(lat) * map_px / width_m)
zoom = clamp(round(zoom), 9, 18)
```

Exemplos reais (centro `-22.7395,-45.5910`):

| Célula | Profundidade | Zoom | URL gerada |
|---|---|---|---|
| 15 km | 0 | 13 | `.../search/pousada/@-22.739500,-45.591000,13z?hl=pt-BR` |
| 7,5 km | 1 | 14 | `.../search/pousada%20romantica/@-22.739500,-45.591000,14z?hl=pt-BR` |
| 3,75 km | 2 | 15 | `.../search/pousada%20romantica/@-22.739500,-45.591000,15z?hl=pt-BR` |

> Regra prática: **cada subdivisão dobra o zoom** (13 → 14 → 15), forçando o Maps a revelar resultados que a célula maior não entregava.

### 5.4 Subdivisão em 4 (quadtree)

`Cell.children()` (`search_strategy.py:53`):

```python
offset = size_km / 4
for sy in (-1, 1):
    for sx in (-1, 1):
        Cell(lat + sy*offset/110.574,
             lng + sx*offset/km_per_deg_lng(lat),
             size_km/2, depth+1)
```

Saída real para a célula central de 15 km:

```python
[(-22.7734, -45.6275, 7.5, depth=1),
 (-22.7734, -45.5545, 7.5, depth=1),
 (-22.7056, -45.6275, 7.5, depth=1),
 (-22.7056, -45.5545, 7.5, depth=1)]
```

### 5.5 Critério de saturação e BFS

`_scroll_until_stable` devolve `(exhausted, capped)`. A célula é subdividida **somente** quando há mais resultados que o Maps não entrega de uma vez (`maps_scraper.py:773`):

```python
saturated = (not result.exhausted) and (result.capped or len(result.cards) >= SATURATION)
if saturated:
    for child in query.cell.children():
        queue.append(CellQuery(term=query.term, cell=child,
                               url=cell_search_url(query.term, child)))
```

| `exhausted` | `capped` | Interpretação | Ação |
|---|---|---|---|
| `True` | `False` | Fim real ou feed estável | Conclui a célula |
| `False` | `True` | Bateu 40 rodadas ainda crescendo | **Subdivide** |
| `False` | `False` | Muitos cards (≥40) sem estabilizar | **Subdivide** |

A fila é um `deque` (BFS) deduplicado por `(term.casefold(), cell.key)`, onde `cell.key = (round(lat,4), round(lng,4), round(size_km,2))` (`maps_scraper.py:721`).

---

## 6. Ciclo de raspagem por célula

`_scrape_cell` (`maps_scraper.py:418`):

```python
await page.goto(query.url, wait_until="domcontentloaded")
await _handle_consent(page, events)
feed = page.locator('div[role="feed"]').first
if not feed visível:
    card = await _single_result_card(page)   # caso "pousada exata" → página de lugar
    ...
exhausted, capped = await _scroll_until_stable(page, stop, events)
cards = await _extract_cards(page)
```

### 6.1 Rolagem humanizada até estabilizar

`_scroll_until_stable` (`maps_scraper.py:266`), parâmetros `max_rounds=40`, `stable_rounds=3`:

```python
for round_index in range(max_rounds):
    before = count('a[href*="/maps/place/"]')
    await feed.hover()
    await page.mouse.wheel(0, random.randint(1800, 2800))   # passo aleatório
    await asyncio.sleep(random.uniform(0.5, 1.1))           # pausa aleatória
    after  = count('a[href*="/maps/place/"]')
    stable = 0 if after > before else stable + 1
    if any(marker in feed_text for marker in END_TEXTS):
        return True, False          # fim real
    if stable >= 3:
        return True, False          # feed estabilizou
return False, True                  # capped: ainda crescendo
```

Marcadores de fim (`maps_scraper.py:49`):

```text
"chegou ao final da lista", "fim da lista", "end of the list",
"não há mais resultados", "no more results"
```

### 6.2 Extração via JavaScript injetado

`_CARD_JS` (`maps_scraper.py:71`) roda no contexto da página:

```javascript
const feeds = [...document.querySelectorAll('div[role="feed"]')];
const root  = feeds.at(-1);                       // último feed ativo
const anchors = [...root.querySelectorAll('a[href*="/maps/place/"]')];
// dedupe por href; nome via aria-label/innerText
// sobe até 6 níveis para achar o card (texto com nome + /\d[.,]\d/)
// procura aria-label com "estrela|star|avalia|review"
return [{name, href, label, text: cardText.slice(0, 800)}];
```

Cada item retornado é convertido por `_parse_card` (`maps_scraper.py:180`).

---

## 7. Parsing e normalização

### 7.1 Regex de nota e avaliações (`maps_scraper.py:65`)

```python
RATING_RE = re.compile(r"(\d[.,]\d)\s*(?:estrelas?|stars?)", re.I)
REVIEWS_RE = re.compile(r"([\d.,]+)\s*(mil|k)?\s*(?:avalia[çc][õo]es|coment[áa]rios|reviews?)", re.I)
```

Exemplos executados:

| Entrada | `nota` | `aval` | Explicação |
|---|---|---|---|
| `"4,7 estrelas 1,2 mil avaliações"` | `4.7` | `1200` | `mil` × 1000 |
| `"4.9 (2.3 mil)"` | `4.9` | `0`¹ | parênteses com "mil" não casam no fallback numérico |
| `"3,2k reviews"` | `0`² | `3200` | `k` × 1000 |

¹ O fallback `\(([\d.,]+)\)` exige somente dígitos/vírgula/ponto entre parênteses; `"2.3 mil"` contém espaço e letras, então **não** casa — resultado real `(4.9, 0)`. Isso mostra por que convém validar esses formatos ao vivo. ² `nota` só é lida se houver "estrelas/stars" (ou o fallback `3–5`); `"reviews"` sozinho fornece apenas a contagem.

> `_to_float` troca vírgula por ponto; `_to_int` remove não-dígitos.

### 7.2 Outros parsers

| Função | Exemplo | Saída |
|---|---|---|
| `_extract_place_id` | `...!1s0x94cc0a!8m2...` | `0x94cc0a` |
| `_extract_cidade` | `"Rua A, 123 - Centro, Campos do Jordão - SP, 12460-000"` | `"Campos do Jordão"` |
| `_clean_name` | `"Pousada Vale · Hotel"` | `"Pousada Vale"` |

---

## 8. Funil de filtragem

Executado em `capture` após coletar todas as células (`maps_scraper.py:814`).

### 8.1 Deduplicação

```python
def _dedupe_cards(cards):
    key = card.get("place_id") or card.get("url")   # place_id tem prioridade
```

O mesmo lugar aparece em várias células/termos; aqui ele é reduzido a um único registro.

### 8.2 Corte geográfico

```python
distance = haversine_km(center[0], center[1], lat, lng)
if distance > radius_km:
    discarded["fora_raio"] += 1      # descarta
# sem lat/lng → mantém, conta em cells["no_coords"]
```

### 8.3 Motivos de descarte (`_discard_reason`, linha 214)

| Motivo | Regra | Exemplo |
|---|---|---|
| `nota_ausente` | `nota <= 0` | card sem nota |
| `avaliacoes_ausentes` | `aval <= 0` | card sem contagem |
| `nota_baixa` | `nota < min_rating` | `4.2 < 4.5` → `'nota_baixa'` |
| `avaliacoes_baixas` | `aval < min_reviews` | `12 < 30` |

Execução real:

```python
_discard_reason({"nota": 4.2, "aval": 50}, min_rating=4.5, min_reviews=30)
# → 'nota_baixa'
```

O pré-filtro só roda quando o card **já tem** nota e avaliações; caso contrário vira candidato para o enriquecimento.

### 8.4 Funil na UI

`_funnel_text` (`search_screen.py:409`) traduz os contadores:

```text
Resultados brutos: 412  •  Únicos: 87  •  Descartados: 61
  •  nota baixa: 30  •  sem avaliações: 12  •  fora do raio: 15  •  avaliações baixas: 4
Sem coordenadas (mantidos): 3
Falhas ao abrir detalhe: 1
```

---

## 9. Enriquecimento de detalhe

`_enrich` (`maps_scraper.py:534`) abre **uma nova aba** por candidato:

```python
page = await context.new_page()
await page.goto(card["url"], wait_until="domcontentloaded")
await page.wait_for_selector("h1", timeout=6000)
detail = await _read_detail(page)
merged = {**card, **{k: v for k, v in detail.items() if v not in (None, "", 0, 0.0)}}
```

Seletores (`maps_scraper.py:32`):

| Campo | Seletor | Extração |
|---|---|---|
| Nome | `h1` | `inner_text()` |
| Nota/avaliações | `div.F7nice` / `[aria-label*="estrelas"]` | `_parse_rating_reviews` |
| Telefone | `[data-item-id^="phone:tel:"]` | `aria-label` (`Telefone:`) ou `data-item-id` (`phone:tel:`) |
| Site | `a[data-item-id="authority"]` | `href` |
| Endereço | `button[data-item-id="address"]` | `aria-label` após `:` |

Concorrência com **2 workers** (`maps_scraper.py:866`):

```python
work = asyncio.Queue()
for card in candidates: work.put_nowait(card)

async def worker():
    while not stop.is_set():
        try: card = work.get_nowait()
        except asyncio.QueueEmpty: return
        results.append(await _enrich(context, card, events, stop))

await asyncio.gather(*(asyncio.create_task(worker()) for _ in range(2)))
```

> Dois workers equilibram velocidade e risco de bloqueio (poucas abas simultâneas).

---

## 10. Persistência e deduplicação

`app/services/leads_store.py` — JSON local com escrita atômica e lock de processo.

- Caminho: `%APPDATA%/DroneLeads/leads.json` (`data_dir()`; fallback `~/.config`).
- Estrutura:

```json
{
  "version": 1,
  "leads": { "1eb331ee9522": { "nome": "...", "nota": 4.7, "status": "novo", "...": "..." } },
  "captures": [ { "finished_at": "…", "params": {...}, "stats": {...} } ]
}
```

### 10.1 Hash determinístico (`leads_store.py:61`)

```python
raw = f"place:{place_id}"          # 1º
   or f"phone:{E164}"              # 2º
   or f"url:{url}"                 # 3º
   or f"name:{nome_normalizado}"   # 4º
hash = sha256(raw).hexdigest()[:12]
```

Exemplos executados:

```python
lead_hash({"place_id": "0x94cc0a123:0xabc"})  # → '1eb331ee9522'
lead_hash({"tel": "+5512987654321"})          # → '9c09ebf25fff'
```

### 10.2 Telefone E.164 (`to_e164_br`)

```python
to_e164_br("(12) 98765-4321")   # → '+5512987654321'
to_e164_br("+55 12 98765-4321") # → '+5512987654321'
```

Regras: remove não-dígitos; remove `0` inicial em 11–12 dígitos; mantém `55` quando 12–13 dígitos; caso contrário prefixa `+55` em 10–11 dígitos.

### 10.3 `upsert` (`leads_store.py:171`)

| Situação | Efeito |
|---|---|
| Hash **inexistente** | Insere com `created_at`, `last_seen`, `status="novo"` → retorna `("new", hash)` |
| Hash **existente** | Atualiza `last_seen`, `nota`/`aval`; preenche campos vazios (tel, site, endereço, cidade, url, place_id, nome) → retorna `("duplicate", hash)` |

Antes de gravar, `_load_raw()` **relê o disco** (evita sobrescrever concorrência) e `_save_locked()` grava `.tmp` + `os.replace` (atômico).

### 10.4 Histórico

`record_capture(params, stats)` mantém as **50 últimas** capturas com params e funil.

### 10.5 WhatsApp

`whatsapp_link` (`leads_store.py:84`) gera `https://wa.me/<digits>?text=<urlencoded>`:

```python
whatsapp_link("+5512987654321", "Ola!")  # → https://wa.me/5512987654321?text=Ola%21
```

---

## 11. Progresso, cancelamento e erros

### 11.1 Curva de progresso

| Faixa | Cálculo | Fonte |
|---|---|---|
| 0,0 → 0,6 | `0.6 * executadas / (executadas + fila)` | `maps_scraper.py:803` |
| 0,6 → 0,99 | `0.6 + 0.4 * processados / total_candidatos` | `maps_scraper.py:884` |
| 1,0 | fim | `maps_scraper.py:912` |

### 11.2 Cancelamento

`stop.is_set()` é checado na rolagem, entre células e entre itens de detalhe. Ao parar: esvazia o que já tem, persiste leads, `stopped=True`, e a UI mostra **"Captação interrompida"** com resumo parcial.

### 11.3 Tolerância a falhas

| Falha | Tratamento |
|---|---|
| Célula | `CellResult(error=...)`, segue para a próxima |
| Detalhe | `detail_failed += 1`, mantém card original |
| Exceção fatal | `_save_debug` → `%APPDATA%/DroneLeads/debug/captacao-<ts>.png` |
| Playwright ausente | mensagem pedindo `pip install -r requirements.txt` + `playwright install chromium` |

### 11.4 Contexto do navegador (`maps_scraper.py:679`)

```python
browser = await playwright.chromium.launch(headless=True)
context = await browser.new_context(
    locale="pt-BR", timezone_id="America/Sao_Paulo",
    viewport={"width": 1366, "height": 900},
    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) ... Chrome/124.0.0.0 ...")
context.set_default_timeout(15000)
context.set_default_navigation_timeout(30000)
await _install_blocker(context)   # aborta image/media/font
```

---

## 12. Exemplo executado de ponta a ponta

Entrada:

```python
params = {
  "location": "Campos do Jordão, SP",
  "types": ["pousada", "hotel"],
  "keywords": ["romântica", "vista"],
  "radius_km": 30,
  "min_rating": 4.5,
  "min_reviews": 30,
}
```

### Passo 1 — termos

```text
8 termos: pousada, hotel, romântica, vista,
          pousada romântica, pousada vista, hotel romântica, hotel vista
```

### Passo 2 — geocode

```text
centro = (-22.739500, -45.591000)
```

### Passo 3 — plano de células

```text
célula inicial = 15 km   (min(max(30/2,4),25))
células        = 21
consultas      = 21 × 8 = 168 buscas iniciais
```

Exemplo de consulta inicial:

```json
{
  "term": "pousada",
  "url": "https://www.google.com/maps/search/pousada/@-22.739500,-45.591000,13z?hl=pt-BR",
  "cell": { "lat": -22.7395, "lng": -45.591, "size_km": 15.0, "depth": 0 }
}
```

### Passo 4 — BFS com subdivisão

```text
Célula 15 km «pousada» → 40 cards, capped=True → subdivide em 4 (7.5 km, zoom 14)
Cada filho 7.5 km «pousada» → se saturar novamente → 4 netos (3.75 km, zoom 15)
```

### Passo 5 — funil (valores ilustrativos)

```text
found_raw = 412   → dedupe por place_id → 87 únicos
fora_raio = 15    → 72 dentro do raio
pré-filtro: nota_baixa=30, avaliacoes_ausentes=12 → 30 candidatos
detalhe: 2 falhas → 28 aprovados
upsert: new=21, duplicate=7
```

### Passo 6 — persistência

```json
{
  "1eb331ee9522": {
    "nome": "Pousada Vale das Brumas",
    "cidade": "Campos do Jordão",
    "nota": 4.7,
    "aval": 1200,
    "tel": "+5512987654321",
    "status": "novo",
    "created_at": "2026-12-03T14:22:05+00:00",
    "last_seen": "2026-12-03T14:22:05+00:00"
  }
}
```

### Passo 7 — evento final

```json
{
  "kind": "done",
  "payload": {
    "found": 72, "found_raw": 412,
    "new": 21, "duplicates": 7,
    "discarded": {"nota_baixa": 30, "avaliacoes_ausentes": 12, "fora_raio": 15,
                   "avaliacoes_baixas": 4, "nota_ausente": 3},
    "cells": {"initial": 21, "executed": 47, "subdivided": 9, "no_coords": 3},
    "stopped": false
  }
}
```

---

## 13. Pós-captação (UI)

### Leads (`leads_screen.py`)

- Filtros por texto (nome/cidade), cidade e status (`novo`/`transferido`).
- Colunas: Estabelecimento, Cidade, Nota, Aval., Telefone, Hash, Status, Ação.
- **WhatsApp** por linha: `wa.me` com saudação; desabilitado sem telefone.
- **"Transferir novos para o RD Station"**: hoje é **stub local** — `mark_all_novo_as_transferido()` apenas muda o status (`leads_store.py:204`), sem chamada ao CRM.

### Mensagens (`messages_screen.py`)

Template com `{nome}`, `{cidade}`, `{pacote}`, `{preco}`, prévia e link de WhatsApp. Pacotes: Reels Express (R$ 450–600), Imersão Pousada (R$ 850–1.200), Combo Master (R$ 1.500–2.200).

---

## 14. Limitações e riscos

| Risco | Impacto | Mitigação atual |
|---|---|---|
| **DOM volátil do Maps** | Seletores podem quebrar | `SELECTORS` centralizados + fallbacks + validação ao vivo |
| **CAPTCHA / bloqueio** | Célula retorna vazia | Detecta `"sem resultados ou bloqueio"`; **não** resolve CAPTCHA |
| **ToS do Google** | Risco de uso indevido | Aviso no docstring do módulo |
| **Rede/latência** | Menor cobertura | Timeouts e tolerância por célula |
| **Sem testes automatizados** | Regressões silenciosas | `search_strategy.py` é puro — ponto ideal para começar |
| **CRM simulado** | Transferência não real | Stub local (status) |
| **Prévia aproximada** | Contagem em lat 0 | `estimate_cell_count` é estimativa |
| **Volume combinatório** | `células × termos` pode explodir | Célula inicial grossa + subdivisão só onde satura |

---

## 15. Mapa de arquivos e símbolos

| Arquivo | Símbolos-chave |
|---|---|
| `main.py` | `main()` |
| `app/main_window.py` | `MainWindow`, navegação |
| `app/screens/search_screen.py` | `SearchScreen.collect_params`, `_update_plan`, `_CaptureModal` |
| `app/screens/leads_screen.py` | `LeadsScreen._visible_leads`, `_on_whatsapp` |
| `app/screens/messages_screen.py` | `PACKAGES`, `DEFAULT_TEMPLATE` |
| `app/services/search_plan.py` | `build_terms`, `build_query_plan`, `search_url` |
| `app/services/search_strategy.py` | `Cell`, `generate_cells`, `Cell.children`, `zoom_for_cell`, `cell_search_url`, `haversine_km`, `parse_place_coords` |
| `app/services/maps_scraper.py` | `capture`, `_resolve_center`, `_scroll_until_stable`, `_CARD_JS`, `_parse_card`, `_discard_reason`, `_enrich` |
| `app/services/runner.py` | `Event`, `ScraperRunner` |
| `app/services/leads_store.py` | `LeadStore`, `lead_hash`, `to_e164_br`, `whatsapp_link` |
| `app/widgets.py`, `app/theme.py`, `app/storage.py` | componentes, tema, preferências |

### Âncoras de código

- `maps_scraper.py:578` — `capture` (orquestração)
- `maps_scraper.py:266` — `_scroll_until_stable`
- `maps_scraper.py:71` — `_CARD_JS`
- `maps_scraper.py:214` — `_discard_reason`
- `maps_scraper.py:534` — `_enrich`
- `maps_scraper.py:773` — critério de saturação/subdivisão
- `search_strategy.py:42` — `Cell`
- `search_strategy.py:94` — `generate_cells`
- `search_strategy.py:124` — `cell_search_url`
- `leads_store.py:61` — `lead_hash`
- `leads_store.py:171` — `upsert`
- `runner.py:16` — `ScraperRunner`
