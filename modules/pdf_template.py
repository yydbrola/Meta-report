# -*- coding: utf-8 -*-
"""Template executivo em ReportLab (Platypus) para Relatórios de Performance Meta Ads.

Dependência: pip install reportlab
Consumo real: modules.pdf_builder.montar_dados() monta o dicionário `dados`,
e pdf_template.gerar_relatorio(dados, caminho_saida) desenha o PDF em A4.
"""

from __future__ import annotations

from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

# ---------------------------------------------------------------------
# IDENTIDADE VISUAL — Relatório Executivo de Mídia Paga
# ---------------------------------------------------------------------
PRIMARY = colors.HexColor("#0F172A")       # Cabeçalhos principais
SECONDARY = colors.HexColor("#1E293B")     # Subcabeçalhos / tabelas secundárias
ACCENT = colors.HexColor("#2563EB")        # Destaque técnico
INK = colors.HexColor("#1E293B")           # Texto principal
MUTED = colors.HexColor("#64748B")         # Rótulos e metadados
SURFACE = colors.HexColor("#F8FAFC")       # Fundo de cartões
ZEBRA = colors.HexColor("#F1F5F9")         # Alternância de linhas
RULE = colors.HexColor("#CBD5E1")          # Bordas e divisores
WHITE = colors.white

# Semântica exclusiva de performance / polaridade / severidade
POS_FG = colors.HexColor("#15803D")
POS_BG = colors.HexColor("#DCFCE7")
WARN_FG = colors.HexColor("#B45309")
WARN_BG = colors.HexColor("#FEF3C7")
CRIT_FG = colors.HexColor("#B91C1C")
CRIT_BG = colors.HexColor("#FEE2E2")
NEU_FG = colors.HexColor("#475569")
NEU_BG = colors.HexColor("#E2E8F0")

PAGE_W, PAGE_H = A4
MARGIN_X = 11 * mm
MARGIN_TOP = 17 * mm
MARGIN_BOTTOM = 14 * mm
CONTENT_W = PAGE_W - 2 * MARGIN_X


# ---------------------------------------------------------------------
# SANITIZAÇÃO E ESTILOS
# ---------------------------------------------------------------------
def _saneia(texto: str) -> str:
    """Remove controles C0/C1 e substitui por espaço caracteres fora de cp1252
    (ex.: emojis em nomes/hooks de anúncios), evitando falhas nas fontes padrão."""
    limpos: list[str] = []
    for c in texto:
        o = ord(c)
        if o in (0x09, 0x0A):
            limpos.append(c)
            continue
        if o <= 0x1F or 0x7F <= o <= 0x9F:
            continue
        try:
            c.encode("cp1252")
        except UnicodeEncodeError:
            c = " "
        if c == " " and limpos and limpos[-1] == " ":
            continue
        limpos.append(c)
    return "".join(limpos)


def esc(texto: Any) -> str:
    """Escapa texto externo para uso seguro em Paragraph."""
    if texto is None:
        return ""
    return escape(_saneia(str(texto))).replace("\n", "<br/>")


