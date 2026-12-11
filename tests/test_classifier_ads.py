# -*- coding: utf-8 -*-
"""Testes das regras determinísticas do relatório de performance (Ads)."""
from __future__ import annotations

import copy
import json
from datetime import date

import pytest

from modules import ads_classifier as ac


def _eixos(hook: str, hold: str, payoff: str) -> dict:
    return {
        "hook": {"status": hook},
        "hold": {"status": hold},
        "payoff": {"status": payoff},
    }


def _ad(
    nome: str,
    *,
    gasto: float = 1000.0,
    impressoes: float = 50_000.0,
    video_3s: float = 15_000.0,
    thruplays: float = 6_000.0,
    cliques: float | None = None,
    cliques_link: float = 500.0,
    resultados: float = 50.0,
    valor_compra: float = 2500.0,
    status: str = "ACTIVE",
    criado_em: str = "2026-01-01T00:00:00+00:00",
    tags: dict | None = None,
) -> dict:
    return {
        "ad_id": nome,
        "nome": nome,
        "status": status,
        "effective_status": status,
        "adset_status": "ACTIVE",
        "criado_em": criado_em,
        "tags": tags or {
            "formato": "depoimento",
            "angulo_cash": "prova_social",
            "tipo_hook": "storytelling",
            "tema": "whey_proteina",
        },
        "metricas": {
            "gasto": gasto,
            "impressoes": impressoes,
            "alcance": impressoes / 2,
            "frequencia": 2.0,
            "cliques": cliques if cliques is not None else cliques_link * 1.3,
            "cliques_link": cliques_link,
            "resultados": resultados,
            "valor_compra": valor_compra,
            "video_3s": video_3s,
            "thruplays": thruplays,
            "hook_pct": (video_3s / impressoes) * 100 if impressoes else None,
            "hold_pct": (thruplays / video_3s) * 100 if video_3s else None,
            "payoff_pct": (resultados / cliques_link) * 100 if cliques_link else None,
            "link_ctr_pct": (cliques_link / impressoes) * 100 if impressoes else None,
            "cpr": gasto / resultados if resultados else None,
            "roas": valor_compra / gasto if gasto else None,
        },
    }


# ---------------------------------------------------------------------
# Hook / Hold / Payoff
# ---------------------------------------------------------------------
def test_hook_thresholds_and_volume(config):
    lim = ac._limiares(config)
    assert ac._status_hook(25.0, 5000, lim)["status"] == ac.BOM
    assert ac._status_hook(24.9, 5000, lim)["status"] == ac.INCONCLUSIVO
    assert ac._status_hook(14.9, 5000, lim)["status"] == ac.FRACO
    assert ac._status_hook(90.0, 4999, lim)["motivo"] == "volume_insuficiente"
    assert ac._status_hook(None, 5000, lim)["motivo"] == "sem_plays_3s"


def test_hold_thresholds_and_volume(config):
    lim = ac._limiares(config)
    assert ac._status_hold(30.0, 1000, lim)["status"] == ac.BOM
    assert ac._status_hold(29.9, 1000, lim)["status"] == ac.INCONCLUSIVO
    assert ac._status_hold(17.9, 1000, lim)["status"] == ac.FRACO
    assert ac._status_hold(99.0, 999, lim)["motivo"] == "volume_insuficiente"
    assert ac._status_hold(None, 1000, lim)["motivo"] == "sem_thruplays"


def test_payoff_volume_gates(config):
    lim = ac._limiares(config)
    assert ac._status_payoff(10.0, 29, 500, 10.0, lim)["motivo"] == "poucos_resultados"
    assert ac._status_payoff(10.0, 30, 99, 10.0, lim)["motivo"] == "poucos_cliques"
    assert ac._status_payoff(None, 30, 100, 10.0, lim)["motivo"] == "sem_conversao"


def test_payoff_median_thresholds(config):
    lim = ac._limiares(config)
    # mediana 10 => Bom >= 9, Fraco < 5, intermediário no meio
    assert ac._status_payoff(9.0, 30, 100, 10.0, lim)["status"] == ac.BOM
    assert ac._status_payoff(8.99, 30, 100, 10.0, lim)["status"] == ac.INCONCLUSIVO
    assert ac._status_payoff(4.99, 30, 100, 10.0, lim)["status"] == ac.FRACO
    assert ac._status_payoff(10.0, 30, 100, None, lim)["motivo"] == "sem_mediana"


