"""Tela Negociação: kanban por funil, cópia rápida e histórico de contatos."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser

import customtkinter as ctk

from app import theme as t
from app.core.phone import whatsapp_digits
from app.data.crm_repo import CrmRepo
from app.services.crm_service import CrmService, default_crm_db_path
from app.storage import get_pref, set_pref
from app.widgets import PageHeader, primary_button, secondary_button
from app.widgets_negotiation import (
    ArchivedDialog,
    BulkBar,
    DetailDrawer,
    FunnelDialog,
    ImportDialog,
    LeadCard,
    ModelsDialog,
    StagesDialog,
    Toast,
)

PAGE_SIZE = 20


class NegotiationScreen(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.service = CrmService(
            CrmRepo(default_crm_db_path()), pref_getter=get_pref
        )
        self.funil_id: int | None = None
        self._funis: list[dict] = []
        self._render_stages: list[dict] = []
        self._stage_hashes: dict[int, list[str]] = {}
        self._cards_by_hash: dict[str, dict] = {}
        self._card_widgets: dict[str, LeadCard] = {}
        self._column_scrolls: dict[int, ctk.CTkScrollableFrame] = {}
        self._limits: dict[int, int] = {}
        self._selected: set[str] = set()
        self._focused_hash: str | None = None
        self._drawer: DetailDrawer | None = None
        self._card_menu: tk.Menu | None = None
        self._load_gen = 0
        self._search_after: str | None = None
        self._search_entry = None
        self._built = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        PageHeader(
            self,
            "Negociação",
            "Clique foca; Ctrl+clique seleciona vários; duplo clique abre os "
            "detalhes; Enter ou Copiar copia o telefone. Clique direito abre "
            "mais ações.",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 12))

        self._build_funnel_bar()
        self._build_filter_bar()
        self.bulk = BulkBar(self, self)
        self.bulk.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        self.bulk.grid_remove()

        self.board = ctk.CTkScrollableFrame(
            self, orientation="horizontal", fg_color="transparent", height=520
        )
        self.board.grid(row=4, column=0, sticky="nsew")

        self.loading = ctk.CTkLabel(
            self, text="Carregando…", font=t.font(12, "bold"),
            text_color=t.PRIMARY, fg_color=t.WHITE,
            corner_radius=10, border_width=1, border_color=t.BORDER,
            width=130, height=34,
        )
        self.loading.place_forget()

        self.toast = Toast(self)
        self._bind_keys()
        self._built = True

    # ------------------------------------------------------------- toolbar
    def _build_funnel_bar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            bar, text="Funil", font=t.font(12, "bold"), text_color=t.TEXT
        ).grid(row=0, column=0, padx=(0, 6))

        self.funil_menu = ctk.CTkOptionMenu(
            bar, values=["—"], width=200, height=34, corner_radius=9,
            fg_color=t.WHITE, button_color=t.PRIMARY, button_hover_color=t.PRIMARY_DARK,
            text_color=t.TEXT, font=t.font(12, "bold"),
            command=self._on_funnel_change,
        )
        self.funil_menu.grid(row=0, column=1, sticky="w")

        ctk.CTkFrame(bar, fg_color="transparent", width=10).grid(row=0, column=2)

        secondary_button(
            bar, "+ Novo funil", width=110, height=34,
            command=self._new_funnel,
        ).grid(row=0, column=3, padx=(0, 6))
        secondary_button(
            bar, "Etapas", width=80, height=34, command=self._manage_stages
        ).grid(row=0, column=4, padx=(0, 6))
        secondary_button(
            bar, "Modelos", width=90, height=34, command=self._manage_models
        ).grid(row=0, column=5, padx=(0, 6))
        secondary_button(
            bar, "Arquivados", width=100, height=34,
            command=self._open_archived,
        ).grid(row=0, column=6, padx=(0, 6))
        primary_button(
            bar, "Adicionar leads", width=140, height=34,
            command=self._open_import,
        ).grid(row=0, column=7, padx=(0, 12))

        self.auto_move_var = ctk.BooleanVar(
            value=bool(get_pref("auto_move_on_copy", False))
        )
        ctk.CTkSwitch(
            bar, text="Auto-mover ao copiar", variable=self.auto_move_var,
            font=t.font(11), text_color=t.MUTED, progress_color=t.PRIMARY,
            command=self._toggle_auto_move,
        ).grid(row=0, column=8, sticky="e")

    def _build_filter_bar(self) -> None:
        bar = ctk.CTkFrame(
            self, fg_color=t.WHITE, corner_radius=10,
            border_width=1, border_color=t.BORDER,
        )
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)

        self._search_entry = ctk.CTkEntry(
            bar, placeholder_text="Buscar por nome, telefone ou cidade…",
            height=34, corner_radius=8, border_color=t.BORDER,
            fg_color=t.SURFACE_ALT, text_color=t.TEXT, font=t.font(12),
        )
        self._search_entry.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        self._search_entry.bind("<KeyRelease>", self._schedule_search)

        self.city_filter = ctk.CTkOptionMenu(
            bar, values=["Cidade: todas"], width=160, height=34,
            corner_radius=8, fg_color=t.SURFACE_ALT, button_color=t.BORDER,
            button_hover_color=t.BORDER, text_color=t.TEXT, font=t.font(11),
            command=lambda _v: self._apply_filters(),
        )
        self.city_filter.grid(row=0, column=1, padx=4, pady=8)

        self.score_filter = ctk.CTkOptionMenu(
            bar, values=["Nota: todas", "Nota 3.0+", "Nota 4.0+", "Nota 4.5+", "Nota 4.8+"],
            width=120, height=34, corner_radius=8, fg_color=t.SURFACE_ALT,
            button_color=t.BORDER, button_hover_color=t.BORDER,
            text_color=t.TEXT, font=t.font(11),
            command=lambda _v: self._apply_filters(),
        )
        self.score_filter.grid(row=0, column=2, padx=4, pady=8)

        self.contact_filter = ctk.CTkOptionMenu(
            bar, values=["Sem contato: qualquer", "Sem contato 7+ dias",
                         "Sem contato 15+ dias", "Sem contato 30+ dias"],
            width=175, height=34, corner_radius=8, fg_color=t.SURFACE_ALT,
            button_color=t.BORDER, button_hover_color=t.BORDER,
            text_color=t.TEXT, font=t.font(11),
            command=lambda _v: self._apply_filters(),
        )
        self.contact_filter.grid(row=0, column=3, padx=4, pady=8)

        self.followup_btn = ctk.CTkButton(
            bar, text="Follow-ups de hoje", width=145, height=34,
            corner_radius=8, fg_color=t.SURFACE_ALT, hover_color=t.PRIMARY_LIGHT,
            text_color=t.TEXT, font=t.font(11, "bold"),
            command=self._toggle_followup,
        )
        self.followup_btn.grid(row=0, column=4, padx=(4, 8), pady=8)
        self._followup_today = False

    def _bind_keys(self) -> None:
        top = self.winfo_toplevel()
        top.bind("<Right>", self._on_key, add="+")
        top.bind("<Left>", self._on_key, add="+")
        top.bind("<Return>", self._on_key, add="+")
        top.bind("<KP_Enter>", self._on_key, add="+")
        top.bind("<Escape>", self._on_escape, add="+")

    # --------------------------------------------------------------- funis
    def on_show(self) -> None:
        if not self._built:
            return
        self.refresh_funnels()
        self.refresh_cities()

    def refresh_funnels(self) -> None:
        if not self.service.funis():
            self.service.ensure_funil()
        self._funis = self.service.funis()
        names = [funil["nome"] for funil in self._funis] or ["—"]
        self.funil_menu.configure(values=names)
        if self.funil_id not in [funil["id"] for funil in self._funis]:
            self.funil_id = self._funis[0]["id"] if self._funis else None
        current = next(
            (f for f in self._funis if f["id"] == self.funil_id), None)
        if current:
            self.funil_menu.set(current["nome"])
        self._limits = {}
        self.refresh_board()

    def refresh_cities(self) -> None:
        values = ["Cidade: todas"] + self.service.cidades()
        self.city_filter.configure(values=values)
        if self.city_filter.get() not in values:
            self.city_filter.set("Cidade: todas")

    def current_funil(self) -> dict | None:
        return next((f for f in self._funis if f["id"] == self.funil_id), None)

    def _on_funnel_change(self, nome: str) -> None:
        funil = next((f for f in self._funis if f["nome"] == nome), None)
        if funil is None or funil["id"] == self.funil_id:
            return
        self.funil_id = int(funil["id"])
        self._limits = {}
        self._clear_selection()
        self._close_drawer()
        self.refresh_board(preserve_scroll=False)

    def _new_funnel(self) -> None:
        FunnelDialog(self, self._create_funnel)

    def _create_funnel(self, nome: str) -> None:
        try:
            funil_id = self.service.create_funil(nome)
        except ValueError as exc:
            self.toast.show(str(exc))
            return
        self.funil_id = funil_id
        self.refresh_funnels()
        self.toast.show("Funil criado")

    def _manage_stages(self) -> None:
        if self.funil_id is None:
            return
        StagesDialog(self, self)

    def _manage_models(self) -> None:
        ModelsDialog(self, self)

    def _open_archived(self) -> None:
        if self.funil_id is not None:
            ArchivedDialog(self, self)

    def _open_import(self) -> None:
        if self.funil_id is not None:
            ImportDialog(self, self)

    def _toggle_auto_move(self) -> None:
        set_pref("auto_move_on_copy", bool(self.auto_move_var.get()))

    # ------------------------------------------------------------- filtros
    def _schedule_search(self, _event=None) -> None:
        if self._search_after:
            try:
                self.after_cancel(self._search_after)
            except Exception:
                pass
        self._search_after = self.after(260, self._apply_filters)

    def _toggle_followup(self) -> None:
        self._followup_today = not self._followup_today
        if self._followup_today:
            self.followup_btn.configure(
                fg_color=t.PRIMARY, text_color=t.WHITE, hover_color=t.PRIMARY_DARK)
        else:
            self.followup_btn.configure(
                fg_color=t.SURFACE_ALT, text_color=t.TEXT, hover_color=t.PRIMARY_LIGHT)
        self._apply_filters()

    def _filters(self) -> dict:
        cidade = self.city_filter.get()
        nota = self.score_filter.get()
        contato = self.contact_filter.get()
        busca = self._search_entry.get().strip() if self._search_entry else ""
        sem_contato = None
        if contato.startswith("Sem contato ") and contato != "Sem contato: qualquer":
            try:
                sem_contato = int(contato.split()[2].rstrip("+"))
            except (IndexError, ValueError):
                sem_contato = None
        min_nota = None
        if nota.startswith("Nota ") and nota != "Nota: todas":
            try:
                min_nota = float(nota.split()[1].rstrip("+"))
            except (IndexError, ValueError):
                min_nota = None
        return {
            "busca": busca or None,
            "cidade": None if cidade == "Cidade: todas" else cidade,
            "min_nota": min_nota,
            "followup_hoje": bool(self._followup_today),
            "sem_contato_dias": sem_contato,
        }

    def _apply_filters(self) -> None:
        self._search_after = None
        self._limits = {}
        self._clear_selection()
        self.refresh_board(preserve_scroll=False)

    # --------------------------------------------------------------- board
    def _fetch_board(self, funil_id: int, filters: dict, limits: dict) -> dict:
        """Busca etapas, contagens e cards em uma única captura do lock."""
        return self.service.board_page_limited(
            funil_id,
            limits=limits,
            default_limit=PAGE_SIZE,
            **filters,
        )

    def refresh_board(self, preserve_scroll: bool = True) -> None:
        if self.funil_id is None:
            self._load_gen += 1
            self._hide_loading()
            self._render_board([], {}, {})
            return
        funil_id = self.funil_id
        filters = self._filters()
        limits = dict(self._limits)
        self._load_gen += 1
        generation = self._load_gen
        self._show_loading()

        def done(payload: dict) -> None:
            if generation != self._load_gen:
                return
            stages = list(payload.get("etapas") or [])
            counts = {int(stage["id"]): int(stage.get("total") or 0)
                      for stage in stages}
            self._render_board(
                stages, counts, payload.get("cards") or {},
                preserve_scroll=preserve_scroll,
            )
            self._hide_loading()

        def failed(exc: Exception) -> None:
            if generation == self._load_gen:
                self._hide_loading()
                self.toast.show(f"Erro ao carregar: {exc}")

        self._run_async(
            lambda: self._fetch_board(funil_id, filters, limits), done, failed
        )

    def _show_loading(self) -> None:
        self.loading.place(relx=0.5, rely=0.5, anchor="center")
        self.loading.lift()

    def _hide_loading(self) -> None:
        self.loading.place_forget()

    def _run_async(self, fn, done, failed) -> None:
        result: queue.Queue = queue.Queue()

        def worker() -> None:
            try:
                result.put(("ok", fn()))
            except Exception as exc:  # pragma: no cover - proteção de UI
                result.put(("error", exc))

        threading.Thread(target=worker, daemon=True).start()

        def poll() -> None:
            try:
                status, payload = result.get_nowait()
            except queue.Empty:
                self.after(40, poll)
                return
            if status == "ok":
                done(payload)
            else:
                failed(payload)

        self.after(40, poll)

    def _render_board(
        self, stages, counts, cards, preserve_scroll: bool = True
    ) -> None:
        if preserve_scroll:
            scroll_x, scroll_y = self._snapshot_scroll()
        else:
            scroll_x, scroll_y = 0.0, {}
        for child in self.board.winfo_children():
            child.destroy()
        self._render_stages = list(stages)
        self._stage_hashes = {}
        self._cards_by_hash = {}
        self._card_widgets = {}
        self._column_scrolls = {}
        valid_hashes = {
            str(card.get("hash"))
            for stage_cards in cards.values()
            for card in stage_cards
        }
        self._selected &= valid_hashes
        if self._focused_hash not in valid_hashes:
            self._focused_hash = None

        active = [s for s in stages if s["tipo"] == "ativo"]
        active_index = {int(s["id"]): i for i, s in enumerate(active)}

        for stage in stages:
            self._stage_hashes[int(stage["id"])] = [
                str(card.get("hash")) for card in cards.get(int(stage["id"]), [])
            ]
            self._render_column(
                stage,
                counts.get(int(stage["id"]), 0),
                cards.get(int(stage["id"]), []),
                active_index,
                len(active),
            )

        for widget in self._card_widgets.values():
            widget.refresh_state()
        self._update_bulk_bar()
        if self._focused_hash is None:
            for stage in stages:
                hashes = self._stage_hashes.get(int(stage["id"])) or []
                if hashes:
                    self._focus_only(hashes[0])
                    break
        if scroll_x or scroll_y:
            # O layout precisa estar calculado para o `yview_moveto` valer;
            # fazemos isso de forma síncrona para não depender de um `after`
            # aninhado (que pode ser cancelado pelo fluxo de polling).
            try:
                self.update_idletasks()
            except Exception:
                pass
            self._restore_scroll(scroll_x, scroll_y)

    def _snapshot_scroll(self) -> tuple[float, dict[int, float]]:
        try:
            scroll_x = float(self.board._parent_canvas.xview()[0])
        except Exception:
            scroll_x = 0.0
        column_scroll: dict[int, float] = {}
        for stage_id, scroll in self._column_scrolls.items():
            try:
                column_scroll[stage_id] = float(scroll._parent_canvas.yview()[0])
            except Exception:
                pass
        return scroll_x, column_scroll

    def _restore_scroll(
        self, scroll_x: float, column_scroll: dict[int, float]
    ) -> None:
        # Garante que o layout e o `scrollregion` já foram recalculados antes
        # de reposicionar; sem isso o `yview_moveto` é ignorado no primeiro
        # frame após a reconstrução do board.
        try:
            self.update_idletasks()
        except Exception:
            pass
        try:
            self.board._parent_canvas.xview_moveto(scroll_x)
        except Exception:
            pass
        for stage_id, value in column_scroll.items():
            scroll = self._column_scrolls.get(stage_id)
            if scroll is None:
                continue
            try:
                scroll._parent_canvas.yview_moveto(value)
            except Exception:
                pass

    def _render_column(
        self, stage: dict, total: int, cards: list[dict],
        active_index: dict[int, int], active_total: int,
    ) -> None:
        saida = stage["tipo"] == "saida"
        column = ctk.CTkFrame(
            self.board, fg_color=t.SURFACE_ALT if saida else t.WHITE,
            corner_radius=12, width=252, height=500,
            border_width=1, border_color=t.BORDER,
        )
        column.pack(side="left", fill="y", padx=(0, 10), pady=2)
        column.pack_propagate(False)

        header = ctk.CTkFrame(column, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))
        cor = stage.get("cor") or t.PRIMARY
        ctk.CTkLabel(
            header, text="●", font=t.font(14, "bold"),
            text_color=cor if not saida else t.MUTED,
        ).pack(side="left")
        ctk.CTkLabel(
            header, text=" ".join(str(stage["nome"]).split()),
            font=t.font(12, "bold"),
            text_color=t.MUTED if saida else t.TEXT,
            anchor="w",
        ).pack(side="left", padx=(2, 0))
        ctk.CTkLabel(
            header, text=str(total), font=t.font(11, "bold"),
            text_color=t.WHITE if total else t.MUTED,
            fg_color=t.PRIMARY if total else t.BG,
            corner_radius=8, width=26, height=20,
        ).pack(side="right")

        if saida:
            ctk.CTkLabel(
                column, text="Saída", font=t.font(9, "bold"),
                text_color=t.MUTED, anchor="w",
            ).pack(fill="x", padx=12, pady=(0, 2))

        scroll = ctk.CTkScrollableFrame(
            column, fg_color="transparent", width=232, height=380
        )
        scroll.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        stage_id = int(stage["id"])
        self._column_scrolls[stage_id] = scroll

        if not cards:
            ctk.CTkLabel(
                scroll, text="Nenhum lead", font=t.font(11),
                text_color=t.MUTED,
            ).pack(anchor="w", padx=6, pady=10)

        index = active_index.get(stage_id)
        for card in cards:
            can_prev = index is not None and index > 0
            can_next = index is not None and index < active_total - 1
            widget = LeadCard(scroll, card, self, can_prev, can_next)
            widget.pack(fill="x", pady=(0, 7))
            card_hash = str(card.get("hash"))
            self._card_widgets[card_hash] = widget
            self._cards_by_hash[card_hash] = card

        if total > len(cards):
            restante = total - len(cards)
            ctk.CTkButton(
                column, text=f"Carregar mais ({restante})", height=28,
                corner_radius=8, fg_color=t.PRIMARY_LIGHT,
                hover_color=t.BORDER, text_color=t.PRIMARY,
                font=t.font(10, "bold"),
                command=lambda sid=stage_id: self._load_more(sid),
            ).pack(fill="x", padx=8, pady=(0, 8))

    def _load_more(self, stage_id: int) -> None:
        self._limits[int(stage_id)] = self._limits.get(int(stage_id), PAGE_SIZE) + PAGE_SIZE
        self.refresh_board()

    # ----------------------------------------------------------- seleção
    def _is_selected(self, card_hash: str) -> bool:
        return card_hash in self._selected

    def _is_focused(self, card_hash: str) -> bool:
        return card_hash == self._focused_hash

    def _toggle_select(self, card: dict) -> None:
        card_hash = str(card.get("hash"))
        if card_hash in self._selected:
            self._selected.discard(card_hash)
        else:
            self._selected.add(card_hash)
        widget = self._card_widgets.get(card_hash)
        if widget is not None:
            widget.refresh_state()
        self._update_bulk_bar()

    def _clear_selection(self) -> None:
        self._selected.clear()
        for widget in self._card_widgets.values():
            widget.refresh_state()
        self._update_bulk_bar()

    def _update_bulk_bar(self) -> None:
        count = len(self._selected)
        if count:
            self.bulk.refresh(count, self._render_stages)
            self.bulk.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        else:
            self.bulk.grid_remove()

    def _focus_only(self, card_hash: str | None) -> None:
        previous = self._focused_hash
        self._focused_hash = card_hash
        for key in (previous, card_hash):
            if not key:
                continue
            widget = self._card_widgets.get(key)
            if widget is not None:
                widget.refresh_state()

    def _set_focus(self, card_hash: str) -> None:
        self._focus_only(card_hash)

    # ------------------------------------------------------------- ações
    def _copy_card(self, card: dict) -> None:
        if self.funil_id is None:
            return
        result = self.service.copy_phone(str(card.get("hash")), self.funil_id)
        if not result["ok"]:
            self.toast.show(result["message"])
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(result["digits"])
        except Exception:
            self.toast.show("Não foi possível copiar para a área de transferência")
            return
        self.toast.show(f"Telefone copiado  •  {result['digits']}")
        if result.get("moved"):
            self._after_mutation(str(card.get("hash")))
            return
        lead_hash = str(card.get("hash"))
        refreshed = self.service.get_card(lead_hash, self.funil_id)
        if refreshed is not None:
            refreshed["hash"] = lead_hash
            self._cards_by_hash[lead_hash] = refreshed
            widget = self._card_widgets.get(lead_hash)
            if widget is not None:
                widget.update_card(refreshed)
            if self._drawer is not None and str(
                self._drawer.card.get("hash") or ""
            ) == lead_hash:
                self._drawer.refresh_card(refreshed)

    def _copy_text(self, text: str, message: str = "Copiado") -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except Exception:
            self.toast.show("Não foi possível copiar")
            return
        self.toast.show(message)

    def _open_whatsapp(self, card: dict) -> None:
        digits = whatsapp_digits(card.get("wpp_numero") or card.get("tel"))
        if not digits:
            self.toast.show("Sem telefone válido para abrir o WhatsApp")
            return
        try:
            webbrowser.open(f"https://wa.me/{digits}")
        except Exception:
            self.toast.show("Não foi possível abrir o WhatsApp")

    def _open_detail(self, card: dict) -> None:
        self._close_drawer()
        self._drawer = DetailDrawer(self, card, self)

    def _close_drawer(self) -> None:
        if self._drawer is not None:
            try:
                self._drawer.close()
            except Exception:
                try:
                    self._drawer.destroy()
                except Exception:
                    pass
            self._drawer = None

    def _show_card_menu(self, card: dict, x: int, y: int) -> None:
        """Menu de contexto com ações explícitas, inclusive mover para etapa."""
        if self.funil_id is None:
            return
        # Reaproveita o slot: evita acumular menus de contexto a cada clique.
        if self._card_menu is not None:
            try:
                self._card_menu.destroy()
            except Exception:
                pass
        menu = tk.Menu(self, tearoff=0)
        self._card_menu = menu
        menu.add_command(
            label="Copiar telefone", command=lambda: self._copy_card(card)
        )
        menu.add_command(
            label="Abrir detalhes", command=lambda: self._open_detail(card)
        )
        if card.get("tel") or card.get("wpp_numero"):
            menu.add_command(
                label="Abrir WhatsApp",
                command=lambda: self._open_whatsapp(card),
            )
        menu.add_separator()
        move_menu = tk.Menu(menu, tearoff=0)
        current = card.get("etapa_id")
        added = 0
        for stage in self._render_stages:
            if current is not None and int(stage["id"]) == int(current):
                continue
            label = str(stage["nome"])
            if stage.get("tipo") == "saida":
                label += "  (saída)"
            move_menu.add_command(
                label=label,
                command=lambda sid=int(stage["id"]): self._detail_move(card, sid),
            )
            added += 1
        if added:
            menu.add_cascade(label="Mover para…", menu=move_menu)
        else:
            move_menu.destroy()
        menu.add_separator()
        menu.add_command(
            label="Desfazer último contato",
            command=lambda: self._undo_last_contact(card),
        )
        try:
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    def _undo_last_contact(self, card: dict) -> None:
        if self.funil_id is None:
            return
        result = self.service.undo_copy(str(card.get("hash")), self.funil_id)
        if result is None:
            self.toast.show("Nenhum contato para desfazer")
            return
        self.toast.show("Último contato desfeito")
        self._after_mutation(str(card.get("hash")))

    def _restore_archived(self, card: dict) -> bool:
        if self.funil_id is None:
            return False
        count = self.service.restore(self.funil_id, [str(card.get("hash"))])
        if count:
            self.toast.show("Lead restaurado")
            self.refresh_board()
        return bool(count)

    def _move_card(self, card: dict, direction: int) -> None:
        if self.funil_id is None:
            return
        target = self.service.move_by_direction(
            str(card.get("hash")), self.funil_id, direction
        )
        if target is None:
            self.toast.show("Não há etapa nessa direção")
            return
        self.toast.show(f"Movido para {target['nome']}")
        self._after_mutation(str(card.get("hash")))

    def _after_mutation(self, card_hash: str | None = None) -> None:
        drawer_hash = (
            str(self._drawer.card.get("hash") or "")
            if self._drawer is not None else ""
        )
        if (
            self._drawer is not None
            and card_hash
            and self.funil_id is not None
            and drawer_hash == card_hash
        ):
            refreshed = self.service.get_card(card_hash, self.funil_id)
            if refreshed is not None:
                refreshed["hash"] = card_hash
                self._drawer.refresh_card(refreshed)
        self.refresh_board()

    def _bulk_move(self, etapa_nome: str) -> None:
        if self.funil_id is None or not self._selected:
            return
        etapa = next(
            (e for e in self.service.etapas(self.funil_id) if e["nome"] == etapa_nome),
            None,
        )
        if etapa is None:
            return
        moved = self.service.bulk_move(
            self.funil_id, list(self._selected), int(etapa["id"])
        )
        moved_count = int(moved.get("moved") or 0) if isinstance(moved, dict) else 0
        self.toast.show(f"{moved_count} lead(s) movidos para {etapa['nome']}")
        self._clear_selection()
        self.refresh_board()

    def _bulk_copy_phones(self) -> None:
        if self.funil_id is None or not self._selected:
            return
        numbers = []
        for card_hash in list(self._selected):
            result = self.service.copy_phone(card_hash, self.funil_id)
            if result["ok"] and result["digits"]:
                numbers.append(result["digits"])
        if not numbers:
            self.toast.show("Nenhum telefone válido na seleção")
            return
        self._copy_text("\n".join(numbers), f"{len(numbers)} telefone(s) copiados")
        self._clear_selection()
        # Mesmo sem auto-move, o contato registrado altera a data exibida no card.
        self.refresh_board()

    def _bulk_archive(self) -> None:
        if self.funil_id is None or not self._selected:
            return
        count = self.service.archive(self.funil_id, list(self._selected))
        self.toast.show(f"{count} lead(s) arquivados")
        self._clear_selection()
        self.refresh_board()

    # ------------------------------------------------------------ detalhe
    def _detail_move(self, card: dict, etapa_id: int) -> None:
        if self.funil_id is None:
            return
        try:
            moved = self.service.move_lead(
                str(card.get("hash")), self.funil_id, int(etapa_id)
            )
        except ValueError as exc:
            self.toast.show(str(exc))
            return
        if moved:
            self.toast.show("Etapa atualizada")
        self._after_mutation(str(card.get("hash")))

    def _detail_save_notes(self, card: dict, text: str) -> None:
        if self.funil_id is None:
            return
        self.service.repo.set_notas(str(card.get("hash")), self.funil_id, text)
        if self._drawer is not None:
            self._drawer.refresh_timeline()

    def _detail_save_followup(self, card: dict, value: str | None) -> None:
        if self.funil_id is None:
            return
        self.service.repo.set_followup(str(card.get("hash")), self.funil_id, value)
        self.toast.show("Follow-up atualizado")
        if self._followup_today:
            self.refresh_board()
            return
        lead_hash = str(card.get("hash"))
        refreshed = self.service.get_card(lead_hash, self.funil_id)
        if refreshed is not None:
            refreshed["hash"] = lead_hash
            self._cards_by_hash[lead_hash] = refreshed
            widget = self._card_widgets.get(lead_hash)
            if widget is not None:
                widget.update_card(refreshed)

    def _detail_set_package(self, card: dict, pacote: str | None) -> None:
        if self.funil_id is None:
            return
        self.service.repo.set_pacote(str(card.get("hash")), self.funil_id, pacote)
        self.toast.show("Pacote atualizado")

    # ------------------------------------------------------------ teclado
    def _on_key(self, event):
        if not self.winfo_ismapped():
            return None
        focus = self.focus_get()
        if focus is not None:
            try:
                if focus.winfo_class() in (
                    "Entry", "Text", "TEntry", "Button", "Menubutton",
                    "Spinbox", "Listbox", "TCombobox",
                ):
                    return None
                if isinstance(
                    focus,
                    (ctk.CTkEntry, ctk.CTkTextbox, ctk.CTkButton,
                     ctk.CTkOptionMenu),
                ):
                    return None
            except Exception:
                pass
        keysym = event.keysym
        shift = bool(event.state & 0x0001)
        if keysym in ("Right", "Left"):
            direction = 1 if keysym == "Right" else -1
            if shift and self._focused_hash:
                card = self._cards_by_hash.get(self._focused_hash)
                if card is not None:
                    self._move_card(card, direction)
            else:
                self._navigate(direction)
            return "break"
        if keysym in ("Return", "KP_Enter") and self._focused_hash:
            card = self._cards_by_hash.get(self._focused_hash)
            if card is not None:
                self._copy_card(card)
            return "break"
        return None

    def _on_escape(self, _event):
        if not self.winfo_ismapped():
            return None
        if self._drawer is not None:
            self._close_drawer()
            return "break"
        if self._selected:
            self._clear_selection()
            return "break"
        return None

    def _navigate(self, direction: int) -> None:
        columns = [
            stage for stage in self._render_stages
            if self._stage_hashes.get(int(stage["id"]))
        ]
        if not columns:
            return
        if not self._focused_hash:
            first = columns[0]
            self._focus_only(self._stage_hashes[int(first["id"])][0])
            return
        current_col = 0
        current_index = 0
        for col_index, stage in enumerate(columns):
            hashes = self._stage_hashes[int(stage["id"])]
            if self._focused_hash in hashes:
                current_col = col_index
                current_index = hashes.index(self._focused_hash)
                break
        hashes = self._stage_hashes[int(columns[current_col]["id"])]
        target_index = current_index + direction
        target_col = current_col
        if target_index < 0:
            target_col -= 1
            if target_col < 0:
                target_col = 0
                target_index = 0
            else:
                target_index = len(
                    self._stage_hashes[int(columns[target_col]["id"])]) - 1
        elif target_index >= len(hashes):
            target_col += 1
            if target_col >= len(columns):
                target_col = len(columns) - 1
                target_index = len(hashes) - 1
            else:
                target_index = 0
        target = self._stage_hashes[int(columns[target_col]["id"])][target_index]
        self._focus_only(target)