def estilos() -> dict[str, ParagraphStyle]:
    return {
        "cover_kicker": ParagraphStyle(
            "CoverKicker", fontName="Helvetica-Bold", fontSize=7.2, leading=9.5,
            textColor=colors.HexColor("#93C5FD"), tracking=0.7, spaceAfter=2,
        ),
        "cover_title": ParagraphStyle(
            "CoverTitle", fontName="Helvetica-Bold", fontSize=14.5, leading=18,
            textColor=WHITE, spaceAfter=2,
        ),
        "cover_subtitle": ParagraphStyle(
            "CoverSubtitle", fontName="Helvetica", fontSize=8.5, leading=11.5,
            textColor=colors.HexColor("#CBD5E1"),
        ),
        "cover_meta_right": ParagraphStyle(
            "CoverMetaRight", fontName="Helvetica", fontSize=7.8, leading=11,
            textColor=colors.HexColor("#E2E8F0"), alignment=TA_RIGHT,
        ),
        "opening_para": ParagraphStyle(
            "OpeningPara", fontName="Helvetica", fontSize=8.8, leading=12.5,
            textColor=INK, spaceBefore=2, spaceAfter=2,
        ),
        "section_kicker": ParagraphStyle(
            "SectionKicker", fontName="Helvetica-Bold", fontSize=6.6, leading=8.5,
            textColor=ACCENT, tracking=0.8, spaceBefore=6, spaceAfter=1,
        ),
        "section": ParagraphStyle(
            "Section", fontName="Helvetica-Bold", fontSize=10.8, leading=13.5,
            textColor=PRIMARY, spaceAfter=4,
        ),
        "kpi_card": ParagraphStyle(
            "KpiCard", fontName="Helvetica-Bold", fontSize=6.8, leading=9.5,
            textColor=MUTED, tracking=0.4,
        ),
        "th": ParagraphStyle(
            "Th", fontName="Helvetica-Bold", fontSize=6.6, leading=8.5,
            textColor=WHITE, alignment=TA_LEFT,
        ),
        "th_dir": ParagraphStyle(
            "ThDir", fontName="Helvetica-Bold", fontSize=6.6, leading=8.5,
            textColor=WHITE, alignment=TA_RIGHT,
        ),
        "th_centro": ParagraphStyle(
            "ThCentro", fontName="Helvetica-Bold", fontSize=6.6, leading=8.5,
            textColor=WHITE, alignment=TA_CENTER,
        ),
        "td": ParagraphStyle(
            "Td", fontName="Helvetica", fontSize=7.3, leading=9.6,
            textColor=INK, alignment=TA_LEFT, wordWrap="CJK",
        ),
        "td_dir": ParagraphStyle(
            "TdDir", fontName="Helvetica", fontSize=7.3, leading=9.6,
            textColor=INK, alignment=TA_RIGHT, wordWrap="CJK",
        ),
        "badge": ParagraphStyle(
            "Badge", fontName="Helvetica-Bold", fontSize=6.4, leading=8.2,
            textColor=PRIMARY, alignment=TA_CENTER, wordWrap="CJK",
        ),
        "axis_header": ParagraphStyle(
            "AxisHeader", fontName="Helvetica-Bold", fontSize=8.5, leading=11,
            textColor=PRIMARY,
        ),
        "axis_metric": ParagraphStyle(
            "AxisMetric", fontName="Helvetica-Bold", fontSize=8.5, leading=11,
            textColor=ACCENT, alignment=TA_RIGHT,
        ),
        "alert_title": ParagraphStyle(
            "AlertTitle", fontName="Helvetica-Bold", fontSize=7.8, leading=10,
            textColor=PRIMARY, wordWrap="CJK",
        ),
        "test_num": ParagraphStyle(
            "TestNum", fontName="Helvetica-Bold", fontSize=9.5, leading=12,
            textColor=ACCENT, alignment=TA_CENTER,
        ),
        "audit_key": ParagraphStyle(
            "AuditKey", fontName="Helvetica-Bold", fontSize=7.2, leading=9.5,
            textColor=SECONDARY,
        ),
        "audit_val": ParagraphStyle(
            "AuditVal", fontName="Helvetica", fontSize=7.4, leading=10,
            textColor=INK, wordWrap="CJK",
        ),
        "disclaimer": ParagraphStyle(
            "Disclaimer", fontName="Helvetica", fontSize=6.8, leading=9,
            textColor=MUTED,
        ),
    }


def _cores_status(rotulo: str) -> tuple[colors.Color, colors.Color]:
    chave = _saneia(rotulo).upper()
    if any(k in chave for k in ("VENCEDOR", "ESCALAR", "SAUDAVEL", "SAUDÁVEL", "POSITIVO", "TOP")):
        return POS_FG, POS_BG
    if any(k in chave for k in ("CRITICO", "CRÍTICO", "FADIGA", "PAUSAR", "DESPERDICIO", "DESPERDÍCIO", "BOTTOM")):
        return CRIT_FG, CRIT_BG
    if any(k in chave for k in ("ATENCAO", "ATENÇÃO", "APRENDIZADO", "VOLUME", "TESTE", "OBSERVACAO", "OBSERVAÇÃO")):
        return WARN_FG, WARN_BG
    return NEU_FG, NEU_BG


