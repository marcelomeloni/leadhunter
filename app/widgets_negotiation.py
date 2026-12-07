"""Widgets da tela Negociação: card do kanban, painel lateral e modais."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import customtkinter as ctk

from app import theme as t
from app.core.packages import PACKAGES
from app.core.phone import whatsapp_digits
from app.widgets import primary_button, secondary_button


# ----------------------------------------------------------------- helpers
def _money(value) -> str:
    return str(value or "").strip()


def _date_br(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return date.fromisoformat(text[:10]).strftime("%d/%m")
    except ValueError:
        return text[:10]


def _datetime_br(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return text[:16].replace("T", " ")


def _truncate(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _followup_due(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        return date.fromisoformat(text[:10]) <= date.today()
    except ValueError:
        return False


def _followup_label(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        due = date.fromisoformat(text[:10])
    except ValueError:
        return text
    delta = (due - date.today()).days
    if delta < 0:
        return f"Follow-up atrasado ({_date_br(text)})"
    if delta == 0:
        return "Follow-up hoje"
    if delta == 1:
        return "Follow-up amanhã"
    return f"Follow-up {_date_br(text)}"


def _bind_tree(widget, sequence: str, callback) -> None:
    """Liga o evento ao widget e a todos os filhos sem sobrescrever bindings.

    ``add="+"`` preserva os bindings internos do CustomTkinter (clique, hover
    etc.). Sem isso, os botões ◀/▶/Detalhes do card deixavam de responder.
    """
    widget.bind(sequence, callback, add="+")
    for child in widget.winfo_children():
        _bind_tree(child, sequence, callback)


def _inside(widget, ancestor) -> bool:
    """True quando ``widget`` é o próprio ancestral ou está dentro dele."""
    while widget is not None:
        if widget is ancestor:
            return True
        widget = getattr(widget, "master", None)
    return False


# -------------------------------------------------------------------- card
class LeadCard(ctk.CTkFrame):
    """Card compacto. Clique foca; Ctrl+clique seleciona; duplo abre detalhes."""

    def __init__(self, parent, card: dict, screen, can_prev: bool, can_next: bool):
        super().__init__(
            parent,
            fg_color=t.WHITE,
            corner_radius=12,
            border_width=1,
            border_color=t.BORDER,
        )
        self.card = dict(card)
        self.screen = screen
        self._can_prev = bool(can_prev)
        self._can_next = bool(can_next)

        self.grid_columnconfigure(0, weight=1)
        self._build()
        self.bind("<Button-1>", self._on_click, add="+")
        self.bind("<Double-Button-1>", self._on_double, add="+")
        self.bind("<Button-3>", self._on_right_click, add="+")
        self._bind_children()
        self._restore_border()

    def _bind_children(self) -> None:
        for child in self.winfo_children():
            _bind_tree(child, "<Button-1>", self._on_click)
            _bind_tree(child, "<Double-Button-1>", self._on_double)
            _bind_tree(child, "<Button-3>", self._on_right_click)
            _bind_tree(
                child, "<Enter>",
                lambda _e: self.configure(border_color=t.PRIMARY),
            )
            _bind_tree(child, "<Leave>", lambda _e: self._restore_border())

    # ------------------------------------------------------------- visual
    def _build(self) -> None:
        card = self.card
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=11, pady=(9, 0))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text=_truncate(card.get("nome") or "Sem nome", 30),
            font=t.font(13, "bold"),
            text_color=t.TEXT,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        grupo = int(card.get("grupo_total") or 0)
        if grupo > 1:
            ctk.CTkLabel(
                header,
                text=f"{grupo} unidades",
                font=t.font(9, "bold"),
                text_color=t.PRIMARY,
                fg_color=t.PRIMARY_LIGHT,
                corner_radius=7,
                height=18,
            ).grid(row=0, column=1, padx=(6, 0))

        cidade = _truncate(card.get("cidade") or "Sem cidade", 26)
        nota = card.get("nota")
        detalhe = cidade
        if nota:
            detalhe += f"  •  ⭐ {float(nota):.1f}"
        ctk.CTkLabel(
            self,
            text=detalhe,
            font=t.font(11),
            text_color=t.MUTED,
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", padx=11, pady=(3, 0))

        telefone = card.get("tel") or card.get("wpp_numero") or "Sem telefone"
        ctk.CTkLabel(
            self,
            text=telefone,
            font=t.font(12, "bold"),
            text_color=t.TEXT if card.get("tel") else t.MUTED,
            anchor="w",
        ).grid(row=2, column=0, sticky="ew", padx=11, pady=(4, 0))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=11, pady=(5, 0))
        ultimo = _date_br(card.get("ultimo_contato_em"))
        ctk.CTkLabel(
            footer,
            text=f"Contato {ultimo}" if ultimo else "Sem contato",
            font=t.font(10),
            text_color=t.SUCCESS if ultimo else t.MUTED,
            anchor="w",
        ).pack(side="left")

        followup = card.get("proximo_followup")
        if followup:
            ctk.CTkLabel(
                footer,
                text=_followup_label(followup),
                font=t.font(10, "bold"),
                text_color=t.DANGER if _followup_due(followup) else t.WARNING,
                anchor="e",
            ).pack(side="right")

        nav = ctk.CTkFrame(self, fg_color=t.SURFACE_ALT, corner_radius=9)
        nav.grid(row=4, column=0, sticky="ew", padx=8, pady=(8, 8))
        nav.grid_columnconfigure(0, weight=1)
        nav.grid_columnconfigure(3, weight=1)
        self.nav = nav

        self.prev_btn = ctk.CTkButton(
            nav, text="◀", width=34, height=24, corner_radius=8,
            fg_color="transparent", hover_color=t.PRIMARY_LIGHT,
            text_color=t.PRIMARY if self._can_prev else t.BORDER,
            font=t.font(12, "bold"),
            command=lambda: self.screen._move_card(self.card, -1),
            state="normal" if self._can_prev else "disabled",
        )
        self.prev_btn.grid(row=0, column=0, sticky="w", padx=2)
        ctk.CTkButton(
            nav, text="Copiar", width=54, height=24, corner_radius=8,
            fg_color="transparent", hover_color=t.PRIMARY_LIGHT,
            text_color=t.PRIMARY, font=t.font(9, "bold"),
            command=lambda: self.screen._copy_card(self.card),
        ).grid(row=0, column=1)
        ctk.CTkButton(
            nav, text="Detalhes", width=64, height=24, corner_radius=8,
            fg_color="transparent", hover_color=t.PRIMARY_LIGHT,
            text_color=t.MUTED, font=t.font(9, "bold"),
            command=lambda: self.screen._open_detail(self.card),
        ).grid(row=0, column=2)
        self.next_btn = ctk.CTkButton(
            nav, text="▶", width=34, height=24, corner_radius=8,
            fg_color="transparent", hover_color=t.PRIMARY_LIGHT,
            text_color=t.PRIMARY if self._can_next else t.BORDER,
            font=t.font(12, "bold"),
            command=lambda: self.screen._move_card(self.card, 1),
            state="normal" if self._can_next else "disabled",
        )
        self.next_btn.grid(row=0, column=3, sticky="e", padx=2)

    def _restore_border(self) -> None:
        card_hash = str(self.card.get("hash") or "")
        if self.screen._is_focused(card_hash):
            self.configure(border_width=2, border_color=t.PRIMARY, fg_color=t.WHITE)
        elif self.screen._is_selected(card_hash):
            self.configure(border_width=1, border_color=t.PRIMARY, fg_color=t.PRIMARY_LIGHT)
        else:
            self.configure(border_width=1, border_color=t.BORDER, fg_color=t.WHITE)

    def refresh_state(self) -> None:
        self._restore_border()

    def update_card(self, card: dict) -> None:
        """Atualiza o conteúdo sem recriar o widget (usado após copiar telefone)."""
        self.card = dict(card)
        for child in self.winfo_children():
            child.destroy()
        self._build()
        self._bind_children()
        self._restore_border()

    # ------------------------------------------------------------- eventos
    def _on_click(self, event) -> None:
        if _inside(event.widget, self.nav):
            return
        self.screen._set_focus(str(self.card.get("hash") or ""))
        ctrl = bool(event.state & 0x0004) or bool(event.state & 0x0008)
        if ctrl:
            self.screen._toggle_select(self.card)

    def _on_double(self, event) -> None:
        if _inside(event.widget, self.nav):
            return
        self.screen._open_detail(self.card)
        return "break"

    def _on_right_click(self, event) -> None:
        if _inside(event.widget, self.nav):
            return
        self.screen._set_focus(str(self.card.get("hash") or ""))
        self.screen._show_card_menu(self.card, event.x_root, event.y_root)
        return "break"


# ------------------------------------------------------------------- toast
class Toast(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(
            parent, fg_color=t.TEXT, corner_radius=10, border_width=0
        )
        self._label = ctk.CTkLabel(
            self, text="", font=t.font(12, "bold"), text_color=t.WHITE
        )
        self._label.pack(padx=18, pady=9)
        self._after_id: str | None = None
        self.place_forget()

    def show(self, message: str, ms: int = 1500) -> None:
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        self._label.configure(text=message)
        self.place(relx=0.5, rely=0.97, anchor="s")
        self.lift()
        self._after_id = self.after(ms, self.hide)

    def hide(self) -> None:
        self._after_id = None
        self.place_forget()


# ----------------------------------------------------------- painel lateral
class DetailDrawer(ctk.CTkFrame):
    """Painel lateral com dados, etapa, notas, follow-up, timeline e unidades."""

    def __init__(self, parent, card: dict, screen):
        super().__init__(
            parent,
            fg_color=t.WHITE,
            corner_radius=0,
            border_width=1,
            border_color=t.BORDER,
        )
        self.card = dict(card)
        self.screen = screen
        self._notes_after: str | None = None
        self._build()
        self.place(relx=1.0, rely=0.0, anchor="ne", relwidth=0.36, relheight=1.0)
        self.lift()

    # ------------------------------------------------------------- montagem
    def _build(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 6))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header,
            text=_truncate(self.card.get("nome") or "Lead", 34),
            font=t.font(17, "bold"),
            text_color=t.TEXT,
            anchor="w",
            wraplength=300,
            justify="left",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            header, text="✕", width=28, height=28, corner_radius=8,
            fg_color=t.BG, hover_color=t.DANGER_LIGHT, text_color=t.TEXT,
            command=self.close,
        ).grid(row=0, column=1)

        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self.body.grid_columnconfigure(0, weight=1)

        self._render()

    def close(self) -> None:
        self._flush_notes()
        self.screen._drawer = None
        self.destroy()

    def _field(self, row: int, label: str, value, *, wrap: int = 300) -> int:
        text = str(value or "").strip()
        if not text:
            return row
        frame = ctk.CTkFrame(self.body, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(
            frame, text=label, font=t.font(10, "bold"), text_color=t.MUTED,
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            frame, text=text, font=t.font(12), text_color=t.TEXT,
            anchor="w", justify="left", wraplength=wrap,
        ).pack(fill="x")
        return row + 1

    def _render(self) -> None:
        self._flush_notes()
        for child in self.body.winfo_children():
            child.destroy()
        self._timeline_widgets = []
        card = self.card

        row = 0
        # Etapa
        etapas = self.screen.service.etapas(self.screen.funil_id or 0)
        nomes = [etapa["nome"] for etapa in etapas]
        if nomes:
            frame = ctk.CTkFrame(self.body, fg_color="transparent")
            frame.grid(row=row, column=0, sticky="ew", pady=(0, 10))
            ctk.CTkLabel(
                frame, text="Etapa", font=t.font(10, "bold"),
                text_color=t.MUTED, anchor="w",
            ).pack(fill="x")
            self.etapa_menu = ctk.CTkOptionMenu(
                frame, values=nomes, height=32, corner_radius=8,
                fg_color=t.PRIMARY_LIGHT, button_color=t.PRIMARY,
                button_hover_color=t.PRIMARY_DARK, text_color=t.PRIMARY,
                font=t.font(12, "bold"), command=self._on_stage,
            )
            self.etapa_menu.pack(fill="x", pady=(3, 0))
            if card.get("etapa_nome") in nomes:
                self.etapa_menu.set(card["etapa_nome"])
            row += 1

        # Telefone + ações rápidas
        phone = card.get("tel") or card.get("wpp_numero")
        if phone:
            phone_box = ctk.CTkFrame(self.body, fg_color=t.SURFACE_ALT, corner_radius=10)
            phone_box.grid(row=row, column=0, sticky="ew", pady=(0, 10))
            ctk.CTkLabel(
                phone_box, text=phone, font=t.font(14, "bold"),
                text_color=t.TEXT, anchor="w",
            ).pack(fill="x", padx=12, pady=(9, 0))
            actions = ctk.CTkFrame(phone_box, fg_color="transparent")
            actions.pack(fill="x", padx=10, pady=(6, 9))
            secondary_button(
                actions, "Copiar", width=90, height=30,
                command=lambda: self.screen._copy_card(self.card),
            ).pack(side="left")
            primary_button(
                actions, "Abrir WhatsApp", width=140, height=30,
                command=lambda: self.screen._open_whatsapp(self.card),
            ).pack(side="left", padx=(6, 0))
            if card.get("ultimo_contato_em"):
                ctk.CTkButton(
                    phone_box, text="Desfazer último contato", height=28,
                    corner_radius=8, fg_color="transparent",
                    hover_color=t.DANGER_LIGHT, text_color=t.DANGER,
                    font=t.font(10, "bold"),
                    command=lambda: self.screen._undo_last_contact(self.card),
                ).pack(fill="x", padx=10, pady=(0, 7))
            row += 1

        # Dados
        row = self._field(row, "Endereço", card.get("endereco"))
        row = self._field(row, "Site", card.get("site"))
        row = self._field(row, "Instagram", card.get("instagram"))
        email = card.get("email") or card.get("email_contato")
        row = self._field(row, "E-mail", email)
        nota = card.get("nota")
        if nota:
            row = self._field(row, "Nota", f"⭐ {float(nota):.1f}")

        # Pacote
        pacote_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        pacote_frame.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(
            pacote_frame, text="Pacote", font=t.font(10, "bold"),
            text_color=t.MUTED, anchor="w",
        ).pack(fill="x")
        self.pacote_menu = ctk.CTkOptionMenu(
            pacote_frame, values=["Sem pacote", *PACKAGES.keys()],
            height=32, corner_radius=8, fg_color=t.WHITE,
            button_color=t.BORDER, button_hover_color=t.BORDER,
            text_color=t.TEXT, font=t.font(12), command=self._on_package,
        )
        self.pacote_menu.pack(fill="x", pady=(3, 0))
        self.pacote_menu.set(card.get("pacote") or "Sem pacote")
        preco = PACKAGES.get(str(card.get("pacote") or ""), "")
        if preco:
            ctk.CTkLabel(
                pacote_frame, text=preco, font=t.font(11, "bold"),
                text_color=t.PRIMARY, anchor="w",
            ).pack(fill="x", pady=(2, 0))
        row += 1

        # Notas
        ctk.CTkLabel(
            self.body, text="Notas (salvamento automático)",
            font=t.font(10, "bold"), text_color=t.MUTED, anchor="w",
        ).grid(row=row, column=0, sticky="ew", pady=(4, 2))
        row += 1
        self.notes = ctk.CTkTextbox(
            self.body, height=90, corner_radius=9, border_width=1,
            border_color=t.BORDER, fg_color=t.SURFACE_ALT,
            text_color=t.TEXT, font=t.font(12),
        )
        self.notes.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        self.notes.insert("1.0", card.get("anotacoes") or "")
        self.notes.bind("<KeyRelease>", self._schedule_notes)
        row += 1

        # Follow-up
        followup_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        followup_frame.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(
            followup_frame, text="Próximo follow-up", font=t.font(10, "bold"),
            text_color=t.MUTED, anchor="w",
        ).pack(fill="x")
        entry_row = ctk.CTkFrame(followup_frame, fg_color="transparent")
        entry_row.pack(fill="x", pady=(3, 4))
        self.followup_entry = ctk.CTkEntry(
            entry_row, height=32, corner_radius=8, border_color=t.BORDER,
            fg_color=t.WHITE, text_color=t.TEXT, font=t.font(12),
            placeholder_text="AAAA-MM-DD",
        )
        self.followup_entry.pack(side="left", fill="x", expand=True)
        self.followup_entry.insert(0, card.get("proximo_followup") or "")
        self.followup_entry.bind("<Return>", lambda _e: self._save_followup())
        secondary_button(
            entry_row, "Salvar", width=64, height=32,
            command=self._save_followup,
        ).pack(side="left", padx=(6, 0))
        shortcuts = ctk.CTkFrame(followup_frame, fg_color="transparent")
        shortcuts.pack(fill="x")
        for label, days in (("Amanhã", 1), ("3 dias", 3), ("1 semana", 7), ("Limpar", None)):
            ctk.CTkButton(
                shortcuts, text=label, width=64, height=26, corner_radius=8,
                fg_color=t.PRIMARY_LIGHT, hover_color=t.BORDER,
                text_color=t.PRIMARY, font=t.font(10, "bold"),
                command=lambda d=days: self._shortcut_followup(d),
            ).pack(side="left", padx=(0, 4))
        row += 1

        # Modelos de mensagem
        ctk.CTkLabel(
            self.body, text="Mensagem", font=t.font(10, "bold"),
            text_color=t.MUTED, anchor="w",
        ).grid(row=row, column=0, sticky="ew", pady=(4, 2))
        row += 1
        modelos = self.screen.service.repo.list_modelos()
        if modelos:
            self._modelos = modelos
            self.modelo_menu = ctk.CTkOptionMenu(
                self.body, values=[m["nome"] for m in modelos],
                height=30, corner_radius=8, fg_color=t.WHITE,
                button_color=t.BORDER, button_hover_color=t.BORDER,
                text_color=t.TEXT, font=t.font(11), command=self._preview_model,
            )
            self.modelo_menu.grid(row=row, column=0, sticky="ew", pady=(0, 5))
            row += 1
            self.preview = ctk.CTkTextbox(
                self.body, height=100, corner_radius=9, border_width=1,
                border_color=t.BORDER, fg_color=t.SURFACE_ALT,
                text_color=t.TEXT, font=t.font(11), wrap="word",
            )
            self.preview.grid(row=row, column=0, sticky="ew", pady=(0, 6))
            row += 1
            primary_button(
                self.body, "Copiar mensagem", height=32,
                command=self._copy_model,
            ).grid(row=row, column=0, sticky="ew", pady=(0, 10))
            row += 1
            self._preview_model(modelos[0]["nome"])
        else:
            ctk.CTkLabel(
                self.body,
                text="Nenhum modelo cadastrado. Use “Modelos” na barra superior.",
                font=t.font(11), text_color=t.MUTED, anchor="w",
                wraplength=300, justify="left",
            ).grid(row=row, column=0, sticky="ew", pady=(0, 10))
            row += 1

        # Unidades do grupo
        unidades = self.screen.service.group_units(
            str(card.get("hash") or ""), self.screen.funil_id
        )
        if unidades:
            ctk.CTkLabel(
                self.body, text=f"Outras unidades do grupo ({len(unidades)})",
                font=t.font(10, "bold"), text_color=t.MUTED, anchor="w",
            ).grid(row=row, column=0, sticky="ew", pady=(4, 4))
            row += 1
            for unidade in unidades[:12]:
                detalhe = "  •  ".join(
                    parte
                    for parte in (
                        str(unidade.get("cidade") or "").strip(),
                        str(unidade.get("etapa_nome") or "").strip(),
                    )
                    if parte
                )
                linha = ctk.CTkFrame(
                    self.body, fg_color=t.SURFACE_ALT, corner_radius=8
                )
                linha.grid(row=row, column=0, sticky="ew", pady=(0, 4))
                ctk.CTkLabel(
                    linha, text=_truncate(unidade.get("nome") or "Unidade", 34),
                    font=t.font(11, "bold"), text_color=t.TEXT, anchor="w",
                ).pack(fill="x", padx=9, pady=(5, 0))
                if detalhe:
                    ctk.CTkLabel(
                        linha, text=detalhe, font=t.font(9),
                        text_color=t.MUTED, anchor="w",
                    ).pack(fill="x", padx=9, pady=(0, 5))
                row += 1
            if len(unidades) > 12:
                ctk.CTkLabel(
                    self.body, text=f"+{len(unidades) - 12} unidade(s)",
                    font=t.font(10), text_color=t.MUTED, anchor="w",
                ).grid(row=row, column=0, sticky="ew", pady=(0, 6))
                row += 1

        # Timeline
        ctk.CTkLabel(
            self.body, text="Histórico", font=t.font(10, "bold"),
            text_color=t.MUTED, anchor="w",
        ).grid(row=row, column=0, sticky="ew", pady=(4, 4))
        row += 1
        self._timeline_row = row
        self._render_timeline()

    # ------------------------------------------------------------- timeline
    def _render_timeline(self) -> None:
        for child in getattr(self, "_timeline_widgets", []):
            child.destroy()
        self._timeline_widgets = []
        events = self.screen.service.timeline(
            str(self.card.get("hash") or ""), self.screen.funil_id
        )
        if not events:
            label = ctk.CTkLabel(
                self.body, text="Sem eventos ainda.", font=t.font(11),
                text_color=t.MUTED, anchor="w",
            )
            label.grid(row=self._timeline_row, column=0, sticky="ew")
            self._timeline_widgets.append(label)
            return
        for index, event in enumerate(events[:40]):
            self._timeline_widgets.append(self._event_row(self._timeline_row + index, event))

    def _event_row(self, row: int, event: dict) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.body, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 5))
        tipo = event.get("tipo") or ""
        if tipo == "etapa":
            text = f"{event.get('de') or '—'} → {event.get('para') or '—'}"
            color = t.PRIMARY
        elif tipo == "contato":
            text = "Telefone copiado"
            color = t.SUCCESS
        elif tipo == "followup":
            text = f"Follow-up: {event.get('nota') or '—'}"
            color = t.WARNING
        elif tipo == "importacao":
            text = f"Importado em {event.get('para') or '—'}"
            color = t.MUTED
        elif tipo == "nota":
            text = "Nota atualizada"
            color = t.MUTED
        elif tipo == "arquivamento":
            text = event.get("nota") or "Arquivamento"
            color = t.DANGER
        else:
            text = tipo.capitalize() or "Evento"
            color = t.MUTED
        ctk.CTkLabel(
            frame, text=text, font=t.font(11), text_color=color,
            anchor="w", justify="left", wraplength=280,
        ).pack(fill="x")
        ctk.CTkLabel(
            frame, text=_datetime_br(event.get("criado_em")),
            font=t.font(9), text_color=t.MUTED, anchor="w",
        ).pack(fill="x")
        return frame

    # ------------------------------------------------------------- ações
    def _on_stage(self, nome: str) -> None:
        for etapa in self.screen.service.etapas(self.screen.funil_id or 0):
            if etapa["nome"] == nome:
                self.screen._detail_move(self.card, int(etapa["id"]))
                break

    def _on_package(self, value: str) -> None:
        pacote = None if value == "Sem pacote" else value
        self.screen._detail_set_package(self.card, pacote)
        self.card["pacote"] = pacote
        self._render()

    def _schedule_notes(self, _event=None) -> None:
        if self._notes_after:
            try:
                self.after_cancel(self._notes_after)
            except Exception:
                pass
        self._notes_after = self.after(650, self._save_notes)

    def _flush_notes(self) -> None:
        """Salva imediatamente notas pendentes antes de reconstruir o painel."""
        if self._notes_after:
            try:
                self.after_cancel(self._notes_after)
            except Exception:
                pass
            self._notes_after = None
        if getattr(self, "notes", None) is not None:
            self._save_notes()

    def _save_notes(self) -> None:
        self._notes_after = None
        try:
            text = self.notes.get("1.0", "end").strip()
        except Exception:
            return
        if text != (self.card.get("anotacoes") or ""):
            self.screen._detail_save_notes(self.card, text)
            self.card["anotacoes"] = text

    def _save_followup(self) -> None:
        value = self.followup_entry.get().strip() or None
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                self.screen.toast.show("Use o formato AAAA-MM-DD")
                return
        self.screen._detail_save_followup(self.card, value)
        self.card["proximo_followup"] = value
        self._render_timeline()

    def _shortcut_followup(self, days: int | None) -> None:
        value = (
            (date.today() + timedelta(days=days)).isoformat() if days else ""
        )
        self.followup_entry.delete(0, "end")
        self.followup_entry.insert(0, value)
        self._save_followup()

    def _preview_model(self, nome: str) -> None:
        modelo = next((m for m in self._modelos if m["nome"] == nome), None)
        if modelo is None:
            return
        text = self.screen.service.render_message(
            modelo["corpo"], self.card, pacote=self.card.get("pacote")
        )
        self._preview = text
        try:
            self.preview.delete("1.0", "end")
            self.preview.insert("1.0", text)
        except Exception:
            pass

    def _copy_model(self) -> None:
        text = getattr(self, "_preview", "") or ""
        if text:
            self.screen._copy_text(text, "Mensagem copiada")

    def refresh_card(self, card: dict) -> None:
        self.card = dict(card)
        self._render()

    def refresh_timeline(self) -> None:
        self._render_timeline()


# ------------------------------------------------------------------ modais
class _BaseDialog(ctk.CTkToplevel):
    def __init__(self, parent, title: str, width: int = 460, height: int = 380):
        top = parent.winfo_toplevel()
        super().__init__(top)
        self.title(title)
        self.geometry(f"{width}x{height}")
        self.minsize(min(width, 420), min(height, 320))
        self.configure(fg_color=t.BG)
        self.transient(top)
        try:
            self.grab_set()
        except Exception:
            pass
        self.update_idletasks()
        x = top.winfo_rootx() + max(0, (top.winfo_width() - width) // 2)
        y = top.winfo_rooty() + max(0, (top.winfo_height() - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(fill="both", expand=True, padx=20, pady=18)

    def _title(self, title: str, subtitle: str = "") -> None:
        ctk.CTkLabel(
            self.container, text=title, font=t.font(19, "bold"),
            text_color=t.TEXT, anchor="w",
        ).pack(fill="x")
        if subtitle:
            ctk.CTkLabel(
                self.container, text=subtitle, font=t.font(12),
                text_color=t.MUTED, anchor="w", justify="left",
                wraplength=400,
            ).pack(fill="x", pady=(2, 12))


class FunnelDialog(_BaseDialog):
    def __init__(self, parent, on_create):
        super().__init__(parent, "Novo funil", 420, 240)
        self._on_create = on_create
        self._title("Novo funil", "Cada funil tem suas próprias etapas.")
        self.entry = ctk.CTkEntry(
            self.container, placeholder_text="Ex.: Pousadas Campos do Jordão",
            height=40, corner_radius=10, border_color=t.BORDER,
            fg_color=t.WHITE, text_color=t.TEXT, font=t.font(13),
        )
        self.entry.pack(fill="x", pady=(0, 12))
        self.entry.bind("<Return>", lambda _e: self._create())
        primary_button(self.container, "Criar funil", command=self._create).pack(fill="x")
        self.entry.focus_set()

    def _create(self) -> None:
        nome = self.entry.get().strip()
        if not nome:
            return
        self._on_create(nome)
        self.destroy()


class BulkBar(ctk.CTkFrame):
    def __init__(self, parent, screen):
        super().__init__(parent, fg_color=t.PRIMARY_LIGHT, corner_radius=10)
        self.screen = screen
        self.grid_columnconfigure(1, weight=1)
        self.label = ctk.CTkLabel(
            self, text="", font=t.font(12, "bold"), text_color=t.PRIMARY,
            anchor="w",
        )
        self.label.grid(row=0, column=0, sticky="w", padx=(12, 10), pady=8)

        self.stage_menu = ctk.CTkOptionMenu(
            self, values=["Mover para…"], width=150, height=30,
            corner_radius=8, fg_color=t.WHITE, text_color=t.TEXT,
            button_color=t.BORDER, button_hover_color=t.BORDER,
            font=t.font(11), command=self._move,
        )
        self.stage_menu.grid(row=0, column=1, sticky="w", padx=4)
        ctk.CTkButton(
            self, text="Copiar telefones", height=30, width=130,
            corner_radius=8, fg_color=t.WHITE, hover_color=t.BORDER,
            text_color=t.PRIMARY, font=t.font(11, "bold"),
            command=self.screen._bulk_copy_phones,
        ).grid(row=0, column=2, padx=4)
        ctk.CTkButton(
            self, text="Arquivar", height=30, width=90,
            corner_radius=8, fg_color=t.WHITE, hover_color=t.DANGER_LIGHT,
            text_color=t.DANGER, font=t.font(11, "bold"),
            command=self.screen._bulk_archive,
        ).grid(row=0, column=3, padx=4)
        ctk.CTkButton(
            self, text="Limpar", height=30, width=70,
            corner_radius=8, fg_color="transparent", hover_color=t.BORDER,
            text_color=t.MUTED, font=t.font(11, "bold"),
            command=self.screen._clear_selection,
        ).grid(row=0, column=4, padx=(4, 10))

    def refresh(self, count: int, etapas: list[dict]) -> None:
        self.label.configure(text=f"{count} selecionado(s)")
        values = ["Mover para…"] + [etapa["nome"] for etapa in etapas]
        self.stage_menu.configure(values=values)
        self.stage_menu.set("Mover para…")

    def _move(self, value: str) -> None:
        if value.startswith("Mover para"):
            return
        self.screen._bulk_move(value)
        self.stage_menu.set("Mover para…")


class ImportDialog(_BaseDialog):
    def __init__(self, parent, screen):
        super().__init__(parent, "Adicionar leads ao funil", 500, 430)
        self.screen = screen
        self._count_after: str | None = None
        self._title(
            "Adicionar leads ao funil",
            "Os leads entram na primeira etapa. Leads já presentes neste funil "
            "são ignorados.",
        )

        filtros = ctk.CTkFrame(self.container, fg_color=t.WHITE, corner_radius=10,
                               border_width=1, border_color=t.BORDER)
        filtros.pack(fill="x", pady=(0, 12))
        filtros.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(filtros, text="Cidade", font=t.font(11, "bold"),
                     text_color=t.TEXT, anchor="w").grid(
            row=0, column=0, sticky="w", padx=12, pady=(10, 2))
        cidades = ["Todas as cidades"] + screen.service.cidades()
        self.city_menu = ctk.CTkOptionMenu(
            filtros, values=cidades, height=32, corner_radius=8,
            fg_color=t.BG, button_color=t.BORDER, button_hover_color=t.BORDER,
            text_color=t.TEXT, font=t.font(11), command=lambda _v: self._schedule_count(),
        )
        self.city_menu.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(filtros, text="Nota mínima", font=t.font(11, "bold"),
                     text_color=t.TEXT, anchor="w").grid(
            row=0, column=1, sticky="w", padx=12, pady=(10, 2))
        self.score_menu = ctk.CTkOptionMenu(
            filtros, values=["Qualquer", "3.0+", "4.0+", "4.5+", "4.8+"],
            height=32, corner_radius=8, fg_color=t.BG,
            button_color=t.BORDER, button_hover_color=t.BORDER,
            text_color=t.TEXT, font=t.font(11), command=lambda _v: self._schedule_count(),
        )
        self.score_menu.grid(row=1, column=1, sticky="ew", padx=12, pady=(0, 10))

        self.count_label = ctk.CTkLabel(
            self.container, text="Vai adicionar 0 leads",
            font=t.font(16, "bold"), text_color=t.PRIMARY, anchor="w",
        )
        self.count_label.pack(fill="x", pady=(0, 4))
        self.hint = ctk.CTkLabel(
            self.container, text="", font=t.font(11), text_color=t.MUTED,
            anchor="w", wraplength=440, justify="left",
        )
        self.hint.pack(fill="x", pady=(0, 10))

        actions = ctk.CTkFrame(self.container, fg_color="transparent")
        actions.pack(fill="x", side="bottom")
        secondary_button(actions, "Cancelar", command=self.destroy).pack(
            side="left", fill="x", expand=True, padx=(0, 6))
        self.add_btn = primary_button(actions, "Adicionar", command=self._import)
        self.add_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self._schedule_count()

    def _filters(self) -> dict:
        cidade = self.city_menu.get()
        score = self.score_menu.get()
        return {
            "cidade": None if cidade == "Todas as cidades" else cidade,
            "min_nota": None if score == "Qualquer" else float(score.rstrip("+")),
        }

    def _schedule_count(self) -> None:
        if self._count_after:
            try:
                self.after_cancel(self._count_after)
            except Exception:
                pass
        self._count_after = self.after(180, self._refresh_count)

    def _refresh_count(self) -> None:
        self._count_after = None
        funil = self.screen.funil_id
        if funil is None:
            return
        total = self.screen.service.count_import_candidates(funil, **self._filters())
        self._total = total
        self.count_label.configure(text=f"Vai adicionar {total} lead(s)")
        self.add_btn.configure(
            text=f"Adicionar {total} lead(s)" if total else "Nada para adicionar",
            state="normal" if total else "disabled",
        )
        self.hint.configure(
            text="Leads já presentes neste funil não são duplicados."
            if total else "Nenhum lead novo com esses filtros.",
        )

    def _import(self) -> None:
        funil = self.screen.funil_id
        if funil is None or not getattr(self, "_total", 0):
            return
        added = self.screen.service.import_leads(funil, **self._filters())
        self.destroy()
        self.screen.toast.show(f"{added} lead(s) adicionados ao funil")
        self.screen.refresh_board()


class StagesDialog(_BaseDialog):
    def __init__(self, parent, screen):
        super().__init__(parent, "Gerenciar funil e etapas", 560, 600)
        self.screen = screen
        self._build()

    def _build(self) -> None:
        for child in self.container.winfo_children():
            child.destroy()
        funil = self.screen.current_funil()
        self._title(
            "Etapas do funil",
            "Crie, renomeie, reordene ou exclua etapas. Ao excluir, escolha para "
            "onde vão os leads.",
        )
        if funil:
            nome_row = ctk.CTkFrame(self.container, fg_color="transparent")
            nome_row.pack(fill="x", pady=(0, 10))
            self.nome_entry = ctk.CTkEntry(
                nome_row, height=34, corner_radius=8, border_color=t.BORDER,
                fg_color=t.WHITE, text_color=t.TEXT, font=t.font(12),
            )
            self.nome_entry.pack(side="left", fill="x", expand=True)
            self.nome_entry.insert(0, funil["nome"])
            secondary_button(
                nome_row, "Renomear funil", width=130, height=34,
                command=self._rename_funil,
            ).pack(side="left", padx=(6, 0))

        self.list = ctk.CTkScrollableFrame(
            self.container, fg_color=t.WHITE, corner_radius=10,
            border_width=1, border_color=t.BORDER,
        )
        self.list.pack(fill="both", expand=True, pady=(0, 10))
        etapas = self.screen.service.etapas(self.screen.funil_id or 0)
        for index, etapa in enumerate(etapas):
            self._row(index, etapa, etapas)

        add = ctk.CTkFrame(self.container, fg_color="transparent")
        add.pack(fill="x")
        self.novo_entry = ctk.CTkEntry(
            add, placeholder_text="Nova etapa…", height=34, corner_radius=8,
            border_color=t.BORDER, fg_color=t.WHITE, text_color=t.TEXT,
            font=t.font(12),
        )
        self.novo_entry.pack(side="left", fill="x", expand=True)
        self.novo_entry.bind("<Return>", lambda _e: self._create())
        secondary_button(add, "Adicionar etapa", width=130, height=34,
                         command=self._create).pack(side="left", padx=(6, 0))

    def _row(self, index: int, etapa: dict, etapas: list[dict]) -> None:
        row = ctk.CTkFrame(self.list, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=3)
        saida = etapa["tipo"] == "saida"
        ctk.CTkLabel(
            row, text=("↳ " if saida else "") + etapa["nome"],
            font=t.font(12, "bold"), text_color=t.MUTED if saida else t.TEXT,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        ativos = [e for e in etapas if e["tipo"] == "ativo"]
        can_up = not saida and index > 0 and etapas[index - 1]["tipo"] == "ativo"
        can_down = (
            not saida and index < len(etapas) - 1
            and etapas[index + 1]["tipo"] == "ativo"
        )
        ctk.CTkButton(
            row, text="↑", width=26, height=24, corner_radius=7,
            fg_color=t.BG, hover_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
            font=t.font(11, "bold"), state="normal" if can_up else "disabled",
            command=lambda e=etapa: self._reorder(e, -1),
        ).pack(side="left", padx=2)
        ctk.CTkButton(
            row, text="↓", width=26, height=24, corner_radius=7,
            fg_color=t.BG, hover_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
            font=t.font(11, "bold"), state="normal" if can_down else "disabled",
            command=lambda e=etapa: self._reorder(e, 1),
        ).pack(side="left", padx=2)
        ctk.CTkButton(
            row, text="✎", width=26, height=24, corner_radius=7,
            fg_color=t.BG, hover_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
            font=t.font(11, "bold"), command=lambda e=etapa: self._rename(e),
        ).pack(side="left", padx=2)
        ctk.CTkButton(
            row, text="🗑", width=26, height=24, corner_radius=7,
            fg_color=t.BG, hover_color=t.DANGER_LIGHT, text_color=t.DANGER,
            font=t.font(11, "bold"),
            command=lambda e=etapa: self._delete(e, etapas),
        ).pack(side="left", padx=2)

    # ------------------------------------------------------------- ações
    def _rename_funil(self) -> None:
        if not self.screen.funil_id:
            return
        nome = self.nome_entry.get().strip()
        if not nome:
            return
        self.screen.service.repo.rename_funil(self.screen.funil_id, nome)
        self.screen.refresh_funnels()

    def _create(self) -> None:
        nome = self.novo_entry.get().strip()
        if not nome or not self.screen.funil_id:
            return
        self.screen.service.repo.create_etapa(self.screen.funil_id, nome)
        self.screen.toast.show("Etapa criada")
        self.screen.refresh_board()
        self._build()

    def _rename(self, etapa: dict) -> None:
        dialog = ctk.CTkInputDialog(
            text=f"Novo nome para '{etapa['nome']}':", title="Renomear etapa")
        nome = (dialog.get_input() or "").strip()
        if not nome:
            return
        self.screen.service.repo.rename_etapa(etapa["id"], nome)
        self.screen.toast.show("Etapa renomeada")
        self.screen.refresh_board()
        self._build()

    def _reorder(self, etapa: dict, direction: int) -> None:
        if not self.screen.funil_id:
            return
        ativos = [
            e for e in self.screen.service.etapas(self.screen.funil_id, incluir_saida=False)
        ]
        ids = [e["id"] for e in ativos]
        if etapa["id"] not in ids:
            return
        index = ids.index(etapa["id"])
        target = index + direction
        if target < 0 or target >= len(ids):
            return
        ids[index], ids[target] = ids[target], ids[index]
        self.screen.service.repo.reorder_etapas(self.screen.funil_id, ids)
        self.screen.refresh_board()
        self._build()

    def _delete(self, etapa: dict, etapas: list[dict]) -> None:
        destinos = [e for e in etapas if e["id"] != etapa["id"]]
        if not destinos:
            return
        dialog = _DestinationDialog(
            self, etapa,
            destinos,
            on_confirm=lambda destino: self._do_delete(etapa, destino),
        )
        dialog.focus_set()

    def _do_delete(self, etapa: dict, destino: dict) -> None:
        if not self.screen.funil_id:
            return
        try:
            moved = self.screen.service.repo.delete_etapa(etapa["id"], destino["id"])
        except ValueError as exc:
            self.screen.toast.show(str(exc))
            return
        self.screen.toast.show(
            f"Etapa excluída; {moved} lead(s) movidos para {destino['nome']}")
        self.screen.refresh_board()
        self._build()


class _DestinationDialog(_BaseDialog):
    def __init__(self, parent, etapa: dict, destinos: list[dict], on_confirm):
        super().__init__(parent, "Excluir etapa", 420, 300)
        self._destinos = destinos
        self._on_confirm = on_confirm
        self._title(
            f"Excluir “{etapa['nome']}”",
            "Escolha a etapa que receberá os leads desta etapa.",
        )
        self.menu = ctk.CTkOptionMenu(
            self.container, values=[d["nome"] for d in destinos],
            height=36, corner_radius=9, fg_color=t.WHITE,
            button_color=t.BORDER, button_hover_color=t.BORDER,
            text_color=t.TEXT, font=t.font(12),
        )
        self.menu.pack(fill="x", pady=(0, 14))
        primary_button(self.container, "Excluir e mover leads",
                       command=self._confirm).pack(fill="x")

    def _confirm(self) -> None:
        destino = next(
            (d for d in self._destinos if d["nome"] == self.menu.get()), None)
        if destino is None:
            return
        self.destroy()
        self._on_confirm(destino)


class ModelsDialog(_BaseDialog):
    def __init__(self, parent, screen):
        super().__init__(parent, "Modelos de mensagem", 600, 560)
        self.screen = screen
        self._editing_id: int | None = None
        self._build()

    def _build(self) -> None:
        for child in self.container.winfo_children():
            child.destroy()
        self._title(
            "Modelos de mensagem",
            "Variáveis: {nome}, {cidade}, {pacote}, {preco}, {instagram}, {nota}. "
            "O envio é sempre manual.",
        )
        self.list = ctk.CTkScrollableFrame(
            self.container, fg_color=t.WHITE, corner_radius=10,
            border_width=1, border_color=t.BORDER, height=190,
        )
        self.list.pack(fill="both", expand=True, pady=(0, 10))
        modelos = self.screen.service.repo.list_modelos()
        if not modelos:
            ctk.CTkLabel(
                self.list, text="Nenhum modelo ainda. Crie o primeiro abaixo.",
                font=t.font(11), text_color=t.MUTED,
            ).pack(anchor="w", padx=10, pady=10)
        editing = next(
            (m for m in modelos if m["id"] == self._editing_id), None)
        if editing is None:
            self._editing_id = None
        for modelo in modelos:
            row = ctk.CTkFrame(self.list, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=3)
            ctk.CTkLabel(
                row, text=_truncate(modelo["nome"], 34), font=t.font(12, "bold"),
                text_color=t.TEXT, anchor="w",
            ).pack(side="left", fill="x", expand=True)
            ctk.CTkButton(
                row, text="✎", width=26, height=24, corner_radius=7,
                fg_color=t.BG, hover_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
                font=t.font(11, "bold"),
                command=lambda m=modelo: self._edit(m),
            ).pack(side="left", padx=2)
            ctk.CTkButton(
                row, text="🗑", width=26, height=24, corner_radius=7,
                fg_color=t.BG, hover_color=t.DANGER_LIGHT, text_color=t.DANGER,
                font=t.font(11, "bold"),
                command=lambda m=modelo: self._delete(m),
            ).pack(side="left", padx=2)

        ctk.CTkLabel(self.container, text="Nome do modelo", font=t.font(11, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x")
        self.nome_entry = ctk.CTkEntry(
            self.container, height=32, corner_radius=8, border_color=t.BORDER,
            fg_color=t.WHITE, text_color=t.TEXT, font=t.font(12),
            placeholder_text="Ex.: Primeiro contato",
        )
        self.nome_entry.pack(fill="x", pady=(2, 8))
        ctk.CTkLabel(self.container, text="Mensagem", font=t.font(11, "bold"),
                     text_color=t.TEXT, anchor="w").pack(fill="x")
        self.corpo = ctk.CTkTextbox(
            self.container, height=110, corner_radius=8, border_width=1,
            border_color=t.BORDER, fg_color=t.WHITE, text_color=t.TEXT,
            font=t.font(12), wrap="word",
        )
        self.corpo.pack(fill="x", pady=(2, 8))
        if editing is not None:
            self.nome_entry.insert(0, editing["nome"])
            self.corpo.insert("1.0", editing["corpo"])
        else:
            self.corpo.insert(
                "1.0",
                "Olá, equipe da {nome}! Vi o trabalho de vocês em {cidade} e tenho "
                "o pacote {pacote} ({preco}). Posso enviar exemplos?",
            )
        actions = ctk.CTkFrame(self.container, fg_color="transparent")
        actions.pack(fill="x")
        if editing is not None:
            secondary_button(
                actions, "Novo modelo", width=130, height=34,
                command=self._reset_form,
            ).pack(side="left", padx=(0, 6))
        primary_button(
            actions,
            "Salvar alterações" if editing is not None else "Salvar modelo",
            command=self._save,
        ).pack(side="left", fill="x", expand=True)

    def _reset_form(self) -> None:
        self._editing_id = None
        self._build()

    def _save(self) -> None:
        nome = self.nome_entry.get().strip()
        corpo = self.corpo.get("1.0", "end").strip()
        if not nome or not corpo:
            self.screen.toast.show("Informe nome e mensagem")
            return
        if self._editing_id is not None:
            self.screen.service.repo.update_modelo(
                self._editing_id, nome=nome, corpo=corpo)
            self.screen.toast.show("Modelo atualizado")
            self._editing_id = None
        else:
            self.screen.service.repo.create_modelo(nome, corpo)
            self.screen.toast.show("Modelo salvo")
        self._build()

    def _edit(self, modelo: dict) -> None:
        self._editing_id = int(modelo["id"])
        self._build()
        self.nome_entry.focus_set()

    def _delete(self, modelo: dict) -> None:
        self.screen.service.repo.delete_modelo(modelo["id"])
        if self._editing_id == int(modelo["id"]):
            self._editing_id = None
        self.screen.toast.show("Modelo excluído")
        self._build()


class ArchivedDialog(_BaseDialog):
    """Lista de leads arquivados com ação de restaurar."""

    def __init__(self, parent, screen):
        super().__init__(parent, "Leads arquivados", 560, 520)
        self.screen = screen
        self._build()

    def _build(self) -> None:
        for child in self.container.winfo_children():
            child.destroy()
        self._title(
            "Leads arquivados",
            "Restaure um lead para que ele volte ao board deste funil.",
        )
        self.list = ctk.CTkScrollableFrame(
            self.container, fg_color=t.WHITE, corner_radius=10,
            border_width=1, border_color=t.BORDER,
        )
        self.list.pack(fill="both", expand=True, pady=(0, 10))
        funil = self.screen.funil_id
        cards = self.screen.service.archived(funil or 0) if funil else []
        if not cards:
            ctk.CTkLabel(
                self.list, text="Nenhum lead arquivado neste funil.",
                font=t.font(11), text_color=t.MUTED,
            ).pack(anchor="w", padx=10, pady=12)
            return
        for card in cards:
            row = ctk.CTkFrame(self.list, fg_color=t.SURFACE_ALT, corner_radius=8)
            row.pack(fill="x", padx=8, pady=4)
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=10, pady=7)
            ctk.CTkLabel(
                info, text=_truncate(card.get("nome") or "Sem nome", 40),
                font=t.font(12, "bold"), text_color=t.TEXT, anchor="w",
            ).pack(fill="x")
            detalhe = "  •  ".join(
                parte
                for parte in (
                    str(card.get("cidade") or "").strip(),
                    str(card.get("etapa_nome") or "").strip(),
                    _date_br(card.get("arquivado_em")),
                )
                if parte
            )
            if detalhe:
                ctk.CTkLabel(
                    info, text=detalhe, font=t.font(10),
                    text_color=t.MUTED, anchor="w",
                ).pack(fill="x")
            ctk.CTkButton(
                row, text="Restaurar", width=90, height=30, corner_radius=8,
                fg_color=t.WHITE, hover_color=t.PRIMARY_LIGHT,
                text_color=t.PRIMARY, font=t.font(10, "bold"),
                command=lambda c=card: self._restore(c),
            ).pack(side="right", padx=(0, 10))

    def _restore(self, card: dict) -> None:
        if self.screen._restore_archived(card):
            self._build()