def test_payoff_absolute_thresholds_override_median(config):
    lim = copy.deepcopy(ac._limiares(config))
    lim["payoff"]["bom_pct"] = 8.0
    lim["payoff"]["fraco_pct"] = 4.0
    assert ac._status_payoff(8.0, 30, 100, 1.0, lim)["status"] == ac.BOM
    assert ac._status_payoff(4.0, 30, 100, 99.0, lim)["status"] == ac.INCONCLUSIVO
    assert ac._status_payoff(3.9, 30, 100, 99.0, lim)["status"] == ac.FRACO


# ---------------------------------------------------------------------
# Status geral
# ---------------------------------------------------------------------
def test_status_geral_vencedor_exige_payoff_conclusivo():
    assert ac._status_geral(_eixos(ac.BOM, ac.BOM, ac.BOM), False, False) == ac.VENCEDOR
    assert (
        ac._status_geral(_eixos(ac.BOM, ac.BOM, ac.INCONCLUSIVO), False, False)
        == ac.ATENCAO
    )


def test_status_geral_pausado_nao_e_vencedor():
    assert ac._status_geral(_eixos(ac.BOM, ac.BOM, ac.BOM), False, True) == ac.ATENCAO


def test_status_geral_aprendizado_forca_inconclusivo():
    assert (
        ac._status_geral(_eixos(ac.BOM, ac.BOM, ac.BOM), True, False)
        == ac.STATUS_INCONCLUSIVO
    )


def test_status_geral_fraco_e_inconclusivo():
    assert (
        ac._status_geral(_eixos(ac.FRACO, ac.INCONCLUSIVO, ac.INCONCLUSIVO), False, False)
        == ac.STATUS_FRACO
    )
    assert ac._status_geral(_eixos(ac.FRACO, ac.BOM, ac.BOM), False, False) == ac.ATENCAO
    assert (
        ac._status_geral(_eixos(ac.INCONCLUSIVO, ac.INCONCLUSIVO, ac.INCONCLUSIVO), False, False)
        == ac.STATUS_INCONCLUSIVO
    )


def test_conflitos_identificam_padroes():
    assert "hook_bom_hold_fraco" in ac._conflitos(_eixos(ac.BOM, ac.FRACO, ac.BOM))
    assert "funil_pago_fraco" in ac._conflitos(_eixos(ac.BOM, ac.BOM, ac.FRACO))
    assert "hook_fraco_hold_bom" in ac._conflitos(_eixos(ac.FRACO, ac.BOM, ac.BOM))
    assert ac._conflitos(_eixos(ac.BOM, ac.BOM, ac.BOM)) == []


def test_taxonomia_travada(config):
    conf = config["classificacao_criativo"]
    assert conf["taxonomia_versao"] == 1
    assert list(conf["perguntas"]) == ["formato", "angulo_cash", "tipo_hook", "tema"]
    esperado = {
        "formato": 9,
        "angulo_cash": 9,
        "tipo_hook": 8,
        "tema": 10,
    }
    for pergunta, total in esperado.items():
        opcoes = conf["perguntas"][pergunta]["opcoes"]
        assert len(opcoes) == total, f"{pergunta}: {len(opcoes)} opções"
        assert "outro" in opcoes
    assert set(conf["perguntas"]["tema"]["opcoes"]) == {
        "whey_proteina",
        "creatina",
        "pre_treino",
        "omega3",
        "vitaminas_minerais",
        "emagrecimento_termogenico",
        "ganho_massa_hipercalorico",
        "recuperacao",
        "saude_bem_estar",
        "outro",
    }


# ---------------------------------------------------------------------
# Medianas e grupos
# ---------------------------------------------------------------------
def test_medianas_respeitam_volumes_minimos(config):
    lim = ac._limiares(config)
    anuncios = [
        _ad("a", cliques_link=1000, cliques=500, resultados=100),
        _ad("b", cliques_link=800, cliques=1000, resultados=40),
        _ad("c", cliques_link=8000, cliques=2000, resultados=5),   # fora do Payoff
        _ad("d", impressoes=4000, cliques=100, cliques_link=100, resultados=10),  # fora do Link CTR
    ]
    medianas = ac._medianas_competitivas(anuncios, lim)
    # Payoff elegível: a = 10%, b = 5%
    assert medianas["payoff_pct"] == pytest.approx(7.5)
    # Link CTR elegível: a = 1%, b = 2%, c = 4%
    assert medianas["link_ctr_pct"] == pytest.approx(2.0)