# ---------------------------------------------------------------------
# 1. CAPA
# ---------------------------------------------------------------------
def _secao_capa(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    ft = dados.get("ficha_tecnica") or {}
    esq = [
        Paragraph(esc(dados.get("edicao", "RELATÓRIO DE PERFORMANCE")), st["cover_kicker"]),
        Paragraph(esc(dados.get("titulo_capa", "RELATÓRIO DE PERFORMANCE — META ADS")), st["cover_title"]),
        Paragraph(esc(dados.get("subtitulo_capa", "")), st["cover_subtitle"]),
    ]
    dir_p = Paragraph(
        f"<b>Conta:</b> {esc(ft.get('conta_nome', '[CONTA_NOME]'))} ({esc(ft.get('conta_id', '[CONTA_ID]'))})<br/>"
        f"<b>Período:</b> {esc(ft.get('periodo_atual', '[PERIODO_ATUAL]'))}<br/>"
        f"<b>Anterior:</b> {esc(ft.get('periodo_anterior', '[PERIODO_ANTERIOR]'))}<br/>"
        f"<b>Data:</b> {esc(dados.get('data', ft.get('data_geracao', '')))}",
        st["cover_meta_right"],
    )

    banner = Table([[esq, dir_p]], colWidths=[CONTENT_W * 0.62, CONTENT_W * 0.38])
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PRIMARY),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )

    fluxo: list[Any] = [banner]

    resumo_exec = str(dados.get("resumo_executivo") or "").strip()
    if resumo_exec:
        fluxo.append(Spacer(1, 5))
        box = Table(
            [[Paragraph(esc(resumo_exec), st["opening_para"])]],
            colWidths=[CONTENT_W],
        )
        box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                    ("LINEBEFORE", (0, 0), (0, 0), 2.5, ACCENT),
                    ("BOX", (0, 0), (-1, -1), 0.4, RULE),
                    ("LEFTPADDING", (0, 0), (-1, -1), 9),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        fluxo.append(box)

    return fluxo


# ---------------------------------------------------------------------
# 2. KPIs (4 CARTÕES)
# ---------------------------------------------------------------------
def _secao_kpis(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    kpis = dados.get("kpis") or []
    celulas = []
    for kpi in kpis:
        delta = kpi.get("delta") or {}
        pol = str(delta.get("polaridade") or "neutro").lower()
        if pol == "positivo":
            cor_delta = POS_FG.hexval()
        elif pol == "negativo":
            cor_delta = CRIT_FG.hexval()
        else:
            cor_delta = NEU_FG.hexval()

        celulas.append(
            Paragraph(
                f"{esc(kpi.get('titulo', ''))}<br/>"
                f"<font size='12.5' color='#0F172A'><b>{esc(kpi.get('atual', ''))}</b></font><br/>"
                f"<font size='7.2' color='#64748B'>Ant.: {esc(kpi.get('anterior', ''))} </font>"
                f"<font size='7.2' color='{cor_delta}'><b>({esc(delta.get('texto', ''))})</b></font>",
                st["kpi_card"],
            )
        )

    if not celulas:
        return []

    tab = Table([celulas], colWidths=[CONTENT_W / len(celulas)] * len(celulas))
    tab.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.6, RULE),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, RULE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return [Spacer(1, 6), tab]


