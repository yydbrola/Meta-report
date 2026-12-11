# -*- coding: utf-8 -*-
"""Testes do JEV v2 (Decisions API mockada, sem rede)."""
from __future__ import annotations

import copy

import pytest

from modules import classifier_jev as jev


def _anuncio() -> dict:
    return {
        "ad_id": "ad_1",
        "creative_id": "cr_1",
        "nome": "Criativo de teste",
        "criativo": {
            "titulo": "Você já sabia disso?",
            "texto": "Uma história de transformação real.",
            "cta": "SAIBA_MAIS",
        },
    }


def _answers(config: dict, escolha: str = "pergunta", confianca: float = 0.9) -> dict:
    respostas = {}
    for chave in (config["classificacao_criativo"]["perguntas"]):
        opcoes = list(config["classificacao_criativo"]["perguntas"][chave]["opcoes"])
        escolhida = escolha if escolha in opcoes else opcoes[0]
        respostas[chave] = {
            "type": "choice",
            "choice": escolhida,
            "confidence": confianca,
            "probabilities": {escolhida: 0.8, opcoes[-1]: 0.1},
        }
    return {"answers": respostas, "usage": {"cost": 0.0012}, "model": "typesafe/jev-1.13"}


# ---------------------------------------------------------------------
# Critérios e fallback
# ---------------------------------------------------------------------
def test_construir_criteria_inclui_outro(config):
    for pergunta in config["classificacao_criativo"]["perguntas"].values():
        criterios = jev.construir_criteria(pergunta)
        assert set(criterios) == set(pergunta["opcoes"])
        assert "outro" in criterios
        assert all(criterios.values())


def test_fallback_outro_escolhido():
    bloco = jev._aplicar_fallback(
        "outro", 0.9, {"outro": 0.9, "x": 0.05}, {"outro": "", "x": ""}, "formato"
    )
    assert bloco["valor"] == "outro"
    assert bloco["motivo"] == "outro_escolhido"
    assert bloco["forcado"] is False


def test_fallback_baixa_confianca():
    bloco = jev._aplicar_fallback(
        "pergunta", 0.59, {"pergunta": 0.59, "outro": 0.1}, {"pergunta": "", "outro": ""},
        "tipo_hook",
    )
    assert bloco["valor"] == "outro"
    assert bloco["forcado"] is True
    assert bloco["motivo"] == "baixa_confianca"


def test_fallback_escolha_fora_dos_criterios():
    bloco = jev._aplicar_fallback(
        "inexistente", 0.99, None, {"pergunta": "", "outro": ""}, "formato"
    )
    assert bloco["valor"] == "outro"
    assert bloco["forcado"] is True
    assert bloco["motivo"] == "fora_dos_criterios"


def test_fallback_ambiguidade_usa_gap_de_probabilidades():
    bloco = jev._aplicar_fallback(
        "pergunta", 0.9, {"pergunta": 0.40, "outro": 0.35},
        {"pergunta": "", "outro": ""}, "formato",
    )
    assert bloco["valor"] == "outro"
    assert bloco["ambiguidade"] is True
    assert bloco["motivo"] == "ambiguidade"


def test_fallback_confianca_ausente_nao_forca():
    bloco = jev._aplicar_fallback(
        "pergunta", None, {"pergunta": 0.7, "outro": 0.1},
        {"pergunta": "", "outro": ""}, "formato",
    )
    assert bloco["valor"] == "pergunta"
    assert bloco["forcado"] is False


def test_tags_de_achata_flags():
    entrada = {
        "perguntas": {
            "formato": {"valor": "outro", "forcado": True, "ambiguidade": False},
            "tema": {"valor": "whey_proteina", "forcado": False, "ambiguidade": True},
        }
    }
    tags = jev.tags_de(entrada)
    assert tags["formato"] == "outro"
    assert tags["formato_forcado"] is True
    assert tags["tema"] == "whey_proteina"
    assert tags["tema_ambiguidade"] is True
    assert "tema_forcado" not in tags


