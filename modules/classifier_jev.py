# -*- coding: utf-8 -*-
"""JEV v2 — classificação de atributos do criativo (Meta Ads).

Uma única chamada à Decisions API da OpenRouter por criativo, com 4 perguntas
``choice`` no mesmo payload: formato, ângulo CASH, tipo de hook e tema.

Cada pergunta tem a opção explícita ``outro`` nos critérios. O fallback segue
a ordem fechada do projeto:

(a) o JEV escolheu ``outro``            -> ``outro``;
(b) confiança < 0,60                    -> ``outro`` + ``forcado=True``;
(c) escolha fora dos critérios          -> descarta e força ``outro``;
(d) top1-top2 em probabilities < 0,10   -> ``outro`` + ``ambiguidade=True``.

O cache é permanente por ``creative_id`` (criativo é imutável), versionado por
``taxonomia_versao`` para evitar tags órfãs quando a taxonomia evoluir.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import openrouter_client as ort

log = logging.getLogger("pipeline.jev")

LIMITE_CONFIANCA = 0.60
GAP_AMBIGUIDADE = 0.10
FALLBACK = "outro"


def _caminho_cache(config: dict[str, Any]) -> Path:
    conf = config.get("classificacao_criativo") or {}
    relativo = conf.get("cache", "data/cache_criativos.json")
    caminho = Path(relativo)
    if caminho.is_absolute():
        return caminho
    return Path(__file__).resolve().parent.parent / caminho


def construir_criteria(pergunta: dict[str, Any]) -> dict[str, str]:
    """{chave: criterio} na ordem do config, incluindo a opção ``outro``."""
    return {
        chave: info["criterio"]
        for chave, info in (pergunta.get("opcoes") or {}).items()
    }


def _resposta(bloco: Any, criterias: dict[str, str]) -> tuple[Any, Any, Any]:
    """Espera {type, choice, confidence?, probabilities?}."""
    ok = isinstance(bloco, dict) and bloco.get("type") == "choice"
    choice = bloco.get("choice") if ok else None
    confianca = bloco.get("confidence") if ok else None
    probabilidades = bloco.get("probabilities") if ok else None
    if choice and choice not in criterias:
        log.warning("JEV devolveu opção inesperada '%s'", choice)
    return choice, confianca, probabilidades


def _aplicar_fallback(
    choice: Any,
    confianca: Any,
    probabilidades: Any,
    criterias: dict[str, str],
    rotulo: str,
) -> dict[str, Any]:
    """Aplica a cadeia (a)-(d) e devolve o bloco final da pergunta."""
    motivo = None
    forcado = False
    ambiguidade = False
    valor = choice

    if choice == FALLBACK:
        valor = FALLBACK
        motivo = "outro_escolhido"
    elif not choice or choice not in criterias:
        valor = FALLBACK
        forcado = True
        motivo = "fora_dos_criterios"
    elif isinstance(confianca, (int, float)) and confianca < LIMITE_CONFIANCA:
        valor = FALLBACK
        forcado = True
        motivo = "baixa_confianca"
        log.warning(
            "Confiança JEV: %s %.2f < %.2f -> FORÇADO 'outro'",
            rotulo, confianca, LIMITE_CONFIANCA,
        )
    elif isinstance(probabilidades, dict) and len(probabilidades) >= 2:
        ordenadas = sorted(
            (float(v) for v in probabilidades.values() if isinstance(v, (int, float))),
            reverse=True,
        )
        if len(ordenadas) >= 2 and (ordenadas[0] - ordenadas[1]) < GAP_AMBIGUIDADE:
            valor = FALLBACK
            ambiguidade = True
            motivo = "ambiguidade"

    return {
        "valor": valor,
        "confianca": confianca,
        "probabilidades": probabilidades,
        "forcado": forcado,
        "ambiguidade": ambiguidade,
        "motivo": motivo,
    }


def classificar_criativo(
    anuncio: dict[str, Any],
    config: dict[str, Any],
    api_key: str,
) -> dict[str, Any]:
    """Uma chamada Decisions para as 4 perguntas do criativo."""
    criativo = anuncio.get("criativo") or {}
    conf = config.get("classificacao_criativo") or {}
    perguntas_cfg = conf.get("perguntas") or {}
    if not perguntas_cfg:
        raise RuntimeError(
            "classificacao_criativo.perguntas ausente no config.yaml"
        )

    questions = {}
    criterias = {}
    for chave, pergunta in perguntas_cfg.items():
        criterias[chave] = construir_criteria(pergunta)
        questions[chave] = {
            "type": "choice",
            "instructions": pergunta.get("instrucoes", ""),
            "criteria": criterias[chave],
        }

    base = (config.get("openrouter") or {}).get(
        "endpoint_base", "https://openrouter.ai/api"
    )
    jev = config.get("jev") or {}
    payload = {
        "model": conf.get("modelo", "typesafe/jev-1.13"),
        "state": {
            "titulo": str(criativo.get("titulo") or "")[:500],
            "texto": str(criativo.get("texto") or "")[:4000],
            "cta": str(criativo.get("cta") or "")[:120],
        },
        "questions": questions,
        "session_id": "meta-ads-performance",
    }

    resposta = ort.post_json(
        f"{base}/alpha/decisions",
        payload,
        api_key,
        tentativas=int(jev.get("tentativas", 5)),
        backoff_base=float(jev.get("backoff_base_seg", 1.0)),
        backoff_max=float(jev.get("backoff_max_seg", 30.0)),
    )

    answers = resposta.get("answers") or {}
    blocos = {}
    for chave in perguntas_cfg:
        choice, confianca, probabilidades = _resposta(
            answers.get(chave), criterias[chave]
        )
        blocos[chave] = _aplicar_fallback(
            choice, confianca, probabilidades, criterias[chave], chave
        )

    uso = resposta.get("usage") or {}
    return {
        "perguntas": blocos,
        "modelo": resposta.get("model") or payload["model"],
        "custo_usd": float(uso.get("cost") or 0.0),
        "quando": datetime.now(timezone.utc).isoformat(),
        "taxonomia_versao": int(conf.get("taxonomia_versao", 1)),
    }


def tags_de(entrada: dict[str, Any] | None) -> dict[str, Any]:
    """Achata o resultado do JEV em {pergunta: valor} + flags."""
    blocos = (entrada or {}).get("perguntas") or {}
    tags: dict[str, Any] = {}
    for chave, bloco in blocos.items():
        tags[chave] = (bloco or {}).get("valor")
        if (bloco or {}).get("forcado"):
            tags[f"{chave}_forcado"] = True
        if (bloco or {}).get("ambiguidade"):
            tags[f"{chave}_ambiguidade"] = True
    return tags


def carregar_cache_criativos(config: dict[str, Any]) -> dict[str, Any]:
    caminho = _caminho_cache(config)
    if not caminho.exists():
        return {}
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (json.JSONDecodeError, OSError):
        log.warning("cache de criativos corrompido; recomeçando")
        return {}


def salvar_cache_criativos(config: dict[str, Any], cache: dict[str, Any]) -> None:
    caminho = _caminho_cache(config)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(
        json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def classificar_com_cache(
    anuncio: dict[str, Any],
    config: dict[str, Any],
    api_key: str | None,
    cache: dict[str, Any],
) -> dict[str, Any]:
    """Classifica uma vez por creative_id; reusa para sempre (com versão)."""
    creative_id = str(
        anuncio.get("creative_id") or anuncio.get("ad_id") or ""
    ).strip()
    versao = int(
        (config.get("classificacao_criativo") or {}).get("taxonomia_versao", 1)
    )
    if not creative_id:
        return {
            "perguntas": {},
            "modelo": None,
            "custo_usd": 0.0,
            "taxonomia_versao": versao,
        }

    existente = cache.get(creative_id)
    if existente and int(existente.get("taxonomia_versao", -1)) == versao:
        existente["do_cache"] = True
        return existente

    if not api_key:
        blocos = {
            chave: {
                "valor": FALLBACK,
                "confianca": None,
                "probabilidades": None,
                "forcado": True,
                "ambiguidade": False,
                "motivo": "jev_indisponivel",
            }
            for chave in ((config.get("classificacao_criativo") or {}).get("perguntas") or {})
        }
        return {
            "perguntas": blocos,
            "modelo": None,
            "custo_usd": 0.0,
            "quando": datetime.now(timezone.utc).isoformat(),
            "taxonomia_versao": versao,
            "jev_indisponivel": True,
        }

    resultado = classificar_criativo(anuncio, config, api_key)
    cache[creative_id] = resultado
    return resultado
