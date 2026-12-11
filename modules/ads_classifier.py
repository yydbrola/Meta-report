# -*- coding: utf-8 -*-
"""Regras determinísticas do relatório de performance Meta Ads.

O módulo não chama a API da Meta. Ele recebe o snapshot bruto produzido por
``meta_ads_extractor`` (anúncios + métricas) e devolve o snapshot final no
contrato do ``pdf_builder``:

- taxas Hook / Hold / Payoff e classificação por volume;
- status geral (VENCEDOR, ATENCAO, FRACO, INCONCLUSIVO);
- agregação por grupo formato + ângulo (com "outros" separado);
- leitura por eixo, alertas, próximos testes e resumo executivo;
- top 5 / bottom 5, distribuição de gasto e ficha técnica.

Tudo aqui é determinístico. A única camada não determinística é o JEV, usado
apenas para preencher tags de criativo ausentes no mapeamento manual.
"""
from __future__ import annotations

import json
import logging
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import classifier_jev

log = logging.getLogger("pipeline.ads")

BOM = "BOM"
FRACO = "FRACO"
INCONCLUSIVO = "INCONCLUSIVO"

VENCEDOR = "VENCEDOR"
ATENCAO = "ATENCAO"
STATUS_FRACO = "FRACO"
STATUS_INCONCLUSIVO = "INCONCLUSIVO"

PERGUNTAS = ("formato", "angulo_cash", "tipo_hook", "tema")
CHAVES_FORMATO = "formato"
CHAVES_ANGULO = "angulo_cash"


# ---------------------------------------------------------------------
# utilidades numéricas e de formatação
# ---------------------------------------------------------------------
def _num(valor: Any, padrao: float = 0.0) -> float:
    try:
        if valor is None or valor == "":
            return padrao
        return float(str(valor).replace(",", ".")) if isinstance(valor, str) else float(valor)
    except (TypeError, ValueError):
        return padrao


def _taxa_pct(numerador: Any, denominador: Any) -> float | None:
    num = _num(numerador)
    den = _num(denominador)
    if den <= 0:
        return None
    return (num / den) * 100.0


def _divisao(numerador: Any, denominador: Any) -> float | None:
    num = _num(numerador)
    den = _num(denominador)
    if den <= 0:
        return None
    return num / den


def _mediana(valores: Iterable[float]) -> float | None:
    lista = sorted(float(v) for v in valores if isinstance(v, (int, float)))
    if not lista:
        return None
    meio = len(lista) // 2
    if len(lista) % 2:
        return lista[meio]
    return (lista[meio - 1] + lista[meio]) / 2.0


def _fmt_moeda(valor: Any, simbolo: str = "R$") -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    txt = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{simbolo} {txt}"


def _fmt_pct(valor: Any) -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"{valor:.1f}%".replace(".", ",")


def _fmt_decimal(valor: Any, sufixo: str = "x") -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"{valor:.2f}{sufixo}".replace(".", ",")


def _fmt_inteiro(valor: Any) -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"{int(round(valor)):,}".replace(",", ".")


def _variacao(atual: Any, anterior: Any) -> float | None:
    a = _num(atual, float("nan"))
    b = _num(anterior, float("nan"))
    if a != a or b != b or b <= 0:
        return None
    return round(((a / b) - 1.0) * 100.0, 1)


def _fmt_variacao(valor: Any) -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"{valor:+.1f}%".replace(".", ",")


# ---------------------------------------------------------------------
# config / taxonomia / mapeamento manual
# ---------------------------------------------------------------------
def _conf(config: dict[str, Any], chave: str, padrao: dict[str, Any] | None = None) -> dict[str, Any]:
    return config.get(chave) or padrao or {}


def _limiares(config: dict[str, Any]) -> dict[str, Any]:
    lim = _conf(config, "limiares")
    return {
        "hook": {
            "bom_pct": _num((lim.get("hook") or {}).get("bom_pct"), 25.0),
            "fraco_pct": _num((lim.get("hook") or {}).get("fraco_pct"), 15.0),
            "min_impressoes": _num((lim.get("hook") or {}).get("min_impressoes"), 5000),
        },
        "hold": {
            "bom_pct": _num((lim.get("hold") or {}).get("bom_pct"), 30.0),
            "fraco_pct": _num((lim.get("hold") or {}).get("fraco_pct"), 18.0),
            "min_3s_plays": _num((lim.get("hold") or {}).get("min_3s_plays"), 1000),
        },
        "payoff": {
            "min_resultados": _num((lim.get("payoff") or {}).get("min_resultados"), 30),
            "min_cliques_link": _num((lim.get("payoff") or {}).get("min_cliques_link"), 100),
            "bom_pct": (lim.get("payoff") or {}).get("bom_pct"),
            "fraco_pct": (lim.get("payoff") or {}).get("fraco_pct"),
            "bom_ratio_mediana": _num(
                (lim.get("payoff") or {}).get("bom_ratio_mediana"), 0.90
            ),
            "fraco_ratio_mediana": _num(
                (lim.get("payoff") or {}).get("fraco_ratio_mediana"), 0.50
            ),
        },
        "link_ctr": {
            "bom_pct": _num((lim.get("link_ctr") or {}).get("bom_pct"), 1.5),
            "fraco_pct": _num((lim.get("link_ctr") or {}).get("fraco_pct"), 0.8),
        },
        "novo_dias": int(_num(lim.get("novo_dias"), 7)),
        "fadiga": {
            "frequencia_min": _num((lim.get("fadiga") or {}).get("frequencia_min"), 3.0),
            "queda_ctr_pct": _num((lim.get("fadiga") or {}).get("queda_ctr_pct"), 30.0),
            "gasto_min": _num((lim.get("fadiga") or {}).get("gasto_min"), 500.0),
        },
        "alertas": {
            "gasto_relevante_pct": _num(
                (lim.get("alertas") or {}).get("gasto_relevante_pct"), 15.0
            ),
            "cpr_ratio_critico": _num(
                (lim.get("alertas") or {}).get("cpr_ratio_critico"), 1.5
            ),
        },
    }


def _perguntas_cfg(config: dict[str, Any]) -> dict[str, Any]:
    return ((config.get("classificacao_criativo") or {}).get("perguntas") or {})


def _opcoes(config: dict[str, Any], pergunta: str) -> dict[str, Any]:
    return (_perguntas_cfg(config).get(pergunta) or {}).get("opcoes") or {}


def _normalizar_texto(texto: str) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in base if not unicodedata.combining(c)).strip().lower()


def _mapa_rotulos(config: dict[str, Any], pergunta: str) -> dict[str, str]:
    mapa: dict[str, str] = {}
    for chave, info in _opcoes(config, pergunta).items():
        mapa[_normalizar_texto(chave)] = chave
        mapa[_normalizar_texto((info or {}).get("rotulo", chave))] = chave
    return mapa


def _tag_valida(config: dict[str, Any], pergunta: str, valor: Any) -> str | None:
    if valor is None or str(valor).strip() == "":
        return None
    return _mapa_rotulos(config, pergunta).get(_normalizar_texto(str(valor)))


def _rotulo(config: dict[str, Any], pergunta: str, chave: str | None) -> str:
    if not chave:
        return "Não classificado"
    info = _opcoes(config, pergunta).get(chave) or {}
    return str(info.get("rotulo") or chave.replace("_", " ").title())


