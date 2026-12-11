# -*- coding: utf-8 -*-
"""Fixtures determinísticas do relatório de performance Meta Ads.

Nenhuma chamada de rede: o snapshot bruto é sintético, o mapeamento manual
cobre todos os 10 anúncios e o PDF é gerado pela mesma rota da produção
(``ads_classifier`` + ``pdf_builder`` + ``pdf_template``).
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent


def _ad(
    indice: int,
    nome: str,
    campanha: str,
    spend: float,
    resultados: float,
    valor: float,
    impressoes: float,
    video_3s: float,
    thruplays: float,
    link_clicks: float,
    criado: str = "2026-10-01T12:00:00+00:00",
    status: str = "ACTIVE",
) -> dict:
    return {
        "ad_id": f"ad_{indice:02d}",
        "nome": nome,
        "status": status,
        "effective_status": status,
        "adset_status": "ACTIVE",
        "criado_em": criado,
        "campanha": campanha,
        "adset": "Conjunto principal",
        "creative_id": f"cr_{indice:02d}",
        "criativo": {
            "titulo": nome,
            "texto": f"Texto sintético do criativo {indice} para o fixture.",
            "cta": "COMPRE_AGORA",
        },
        "metricas": {
            "gasto": spend,
            "impressoes": impressoes,
            "alcance": round(impressoes / 2.5),
            "frequencia": 2.5,
            "cliques": round(link_clicks * 1.4),
            "cliques_link": link_clicks,
            "resultados": resultados,
            "valor_compra": valor,
            "video_3s": video_3s,
            "thruplays": thruplays,
            "p50": round(thruplays * 0.92),
            "tempo_medio": 5.4,
        },
        "serie_diaria": [],
    }


@pytest.fixture(scope="session")
def config() -> dict:
    """Config real do projeto (taxonomia/limiares), sem mutação."""
    with open(ROOT / "config.yaml", encoding="utf-8") as arq:
        return yaml.safe_load(arq)


@pytest.fixture(scope="session")
def mapeamento_teste() -> dict:
    """Mapeamento manual autoritativo: JEV não é chamado no teste."""
    return {
        "Notícia Urgente — Escândalo": {
            "formato": "noticia_urgente",
            "angulo_cash": "whistleblower",
            "tipo_hook": "pergunta",
            "tema": "emagrecimento_termogenico",
            "conceito": "Escândalo exposto em tom de urgência",
        },
        "Depoimento — Cliente real": {
            "formato": "depoimento",
            "angulo_cash": "prova_social",
            "tipo_hook": "storytelling",
            "tema": "whey_proteina",
            "conceito": "Cliente conta a transformação",
        },
        "Resposta Story V2": {
            "formato": "resposta_story",
            "angulo_cash": "story",
            "tipo_hook": "storytelling",
            "tema": "creatina",
            "conceito": "Resposta a story com narrativa",
        },
        "Avaliação V1": {
            "formato": "avaliacao_zero_estrelas",
            "angulo_cash": "contrarian",
            "tipo_hook": "afirmacao_polemica",
            "tema": "omega3",
            "conceito": "Avaliação negativa como prova",
        },
        "Resposta Story V1": {
            "formato": "resposta_story",
            "angulo_cash": "dor",
            "tipo_hook": "pergunta",
            "tema": "vitaminas_minerais",
            "conceito": "Dor respondida em story",
        },
        "Demo Produto": {
            "formato": "demo_produto",
            "angulo_cash": "mecanismo_unico",
            "tipo_hook": "demo_visual",
            "tema": "pre_treino",
            "conceito": "Demonstração do mecanismo",
        },
        "Cinco Motivos": {
            "formato": "cinco_motivos",
            "angulo_cash": "comparacao",
            "tipo_hook": "numero_dado",
            "tema": "ganho_massa_hipercalorico",
            "conceito": "Lista de motivos com comparação",
        },
        "Avaliação V2": {
            "formato": "avaliacao_zero_estrelas",
            "angulo_cash": "contrarian",
            "tipo_hook": "choque",
            "tema": "recuperacao",
            "conceito": "Avaliação chocante para quebrar objeção",
        },
        "Antes e Depois": {
            "formato": "antes_depois",
            "angulo_cash": "resultado_desejado",
            "tipo_hook": "demo_visual",
            "tema": "saude_bem_estar",
            "conceito": "Transformação visual",
        },
        "Outro — Institucional": {
            "formato": "outro",
            "angulo_cash": "outro",
            "tipo_hook": "outro",
            "tema": "outro",
            "conceito": "Conteúdo institucional não classificado",
        },
    }


@pytest.fixture(scope="session")
def bruto_teste() -> dict:
    """Snapshot bruto com 10 anúncios e totais fechados."""
    anuncios = [
        _ad(1, "Notícia Urgente — Escândalo", "Aquisição Fria", 3100, 100, 7400, 140000, 40600, 15428, 1400),
        _ad(2, "Depoimento — Cliente real", "Remarketing", 2700, 90, 6800, 120000, 33600, 12930, 1000),
        _ad(3, "Resposta Story V2", "Aquisição Fria", 2400, 72, 5800, 110000, 29700, 10838, 950),
        _ad(4, "Avaliação V1", "Remarketing", 2100, 60, 4700, 95000, 24700, 8767, 800),
        _ad(5, "Resposta Story V1", "Aquisição Fria", 1800, 48, 3800, 85000, 21250, 7438, 700),
        _ad(6, "Demo Produto", "Lançamento", 1500, 30, 3200, 70000, 19600, 6760, 600),
        _ad(7, "Cinco Motivos", "Aquisição Fria", 1200, 17, 1800, 60000, 16200, 5425, 450),
        _ad(8, "Avaliação V2", "Remarketing", 1000, 20, 2600, 50000, 14500, 5290, 300),
        _ad(9, "Antes e Depois", "Remarketing", 800, 23, 2500, 40000, 10400, 3584, 250),
        _ad(10, "Outro — Institucional", "Institucional", 500, 5, 1880, 20000, 2950, 590, 170),
    ]
    return {
        "meta": {
            "conta_nome": "Conta Fixture",
            "conta_id": "act_000000000000",
            "moeda": "R$",
            "periodo_atual": "04/12/2026 a 10/12/2026",
            "periodo_anterior": "27/11/2026 a 03/12/2026",
            "data_geracao": "2026-12-11T09:00:00+00:00",
        },
        "periodo": {
            "desde": "2026-12-04",
            "ate": "2026-12-10",
            "dias": 7,
            "anterior": {
                "desde": "2026-11-27",
                "ate": "2026-12-03",
                "label": "27/11/2026 a 03/12/2026",
            },
        },
        "anuncios": anuncios,
        "totais": {
            "gasto": 17100,
            "impressoes": 790000,
            "cliques_link": 6620,
            "resultados": 465,
            "valor_compra": 40480,
            "video_3s": 213500,
            "thruplays": 77050,
            "hook_pct": 27.0,
            "hold_pct": 36.1,
            "payoff_pct": 7.0,
            "link_ctr_pct": 0.8,
            "cpr": 36.77,
            "roas": 2.37,
        },
        "coletado_em": "2026-12-11T09:00:00+00:00",
        "avisos": [],
    }


@pytest.fixture(scope="session")
def bruto_anterior_teste() -> dict:
    """Período anterior de mesmo tamanho (totais apenas)."""
    return {
        "meta": {
            "conta_nome": "Conta Fixture",
            "conta_id": "act_000000000000",
            "moeda": "R$",
            "periodo_atual": "27/11/2026 a 03/12/2026",
            "periodo_anterior": "20/11/2026 a 26/11/2026",
        },
        "periodo": {
            "desde": "2026-11-27",
            "ate": "2026-12-03",
            "dias": 7,
            "anterior": {
                "desde": "2026-11-20",
                "ate": "2026-11-26",
                "label": "20/11/2026 a 26/11/2026",
            },
        },
        "anuncios": [],
        "totais": {
            "gasto": 14000,
            "resultados": 350,
            "valor_compra": 29355,
            "impressoes": 700000,
            "video_3s": 175000,
            "thruplays": 63000,
            "cliques_link": 5200,
        },
    }


@pytest.fixture(scope="session")
def snapshot_teste(config, bruto_teste, bruto_anterior_teste, mapeamento_teste):
    """Snapshot final determinístico (sem rede/JEV)."""
    from modules import ads_classifier

    return ads_classifier.classificar_snapshot(
        bruto_teste,
        config,
        api_key=None,
        cache={},
        mapeamento=mapeamento_teste,
        anterior=bruto_anterior_teste,
        data_geracao="2026-12-11T09:00:00+00:00",
    )


@pytest.fixture(scope="session")
def _pasta_sessao(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("qa_ads")
    (pasta / "edicao.json").write_text('{"proxima": 7}', encoding="utf-8")
    return pasta


@pytest.fixture(scope="session")
def pdf_de_teste(_pasta_sessao, config, snapshot_teste):
    """Constrói o PDF da prova UMA vez por sessão."""
    from modules import pdf_builder, pdf_template

    dados = pdf_builder.montar_dados(
        snapshot=snapshot_teste,
        config=config,
        data_execucao="2026-12-11",
        dir_dados=str(_pasta_sessao),
        estatisticas=snapshot_teste.get("telemetria"),
    )
    caminho = _pasta_sessao / "prova_ads.pdf"
    pdf_template.gerar_relatorio(dados, str(caminho))
    return {"dados": dados, "snapshot": snapshot_teste, "pdf": caminho}