# ---------------------------------------------------------------------
# 3. TOP 5 E BOTTOM 5 ANÚNCIOS (9 COLUNAS EXATAS)
# ---------------------------------------------------------------------
def _tabela_anuncios(
    itens: list[dict[str, str]],
    st: dict[str, ParagraphStyle],
    cor_cabecalho: colors.Color,
) -> Table:
    # Colunas: Nome, Campanha, Formato, Hook, Gasto, Resultados, CPR, ROAS, Classificação
    larguras = [
        CONTENT_W * 0.155,  # Nome
        CONTENT_W * 0.130,  # Campanha
        CONTENT_W * 0.085,  # Formato
        CONTENT_W * 0.205,  # Hook
        CONTENT_W * 0.085,  # Gasto
        CONTENT_W * 0.085,  # Resultados
        CONTENT_W * 0.075,  # CPR
        CONTENT_W * 0.065,  # ROAS
        CONTENT_W * 0.115,  # Classificação
    ]

    linhas = [
        [
            Paragraph("Nome", st["th"]),
            Paragraph("Campanha", st["th"]),
            Paragraph("Formato", st["th"]),
            Paragraph("Hook", st["th"]),
            Paragraph("Gasto", st["th_dir"]),
            Paragraph("Resultados", st["th_dir"]),
            Paragraph("CPR", st["th_dir"]),
            Paragraph("ROAS", st["th_dir"]),
            Paragraph("Classificação", st["th_centro"]),
        ]
    ]

    comandos = [
        ("BACKGROUND", (0, 0), (-1, 0), cor_cabecalho),
        ("GRID", (0, 0), (-1, -1), 0.45, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]

    for row_idx, item in enumerate(itens, start=1):
        if row_idx % 2 == 0:
            comandos.append(("BACKGROUND", (0, row_idx), (-2, row_idx), ZEBRA))

        classif = str(item.get("classificacao") or "")
        cor_fg, cor_bg = _cores_status(classif)
        comandos.append(("BACKGROUND", (-1, row_idx), (-1, row_idx), cor_bg))

        linhas.append(
            [
                Paragraph(f"<b>{esc(item.get('nome', ''))}</b>", st["td"]),
                Paragraph(esc(item.get("campanha", "")), st["td"]),
                Paragraph(esc(item.get("formato", "")), st["td"]),
                Paragraph(esc(item.get("hook", "")), st["td"]),
                Paragraph(esc(item.get("gasto", "")), st["td_dir"]),
                Paragraph(esc(item.get("resultados", "")), st["td_dir"]),
                Paragraph(esc(item.get("cpr", "")), st["td_dir"]),
                Paragraph(esc(item.get("roas", "")), st["td_dir"]),
                Paragraph(
                    f"<font color='{cor_fg.hexval()}'><b>{esc(classif)}</b></font>",
                    st["badge"],
                ),
            ]
        )

    tab = Table(linhas, colWidths=larguras, repeatRows=1)
    tab.setStyle(TableStyle(comandos))
    return tab


def _secao_anuncios(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    return [
        Spacer(1, 6),
        Paragraph("DESEMPENHO POR CRIATIVO", st["section_kicker"]),
        Paragraph("Top 5 Anúncios", st["section"]),
        _tabela_anuncios(dados.get("top_anuncios") or [], st, PRIMARY),
        Spacer(1, 6),
        Paragraph("Bottom 5 Anúncios", st["section"]),
        _tabela_anuncios(dados.get("bottom_anuncios") or [], st, SECONDARY),
    ]


# ---------------------------------------------------------------------
# 3b. PERFORMANCE POR GRUPO (FORMATO + ÂNGULO)
# ---------------------------------------------------------------------
def _tabela_grupos(
    itens: list[dict[str, str]],
    st: dict[str, ParagraphStyle],
    cor_cabecalho: colors.Color,
) -> Table:
    # Colunas: Grupo, N, Gasto, Hook, Hold, Payoff, CPR, ROAS, Leitura
    larguras = [
        CONTENT_W * 0.20,
        CONTENT_W * 0.05,
        CONTENT_W * 0.10,
        CONTENT_W * 0.07,
        CONTENT_W * 0.07,
        CONTENT_W * 0.08,
        CONTENT_W * 0.09,
        CONTENT_W * 0.07,
        CONTENT_W * 0.27,
    ]

    linhas = [
        [
            Paragraph("Grupo", st["th"]),
            Paragraph("N", st["th_dir"]),
            Paragraph("Gasto", st["th_dir"]),
            Paragraph("Hook", st["th_dir"]),
            Paragraph("Hold", st["th_dir"]),
            Paragraph("Payoff", st["th_dir"]),
            Paragraph("CPR", st["th_dir"]),
            Paragraph("ROAS", st["th_dir"]),
            Paragraph("Leitura", st["th"]),
        ]
    ]

    comandos = [
        ("BACKGROUND", (0, 0), (-1, 0), cor_cabecalho),
        ("GRID", (0, 0), (-1, -1), 0.45, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]

    for row_idx, item in enumerate(itens, start=1):
        if row_idx % 2 == 0:
            comandos.append(("BACKGROUND", (0, row_idx), (-1, row_idx), ZEBRA))
        linhas.append(
            [
                Paragraph(f"<b>{esc(item.get('grupo', ''))}</b>", st["td"]),
                Paragraph(esc(item.get("n", "")), st["td_dir"]),
                Paragraph(esc(item.get("gasto", "")), st["td_dir"]),
                Paragraph(esc(item.get("hook", "")), st["td_dir"]),
                Paragraph(esc(item.get("hold", "")), st["td_dir"]),
                Paragraph(esc(item.get("payoff", "")), st["td_dir"]),
                Paragraph(esc(item.get("cpr", "")), st["td_dir"]),
                Paragraph(esc(item.get("roas", "")), st["td_dir"]),
                Paragraph(esc(item.get("leitura", "")), st["td"]),
            ]
        )

    tab = Table(linhas, colWidths=larguras, repeatRows=1)
    tab.setStyle(TableStyle(comandos))
    return tab


def _secao_performance_grupos(
    dados: dict[str, Any], st: dict[str, ParagraphStyle]
) -> list[Any]:
    grupos = dados.get("performance_grupos") or []
    outros = dados.get("performance_grupos_outros") or []
    if not grupos and not outros:
        return []

    fluxo: list[Any] = [
        Spacer(1, 6),
        Paragraph("CRIATIVO POR GRUPO", st["section_kicker"]),
        Paragraph("Performance por Grupo (Formato + Ângulo)", st["section"]),
    ]

    if grupos:
        fluxo.append(KeepTogether([_tabela_grupos(grupos, st, PRIMARY), Spacer(1, 4)]))
    else:
        fluxo.append(
            Paragraph(
                "Sem grupos classificados com volume suficiente no período.",
                st["disclaimer"],
            )
        )

    if outros:
        fluxo.extend(
            [
                Spacer(1, 4),
                Paragraph("SEGREGAÇÃO", st["section_kicker"]),
                Paragraph("Outros / não classificados", st["section"]),
                _tabela_grupos(outros, st, SECONDARY),
            ]
        )

    nota = (
        "Taxas ponderadas por grupo; “—” indica volume insuficiente. "
        "Payoff compara com a mediana do formato (mín. 3 anúncios); sem base, "
        "usa a mediana da conta e marca “base pequena”. Grupos com tag 'outro' "
        "ficam separados e não entram nas medianas."
    )
    omitidos = int(dados.get("grupos_omitidos") or 0)
    if omitidos > 0:
        nota += f" +{omitidos} grupo(s) omitido(s) por espaço."
    fluxo.append(Paragraph(esc(nota), st["disclaimer"]))
    return fluxo


# ---------------------------------------------------------------------
# 4. LEITURA POR EIXO (HOOK, HOLD, PAYOFF)
# ---------------------------------------------------------------------
def _secao_leitura_eixos(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    fluxo: list[Any] = [
        Spacer(1, 6),
        Paragraph("DIAGNÓSTICO DO FUNIL CRIATIVO", st["section_kicker"]),
        Paragraph("Leitura por Eixo: Hook, Hold e Payoff", st["section"]),
    ]

    for eixo in dados.get("leitura_eixos") or []:
        cab = Table(
            [
                [
                    Paragraph(esc(eixo.get("eixo", "")), st["axis_header"]),
                    Paragraph(
                        f"{esc(eixo.get('metrica_nome', ''))}: <b>{esc(eixo.get('taxa_fmt', ''))}</b>",
                        st["axis_metric"],
                    ),
                ]
            ],
            colWidths=[CONTENT_W * 0.55, CONTENT_W * 0.45],
        )
        cab.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), ZEBRA),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.5, RULE),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ]
            )
        )

        corpo = Table(
            [
                [
                    Paragraph(
                        f"<b>O que está fraco:</b><br/>{esc(eixo.get('diagnostico', ''))}",
                        st["td"],
                    ),
                    Paragraph(
                        f"<b>O que testar:</b><br/>{esc(eixo.get('acao_teste', ''))}",
                        st["td"],
                    ),
                ]
            ],
            colWidths=[CONTENT_W * 0.50, CONTENT_W * 0.50],
        )
        corpo.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), WHITE),
                    ("LINEBEFORE", (1, 0), (1, 0), 0.45, RULE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )

        card = Table([[cab], [corpo]], colWidths=[CONTENT_W])
        card.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.55, RULE),
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, ACCENT),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        fluxo.append(KeepTogether([card, Spacer(1, 4)]))

    return fluxo