def carregar_mapeamento(
    config: dict[str, Any], caminho: str | Path | None = None
) -> dict[str, Any]:
    """Carrega o mapeamento manual (autoritativo) de criativos.

    Aceita ``{"criativos": {...}}`` ou o dicionário direto. O arquivo é
    opcional; sem ele o JEV preenche as tags que conseguir.
    """
    conf = config.get("classificacao_criativo") or {}
    destino = caminho or conf.get("mapeamento") or "criativos.yaml"
    arq = Path(destino)
    if not arq.is_absolute():
        arq = Path(__file__).resolve().parent.parent / arq
    if not arq.exists():
        log.info("mapeamento de criativos ausente (%s); usando apenas JEV", arq)
        return {}
    try:
        import yaml  # import tardio: o módulo também roda sem PyYAML? Não; requirements inclui.
        dados = yaml.safe_load(arq.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # pragma: no cover - caminho de erro de IO/YAML
        log.warning("mapeamento de criativos inválido (%s): %s", arq, exc)
        return {}
    if isinstance(dados, dict) and isinstance(dados.get("criativos"), dict):
        dados = dados["criativos"]
    return dados if isinstance(dados, dict) else {}


def _buscar_mapeamento(mapeamento: dict[str, Any], anuncio: dict[str, Any]) -> dict[str, Any]:
    """Precedência: creative_id > ad_id > nome (case-insensitive)."""
    chaves = [
        anuncio.get("creative_id"),
        anuncio.get("ad_id"),
        anuncio.get("id"),
        anuncio.get("nome") or anuncio.get("ad_name"),
    ]
    for chave in chaves:
        if chave is None or str(chave).strip() == "":
            continue
        if chave in mapeamento:
            return mapeamento[chave] or {}
    alvo = _normalizar_texto(str(anuncio.get("nome") or anuncio.get("ad_name") or ""))
    for chave, valor in mapeamento.items():
        if _normalizar_texto(chave) == alvo:
            return valor or {}
    return {}


# ---------------------------------------------------------------------
# métricas por anúncio
# ---------------------------------------------------------------------
_ALIASES = {
    "gasto": ("gasto", "spend"),
    "impressoes": ("impressoes", "impressions"),
    "alcance": ("alcance", "reach"),
    "frequencia": ("frequencia", "frequency"),
    "cliques": ("cliques", "clicks"),
    "cliques_link": ("cliques_link", "link_clicks", "inline_link_clicks"),
    "resultados": ("resultados", "results"),
    "valor_compra": ("valor_compra", "purchase_value", "action_values_value"),
    "video_3s": ("video_3s", "video_3_sec_watched_actions", "plays_3s"),
    "thruplays": ("thruplays", "video_thruplay_watched_actions"),
    "p50": ("p50", "video_p50_watched_actions"),
    "tempo_medio": ("tempo_medio", "video_avg_time_watched_actions"),
}


def _met(anuncio: dict[str, Any], chave: str, padrao: float = 0.0) -> float:
    blocos = [anuncio.get("metricas") or {}, anuncio]
    for bloco in blocos:
        for alias in _ALIASES.get(chave, (chave,)):
            if alias in bloco and bloco[alias] is not None:
                return _num(bloco[alias], padrao)
    return padrao


def _metricas_anuncio(anuncio: dict[str, Any]) -> dict[str, Any]:
    gasto = _met(anuncio, "gasto")
    impressoes = _met(anuncio, "impressoes")
    alcance = _met(anuncio, "alcance")
    frequencia = _met(anuncio, "frequencia")
    if frequencia <= 0:
        frequencia = _divisao(impressoes, alcance) or 0.0
    cliques_link = _met(anuncio, "cliques_link")
    resultados = _met(anuncio, "resultados")
    valor_compra = _met(anuncio, "valor_compra")
    video_3s = _met(anuncio, "video_3s")
    thruplays = _met(anuncio, "thruplays")
    return {
        "gasto": gasto,
        "impressoes": impressoes,
        "alcance": alcance,
        "frequencia": frequencia,
        "cliques": _met(anuncio, "cliques"),
        "cliques_link": cliques_link,
        "resultados": resultados,
        "valor_compra": valor_compra,
        "video_3s": video_3s,
        "thruplays": thruplays,
        "p50": _met(anuncio, "p50"),
        "tempo_medio": _met(anuncio, "tempo_medio"),
        "hook_pct": _taxa_pct(video_3s, impressoes),
        "hold_pct": _taxa_pct(thruplays, video_3s),
        "payoff_pct": _taxa_pct(resultados, cliques_link),
        "link_ctr_pct": _taxa_pct(cliques_link, impressoes),
        "cpr": _divisao(gasto, resultados),
        "roas": _divisao(valor_compra, gasto),
    }


def _dias_ativo(anuncio: dict[str, Any], ate: date | None) -> int | None:
    criado = anuncio.get("criado_em") or anuncio.get("created_time")
    if not criado or not ate:
        return None
    try:
        dt = datetime.fromisoformat(str(criado).replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        return None
    return max(0, (ate - dt).days)


def _pausado(anuncio: dict[str, Any]) -> bool:
    status = str(anuncio.get("effective_status") or anuncio.get("status") or "").upper()
    if not status:
        return False
    return status not in ("ACTIVE", "IN_PROCESS")


def _em_aprendizado(
    anuncio: dict[str, Any], config: dict[str, Any], ate: date | None
) -> tuple[bool, str | None]:
    lim = _limiares(config)
    dias = _dias_ativo(anuncio, ate)
    if dias is not None and dias < lim["novo_dias"]:
        return True, f"anúncio com {dias} dia(s) de veiculação (< {lim['novo_dias']})"
    status_adset = str(anuncio.get("adset_status") or "").upper()
    if "LEARNING" in status_adset:
        return True, "ad set em aprendizado"
    status = str(anuncio.get("effective_status") or "").upper()
    if "LEARNING" in status:
        return True, "anúncio em aprendizado"
    return False, None


# ---------------------------------------------------------------------
# classificação dos eixos
# ---------------------------------------------------------------------
def _status_hook(rate: float | None, impressoes: float, lim: dict[str, Any]) -> dict[str, Any]:
    cfg = lim["hook"]
    if impressoes < cfg["min_impressoes"]:
        return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "volume_insuficiente"}
    if rate is None:
        return {"status": INCONCLUSIVO, "taxa_pct": None, "motivo": "sem_plays_3s"}
    if rate >= cfg["bom_pct"]:
        return {"status": BOM, "taxa_pct": rate, "motivo": None}
    if rate < cfg["fraco_pct"]:
        return {"status": FRACO, "taxa_pct": rate, "motivo": "abaixo_do_limiar"}
    return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "faixa_intermediaria"}


def _status_hold(rate: float | None, plays_3s: float, lim: dict[str, Any]) -> dict[str, Any]:
    cfg = lim["hold"]
    if plays_3s < cfg["min_3s_plays"]:
        return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "volume_insuficiente"}
    if rate is None:
        return {"status": INCONCLUSIVO, "taxa_pct": None, "motivo": "sem_thruplays"}
    if rate >= cfg["bom_pct"]:
        return {"status": BOM, "taxa_pct": rate, "motivo": None}
    if rate < cfg["fraco_pct"]:
        return {"status": FRACO, "taxa_pct": rate, "motivo": "abaixo_do_limiar"}
    return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "faixa_intermediaria"}


def _status_payoff(
    rate: float | None,
    resultados: float,
    cliques_link: float,
    mediana_payoff: float | None,
    lim: dict[str, Any],
) -> dict[str, Any]:
    cfg = lim["payoff"]
    if resultados < cfg["min_resultados"]:
        return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "poucos_resultados"}
    if cliques_link < cfg["min_cliques_link"]:
        return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "poucos_cliques"}
    if rate is None:
        return {"status": INCONCLUSIVO, "taxa_pct": None, "motivo": "sem_conversao"}

    bom_abs = cfg.get("bom_pct")
    fraco_abs = cfg.get("fraco_pct")
    if isinstance(bom_abs, (int, float)):
        if rate >= float(bom_abs):
            return {"status": BOM, "taxa_pct": rate, "motivo": None}
        if isinstance(fraco_abs, (int, float)) and rate < float(fraco_abs):
            return {"status": FRACO, "taxa_pct": rate, "motivo": "abaixo_do_limiar"}
        return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "faixa_intermediaria"}

    if mediana_payoff is None or mediana_payoff <= 0:
        return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "sem_mediana"}
    if rate >= mediana_payoff * cfg["bom_ratio_mediana"]:
        return {"status": BOM, "taxa_pct": rate, "motivo": None}
    if rate < mediana_payoff * cfg["fraco_ratio_mediana"]:
        return {"status": FRACO, "taxa_pct": rate, "motivo": "abaixo_da_mediana"}
    return {"status": INCONCLUSIVO, "taxa_pct": rate, "motivo": "faixa_intermediaria"}


