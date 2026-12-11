# Relatório de Performance — Meta Ads

Pipeline periódico que **coleta métricas de anúncios na Graph API da Meta, classifica os criativos, monta um PDF executivo com ReportLab e entrega o relatório como rascunho no Gmail**. A análise é determinística: as regras calculam Hook, Hold e Payoff; o JEV v2 só ajuda a preencher tags ausentes do criativo.

```text
┌──────────────┐   ┌───────────────────┐   ┌────────────────────────┐   ┌───────────┐   ┌─────────┐
│ 1 COLETA     │→ │ 2 SNAPSHOT        │→ │ 3 CLASSIFICAÇÃO        │→ │ 4 PDF     │→ │ 5 GMAIL │
│ Graph API    │   │ bruto imutável    │   │ regras + JEV v2        │   │ ReportLab │   │ draft   │
│ Meta Ads     │   │ por período       │   │ manual > cache > JEV   │   │ A4        │   │ anexo   │
└──────────────┘   └───────────────────┘   └────────────────────────┘   └───────────┘   └─────────┘
meta_ads_extractor.py                       ads_classifier.py + classifier_jev.py      pdf_builder.py + pdf_template.py   gmail_sender.py
```

- **Fonte única de configuração:** `config.yaml` (conta, período, taxonomia, limiares, e-mail).
- **Mapeamento manual autoritativo:** `criativos.yaml` define formato, ângulo, hook, tema e conceito por `creative_id`, `ad_id` ou nome. O JEV só preenche o que faltar.
- **Snapshot imutável:** cada período é salvo em `data/snapshots/{desde}_{ate}/bruto.json` e reutilizado em reexecuções — sem gastar API duas vezes.
- **Nenhuma métrica é inventada:** campos ausentes viram `—` ou “Inconclusivo”, com o motivo registrado no snapshot.

---

## 1. Pré-requisitos

| Item | Para quê | Onde conseguir |
|---|---|---|
| **Python 3.10+** | rodar o projeto | `py -3.10 --version` |
| **Token da Meta Graph API** | ler anúncios e insights | App no Meta for Developers com permissão `ads_read`; token de System User ou usuário com acesso à conta |
| **ID da conta de anúncios** | recorte dos dados | começa com `act_` (ex.: `act_1234567890`) |
| **OpenRouter (opcional)** | classificação JEV dos criativos | https://openrouter.ai/settings/keys |
| **Conta Google (opcional)** | rascunho/envio no Gmail | a conta que vai receber o relatório |

O fluxo mínimo funciona **sem OpenRouter e sem Gmail**: `--no-jev --no-email` gera o PDF usando apenas o mapeamento manual e a taxonomia disponível.

Arquivos locais que **nunca** vão para o Git (ver `.gitignore`):

| Arquivo | Origem | Papel |
|---|---|---|
| `client_secret.json` | Google Cloud Console | credencial OAuth do Gmail |
| `gmail_token.json` | gerado no 1º consentimento | token com refresh automático |
| `output/` | execuções | PDFs, JSONs e QA |
| `data/` | execuções | snapshots, cache e contador de edição |

---

## 2. Setup

```powershell
cd pipeline_ri
py -3.10 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2.1 Variáveis de ambiente

```powershell
# Token da Meta (obrigatório no fluxo online)
$env:META_ACCESS_TOKEN = "EAAG..."

# Opcional: classificação JEV
$env:OPENROUTER_API_KEY = "sk-or-v1-..."

# Opcional: destino do e-mail (alternativa a config.email.destino)
$env:EMAIL_DESTINO = "seu@gmail.com"
```

Para tornar permanente, use `setx NOME "valor"` e abra um terminal novo. **Nunca** coloque tokens no `config.yaml`, no `criativos.yaml` ou em arquivos versionados.

### 2.2 Configurar a conta Meta

No `config.yaml`:

```yaml
meta:
  api_version: "v23.0"
  conta_id: "act_1234567890"     # troque act_SUBSTITUA pelo ID real
  conta_nome: "Conta de Performance"
  moeda: "BRL"
  moeda_simbolo: "R$"
  resultado_acoes:               # primeiro tipo presente vence
    - "offsite_conversion.fb_pixel_purchase"
    - "purchase"
    - "omni_purchase"
    - "lead"
    - "complete_registration"
    - "onsite_conversion.lead_grouped"