# ---------------------------------------------------------------------
# 5. ALERTAS
# ---------------------------------------------------------------------
def _secao_alertas(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    alertas = dados.get("alertas") or []
    fluxo: list[Any] = [
        Spacer(1, 4),
        Paragraph("MONITORAMENTO E RISCO", st["section_kicker"]),
        Paragraph("Alertas Operacionais", st["section"]),
    ]

    for al in alertas:
        sev = str(al.get("severidade") or "ATENCAO")
        cor_fg, cor_bg = _cores_status(sev)
        badge_cell = Paragraph(
            f"<font color='{cor_fg.hexval()}'><b>{esc(sev)}</b></font>",
            st["badge"],
        )
        texto_cell = Paragraph(
            f"<b>{esc(al.get('tipo', ''))}</b> — <font color='#475569'>{esc(al.get('anuncio', ''))}</font><br/>"
            f"{esc(al.get('descricao', ''))}",
            st["td"],
        )

        row_tbl = Table(
            [[badge_cell, texto_cell]],
            colWidths=[CONTENT_W * 0.14, CONTENT_W * 0.86],
        )
        row_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), cor_bg),
                    ("BACKGROUND", (1, 0), (1, 0), SURFACE),
                    ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                    ("LINEAFTER", (0, 0), (0, 0), 0.5, RULE),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        fluxo.append(KeepTogether([row_tbl, Spacer(1, 3.5)]))

    return fluxo