def _medianas_competitivas(anuncios: list[dict[str, Any]], lim: dict[str, Any]) -> dict[str, Any]:
    payoff_cfg = lim["payoff"]
    cpr_cfg = lim["payoff"]
    elegiveis_payoff = [
        a["metricas"]["payoff_pct"]
        for a in anuncios
        if a["metricas"]["resultados"] >= payoff_cfg["min_resultados"]
        and a["metricas"]["cliques_link"] >= payoff_cfg["min_cliques_link"]
        and a["metricas"]["payoff_pct"] is not None
    ]
    elegiveis_cpr = [
        a["metricas"]["cpr"]
        for a in anuncios
        if a["metricas"]["resultados"] >= cpr_cfg["min_resultados"]
        and a["metricas"]["cpr"] is not None
    ]
    elegiveis_link = [
        a["metricas"]["link_ctr_pct"]
        for a in anuncios
        if a["metricas"]["impressoes"] >= lim["hook"]["min_impressoes"]
        and a["metricas"]["link_ctr_pct"] is not None
    ]
    return {
        "payoff_pct": _mediana(elegiveis_payoff),
        "cpr": _mediana(elegiveis_cpr),
        "link_ctr_pct": _mediana(elegiveis_link),
    }


MIN_ANUNCIOS_MEDIANA_FORMATO = 3


def _medianas_por_formato(
    anuncios: list[dict[str, Any]], lim: dict[str, Any]
) -> dict[str, float]:
    """Mediana de Payoff por formato, só com base elegível (mín. 3 anúncios).

    Formatos com menos de 3 anúncios elegíveis ficam de fora; nesse caso o
    grupo usa a mediana da conta e recebe a marca "base pequena".
    """
    cfg = lim["payoff"]
    elegiveis: dict[str, list[float]] = {}
    for anuncio in anuncios:
        formato = anuncio["tags"].get("formato") or "outro"
        if formato == "outro":
            continue
        metricas = anuncio["metricas"]
        if (
            metricas["resultados"] >= cfg["min_resultados"]
            and metricas["cliques_link"] >= cfg["min_cliques_link"]
            and metricas["payoff_pct"] is not None
        ):
            elegiveis.setdefault(formato, []).append(metricas["payoff_pct"])
    return {
        formato: mediana
        for formato, valores in elegiveis.items()
        if len(valores) >= MIN_ANUNCIOS_MEDIANA_FORMATO
        and (mediana := _mediana(valores)) is not None
    }


def _status_geral(
    eixos: dict[str, Any],
    em_aprendizado: bool,
    pausado: bool,
) -> str:
    if em_aprendizado:
        return STATUS_INCONCLUSIVO
    valores = [eixos["hook"]["status"], eixos["hold"]["status"], eixos["payoff"]["status"]]
    if all(v == INCONCLUSIVO for v in valores):
        return STATUS_INCONCLUSIVO
    if any(v == FRACO for v in valores) and not any(v == BOM for v in valores):
        return STATUS_FRACO
    if (
        eixos["hook"]["status"] == BOM
        and (eixos["hold"]["status"] == BOM or eixos["payoff"]["status"] == BOM)
        and eixos["payoff"]["status"] != INCONCLUSIVO
        and not any(v == FRACO for v in valores)
    ):
        return ATENCAO if pausado else VENCEDOR
    return ATENCAO


def _conflitos(eixos: dict[str, Any]) -> list[str]:
    hook = eixos["hook"]["status"]
    hold = eixos["hold"]["status"]
    payoff = eixos["payoff"]["status"]
    saida: list[str] = []
    if hook == BOM and hold == FRACO:
        saida.append("hook_bom_hold_fraco")
    if hook == BOM and hold == BOM and payoff == FRACO:
        saida.append("funil_pago_fraco")
    if hook == FRACO and hold == BOM:
        saida.append("hook_fraco_hold_bom")
    if hook == BOM and payoff == FRACO and hold != BOM:
        saida.append("hook_bom_payoff_fraco")
    return saida


# ---------------------------------------------------------------------
# tags de criativo (manual + JEV)
# ---------------------------------------------------------------------
def _resolver_tags(
    anuncio: dict[str, Any],
    config: dict[str, Any],
    api_key: str | None,
    cache: dict[str, Any],
    mapeamento: dict[str, Any],
    telemetria: dict[str, Any],
) -> dict[str, Any]:
    manual = _buscar_mapeamento(mapeamento, anuncio)
    tags: dict[str, Any] = {
        "formato": manual.get("formato"),
        "angulo_cash": manual.get("angulo_cash") or manual.get("angulo"),
        "tipo_hook": manual.get("tipo_hook"),
        "tema": manual.get("tema"),
        "conceito": manual.get("conceito") or manual.get("concept") or "",
        "hook_verbal": manual.get("hook_verbal") or "",
    }
    usou_manual = any(tags[p] for p in PERGUNTAS)
    if usou_manual:
        telemetria["classificados_manual"] += 1

    faltando = [p for p in PERGUNTAS if not _tag_valida(config, p, tags[p])]
    conf = config.get("classificacao_criativo") or {}
    if faltando and conf.get("ativo", True):
        if not api_key:
            telemetria["jev_indisponivel"] = True
        else:
            resultado = None
            try:
                resultado = classifier_jev.classificar_com_cache(
                    anuncio, config, api_key, cache
                )
            except Exception as exc:
                telemetria["jev_erros"] += 1
                telemetria["jev_indisponivel"] = True
                log.warning(
                    "JEV falhou em %s: %s",
                    anuncio.get("nome") or anuncio.get("ad_id"), exc,
                )
            if resultado:
                telemetria["custo_jev_usd"] += float(resultado.get("custo_usd") or 0.0)
                if resultado.get("do_cache"):
                    telemetria["em_cache"] += 1
                tags_jev = classifier_jev.tags_de(resultado)
                for pergunta in PERGUNTAS:
                    if not _tag_valida(config, pergunta, tags[pergunta]):
                        valor = tags_jev.get(pergunta)
                        if _tag_valida(config, pergunta, valor):
                            tags[pergunta] = valor
                telemetria["classificados_jev"] += 1

    for pergunta in PERGUNTAS:
        valida = _tag_valida(config, pergunta, tags[pergunta])
        if valida:
            tags[pergunta] = valida
        else:
            if tags[pergunta]:
                log.warning(
                    "tag '%s' inválida para %s em %s; usando 'outro'",
                    tags[pergunta], pergunta, anuncio.get("nome"),
                )
            tags[pergunta] = "outro"
    return tags