```

- O token precisa ler a conta informada. Erros `401`/`403` normalmente indicam token inválido, expirado ou sem `ads_read`.
- `resultado_acoes` define o que conta como “resultado” em cada anúncio. Ajuste a ordem ao objetivo da conta (compra, lead, cadastro etc.).
- `valor_acoes` define de onde sai o valor de compra usado no ROAS.
- `auth: bearer` envia o token no cabeçalho; `auth: param` envia na query string.
- `limite_pagina`, `max_tentativas`, `backoff_base_seg` e `timeout_seg` controlam paginação e retry.

### 2.3 Validar os campos reais da API

```powershell
.venv\Scripts\python.exe main.py --verificar-campos
```

O comando faz uma chamada mínima e lista os campos efetivamente retornados pela conta para anúncios e insights. Use-o antes do primeiro run real: nomes de ações e campos de vídeo podem variar por conta/versão da API.

> Essa validação ainda **não foi executada** neste ambiente porque exige um token e uma conta reais. O fluxo está implementado e é o primeiro passo recomendado no deploy.

### 2.4 Configurar o Gmail (opcional)

1. No Google Cloud Console, habilite a **Gmail API**.
2. Crie uma credencial OAuth (aplicativo Desktop é o caminho mais simples) e salve o JSON como `client_secret.json` na raiz.
3. Cadastre o Gmail de destino como usuário de teste, se o app estiver em “Testing”.
4. Na primeira execução, autorize no navegador; o `gmail_token.json` é criado.

No `config.yaml`:

```yaml
email:
  destino: ""                 # prefira EMAIL_DESTINO
  modo: draft                 # draft (rascunho) | send (envia direto)
  client_secret: "client_secret.json"
  arquivo_credenciais: "gmail_token.json"
```

O assunto é sempre:

```text
Relatório de Performance — Meta Ads — {período}
```

O modo padrão é **`draft`**. `send` só envia se estiver explícito no config ou no código; os testes nunca criam rascunho nem enviam e-mail real.

---

## 3. Uso

```powershell
# Fluxo completo: coleta, classifica, gera PDF e cria rascunho
.venv\Scripts\python.exe main.py

# Gera o PDF sem tocar no Gmail
.venv\Scripts\python.exe main.py --no-email

# Coleta e salva o snapshot bruto; não gera PDF nem e-mail
.venv\Scripts\python.exe main.py --dry-run

# Renderiza offline a partir de um snapshot (bruto ou final)
.venv\Scripts\python.exe main.py --snapshot output/qa/snapshot_teste.json --no-email

# Reenvia o último PDF gerado (teste de OAuth/entrega)
.venv\Scripts\python.exe main.py --email-only

# Período explícito ou janela diferente
.venv\Scripts\python.exe main.py --desde 2026-11-01 --ate 2026-11-07
.venv\Scripts\python.exe main.py --periodo-dias 14

# Relatório sem comparação com o período anterior
.venv\Scripts\python.exe main.py --sem-periodo-anterior

# Não chama OpenRouter; usa apenas mapeamento manual + “outro”
.venv\Scripts\python.exe main.py --no-jev