def test_agrupar_separa_outros_e_limita_tamanho(config):
    lim = ac._limiares(config)
    anuncios = [
        _ad("1", tags={"formato": "depoimento", "angulo_cash": "prova_social"}),
        _ad("2", tags={"formato": "depoimento", "angulo_cash": "prova_social"}),
        _ad("3", tags={"formato": "outro", "angulo_cash": "prova_social"}),
        _ad("4", tags={"formato": "depoimento", "angulo_cash": "outro"}),
    ]
    grupos = ac._agrupar(anuncios, config, {}, lim)
    assert len(grupos["grupos"]) == 1
    assert grupos["grupos"][0]["n_anuncios"] == 2
    assert len(grupos["outros"]) == 2
    assert grupos["grupos_omitidos"] == 0


def test_medianas_por_formato_exigem_tres_elegiveis(config):
    lim = ac._limiares(config)
    anuncios = [
        # depoimento: 3 elegíveis → 4%, 6%, 8% (mediana 6%)
        _ad("d1", resultados=40, cliques_link=1000),  # 4%
        _ad("d2", resultados=60, cliques_link=1000),  # 6%
        _ad("d3", resultados=80, cliques_link=1000),  # 8%
        # avaliação: só 2 elegíveis → fora
        _ad("a1", resultados=50, cliques_link=1000, tags={"formato": "avaliacao"}),
        _ad("a2", resultados=70, cliques_link=1000, tags={"formato": "avaliacao"}),
        # outro: nunca entra na mediana por formato
        _ad("o1", resultados=50, cliques_link=1000, tags={"formato": "outro"}),
        _ad("o2", resultados=60, cliques_link=1000, tags={"formato": "outro"}),
        _ad("o3", resultados=70, cliques_link=1000, tags={"formato": "outro"}),
    ]
    medianas = ac._medianas_por_formato(anuncios, lim)
    assert medianas == {"depoimento": pytest.approx(6.0)}


def test_grupo_usa_mediana_do_formato_quando_ha_base(config):
    lim = ac._limiares(config)
    anuncios = [
        _ad("d1", resultados=40, cliques_link=1000),  # 4%
        _ad("d2", resultados=60, cliques_link=1000),  # 6%
        _ad("d3", resultados=80, cliques_link=1000),  # 8%
    ]
    grupos = ac._agrupar(anuncios, config, {"payoff_pct": 2.0}, lim)
    grupo = grupos["grupos"][0]
    assert grupo["payoff_base"] == "formato"
    assert grupo["base_pequena"] is False
    assert grupo["payoff_mediana_pct"] == pytest.approx(6.0)
    assert "(base pequena)" not in grupo["leitura"]
    assert len(grupo["leitura"]) <= 70


def test_grupo_sem_base_usa_mediana_da_conta_e_marca(config):
    lim = ac._limiares(config)
    anuncios = [
        _ad("d1", resultados=40, cliques_link=1000),
        _ad("d2", resultados=60, cliques_link=1000),
    ]
    grupos = ac._agrupar(anuncios, config, {"payoff_pct": 7.0}, lim)
    grupo = grupos["grupos"][0]
    assert grupo["payoff_base"] == "conta"
    assert grupo["base_pequena"] is True
    assert grupo["payoff_mediana_pct"] == pytest.approx(7.0)
    assert grupo["leitura"].endswith("(base pequena)")
    assert len(grupo["leitura"]) <= 70


def test_agrupar_ordena_por_gasto_e_limita_a_oito(config):
    lim = ac._limiares(config)
    formatos = [k for k in ac._opcoes(config, "formato") if k != "outro"]
    anuncios = [
        _ad(f"ad{i}", gasto=100.0 * (i + 1), tags={"formato": f, "angulo_cash": "story"})
        for i, f in enumerate(formatos)
    ]
    grupos = ac._agrupar(anuncios, config, {}, lim)
    assert len(grupos["grupos"]) == 8
    assert grupos["grupos_omitidos"] == len(formatos) - 8
    gastos = [g["gasto"] for g in grupos["grupos"]]
    assert gastos == sorted(gastos, reverse=True)