# ---------------------------------------------------------------------
# agregação e leitura
# ---------------------------------------------------------------------
def _somar_metricas(anuncios: list[dict[str, Any]]) -> dict[str, Any]:
    total = {
        "gasto": 0.0,
        "impressoes": 0.0,
        "cliques": 0.0,
        "cliques_link": 0.0,
        "resultados": 0.0,
        "valor_compra": 0.0,
        "video_3s": 0.0,
        "thruplays": 0.0,
    }
    for anuncio in anuncios:
        m = anuncio["metricas"]
        for chave in total:
            total[chave] += _num(m.get(chave))
    total["hook_pct"] = _taxa_pct(total["video_3s"], total["impressoes"])
    total["hold_pct"] = _taxa_pct(total["thruplays"], total["video_3s"])
    total["payoff_pct"] = _taxa_pct(total["resultados"], total["cliques_link"])
    total["link_ctr_pct"] = _taxa_pct(total["cliques_link"], total["impressoes"])
    total["cpr"] = _divisao(total["gasto"], total["resultados"])
    total["roas"] = _divisao(total["valor_compra"], total["gasto"])
    return total


def _status_agregado(
    total: dict[str, Any],
    medianas: dict[str, Any],
    lim: dict[str, Any],
    mediana_payoff: float | None = None,
) -> dict[str, Any]:
    if mediana_payoff is None:
        mediana_payoff = medianas.get("payoff_pct")
    eixos = {
        "hook": _status_hook(total.get("hook_pct"), total.get("impressoes", 0), lim),
        "hold": _status_hold(total.get("hold_pct"), total.get("video_3s", 0), lim),
        "payoff": _status_payoff(
            total.get("payoff_pct"),
            total.get("resultados", 0),
            total.get("cliques_link", 0),
            mediana_payoff,
            lim,
        ),
    }
    return eixos


def _leitura_grupo(eixos: dict[str, Any]) -> str:
    hook = eixos["hook"]["status"]
    hold = eixos["hold"]["status"]
    payoff = eixos["payoff"]["status"]
    if hook == INCONCLUSIVO and hold == INCONCLUSIVO:
        return "Volume insuficiente"
    if hook == BOM and hold == BOM and payoff == BOM:
        return "Funil consistente"
    if hook == BOM and hold == FRACO:
        return "Hook forte, Hold fraco"
    if hook == FRACO:
        return "Hook fraco"
    if hook == BOM and hold == BOM and payoff == FRACO:
        return "Conversão fraca"
    if payoff == INCONCLUSIVO and hook == BOM:
        return "Payoff sem volume"
    if hold == FRACO:
        return "Hold fraco"
    if payoff == FRACO:
        return "Payoff fraco"
    return "Sinais mistos"


def _grupo_item(
    formato: str,
    angulo: str,
    anuncios: list[dict[str, Any]],
    config: dict[str, Any],
    medianas: dict[str, Any],
    lim: dict[str, Any],
    medianas_formato: dict[str, float] | None = None,
) -> dict[str, Any]:
    total = _somar_metricas(anuncios)
    mediana_formato = (medianas_formato or {}).get(formato)
    if mediana_formato is not None:
        mediana_payoff = mediana_formato
        payoff_base = "formato"
        base_pequena = False
    else:
        mediana_payoff = medianas.get("payoff_pct")
        payoff_base = "conta"
        base_pequena = True
    eixos = _status_agregado(total, medianas, lim, mediana_payoff)
    leitura = _leitura_grupo(eixos)
    if base_pequena:
        leitura += " (base pequena)"
    if len(leitura) > 70:
        leitura = leitura[:67].rstrip() + "..."
    return {
        "formato": formato,
        "angulo": angulo,
        "label": f"{_rotulo(config, 'formato', formato)} · {_rotulo(config, 'angulo_cash', angulo)}",
        "n_anuncios": len(anuncios),
        "gasto": total["gasto"],
        "resultados": total["resultados"],
        "impressoes": total["impressoes"],
        "video_3s": total["video_3s"],
        "thruplays": total["thruplays"],
        "cliques_link": total["cliques_link"],
        "hook_pct": total["hook_pct"],
        "hold_pct": total["hold_pct"],
        "payoff_pct": total["payoff_pct"],
        "payoff_mediana_pct": mediana_payoff,
        "payoff_base": payoff_base,
        "base_pequena": base_pequena,
        "link_ctr_pct": total["link_ctr_pct"],
        "cpr": total["cpr"],
        "roas": total["roas"],
        "eixos": eixos,
        "leitura": leitura,
    }


def _agrupar(
    anuncios: list[dict[str, Any]],
    config: dict[str, Any],
    medianas: dict[str, Any],
    lim: dict[str, Any],
) -> dict[str, Any]:
    grupos: dict[tuple[str, str], list[dict[str, Any]]] = {}
    outros: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for anuncio in anuncios:
        formato = anuncio["tags"].get("formato") or "outro"
        angulo = anuncio["tags"].get("angulo_cash") or "outro"
        destino = outros if "outro" in (formato, angulo) else grupos
        destino.setdefault((formato, angulo), []).append(anuncio)

    medianas_formato = _medianas_por_formato(anuncios, lim)
    principais = [
        _grupo_item(f, a, ads, config, medianas, lim, medianas_formato)
        for (f, a), ads in grupos.items()
    ]
    principais.sort(key=lambda g: (-g["gasto"], -g["n_anuncios"], g["label"]))
    secundarios = [
        _grupo_item(f, a, ads, config, medianas, lim, medianas_formato)
        for (f, a), ads in outros.items()
    ]
    secundarios.sort(key=lambda g: (-g["gasto"], -g["n_anuncios"], g["label"]))

    return {
        "grupos": principais[:8],
        "outros": secundarios[:4],
        "grupos_omitidos": max(0, len(principais) - 8),
        "outros_omitidos": max(0, len(secundarios) - 4),
    }


# ---------------------------------------------------------------------
# leitura por eixo
# ---------------------------------------------------------------------
def _contar(anuncios: list[dict[str, Any]], eixo: str, status: str) -> int:
    return sum(1 for a in anuncios if a["eixos"][eixo]["status"] == status)