# Config alternativo
.venv\Scripts\python.exe main.py --config config.teste.yaml
```

### Como o período é calculado

- Padrão: **7 dias terminando ontem** (último dia completo), no fuso `America/Sao_Paulo`.
- `--desde`/`--ate` sobrepõem a janela; `--periodo-dias` sobrepõe `periodo.dias`.
- O período anterior é **do mesmo tamanho**, imediatamente antes do atual.
- Se o período anterior não estiver disponível, o relatório sai sem comparação e registra o aviso no log.
- A data de execução (hoje) define o nome do PDF/JSON e a data da capa; o período analisado continua sendo a janela de dados.

### Snapshots

- O bruto do período atual fica em `data/snapshots/{desde}_{ate}/bruto.json`.
- Se o arquivo já existe, ele é **reaproveitado**, não sobrescrito.
- Para forçar nova coleta de um período, remova a pasta correspondente (isso quebra a imutabilidade de propósito).
- `--snapshot` aceita tanto o bruto quanto o snapshot final já classificado; o pipeline detecta e classifica apenas quando necessário.

---

## 4. Classificação dos criativos

Cada anúncio recebe quatro tags + conceito:

| Tag | O que classifica | Opções |
|---|---|---|
| `formato` | estrutura narrativa dominante | 9 opções (depoimento, notícia urgente, avaliação 0 estrelas, resposta a story, 5 motivos, demo, antes/depois, nós contra eles, outro) |
| `angulo_cash` | lente persuasiva (CASH) | 9 opções (contrarian, whistleblower, story, dor, resultado desejado, prova social, mecanismo único, comparação, outro) |
| `tipo_hook` | tipo de abertura | 8 opções (pergunta, afirmação polêmica, número/dado, demo visual, storytelling, POV, choque, outro) |
| `tema` | **categoria do suplemento anunciado** | 10 opções (ver abaixo) |
| `conceito` | resumo livre do criativo | texto |

### Tema = categoria do suplemento

O tema não é o ângulo nem o formato: é o **produto dominante da oferta**. Em combos/kits, vale o produto dominante. Sem produto identificável, use `outro`. O ramo é global — de ômega 3 a whey e creatina:

`whey_proteina`, `creatina`, `pre_treino`, `omega3`, `vitaminas_minerais`, `emagrecimento_termogenico`, `ganho_massa_hipercalorico`, `recuperacao`, `saude_bem_estar`, `outro`.

Para outro vertical, edite `classificacao_criativo.perguntas.tema` no `config.yaml`, atualize o `criativos.yaml` e **limpe o cache** (a taxonomia mudou).

### Precedência

1. **`criativos.yaml`** — autoritativo. Se você preencheu uma tag, ela é usada.
2. **Cache** de classificação — permanente por `creative_id`, evita pagar o JEV novamente.
3. **JEV v2** — uma única chamada `Decisions` com as quatro perguntas; só preenche tags ausentes ou inválidas.
4. **Fallback** — sem chave, erro ou resposta inválida, a tag vira `outro` e o anúncio cai em “Outros / não classificados”. O relatório continua sendo gerado.

Exemplo de `criativos.yaml`:

```yaml
criativos:
  "120210000000000001":
    formato: noticia_urgente
    angulo_cash: whistleblower
    tipo_hook: pergunta
    tema: emagrecimento_termogenico
    conceito: "Escândalo do setor exposto em tom de urgência"
    hook_verbal: "Você sabia que estão escondendo isso de você?"