# ---------------------------------------------------------------------
# 6. PRÓXIMOS TESTES (LISTA NUMERADA)
# ---------------------------------------------------------------------
def _secao_proximos_testes(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    testes = (dados.get("proximos_testes") or [])[:3]
    fluxo: list[Any] = [
        Spacer(1, 4),
        Paragraph("PLANO DE AÇÃO", st["section_kicker"]),
        Paragraph("Próximos Testes Sugeridos", st["section"]),
    ]

    for idx, t in enumerate(testes, start=1):
        num = esc(t.get("numero") or str(idx))
        num_cell = Paragraph(f"#{num}", st["test_num"])
        corpo_cell = Paragraph(
            f"<b>Eixo:</b> <font color='#2563EB'><b>{esc(t.get('eixo', ''))}</b></font><br/>"
            f"<b>Hipótese:</b> {esc(t.get('hipotese', ''))}<br/>"
            f"<b>Critério de sucesso:</b> {esc(t.get('criterio_sucesso', ''))}",
            st["td"],
        )

        item_tbl = Table(
            [[num_cell, corpo_cell]],
            colWidths=[CONTENT_W * 0.08, CONTENT_W * 0.92],
        )
        item_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), ZEBRA),
                    ("BACKGROUND", (1, 0), (1, 0), WHITE),
                    ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                    ("LINEAFTER", (0, 0), (0, 0), 0.5, RULE),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        fluxo.append(KeepTogether([item_tbl, Spacer(1, 3.5)]))

    return fluxo


