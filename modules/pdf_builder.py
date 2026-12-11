# -*- coding: utf-8 -*-
"""Adaptador: snapshot de performance Meta Ads -> dicionário do pdf_template.

Camada pura de apresentação: não realiza extração, classificação nem
recálculos analíticos. Normaliza o snapshot recebido, aplica formatação de
exibição, impõe os limites de layout (Top 5, Bottom 5, máx. 3 testes) e
preenche placeholders explícitos quando um campo estiver ausente.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import pdf_template

log = logging.getLogger("pipeline.pdf")

FUSO = ZoneInfo("America/Sao_Paulo")


def _data_legivel(iso: Any) -> str | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return None


def _data_arquivo(data_execucao: Any) -> str:
    """Data do nome do PDF/crash: usa data_execucao (dd/mm/aaaa ou ISO) ou hoje."""
    if data_execucao:
        for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(str(data_execucao), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return datetime.now(FUSO).strftime("%Y-%m-%d")


def _str_ou_ph(valor: Any, placeholder: str) -> str:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return placeholder
    return str(valor).strip()


def _fmt_moeda(valor: Any, simbolo: str, placeholder: str) -> str:
    if isinstance(valor, (int, float)):
        formatado = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{simbolo} {formatado}"
    return _str_ou_ph(valor, placeholder)


def _fmt_custo_usd(valor: Any) -> str:
    if isinstance(valor, (int, float)):
        if valor <= 0:
            return "US$ 0,00"
        if valor < 0.05:
            return "US$ " + f"{valor:.4f}".replace(".", ",")
        return "US$ " + f"{valor:.2f}".replace(".", ",")
    return str(valor)


def _fmt_inteiro(valor: Any, placeholder: str) -> str:
    if isinstance(valor, (int, float)):
        return f"{int(round(valor)):,}".replace(",", ".")
    return _str_ou_ph(valor, placeholder)


def _fmt_decimal(valor: Any, sufixo: str, placeholder: str) -> str:
    if isinstance(valor, (int, float)):
        formatado = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{formatado}{sufixo}"
    return _str_ou_ph(valor, placeholder)


def _fmt_pct(valor: Any, placeholder: str) -> str:
    if isinstance(valor, (int, float)):
        formatado = f"{valor:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{formatado}%"
    return _str_ou_ph(valor, placeholder)


def _fmt_delta(valor: Any, placeholder: str, inverter_sinal: bool = False) -> dict[str, str]:
    """Formata variação percentual já entregue pelo pipeline."""
    if isinstance(valor, (int, float)):
        sinal = "+" if valor > 0 else ""
        texto = f"{sinal}{valor:.1f}%".replace(".", ",")
        if valor == 0:
            polaridade = "neutro"
        elif (valor > 0 and not inverter_sinal) or (valor < 0 and inverter_sinal):
            polaridade = "positivo"
        else:
            polaridade = "negativo"
        return {"texto": texto, "polaridade": polaridade}
    return {"texto": _str_ou_ph(valor, placeholder), "polaridade": "neutro"}


def _proxima_edicao(dir_dados: str | Path) -> int:
    arq = Path(dir_dados) / "edicao.json"
    if arq.exists():
        try:
            return int((json.loads(arq.read_text(encoding="utf-8"))).get("proxima", 1))
        except (ValueError, json.JSONDecodeError):
            pass
    return 1


def _salvar_proxima_edicao(dir_dados: str | Path, numero: int) -> None:
    Path(dir_dados).mkdir(parents=True, exist_ok=True)
    arq = Path(dir_dados) / "edicao.json"
    arq.write_text(json.dumps({"proxima": numero + 1}, ensure_ascii=False), encoding="utf-8")


def _normalizar_anuncios(
    itens: list[dict[str, Any]] | None,
    moeda: str,
    prefixo: str,
) -> list[dict[str, str]]:
    if not itens:
        return [
            {
                "nome": f"[{prefixo}_1_NOME]",
                "campanha": f"[{prefixo}_1_CAMPANHA]",
                "formato": f"[{prefixo}_1_FORMATO]",
                "hook": f"[{prefixo}_1_HOOK]",
                "gasto": f"[{prefixo}_1_GASTO]",
                "resultados": f"[{prefixo}_1_RESULTADOS]",
                "cpr": f"[{prefixo}_1_CPR]",
                "roas": f"[{prefixo}_1_ROAS]",
                "classificacao": f"[{prefixo}_1_CLASSIFICACAO]",
            }
        ]

    saida: list[dict[str, str]] = []
    for idx, item in enumerate(itens[:5], start=1):
        saida.append(
            {
                "nome": _str_ou_ph(item.get("nome"), f"[{prefixo}_{idx}_NOME]"),
                "campanha": _str_ou_ph(item.get("campanha"), ""),
                "formato": _str_ou_ph(item.get("formato"), f"[{prefixo}_{idx}_FORMATO]"),
                "hook": _str_ou_ph(item.get("hook"), f"[{prefixo}_{idx}_HOOK]"),
                "gasto": _fmt_moeda(item.get("gasto"), moeda, f"[{prefixo}_{idx}_GASTO]"),
                "resultados": _fmt_inteiro(item.get("resultados"), f"[{prefixo}_{idx}_RESULTADOS]"),
                "cpr": _fmt_moeda(item.get("cpr"), moeda, f"[{prefixo}_{idx}_CPR]"),
                "roas": _fmt_decimal(item.get("roas"), "x", f"[{prefixo}_{idx}_ROAS]"),
                "classificacao": _str_ou_ph(
                    item.get("classificacao"), f"[{prefixo}_{idx}_CLASSIFICACAO]"
                ).upper(),
            }
        )
    return saida


def _normalizar_grupos(
    itens: list[dict[str, Any]] | None,
    moeda: str,
    limite: int = 8,
) -> list[dict[str, str]]:
    """Normaliza a tabela de performance por grupo (formato + ângulo)."""
    saida: list[dict[str, str]] = []
    for item in (itens or [])[:limite]:
        label = _str_ou_ph(item.get("label"), "")
        if not label:
            formato = _str_ou_ph(item.get("formato"), "outro")
            angulo = _str_ou_ph(item.get("angulo"), "outro")
            label = f"{formato} · {angulo}"
        saida.append(
            {
                "grupo": label,
                "n": _fmt_inteiro(item.get("n_anuncios"), "—"),
                "gasto": _fmt_moeda(item.get("gasto"), moeda, "—"),
                "hook": _fmt_pct(item.get("hook_pct"), "—"),
                "hold": _fmt_pct(item.get("hold_pct"), "—"),
                "payoff": _fmt_pct(item.get("payoff_pct"), "—"),
                "cpr": _fmt_moeda(item.get("cpr"), moeda, "—"),
                "roas": _fmt_decimal(item.get("roas"), "x", "—"),
                "leitura": _str_ou_ph(item.get("leitura"), "—"),
            }
        )
    return saida


def _montar_ficha_tecnica(
    snap: dict[str, Any],
    config: dict[str, Any],
    estatisticas: dict[str, Any],
    data_str: str,
) -> dict[str, Any]:
    meta = snap.get("meta") or {}
    ficha = snap.get("ficha_tecnica") or {}

    # Aproveita telemetria de modelos e custos do pipeline caso não venham prontos no snapshot
    modelos_snap = ficha.get("modelos_usados")
    if not modelos_snap and config:
        partes_mod = []
        modelo_jev = (config.get("classificacao_criativo") or {}).get("modelo")
        if modelo_jev:
            partes_mod.append(f"Classificação criativa: {modelo_jev}")
        modelos_snap = " · ".join(partes_mod) if partes_mod else None

    custos_snap = ficha.get("custos_execucao")
    custo_por_camada: list[tuple[str, float]] = []
    if estatisticas:
        c_clas = float(
            estatisticas.get("custo_classificacao_usd")
            or estatisticas.get("custo_jev_usd")
            or 0.0
        )
        c_tot = float(estatisticas.get("custo_total_usd") or c_clas)
        if not custos_snap and c_tot > 0:
            custos_snap = _fmt_custo_usd(c_tot)
        if c_clas > 0:
            custo_por_camada.append(("Classificação criativa (JEV)", c_clas))

    for item in ficha.get("custo_por_camada") or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            custo_por_camada.append((str(item[0]), item[1]))
        elif isinstance(item, dict) and "camada" in item:
            custo_por_camada.append((str(item["camada"]), item.get("custo")))

    return {
        "conta_nome": _str_ou_ph(meta.get("conta_nome"), "[CONTA_NOME]"),
        "conta_id": _str_ou_ph(meta.get("conta_id"), "[CONTA_ID]"),
        "periodo_atual": _str_ou_ph(meta.get("periodo_atual"), "[PERIODO_ATUAL]"),
        "periodo_anterior": _str_ou_ph(meta.get("periodo_anterior"), "[PERIODO_ANTERIOR]"),
        "data_geracao": _str_ou_ph(_data_legivel(meta.get("data_geracao")) or meta.get("data_geracao"), data_str),
        "janela_atribuicao": _str_ou_ph(ficha.get("janela_atribuicao"), "[JANELA_ATRIBUICAO]"),
        "modelos_usados": _str_ou_ph(modelos_snap, "[MODELOS_USADOS]"),
        "custos_execucao": _str_ou_ph(custos_snap, "[CUSTOS_EXECUCAO]"),
        "custo_por_camada": [(nome, _fmt_custo_usd(val)) for nome, val in custo_por_camada],
        "metodologia": _str_ou_ph(ficha.get("metodologia"), "[METODOLOGIA_RESUMO]"),
        "limitacoes": _str_ou_ph(
            ficha.get("limitacoes"),
            "[LIMITACOES_METODOLOGICAS — ex.: sem retenção segundo a segundo; apenas quartis de vídeo p25/p50/p75]",
        ),
    }


def montar_dados(
    snapshot: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    data_execucao: str | None = None,
    dir_dados: str | Path = "data",
    estatisticas: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Constrói o dicionário no contrato do pdf_template (sem gerar PDF)."""
    snap = snapshot or {}
    cfg = config or {}
    stats = estatisticas or {}

    hoje = datetime.now(FUSO)
    data_str = data_execucao or hoje.strftime("%d/%m/%Y")
    edicao_num = _proxima_edicao(dir_dados)

    meta = snap.get("meta") or {}
    moeda = _str_ou_ph(meta.get("moeda"), "R$")

    resumo = snap.get("resumo_periodo") or {}
    atual = resumo.get("atual") or {}
    anterior = resumo.get("anterior") or {}
    variacao = resumo.get("variacao_pct") or {}

    # 1. KPIs do período (Atual vs. Anterior)
    kpis = [
        {
            "titulo": "GASTO TOTAL",
            "atual": _fmt_moeda(atual.get("gasto_total"), moeda, "[GASTO_TOTAL]"),
            "anterior": _fmt_moeda(anterior.get("gasto_total"), moeda, "[GASTO_ANTERIOR]"),
            "delta": _fmt_delta(variacao.get("gasto_total"), "[VAR_GASTO_PCT]", inverter_sinal=False),
        },
        {
            "titulo": "RESULTADOS",
            "atual": _fmt_inteiro(atual.get("resultados"), "[RESULTADOS_TOTAL]"),
            "anterior": _fmt_inteiro(anterior.get("resultados"), "[RESULTADOS_ANTERIOR]"),
            "delta": _fmt_delta(variacao.get("resultados"), "[VAR_RESULTADOS_PCT]", inverter_sinal=False),
        },
        {
            "titulo": "CUSTO / RESULTADO",
            "atual": _fmt_moeda(atual.get("cpr"), moeda, "[CPR_ATUAL]"),
            "anterior": _fmt_moeda(anterior.get("cpr"), moeda, "[CPR_ANTERIOR]"),
            "delta": _fmt_delta(variacao.get("cpr"), "[VAR_CPR_PCT]", inverter_sinal=True),
        },
        {
            "titulo": "ROAS",
            "atual": _fmt_decimal(atual.get("roas"), "x", "[ROAS_ATUAL]"),
            "anterior": _fmt_decimal(anterior.get("roas"), "x", "[ROAS_ANTERIOR]"),
            "delta": _fmt_delta(variacao.get("roas"), "[VAR_ROAS_PCT]", inverter_sinal=False),
        },
    ]

    # Distribuição de gasto por classificação (para gráfico opcional de pizza/rosca)
    dist_gasto: list[dict[str, Any]] = []
    for item in snap.get("distribuicao_gasto_classificacao") or []:
        val = item.get("gasto")
        if isinstance(val, (int, float)) and val > 0:
            dist_gasto.append(
                {
                    "label": _str_ou_ph(item.get("classificacao"), "[CLASSIFICACAO]"),
                    "valor": float(val),
                    "valor_fmt": _fmt_moeda(val, moeda, "[GASTO_CATEGORIA]"),
                }
            )

    # 2. Top 5 e Bottom 5 anúncios
    top_anuncios = _normalizar_anuncios(snap.get("top_anuncios"), moeda, "TOP")
    bottom_anuncios = _normalizar_anuncios(snap.get("bottom_anuncios"), moeda, "BOTTOM")

    # 2b. Performance por grupo (formato + ângulo)
    perf = snap.get("performance_grupos") or {}
    grupos = _normalizar_grupos(perf.get("grupos"), moeda)
    grupos_outros = _normalizar_grupos(perf.get("outros"), moeda, limite=4)

    # 3. Leitura por eixo (Hook, Hold, Payoff)
    eixos_raw = snap.get("leitura_eixos") or {}
    eixos_spec = [
        ("hook", "Hook (0–3s)", "[HOOK_TAXA_MEDIA]", "[HOOK_DIAGNOSTICO]", "[HOOK_O_QUE_TESTAR]"),
        ("hold", "Hold (Retenção)", "[HOLD_TAXA_MEDIA]", "[HOLD_DIAGNOSTICO]", "[HOLD_O_QUE_TESTAR]"),
        ("payoff", "Payoff (Conversão)", "[PAYOFF_TAXA_MEDIA]", "[PAYOFF_DIAGNOSTICO]", "[PAYOFF_O_QUE_TESTAR]"),
    ]
    leitura_eixos: list[dict[str, Any]] = []
    for chave, rotulo, ph_taxa, ph_diag, ph_teste in eixos_spec:
        bloco = eixos_raw.get(chave) or {}
        taxa_num = bloco.get("taxa_pct")
        leitura_eixos.append(
            {
                "chave": chave,
                "eixo": rotulo,
                "metrica_nome": _str_ou_ph(bloco.get("metrica_nome"), f"[{chave.upper()}_METRICA]"),
                "taxa_num": float(taxa_num) if isinstance(taxa_num, (int, float)) else None,
                "taxa_fmt": _fmt_pct(taxa_num, ph_taxa),
                "diagnostico": _str_ou_ph(bloco.get("o_que_esta_fraco"), ph_diag),
                "acao_teste": _str_ou_ph(bloco.get("o_que_testar"), ph_teste),
            }
        )

    # 4. Alertas operacionais
    alertas_raw = snap.get("alertas") or []
    if not alertas_raw:
        alertas = [
            {
                "severidade": "ATENCAO",
                "tipo": "[ALERTA_TIPO]",
                "anuncio": "[ALERTA_ANUNCIO]",
                "descricao": "[ALERTA_DESCRICAO]",
            }
        ]
    else:
        alertas = [
            {
                "severidade": _str_ou_ph(a.get("severidade"), "ATENCAO").upper(),
                "tipo": _str_ou_ph(a.get("tipo"), "[ALERTA_TIPO]"),
                "anuncio": _str_ou_ph(a.get("anuncio"), "[ALERTA_ANUNCIO]"),
                "descricao": _str_ou_ph(a.get("descricao"), "[ALERTA_DESCRICAO]"),
            }
            for a in alertas_raw
        ]

    # 5. Próximos testes sugeridos (1–3, no máximo)
    testes_raw = snap.get("proximos_testes") or []
    if not testes_raw:
        proximos_testes = [
            {
                "numero": "1",
                "eixo": "[TESTE_1_EIXO]",
                "hipotese": "[TESTE_1_HIPOTESE]",
                "criterio_sucesso": "[TESTE_1_CRITERIO_SUCESSO]",
            }
        ]
    else:
        proximos_testes = [
            {
                "numero": str(idx),
                "eixo": _str_ou_ph(t.get("eixo"), f"[TESTE_{idx}_EIXO]"),
                "hipotese": _str_ou_ph(t.get("hipotese"), f"[TESTE_{idx}_HIPOTESE]"),
                "criterio_sucesso": _str_ou_ph(
                    t.get("criterio_sucesso"), f"[TESTE_{idx}_CRITERIO_SUCESSO]"
                ),
            }
            for idx, t in enumerate(testes_raw[:3], start=1)
        ]

    # 6. Ficha técnica
    ficha_tecnica = _montar_ficha_tecnica(snap, cfg, stats, data_str)

    return {
        "data": data_str,
        "edicao": f"RELATÓRIO DE PERFORMANCE  |  EDIÇÃO {edicao_num:03d}",
        "edicao_numero": edicao_num,
        "titulo_capa": _str_ou_ph(snap.get("titulo_capa"), "RELATÓRIO DE PERFORMANCE — META ADS"),
        "subtitulo_capa": _str_ou_ph(
            snap.get("subtitulo_capa"),
            f"Análise comparativa do período {ficha_tecnica['periodo_atual']} vs. {ficha_tecnica['periodo_anterior']}",
        ),
        "resumo_executivo": _str_ou_ph(snap.get("resumo_executivo"), ""),
        "kpis": kpis,
        "distribuicao_gasto": dist_gasto,
        "top_anuncios": top_anuncios,
        "bottom_anuncios": bottom_anuncios,
        "performance_grupos": grupos,
        "performance_grupos_outros": grupos_outros,
        "grupos_omitidos": int(perf.get("grupos_omitidos") or 0),
        "leitura_eixos": leitura_eixos,
        "alertas": alertas,
        "proximos_testes": proximos_testes,
        "ficha_tecnica": ficha_tecnica,
    }