# ---------------------------------------------------------------------
# Snapshot completo (fixtures determinísticas)
# ---------------------------------------------------------------------
def test_snapshot_contrato_e_resumo(snapshot_teste):
    snap = snapshot_teste
    for chave in (
        "titulo_capa", "subtitulo_capa", "resumo_executivo", "meta",
        "periodo", "resumo_periodo", "distribuicao_gasto_classificacao",
        "top_anuncios", "bottom_anuncios", "performance_grupos",
        "leitura_eixos", "alertas", "proximos_testes", "ficha_tecnica",
        "anuncios", "medianas", "telemetria",
    ):
        assert chave in snap, f"chave ausente no snapshot: {chave}"

    atual = snap["resumo_periodo"]["atual"]
    assert atual["gasto_total"] == pytest.approx(17100.0)
    assert atual["resultados"] == pytest.approx(465.0)
    assert atual["cpr"] == pytest.approx(36.774, rel=1e-3)
    assert atual["roas"] == pytest.approx(2.367, rel=1e-3)
    var = snap["resumo_periodo"]["variacao_pct"]
    assert var["gasto_total"] == pytest.approx(22.1)
    assert var["resultados"] == pytest.approx(32.9)
    assert var["cpr"] == pytest.approx(-8.1)
    assert var["roas"] == pytest.approx(12.9)

    # decimais com vírgula no resumo e nenhum ponto decimal escapando
    assert "R$ 17.100,00" in snap["resumo_executivo"]
    assert "22,1%" in snap["resumo_executivo"]
    assert "22.1%" not in snap["resumo_executivo"]


def test_snapshot_taxas_agregadas(snapshot_teste):
    total = ac._somar_metricas(snapshot_teste["anuncios"])
    assert total["hook_pct"] == pytest.approx(27.025, rel=1e-3)
    assert total["hold_pct"] == pytest.approx(36.089, rel=1e-3)
    assert total["payoff_pct"] == pytest.approx(7.024, rel=1e-3)
    assert total["link_ctr_pct"] == pytest.approx(0.838, rel=1e-3)


def test_snapshot_status_e_distribuicao(snapshot_teste):
    status = {}
    for anuncio in snapshot_teste["anuncios"]:
        status[anuncio["nome"]] = anuncio["classificacao"]
    assert status["Notícia Urgente — Escândalo"] == ac.VENCEDOR
    assert status["Demo Produto"] == ac.ATENCAO
    assert status["Outro — Institucional"] == ac.STATUS_FRACO
    dist = {d["classificacao"]: d["gasto"] for d in snapshot_teste["distribuicao_gasto_classificacao"]}
    assert dist == {
        ac.VENCEDOR: pytest.approx(12100.0),
        ac.ATENCAO: pytest.approx(4500.0),
        ac.STATUS_FRACO: pytest.approx(500.0),
    }


def test_top_bottom_disjuntos_e_ordenados(snapshot_teste):
    top = [t["nome"] for t in snapshot_teste["top_anuncios"]]
    bottom = [t["nome"] for t in snapshot_teste["bottom_anuncios"]]
    assert top == [
        "Depoimento — Cliente real",
        "Notícia Urgente — Escândalo",
        "Resposta Story V2",
        "Avaliação V1",
        "Resposta Story V1",
    ]
    assert bottom == [
        "Outro — Institucional",
        "Cinco Motivos",
        "Demo Produto",
        "Avaliação V2",
        "Antes e Depois",
    ]
    assert set(top).isdisjoint(bottom)


def test_grupos_do_snapshot(snapshot_teste):
    grupos = snapshot_teste["performance_grupos"]
    assert len(grupos["grupos"]) == 8
    assert len(grupos["outros"]) == 1
    avaliacao = next(g for g in grupos["grupos"] if "Avaliação" in g["label"])
    assert avaliacao["n_anuncios"] == 2
    assert all("outro" not in (g["formato"], g["angulo"]) for g in grupos["grupos"])
    assert grupos["outros"][0]["formato"] == "outro"
    assert grupos["outros"][0]["angulo"] == "outro"
    for grupo in grupos["grupos"] + grupos["outros"]:
        assert grupo["payoff_base"] in {"formato", "conta"}
        assert isinstance(grupo["base_pequena"], bool)
        assert len(grupo["leitura"]) <= 70
        assert grupo["leitura"].endswith("(base pequena)") == grupo["base_pequena"]


