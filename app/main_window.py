"""Janela principal: sidebar + área de conteúdo com troca de telas."""
import customtkinter as ctk
from app import theme as t
from app.screens import SearchScreen, LeadsScreen, MessagesScreen


class MainWindow(ctk.CTk):
    NAV = [
        ("search", "🔎  Nova captação", SearchScreen),
        ("leads", "📋  Leads", LeadsScreen),
        ("messages", "💬  Mensagens", MessagesScreen),
    ]

    def __init__(self):
        t.setup()
        super().__init__(fg_color=t.BG)
        self.title("Drone Hospitality • Lead System")
        self.geometry("1280x800")
        self.minsize(1100, 720)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._screens: dict[str, ctk.CTkFrame] = {}
        self._build_sidebar()
        self._build_content()
        self.show("search")

    def _build_sidebar(self) -> None:
        side = ctk.CTkFrame(self, fg_color=t.PRIMARY, corner_radius=0, width=240)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)

        ctk.CTkLabel(side, text="🚁  Drone Leads", font=t.font(20, "bold"),
                     text_color=t.WHITE, anchor="w").pack(fill="x", padx=24, pady=(32, 0))
        ctk.CTkLabel(side, text="Hospitality Lead System", font=t.font(12),
                     text_color="#BCD0FF", anchor="w").pack(fill="x", padx=24, pady=(0, 32))

        for key, label, _ in self.NAV:
            btn = ctk.CTkButton(side, text=label, anchor="w", height=44, corner_radius=10,
                                fg_color="transparent", hover_color=t.PRIMARY_DARK,
                                text_color=t.WHITE, font=t.font(14, "bold"),
                                cursor="hand2",
                                command=lambda k=key: self.show(k))
            btn.pack(fill="x", padx=14, pady=3)
            self._nav_buttons[key] = btn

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
        screen = self._screens[key]
        screen.tkraise()
        if hasattr(screen, "on_show"):
            screen.on_show()
        for k, btn in self._nav_buttons.items():
            btn.configure(fg_color=t.SIDEBAR_ACTIVE if k == key else "transparent")
