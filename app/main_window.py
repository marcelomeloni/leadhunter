"""Janela principal: sidebar + área de conteúdo com troca de telas."""
from tkinter import messagebox

import customtkinter as ctk
from app import theme as t
from app.screens import SearchScreen, LeadsScreen, NegotiationScreen


class MainWindow(ctk.CTk):
    NAV = [
        ("search", "🔎  Nova captação", SearchScreen),
        ("leads", "📋  Leads", LeadsScreen),
        ("negotiation", "🤝  Negociação", NegotiationScreen),
    ]

    def __init__(self):
        t.setup()
        super().__init__(fg_color=t.BG)
        self.title("LEAD HUNTER")
        self.geometry("1280x800")
        self.minsize(1100, 720)
        self.capture_active = False
        self.capture_stats: dict = {}
        self._capture_indicator_shown = False

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._screens: dict[str, ctk.CTkFrame] = {}
        self._build_sidebar()
        self._build_content()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.show("search")

    def _build_sidebar(self) -> None:
        side = ctk.CTkFrame(self, fg_color=t.PRIMARY, corner_radius=0, width=240)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)

        ctk.CTkLabel(side, text="🎯  LEAD HUNTER", font=t.font(20, "bold"),
                     text_color=t.WHITE, anchor="w").pack(fill="x", padx=24, pady=(32, 32))

        for key, label, _ in self.NAV:
            btn = ctk.CTkButton(side, text=label, anchor="w", height=44, corner_radius=10,
                                fg_color="transparent", hover_color=t.PRIMARY_DARK,
                                text_color=t.WHITE, font=t.font(14, "bold"),
                                cursor="hand2",
                                command=lambda k=key: self.show(k))
            btn.pack(fill="x", padx=14, pady=3)
            self._nav_buttons[key] = btn

        self.capture_indicator = ctk.CTkButton(
            side, text="●  Captação em andamento", anchor="w", height=40,
            corner_radius=10, fg_color=t.PRIMARY_DARK, hover_color=t.SIDEBAR_ACTIVE,
            text_color=t.WHITE, font=t.font(12, "bold"), cursor="hand2",
            command=self._open_active_capture,
        )

        ctk.CTkLabel(side, text="v0.2 • captação real", font=t.font(11),
                     text_color="#BCD0FF").pack(side="bottom", pady=20)

    def _build_content(self) -> None:
        self.content = ctk.CTkFrame(self, fg_color=t.BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew", padx=32, pady=28)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)
        for key, _, cls in self.NAV:
            screen = cls(self.content)
            screen.grid(row=0, column=0, sticky="nsew")
            self._screens[key] = screen

    def show(self, key: str) -> None:
        if key != "search":
            search = self._screens.get("search")
            if search is not None and hasattr(search, "hide_capture_progress"):
                search.hide_capture_progress()
        screen = self._screens[key]
        screen.tkraise()
        if hasattr(screen, "on_show"):
            screen.on_show()
        for k, btn in self._nav_buttons.items():
            btn.configure(fg_color=t.SIDEBAR_ACTIVE if k == key else "transparent")

    def set_capture_state(self, active: bool, stats: dict | None = None) -> None:
        """Atualiza o indicador global e libera a navegação durante a captação."""
        self.capture_active = bool(active)
        if stats is not None:
            self.capture_stats = dict(stats)
        if active:
            new = int((self.capture_stats or {}).get("new") or 0)
            suffix = f"  •  {new} novo(s)" if new else ""
            self.capture_indicator.configure(
                text=f"●  Captação em andamento{suffix}"
            )
            if not self._capture_indicator_shown:
                self.capture_indicator.pack(
                    side="bottom", fill="x", padx=14, pady=(0, 8)
                )
                self._capture_indicator_shown = True
        else:
            if self._capture_indicator_shown:
                self.capture_indicator.pack_forget()
                self._capture_indicator_shown = False
            self.capture_stats = {}

    def _open_active_capture(self) -> None:
        self.show("search")
        search = self._screens.get("search")
        if search is not None and hasattr(search, "show_capture_progress"):
            search.show_capture_progress()

    def _on_close(self) -> None:
        if self.capture_active:
            confirm = messagebox.askyesno(
                "Captação em andamento",
                "A captação ainda está em andamento.\n\n"
                "Fechar mesmo assim? Os leads já validados continuam salvos.",
                parent=self,
            )
            if not confirm:
                return
            search = self._screens.get("search")
            runner = getattr(search, "_runner", None)
            if runner is not None:
                try:
                    runner.stop()
                except Exception:
                    pass
        self.destroy()
