# -*- coding: utf-8 -*-
"""Orquestrador do relatório periódico de performance Meta Ads.

Uso:
    python main.py                       coleta, classifica, gera PDF e rascunho
    python main.py --no-email            gera o PDF sem tocar no Gmail
    python main.py --dry-run             coleta e salva o snapshot bruto; para aí
    python main.py --snapshot ARQ.json   renderiza a partir de snapshot local
    python main.py --verificar-campos    diagnostica campos da Graph API
    python main.py --email-only          reenvia o último PDF salvo
    python main.py --desde 2026-11-01 --ate 2026-11-07
    python main.py --periodo-dias 14
    python main.py --no-jev              não chama OpenRouter; usa mapeamento/outro

Credenciais:
    META_ACCESS_TOKEN     obrigatório no fluxo online
    OPENROUTER_API_KEY    opcional (JEV)
    EMAIL_DESTINO         alternativa a config.email.destino
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import yaml

from modules import (ads_classifier, classifier_jev, gmail_sender,
                     meta_ads_extractor, pdf_builder)

RAIZ = Path(__file__).resolve().parent
DIR_DADOS = RAIZ / "data"
DIR_SAIDA = RAIZ / "output"

log = logging.getLogger("pipeline.main")


def carregar_config(caminho: str | Path) -> dict:
    with open(caminho, "r", encoding="utf-8") as ptr:
        return yaml.safe_load(ptr) or {}


def salvar_json(caminho: str | Path, obj: dict) -> Path:
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return destino


def _data_ref(snapshot: dict, data_execucao: str | None) -> str:
    if data_execucao:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(str(data_execucao), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    periodo = snapshot.get("periodo") or {}
    if periodo.get("ate"):
        return str(periodo["ate"])
    return datetime.now().strftime("%Y-%m-%d")


def _estatisticas(snapshot: dict) -> dict:
    telemetria = snapshot.get("telemetria") or {}
    custo = float(telemetria.get("custo_jev_usd") or 0.0)
    return {
        "anuncios": int(telemetria.get("anuncios") or 0),
        "classificados_manual": int(telemetria.get("classificados_manual") or 0),
        "classificados_jev": int(telemetria.get("classificados_jev") or 0),
        "em_cache": int(telemetria.get("em_cache") or 0),
        "jev_erros": int(telemetria.get("jev_erros") or 0),
        "jev_indisponivel": bool(telemetria.get("jev_indisponivel")),
        "custo_classificacao_usd": round(custo, 6),
        "custo_jev_usd": round(custo, 6),
        "custo_total_usd": round(custo, 6),
    }


def _gerar_saida(
    config: dict,
    snapshot: dict,
    data_execucao: str | None,
) -> dict:
    stats = _estatisticas(snapshot)
    dados = pdf_builder.gerar(
        snapshot=snapshot,
        config=config,
        dir_saida=str(DIR_SAIDA),
        dir_dados=str(DIR_DADOS),
        data_execucao=data_execucao,
        estatisticas=stats,
    )
    dados["resumo_execucao"] = stats
    ref = _data_ref(snapshot, data_execucao)
    salvar_json(DIR_SAIDA / f"dados_{ref}.json", dados)
    return dados


def _snapshot_final(snapshot: dict) -> bool:
    return isinstance(snapshot, dict) and (
        "performance_grupos" in snapshot or "resumo_periodo" in snapshot
    )


def _classificar(
    bruto: dict,
    config: dict,
    anterior: dict | None,
) -> dict:
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip() or None
    cache = classifier_jev.carregar_cache_criativos(config)
    mapeamento = ads_classifier.carregar_mapeamento(config)
    snapshot = ads_classifier.classificar_snapshot(
        bruto,
        config,
        api_key=api_key,
        cache=cache,
        mapeamento=mapeamento,
        anterior=anterior,
    )
    classifier_jev.salvar_cache_criativos(config, cache)
    return snapshot


def _coletar_periodo(config: dict, desde: str, ate: str, diarios: bool | None = None) -> dict:
    existente = meta_ads_extractor.carregar_snapshot_bruto(config, desde, ate)
    if existente is not None:
        return existente
    bruto = meta_ads_extractor.coletar_bruto(
        config, desde=desde, ate=ate, coletar_diarios=diarios
    )
    try:
        meta_ads_extractor.salvar_snapshot_bruto(config, bruto)
    except FileExistsError as exc:
        log.warning("%s; recarregando o snapshot existente", exc)
        existente = meta_ads_extractor.carregar_snapshot_bruto(config, desde, ate)
        if existente is None:
            raise
        return existente
    return bruto


def _email_only(config: dict) -> int:
    arquivos = sorted(DIR_SAIDA.glob("dados_*.json"))
    if not arquivos:
        log.error("não achei output/dados_*.json de execuções anteriores")
        return 2
    dados = json.loads(arquivos[-1].read_text(encoding="utf-8"))
    pdf = dados.get("pdf")
    if not pdf or not Path(pdf).exists():
        log.error("o último dados_*.json não aponta para um PDF existente")
        return 2
    gmail_sender.entregar(config, pdf, dados)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Relatório periódico de performance Meta Ads"
    )
    parser.add_argument("--config", default=str(RAIZ / "config.yaml"))
    parser.add_argument(
        "--snapshot", default=None,
        help="snapshot JSON local (bruto ou final) para renderizar sem rede",
    )
    parser.add_argument("--no-email", action="store_true")
    parser.add_argument("--email-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verificar-campos", action="store_true")
    parser.add_argument("--desde", default=None, help="YYYY-MM-DD")
    parser.add_argument("--ate", default=None, help="YYYY-MM-DD")
    parser.add_argument("--periodo-dias", type=int, default=None)
    parser.add_argument("--sem-periodo-anterior", action="store_true")
    parser.add_argument("--no-jev", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    try:
        config = carregar_config(args.config)
    except (OSError, yaml.YAMLError) as exc:
        log.error("config inválido (%s): %s", args.config, exc)
        return 2

    if args.periodo_dias:
        config.setdefault("periodo", {})["dias"] = max(1, int(args.periodo_dias))
    if args.no_jev:
        config.setdefault("classificacao_criativo", {})["ativo"] = False

    DIR_DADOS.mkdir(parents=True, exist_ok=True)
    DIR_SAIDA.mkdir(parents=True, exist_ok=True)

    if args.email_only:
        try:
            return _email_only(config)
        except Exception as exc:
            log.error("reenvio falhou: %s", exc)
            return 2

    if args.verificar_campos:
        try:
            resultado = meta_ads_extractor.verificar_campos(config)
        except meta_ads_extractor.ErroMeta as exc:
            log.error("%s", exc)
            return 2
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
        return 0

    # Renderização offline a partir de snapshot bruto ou final.
    if args.snapshot:
        caminho = Path(args.snapshot)
        try:
            snapshot = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.error("snapshot inválido (%s): %s", caminho, exc)
            return 2
        try:
            if not _snapshot_final(snapshot):
                anterior = snapshot.get("anterior")
                snapshot = _classificar(snapshot, config, anterior)
        except Exception as exc:
            log.exception("classificação do snapshot falhou: %s", exc)
            return 2
        try:
            dados = _gerar_saida(
                config, snapshot, datetime.now().strftime("%Y-%m-%d")
            )
        except Exception as exc:
            log.exception("geração do PDF falhou: %s", exc)
            return 2
        if not args.no_email:
            try:
                gmail_sender.entregar(config, dados.get("pdf"), dados)
            except Exception as exc:
                log.warning("entrega no Gmail falhou (PDF em %s): %s", dados.get("pdf"), exc)
        log.info("FIM (snapshot) — PDF %s", dados.get("pdf"))
        return 0

    # Fluxo online.
    try:
        periodo = meta_ads_extractor.calcular_periodos(
            config, desde=args.desde, ate=args.ate
        )
    except meta_ads_extractor.ErroMeta as exc:
        log.error("%s", exc)
        return 2
    atual = periodo["atual"]
    anterior_periodo = periodo["anterior"]

    try:
        bruto = _coletar_periodo(config, atual["desde"], atual["ate"])
    except meta_ads_extractor.ErroMeta as exc:
        log.error("coleta do período atual falhou: %s", exc)
        return 2

    if args.dry_run:
        total = bruto.get("totais") or {}
        log.info(
            "dry-run: %s | %d anúncio(s) | gasto %.2f | resultados %.0f",
            atual["label"], len(bruto.get("anuncios") or []),
            float(total.get("gasto") or 0), float(total.get("resultados") or 0),
        )
        log.info("snapshot bruto salvo; nenhum PDF/e-mail gerado")
        return 0

    anterior = None
    if not args.sem_periodo_anterior:
        try:
            anterior = _coletar_periodo(
                config,
                anterior_periodo["desde"],
                anterior_periodo["ate"],
                diarios=False,
            )
        except meta_ads_extractor.ErroMeta as exc:
            log.warning(
                "período anterior indisponível (%s); relatório sai sem comparação",
                exc,
            )

    try:
        snapshot = _classificar(bruto, config, anterior)
    except Exception as exc:
        log.exception("classificação/agregação falhou: %s", exc)
        return 2

    try:
        dados = _gerar_saida(config, snapshot, datetime.now().strftime("%Y-%m-%d"))
    except Exception as exc:
        log.exception("geração do PDF falhou: %s", exc)
        return 2

    if not args.no_email:
        try:
            gmail_sender.entregar(config, dados.get("pdf"), dados)
        except Exception as exc:
            log.warning(
                "entrega no Gmail falhou (PDF em %s): %s", dados.get("pdf"), exc
            )

    stats = dados.get("resumo_execucao") or {}
    log.info(
        "FIM — %s | %d anúncio(s) | custo US$ %.4f | PDF %s",
        atual["label"],
        int(stats.get("anuncios") or 0),
        float(stats.get("custo_total_usd") or 0.0),
        dados.get("pdf"),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