# ---------------------------------------------------------------------
# 7. FICHA TÉCNICA
# ---------------------------------------------------------------------
def _secao_ficha_tecnica(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    ft = dados.get("ficha_tecnica") or {}
    pares = [
        ("Período Analisado", f"{ft.get('periodo_atual', '')} (vs. {ft.get('periodo_anterior', '')})"),
        ("Conta Meta Ads", f"{ft.get('conta_nome', '')} — ID: {ft.get('conta_id', '')}"),
        ("Janela de Atribuição", ft.get("janela_atribuicao", "")),
        ("Modelos Utilizados", ft.get("modelos_usados", "")),
        ("Custos de Execução", ft.get("custos_execucao", "")),
        ("Metodologia", ft.get("metodologia", "")),
        ("Limitações", ft.get("limitacoes", "")),
    ]

    linhas = [
        [Paragraph(esc(k), st["audit_key"]), Paragraph(esc(v), st["audit_val"])]
        for k, v in pares
    ]
    tab = Table(linhas, colWidths=[CONTENT_W * 0.24, CONTENT_W * 0.76])
    tab.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("GRID", (0, 0), (-1, -1), 0.45, RULE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )

    bloco: list[Any] = [
        Spacer(1, 4),
        Paragraph("AUDITORIA E GOVERNANÇA", st["section_kicker"]),
        Paragraph("Ficha Técnica", st["section"]),
        tab,
    ]

    camadas = ft.get("custo_por_camada") or []
    if camadas:
        linhas_cam = [
            [Paragraph("Camada do Pipeline", st["th"]), Paragraph("Custo", st["th_dir"])]
        ]
        for nome, valor_fmt in camadas:
            linhas_cam.append(
                [Paragraph(esc(nome), st["audit_val"]), Paragraph(esc(valor_fmt), st["td_dir"])]
            )
        tab_cam = Table(linhas_cam, colWidths=[CONTENT_W * 0.65, CONTENT_W * 0.35], hAlign="LEFT")
        tab_cam.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), SECONDARY),
                    ("GRID", (0, 0), (-1, -1), 0.45, RULE),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        bloco.extend([Spacer(1, 4), tab_cam])

    bloco.extend(
        [
            Spacer(1, 5),
            HRFlowable(width="100%", thickness=0.45, color=RULE, spaceAfter=3),
            Paragraph(
                "Nota: Valores apresentados diretamente a partir do snapshot processado; classificações automatizadas apoiam a priorização de testes.",
                st["disclaimer"],
            ),
        ]
    )

    return [KeepTogether(bloco)]