def _leitura_eixos(
    anuncios: list[dict[str, Any]],
    total: dict[str, Any],
    medianas: dict[str, Any],
    lim: dict[str, Any],
) -> dict[str, Any]:
    hook = total.get("hook_pct")
    hold = total.get("hold_pct")
    payoff = total.get("payoff_pct")
    link_ctr = total.get("link_ctr_pct")
    cpr = total.get("cpr")
    roas = total.get("roas")

    hook_status = _status_hook(hook, total.get("impressoes", 0), lim)
    hold_status = _status_hold(hold, total.get("video_3s", 0), lim)
    payoff_status = _status_payoff(
        payoff, total.get("resultados", 0), total.get("cliques_link", 0),
        medianas.get("payoff_pct"), lim,
    )

    n_hook_bom = _contar(anuncios, "hook", BOM)
    n_hook_fraco = _contar(anuncios, "hook", FRACO)
    n_hold_bom = _contar(anuncios, "hold", BOM)
    n_hold_fraco = _contar(anuncios, "hold", FRACO)
    n_payoff_bom = _contar(anuncios, "payoff", BOM)
    n_payoff_fraco = _contar(anuncios, "payoff", FRACO)

    if hook_status["status"] == BOM:
        diagnostico_hook = (
            f"Hook em {_fmt_pct(hook)} (Bom). {n_hook_bom} anúncio(s) acima de "
            f"{_fmt_pct(lim['hook']['bom_pct'])}; {n_hook_fraco} abaixo de "
            f"{_fmt_pct(lim['hook']['fraco_pct'])}."
        )
        teste_hook = (
            "Manter os hooks vencedores e testar novas aberturas apenas nos "
            "anúncios com Hook fraco."
        )
    elif hook_status["status"] == FRACO:
        diagnostico_hook = (
            f"Hook em {_fmt_pct(hook)} (Fraco). {n_hook_fraco} anúncio(s) abaixo de "
            f"{_fmt_pct(lim['hook']['fraco_pct'])}; o opener não está parando o scroll."
        )
        teste_hook = (
            "Testar 3 aberturas novas (pergunta, afirmação polêmica e demo visual) "
            "com o mesmo corpo para isolar o efeito do hook."
        )
    else:
        diagnostico_hook = (
            f"Hook em {_fmt_pct(hook)} (faixa intermediária). {n_hook_bom} anúncio(s) "
            f"Bom e {n_hook_fraco} Fraco; faltam casos claros para generalizar."
        )
        teste_hook = (
            "Testar variações de abertura nos anúncios com volume suficiente e "
            "comparar dentro do mesmo formato/ângulo."
        )

    if hold_status["status"] == BOM:
        diagnostico_hold = (
            f"Hold em {_fmt_pct(hold)} (Bom). {n_hold_bom} anúncio(s) acima de "
            f"{_fmt_pct(lim['hold']['bom_pct'])}; a retenção pós-hook está saudável."
        )
        teste_hold = (
            "Manter o pacing atual e testar corpo/história apenas onde o Hold "
            "aparece fraco."
        )
    elif hold_status["status"] == FRACO:
        diagnostico_hold = (
            f"Hold em {_fmt_pct(hold)} (Fraco). {n_hold_fraco} anúncio(s) abaixo de "
            f"{_fmt_pct(lim['hold']['fraco_pct'])}; o criativo perde o espectador "
            "depois do hook."
        )
        teste_hold = (
            "Manter o hook vencedor e testar corpo/pacing: corte seco, legenda e "
            "ritmo de 15–30s."
        )
    else:
        diagnostico_hold = (
            f"Hold em {_fmt_pct(hold)} (faixa intermediária). {n_hold_bom} anúncio(s) "
            f"Bom e {n_hold_fraco} Fraco; comparar apenas criativos de duração "
            "semelhante."
        )
        teste_hold = (
            "Testar corpo/pacing nos grupos com Hook forte e Hold intermediário, "
            "sem misturar durações muito diferentes."
        )

    if payoff_status["status"] == BOM:
        diagnostico_payoff = (
            f"Payoff em {_fmt_pct(payoff)} (Bom vs. mediana da conta). "
            f"Link CTR em {_fmt_pct(link_ctr)}, CPA de {_fmt_moeda(cpr)} e "
            f"ROAS de {_fmt_decimal(roas)}."
        )
        teste_payoff = (
            "Manter CTA/oferta atuais e testar uma variação de prova ou redução "
            "de atrito no pós-clique."
        )
    elif payoff_status["status"] == FRACO:
        diagnostico_payoff = (
            f"Payoff em {_fmt_pct(payoff)} (Fraco). Link CTR em {_fmt_pct(link_ctr)}, "
            f"CPA de {_fmt_moeda(cpr)} e ROAS de {_fmt_decimal(roas)}; o funil "
            "pós-clique não converte."
        )
        teste_payoff = (
            "Testar CTA explícito, oferta e landing page; manter o criativo e "
            "isolar a etapa de conversão."
        )
    else:
        diagnostico_payoff = (
            f"Payoff em {_fmt_pct(payoff)} (inconclusivo). Link CTR em "
            f"{_fmt_pct(link_ctr)}, CPA de {_fmt_moeda(cpr)} e ROAS de "
            f"{_fmt_decimal(roas)}; volume de resultados ainda limita a leitura."
        )
        teste_payoff = (
            "Aumentar volume antes de concluir: manter verba nos grupos com "
            "Hook/Hold fortes e medir Payoff com ≥ 30 resultados."
        )

    return {
        "hook": {
            "metrica_nome": "Hook rate (plays de 3s / impressões)",
            "taxa_pct": hook,
            "status": hook_status["status"],
            "o_que_esta_fraco": diagnostico_hook,
            "o_que_testar": teste_hook,
        },
        "hold": {
            "metrica_nome": "Hold rate (ThruPlays / plays de 3s)",
            "taxa_pct": hold,
            "status": hold_status["status"],
            "o_que_esta_fraco": diagnostico_hold,
            "o_que_testar": teste_hold,
        },
        "payoff": {
            "metrica_nome": "Payoff (resultados / cliques no link)",
            "taxa_pct": payoff,
            "status": payoff_status["status"],
            "link_ctr_pct": link_ctr,
            "cpr": cpr,
            "roas": roas,
            "o_que_esta_fraco": diagnostico_payoff,
            "o_que_testar": teste_payoff,
        },
        "contagens": {
            "hook_bom": n_hook_bom,
            "hook_fraco": n_hook_fraco,
            "hold_bom": n_hold_bom,
            "hold_fraco": n_hold_fraco,
            "payoff_bom": n_payoff_bom,
            "payoff_fraco": n_payoff_fraco,
        },
    }


# ---------------------------------------------------------------------
# alertas e próximos testes
# ---------------------------------------------------------------------
def _fadiga(anuncio: dict[str, Any], lim: dict[str, Any]) -> float | None:
    serie = sorted(
        (anuncio.get("serie_diaria") or []),
        key=lambda d: str(d.get("date_start") or d.get("data") or ""),
    )
    if len(serie) < 4:
        return None
    meio = len(serie) // 2
    primeira, segunda = serie[:meio], serie[meio:]

    def ctr(bloco: list[dict[str, Any]]) -> tuple[float, float]:
        cliques = sum(_num(d.get("cliques_link") or d.get("link_clicks")) for d in bloco)
        imp = sum(_num(d.get("impressoes") or d.get("impressions")) for d in bloco)
        return cliques, imp

    c1, i1 = ctr(primeira)
    c2, i2 = ctr(segunda)
    if i1 <= 0 or i2 <= 0:
        return None
    taxa1 = c1 / i1
    taxa2 = c2 / i2
    if taxa1 <= 0:
        return None
    queda = ((taxa1 - taxa2) / taxa1) * 100.0
    if queda < lim["fadiga"]["queda_ctr_pct"]:
        return None
    if anuncio["metricas"]["frequencia"] < lim["fadiga"]["frequencia_min"]:
        return None
    if anuncio["metricas"]["gasto"] < lim["fadiga"]["gasto_min"]:
        return None
    return queda


