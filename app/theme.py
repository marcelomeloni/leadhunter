"""Paleta e tipografia centralizadas: azul + branco, visual clean."""
import customtkinter as ctk

PRIMARY = "#1E5BFF"
PRIMARY_DARK = "#1745C4"
PRIMARY_LIGHT = "#E8F0FF"
SIDEBAR_ACTIVE = "#1339A8"
BG = "#F4F7FC"
SURFACE_ALT = "#F8FAFF"
WHITE = "#FFFFFF"
TEXT = "#0F1B3D"
TEXT_SECONDARY = "#475569"
MUTED = "#6B7A99"
BORDER = "#DCE4F2"
SUCCESS = "#16A34A"
SUCCESS_LIGHT = "#DCFCE7"
WARNING = "#D97706"
WARNING_LIGHT = "#FEF3C7"
DANGER = "#DC2626"
DANGER_LIGHT = "#FEE2E2"

RADIUS = 14


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family="Segoe UI", size=size, weight=weight)


def setup() -> None:
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
