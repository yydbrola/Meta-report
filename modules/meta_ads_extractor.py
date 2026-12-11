# -*- coding: utf-8 -*-
"""Extração de performance da Meta Ads API (Graph API).

Responsabilidades:
- resolver token e período (atual + anterior de mesmo tamanho);
- buscar anúncios, insights agregados por anúncio e série diária;
- normalizar actions/action_values e métricas de vídeo;
- gravar snapshots brutos imutáveis por período exato.

O módulo não classifica criativos nem monta o relatório. Ele devolve um
dicionário "bruto" consumido por ``ads_classifier.classificar_snapshot``.

Observação: os nomes de campos da Graph API mudam entre versões. O comando
``python main.py --verificar-campos`` faz uma chamada mínima e lista o que a
conta realmente devolve, sem gerar PDF.
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger("pipeline.meta")

CAMPOS_ANUNCIOS = (
    "id,name,status,effective_status,created_time,"
    "campaign{id,name},adset{id,name,effective_status},"
    "creative{id,name,title,body,call_to_action_type,object_story_spec}"
)

CAMPOS_INSIGHTS = (
    "ad_id,ad_name,campaign_name,adset_name,"
    "spend,impressions,reach,frequency,clicks,inline_link_clicks,"
    "actions,action_values,"
    "video_thruplay_watched_actions,"
    "video_p25_watched_actions,video_p50_watched_actions,"
    "video_p75_watched_actions,video_avg_time_watched_actions,"
    "date_start,date_stop"
)

CAMPOS_DIARIOS = (
    "ad_id,spend,impressions,inline_link_clicks,actions,"
    "video_thruplay_watched_actions,date_start"
)


class ErroMeta(Exception):
    """Falha de configuração, transporte ou resposta terminal da Meta."""


# ---------------------------------------------------------------------
# utilidades
# ---------------------------------------------------------------------
def _num(valor: Any, padrao: float = 0.0) -> float:
    try:
        if valor is None or valor == "":
            return padrao
        if isinstance(valor, str):
            return float(valor.replace(",", "."))
        return float(valor)
    except (TypeError, ValueError):
        return padrao


def _taxa(numerador: Any, denominador: Any) -> float | None:
    num = _num(numerador)
    den = _num(denominador)
    if den <= 0:
        return None
    return num / den


def _label_periodo(desde: str, ate: str) -> str:
    def fmt(iso: str) -> str:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y")

    return f"{fmt(desde)} a {fmt(ate)}"


def _data(valor: Any) -> date:
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    if isinstance(valor, datetime):
        return valor.date()
    return datetime.fromisoformat(str(valor)).date()


def calcular_periodos(
    config: dict[str, Any],
    hoje: date | str | None = None,
    desde: str | None = None,
    ate: str | None = None,
) -> dict[str, Any]:
    """Calcula período atual e anterior de mesmo tamanho.

    Por padrão o período termina ontem (último dia completo). ``desde``/``ate``
    explícitos vencem o cálculo automático.
    """
    conf = config.get("periodo") or {}
    dias = max(1, int(_num(conf.get("dias"), 7)))
    fuso = ZoneInfo(str(conf.get("fuso") or "America/Sao_Paulo"))
    if hoje is None:
        hoje_dt = datetime.now(fuso).date()
    else:
        hoje_dt = _data(hoje)

    if ate:
        ate_dt = _data(ate)
    else:
        incluir_hoje = bool(conf.get("incluir_dia_atual", False))
        ate_dt = hoje_dt if incluir_hoje else hoje_dt - timedelta(days=1)

    if desde:
        desde_dt = _data(desde)
    else:
        desde_dt = ate_dt - timedelta(days=dias - 1)

    if desde_dt > ate_dt:
        raise ErroMeta(
            f"período inválido: desde {desde_dt.isoformat()} > ate {ate_dt.isoformat()}"
        )
    tamanho = (ate_dt - desde_dt).days + 1
    prev_ate = desde_dt - timedelta(days=1)
    prev_desde = prev_ate - timedelta(days=tamanho - 1)

    def bloco(d: date, a: date) -> dict[str, str]:
        return {
            "desde": d.isoformat(),
            "ate": a.isoformat(),
            "label": _label_periodo(d.isoformat(), a.isoformat()),
        }

    return {
        "atual": bloco(desde_dt, ate_dt),
        "anterior": bloco(prev_desde, prev_ate),
        "dias": tamanho,
    }


def resolver_token(config: dict[str, Any]) -> str:
    conf = config.get("meta") or {}
    nome = str(conf.get("token_env") or "META_ACCESS_TOKEN")
    token = os.environ.get(nome, "").strip()
    if not token:
        raise ErroMeta(
            f"{nome} não definido. Defina a variável de ambiente com um token "
            "de System User ou usuário com acesso à conta de anúncios."
        )
    return token


def _conta_id(config: dict[str, Any]) -> str:
    conta = str((config.get("meta") or {}).get("conta_id") or "").strip()
    if not conta or "SUBSTITUA" in conta.upper():
        raise ErroMeta(
            "config.meta.conta_id ainda está no placeholder. Use o ID real "
            "(formato act_1234567890)."
        )
    return conta


def _url(config: dict[str, Any], caminho: str) -> str:
    meta = config.get("meta") or {}
    base = str(meta.get("base_url") or "https://graph.facebook.com").rstrip("/")
    versao = str(meta.get("api_version") or "v23.0").strip("/")
    return f"{base}/{versao}/{caminho.lstrip('/')}"


# ---------------------------------------------------------------------
# HTTP com retry limitado
# ---------------------------------------------------------------------
def _get_json(
    url: str,
    params: dict[str, Any] | None,
    token: str,
    config: dict[str, Any],
) -> dict[str, Any]:
    meta = config.get("meta") or {}
    tentativas = max(1, int(_num(meta.get("max_tentativas"), 5)))
    timeout = max(5.0, _num(meta.get("timeout_seg"), 30.0))
    backoff_base = max(0.1, _num(meta.get("backoff_base_seg"), 1.0))
    backoff_max = max(backoff_base, _num(meta.get("backoff_max_seg"), 60.0))
    auth_modo = str(meta.get("auth") or "bearer").lower()
    headers = {"Accept": "application/json"}
    params = dict(params or {})
    if auth_modo == "param":
        params["access_token"] = token
    else:
        headers["Authorization"] = f"Bearer {token}"

    ultimo = "falha desconhecida"
    for tentativa in range(1, tentativas + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            ultimo = f"transporte: {exc}"
            if tentativa >= tentativas:
                break
            time.sleep(min(backoff_max, backoff_base * (2 ** (tentativa - 1))))
            continue

        if resp.ok:
            try:
                corpo = resp.json()
            except ValueError as exc:
                raise ErroMeta(f"HTTP 200 sem JSON: {exc}") from exc
            if isinstance(corpo, dict) and corpo.get("error"):
                erro = corpo["error"]
                codigo = int(_num(erro.get("code"), 0)) if isinstance(erro, dict) else 0
                mensagem = erro.get("message") if isinstance(erro, dict) else str(erro)
                if codigo in (1, 2, 4, 17, 32, 341, 613) or 80000 <= codigo <= 80006:
                    ultimo = f"erro {codigo}: {mensagem}"
                    if tentativa >= tentativas:
                        break
                    time.sleep(min(backoff_max, backoff_base * (2 ** (tentativa - 1))))
                    continue
                raise ErroMeta(f"erro Meta {codigo}: {mensagem}")
            return corpo

        corpo_txt = resp.text[:500]
        retry_after = resp.headers.get("Retry-After")
        if resp.status_code in (408, 429) or resp.status_code >= 500:
            ultimo = f"HTTP {resp.status_code}: {corpo_txt}"
            espera = _num(retry_after, 0.0)
            if espera <= 0:
                espera = min(backoff_max, backoff_base * (2 ** (tentativa - 1)))
                espera += random.uniform(0, 1)
            if tentativa < tentativas:
                time.sleep(espera)
            continue
        raise ErroMeta(f"HTTP {resp.status_code}: {corpo_txt}")

    raise ErroMeta(f"esgotaram {tentativas} tentativa(s); última falha: {ultimo}")


def _paginar(
    url: str,
    params: dict[str, Any],
    token: str,
    config: dict[str, Any],
    max_registros: int = 20000,
) -> list[dict[str, Any]]:
    dados: list[dict[str, Any]] = []
    proxima: str | None = url
    params_atuais: dict[str, Any] | None = params
    paginas = 0
    while proxima:
        corpo = _get_json(proxima, params_atuais, token, config)
        dados.extend(item for item in (corpo.get("data") or []) if isinstance(item, dict))
        if len(dados) >= max_registros:
            log.warning("paginação interrompida em %d registros", len(dados))
            break
        proxima = ((corpo.get("paging") or {}).get("next")) or None
        params_atuais = None
        paginas += 1
        if paginas > 500:
            log.warning("paginação interrompida em 500 páginas")
            break
    return dados


# ---------------------------------------------------------------------
# parsing de actions / vídeo
# ---------------------------------------------------------------------
def _lista_acoes(valor: Any) -> list[dict[str, Any]]:
    if isinstance(valor, list):
        return [item for item in valor if isinstance(item, dict)]
    if isinstance(valor, dict):
        return [valor]
    return []


def extrair_resultados(actions: Any, tipos: list[str] | tuple[str, ...]) -> float:
    """Soma apenas o primeiro tipo de ação presente na lista de prioridade."""
    lista = _lista_acoes(actions)
    if not lista or not tipos:
        return 0.0
    disponiveis = {str(item.get("action_type") or "") for item in lista}
    for tipo in tipos:
        if tipo in disponiveis:
            return sum(
                _num(item.get("value"))
                for item in lista
                if str(item.get("action_type") or "") == tipo
            )
    return 0.0


def extrair_valor(actions: Any, tipos: list[str] | tuple[str, ...]) -> float:
    return extrair_resultados(actions, tipos)


def extrair_video(valor: Any) -> float:
    return sum(_num(item.get("value")) for item in _lista_acoes(valor))


def extrair_video_media(valor: Any) -> float:
    valores = [_num(item.get("value")) for item in _lista_acoes(valor)]
    return max(valores) if valores else 0.0


def extrair_video_3s(row: dict[str, Any]) -> float:
    """Extrai as visualizações de 3 segundos de uma linha de insights.

    Na Graph API v23.0 as views de 3s vêm em ``actions`` com
    ``action_type`` igual a ``video_view``. O field dedicado
    ``video_3_sec_watched_actions`` não é mais aceito no parâmetro
    ``fields``; ele fica apenas como fallback para respostas antigas.
    """
    actions = row.get("actions") or []
    if any(
        str(item.get("action_type") or "") == "video_view"
        for item in _lista_acoes(actions)
    ):
        return extrair_resultados(actions, ["video_view"])
    return extrair_video(row.get("video_3_sec_watched_actions"))


def normalizar_insight(
    row: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    meta = config.get("meta") or {}
    tipos_resultado = meta.get("resultado_acoes") or []
    tipos_valor = meta.get("valor_acoes") or []
    actions = row.get("actions") or []
    inp = _num(row.get("inline_link_clicks"), -1.0)
    if inp < 0:
        inp = extrair_resultados(actions, ["link_click"])
    gasto = _num(row.get("spend"))
    impressoes = _num(row.get("impressions"))
    cliques = _num(row.get("clicks"))
    resultados = extrair_resultados(actions, tipos_resultado)
    valor = extrair_valor(row.get("action_values") or [], tipos_valor)
    video_3s = extrair_video_3s(row)
    thruplays = extrair_video(row.get("video_thruplay_watched_actions"))
    p50 = extrair_video(row.get("video_p50_watched_actions"))
    tempo_medio = extrair_video_media(row.get("video_avg_time_watched_actions"))
    return {
        "gasto": gasto,
        "impressoes": impressoes,
        "alcance": _num(row.get("reach")),
        "frequencia": _num(row.get("frequency")),
        "cliques": cliques,
        "cliques_link": max(0.0, inp),
        "resultados": resultados,
        "valor_compra": valor,
        "video_3s": video_3s,
        "thruplays": thruplays,
        "p50": p50,
        "tempo_medio": tempo_medio,
        "cpm": (gasto / impressoes * 1000.0) if impressoes > 0 else None,
        "cpc": (gasto / cliques) if cliques > 0 else None,
        "ctr": (cliques / impressoes * 100.0) if impressoes > 0 else None,
        "link_ctr_pct": (
            (max(0.0, inp) / impressoes * 100.0) if impressoes > 0 else None
        ),
        "date_start": row.get("date_start"),
        "date_stop": row.get("date_stop"),
    }


# ---------------------------------------------------------------------
# normalização de anúncios
# ---------------------------------------------------------------------
def _texto_criativo(creative: dict[str, Any] | None) -> dict[str, str]:
    creative = creative or {}
    titulo = str(creative.get("title") or "").strip()
    texto = str(creative.get("body") or "").strip()
    cta = str(creative.get("call_to_action_type") or "").strip()
    spec = creative.get("object_story_spec") or {}
    for bloco in ("link_data", "video_data", "photo_data"):
        dados = spec.get(bloco) or {}
        if not titulo:
            titulo = str(dados.get("name") or dados.get("title") or "").strip()
        if not texto:
            texto = str(dados.get("message") or dados.get("description") or "").strip()
        if not cta:
            cta = str((dados.get("call_to_action") or {}).get("type") or "").strip()
    if not titulo and not texto:
        asset = spec.get("asset_feed_spec") or {}
        titulos = asset.get("titles") or []
        corpos = asset.get("bodies") or []
        if titulos:
            titulo = str((titulos[0] or {}).get("text") or "").strip()
        if corpos:
            texto = str((corpos[0] or {}).get("text") or "").strip()
    return {"titulo": titulo, "texto": texto, "cta": cta}


def _status_efetivo(ad: dict[str, Any], adset: dict[str, Any]) -> str:
    return str(
        ad.get("effective_status")
        or adset.get("effective_status")
        or ad.get("status")
        or ""
    ).upper()


def normalizar_anuncio(
    ad: dict[str, Any],
    insight: dict[str, Any] | None,
    config: dict[str, Any],
    serie_diaria: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    campanha = ad.get("campaign") or {}
    adset = ad.get("adset") or {}
    creative = ad.get("creative") or {}
    if not isinstance(campanha, dict):
        campanha = {}
    if not isinstance(adset, dict):
        adset = {}
    if not isinstance(creative, dict):
        creative = {}
    metricas = normalizar_insight(insight or {}, config)
    efetivo = _status_efetivo(ad, adset)
    return {
        "ad_id": str(ad.get("id") or (insight or {}).get("ad_id") or ""),
        "nome": str(
            ad.get("name")
            or (insight or {}).get("ad_name")
            or "Anúncio sem nome"
        ),
        "status": str(ad.get("status") or "").upper(),
        "effective_status": efetivo,
        "adset_status": str(adset.get("effective_status") or "").upper(),
        "criado_em": ad.get("created_time"),
        "campanha": str(
            campanha.get("name") or (insight or {}).get("campaign_name") or "—"
        ),
        "adset": str(adset.get("name") or (insight or {}).get("adset_name") or "—"),
        "creative_id": str(creative.get("id") or ""),
        "criativo": _texto_criativo(creative),
        "metricas": metricas,
        "serie_diaria": serie_diaria or [],
    }


def mesclar_anuncios(
    ads: list[dict[str, Any]],
    insights: list[dict[str, Any]],
    diarios: list[dict[str, Any]],
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    por_ad = {
        str(row.get("ad_id") or ""): row
        for row in insights
        if row.get("ad_id") is not None
    }
    serie_por_ad: dict[str, list[dict[str, Any]]] = {}
    for row in diarios:
        ad_id = str(row.get("ad_id") or "")
        if not ad_id:
            continue
        serie_por_ad.setdefault(ad_id, []).append({
            "date_start": row.get("date_start"),
            "gasto": _num(row.get("spend")),
            "impressoes": _num(row.get("impressions")),
            "cliques_link": _num(row.get("inline_link_clicks")),
            "resultados": extrair_resultados(
                row.get("actions") or [],
                (config.get("meta") or {}).get("resultado_acoes") or [],
            ),
            "video_3s": extrair_video_3s(row),
            "thruplays": extrair_video(row.get("video_thruplay_watched_actions")),
        })

    anuncios: list[dict[str, Any]] = []
    vistos: set[str] = set()
    for ad in ads:
        ad_id = str(ad.get("id") or "")
        vistos.add(ad_id)
        anuncios.append(
            normalizar_anuncio(
                ad,
                por_ad.get(ad_id),
                config,
                sorted(serie_por_ad.get(ad_id) or [], key=lambda d: str(d.get("date_start") or "")),
            )
        )

    # Insights de anúncios que não vieram na listagem (arquivados/excluídos).
    for ad_id, row in por_ad.items():
        if not ad_id or ad_id in vistos:
            continue
        sintetico = {
            "id": ad_id,
            "name": row.get("ad_name") or "Anúncio sem nome",
            "status": "",
            "effective_status": "",
            "campaign": {"name": row.get("campaign_name") or "—"},
            "adset": {"name": row.get("adset_name") or "—"},
        }
        anuncios.append(
            normalizar_anuncio(
                sintetico,
                row,
                config,
                sorted(serie_por_ad.get(ad_id) or [], key=lambda d: str(d.get("date_start") or "")),
            )
        )
    return anuncios


def totais_de_anuncios(anuncios: list[dict[str, Any]]) -> dict[str, Any]:
    total = {
        "gasto": 0.0,
        "impressoes": 0.0,
        "cliques": 0.0,
        "cliques_link": 0.0,
        "resultados": 0.0,
        "valor_compra": 0.0,
        "video_3s": 0.0,
        "thruplays": 0.0,
        "alcance": 0.0,
    }
    for anuncio in anuncios:
        m = anuncio.get("metricas") or {}
        for chave in total:
            total[chave] += _num(m.get(chave))
    total["hook_pct"] = (_taxa(total["video_3s"], total["impressoes"]) or 0.0) * 100.0
    total["hold_pct"] = (_taxa(total["thruplays"], total["video_3s"]) or 0.0) * 100.0
    total["payoff_pct"] = (_taxa(total["resultados"], total["cliques_link"]) or 0.0) * 100.0
    total["link_ctr_pct"] = (_taxa(total["cliques_link"], total["impressoes"]) or 0.0) * 100.0
    total["cpr"] = _taxa(total["gasto"], total["resultados"])
    total["roas"] = _taxa(total["valor_compra"], total["gasto"])
    total["frequencia"] = _taxa(total["impressoes"], total["alcance"])
    return total


# ---------------------------------------------------------------------
# consultas à Graph API
# ---------------------------------------------------------------------
def buscar_anuncios(
    config: dict[str, Any], token: str
) -> list[dict[str, Any]]:
    conta = _conta_id(config)
    url = _url(config, f"{conta}/ads")
    params = {
        "fields": CAMPOS_ANUNCIOS,
        "limit": int(_num((config.get("meta") or {}).get("limite_pagina"), 100)),
    }
    return _paginar(url, params, token, config)


def buscar_insights(
    config: dict[str, Any],
    token: str,
    nivel: str,
    desde: str,
    ate: str,
    time_increment: str | int = "all",
    campos: str = CAMPOS_INSIGHTS,
) -> list[dict[str, Any]]:
    conta = _conta_id(config)
    url = _url(config, f"{conta}/insights")
    params = {
        "level": nivel,
        "fields": campos,
        "time_range": json.dumps({"since": desde, "until": ate}),
        "time_increment": time_increment,
        "limit": int(_num((config.get("meta") or {}).get("limite_pagina"), 100)),
    }
    return _paginar(url, params, token, config)


def _totais_conta(
    config: dict[str, Any], token: str, desde: str, ate: str
) -> dict[str, Any]:
    try:
        rows = buscar_insights(config, token, "account", desde, ate, "all")
    except ErroMeta as exc:
        log.warning("insights de conta indisponíveis (%s); usando soma dos anúncios", exc)
        return {}
    if not rows:
        return {}
    return normalizar_insight(rows[0], config)


def coletar_bruto(
    config: dict[str, Any],
    desde: str | None = None,
    ate: str | None = None,
    coletar_diarios: bool | None = None,
) -> dict[str, Any]:
    """Coleta o período e devolve o snapshot bruto (sem classificação)."""
    token = resolver_token(config)
    periodo = calcular_periodos(config, desde=desde, ate=ate)
    atual = periodo["atual"]
    log.info("coletando Meta Ads %s", atual["label"])

    ads = buscar_anuncios(config, token)
    insights = buscar_insights(
        config, token, "ad", atual["desde"], atual["ate"], "all"
    )
    meta_conf = config.get("meta") or {}
    if coletar_diarios is None:
        coletar_diarios = bool(meta_conf.get("coletar_serie_diaria", True))
    diarios = (
        buscar_insights(
            config, token, "ad", atual["desde"], atual["ate"], 1, CAMPOS_DIARIOS
        )
        if coletar_diarios else []
    )
    anuncios = mesclar_anuncios(ads, insights, diarios, config)
    total = totais_de_anuncios(anuncios)
    totais_conta = _totais_conta(config, token, atual["desde"], atual["ate"])

    if totais_conta and total.get("gasto", 0) >= 0:
        for chave in (
            "gasto", "impressoes", "cliques", "cliques_link", "resultados",
            "valor_compra", "video_3s", "thruplays", "alcance",
        ):
            if totais_conta.get(chave) is not None:
                total[chave] = totais_conta[chave]
        total["hook_pct"] = (_taxa(total["video_3s"], total["impressoes"]) or 0.0) * 100.0
        total["hold_pct"] = (_taxa(total["thruplays"], total["video_3s"]) or 0.0) * 100.0
        total["payoff_pct"] = (_taxa(total["resultados"], total["cliques_link"]) or 0.0) * 100.0
        total["link_ctr_pct"] = (_taxa(total["cliques_link"], total["impressoes"]) or 0.0) * 100.0
        total["cpr"] = _taxa(total["gasto"], total["resultados"])
        total["roas"] = _taxa(total["valor_compra"], total["gasto"])
        total["frequencia"] = _taxa(total["impressoes"], total["alcance"])

    bruto = {
        "meta": {
            "conta_nome": meta_conf.get("conta_nome") or "[CONTA_NOME]",
            "conta_id": meta_conf.get("conta_id") or "[CONTA_ID]",
            "moeda": meta_conf.get("moeda_simbolo") or "R$",
            "periodo_atual": atual["label"],
            "periodo_anterior": periodo["anterior"]["label"],
            "data_geracao": datetime.now(timezone.utc).isoformat(),
        },
        "periodo": {
            "desde": atual["desde"],
            "ate": atual["ate"],
            "dias": periodo["dias"],
            "anterior": periodo["anterior"],
        },
        "anuncios": anuncios,
        "totais": total,
        "totais_conta": totais_conta,
        "coletado_em": datetime.now(timezone.utc).isoformat(),
        "avisos": [],
    }
    if not totais_conta:
        bruto["avisos"].append(
            "Insights de conta indisponíveis; totais calculados pela soma dos anúncios."
        )
    if not ads:
        bruto["avisos"].append("Nenhum anúncio retornado pela conta no período.")
    return bruto


# ---------------------------------------------------------------------
# snapshots imutáveis
# ---------------------------------------------------------------------
def caminho_snapshot(
    config: dict[str, Any], desde: str, ate: str
) -> Path:
    conf = config.get("snapshots") or {}
    raiz = Path(str(conf.get("dir") or "data/snapshots"))
    if not raiz.is_absolute():
        raiz = Path(__file__).resolve().parent.parent / raiz
    return raiz / f"{desde}_{ate}" / "bruto.json"


def carregar_snapshot_bruto(
    config: dict[str, Any], desde: str, ate: str
) -> dict[str, Any] | None:
    caminho = caminho_snapshot(config, desde, ate)
    if not caminho.exists():
        return None
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("snapshot bruto inválido em %s: %s", caminho, exc)
        return None
    if not isinstance(dados, dict):
        return None
    log.info("snapshot bruto reaproveitado: %s", caminho)
    return dados


def salvar_snapshot_bruto(
    config: dict[str, Any], bruto: dict[str, Any]
) -> Path:
    periodo = bruto.get("periodo") or {}
    caminho = caminho_snapshot(config, periodo.get("desde"), periodo.get("ate"))
    caminho.parent.mkdir(parents=True, exist_ok=True)
    if caminho.exists():
        raise FileExistsError(
            f"snapshot já existe e é imutável: {caminho}"
        )
    caminho.write_text(
        json.dumps(bruto, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log.info("snapshot bruto gravado: %s", caminho)
    return caminho


# ---------------------------------------------------------------------
# diagnóstico de campos
# ---------------------------------------------------------------------
def verificar_campos(config: dict[str, Any]) -> dict[str, Any]:
    """Faz uma chamada mínima e lista os campos realmente retornados."""
    token = resolver_token(config)
    conta = _conta_id(config)
    resultado: dict[str, Any] = {"conta_id": conta, "anuncios": {}, "insights": {}}
    try:
        corpo = _get_json(
            _url(config, f"{conta}/ads"),
            {"fields": CAMPOS_ANUNCIOS, "limit": 1},
            token,
            config,
        )
        item = (corpo.get("data") or [{}])[0]
        resultado["anuncios"] = {
            "campos_retornados": sorted(item.keys()),
            "amostra": item,
        }
    except ErroMeta as exc:
        resultado["anuncios"] = {"erro": str(exc)}

    try:
        corpo = _get_json(
            _url(config, f"{conta}/insights"),
            {
                "level": "ad",
                "fields": CAMPOS_INSIGHTS,
                "date_preset": "last_7d",
                "limit": 1,
            },
            token,
            config,
        )
        item = (corpo.get("data") or [{}])[0]
        resultado["insights"] = {
            "campos_retornados": sorted(item.keys()),
            "amostra": item,
        }
    except ErroMeta as exc:
        resultado["insights"] = {"erro": str(exc)}

    esperados = {
        "anuncios": {
            "id", "name", "status", "effective_status", "created_time",
            "campaign", "adset", "creative",
        },
        "insights": {
            "ad_id", "spend", "impressions", "reach", "frequency",
            "inline_link_clicks", "actions", "action_values",
            "video_thruplay_watched_actions",
        },
    }
    resultado["ausentes"] = {
        bloco: sorted(esperados[bloco] - set(resultado[bloco].get("campos_retornados") or []))
        for bloco in ("anuncios", "insights")
        if resultado[bloco].get("campos_retornados") is not None
    }
    return resultado
