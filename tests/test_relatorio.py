# -*- coding: utf-8 -*-
"""QA do PDF do relatório de performance Meta Ads (rota mock, determinística).

O PDF é construído pela mesma rota da produção
(``ads_classifier`` + ``pdf_builder`` + ``pdf_template``) a partir das
fixtures de ``conftest.py``. Usa pypdf para conferir capa, seções, KPIs,
tabelas de grupos e coerência com o dicionário ``dados``.

Os testes marcados ``e2e`` só rodam com token real e ``run_tests.py --e2e``.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import pytest
from pypdf import PdfReader


def _norm(txt: str | None) -> str:
    """Maiúsculas sem acentos — insensível ao kerning do stream do reportlab."""
    if not txt:
        return ""
    txt = unicodedata.normalize("NFKD", txt)
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    txt = txt.replace("\n", " ").replace("\r", " ")
    return re.sub(r"\s+", " ", txt).upper()


def _texto(pdf_path: Path) -> str:
    leitor = PdfReader(str(pdf_path))
    return "\n".join(page.extract_text() or "" for page in leitor.pages)


# ----------------------------------------------------------------- #
# Testes da rota MOCK (rápidos, determinísticos, sem rede)
# ----------------------------------------------------------------- #

def test_pdf_integro(pdf_de_teste):
    dados = pdf_de_teste["dados"]
    pdf = pdf_de_teste["pdf"]
    assert pdf.exists() and pdf.stat().st_size > 10000
    leitor = PdfReader(str(pdf))
    assert len(leitor.pages) >= 2
    assert dados["edicao"] == "RELATÓRIO DE PERFORMANCE  |  EDIÇÃO 007"


def test_secoes_criticas_no_texto(pdf_de_teste):
    txt = _norm(_texto(pdf_de_teste["pdf"]))
    for ancora in (
        "DESEMPENHO POR CRIATIVO",
        "TOP 5 ANUNCIOS",
        "BOTTOM 5 ANUNCIOS",
        "CRIATIVO POR GRUPO",
        "PERFORMANCE POR GRUPO",
        "LEITURA POR EIXO",
        "ALERTAS OPERACIONAIS",
        "PROXIMOS TESTES",
        "FICHA TECNICA",
        "DISTRIBUICAO DE GASTO",
    ):
        assert ancora in txt, f"seção ausente no PDF: {ancora}"


def test_capa_e_kpis(pdf_de_teste):
    txt = _norm(_texto(pdf_de_teste["pdf"]))
    assert "RELATORIO DE PERFORMANCE" in txt
    assert "META ADS" in txt
    assert "04/12/2026 A 10/12/2026" in txt
    assert "27/11/2026 A 03/12/2026" in txt
    assert "R$ 17.100,00" in txt
    assert "R$ 36,77" in txt
    assert "2,37X" in txt
    assert "+22,1%" in txt and "+32,9%" in txt
    assert "-8,1%" in txt and "+12,9%" in txt


def test_resumo_executivo_no_pdf(pdf_de_teste):
    txt = _norm(_texto(pdf_de_teste["pdf"]))
    assert "A CONTA INVESTIU R$ 17.100,00" in txt
    assert "465 RESULTADO(S)" in txt
    assert "5 VENCEDOR(ES)" in txt
    assert "4 EM ATENCAO" in txt
    assert "1 FRACO(S)" in txt
    assert "LINK CTR / PAYOFF" in txt


def test_top_e_bottom_batem_com_json(pdf_de_teste):
    dados = pdf_de_teste["dados"]
    txt = _norm(_texto(pdf_de_teste["pdf"]))
    assert len(dados["top_anuncios"]) == 5
    assert len(dados["bottom_anuncios"]) == 5
    for item in dados["top_anuncios"] + dados["bottom_anuncios"]:
        assert _norm(item["nome"]) in txt, f"anúncio ausente no PDF: {item['nome']}"
    nomes_top = {item["nome"] for item in dados["top_anuncios"]}
    nomes_bottom = {item["nome"] for item in dados["bottom_anuncios"]}
    assert not (nomes_top & nomes_bottom), "Top e Bottom devem ser disjuntos"


def test_tabela_de_grupos_no_pdf(pdf_de_teste):
    dados = pdf_de_teste["dados"]
    txt = _norm(_texto(pdf_de_teste["pdf"]))
    assert len(dados["performance_grupos"]) == 8
    assert len(dados["performance_grupos_outros"]) == 1
    assert "AVALIACAO 0 ESTRELAS" in txt
    assert "OUTROS / NAO CLASSIFICADOS" in txt
    assert "FUNIL CONSISTENTE" in txt
    assert "PAYOFF SEM VOLUME" in txt
    assert "HOOK FRACO" in txt


def test_alertas_e_testes_no_pdf(pdf_de_teste):
    dados = pdf_de_teste["dados"]
    txt = _norm(_texto(pdf_de_teste["pdf"]))
    assert len(dados["alertas"]) >= 1
    for alerta in dados["alertas"]:
        assert _norm(alerta["tipo"]) in txt
    assert len(dados["proximos_testes"]) <= 3
    for teste in dados["proximos_testes"]:
        assert _norm(teste["eixo"]) in txt
    assert "HOOK RATE" in txt and "HOLD RATE" in txt and "PAYOFF" in txt


def test_contrato_json_preservado(pdf_de_teste):
    dados = pdf_de_teste["dados"]
    obrigatorios = {
        "data",
        "edicao",
        "edicao_numero",
        "titulo_capa",
        "subtitulo_capa",
        "resumo_executivo",
        "kpis",
        "distribuicao_gasto",
        "top_anuncios",
        "bottom_anuncios",
        "performance_grupos",
        "performance_grupos_outros",
        "grupos_omitidos",
        "leitura_eixos",
        "alertas",
        "proximos_testes",
        "ficha_tecnica",
    }
    assert obrigatorios.issubset(dados.keys())
    assert len(dados["kpis"]) == 4
    assert [e["chave"] for e in dados["leitura_eixos"]] == ["hook", "hold", "payoff"]
    # JSON serializável (mesmo contrato usado em output/dados_*.json)
    json.dumps(dados, ensure_ascii=False)


def test_ficha_tecnica_explicita(pdf_de_teste):
    ficha = pdf_de_teste["dados"]["ficha_tecnica"]
    assert ficha["conta_nome"] == "Conta Fixture"
    assert ficha["periodo_atual"] == "04/12/2026 a 10/12/2026"
    assert "Hook = plays de 3s" in ficha["metodologia"]
    assert "5.000 impressões" in ficha["metodologia"]
    assert ficha["janela_atribuicao"].startswith("7 dias")


def test_sem_snapshot_usa_placeholders(config, tmp_path):
    from modules import pdf_builder

    dados = pdf_builder.montar_dados(
        snapshot={}, config=config, data_execucao="2026-12-11",
        dir_dados=tmp_path,
    )
    assert dados["kpis"][0]["atual"] == "[GASTO_TOTAL]"
    assert dados["top_anuncios"][0]["nome"] == "[TOP_1_NOME]"
    assert dados["proximos_testes"][0]["eixo"] == "[TESTE_1_EIXO]"
    assert dados["ficha_tecnica"]["conta_nome"] == "[CONTA_NOME]"


# ----------------------------------------------------------------- #
# Teste E2E real (opt-in) — rede, contrato completo do pipeline
# ----------------------------------------------------------------- #

@pytest.mark.e2e
def test_e2e_pipeline_real():
    """Roda main.py contra a conta real configurada (exige token)."""
    raiz = Path(__file__).parent.parent
    if not os.environ.get("META_ACCESS_TOKEN"):
        pytest.skip("META_ACCESS_TOKEN não definido — E2E online indisponível")
    processo = subprocess.run(
        [sys.executable, "main.py", "--no-email"],
        capture_output=True, text=True, cwd=str(raiz), timeout=1200,
        encoding="utf-8", errors="replace", env=os.environ,
    )
    hoje = datetime.now().strftime("%Y-%m-%d")
    pdf_path = raiz / "output" / f"relatorio_ads_{hoje}.pdf"
    json_path = raiz / "output" / f"dados_{hoje}.json"

    assert processo.returncode == 0, (
        f"pipeline falhou:\n{processo.stdout}\n{processo.stderr}"
    )
    assert pdf_path.exists() and json_path.exists()
    dados = json.loads(json_path.read_text(encoding="utf-8"))
    txt = _norm(_texto(pdf_path))
    for ancora in ("DESEMPENHO POR CRIATIVO", "FICHA TECNICA"):
        assert ancora in txt
    assert len(dados["top_anuncios"]) >= 1
