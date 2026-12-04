"""Tela de captação: parâmetros de busca + modal de captação real."""
import queue
from tkinter import messagebox

import customtkinter as ctk

from app import theme as t
from app.core.whatsapp import DEFAULT_WHATSAPP_MODE
from app.services.leads_store import LeadStore
from app.services.runner import ScraperRunner
from app.services.search_plan import DEFAULT_BUDGET_MODE, plan_phases
from app.services.search_strategy import DEFAULT_RADIUS_KM, estimate_cell_count
from app.storage import load_prefs, save_prefs
from app.widgets import (Card, PageHeader, LabeledEntry, LabeledSlider, ChipInput,
                         TypeSelector, StatCard, ExplainedSelector, primary_button,
                         secondary_button)

WHATSAPP_LABELS = {
    "Estrito": "estrito",
    "Equilibrado": "equilibrado",
    "Permissivo": "permissivo",
}
WHATSAPP_LABEL_BY_MODE = {value: key for key, value in WHATSAPP_LABELS.items()}

BUDGET_LABELS = {
    "Rápido (40)": "rapido",
    "Padrão (120)": "padrao",
    "Completo": "completo",
}
BUDGET_LABEL_BY_MODE = {value: key for key, value in BUDGET_LABELS.items()}

WHATSAPP_DESCRIPTIONS = {
    "Estrito": "Só aceita celular ou WhatsApp confirmado no site. Menos leads, "
               "mas com altíssima chance de contato.",
    "Equilibrado": "Aceita celular e também fixo quando o site confirma WhatsApp. "
                   "Equilíbrio entre volume e qualidade.",
    "Permissivo": "Aceita qualquer telefone válido, inclusive fixo sem confirmação. "
                  "Mais leads, com validação manual recomendada.",
}

BUDGET_DESCRIPTIONS = {
    "Rápido (40)": "Até 40 buscas no Google Maps. Ideal para testar uma região "
                   "pequena ou fazer a primeira prospecção.",
    "Padrão (120)": "Até 120 buscas. Cobre bem uma cidade ou região média "
                    "mantendo o tempo de captação sob controle.",
    "Completo": "Sem limite de buscas. Prioriza cobertura máxima da região — "
                "pode levar bem mais tempo.",
}

WHATSAPP_GUIDE = [
    ("Estrito", "Qualidade máxima", WHATSAPP_DESCRIPTIONS["Estrito"]),
    ("Equilibrado", "Recomendado", WHATSAPP_DESCRIPTIONS["Equilibrado"]),
    ("Permissivo", "Volume máximo", WHATSAPP_DESCRIPTIONS["Permissivo"]),
]

BUDGET_GUIDE = [
    ("Rápido", "Primeira prospecção", BUDGET_DESCRIPTIONS["Rápido (40)"]),
    ("Padrão", "Uso do dia a dia", BUDGET_DESCRIPTIONS["Padrão (120)"]),
    ("Completo", "Cobertura máxima", BUDGET_DESCRIPTIONS["Completo"]),
]


