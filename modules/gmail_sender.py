# -*- coding: utf-8 -*-
"""Entrega do PDF de performance no Gmail — rascunho por padrão.

simplegmail (OAuth Desktop): usa ``client_secret.json`` na raiz do projeto e
cria ``gmail_token.json`` no primeiro consentimento. O modo ``draft`` é o
padrão seguro; ``send`` só envia se estiver explícito no config.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger("pipeline.gmail")


def _resolver_destino(config: dict[str, Any]) -> str:
    conf = config.get("email") or {}
    destino = str(conf.get("destino") or os.environ.get("EMAIL_DESTINO", "")).strip()
    if not destino:
        raise RuntimeError(
            "E-MAIL DE DESTINO NÃO CONFIGURADO — defina config.email.destino "
            "ou a variável de ambiente EMAIL_DESTINO."
        )
    return destino


def _fmt_moeda(valor: Any, simbolo: str = "R$") -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    txt = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{simbolo} {txt}"


def _fmt_pct(valor: Any) -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"{valor:.1f}%".replace(".", ",")


def _fmt_dec(valor: Any) -> str:
    if not isinstance(valor, (int, float)):
        return "—"
    return f"{valor:.2f}x".replace(".", ",")


def _periodo(dados: dict[str, Any]) -> str:
    return str(
        (dados.get("ficha_tecnica") or {}).get("periodo_atual")
        or (dados.get("meta") or {}).get("periodo_atual")
        or "[PERIODO]"
    )


def _resumo(dados: dict[str, Any]) -> dict[str, Any]:
    resumo = dados.get("resumo_periodo") or {}
    atual = resumo.get("atual") or {}
    return {
        "gasto": atual.get("gasto_total"),
        "resultados": atual.get("resultados"),
        "cpr": atual.get("cpr"),
        "roas": atual.get("roas"),
    }


def _eixos(dados: dict[str, Any]) -> dict[str, Any]:
    leitura = dados.get("leitura_eixos") or {}
    if isinstance(leitura, list):
        leitura = {str(item.get("chave") or ""): item for item in leitura if isinstance(item, dict)}
    return {
        "hook": (leitura.get("hook") or {}).get("taxa_num"),
        "hold": (leitura.get("hold") or {}).get("taxa_num"),
        "payoff": (leitura.get("payoff") or {}).get("taxa_num"),
        "link_ctr": (leitura.get("payoff") or {}).get("link_ctr_pct"),
    }


def _corpo(dados: dict[str, Any]) -> str:
    r = _resumo(dados)
    e = _eixos(dados)
    top = dados.get("top_anuncios") or []
    alertas = dados.get("alertas") or []
    linhas_top = [
        f"• {item.get('nome')} — CPR {_fmt_moeda(item.get('cpr'))} | "
        f"{item.get('classificacao')}"
        for item in top[:5]
    ] or ["• (sem anúncios no período)"]
    linhas_alerta = [
        f"• [{a.get('severidade')}] {a.get('tipo')} — {a.get('anuncio')}"
        for a in alertas[:4]
    ] or ["• (nenhum alerta)"]
    return "\n".join([
        "RELATÓRIO DE PERFORMANCE — META ADS",
        f"Período: {_periodo(dados)}",
        "",
        f"Gasto: {_fmt_moeda(r['gasto'])} | Resultados: {r['resultados']} | "
        f"CPR: {_fmt_moeda(r['cpr'])} | ROAS: {_fmt_dec(r['roas'])}",
        f"Hook: {_fmt_pct(e['hook'])} | Hold: {_fmt_pct(e['hold'])} | "
        f"Payoff: {_fmt_pct(e['payoff'])} | Link CTR: {_fmt_pct(e['link_ctr'])}",
        "",
        "Top 5 por eficiência:",
        *linhas_top,
        "",
        "Alertas:",
        *linhas_alerta,
        "",
        "PDF completo em anexo. Métricas calculadas a partir do snapshot do período.",
    ])


def _corpo_html(dados: dict[str, Any]) -> str:
    r = _resumo(dados)
    e = _eixos(dados)
    top = dados.get("top_anuncios") or []
    alertas = dados.get("alertas") or []
    top_html = "".join(
        f"<li><strong>{item.get('nome')}</strong> — CPR "
        f"{_fmt_moeda(item.get('cpr'))} · {item.get('classificacao')}</li>"
        for item in top[:5]
    ) or "<li>(sem anúncios no período)</li>"
    alertas_html = "".join(
        f"<li><strong>{a.get('severidade')}</strong> — {a.get('tipo')} "
        f"({a.get('anuncio')})</li>"
        for a in alertas[:4]
    ) or "<li>(nenhum alerta)</li>"
    return (
        f"<h2>Relatório de Performance — Meta Ads</h2>"
        f"<p><strong>Período:</strong> {_periodo(dados)}</p>"
        f"<table cellpadding='6' cellspacing='0' style='border-collapse:collapse'>"
        f"<tr><td><strong>Gasto</strong><br>{_fmt_moeda(r['gasto'])}</td>"
        f"<td><strong>Resultados</strong><br>{r['resultados']}</td>"
        f"<td><strong>CPR</strong><br>{_fmt_moeda(r['cpr'])}</td>"
        f"<td><strong>ROAS</strong><br>{_fmt_dec(r['roas'])}</td></tr>"
        f"<tr><td><strong>Hook</strong><br>{_fmt_pct(e['hook'])}</td>"
        f"<td><strong>Hold</strong><br>{_fmt_pct(e['hold'])}</td>"
        f"<td><strong>Payoff</strong><br>{_fmt_pct(e['payoff'])}</td>"
        f"<td><strong>Link CTR</strong><br>{_fmt_pct(e['link_ctr'])}</td></tr>"
        "</table>"
        f"<h3>Top 5 por eficiência</h3><ul>{top_html}</ul>"
        f"<h3>Alertas</h3><ul>{alertas_html}</ul>"
        "<p><em>PDF completo em anexo. Métricas calculadas a partir do "
        "snapshot do período.</em></p>"
    )


def entregar(
    config: dict[str, Any],
    caminho_pdf: str | Path | None,
    dados: dict[str, Any],
    modo: str | None = None,
) -> Any:
    """Cria rascunho (padrão) ou envia direto. Devolve o recurso criado."""
    if not caminho_pdf:
        raise RuntimeError("PDF ausente: não há anexo para entregar.")
    caminho = Path(caminho_pdf)
    if not caminho.exists():
        raise FileNotFoundError(f"PDF não encontrado: {caminho}")

    from simplegmail import Gmail

    conf = config.get("email") or {}
    modo = (modo or conf.get("modo", "draft")).lower()
    destino = _resolver_destino(config)
    gmail = Gmail(
        client_secret_file=conf.get("client_secret", "client_secret.json"),
        creds_file=conf.get("arquivo_credenciais", "gmail_token.json"),
    )
    assunto = f"Relatório de Performance — Meta Ads — {_periodo(dados)}"
    kwargs = dict(
        sender="me",
        to=destino,
        subject=assunto,
        msg_plain=_corpo(dados),
        msg_html=_corpo_html(dados),
        attachments=[str(caminho)],
    )
    if modo == "send":
        recurso = gmail.send_message(**kwargs)
        log.info("e-mail direto enviado para %s", destino)
    else:
        recurso = gmail.create_draft(**kwargs)
        log.info(
            "rascunho criado para %s (id=%s)",
            destino,
            (recurso or {}).get("id", "?"),
        )
    return recurso