```

Aceita como chave `creative_id`, `ad_id` ou o nome exato do anúncio. Valores podem ser a chave `snake_case` ou o rótulo exibido.

### Cache

- Arquivo: `data/cache_criativos.json` (configurável).
- Chave: `creative_id`.
- **Ao alterar a taxonomia, apague o cache** antes da próxima execução. O cache não detecta mudança de critério na mesma chave.
- A telemetria do snapshot informa quantos anúncios foram classificados manualmente, pelo JEV, por cache e quantos erros ocorreram.

---

## 5. Regras de performance

### Métricas

| Eixo | Fórmula | O que mede |
|---|---|---|
| **Hook** | plays de 3s / impressões | capacidade de parar o scroll |
| **Hold** | ThruPlays / plays de 3s | retenção depois do hook |
| **Payoff** | resultados / cliques no link × 100 | conversão pós-clique |
| **Link CTR** | cliques no link / impressões | atratividade do anúncio (contexto e alerta) |
| **CPR** | gasto / resultados | custo por resultado |
| **ROAS** | valor de compra / gasto | retorno sobre o gasto |

CPR e ROAS entram como **contexto**; o status de performance é decidido por Hook, Hold e Payoff.

### Limiares e gates

| Eixo | Bom | Fraco | Volume mínimo |
|---|---|---|---|
| Hook | ≥ 25% | < 15% | 5.000 impressões |
| Hold | ≥ 30% | < 18% | 1.000 plays de 3s |
| Payoff | ≥ 90% da mediana | < 50% da mediana | 30 resultados **e** 100 cliques no link |
| Link CTR | ≥ 1,5% | < 0,8% | — (contexto) |

- Abaixo do volume mínimo, o eixo fica **Inconclusivo** — nunca “Fraco” por falta de dados.
- O Payoff usa por padrão a **mediana da conta** (anúncios elegíveis). É possível fixar thresholds absolutos com `payoff.bom_pct` e `payoff.fraco_pct`.
- Os limiares são **provisórios** e devem ser recalibrados com dados reais da conta.

### Status do anúncio

| Status | Regra |
|---|---|
| **VENCEDOR** | Hook Bom + (Hold Bom ou Payoff Bom), Payoff não Inconclusivo, nenhum eixo Fraco e anúncio não pausado |
| **FRACO** | pelo menos um eixo Fraco e nenhum Bom |
| **ATENÇÃO** | combinação mista, ou vencedor que está pausado |
| **INCONCLUSIVO** | todos os eixos inconclusivos, volume insuficiente ou anúncio em aprendizado |

- Anúncio com **menos de 7 dias** ou ad set em aprendizado → **Inconclusivo** com a flag `em_aprendizado` e o motivo.
- Anúncio **pausado** recebe flag separada e **nunca é promovido a vencedor**; se a performance seria vencedora, o status vira ATENÇÃO.
- Top 5: menores CPR entre elegíveis (vencedores; se faltarem, completa com ATENÇÃO). Bottom 5: piores CPR, sem repetir o Top e sem anúncios em aprendizado.

### Comparação por grupo (Formato + Ângulo)

O relatório **não ranqueia formatos e ângulos globalmente**. Cada grupo é uma combinação `formato + angulo_cash`, comparado dentro do próprio grupo:

- Até **8 grupos principais** + **4 grupos “Outros / não classificados”**.
- Qualquer tag `outro` (formato ou ângulo) vai para a segregação e não entra nas medianas.
- O Payoff do grupo usa a **mediana do formato** quando o formato tem **pelo menos 3 anúncios elegíveis**; caso contrário, usa a mediana da conta e a leitura recebe **“base pequena”**.
- A coluna “Leitura” é curta (≤ ~70 caracteres): “Funil consistente”, “Hook forte, Hold fraco”, “Payoff sem volume”, etc.

---

## 6. PDF e arquivos gerados

### Estrutura do PDF

1. Capa e resumo executivo com KPIs (gasto, resultados, CPR, ROAS e comparação).
2. Desempenho por criativo — Top 5 e Bottom 5.
3. Performance por Grupo (Formato + Ângulo).
4. Leitura por eixo — Hook, Hold e Payoff, com diagnóstico e o que testar.
5. Alertas operacionais.
6. Próximos testes sugeridos.
7. Ficha técnica (período, conta, atribuição, modelos, custos, metodologia e limitações).

O layout usa ReportLab (`modules/pdf_template.py`); o `pdf_builder.py` só traduz o snapshot para o contrato do template. Não há migração HTML→PDF.

### Saídas

| Caminho | Conteúdo |
|---|---|
| `output/relatorio_ads_YYYY-MM-DD.pdf` | PDF do relatório (data de execução) |
| `output/dados_YYYY-MM-DD.json` | contrato usado pelo PDF (schema anterior preservado + grupos) |
| `data/snapshots/{desde}_{ate}/bruto.json` | snapshot bruto imutável do período |
| `data/cache_criativos.json` | cache de classificação por `creative_id` |
| `data/edicao.json` | contador da edição |
| `output/qa/` | relatórios de teste e evidência visual |

O JSON de saída mantém o contrato anterior do PDF e adiciona `performance_grupos`, `performance_grupos_outros` e `grupos_omitidos`.

Para regenerar o PDF a partir do último JSON, sem rede:

```powershell
.venv\Scripts\python.exe -c "import json,glob; from modules.pdf_template import gerar_relatorio; d=json.load(open(sorted(glob.glob('output/dados_*.json'))[-1],encoding='utf-8')); gerar_relatorio(d,'output/relatorio_teste.pdf')"
```

---

## 7. Agendamento periódico

Não há agendador interno: o pipeline é um comando. Recomenda-se rodar **toda segunda-feira de manhã** para fechar a semana anterior (7 dias terminando domingo).

`rodar.ps1`:

```powershell
Set-Location $PSScriptRoot
$env:META_ACCESS_TOKEN = [Environment]::GetEnvironmentVariable("META_ACCESS_TOKEN", "User")
$env:OPENROUTER_API_KEY = [Environment]::GetEnvironmentVariable("OPENROUTER_API_KEY", "User")
& .\.venv\Scripts\python.exe main.py *>> rodar.log
```

Registro no Windows Task Scheduler:

```powershell
schtasks /Create /TN "RelatorioMetaAds" /SC WEEKLY /D MON /ST 08:00 `
  /TR "powershell -ExecutionPolicy Bypass -File C:\caminho\pipeline_ri\rodar.ps1"
```

Para outra cadência, ajuste `periodo.dias` e o agendamento juntos (ex.: 30 dias / mensal). O snapshot evita recoletar o mesmo período.

---

## 8. Testes

A suíte mock é determinística, não usa rede, não usa conta real e não cria rascunho no Gmail. Ela cobre regras, taxonomia, extração, JEV/fallback, contrato do JSON e integridade do PDF.