class SearchScreen(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._prefs = load_prefs()
        self._store = LeadStore()
        self._runner = None
        self._events = None
        self._modal = None
        self._guide_modal = None

        PageHeader(self, "Nova captação",
                   "Defina a região e os filtros para encontrar hospedagens de alto padrão."
                   ).grid(row=0, column=0, sticky="ew", pady=(0, 20))

        self._build_form()
        self._restore_prefs()

    # ---------- formulário ----------
    def _build_form(self) -> None:
        card = Card(self, "Parâmetros da busca")
        card.grid(row=1, column=0, sticky="nsew")

        scroll = ctk.CTkScrollableFrame(card, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=10, pady=(6, 14))
        body = ctk.CTkFrame(scroll, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=8, pady=8)
        body.grid_columnconfigure((0, 1), weight=1, uniform="c")

        self.location = LabeledEntry(body, "Localização", "Ex.: Campos do Jordão, SP",
                                     "Cidade, região ou endereço central da busca")
        self.location.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        self.location.entry.bind("<KeyRelease>", lambda _event: self._update_plan())

        self.keywords = ChipInput(body, "Palavras-chave",
                                  "Digite e pressione Enter (ou vírgula)…",
                                  on_change=self._update_plan)
        self.keywords.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 14))

        self.radius = LabeledSlider(
            body, "Área de cobertura", 1.0, 500.0, 499, DEFAULT_RADIUS_KM,
            "{:.0f}", suffix="km", on_change=self._update_plan)
        self.radius.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 14))

        self.rating = LabeledSlider(body, "Nota mínima", 0.0, 5.0, 50, 4.5, "{:.1f}",
                                    prefix="★")
        self.rating.grid(row=3, column=0, sticky="ew", padx=(0, 10), pady=(0, 14))
        self.reviews = LabeledSlider(body, "Mín. de avaliações", 0, 2000, 2000, 30, "{:.0f}")
        self.reviews.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=(0, 14))

        initial_types: list[str] = []
        seen_types: set[str] = set()
        for source in (
            self._prefs.get("custom_types", []),
            self._store.recent_capture_types(limit=5),
            (
                "hostel",
                "camping",
                "airbnb",
                "albergues",
                "alojamento",
                "chácara",
                "rancho",
                "casa de temporada",
                "flat",
                "hospedaria",
                "apartamento temporada",
            ),
        ):
            if not isinstance(source, (list, tuple)):
                continue
            for item in source:
                norm = " ".join(str(item or "").strip().split())
                if norm and norm.casefold() not in seen_types:
                    seen_types.add(norm.casefold())
                    initial_types.append(norm)

        self.types = TypeSelector(body, [],
                                  custom=initial_types,
                                  on_change=self._on_types_changed)
        self.types.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(0, 10))

        self.whatsapp = ExplainedSelector(
            body, "Validação de WhatsApp", list(WHATSAPP_LABELS),
            WHATSAPP_DESCRIPTIONS, WHATSAPP_LABEL_BY_MODE[DEFAULT_WHATSAPP_MODE],
            command=lambda _value: self._update_plan(),
            on_guide=self._open_guide, guide_label="Entenda as 3 formas")
        self.whatsapp.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 12))

        self.budget = ExplainedSelector(
            body, "Nível de captação", list(BUDGET_LABELS),
            BUDGET_DESCRIPTIONS, BUDGET_LABEL_BY_MODE[DEFAULT_BUDGET_MODE],
            command=lambda _value: self._update_plan(),
            on_guide=self._open_guide, guide_label="Entenda os 3 níveis")
        self.budget.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(0, 14))

        self.term_window = LabeledSlider(
            body, "Encerrar termo após K células sem lead", 3, 20, 17, 8,
            "{:.0f}", suffix="células", on_change=self._update_plan)
        self.term_window.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(0, 14))

        self.plan_box = ctk.CTkFrame(body, fg_color=t.PRIMARY_LIGHT, corner_radius=10)
        self.plan_box.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self.plan_title = ctk.CTkLabel(self.plan_box, text="Plano de busca",
                                       font=t.font(12, "bold"), text_color=t.PRIMARY,
                                       anchor="w")
        self.plan_title.pack(fill="x", padx=14, pady=(10, 2))
        self.plan_label = ctk.CTkLabel(self.plan_box, text="", font=t.font(11),
                                       text_color=t.MUTED, anchor="w", justify="left",
                                       wraplength=700)
        self.plan_label.pack(fill="x", padx=14, pady=(0, 10))

        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(18, 0))
        actions.grid_columnconfigure(0, weight=1)
        primary_button(actions, "▶  Iniciar captação", self._on_start).grid(
            row=0, column=0, sticky="ew", padx=(0, 8))
        secondary_button(actions, "Refiltrar cache", self._on_refilter, width=150).grid(
            row=0, column=1, padx=(0, 8))
        secondary_button(actions, "Limpar", self._on_clear, width=100).grid(row=0, column=2)
        self.feedback = ctk.CTkLabel(actions, text="", font=t.font(11),
                                     text_color=t.WARNING, anchor="w")
        self.feedback.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        self.resume_btn = secondary_button(
            actions, "↺  Retomar captação anterior", self._on_resume
        )
        self._interrupted_capture: dict | None = None
        self._refresh_resume_button()

    def on_show(self) -> None:
        self._refresh_resume_button()

    # ---------- preferências ----------
    def _restore_prefs(self) -> None:
        keywords = self._prefs.get("keywords")
        if isinstance(keywords, list):
            self.keywords.set(keywords)
        selected = self._prefs.get("selected_types")
        if isinstance(selected, list):
            self.types.set_selected(selected)
        radius = self._prefs.get("radius_km")
        if isinstance(radius, (int, float)) and radius > 0:
            self.radius.set(float(radius))
        whatsapp_mode = self._prefs.get("whatsapp_mode")
        if whatsapp_mode in WHATSAPP_LABEL_BY_MODE:
            self.whatsapp.set(WHATSAPP_LABEL_BY_MODE[whatsapp_mode])
        budget_mode = self._prefs.get("budget_mode")
        if budget_mode in BUDGET_LABEL_BY_MODE:
            self.budget.set(BUDGET_LABEL_BY_MODE[budget_mode])
        term_window = self._prefs.get("term_stop_window")
        if isinstance(term_window, (int, float)) and term_window > 0:
            self.term_window.set(float(term_window))
        self._update_plan()

    def _persist(self, params: dict) -> None:
        stored = self._prefs.get("recent_keywords")
        recent = [r for r in stored if isinstance(r, str)] if isinstance(stored, list) else []
        for kw in params["keywords"]:
            if kw.casefold() not in {r.casefold() for r in recent}:
                recent.insert(0, kw)
        self._prefs = {
            "custom_types": self.types.get_custom(),
            "selected_types": params["types"],
            "keywords": params["keywords"],
            "recent_keywords": recent[:20],
            "radius_km": params["radius_km"],
            "whatsapp_mode": params["whatsapp_mode"],
            "budget_mode": params["budget_mode"],
            "term_stop_window": params.get("term_stop_window", 8),
        }
        save_prefs(self._prefs)

    def _on_types_changed(self) -> None:
        self._prefs["custom_types"] = self.types.get_custom()
        save_prefs(self._prefs)
        self._update_plan()

    def _open_guide(self) -> None:
        if self._guide_modal is not None:
            try:
                if self._guide_modal.winfo_exists():
                    self._guide_modal.focus()
                    return
            except Exception:
                self._guide_modal = None
        self._guide_modal = _OptionsGuideModal(self)

    def _plan_estimate(self):
        params = self.collect_params()
        phase1, phase2 = plan_phases(params["keywords"], params["types"])
        cells = estimate_cell_count(params["radius_km"])
        return params, phase1, phase2, cells, len(phase1) * cells

    def _update_plan(self) -> None:
        label = getattr(self, "plan_label", None)
        title = getattr(self, "plan_title", None)
        if label is None or title is None:
            return
        try:
            if not label.winfo_exists() or not title.winfo_exists():
                return
        except Exception:
            return
        params, phase1, phase2, cells, total = self._plan_estimate()
        if not params["location"]:
            title.configure(text="Plano de busca")
            label.configure(
                text="Informe a localização para calcular o centro da busca.",
                text_color=t.MUTED,
            )
            return
        if not phase1:
            title.configure(text="Plano de busca")
            label.configure(
                text="Informe ao menos um tipo ou palavra-chave.",
                text_color=t.MUTED,
            )
            return

        radius = int(round(params["radius_km"]))
        title.configure(text=f"Plano de busca ({total} inicial(is))")
        extra = (
            f"Fase 2 ({len(phase2)} termo(s) combinados): só em células saturadas."
            if phase2
            else "Células saturadas são subdivididas automaticamente."
        )
        text = (
            f"Fase 1 ({len(phase1)}): {' · '.join(phase1)}\n"
            f"Cobertura de {radius} km: ~{cells} célula(s) inicial(is) × "
            f"{len(phase1)} termo(s) = {total} busca(s).\n"
            f"{extra}"
        )
        label.configure(text=text, text_color=t.MUTED)

    # ---------- handlers ----------
    def collect_params(self) -> dict:
        return {
            "location": self.location.get(),
            "keywords": self.keywords.get(),
            "radius_km": float(round(self.radius.get())),
            "min_rating": round(self.rating.get(), 1),
            "min_reviews": round(self.reviews.get()),
            "types": self.types.get_selected(),
            "whatsapp_mode": WHATSAPP_LABELS.get(
                self.whatsapp.get(), DEFAULT_WHATSAPP_MODE
            ),
            "budget_mode": BUDGET_LABELS.get(
                self.budget.get(), DEFAULT_BUDGET_MODE
            ),
            "term_stop_window": int(round(self.term_window.get())),
            "site_probe": True,
        }

    def _launch_capture(self, params: dict) -> None:
        if self._runner and self._runner.is_running():
            self.feedback.configure(text="Captação em andamento. Use o indicador para acompanhar.")
            self.show_capture_progress()
            return
        if self._modal is not None:
            try:
                if self._modal.winfo_exists():
                    self._modal.show_progress()
                    return
            except Exception:
                self._modal = None
        self.feedback.configure(text="")
        self._persist(params)
        self._events = queue.Queue()
        self._runner = ScraperRunner(self._events)
        if not self._runner.start(params):
            self.feedback.configure(text="Não foi possível iniciar a captação.")
            return
        self._set_capture_state(True, None)
        self._modal = _CaptureModal(
            self, params, self._events, self._runner,
            on_view_leads=self._go_to_leads,
            on_stats=lambda stats: self._set_capture_state(True, stats),
            on_finished=self._on_capture_finished,
            on_close=self._on_capture_modal_closed,
        )

    def _set_capture_state(self, active: bool, stats: dict | None = None) -> None:
        top = self.winfo_toplevel()
        if hasattr(top, "set_capture_state"):
            top.set_capture_state(active, stats)

    def _on_capture_finished(self, stats: dict | None) -> None:
        self._set_capture_state(False, stats)
        self._refresh_resume_button()

    def _on_capture_modal_closed(self) -> None:
        self._modal = None
        self._refresh_resume_button()

    def show_capture_progress(self) -> None:
        modal = self._modal
        if modal is None:
            return
        try:
            if modal.winfo_exists():
                modal.show_progress()
            else:
                self._modal = None
        except Exception:
            self._modal = None

    def hide_capture_progress(self) -> None:
        modal = self._modal
        if modal is None:
            return
        try:
            if modal.winfo_exists() and modal.is_capture_running():
                modal.withdraw()
        except Exception:
            pass

    def _refresh_resume_button(self) -> None:
        if not hasattr(self, "resume_btn"):
            return
        self._store.reload()
        interrupted = self._store.last_interrupted_capture()
        self._interrupted_capture = interrupted
        if interrupted:
            loc = str((interrupted.get("params") or {}).get("location") or "").strip()
            label = (
                f"↺  Retomar captação anterior ({loc})"
                if loc
                else "↺  Retomar captação anterior"
            )
            self.resume_btn.configure(text=label)
            self.resume_btn.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        else:
            self.resume_btn.grid_forget()

    def _on_resume(self) -> None:
        self._refresh_resume_button()
        interrupted = self._interrupted_capture
        if not interrupted:
            self.feedback.configure(text="Não há captação interrompida para retomar.")
            return
        params = dict(interrupted.get("params") or {})
        params["resume_capture_id"] = interrupted["id"]
        self._launch_capture(params)

    def _on_start(self) -> None:
        params = self.collect_params()
        if not params["location"]:
            self.feedback.configure(text="Informe a localização para iniciar a captação.")
            return
        if not params["keywords"] and not params["types"]:
            self.feedback.configure(
                text="Adicione ao menos uma palavra-chave ou selecione um tipo.")
            return
        self._launch_capture(params)

    def _on_refilter(self) -> None:
        store = LeadStore()
        try:
            raw_count = store.raw_count()
        finally:
            store.close()
        if not raw_count:
            self.feedback.configure(
                text="Nenhum lugar em cache ainda. Faça uma captação primeiro.")
            return
        params = self.collect_params()
        params["from_cache"] = True
        self._launch_capture(params)

    def _on_clear(self) -> None:
        self.location.set("")
        self.keywords.set([])
        self.radius.set(DEFAULT_RADIUS_KM)
        self.rating.set(4.5)
        self.reviews.set(30)
        self.types.select_all()
        self.whatsapp.set(WHATSAPP_LABEL_BY_MODE[DEFAULT_WHATSAPP_MODE])
        self.feedback.configure(text="")
        self._update_plan()

    def _go_to_leads(self) -> None:
        top = self.winfo_toplevel()
        if hasattr(top, "show"):
            top.show("leads")


