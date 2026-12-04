"""Tela de leads: resumo, filtros, tabela e exportação com seleção de cidades."""
from __future__ import annotations

import os
import threading
import webbrowser
from tkinter import filedialog, messagebox

import customtkinter as ctk

from app import theme as t
from app.core.scoring import lead_score, score_badge
from app.services import gerar_planilha
from app.services.gerar_planilha import SEM_CIDADE_LABEL, summarize_cities
from app.services.leads_store import LeadStore, lead_hash, whatsapp_link
from app.widgets import (
    Card,
    PageHeader,
    StatCard,
    danger_button,
    primary_button,
    secondary_button,
)

PAGE_SIZE = 50

COLUMNS = [
    ("Estabelecimento", 4),
    ("Cidade", 2),
    ("Categoria", 2),
    ("Score", 1),
    ("Nota", 1),
    ("Aval.", 1),
    ("Telefone", 2),
    ("Ação", 2),
]

SCORE_FILTERS = [
    "Todos os scores",
    "🔥 Quentes (70+)",
    "⭐ Bons (50+)",
    "Com telefone",
]


def _truncate(text: str, limit: int) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def _open_folder(path) -> None:
    try:
        os.startfile(str(path))
    except Exception:
        pass


class ExportDialog(ctk.CTkToplevel):
    """Modal para selecionar cidades e filtros antes de gerar a planilha CSV."""

    def __init__(
        self,
        parent: LeadsScreen,
        all_leads: list[dict],
        preselected_city: str | None = None,
        search_term: str = "",
    ):
        super().__init__(parent)
        self.title("Exportar planilha")
        self.geometry("540x620")
        self.minsize(480, 540)
        self.configure(fg_color=t.BG)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        self._parent = parent
        self._all_leads = all_leads
        self._search_term = search_term.strip()
        self._city_vars: dict[str, ctk.BooleanVar] = {}
        self._exporting = False

        self._build_ui(preselected_city)
        self._update_summary()
        self._center_on_parent()

    def _center_on_parent(self) -> None:
        self.update_idletasks()
        top = self._parent.winfo_toplevel()
        x = top.winfo_x() + max(0, (top.winfo_width() - self.winfo_width()) // 2)
        y = top.winfo_y() + max(0, (top.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{x}+{y}")

    def _build_ui(self, preselected_city: str | None) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=22, pady=20)
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(1, weight=1)

        # Cabeçalho
        header = ctk.CTkFrame(container, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        ctk.CTkLabel(
            header,
            text="Exportar planilha (CSV)",
            font=t.font(20, "bold"),
            text_color=t.TEXT,
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            header,
            text="Escolha as cidades e filtros desejados. A coluna Cidade será incluída no arquivo.",
            font=t.font(12),
            text_color=t.MUTED,
            anchor="w",
            wraplength=480,
            justify="left",
        ).pack(fill="x", pady=(2, 0))

        # Card de seleção de cidades
        city_card = Card(container)
        city_card.grid(row=1, column=0, sticky="nsew", pady=(0, 12))

        city_head = ctk.CTkFrame(city_card, fg_color="transparent")
        city_head.pack(fill="x", padx=16, pady=(14, 8))
        ctk.CTkLabel(
            city_head,
            text="Cidades para exportar",
            font=t.font(13, "bold"),
            text_color=t.TEXT,
        ).pack(side="left")

        ctk.CTkButton(
            city_head,
            text="Limpar",
            width=64,
            height=26,
            corner_radius=8,
            font=t.font(11, "bold"),
            fg_color=t.WHITE,
            border_width=1,
            border_color=t.BORDER,
            text_color=t.MUTED,
            hover_color=t.BG,
            cursor="hand2",
            command=self._clear_cities,
        ).pack(side="right")
        ctk.CTkButton(
            city_head,
            text="Todas",
            width=64,
            height=26,
            corner_radius=8,
            font=t.font(11, "bold"),
            fg_color=t.PRIMARY_LIGHT,
            text_color=t.PRIMARY,
            hover_color="#D3E2FF",
            cursor="hand2",
            command=self._select_all_cities,
        ).pack(side="right", padx=(0, 6))

        city_list = ctk.CTkScrollableFrame(
            city_card, fg_color=t.BG, corner_radius=10, height=190
        )
        city_list.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        cities_summary = summarize_cities(self._all_leads)
        for city_label, count in cities_summary:
            if preselected_city is None:
                checked = True
            elif preselected_city == "__EMPTY__":
                checked = city_label == SEM_CIDADE_LABEL
            else:
                checked = city_label.casefold() == preselected_city.casefold()

            var = ctk.BooleanVar(value=checked)
            self._city_vars[city_label] = var

            row = ctk.CTkFrame(city_list, fg_color=t.WHITE, corner_radius=8)
            row.pack(fill="x", pady=3, padx=2)
            ctk.CTkCheckBox(
                row,
                text=city_label,
                variable=var,
                font=t.font(12, "bold"),
                text_color=t.TEXT,
                fg_color=t.PRIMARY,
                hover_color=t.PRIMARY_DARK,
                border_color=t.BORDER,
                command=self._update_summary,
            ).pack(side="left", padx=10, pady=7)
            ctk.CTkLabel(
                row,
                text=f"{count} lead{'s' if count != 1 else ''}",
                font=t.font(11, "bold"),
                text_color=t.PRIMARY,
                fg_color=t.PRIMARY_LIGHT,
                corner_radius=6,
                padx=8,
                pady=2,
            ).pack(side="right", padx=10, pady=7)

        # Opções adicionais
        opts_card = Card(container)
        opts_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        opts_inner = ctk.CTkFrame(opts_card, fg_color="transparent")
        opts_inner.pack(fill="x", padx=16, pady=12)

        self._only_phone_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            opts_inner,
            text="Somente leads com telefone / WhatsApp",
            variable=self._only_phone_var,
            font=t.font(12),
            text_color=t.TEXT,
            fg_color=t.PRIMARY,
            hover_color=t.PRIMARY_DARK,
            border_color=t.BORDER,
            command=self._update_summary,
        ).pack(anchor="w", pady=(0, 8))

        self._apply_search_var = ctk.BooleanVar(value=bool(self._search_term))
        if self._search_term:
            ctk.CTkCheckBox(
                opts_inner,
                text=f"Aplicar busca atual (\"{_truncate(self._search_term, 28)}\")",
                variable=self._apply_search_var,
                font=t.font(12),
                text_color=t.TEXT,
                fg_color=t.PRIMARY,
                hover_color=t.PRIMARY_DARK,
                border_color=t.BORDER,
                command=self._update_summary,
            ).pack(anchor="w", pady=(0, 8))

        score_row = ctk.CTkFrame(opts_inner, fg_color="transparent")
        score_row.pack(fill="x")
        ctk.CTkLabel(
            score_row,
            text="Score mínimo:",
            font=t.font(12, "bold"),
            text_color=t.TEXT,
        ).pack(side="left")
        self._min_score_menu = ctk.CTkSegmentedButton(
            score_row,
            values=["Todos", "50+ (⭐)", "70+ (🔥)"],
            command=lambda _v: self._update_summary(),
        )
        self._min_score_menu.pack(side="right")
        self._min_score_menu.set("Todos")

        # Banner de resumo
        self._summary_box = ctk.CTkFrame(
            container, fg_color=t.PRIMARY_LIGHT, corner_radius=10
        )
        self._summary_box.grid(row=3, column=0, sticky="ew", pady=(0, 14))
        self._summary_label = ctk.CTkLabel(
            self._summary_box,
            text="",
            font=t.font(12, "bold"),
            text_color=t.PRIMARY,
            anchor="w",
        )
        self._summary_label.pack(fill="x", padx=14, pady=10)

        # Botões de ação
        actions = ctk.CTkFrame(container, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="ew")
        actions.grid_columnconfigure(1, weight=1)

        secondary_button(
            actions, "Cancelar", self.destroy, width=100
        ).grid(row=0, column=0, padx=(0, 8))
        self._save_as_btn = secondary_button(
            actions, "Salvar como…", lambda: self._run_export(ask_path=True), width=130
        )
        self._save_as_btn.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self._export_btn = primary_button(
            actions, "Exportar agora", lambda: self._run_export(ask_path=False), width=160
        )
        self._export_btn.grid(row=0, column=2, sticky="ew")

    def _select_all_cities(self) -> None:
        for var in self._city_vars.values():
            var.set(True)
        self._update_summary()

    def _clear_cities(self) -> None:
        for var in self._city_vars.values():
            var.set(False)
        self._update_summary()

    def _selected_cities(self) -> list[str]:
        return [city for city, var in self._city_vars.items() if var.get()]

    def _filtered_leads(self) -> list[dict]:
        selected = self._selected_cities()
        if not selected:
            return []
        leads = gerar_planilha.filter_leads_by_cities(self._all_leads, selected)
        if self._only_phone_var.get():
            leads = [
                lead for lead in leads if (lead.get("wpp_numero") or lead.get("tel"))
            ]
        score_choice = self._min_score_menu.get()
        min_score = 70.0 if "70+" in score_choice else (50.0 if "50+" in score_choice else 0.0)
        if min_score > 0:
            leads = [
                lead
                for lead in leads
                if float(lead.get("score") or lead_score(lead)) >= min_score
            ]
        if self._search_term and self._apply_search_var.get():
            term = self._search_term.casefold()
            leads = [
                lead
                for lead in leads
                if term in str(lead.get("nome") or "").casefold()
                or term in str(lead.get("cidade") or "").casefold()
                or term in str(lead.get("categoria") or "").casefold()
            ]
        return leads

    def _update_summary(self) -> None:
        count = len(self._filtered_leads())
        cities_count = len(self._selected_cities())
        if count == 0:
            self._summary_box.configure(fg_color=t.WARNING_LIGHT)
            self._summary_label.configure(
                text="Nenhum lead corresponde aos filtros selecionados.",
                text_color=t.WARNING,
            )
            self._export_btn.configure(state="disabled")
            self._save_as_btn.configure(state="disabled")
        else:
            self._summary_box.configure(fg_color=t.PRIMARY_LIGHT)
            self._summary_label.configure(
                text=(
                    f"{count} lead{'s' if count != 1 else ''} selecionado"
                    f"{'s' if count != 1 else ''} em {cities_count} "
                    f"cidade{'s' if cities_count != 1 else ''}."
                ),
                text_color=t.PRIMARY,
            )
            self._export_btn.configure(state="normal")
            self._save_as_btn.configure(state="normal")

    def _run_export(self, ask_path: bool) -> None:
        if self._exporting:
            return
        leads_to_export = self._filtered_leads()
        if not leads_to_export:
            messagebox.showinfo("Exportar", "Nenhum lead selecionado para exportar.", parent=self)
            return

        selected_cities = self._selected_cities()
        output_path = None
        if ask_path:
            default_name = "oportunidades_leads.csv"
            if len(selected_cities) == 1 and selected_cities[0] != SEM_CIDADE_LABEL:
                default_name = f"oportunidades_{gerar_planilha._slugify(selected_cities[0])}.csv"
            chosen = filedialog.asksaveasfilename(
                parent=self,
                title="Salvar planilha CSV",
                defaultextension=".csv",
                initialfile=default_name,
                filetypes=[("Planilha CSV", "*.csv"), ("Todos os arquivos", "*.*")],
            )
            if not chosen:
                return
            output_path = chosen

        self._exporting = True
        self._export_btn.configure(text="Exportando…", state="disabled")
        self._save_as_btn.configure(state="disabled")

        resultado: dict = {}

        def trabalho():
            try:
                caminho = gerar_planilha.gerar(
                    leads_to_export,
                    cidades=selected_cities,
                    output_path=output_path,
                )
                resultado["sucesso"] = True
                resultado["caminho"] = caminho
            except Exception as exc:
                resultado["sucesso"] = False
                resultado["erro"] = str(exc)

        thread = threading.Thread(target=trabalho, daemon=True)
        thread.start()

        def verificar():
            if thread.is_alive():
                self.after(120, verificar)
                return
            self._exporting = False
            if resultado.get("sucesso"):
                caminho = resultado["caminho"]
                abrir = messagebox.askyesno(
                    "Planilha exportada",
                    f"Planilha gerada com sucesso ({len(leads_to_export)} leads)!\n\n"
                    f"Salva em:\n{caminho}\n\n"
                    "Deseja abrir a pasta do arquivo?",
                    parent=self,
                )
                if abrir:
                    _open_folder(caminho.parent)
                self.destroy()
            else:
                self._export_btn.configure(text="Exportar agora", state="normal")
                self._save_as_btn.configure(state="normal")
                messagebox.showerror(
                    "Erro",
                    f"Erro ao gerar a planilha:\n{resultado.get('erro')}",
                    parent=self,
                )

        verificar()


class LeadsScreen(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self._store = LeadStore()
        self._leads: list[dict] = []
        self._city_map: dict[str, str] = {"Todas as cidades": "__ALL__"}
        self._page = 0
        self._search_after_id: str | None = None
        self._last_signature: tuple | None = None

        PageHeader(
            self,
            "Leads",
            "Estabelecimentos captados, filtrados por cidade e prontos para exportação.",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 18))

        self._build_stats()
        self._build_bar()
        self._build_table()
        self._capture_poll_id = self.after(2000, self._poll_capture)

    def on_show(self) -> None:
        self._load()

    def _poll_capture(self) -> None:
        """Enquanto a captação roda, mantém a tabela atualizada sozinha."""
        self._capture_poll_id = None
        try:
            top = self.winfo_toplevel()
            if getattr(top, "capture_active", False) and self.winfo_ismapped():
                self._load()
        except Exception:
            pass
        try:
            self._capture_poll_id = self.after(2000, self._poll_capture)
        except Exception:
            self._capture_poll_id = None

    def _load(self, force: bool = False) -> None:
        self._store.reload()
        leads = self._store.leads()
        sig = (
            len(leads),
            max((str(l.get("last_seen") or "") for l in leads), default=""),
        )
        if not force and sig == self._last_signature:
            return
        self._last_signature = sig
        self._leads = leads
        for lead in self._leads:
            if not lead.get("hash"):
                lead["hash"] = lead_hash(lead)
            if lead.get("score") is None:
                lead["score"] = lead_score(lead)
        self._leads.sort(
            key=lambda item: float(item.get("score") or 0.0), reverse=True
        )
        self._page = 0
        self._sync_city_filter()
        self._refresh()

    def _build_stats(self) -> None:
        stats = ctk.CTkFrame(self, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew")
        stats.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="s")
        self.stat_total = StatCard(stats, "Total na base", "0", t.PRIMARY, "leads salvos")
        self.stat_visible = StatCard(stats, "Exibidos", "0", t.TEXT, "no filtro atual")
        self.stat_phone = StatCard(stats, "Com telefone", "0", t.SUCCESS, "prontos p/ contato")
        self.stat_cities = StatCard(stats, "Cidades", "0", t.PRIMARY, "regiões captadas")
        self.stat_total.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.stat_visible.grid(row=0, column=1, sticky="ew", padx=6)
        self.stat_phone.grid(row=0, column=2, sticky="ew", padx=6)
        self.stat_cities.grid(row=0, column=3, sticky="ew", padx=(6, 0))

    def _build_bar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=14)
        bar.grid_columnconfigure(0, weight=1)

        self.search_entry = ctk.CTkEntry(
            bar,
            placeholder_text="🔍  Buscar por nome, cidade ou categoria…",
            height=40,
            corner_radius=10,
            border_color=t.BORDER,
            fg_color=t.WHITE,
            text_color=t.TEXT,
            font=t.font(13),
        )
        self.search_entry.grid(row=0, column=0, sticky="ew")
        self.search_entry.bind("<KeyRelease>", self._on_search_key)

        self.city_filter = ctk.CTkOptionMenu(
            bar,
            values=["Todas as cidades"],
            height=40,
            width=200,
            corner_radius=10,
            fg_color=t.WHITE,
            text_color=t.TEXT,
            button_color=t.PRIMARY,
            button_hover_color=t.PRIMARY_DARK,
            dropdown_fg_color=t.WHITE,
            dropdown_text_color=t.TEXT,
            font=t.font(13),
            command=self._on_filter,
        )
        self.city_filter.grid(row=0, column=1, padx=(10, 0))

        self.score_filter = ctk.CTkOptionMenu(
            bar,
            values=SCORE_FILTERS,
            height=40,
            width=165,
            corner_radius=10,
            fg_color=t.WHITE,
            text_color=t.TEXT,
            button_color=t.PRIMARY,
            button_hover_color=t.PRIMARY_DARK,
            dropdown_fg_color=t.WHITE,
            dropdown_text_color=t.TEXT,
            font=t.font(13),
            command=self._on_filter,
        )
        self.score_filter.grid(row=0, column=2, padx=10)

        primary_button(
            bar, "📊  Exportar planilha", self._open_export_dialog, width=170
        ).grid(row=0, column=3, padx=(0, 8))
        secondary_button(
            bar, "📂  Pasta", self._open_output_folder, width=105
        ).grid(row=0, column=4, padx=(0, 8))
        danger_button(
            bar, "Zerar base", self._reset_all, width=104
        ).grid(row=0, column=5)

    def _build_table(self) -> None:
        card = Card(self)
        card.grid(row=3, column=0, sticky="nsew")
        header = ctk.CTkFrame(card, fg_color=t.PRIMARY_LIGHT, corner_radius=10)
        header.pack(fill="x", padx=14, pady=(14, 6))
        for i, (name, w) in enumerate(COLUMNS):
            header.grid_columnconfigure(i, weight=w, uniform="col")
            ctk.CTkLabel(
                header,
                text=name,
                font=t.font(12, "bold"),
                text_color=t.PRIMARY,
                anchor="w",
            ).grid(row=0, column=i, sticky="ew", padx=10, pady=9)

        self._table_body = ctk.CTkScrollableFrame(card, fg_color="transparent")
        self._table_body.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        pager = ctk.CTkFrame(card, fg_color="transparent")
        pager.pack(fill="x", padx=14, pady=(0, 12))
        self._page_info = ctk.CTkLabel(
            pager, text="", font=t.font(12), text_color=t.MUTED, anchor="w"
        )
        self._page_info.pack(side="left")

        pager_btns = ctk.CTkFrame(pager, fg_color="transparent")
        pager_btns.pack(side="right")
        self._prev_btn = ctk.CTkButton(
            pager_btns,
            text="◀ Anterior",
            width=96,
            height=30,
            corner_radius=8,
            font=t.font(12, "bold"),
            fg_color=t.WHITE,
            hover_color=t.PRIMARY_LIGHT,
            text_color=t.PRIMARY,
            border_width=1,
            border_color=t.BORDER,
            cursor="hand2",
            command=self._prev_page,
        )
        self._prev_btn.pack(side="left", padx=(0, 6))
        self._page_num = ctk.CTkLabel(
            pager_btns,
            text="Página 1 de 1",
            font=t.font(12, "bold"),
            text_color=t.TEXT,
            width=100,
        )
        self._page_num.pack(side="left", padx=4)
        self._next_btn = ctk.CTkButton(
            pager_btns,
            text="Próxima ▶",
            width=96,
            height=30,
            corner_radius=8,
            font=t.font(12, "bold"),
            fg_color=t.WHITE,
            hover_color=t.PRIMARY_LIGHT,
            text_color=t.PRIMARY,
            border_width=1,
            border_color=t.BORDER,
            cursor="hand2",
            command=self._next_page,
        )
        self._next_btn.pack(side="left", padx=(6, 0))

    def _sync_city_filter(self) -> None:
        prev_key = self._city_map.get(self.city_filter.get(), "__ALL__")
        summary = summarize_cities(self._leads)
        new_map: dict[str, str] = {"Todas as cidades": "__ALL__"}
        values = ["Todas as cidades"]
        selected_label = "Todas as cidades"

        for city_label, count in summary:
            display = f"{city_label} ({count})"
            key = "__EMPTY__" if city_label == SEM_CIDADE_LABEL else city_label
            new_map[display] = key
            values.append(display)
            if key.casefold() == prev_key.casefold():
                selected_label = display

        self._city_map = new_map
        self.city_filter.configure(values=values)
        self.city_filter.set(selected_label)

    def _selected_city_key(self) -> str:
        return self._city_map.get(self.city_filter.get(), "__ALL__")

    def _visible_leads(self) -> list[dict]:
        term = self.search_entry.get().strip().casefold()
        city_key = self._selected_city_key()
        score_mode = self.score_filter.get()

        result = []
        for lead in self._leads:
            cidade = str(lead.get("cidade") or "").strip()
            if city_key == "__EMPTY__":
                if cidade:
                    continue
            elif city_key != "__ALL__":
                if cidade.casefold() != city_key.casefold():
                    continue

            score = float(lead.get("score") if lead.get("score") is not None else lead_score(lead))
            phone = lead.get("wpp_numero") or lead.get("tel") or ""
            if "70+" in score_mode and score < 70.0:
                continue
            if "50+" in score_mode and score < 50.0:
                continue
            if score_mode == "Com telefone" and not phone:
                continue

            if term:
                nome = str(lead.get("nome") or "").casefold()
                categoria = str(lead.get("categoria") or "").casefold()
                if (
                    term not in nome
                    and term not in cidade.casefold()
                    and term not in categoria
                ):
                    continue
            result.append(lead)
        return result

    def _on_search_key(self, _event=None) -> None:
        if self._search_after_id is not None:
            try:
                self.after_cancel(self._search_after_id)
            except Exception:
                pass
        self._search_after_id = self.after(220, self._apply_search)

    def _apply_search(self) -> None:
        self._search_after_id = None
        self._page = 0
        self._refresh()

    def _on_filter(self, _value: str) -> None:
        self._page = 0
        self._refresh()

    def _clear_filters(self) -> None:
        self.search_entry.delete(0, "end")
        self.city_filter.set("Todas as cidades")
        self.score_filter.set("Todos os scores")
        self._page = 0
        self._refresh()

    def _prev_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self._refresh()

    def _next_page(self) -> None:
        self._page += 1
        self._refresh()

    def _scroll_top(self) -> None:
        try:
            self._table_body._parent_canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _open_output_folder(self) -> None:
        gerar_planilha.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        _open_folder(gerar_planilha.OUTPUT_DIR)

    def _refresh(self) -> None:
        visible = self._visible_leads()
        cities = {
            str(lead.get("cidade") or "").strip().casefold()
            for lead in self._leads
            if str(lead.get("cidade") or "").strip()
        }
        with_phone = sum(
            1 for lead in visible if (lead.get("wpp_numero") or lead.get("tel"))
        )
        self.stat_total.set(str(len(self._leads)))
        self.stat_visible.set(str(len(visible)))
        self.stat_phone.set(str(with_phone))
        self.stat_cities.set(str(len(cities)))
        self._render_rows(visible)

    def _render_rows(self, visible: list[dict]) -> None:
        for child in self._table_body.winfo_children():
            child.destroy()
        self._scroll_top()

        total = len(visible)
        total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        if self._page >= total_pages:
            self._page = total_pages - 1

        if not visible:
            self._page_info.configure(text="0 resultados")
            self._page_num.configure(text="Página 1 de 1")
            self._prev_btn.configure(state="disabled")
            self._next_btn.configure(state="disabled")

            empty = ctk.CTkFrame(self._table_body, fg_color=t.SURFACE_ALT, corner_radius=12)
            empty.pack(fill="x", padx=8, pady=24)
            msg = (
                "Nenhum lead captado ainda. Inicie uma nova captação na aba ao lado."
                if not self._leads
                else "Nenhum lead corresponde aos filtros aplicados."
            )
            ctk.CTkLabel(
                empty,
                text=msg,
                font=t.font(13),
                text_color=t.MUTED,
            ).pack(pady=(20, 10))
            if self._leads:
                secondary_button(
                    empty, "Limpar filtros", self._clear_filters, width=140
                ).pack(pady=(0, 18))
            return

        start = self._page * PAGE_SIZE
        end = min(start + PAGE_SIZE, total)
        page_items = visible[start:end]

        self._page_info.configure(
            text=f"Mostrando {start + 1}–{end} de {total} lead{'s' if total != 1 else ''}"
        )
        self._page_num.configure(text=f"Página {self._page + 1} de {total_pages}")
        self._prev_btn.configure(state="normal" if self._page > 0 else "disabled")
        self._next_btn.configure(state="normal" if self._page + 1 < total_pages else "disabled")

        for idx, lead in enumerate(page_items):
            self._row(self._table_body, lead, alt=(idx % 2 == 1))

    def _row(self, parent, lead: dict, alt: bool = False) -> None:
        bg = t.SURFACE_ALT if alt else t.WHITE
        row = ctk.CTkFrame(parent, fg_color=bg, corner_radius=8)
        row.pack(fill="x", pady=1, padx=2)
        for i, (_, w) in enumerate(COLUMNS):
            row.grid_columnconfigure(i, weight=w, uniform="col")

        nota = float(lead.get("nota") or 0)
        aval = int(lead.get("aval") or 0)
        score = float(
            lead.get("score")
            if lead.get("score") is not None
            else lead_score(lead)
        )
        values = [
            _truncate(lead.get("nome") or "—", 32),
            _truncate(lead.get("cidade") or "—", 20),
            _truncate(lead.get("categoria") or "—", 20),
            f"{score_badge(score)} {score:.0f}",
            f"★ {nota:.1f}" if nota else "—",
            str(aval) if aval else "—",
            lead.get("wpp_numero") or lead.get("tel") or "—",
        ]
        for i, value in enumerate(values):
            ctk.CTkLabel(
                row,
                text=value,
                font=t.font(12, "bold" if i in (0, 3) else "normal"),
                text_color=t.TEXT_SECONDARY if i == 2 else t.TEXT,
                anchor="w",
            ).grid(row=0, column=i, sticky="ew", padx=10, pady=9)

        phone = lead.get("wpp_numero") or lead.get("tel")
        button = ctk.CTkButton(
            row,
            text="WhatsApp",
            height=28,
            corner_radius=8,
            font=t.font(12, "bold"),
            fg_color=t.SUCCESS,
            hover_color="#128A3C",
            text_color=t.WHITE,
            cursor="hand2" if phone else "arrow",
            command=lambda l=lead: self._on_whatsapp(l),
        )
        button.grid(row=0, column=7, sticky="w", padx=10, pady=6)
        if not phone:
            button.configure(state="disabled", fg_color=t.BORDER, text_color=t.MUTED)

    def _open_export_dialog(self) -> None:
        if not self._leads:
            messagebox.showinfo("Exportar", "Nenhum lead na base para exportar.")
            return
        city_key = self._selected_city_key()
        preselected = None if city_key == "__ALL__" else city_key
        ExportDialog(
            self,
            self._leads,
            preselected_city=preselected,
            search_term=self.search_entry.get(),
        )

    def _reset_all(self) -> None:
        confirmed = messagebox.askyesno(
            "Zerar base de leads",
            "Isso vai apagar todos os leads salvos, o cache de lugares e o "
            "histórico de captações.\n\nDeseja continuar?",
            icon="warning",
        )
        if not confirmed:
            return
        self._store.reset_all()
        self._load(force=True)

    def _on_whatsapp(self, lead: dict) -> None:
        phone = lead.get("wpp_numero") or lead.get("tel")
        if not phone:
            return
        nome = lead.get("nome") or "equipe"
        message = f"Olá! Tudo bem? Falo sobre a {nome}. Podemos conversar?"
        webbrowser.open(whatsapp_link(phone, message))
