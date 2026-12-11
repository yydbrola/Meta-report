# -*- coding: utf-8 -*-
"""Testes de extração/normalização da Meta Ads API (sem rede)."""
from __future__ import annotations

import copy
import json

import pytest

from modules import meta_ads_extractor as mx


# ---------------------------------------------------------------------
# Períodos
# ---------------------------------------------------------------------
def test_periodo_padrao_termina_ontem(config):
    p = mx.calcular_periodos(config, hoje="2026-12-11")
    assert p["atual"]["desde"] == "2026-12-04"
    assert p["atual"]["ate"] == "2026-12-10"
    assert p["anterior"]["desde"] == "2026-11-27"
    assert p["anterior"]["ate"] == "2026-12-03"
    assert p["dias"] == 7
    assert p["atual"]["label"] == "04/12/2026 a 10/12/2026"


def test_periodo_explicito_calcula_anterior_do_mesmo_tamanho(config):
    p = mx.calcular_periodos(config, desde="2026-11-01", ate="2026-11-14")
    assert p["dias"] == 14
    assert p["anterior"]["desde"] == "2026-10-18"
    assert p["anterior"]["ate"] == "2026-10-31"


def test_periodo_incluir_dia_atual(config):
    cfg = copy.deepcopy(config)
    cfg["periodo"]["incluir_dia_atual"] = True
    p = mx.calcular_periodos(cfg, hoje="2026-12-11")
    assert p["atual"]["ate"] == "2026-12-11"


def test_periodo_invalido_levanta(config):
    with pytest.raises(mx.ErroMeta):
        mx.calcular_periodos(config, desde="2026-12-10", ate="2026-12-01")


# ---------------------------------------------------------------------
# Config / credenciais
# ---------------------------------------------------------------------
def test_token_vem_do_ambiente(config, monkeypatch):
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    with pytest.raises(mx.ErroMeta):
        mx.resolver_token(config)
    monkeypatch.setenv("META_ACCESS_TOKEN", " token_fake ")
    assert mx.resolver_token(config) == "token_fake"


def test_conta_placeholder_e_rejeitada(config):
    cfg = copy.deepcopy(config)
    cfg["meta"]["conta_id"] = "act_SUBSTITUA"
    with pytest.raises(mx.ErroMeta):
        mx._conta_id(cfg)
    cfg["meta"]["conta_id"] = "act_1234567890"
    assert mx._conta_id(cfg) == "act_1234567890"


# ---------------------------------------------------------------------
# Parsing de actions e vídeo
# ---------------------------------------------------------------------
def test_extrair_resultados_respeita_prioridade():
    actions = [
        {"action_type": "lead", "value": "7"},
        {"action_type": "purchase", "value": "3"},
        {"action_type": "purchase", "value": "2"},
    ]
    assert mx.extrair_resultados(actions, ["purchase", "lead"]) == 5
    assert mx.extrair_resultados(actions, ["lead", "purchase"]) == 7
    assert mx.extrair_resultados(actions, ["nao_existe", "lead"]) == 7
    assert mx.extrair_resultados([], ["purchase"]) == 0


def test_extrair_video_soma_e_media_usa_maior():
    valores = [{"action_type": "video_view", "value": "100"}, {"value": "25"}]
    assert mx.extrair_video(valores) == 125
    assert mx.extrair_video_media(
        [{"value": "5.4"}, {"value": "7.1"}]
    ) == 7.1
    assert mx.extrair_video(None) == 0


def test_extrair_video_3s_prefere_actions_video_view():
    row = {
        "actions": [
            {"action_type": "video_view", "value": "700"},
            {"action_type": "link_click", "value": "12"},
        ],
        "video_3_sec_watched_actions": [{"value": "999"}],
    }
    assert mx.extrair_video_3s(row) == 700


def test_extrair_video_3s_usa_fallback_legado():
    assert mx.extrair_video_3s(
        {"video_3_sec_watched_actions": [{"value": "300"}]}
    ) == 300
    assert mx.extrair_video_3s({}) == 0