# ---------------------------------------------------------------------
# 8. OPCIONAL — DISTRIBUIÇÃO DE GASTO (PIZZA / ROSCA)
# ---------------------------------------------------------------------
def _secao_distribuicao_gasto(dados: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    dist = [
        item for item in (dados.get("distribuicao_gasto") or [])
        if isinstance(item.get("valor"), (int, float)) and item["valor"] > 0
    ]
    if not dist:
        return []

    largura = CONTENT_W
    altura = 104
    d = Drawing(largura, altura)
    d.add(Rect(0, 0, largura, altura, fillColor=SURFACE, strokeColor=RULE, strokeWidth=0.55))

    pie = Pie()
    pie.x = 22
    pie.y = 14
    pie.width = 74
    pie.height = 74
    pie.data = [float(item["valor"]) for item in dist]
    pie.labels = None
    pie.innerRadiusFraction = 0.45
    pie.slices.strokeWidth = 0.6
    pie.slices.strokeColor = WHITE

    paleta = [POS_FG, ACCENT, WARN_FG, CRIT_FG, NEU_FG, SECONDARY]
    for idx, item in enumerate(dist):
        cor = paleta[idx % len(paleta)]
        pie.slices[idx].fillColor = cor
        y_leg = (altura - 22) - (idx * 14)
        if y_leg >= 10:
            d.add(Rect(118, y_leg, 8, 8, fillColor=cor, strokeWidth=0))
            d.add(
                String(
                    132,
                    y_leg + 1,
                    _saneia(f"{item.get('label', '')}: {item.get('valor_fmt', '')}"),
                    fontName="Helvetica",
                    fontSize=7.6,
                    fillColor=INK,
                )
            )

    d.add(pie)

    return [
        KeepTogether(
            [
                Spacer(1, 5),
                Paragraph("ALOCAÇÃO DE VERBA", st["section_kicker"]),
                Paragraph("Distribuição de Gasto por Classificação", st["section"]),
                d,
            ]
        )
    ]


# ---------------------------------------------------------------------
# CABEÇALHO, RODAPÉ E RENDERIZAÇÃO PRINCIPAL
# ---------------------------------------------------------------------
def header_footer(canvas, doc, dados: dict[str, Any]) -> None:
    canvas.saveState()
    ft = dados.get("ficha_tecnica") or {}

    if doc.page > 1:
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN_X, PAGE_H - 12 * mm, PAGE_W - MARGIN_X, PAGE_H - 12 * mm)
        canvas.setFont("Helvetica-Bold", 7)
        canvas.setFillColor(PRIMARY)
        canvas.drawString(
            MARGIN_X,
            PAGE_H - 9.2 * mm,
            _saneia(f"RELATÓRIO DE PERFORMANCE — META ADS  |  {ft.get('conta_nome', '')}"),
        )
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(
            PAGE_W - MARGIN_X,
            PAGE_H - 9.2 * mm,
            _saneia(f"{ft.get('periodo_atual', '')}  |  {dados.get('data', '')}"),
        )

    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.5)
    canvas.line(MARGIN_X, 10.5 * mm, PAGE_W - MARGIN_X, 10.5 * mm)
    canvas.setFont("Helvetica", 6.8)
    canvas.setFillColor(MUTED)
    canvas.drawString(
        MARGIN_X,
        7 * mm,
        _saneia(f"Conta: {ft.get('conta_nome', '')} ({ft.get('conta_id', '')})"),
    )
    canvas.drawRightString(PAGE_W - MARGIN_X, 7 * mm, f"Página {doc.page:02d}")
    canvas.restoreState()


def gerar_relatorio(dados: dict[str, Any], caminho_saida: str) -> None:
    """Desenha o relatório executivo de performance Meta Ads em PDF (A4)."""
    st = estilos()
    doc = BaseDocTemplate(
        caminho_saida,
        pagesize=A4,
        leftMargin=MARGIN_X,
        rightMargin=MARGIN_X,
        topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOTTOM,
        title="Relatório de Performance — Meta Ads",
        subject="Análise periódica de campanhas e criativos Meta Ads",
        pageCompression=1,
    )

    frame_unico = Frame(
        MARGIN_X,
        MARGIN_BOTTOM,
        CONTENT_W,
        PAGE_H - MARGIN_TOP - MARGIN_BOTTOM,
        id="corpo_unico",
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
    )
    draw = lambda canvas, current_doc: header_footer(canvas, current_doc, dados)
    doc.addPageTemplates([PageTemplate(id="relatorio", frames=[frame_unico], onPage=draw)])

    story: list[Any] = []
    story.extend(_secao_capa(dados, st))                # 1. Capa
    story.extend(_secao_kpis(dados, st))                # 2. KPIs
    story.extend(_secao_anuncios(dados, st))            # 3. Top 5 e Bottom 5 anúncios
    story.extend(_secao_performance_grupos(dados, st))  # 3b. Performance por grupo
    story.extend(_secao_leitura_eixos(dados, st))       # 4. Leitura por eixo
    story.extend(_secao_alertas(dados, st))             # 5. Alertas
    story.extend(_secao_proximos_testes(dados, st))     # 6. Próximos testes
    story.extend(_secao_ficha_tecnica(dados, st))       # 7. Ficha técnica
    story.extend(_secao_distribuicao_gasto(dados, st))  # 8. Opcional: distribuição de gasto

    doc.build(story)