def _alertas(
    anuncios: list[dict[str, Any]],
    total: dict[str, Any],
    medianas: dict[str, Any],
    lim: dict[str, Any],
) -> list[dict[str, Any]]:
    saida: list[dict[str, Any]] = []
    gasto_total = total.get("gasto") or 0.0
    relevante = gasto_total * lim["alertas"]["gasto_relevante_pct"] / 100.0
    cpr_mediana = medianas.get("cpr")

    for anuncio in anuncios:
        nome = anuncio.get("nome") or anuncio.get("ad_id") or "—"
        m = anuncio["metricas"]
        eixos = anuncio["eixos"]

        if anuncio.get("pausado") and m["gasto"] > 0:
            saida.append({
                "severidade": "ATENCAO",
                "tipo": "Anúncio pausado com gasto no período",
                "anuncio": nome,
                "descricao": (
                    f"{_fmt_moeda(m['gasto'])} investidos e status "
                    f"{anuncio.get('effective_status') or 'pausado'}. Não promover "
                    "como vencedor sem contexto de pausa."
                ),
                "_gasto": m["gasto"],
            })

        if anuncio.get("em_aprendizado") and m["impressoes"] < lim["hook"]["min_impressoes"]:
            saida.append({
                "severidade": "OBSERVACAO",
                "tipo": "Anúncio novo sem volume suficiente",
                "anuncio": nome,
                "descricao": (
                    f"{anuncio.get('motivo_aprendizado') or 'em aprendizado'}; "
                    f"{_fmt_inteiro(m['impressoes'])} impressões e "
                    f"{_fmt_inteiro(m['resultados'])} resultado(s). Leitura inconclusiva."
                ),
                "_gasto": m["gasto"],
            })

        cpr_critico = (
            cpr_mediana is not None
            and m["gasto"] >= relevante
            and (m["cpr"] is None or m["cpr"] > cpr_mediana * lim["alertas"]["cpr_ratio_critico"])
        )
        if cpr_critico:
            cpr_txt = _fmt_moeda(m["cpr"]) if m["cpr"] is not None else "sem resultado"
            share = f"{m['gasto'] / gasto_total * 100:.1f}%".replace(".", ",")
            saida.append({
                "severidade": "CRITICO",
                "tipo": "Gasto alto com resultado baixo",
                "anuncio": nome,
                "descricao": (
                    f"{_fmt_moeda(m['gasto'])} ({share} do gasto) com CPR de "
                    f"{cpr_txt} vs. mediana de {_fmt_moeda(cpr_mediana)}."
                ),
                "_gasto": m["gasto"],
            })

        queda = _fadiga(anuncio, lim)
        if queda is not None:
            saida.append({
                "severidade": "ATENCAO",
                "tipo": "Fadiga criativa",
                "anuncio": nome,
                "descricao": (
                    f"Link CTR caiu {_fmt_pct(queda)} entre a primeira e a segunda "
                    f"metade do período, com frequência de "
                    f"{_fmt_decimal(m['frequencia'], '')}."
                ),
                "_gasto": m["gasto"],
            })

        if eixos["hook"]["status"] == FRACO and m["gasto"] > 0:
            saida.append({
                "severidade": "ATENCAO" if m["gasto"] >= relevante / 2 else "OBSERVACAO",
                "tipo": "Hook abaixo do limiar",
                "anuncio": nome,
                "descricao": (
                    f"Hook de {_fmt_pct(m['hook_pct'])} com "
                    f"{_fmt_inteiro(m['impressoes'])} impressões; testar abertura "
                    "antes de aumentar verba."
                ),
                "_gasto": m["gasto"],
            })

        if eixos["hook"]["status"] == BOM and eixos["hold"]["status"] == FRACO:
            saida.append({
                "severidade": "ATENCAO",
                "tipo": "Hook forte, Hold fraco",
                "anuncio": nome,
                "descricao": (
                    f"Hook de {_fmt_pct(m['hook_pct'])} e Hold de "
                    f"{_fmt_pct(m['hold_pct'])}; manter o hook e testar corpo/pacing."
                ),
                "_gasto": m["gasto"],
            })

        if (
            eixos["hook"]["status"] == BOM
            and eixos["hold"]["status"] == BOM
            and eixos["payoff"]["status"] == FRACO
        ):
            saida.append({
                "severidade": "ATENCAO",
                "tipo": "Funil pós-clique fraco",
                "anuncio": nome,
                "descricao": (
                    f"Hook {_fmt_pct(m['hook_pct'])} e Hold {_fmt_pct(m['hold_pct'])} "
                    f"fortes, mas Payoff de {_fmt_pct(m['payoff_pct'])}; revisar "
                    "CTA, oferta e landing."
                ),
                "_gasto": m["gasto"],
            })

    ordem = {"CRITICO": 0, "ATENCAO": 1, "OBSERVACAO": 2}
    saida.sort(key=lambda a: (ordem.get(a["severidade"], 9), -a.get("_gasto", 0.0)))
    vistos: set[tuple[str, str]] = set()
    final: list[dict[str, Any]] = []
    for alerta in saida:
        chave = (alerta["tipo"], alerta["anuncio"])
        if chave in vistos:
            continue
        vistos.add(chave)
        alerta.pop("_gasto", None)
        final.append(alerta)
        if len(final) >= 6:
            break

    if not final:
        final.append({
            "severidade": "OBSERVACAO",
            "tipo": "Monitoramento",
            "anuncio": "Conta",
            "descricao": (
                "Nenhum alerta crítico no período. Manter a verba nos grupos com "
                "Hook/Hold fortes e acompanhar o Payoff até o volume mínimo."
            ),
        })
    return final


def _proximos_testes(
    anuncios: list[dict[str, Any]],
    total: dict[str, Any],
    leitura: dict[str, Any],
    lim: dict[str, Any],
) -> list[dict[str, Any]]:
    contagens = leitura["contagens"]
    hook_status = leitura["hook"]["status"]
    hold_status = leitura["hold"]["status"]
    payoff_status = leitura["payoff"]["status"]
    link_ctr = total.get("link_ctr_pct")
    candidatos: list[tuple[int, str, str, str]] = []

    if hook_status != BOM or contagens["hook_fraco"] > 0:
        candidatos.append((
            1,
            "Hook",
            "Testar 3 aberturas (pergunta direta, afirmação polêmica e prova "
            "visual) mantendo o mesmo corpo para isolar o efeito do opener.",
            f"Hook rate ≥ {_fmt_pct(lim['hook']['bom_pct'])} com ≥ "
            f"{_fmt_inteiro(lim['hook']['min_impressoes'])} impressões e Hold ≥ "
            f"{_fmt_pct(lim['hold']['bom_pct'])}.",
        ))

    if hold_status != BOM or contagens["hold_fraco"] > 0:
        candidatos.append((
            2,
            "Hold",
            "Manter o hook vencedor e testar corpo/pacing: corte seco, legenda, "
            "ritmo e duração dentro da mesma faixa.",
            f"Hold rate ≥ {_fmt_pct(lim['hold']['bom_pct'])} com ≥ "
            f"{_fmt_inteiro(lim['hold']['min_3s_plays'])} plays de 3s, sem piorar "
            "o Hook.",
        ))

    if (
        payoff_status != BOM
        or contagens["payoff_fraco"] > 0
        or (link_ctr is not None and link_ctr < lim["link_ctr"]["bom_pct"])
    ):
        candidatos.append((
            3,
            "Payoff",
            "Testar CTA explícito, prova e redução de atrito no pós-clique; "
            "manter o criativo para isolar oferta/landing.",
            f"Payoff ≥ mediana da conta e Link CTR ≥ "
            f"{_fmt_pct(lim['link_ctr']['bom_pct'])} com ≥ "
            f"{_fmt_inteiro(lim['payoff']['min_resultados'])} resultados.",
        ))

    if not candidatos:
        candidatos.append((
            4,
            "Escala",
            "Escalar o grupo formato+ângulo com melhor CPR e testar uma variação "
            "de hook no mesmo conceito.",
            "Manter CPR ≤ mediana da conta e ROAS ≥ 1,0x com ≥ 30 resultados.",
        ))

    vistos: set[str] = set()
    saida: list[dict[str, Any]] = []
    for _, eixo, hipotese, criterio in sorted(candidatos):
        if eixo in vistos:
            continue
        vistos.add(eixo)
        saida.append({
            "eixo": eixo,
            "hipotese": hipotese,
            "criterio_sucesso": criterio,
        })
        if len(saida) >= 3:
            break
    return saida