def test_normalizar_insight_completo(config):
    row = {
        "spend": "1000.00",
        "impressions": "50000",
        "reach": "20000",
        "frequency": "2.5",
        "clicks": "650",
        "inline_link_clicks": "500",
        "actions": [
            {"action_type": "purchase", "value": "50"},
            {"action_type": "link_click", "value": "500"},
        ],
        "action_values": [{"action_type": "purchase", "value": "2500"}],
        "video_3_sec_watched_actions": [{"value": "15000"}],
        "video_thruplay_watched_actions": [{"value": "6000"}],
        "video_p50_watched_actions": [{"value": "5000"}],
        "video_avg_time_watched_actions": [{"value": "5.4"}],
        "date_start": "2026-12-04",
        "date_stop": "2026-12-10",
    }
    m = mx.normalizar_insight(row, config)
    assert m["gasto"] == 1000
    assert m["resultados"] == 50
    assert m["valor_compra"] == 2500
    assert m["cliques_link"] == 500
    assert m["video_3s"] == 15000
    assert m["thruplays"] == 6000
    assert m["cpm"] == pytest.approx(20.0)
    assert m["cpc"] == pytest.approx(1000 / 650)
    assert m["ctr"] == pytest.approx(1.3)
    assert m["link_ctr_pct"] == pytest.approx(1.0)
    assert m["date_start"] == "2026-12-04"


def test_normalizar_insight_sem_inline_usa_action_link_click(config):
    m = mx.normalizar_insight(
        {
            "spend": "100",
            "impressions": "10000",
            "actions": [
                {"action_type": "link_click", "value": "120"},
                {"action_type": "purchase", "value": "10"},
            ],
        },
        config,
    )
    assert m["cliques_link"] == 120
    assert m["resultados"] == 10


# ---------------------------------------------------------------------
# Normalização e merge de anúncios
# ---------------------------------------------------------------------
def _ad_meta(ad_id="ad_1", nome="Anúncio 1", status="ACTIVE", efetivo="ACTIVE"):
    return {
        "id": ad_id,
        "name": nome,
        "status": status,
        "effective_status": efetivo,
        "created_time": "2026-11-01T10:00:00+0000",
        "campaign": {"id": "c_1", "name": "Campanha A"},
        "adset": {"id": "s_1", "name": "Conjunto A", "effective_status": "ACTIVE"},
        "creative": {
            "id": "cr_1",
            "object_story_spec": {
                "video_data": {
                    "title": "Título do criativo",
                    "message": "Corpo do criativo",
                    "call_to_action": {"type": "SHOP_NOW"},
                }
            },
        },
    }


def test_normalizar_anuncio_extrai_criativo_e_status(config):
    ad = _ad_meta(efetivo="")
    anuncio = mx.normalizar_anuncio(ad, None, config)
    assert anuncio["ad_id"] == "ad_1"
    assert anuncio["nome"] == "Anúncio 1"
    assert anuncio["campanha"] == "Campanha A"
    assert anuncio["adset"] == "Conjunto A"
    assert anuncio["effective_status"] == "ACTIVE"
    assert anuncio["creative_id"] == "cr_1"
    assert anuncio["criativo"]["titulo"] == "Título do criativo"
    assert anuncio["criativo"]["texto"] == "Corpo do criativo"
    assert anuncio["criativo"]["cta"] == "SHOP_NOW"
    assert anuncio["metricas"]["gasto"] == 0


def test_mesclar_anuncios_inclui_insight_orfao_e_serie(config):
    ad = _ad_meta()
    insights = [
        {
            "ad_id": "ad_1",
            "ad_name": "Anúncio 1",
            "campaign_name": "Campanha A",
            "adset_name": "Conjunto A",
            "spend": "100",
            "impressions": "10000",
            "actions": [{"action_type": "purchase", "value": "10"}],
        },
        {
            "ad_id": "ad_9",
            "ad_name": "Arquivado",
            "campaign_name": "Campanha Antiga",
            "adset_name": "Conjunto Antigo",
            "spend": "50",
            "impressions": "5000",
            "actions": [{"action_type": "purchase", "value": "5"}],
        },
    ]
    diarios = [
        {"ad_id": "ad_1", "date_start": "2026-12-05", "spend": "50", "impressions": "5000"},
        {"ad_id": "ad_1", "date_start": "2026-12-04", "spend": "50", "impressions": "5000"},
    ]
    anuncios = mx.mesclar_anuncios([ad], insights, diarios, config)
    por_id = {a["ad_id"]: a for a in anuncios}
    assert set(por_id) == {"ad_1", "ad_9"}
    assert por_id["ad_9"]["nome"] == "Arquivado"
    assert por_id["ad_9"]["campanha"] == "Campanha Antiga"
    assert por_id["ad_1"]["metricas"]["resultados"] == 10
    assert [d["date_start"] for d in por_id["ad_1"]["serie_diaria"]] == [
        "2026-12-04",
        "2026-12-05",
    ]