class _OptionsGuideModal(ctk.CTkToplevel):
    """Guia visual das 3 formas de WhatsApp e dos 3 níveis de captação."""

    def __init__(self, parent):
        top = parent.winfo_toplevel()
        super().__init__(top)
        self.title("Entenda as opções")
        self.resizable(False, False)
        self.configure(fg_color=t.BG)
        self.geometry(self._center(top, 660, 690))
        self.transient(top)
        self.protocol("WM_DELETE_WINDOW", self._close)
        try:
            self.grab_set()
        except Exception:
            pass

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=22)
        ctk.CTkLabel(body, text="Entenda as opções", font=t.font(22, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(
            body,
            text="Escolha como validar o WhatsApp e quanto a captação deve se aprofundar.",
            font=t.font(12), text_color=t.MUTED, anchor="w", justify="left",
            wraplength=600,
        ).pack(fill="x", pady=(2, 0))

        scroll = ctk.CTkScrollableFrame(body, fg_color="transparent")
        scroll.pack(fill="both", expand=True, pady=(16, 0))
        self._section(
            scroll, "3 formas de validar o WhatsApp",
            "Define quem entra na lista de leads e o esforço de validação.",
            WHATSAPP_GUIDE,
        )
        self._section(
            scroll, "3 níveis de captação",
            "Define o alcance da busca e quanto tempo a captação pode levar.",
            BUDGET_GUIDE,
        )

        primary_button(body, "Entendi", self._close).pack(fill="x", pady=(16, 0))

    @staticmethod
    def _center(win, width: int, height: int) -> str:
        win.update_idletasks()
        x = win.winfo_rootx() + (win.winfo_width() - width) // 2
        y = win.winfo_rooty() + (win.winfo_height() - height) // 2
        return f"{width}x{height}+{max(x, 0)}+{max(y, 0)}"

    @classmethod
    def _section(cls, parent, title: str, subtitle: str, items) -> None:
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.pack(fill="x", pady=(0, 18))
        ctk.CTkLabel(wrap, text=title, font=t.font(14, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(wrap, text=subtitle, font=t.font(11), text_color=t.MUTED,
                     anchor="w").pack(fill="x", pady=(1, 8))
        for index, (name, tag, description) in enumerate(items, 1):
            row = ctk.CTkFrame(wrap, fg_color=t.WHITE, corner_radius=12,
                               border_width=1, border_color=t.BORDER)
            row.pack(fill="x", pady=(0, 8))
            inner = ctk.CTkFrame(row, fg_color="transparent")
            inner.pack(fill="x", padx=14, pady=12)
            ctk.CTkLabel(inner, text=str(index), width=26, height=26, corner_radius=13,
                         fg_color=t.PRIMARY, text_color=t.WHITE,
                         font=t.font(12, "bold")).pack(side="left", padx=(0, 10))
            text = ctk.CTkFrame(inner, fg_color="transparent")
            text.pack(side="left", fill="x", expand=True)
            head = ctk.CTkFrame(text, fg_color="transparent")
            head.pack(fill="x")
            ctk.CTkLabel(head, text=name, font=t.font(12, "bold"),
                         text_color=t.TEXT, anchor="w").pack(side="left")
            ctk.CTkLabel(head, text=tag, font=t.font(10, "bold"),
                         text_color=t.PRIMARY_LIGHT, fg_color=t.PRIMARY,
                         corner_radius=6).pack(side="left", padx=(8, 0))
            ctk.CTkLabel(text, text=description, font=t.font(11), text_color=t.MUTED,
                         anchor="w", justify="left", wraplength=470).pack(
                fill="x", pady=(2, 0))

    def _close(self) -> None:
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()


class _CaptureModal(ctk.CTkToplevel):
    """Progresso real da captação, log ao vivo e resumo final."""

    def __init__(self, parent, params: dict, events: "queue.Queue",
                 runner: ScraperRunner, on_view_leads=None, on_close=None,
                 on_stats=None, on_finished=None):
        super().__init__(parent)
        self._params = params
        self._events = events
        self._runner = runner
        self._on_view_leads = on_view_leads
        self._on_close_cb = on_close
        self._on_stats_cb = on_stats
        self._on_finished_cb = on_finished
        self._after_id = None
        self._finished = False
        self._error = ""
        self._stats = {
            "found": 0,
            "found_raw": 0,
            "queries": [],
            "discarded": {},
            "detail_failed": 0,
            "new": 0,
            "duplicates": 0,
            "useful_new": 0,
            "new_per_search": 0.0,
            "useful_per_search": 0.0,
            "searches_saved": 0,
            "empty_cells": 0,
            "term_stops": 0,
            "site_probe": {},
            "stopped": False,
            "radius_km": params.get("radius_km"),
            "cells": {},
        }

        top = parent.winfo_toplevel()
        self.title("Captação de leads")
        self.resizable(False, False)
        self.configure(fg_color=t.BG)
        self.geometry(self._center(top, 700, 790))
        self.transient(top)
        self.protocol("WM_DELETE_WINDOW", self._on_request_close)

        self._body = ctk.CTkFrame(self, fg_color="transparent")
        self._body.pack(fill="both", expand=True, padx=24, pady=24)
        self._build_progress()
        self._after_id = self.after(120, self._drain)

    @staticmethod
    def _center(win, width: int, height: int) -> str:
        win.update_idletasks()
        x = win.winfo_rootx() + (win.winfo_width() - width) // 2
        y = win.winfo_rooty() + (win.winfo_height() - height) // 2
        return f"{width}x{height}+{max(x, 0)}+{max(y, 0)}"

    def _cancel_after(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _clear_body(self) -> None:
        self._cancel_after()
        for child in self._body.winfo_children():
            child.destroy()

    def _build_progress(self) -> None:
        self._clear_body()
        ctk.CTkLabel(self._body, text="Captando leads…", font=t.font(20, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(self._body, text=self._params.get("location", ""), font=t.font(13),
                     text_color=t.MUTED, anchor="w").pack(fill="x", pady=(2, 0))

        self._bar = ctk.CTkProgressBar(self._body, progress_color=t.PRIMARY,
                                       fg_color=t.PRIMARY_LIGHT, height=10)
        self._bar.pack(fill="x", pady=(22, 8))
        self._bar.set(0)
        self._pct = ctk.CTkLabel(self._body, text="0%", font=t.font(12, "bold"),
                                 text_color=t.PRIMARY, anchor="e")
        self._pct.pack(fill="x")

        stats = ctk.CTkFrame(self._body, fg_color="transparent")
        stats.pack(fill="x", pady=(16, 0))
        stats.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="s")
        self._stat_found = StatCard(stats, "Encontrados", "0")
        self._stat_found.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._stat_new = StatCard(stats, "Novos", "0", t.SUCCESS)
        self._stat_new.grid(row=0, column=1, sticky="ew", padx=4)
        self._stat_dup = StatCard(stats, "Duplicados", "0", t.WARNING)
        self._stat_dup.grid(row=0, column=2, sticky="ew", padx=4)
        self._stat_discarded = StatCard(stats, "Descartados", "0", t.MUTED)
        self._stat_discarded.grid(row=0, column=3, sticky="ew", padx=(4, 0))

        metrics = ctk.CTkFrame(self._body, fg_color="transparent")
        metrics.pack(fill="x", pady=(8, 0))
        metrics.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="s")
        self._stat_per_search = StatCard(metrics, "Novos/busca", "0,0", t.PRIMARY)
        self._stat_per_search.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._stat_useful = StatCard(metrics, "Úteis/busca", "0,0", t.SUCCESS)
        self._stat_useful.grid(row=0, column=1, sticky="ew", padx=4)
        self._stat_saved = StatCard(metrics, "Buscas poupadas", "0", t.MUTED)
        self._stat_saved.grid(row=0, column=2, sticky="ew", padx=4)
        self._stat_empty = StatCard(metrics, "Células vazias", "0", t.MUTED)
        self._stat_empty.grid(row=0, column=3, sticky="ew", padx=(4, 0))

        ctk.CTkLabel(self._body, text="Atividade", font=t.font(12, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x", pady=(16, 4))
        self._logbox = ctk.CTkTextbox(self._body, height=110, fg_color=t.WHITE,
                                      text_color=t.TEXT, border_color=t.BORDER,
                                      border_width=1, font=t.font(11), wrap="word")
        self._logbox.pack(fill="x")
        self._logbox.configure(state="disabled")

        live = ctk.CTkFrame(self._body, fg_color="transparent")
        live.pack(fill="x", pady=(14, 0))
        live.grid_columnconfigure((0, 1), weight=1)
        secondary_button(live, "Ocultar", self.withdraw).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        secondary_button(live, "Ver leads (continua)", self._view_leads_live).grid(
            row=0, column=1, sticky="ew", padx=(6, 0))

        self._stop_btn = secondary_button(self._body, "Parar captação", self._on_stop)
        self._stop_btn.pack(fill="x", pady=(8, 0))

    # ---------- fila de eventos ----------
    def _drain(self) -> None:
        self._after_id = None
        if not self.winfo_exists():
            return
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            self._handle(event)
            if self._finished:
                return
        if not self._finished:
            self._after_id = self.after(120, self._drain)

    def _handle(self, event) -> None:
        if event.kind == "log":
            self._log(str(event.payload))
        elif event.kind == "progress":
            self._set_progress(event.payload)
        elif event.kind == "stats":
            self._update_stats(event.payload or {})
        elif event.kind == "lead":
            lead = event.payload or {}
            self._log(f"Novo lead: {lead.get('nome') or 'sem nome'}")
        elif event.kind == "error":
            self._error = str(event.payload or "Erro desconhecido.")
            self._log("Erro: " + self._error)
        elif event.kind == "done":
            self._finish(event.payload)

    def _log(self, message: str) -> None:
        box = getattr(self, "_logbox", None)
        if box is None or not box.winfo_exists():
            return
        box.configure(state="normal")
        box.insert("end", f"— {message}\n")
        lines = int(box.index("end-1c").split(".")[0])
        if lines > 200:
            box.delete("1.0", f"{lines - 200}.0")
        box.see("end")
        box.configure(state="disabled")

    def _set_progress(self, value) -> None:
        try:
            value = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return
        if not hasattr(self, "_bar") or not self._bar.winfo_exists():
            return
        self._bar.set(value)
        self._pct.configure(text=f"{int(value * 100)}%")

    @staticmethod
    def _discarded_total(stats: dict) -> int:
        return sum(int(value or 0) for value in (stats.get("discarded") or {}).values())

    @staticmethod
    def _fmt_rate(value) -> str:
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            number = 0.0
        return f"{number:.2f}".replace(".", ",")

    def _update_stats(self, stats: dict) -> None:
        self._stats = dict(stats)
        if self._on_stats_cb:
            self._on_stats_cb(self._stats)
        if not hasattr(self, "_stat_found") or not self._stat_found.winfo_exists():
            return
        self._stat_found.set(str(stats.get("found", 0)))
        self._stat_new.set(str(stats.get("new", 0)))
        self._stat_dup.set(str(stats.get("duplicates", 0)))
        self._stat_discarded.set(str(self._discarded_total(stats)))
        self._stat_per_search.set(self._fmt_rate(stats.get("new_per_search")))
        self._stat_useful.set(self._fmt_rate(stats.get("useful_per_search")))
        self._stat_saved.set(str(int(stats.get("searches_saved") or 0)))
        self._stat_empty.set(str(int(stats.get("empty_cells") or 0)))

    # ---------- ações ----------
    def _on_stop(self) -> None:
        self._runner.stop()
        try:
            self._stop_btn.configure(text="Parando…", state="disabled")
        except Exception:
            pass
        self._log("Parada solicitada; finalizando com segurança…")

    def is_capture_running(self) -> bool:
        return not self._finished and self._runner.is_running()

    def show_progress(self) -> None:
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _finish(self, stats) -> None:
        self._finished = True
        self._cancel_after()
        if stats:
            self._stats = dict(stats)
        if self._on_finished_cb:
            self._on_finished_cb(self._stats)
        if self._error or not stats:
            self._build_error()
        else:
            self._build_summary()
        # Se o usuário estava em outra tela, traz o resumo para frente.
        try:
            if not self.winfo_viewable():
                self.show_progress()
        except Exception:
            pass

    @staticmethod
    def _funnel_text(stats: dict) -> str:
        raw = int(stats.get("found_raw") or 0)
        found = int(stats.get("found") or 0)
        discarded = stats.get("discarded") or {}
        labels = {
            "nota_ausente": "sem nota",
            "avaliacoes_ausentes": "sem avaliações",
            "nota_baixa": "nota baixa",
            "avaliacoes_baixas": "avaliações baixas",
            "fora_raio": "fora do raio",
            "outra_cidade": "outra cidade",
            "categoria_excluida": "categoria excluída",
            "sem_telefone": "sem telefone",
            "telefone_invalido": "telefone inválido",
            "fixo_sem_whatsapp": "fixo sem WhatsApp",
        }
        parts = [
            f"{labels.get(key, key)}: {int(value)}"
            for key, value in discarded.items()
            if int(value or 0)
        ]
        total = sum(int(value or 0) for value in discarded.values())
        line = f"Resultados brutos: {raw}  •  Únicos: {found}  •  Descartados: {total}"
        if parts:
            line += "\n" + "  •  ".join(parts)
        cells = stats.get("cells") or {}
        no_coords = int(cells.get("no_coords") or 0)
        if no_coords:
            line += f"\nSem coordenadas (mantidos): {no_coords}"
        detail_failed = int(stats.get("detail_failed") or 0)
        if detail_failed:
            line += f"\nFalhas ao abrir detalhe: {detail_failed}"
        return line

    @staticmethod
    def _queries_text(queries) -> str:
        if not queries:
            return "Nenhuma busca registrada."
        lines = []
        for index, query in enumerate(queries, 1):
            cell = query.get("cell") or {}
            size = cell.get("size_km")
            lat, lng = cell.get("lat"), cell.get("lng")
            location = ""
            if size is not None and lat is not None and lng is not None:
                location = f" [célula {float(size):g} km @ {float(lat):.4f},{float(lng):.4f}]"
            line = (
                f"{index}. {query.get('term') or '?'}{location} — "
                f"{int(query.get('found') or 0)} resultado(s)"
            )
            error = str(query.get("error") or "")
            if error:
                line += f"  •  {error}"
            lines.append(line)
            url = str(query.get("url") or "")
            if url:
                lines.append(f"    {url}")
        return "\n".join(lines)

    def _build_summary(self) -> None:
        self._clear_body()
        stats = self._stats
        found = int(stats.get("found") or 0)
        new = int(stats.get("new") or 0)
        duplicate = int(stats.get("duplicates") or 0)
        stopped = bool(stats.get("stopped"))
        discarded_total = self._discarded_total(stats)
        queries = stats.get("queries") or []
        params = self._params

        title = (
            "Captação interrompida"
            if stopped
            else ("Refiltragem concluída" if params.get("from_cache") else "Captação concluída")
        )
        ctk.CTkLabel(self._body, text=title, font=t.font(20, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x")
        subtitle_base = params.get("location") or "Todo o cache local"
        subtitle = subtitle_base + ("  •  resumo parcial" if stopped else "")
        ctk.CTkLabel(self._body, text=subtitle, font=t.font(12),
                     text_color=t.MUTED, anchor="w").pack(fill="x", pady=(2, 0))

        cards = ctk.CTkFrame(self._body, fg_color="transparent")
        cards.pack(fill="x", pady=(16, 0))
        cards.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="s")
        StatCard(cards, "Encontrados", str(found)).grid(
            row=0, column=0, sticky="ew", padx=(0, 4))
        StatCard(cards, "Novos", str(new), t.SUCCESS).grid(
            row=0, column=1, sticky="ew", padx=4)
        StatCard(cards, "Duplicados", str(duplicate), t.WARNING).grid(
            row=0, column=2, sticky="ew", padx=4)
        StatCard(cards, "Descartados", str(discarded_total), t.MUTED).grid(
            row=0, column=3, sticky="ew", padx=(4, 0))

        metrics = ctk.CTkFrame(self._body, fg_color="transparent")
        metrics.pack(fill="x", pady=(8, 0))
        metrics.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="s")
        StatCard(
            metrics, "Novos/busca",
            self._fmt_rate(stats.get("new_per_search")), t.PRIMARY,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        StatCard(
            metrics, "Úteis (com telefone)",
            str(int(stats.get("useful_new") or 0)), t.SUCCESS,
        ).grid(row=0, column=1, sticky="ew", padx=4)
        StatCard(
            metrics, "Buscas poupadas",
            str(int(stats.get("searches_saved") or 0)), t.MUTED,
        ).grid(row=0, column=2, sticky="ew", padx=4)
        StatCard(
            metrics, "Células vazias",
            str(int(stats.get("empty_cells") or 0)), t.MUTED,
        ).grid(row=0, column=3, sticky="ew", padx=(4, 0))

        cells = stats.get("cells") or {}
        radius = stats.get("radius_km") or params.get("radius_km") or 0
        whatsapp_mode = str(
            params.get("whatsapp_mode") or DEFAULT_WHATSAPP_MODE
        ).capitalize()
        resumed = int(cells.get("resumed") or 0)
        resumed_note = f"  •  {resumed} retomada(s)" if resumed else ""
        saved = int(stats.get("searches_saved") or 0)
        term_stops = int(cells.get("term_stops") or 0)
        details = (
            f"Nota ≥ {float(params.get('min_rating') or 0):.1f}  •  "
            f"≥ {int(params.get('min_reviews') or 0)} avaliações  •  "
            f"raio {float(radius):g} km  •  WhatsApp {whatsapp_mode}\n"
            f"{len(params.get('keywords', []))} palavra(s)-chave  •  "
            f"{len(params.get('types', []))} tipo(s)  •  "
            f"{len(queries)} busca(s)\n"
            f"Células: {int(cells.get('initial') or 0)} inicial(is)  •  "
            f"{int(cells.get('executed') or 0)} executada(s)  •  "
            f"{int(cells.get('subdivided') or 0)} subdivisão(ões){resumed_note}  •  "
            f"{saved} busca(s) poupada(s)  •  {term_stops} termo(s) encerrado(s)"
        )
        probe = stats.get("site_probe") or {}
        if probe:
            details += (
                f"\nSonda de sites: {int(probe.get('probed') or 0)} enriquecido(s)"
                f"  •  {int(probe.get('whatsapp') or 0)} WhatsApp"
                f"  •  {int(probe.get('instagram') or 0)} Instagram"
                f"  •  {int(probe.get('email') or 0)} e-mail"
            )
        ctk.CTkLabel(self._body, text=details, font=t.font(12), text_color=t.MUTED,
                     justify="left", anchor="w", wraplength=600).pack(
            fill="x", pady=(12, 0))

        ctk.CTkLabel(self._body, text=self._funnel_text(stats), font=t.font(11),
                     text_color=t.TEXT, justify="left", anchor="w",
                     wraplength=580).pack(fill="x", pady=(10, 0))

        if stopped:
            note = (
                f"Captação interrompida; {new} novo(s) e "
                f"{duplicate} duplicado(s) processados."
            )
        elif new:
            useful = int(stats.get("useful_new") or 0)
            note = (
                f"{new} novo(s) lead(s) salvo(s) para revisão"
                f" ({useful} com telefone)."
            )
        elif duplicate:
            note = f"{found} encontrado(s); todos já estavam na base."
        elif discarded_total:
            note = (
                f"{found} encontrado(s); {discarded_total} descartado(s) "
                "pelos filtros; nenhum salvo."
            )
        elif found:
            note = "Nenhum lead novo nesta captação."
        else:
            note = "Nenhum resultado retornado pelas buscas."
        note_color = t.PRIMARY if new else (t.WARNING if discarded_total or not found
                                            else t.MUTED)
        ctk.CTkLabel(self._body, text=note, font=t.font(12, "bold"),
                     text_color=note_color, anchor="w").pack(fill="x", pady=(8, 0))

        header = ctk.CTkFrame(self._body, fg_color="transparent")
        header.pack(fill="x", pady=(12, 4))
        ctk.CTkLabel(header, text="Buscas realizadas", font=t.font(12, "bold"),
                     text_color=t.TEXT, anchor="w").pack(side="left")
        self._copy_btn = ctk.CTkButton(
            header, text="Copiar buscas", command=self._copy_queries, width=116,
            height=26, corner_radius=8, fg_color=t.PRIMARY_LIGHT,
            hover_color=t.BORDER, text_color=t.PRIMARY, font=t.font(11, "bold"))
        self._copy_btn.pack(side="right")

        self._queries_box = ctk.CTkTextbox(
            self._body, height=110, fg_color=t.WHITE, text_color=t.TEXT,
            border_color=t.BORDER, border_width=1, font=t.font(11), wrap="word")
        self._queries_box.pack(fill="x")
        self._queries_box.insert("1.0", self._queries_text(queries))
        self._queries_box.configure(state="disabled")

        self._build_actions()

    def _copy_queries(self) -> None:
        text = self._queries_text(self._stats.get("queries") or [])
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            if hasattr(self, "_copy_btn") and self._copy_btn.winfo_exists():
                self._copy_btn.configure(text="Copiado!")
        except Exception:
            pass

    def _build_error(self) -> None:
        self._clear_body()
        ctk.CTkLabel(self._body, text="Falha na captação", font=t.font(20, "bold"),
                     text_color=t.WARNING, anchor="w").pack(fill="x")
        ctk.CTkLabel(self._body, text="Não foi possível concluir a captação.",
                     font=t.font(12), text_color=t.MUTED, anchor="w").pack(
            fill="x", pady=(2, 0))
        ctk.CTkLabel(self._body, text=self._error or "Erro desconhecido.",
                     font=t.font(12), text_color=t.TEXT, justify="left",
                     wraplength=520, anchor="w").pack(fill="x", pady=(18, 0))
        ctk.CTkLabel(self._body,
                     text="Os leads já capturados foram salvos localmente.",
                     font=t.font(12), text_color=t.MUTED, anchor="w").pack(
            fill="x", pady=(10, 0))
        self._build_actions()

    def _build_actions(self) -> None:
        buttons = ctk.CTkFrame(self._body, fg_color="transparent")
        buttons.pack(fill="x", pady=(20, 0))
        buttons.grid_columnconfigure((0, 1), weight=1)
        secondary_button(buttons, "Fechar", self._on_close).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        if self._on_view_leads:
            primary_button(buttons, "Ver leads", self._view_leads).grid(
                row=0, column=1, sticky="ew", padx=(6, 0))
        else:
            primary_button(buttons, "Continuar", self._on_close).grid(
                row=0, column=1, sticky="ew", padx=(6, 0))

    def _view_leads(self) -> None:
        callback = self._on_view_leads
        self._on_close()
        if callback:
            callback()

    def _view_leads_live(self) -> None:
        """Vai para a tela de Leads sem interromper a captação."""
        callback = self._on_view_leads
        self.withdraw()
        if callback:
            callback()

    def _on_request_close(self) -> None:
        """O X durante a execução apenas oculta a janela de progresso."""
        if self.is_capture_running():
            self.withdraw()
            return
        self._on_close()

    def _on_close(self) -> None:
        self._cancel_after()
        if not self._finished and self._runner.is_running():
            self._runner.stop()
        self.destroy()
        if self._on_close_cb:
            self._on_close_cb()