def test_anuncio_pausado_nao_entra_no_top(snapshot_teste, bruto_teste, config, mapeamento_teste):
    bruto = copy.deepcopy(bruto_teste)
    bruto["anuncios"][0]["status"] = "PAUSED"
    bruto["anuncios"][0]["effective_status"] = "PAUSED"
    snap = ac.classificar_snapshot(
        bruto, config, mapeamento=mapeamento_teste, anterior=None,
    )
    pausado = next(a for a in snap["anuncios"] if a["nome"] == "Notícia Urgente — Escândalo")
    assert pausado["pausado"] is True
    assert pausado["classificacao"] == ac.ATENCAO
    assert "pausado" in pausado["flags"]
    assert "Notícia Urgente — Escândalo" not in [t["nome"] for t in snap["top_anuncios"]]
    assert any(
        a["tipo"] == "Anúncio pausado com gasto no período" for a in snap["alertas"]
    )


def test_anuncio_novo_e_inconclusivo(snapshot_teste, bruto_teste, config, mapeamento_teste):
    bruto = copy.deepcopy(bruto_teste)
    bruto["anuncios"][1]["criado_em"] = "2026-12-08T12:00:00+00:00"
    snap = ac.classificar_snapshot(
        bruto, config, mapeamento=mapeamento_teste, anterior=None,
    )
    novo = next(a for a in snap["anuncios"] if a["nome"] == "Depoimento — Cliente real")
    assert novo["em_aprendizado"] is True
    assert novo["motivo_aprendizado"]
    assert novo["classificacao"] == ac.STATUS_INCONCLUSIVO
    assert "Depoimento — Cliente real" not in [t["nome"] for t in snap["top_anuncios"]]


def test_anuncio_sem_gasto_e_ignorado(snapshot_teste, bruto_teste, config, mapeamento_teste):
    bruto = copy.deepcopy(bruto_teste)
    bruto["anuncios"][-1]["metricas"]["gasto"] = 0
    snap = ac.classificar_snapshot(
        bruto, config, mapeamento=mapeamento_teste, anterior=None,
    )
    assert len(snap["anuncios"]) == 9
    assert sum(a["metricas"]["gasto"] for a in snap["anuncios"]) == pytest.approx(16600)


def test_sem_mapeamento_e_sem_jev_tudo_outro(bruto_teste, config):
    snap = ac.classificar_snapshot(bruto_teste, config, api_key=None, mapeamento={})
    assert snap["telemetria"]["jev_indisponivel"] is True
    assert all(a["tags"]["formato"] == "outro" for a in snap["anuncios"])
    assert snap["performance_grupos"]["grupos"] == []
    assert len(snap["performance_grupos"]["outros"]) == 1


def test_totais_de_bruto_usa_alcance_da_conta(bruto_teste):
    bruto = copy.deepcopy(bruto_teste)
    bruto["totais_conta"] = {"alcance": 100_000}
    total = ac._totais_de_bruto(bruto)
    assert total["alcance"] == 100_000
    assert total["frequencia"] == pytest.approx(7.9)


def test_leitura_eixos_e_alertas(snapshot_teste):
    leitura = snapshot_teste["leitura_eixos"]
    assert leitura["hook"]["status"] == ac.BOM
    assert leitura["hold"]["status"] == ac.BOM
    assert leitura["payoff"]["status"] == ac.BOM
    assert leitura["contagens"]["hook_bom"] == 9
    assert leitura["contagens"]["hook_fraco"] == 1
    assert len(snapshot_teste["alertas"]) >= 1
    assert all(a["severidade"] in {"CRITICO", "ATENCAO", "OBSERVACAO"} for a in snapshot_teste["alertas"])
    assert 1 <= len(snapshot_teste["proximos_testes"]) <= 3


def test_salvar_snapshot_utf8(snapshot_teste, tmp_path):
    destino = tmp_path / "snap.json"
    ac.salvar_snapshot(snapshot_teste, destino)
    lido = json.loads(destino.read_text(encoding="utf-8"))
    assert lido["titulo_capa"] == snapshot_teste["titulo_capa"]
    assert "Notícia Urgente" in destino.read_text(encoding="utf-8")