```powershell
# Testes rápidos: regras, extração, JEV e PDF (mock)
.venv\Scripts\python.exe -m pytest tests -m "not e2e and not qa_report" -q

# Suíte orquestrada: fase mock + QA visual (Playwright)
.venv\Scripts\python.exe run_tests.py

# Inclui o E2E real (requer META_ACCESS_TOKEN e conta válida)
.venv\Scripts\python.exe run_tests.py --e2e
```

| Fase | O que faz | Artefato |
|---|---|---|
| 1 — Mock | regras, snapshots, JEV, PDF e contrato JSON | `output/qa/report.html` |
| 2 — E2E (opt-in) | `main.py` real com poucos anúncios; exige token | `output/qa/report_e2e.html` |
| 3 — QA visual | abre o report no Chromium e tira evidência | `output/qa/evidencia.png` |

Na primeira vez, instale o Chromium do Playwright:

```powershell
.venv\Scripts\playwright.exe install chromium
```

Estado atual neste ambiente: **68 testes mock + 1 teste visual aprovados**; a fase E2E permanece em skip sem `META_ACCESS_TOKEN`.

As fixtures usam uma conta sintética (`Conta Fixture`) e um mapeamento manual completo; nenhum dado real é necessário.

---

## 9. Segurança

- Tokens apenas em variáveis de ambiente (`META_ACCESS_TOKEN`, `OPENROUTER_API_KEY`, `EMAIL_DESTINO`).
- `client_secret*.json`, `gmail_token.json`, `.env`, `output/` e `data/` estão no `.gitignore`.
- O modo de e-mail padrão é **rascunho**; envio direto exige `email.modo: send`.
- Os testes usam apenas fixtures — **nunca** uma conta real.
- Se um token vazar, rotacione no painel da Meta/OpenRouter e gere outro.

---

## 10. Limitações conhecidas

- **Validação de campos reais da Meta pendente:** `--verificar-campos` está implementado, mas depende de token/conta. Rode-o antes do primeiro deploy.
- **E2E online não executado:** sem `META_ACCESS_TOKEN`, a fase 2 fica em skip.
- **Limiares provisórios:** Hook 25/15, Hold 30/18 e Link CTR 1,5/0,8 são pontos de partida; recalibre com o histórico da conta.
- **Vídeo:** Hook e Hold dependem de plays de 3s e ThruPlays. Anúncios sem esses campos ficam Inconclusivos nesses eixos.
- **Cache por taxonomia:** mudou o critério? Apague `data/cache_criativos.json`.
- **Comparação visual do PDF:** a validação automatizada verifica texto, seções e contrato; o número de páginas pode variar com o volume de dados. O PDF de referência (`gemini-relatorio-teste.pdf`) valida ordem/conteúdo, não uma contagem fixa.
- **Sem agendador interno:** a execução periódica é responsabilidade do Task Scheduler/cron externo.

---

## 11. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| `META_ACCESS_TOKEN não definido` | variável ausente na sessão | defina no terminal ou via `setx` e abra um terminal novo |
| `HTTP 401` / `HTTP 403` | token inválido, expirado ou sem `ads_read` | gere novo token e confirme o acesso à conta |
| `HTTP 429` / retries esgotados | limite de taxa da Meta | aguarde; aumente `max_tentativas`/backoff; reduza o período |
| `snapshot já existe e é imutável` | tentativa de regravar o mesmo período | reutilize o snapshot ou remova a pasta do período conscientemente |
| `E-MAIL DE DESTINO NÃO CONFIGURADO` | `email.destino` e `EMAIL_DESTINO` vazios | configure um dos dois |
| `Error 400: redirect_uri_mismatch` | OAuth Web sem URI registrado | registre `http://localhost:8080/` ou use cliente Desktop |
| `Erro 403: access_denied` | Gmail fora dos usuários de teste | adicione o e-mail em Google Auth Platform → Público |
| `accessNotConfigured` | Gmail API desabilitada | habilite a Gmail API no projeto |
| Refresh token expira em 7 dias | app OAuth em “Testing” | publique em “Production” ou refaça o consentimento |
| JEV falha / sem chave | fallback explícito | tags ausentes viram `outro`; o PDF ainda é gerado |
| `PDF ausente: não há anexo` | `--email-only` sem PDF anterior | gere o PDF primeiro com `--no-email` |
| PDF sem comparação | período anterior indisponível | normal; o log registra o aviso e o relatório continua |
