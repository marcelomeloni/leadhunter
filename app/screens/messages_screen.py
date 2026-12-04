"""Tela de mensagens: template, pacotes e prévia do link de WhatsApp."""
import webbrowser

import customtkinter as ctk
from app import theme as t
from app.services.leads_store import whatsapp_link
from app.widgets import Card, PageHeader, primary_button, secondary_button

PACKAGES = {
    "Reels Express": "R$ 450 – R$ 600",
    "Imersão Pousada": "R$ 850 – R$ 1.200",
    "Combo Master": "R$ 1.500 – R$ 2.200",
}
DEFAULT_TEMPLATE = (
    "Olá, equipe da {nome}! Tudo bem?\n\n"
    "Vi o trabalho de vocês em {cidade} e achei o espaço incrível. "
    "Faço conteúdo em 4K com drone (Reels e vídeos institucionais) que ajuda a "
    "aumentar reservas diretas.\n\n"
    "Tenho o pacote {pacote} ({preco}) que combina bem com a proposta de vocês. "
    "Posso enviar alguns exemplos?"
)
SAMPLE = {"nome": "Pousada Vale das Brumas", "cidade": "Campos do Jordão"}


class MessagesScreen(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure((0, 1), weight=1, uniform="c")
        self.grid_rowconfigure(2, weight=1)

        PageHeader(self, "Mensagens", "Modelo de abordagem e pacotes de serviço."
                   ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 20))

        self._build_packages()
        self._build_editor()
        self._build_preview()
        self._refresh_preview()

    def _build_packages(self) -> None:
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 16))
        row.grid_columnconfigure((0, 1, 2), weight=1, uniform="p")
        for i, (name, price) in enumerate(PACKAGES.items()):
            c = Card(row)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0 if i == 2 else 8))
            ctk.CTkLabel(c, text=name, font=t.font(13, "bold"), text_color=t.TEXT,
                         anchor="w").pack(fill="x", padx=18, pady=(14, 0))
            ctk.CTkLabel(c, text=price, font=t.font(18, "bold"), text_color=t.PRIMARY,
                         anchor="w").pack(fill="x", padx=18, pady=(0, 14))

    def _build_editor(self) -> None:
        card = Card(self, "Modelo da mensagem",
                    "Variáveis: {nome} {cidade} {pacote} {preco}")
        card.grid(row=2, column=0, sticky="nsew", padx=(0, 8))
        self.package_menu = ctk.CTkOptionMenu(
            card, values=list(PACKAGES), height=38, corner_radius=10, fg_color=t.WHITE,
            text_color=t.TEXT, button_color=t.PRIMARY, button_hover_color=t.PRIMARY_DARK,
            dropdown_fg_color=t.WHITE, dropdown_text_color=t.TEXT, font=t.font(13),
            command=lambda _: self._refresh_preview())
        self.package_menu.pack(fill="x", padx=20, pady=(14, 8))
        self.editor = ctk.CTkTextbox(card, fg_color=t.BG, text_color=t.TEXT, font=t.font(13),
                                     corner_radius=10, wrap="word")
        self.editor.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        self.editor.insert("1.0", DEFAULT_TEMPLATE)
        self.editor.bind("<KeyRelease>", lambda _: self._refresh_preview())

    def _build_preview(self) -> None:
        card = Card(self, "Prévia", "Exemplo com dados fictícios")
        card.grid(row=2, column=1, sticky="nsew", padx=(8, 0))
        self.preview = ctk.CTkTextbox(card, fg_color="#E7F8EE", text_color=t.TEXT,
                                      font=t.font(13), corner_radius=10, wrap="word")
        self.preview.pack(fill="both", expand=True, padx=20, pady=(14, 10))
        self.link_entry = ctk.CTkEntry(card, height=38, corner_radius=10, border_color=t.BORDER,
                                       fg_color=t.WHITE, text_color=t.MUTED, font=t.font(12))
        self.link_entry.pack(fill="x", padx=20)
        self.link_entry.insert(0, "https://wa.me/55XXXXXXXXXXX?text=…")
        self.link_entry.configure(state="readonly")
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(10, 20))
        btns.grid_columnconfigure((0, 1), weight=1)
        self._copy_btn = secondary_button(btns, "Copiar link", self._copy_link)
        self._copy_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        primary_button(btns, "Abrir WhatsApp", self._open_whatsapp).grid(
            row=0, column=1, sticky="ew", padx=(6, 0)
        )

    def _rendered_text(self) -> str:
        pkg = self.package_menu.get()
        return (
            self.editor.get("1.0", "end")
            .strip()
            .replace("{nome}", SAMPLE["nome"])
            .replace("{cidade}", SAMPLE["cidade"])
            .replace("{pacote}", pkg)
            .replace("{preco}", PACKAGES[pkg])
        )

    def _refresh_preview(self) -> None:
        text = self._rendered_text()
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

        url = whatsapp_link("+5511999999999", text)
        self.link_entry.configure(state="normal")
        self.link_entry.delete(0, "end")
        self.link_entry.insert(0, url)
        self.link_entry.configure(state="readonly")

    def _copy_link(self) -> None:
        url = self.link_entry.get()
        if not url:
            return
        self.clipboard_clear()
        self.clipboard_append(url)
        self._copy_btn.configure(text="✓ Copiado!")
        self.after(1800, lambda: self._copy_btn.configure(text="Copiar link"))

    def _open_whatsapp(self) -> None:
        url = self.link_entry.get()
        if url:
            webbrowser.open(url)