def gerar(
    snapshot: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    dir_saida: str | Path = "output",
    dir_dados: str | Path = "data",
    data_execucao: str | None = None,
    estatisticas: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Gera o PDF de performance de Ads e devolve `dados` com a chave 'pdf'."""
    Path(dir_saida).mkdir(parents=True, exist_ok=True)
    dados = montar_dados(
        snapshot=snapshot,
        config=config,
        data_execucao=data_execucao,
        dir_dados=dir_dados,
        estatisticas=estatisticas,
    )
    data_ref = _data_arquivo(data_execucao)
    caminho = Path(dir_saida) / f"relatorio_ads_{data_ref}.pdf"

    try:
        pdf_template.gerar_relatorio(dados, str(caminho))
    except Exception:
        caminho_dbg = Path(dir_saida) / f"dados_{data_ref}_crash.json"
        log.warning("template falhou; dados salvos em %s para reprodução offline", caminho_dbg)
        try:
            caminho_dbg.write_text(
                json.dumps(dados, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
        except Exception:
            log.exception("falha ao gravar dados de crash")
        raise

    numero_usado = int(dados.get("edicao_numero", 1))
    _salvar_proxima_edicao(dir_dados, numero_usado)
    dados["pdf"] = str(caminho)
    log.info("PDF de Ads gerado: %s (edição %03d)", caminho, numero_usado)
    return dados