# ---------------------------------------------------------------------
# Chamada Decisions (payload + parsing)
# ---------------------------------------------------------------------
def test_classificar_criativo_payload_e_resultado(config, monkeypatch):
    capturado = {}

    def fake_post(url, payload, api_key, **kwargs):
        capturado.update({"url": url, "payload": payload, "api_key": api_key, **kwargs})
        return _answers(config)

    monkeypatch.setattr(jev.ort, "post_json", fake_post)
    resultado = jev.classificar_criativo(_anuncio(), config, "chave_fake")

    assert capturado["url"].endswith("/alpha/decisions")
    assert capturado["payload"]["model"] == "typesafe/jev-1.13"
    assert set(capturado["payload"]["questions"]) == {
        "formato", "angulo_cash", "tipo_hook", "tema",
    }
    assert capturado["payload"]["state"]["titulo"] == "Você já sabia disso?"
    assert resultado["custo_usd"] == pytest.approx(0.0012)
    assert resultado["taxonomia_versao"] == 1
    for chave in ("formato", "angulo_cash", "tipo_hook", "tema"):
        assert resultado["perguntas"][chave]["valor"] in config["classificacao_criativo"]["perguntas"][chave]["opcoes"]


def test_classificar_criativo_forca_outro_em_baixa_confianca(config, monkeypatch):
    payload = _answers(config)
    payload["answers"]["formato"] = {
        "type": "choice", "choice": "depoimento", "confidence": 0.2,
        "probabilities": {"depoimento": 0.2, "outro": 0.7},
    }
    monkeypatch.setattr(jev.ort, "post_json", lambda *a, **k: payload)
    resultado = jev.classificar_criativo(_anuncio(), config, "chave")
    assert resultado["perguntas"]["formato"]["valor"] == "outro"
    assert resultado["perguntas"]["formato"]["forcado"] is True
    assert resultado["perguntas"]["tema"]["valor"] != "outro"


def test_classificar_criativo_resposta_invalida_vira_outro(config, monkeypatch):
    payload = _answers(config)
    payload["answers"]["tema"] = {"type": "text", "value": "x"}
    monkeypatch.setattr(jev.ort, "post_json", lambda *a, **k: payload)
    resultado = jev.classificar_criativo(_anuncio(), config, "chave")
    assert resultado["perguntas"]["tema"]["valor"] == "outro"
    assert resultado["perguntas"]["tema"]["forcado"] is True


# ---------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------
def test_cache_reusa_por_creative_id_sem_chamar_api(config, monkeypatch, tmp_path):
    cfg = copy.deepcopy(config)
    cfg["classificacao_criativo"]["cache"] = str(tmp_path / "cache.json")
    chamadas = {"n": 0}

    def fake_post(*args, **kwargs):
        chamadas["n"] += 1
        return _answers(cfg)

    monkeypatch.setattr(jev.ort, "post_json", fake_post)
    cache: dict = {}

    primeiro = jev.classificar_com_cache(_anuncio(), cfg, "chave", cache)
    assert chamadas["n"] == 1
    assert "do_cache" not in primeiro
    assert cache["cr_1"]["perguntas"]["formato"]["valor"]

    segundo = jev.classificar_com_cache(_anuncio(), cfg, None, cache)
    assert chamadas["n"] == 1
    assert segundo["do_cache"] is True

    jev.salvar_cache_criativos(cfg, cache)
    recarregado = jev.carregar_cache_criativos(cfg)
    assert recarregado["cr_1"]["perguntas"]["formato"]["valor"]


def test_cache_invalida_por_versao_da_taxonomia(config, monkeypatch, tmp_path):
    cfg = copy.deepcopy(config)
    cfg["classificacao_criativo"]["cache"] = str(tmp_path / "cache.json")
    chamadas = {"n": 0}

    def fake_post(*args, **kwargs):
        chamadas["n"] += 1
        return _answers(cfg)

    monkeypatch.setattr(jev.ort, "post_json", fake_post)
    cache: dict = {}
    jev.classificar_com_cache(_anuncio(), cfg, "chave", cache)

    cfg["classificacao_criativo"]["taxonomia_versao"] = 2
    jev.classificar_com_cache(_anuncio(), cfg, "chave", cache)
    assert chamadas["n"] == 2


def test_sem_api_key_nao_chama_rede_e_forca_outro(config, monkeypatch):
    monkeypatch.setattr(
        jev.ort, "post_json",
        lambda *a, **k: pytest.fail("não deveria chamar a API sem chave"),
    )
    resultado = jev.classificar_com_cache(_anuncio(), config, None, {})
    assert resultado["jev_indisponivel"] is True
    for bloco in resultado["perguntas"].values():
        assert bloco["valor"] == "outro"
        assert bloco["forcado"] is True