# ---------------------------------------------------------------------
# top / bottom / resumo
# ---------------------------------------------------------------------
def _item_tabela(anuncio: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    eixo_hook = anuncio["eixos"]["hook"]
    return {
        "nome": anuncio.get("nome") or anuncio.get("ad_id") or "—",
        "campanha": anuncio.get("campanha") or anuncio.get("campaign_name") or "—",
        "formato": _rotulo(config, "formato", anuncio["tags"].get("formato")),
        "hook": f"{_fmt_pct(eixo_hook['taxa_pct'])} · {eixo_hook['status']}",
        "gasto": anuncio["metricas"]["gasto"],
        "resultados": anuncio["metricas"]["resultados"],
        "cpr": anuncio["metricas"]["cpr"],
        "roas": anuncio["metricas"]["roas"],
        "classificacao": anuncio["classificacao"],
    }


def _top_bottom(
    anuncios: list[dict[str, Any]], config: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    elegiveis = [
        a for a in anuncios
        if a["metricas"]["gasto"] > 0
        and a["metricas"]["resultados"] > 0
        and not a["em_aprendizado"]
        and not a["pausado"]
    ]
    vencedores = [a for a in elegiveis if a["classificacao"] == VENCEDOR]
    atencao = [a for a in elegiveis if a["classificacao"] == ATENCAO]
    top_pool = vencedores if len(vencedores) >= 5 else vencedores + atencao
    top_pool.sort(key=lambda a: (a["metricas"]["cpr"] or 10**9, -a["metricas"]["resultados"], a["nome"]))
    top = top_pool[:5]
    top_ids = {id(a) for a in top}

    restantes = [
        a for a in anuncios
        if id(a) not in top_ids
        and a["metricas"]["gasto"] > 0
        and not a["em_aprendizado"]
    ]

    def chave_bottom(a: dict[str, Any]) -> tuple:
        cpr = a["metricas"]["cpr"]
        if cpr is None:
            return (0, 0.0, -a["metricas"]["gasto"])
        return (1, -cpr, -a["metricas"]["gasto"])

    restantes.sort(key=chave_bottom)
    bottom = restantes[:5]
    return (
        [_item_tabela(a, config) for a in top],
        [_item_tabela(a, config) for a in bottom],
    )


def _distribuicao(anuncios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordem = [VENCEDOR, ATENCAO, STATUS_FRACO, STATUS_INCONCLUSIVO]
    totais: dict[str, float] = {}
    for anuncio in anuncios:
        totais[anuncio["classificacao"]] = (
            totais.get(anuncio["classificacao"], 0.0) + anuncio["metricas"]["gasto"]
        )
    return [
        {"classificacao": status, "gasto": totais[status]}
        for status in ordem
        if totais.get(status, 0) > 0
    ]


def _resumo_executivo(
    total: dict[str, Any],
    anterior: dict[str, Any] | None,
    leitura: dict[str, Any],
    anuncios: list[dict[str, Any]],
    grupos: dict[str, Any],
    config: dict[str, Any],
    lim: dict[str, Any],
) -> str:
    gasto = total.get("gasto")
    resultados = total.get("resultados")
    cpr = total.get("cpr")
    roas = total.get("roas")
    var = {
        "gasto": _variacao(gasto, (anterior or {}).get("gasto")),
        "resultados": _variacao(resultados, (anterior or {}).get("resultados")),
        "cpr": _variacao(cpr, (anterior or {}).get("cpr")),
        "roas": _variacao(roas, (anterior or {}).get("roas")),
    }
    comparativo = ""
    if anterior and var["gasto"] is not None:
        comparativo = (
            f" vs. período anterior: gasto {_fmt_variacao(var['gasto'])}, "
            f"resultados {_fmt_variacao(var['resultados'])}, CPR "
            f"{_fmt_variacao(var['cpr'])} e ROAS {_fmt_variacao(var['roas'])}"
        )

    contagens = {s: 0 for s in (VENCEDOR, ATENCAO, STATUS_FRACO, STATUS_INCONCLUSIVO)}
    for anuncio in anuncios:
        contagens[anuncio["classificacao"]] += 1

    link_ctr = total.get("link_ctr_pct")
    if leitura["hook"]["status"] == FRACO:
        gargalo = "Hook"
    elif leitura["hold"]["status"] == FRACO:
        gargalo = "Hold"
    elif leitura["payoff"]["status"] == FRACO:
        gargalo = "Payoff"
    elif link_ctr is not None and link_ctr < lim["link_ctr"]["bom_pct"]:
        gargalo = "Link CTR / Payoff"
    else:
        gargalo = "escala"

    return (
        f"A conta investiu {_fmt_moeda(gasto)} e gerou {_fmt_inteiro(resultados)} "
        f"resultado(s), com CPR de {_fmt_moeda(cpr)} e ROAS de {_fmt_decimal(roas)}"
        f"{comparativo}. Hook em {_fmt_pct(total.get('hook_pct'))}, Hold em "
        f"{_fmt_pct(total.get('hold_pct'))} e Payoff em {_fmt_pct(total.get('payoff_pct'))}; "
        f"Link CTR de {_fmt_pct(link_ctr)}. O principal gargalo é {gargalo}. "
        f"Status: {contagens[VENCEDOR]} vencedor(es), {contagens[ATENCAO]} em "
        f"atenção, {contagens[STATUS_FRACO]} fraco(s) e "
        f"{contagens[STATUS_INCONCLUSIVO]} inconclusivo(s); "
        f"{len(grupos.get('grupos') or [])} grupo(s) formato+ângulo com leitura."
    )


# ---------------------------------------------------------------------
# montagem do snapshot final
# ---------------------------------------------------------------------
def _totais_de_bruto(bruto: dict[str, Any]) -> dict[str, Any]:
    anuncios = bruto.get("anuncios") or []
    if anuncios:
        ajustados = [{"metricas": _metricas_anuncio(a)} for a in anuncios]
        total = _somar_metricas(ajustados)
        conta = bruto.get("totais_conta") or {}
        if conta.get("alcance"):
            total["alcance"] = _num(conta.get("alcance"))
            total["frequencia"] = _divisao(total["impressoes"], total["alcance"]) or 0.0
        return total
    totais = bruto.get("totais") or {}
    normalizado = {
        "gasto": _num(totais.get("gasto") or totais.get("gasto_total") or totais.get("spend")),
        "impressoes": _num(totais.get("impressoes") or totais.get("impressions")),
        "cliques": _num(totais.get("cliques") or totais.get("clicks")),
        "cliques_link": _num(totais.get("cliques_link") or totais.get("link_clicks")),
        "resultados": _num(totais.get("resultados") or totais.get("results")),
        "valor_compra": _num(totais.get("valor_compra") or totais.get("purchase_value")),
        "video_3s": _num(totais.get("video_3s") or totais.get("plays_3s")),
        "thruplays": _num(totais.get("thruplays")),
    }
    normalizado["hook_pct"] = _taxa_pct(normalizado["video_3s"], normalizado["impressoes"])
    normalizado["hold_pct"] = _taxa_pct(normalizado["thruplays"], normalizado["video_3s"])
    normalizado["payoff_pct"] = _taxa_pct(normalizado["resultados"], normalizado["cliques_link"])
    normalizado["link_ctr_pct"] = _taxa_pct(normalizado["cliques_link"], normalizado["impressoes"])
    normalizado["cpr"] = _divisao(normalizado["gasto"], normalizado["resultados"])
    normalizado["roas"] = _divisao(normalizado["valor_compra"], normalizado["gasto"])
    return normalizado


def _resumo_periodo(
    total: dict[str, Any], anterior: dict[str, Any] | None
) -> dict[str, Any]:
    def bloco(t: dict[str, Any] | None) -> dict[str, Any]:
        if not t:
            return {"gasto_total": None, "resultados": None, "cpr": None, "roas": None}
        return {
            "gasto_total": t.get("gasto"),
            "resultados": t.get("resultados"),
            "cpr": t.get("cpr"),
            "roas": t.get("roas"),
        }

    atual = bloco(total)
    prev = bloco(anterior)
    return {
        "atual": atual,
        "anterior": prev,
        "variacao_pct": {
            "gasto_total": _variacao(atual["gasto_total"], prev["gasto_total"]),
            "resultados": _variacao(atual["resultados"], prev["resultados"]),
            "cpr": _variacao(atual["cpr"], prev["cpr"]),
            "roas": _variacao(atual["roas"], prev["roas"]),
        },
    }


def _periodo_label(
    desde: str | None, ate: str | None, fallback: str = "[PERIODO_ATUAL]"
) -> str:
    def fmt(iso: str | None) -> str | None:
        if not iso:
            return None
        try:
            return datetime.fromisoformat(str(iso)).strftime("%d/%m/%Y")
        except ValueError:
            return str(iso)

    d, a = fmt(desde), fmt(ate)
    if d and a:
        return f"{d} a {a}"
    return d or a or fallback


def _ficha_tecnica(
    config: dict[str, Any],
    telemetria: dict[str, Any],
    lim: dict[str, Any],
) -> dict[str, Any]:
    meta = config.get("meta") or {}
    conf_jev = config.get("classificacao_criativo") or {}
    custo = float(telemetria.get("custo_jev_usd") or 0.0)
    modelos = "Regras determinísticas"
    if conf_jev.get("ativo", True):
        modelos += f" + JEV {conf_jev.get('modelo', 'typesafe/jev-1.13')}"
    return {
        "janela_atribuicao": meta.get("janela_atribuicao") or "[JANELA_ATRIBUICAO]",
        "modelos_usados": modelos,
        "custos_execucao": f"US$ {custo:.4f}".replace(".", ","),
        "custo_por_camada": (
            [("Classificação criativa (JEV)", custo)] if custo > 0 else []
        ),
        "metodologia": (
            "Hook = plays de 3s / impressões; Hold = ThruPlays / plays de 3s; "
            "Payoff = resultados / cliques no link. Comparações de grupo dentro "
            "de formato + ângulo. Volumes mínimos: "
            f"{_fmt_inteiro(lim['hook']['min_impressoes'])} impressões, "
            f"{_fmt_inteiro(lim['hold']['min_3s_plays'])} plays de 3s e "
            f"{_fmt_inteiro(lim['payoff']['min_resultados'])} resultados."
        ),
        "limitacoes": (
            "Sem retenção segundo a segundo (apenas quartis de vídeo); resultados "
            "dependem do tipo de ação configurado; o JEV cai para 'outro' quando "
            "a confiança é < 0,60 ou o criativo não está mapeado."
        ),
    }


def classificar_snapshot(
    bruto: dict[str, Any],
    config: dict[str, Any],
    api_key: str | None = None,
    cache: dict[str, Any] | None = None,
    mapeamento: dict[str, Any] | None = None,
    anterior: dict[str, Any] | None = None,
    data_geracao: str | None = None,
) -> dict[str, Any]:
    """Transforma o snapshot bruto no snapshot final do relatório."""
    cache = cache if cache is not None else {}
    mapeamento = mapeamento if mapeamento is not None else carregar_mapeamento(config)
    lim = _limiares(config)
    periodo = bruto.get("periodo") or {}
    desde = periodo.get("desde")
    ate_iso = periodo.get("ate")
    try:
        ate_date = datetime.fromisoformat(str(ate_iso)).date() if ate_iso else None
    except ValueError:
        ate_date = None

    telemetria = {
        "anuncios": 0,
        "classificados_manual": 0,
        "classificados_jev": 0,
        "em_cache": 0,
        "jev_erros": 0,
        "jev_indisponivel": False,
        "custo_jev_usd": 0.0,
    }

    anuncios: list[dict[str, Any]] = []
    for bruto_anuncio in bruto.get("anuncios") or []:
        metricas = _metricas_anuncio(bruto_anuncio)
        if metricas["gasto"] <= 0:
            continue
        anuncio = dict(bruto_anuncio)
        anuncio["metricas"] = metricas
        anuncio["tags"] = _resolver_tags(
            bruto_anuncio, config, api_key, cache, mapeamento, telemetria
        )
        em_aprendizado, motivo = _em_aprendizado(bruto_anuncio, config, ate_date)
        anuncio["em_aprendizado"] = em_aprendizado
        anuncio["motivo_aprendizado"] = motivo
        anuncio["pausado"] = _pausado(bruto_anuncio)
        anuncios.append(anuncio)

    telemetria["anuncios"] = len(anuncios)
    telemetria["custo_classificacao_usd"] = round(telemetria["custo_jev_usd"], 6)
    telemetria["custo_total_usd"] = telemetria["custo_classificacao_usd"]

    medianas = _medianas_competitivas(anuncios, lim)
    for anuncio in anuncios:
        m = anuncio["metricas"]
        eixos = {
            "hook": _status_hook(m["hook_pct"], m["impressoes"], lim),
            "hold": _status_hold(m["hold_pct"], m["video_3s"], lim),
            "payoff": _status_payoff(
                m["payoff_pct"], m["resultados"], m["cliques_link"],
                medianas.get("payoff_pct"), lim,
            ),
        }
        anuncio["eixos"] = eixos
        anuncio["conflitos"] = _conflitos(eixos)
        anuncio["classificacao"] = _status_geral(
            eixos, anuncio["em_aprendizado"], anuncio["pausado"]
        )
        flags = []
        if anuncio["em_aprendizado"]:
            flags.append("em_aprendizado")
        if anuncio["pausado"]:
            flags.append("pausado")
        if any(e["status"] == INCONCLUSIVO and e.get("motivo") == "volume_insuficiente"
               for e in eixos.values()):
            flags.append("volume_baixo")
        flags.extend(anuncio["conflitos"])
        anuncio["flags"] = flags

    total = _somar_metricas(anuncios)
    anterior_total = _totais_de_bruto(anterior) if anterior else None
    leitura = _leitura_eixos(anuncios, total, medianas, lim)
    grupos = _agrupar(anuncios, config, medianas, lim)
    top, bottom = _top_bottom(anuncios, config)
    meta_conf = config.get("meta") or {}
    meta_bruto = bruto.get("meta") or {}
    periodo_anterior = (anterior or {}).get("periodo") or {}

    snapshot = {
        "titulo_capa": "RELATÓRIO DE PERFORMANCE — META ADS",
        "subtitulo_capa": (
            f"Análise comparativa do período {_periodo_label(desde, ate_iso)}"
            + (
                f" vs. {_periodo_label(periodo_anterior.get('desde'), periodo_anterior.get('ate'), 'Sem base anterior')}"
                if anterior_total else " (sem base anterior)"
            )
        ),
        "resumo_executivo": _resumo_executivo(
            total, anterior_total, leitura, anuncios, grupos, config, lim
        ),
        "meta": {
            "conta_nome": (
                meta_bruto.get("conta_nome")
                or meta_conf.get("conta_nome")
                or "[CONTA_NOME]"
            ),
            "conta_id": (
                meta_bruto.get("conta_id")
                or meta_conf.get("conta_id")
                or "[CONTA_ID]"
            ),
            "moeda": (
                meta_bruto.get("moeda")
                or meta_conf.get("moeda_simbolo")
                or "R$"
            ),
            "periodo_atual": _periodo_label(desde, ate_iso),
            "periodo_anterior": (
                _periodo_label(
                    periodo_anterior.get("desde"),
                    periodo_anterior.get("ate"),
                    "Sem base anterior",
                )
                if anterior_total else "Sem base anterior"
            ),
            "data_geracao": data_geracao or datetime.now(timezone.utc).isoformat(),
        },
        "periodo": {"desde": desde, "ate": ate_iso},
        "resumo_periodo": _resumo_periodo(total, anterior_total),
        "distribuicao_gasto_classificacao": _distribuicao(anuncios),
        "top_anuncios": top,
        "bottom_anuncios": bottom,
        "performance_grupos": grupos,
        "leitura_eixos": leitura,
        "alertas": _alertas(anuncios, total, medianas, lim),
        "proximos_testes": _proximos_testes(anuncios, total, leitura, lim),
        "ficha_tecnica": _ficha_tecnica(config, telemetria, lim),
        "anuncios": anuncios,
        "medianas": medianas,
        "telemetria": telemetria,
    }
    return snapshot


def salvar_snapshot(snapshot: dict[str, Any], caminho: str | Path) -> Path:
    """Grava o snapshot final em JSON (UTF-8)."""
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return destino