def test_totais_de_anuncios(config):
    anuncios = [
        {
            "metricas": {
                "gasto": 1000, "impressoes": 50000, "cliques": 650,
                "cliques_link": 500, "resultados": 50, "valor_compra": 2500,
                "video_3s": 15000, "thruplays": 6000, "alcance": 20000,
            }
        },
        {
            "metricas": {
                "gasto": 500, "impressoes": 25000, "cliques": 300,
                "cliques_link": 250, "resultados": 25, "valor_compra": 1000,
                "video_3s": 5000, "thruplays": 1500, "alcance": 10000,
            }
        },
    ]
    total = mx.totais_de_anuncios(anuncios)
    assert total["gasto"] == 1500
    assert total["resultados"] == 75
    assert total["hook_pct"] == pytest.approx(26.666, rel=1e-3)
    assert total["hold_pct"] == pytest.approx(37.5)
    assert total["payoff_pct"] == pytest.approx(10.0)
    assert total["link_ctr_pct"] == pytest.approx(1.0)
    assert total["cpr"] == pytest.approx(20.0)
    assert total["roas"] == pytest.approx(7 / 3)
    assert total["frequencia"] == pytest.approx(2.5)


# ---------------------------------------------------------------------
# Paginação e snapshots
# ---------------------------------------------------------------------
def test_paginar_segue_next(config, monkeypatch):
    chamadas = []

    def fake_get_json(url, params, token, cfg):
        chamadas.append(url)
        if len(chamadas) == 1:
            return {"data": [{"id": "1"}], "paging": {"next": "https://next/2"}}
        return {"data": [{"id": "2"}]}

    monkeypatch.setattr(mx, "_get_json", fake_get_json)
    dados = mx._paginar("https://start/1", {"limit": 1}, "tok", config)
    assert [d["id"] for d in dados] == ["1", "2"]
    assert chamadas == ["https://start/1", "https://next/2"]


def test_snapshot_bruto_imutavel(config, tmp_path):
    cfg = copy.deepcopy(config)
    cfg["snapshots"]["dir"] = str(tmp_path)
    bruto = {
        "periodo": {"desde": "2026-12-04", "ate": "2026-12-10"},
        "anuncios": [],
        "totais": {"gasto": 10},
    }
    caminho = mx.salvar_snapshot_bruto(cfg, bruto)
    assert caminho == tmp_path / "2026-12-04_2026-12-10" / "bruto.json"
    assert json.loads(caminho.read_text(encoding="utf-8"))["totais"]["gasto"] == 10
    assert mx.carregar_snapshot_bruto(cfg, "2026-12-04", "2026-12-10") == bruto
    with pytest.raises(FileExistsError):
        mx.salvar_snapshot_bruto(cfg, bruto)
    assert mx.carregar_snapshot_bruto(cfg, "2026-01-01", "2026-01-07") is None


def test_snapshot_corrompido_retorna_none(config, tmp_path):
    cfg = copy.deepcopy(config)
    cfg["snapshots"]["dir"] = str(tmp_path)
    caminho = mx.caminho_snapshot(cfg, "2026-12-04", "2026-12-10")
    caminho.parent.mkdir(parents=True)
    caminho.write_text("{invalido", encoding="utf-8")
    assert mx.carregar_snapshot_bruto(cfg, "2026-12-04", "2026-12-10") is None
