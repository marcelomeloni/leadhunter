"""Componentes reutilizáveis da interface."""
import re
import tkinter.font as tkfont

import customtkinter as ctk
from app import theme as t


class Card(ctk.CTkFrame):
    def __init__(self, parent, title: str | None = None, subtitle: str | None = None, **kw):
        super().__init__(parent, fg_color=t.WHITE, corner_radius=t.RADIUS,
                         border_width=1, border_color=t.BORDER, **kw)
        if title:
            ctk.CTkLabel(self, text=title, font=t.font(15, "bold"), text_color=t.TEXT,
                         anchor="w").pack(fill="x", padx=20, pady=(18, 0))
        if subtitle:
            ctk.CTkLabel(self, text=subtitle, font=t.font(12), text_color=t.MUTED,
                         anchor="w").pack(fill="x", padx=20, pady=(2, 0))


class PageHeader(ctk.CTkFrame):
    def __init__(self, parent, title: str, subtitle: str):
        super().__init__(parent, fg_color="transparent")
        ctk.CTkLabel(self, text=title, font=t.font(26, "bold"), text_color=t.TEXT,
                     anchor="w").pack(fill="x")
        ctk.CTkLabel(self, text=subtitle, font=t.font(13), text_color=t.MUTED,
                     anchor="w").pack(fill="x", pady=(2, 0))


class LabeledEntry(ctk.CTkFrame):
    def __init__(self, parent, label: str, placeholder: str = "", hint: str | None = None):
        super().__init__(parent, fg_color="transparent")
        ctk.CTkLabel(self, text=label, font=t.font(12, "bold"), text_color=t.TEXT,
                     anchor="w").pack(fill="x")
        self.entry = ctk.CTkEntry(self, placeholder_text=placeholder, height=40,
                                  corner_radius=10, border_color=t.BORDER,
                                  fg_color=t.WHITE, text_color=t.TEXT, font=t.font(13))
        self.entry.pack(fill="x", pady=(4, 0))
        if hint:
            ctk.CTkLabel(self, text=hint, font=t.font(11), text_color=t.MUTED,
                         anchor="w").pack(fill="x", pady=(2, 0))

    def get(self) -> str:
        return self.entry.get().strip()

    def set(self, value: str) -> None:
        self.entry.delete(0, "end")
        self.entry.insert(0, value)


class LabeledSlider(ctk.CTkFrame):
    """Slider com valor editável (somente o número); unidade fica fora do campo."""

    def __init__(self, parent, label: str, from_: float, to: float, steps: int,
                 default: float, fmt: str = "{:.0f}", prefix: str = "", suffix: str = "",
                 on_change=None):
        super().__init__(parent, fg_color="transparent")
        self._fmt = fmt
        self._from = from_
        self._to = to
        self._steps = steps
        self._on_change = on_change

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        ctk.CTkLabel(top, text=label, font=t.font(12, "bold"), text_color=t.TEXT).pack(side="left")

        value_box = ctk.CTkFrame(top, fg_color="transparent")
        value_box.pack(side="right")
        if prefix:
            ctk.CTkLabel(value_box, text=prefix, font=t.font(12, "bold"),
                         text_color=t.PRIMARY).pack(side="left", padx=(0, 4))
        self.value_entry = ctk.CTkEntry(value_box, width=64, height=26, corner_radius=8,
                                        border_color=t.PRIMARY_LIGHT, fg_color=t.PRIMARY_LIGHT,
                                        text_color=t.PRIMARY, font=t.font(12, "bold"),
                                        justify="center")
        self.value_entry.pack(side="left")
        if suffix:
            ctk.CTkLabel(value_box, text=suffix, font=t.font(12, "bold"),
                         text_color=t.MUTED).pack(side="left", padx=(4, 0))
        self.value_entry.bind("<Return>", self._commit)
        self.value_entry.bind("<FocusOut>", self._commit)
        self.value_entry.bind("<FocusIn>", self._select_all)

        self.slider = ctk.CTkSlider(self, from_=from_, to=to, number_of_steps=steps,
                                    progress_color=t.PRIMARY, button_color=t.PRIMARY,
                                    button_hover_color=t.PRIMARY_DARK, fg_color=t.BORDER,
                                    command=self._update)
        self.slider.pack(fill="x", pady=(8, 0))
        self.slider.set(default)
        self._update(default, force=True)

    def _select_all(self, _=None) -> None:
        try:
            self.value_entry.select_range(0, "end")
        except Exception:
            pass

    def _update(self, v: float, force: bool = False) -> None:
        try:
            focused = self.focus_get() == self.value_entry
        except Exception:
            focused = False
        if focused and not force:
            return
        self.value_entry.delete(0, "end")
        self.value_entry.insert(0, self._fmt.format(v))
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                pass

    def _commit(self, _=None) -> None:
        raw = re.sub(r"[^0-9,.\-]", "", self.value_entry.get()).replace(",", ".")
        try:
            v = float(raw)
        except ValueError:
            v = self.slider.get()
        if self._from is not None:
            v = max(self._from, v)
        if self._to is not None:
            v = min(self._to, v)
        if self._steps and self._from is not None and self._to is not None:
            step = (self._to - self._from) / self._steps
            if step > 0:
                v = round((v - self._from) / step) * step + self._from
        self.slider.set(v)
        self._update(v, force=True)

    def get(self) -> float:
        return self.slider.get()

    def set(self, v: float) -> None:
        self.slider.set(v)
        self._update(v, force=True)


class ChipInput(ctk.CTkFrame):
    """Campo de palavras-chave em formato de chips removíveis."""

    def __init__(self, parent, label: str, placeholder: str = "", on_change=None):
        super().__init__(parent, fg_color="transparent")
        self._on_change = on_change
        self._items: list[str] = []

        ctk.CTkLabel(self, text=label, font=t.font(12, "bold"), text_color=t.TEXT,
                     anchor="w").pack(fill="x")

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", pady=(4, 0))
        row.grid_columnconfigure(0, weight=1)
        self.entry = ctk.CTkEntry(row, placeholder_text=placeholder, height=40,
                                  corner_radius=10, border_color=t.BORDER, fg_color=t.WHITE,
                                  text_color=t.TEXT, font=t.font(13))
        self.entry.grid(row=0, column=0, sticky="ew")
        self.entry.bind("<Return>", self._add_from_entry)
        ctk.CTkButton(row, text="＋", width=44, height=40, corner_radius=10,
                      font=t.font(16, "bold"), fg_color=t.PRIMARY,
                      hover_color=t.PRIMARY_DARK, text_color=t.WHITE,
                      command=self._add_from_entry).grid(row=0, column=1, padx=(8, 0))

        self.chips = ctk.CTkFrame(self, fg_color="transparent")
        self.chips.pack(fill="x", pady=(8, 0))
        self._measure_font = tkfont.Font(family="Segoe UI", size=11)
        self._last_width = -1
        self.chips.bind("<Configure>", self._on_chips_configure)

        self._render()

    @staticmethod
    def _normalize(text: str) -> str:
        return " ".join(str(text).strip().split())

    @staticmethod
    def _key(text: str) -> str:
        return " ".join(str(text).strip().split()).casefold()

    def _add_from_entry(self, _=None):
        raw = self.entry.get()
        self.entry.delete(0, "end")
        for part in raw.split(","):
            self.add(part)
        return "break"

    def add(self, text: str) -> None:
        value = self._normalize(text)
        if not value:
            return
        if self._key(value) in {self._key(x) for x in self._items}:
            return
        self._items.append(value)
        self._notify()

    def remove(self, value: str) -> None:
        key = self._key(value)
        self._items = [x for x in self._items if self._key(x) != key]
        self._notify()

    def get(self) -> list[str]:
        return list(self._items)

    def set(self, values) -> None:
        if isinstance(values, str):
            values = [v for v in values.split(",")]
        self._items = []
        for value in values or []:
            normalized = self._normalize(value)
            if normalized and self._key(normalized) not in {self._key(x) for x in self._items}:
                self._items.append(normalized)
        self._notify()

    def _notify(self) -> None:
        self._render()
        if self._on_change:
            self._on_change()

    def _on_chips_configure(self, event) -> None:
        if event.width == self._last_width:
            return
        self._last_width = event.width
        self._reflow()

    def _chip_width(self, value: str) -> int:
        return self._measure_font.measure(value) + 46

    def _render(self) -> None:
        self._reflow()

    def _reflow(self) -> None:
        for child in self.chips.winfo_children():
            child.destroy()
        if not self._items:
            ctk.CTkLabel(self.chips, text="Nenhuma palavra-chave adicionada.",
                         font=t.font(11), text_color=t.MUTED, anchor="w"
                         ).pack(anchor="w")
            return
        available = self.chips.winfo_width()
        if available <= 1:
            available = 640
        gap = 6
        row = None
        used = 0
        for value in self._items:
            width = self._chip_width(value)
            if row is None or (used > 0 and used + width > available):
                row = ctk.CTkFrame(self.chips, fg_color="transparent")
                row.pack(fill="x", anchor="w")
                used = 0
            chip = self._make_chip(row, value)
            chip.pack(side="left", padx=(0, gap), pady=2)
            used += width + gap

    def _make_chip(self, parent, value: str) -> ctk.CTkFrame:
        chip = ctk.CTkFrame(parent, fg_color=t.PRIMARY_LIGHT, corner_radius=12)
        ctk.CTkLabel(chip, text=value, font=t.font(11), text_color=t.PRIMARY
                     ).pack(side="left", padx=(10, 4), pady=4)
        ctk.CTkButton(chip, text="✕", width=20, height=20, corner_radius=10,
                      font=t.font(10, "bold"), fg_color="transparent",
                      hover_color="#D3E2FF", text_color=t.PRIMARY,
                      command=lambda v=value: self.remove(v)
                      ).pack(side="left", padx=(0, 4), pady=4)
        return chip


class TypeSelector(ctk.CTkFrame):
    """Lista rolável e editável de tipos de estabelecimento (presets + custom)."""

    def __init__(self, parent, presets: list[str], custom: list[str] | None = None,
                 on_change=None):
        super().__init__(parent, fg_color="transparent")
        self._on_change = on_change
        self._presets = [self._norm(p) for p in presets if self._norm(p)]
        self._custom: list[str] = []
        self._vars: dict[str, ctk.BooleanVar] = {}

        if not isinstance(custom, (list, tuple)):
            custom = []
        for name in custom:
            value = self._norm(name)
            if value and self._is_new(value):
                self._custom.append(value)
        for name in self._presets + self._custom:
            self._vars[name] = ctk.BooleanVar(value=True)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x")
        ctk.CTkLabel(header, text="Tipos de estabelecimento", font=t.font(12, "bold"),
                     text_color=t.TEXT).pack(side="left")
        ctk.CTkButton(header, text="Limpar", width=64, height=24, corner_radius=8,
                      font=t.font(11, "bold"), fg_color=t.WHITE, border_width=1,
                      border_color=t.PRIMARY, text_color=t.PRIMARY, hover_color=t.PRIMARY_LIGHT,
                      command=self.clear_all).pack(side="right")
        ctk.CTkButton(header, text="Tudo", width=56, height=24, corner_radius=8,
                      font=t.font(11, "bold"), fg_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
                      hover_color="#D3E2FF", command=self.select_all
                      ).pack(side="right", padx=(0, 6))

        self._list = ctk.CTkScrollableFrame(self, fg_color=t.BG, corner_radius=10, height=126)
        self._list.pack(fill="x", pady=(6, 0))
        self._grid = ctk.CTkFrame(self._list, fg_color="transparent")
        self._grid.pack(fill="both", expand=True)
        self._grid.grid_columnconfigure((0, 1), weight=1, uniform="type")

        add = ctk.CTkFrame(self, fg_color="transparent")
        add.pack(fill="x", pady=(8, 0))
        add.grid_columnconfigure(0, weight=1)
        self._entry = ctk.CTkEntry(add, placeholder_text="Adicionar tipo personalizado…",
                                   height=34, corner_radius=10, border_color=t.BORDER,
                                   fg_color=t.WHITE, text_color=t.TEXT, font=t.font(12))
        self._entry.grid(row=0, column=0, sticky="ew")
        self._entry.bind("<Return>", lambda _: self._add_custom())
        ctk.CTkButton(add, text="＋ Adicionar", height=34, width=110, corner_radius=10,
                      font=t.font(12, "bold"), fg_color=t.PRIMARY, hover_color=t.PRIMARY_DARK,
                      text_color=t.WHITE, command=self._add_custom
                      ).grid(row=0, column=1, padx=(8, 0))

        self._rebuild()

    @staticmethod
    def _norm(text: str) -> str:
        return " ".join(str(text).strip().split())

    def _is_new(self, name: str) -> bool:
        existing = {n.casefold() for n in self._presets + self._custom}
        return name.casefold() not in existing

    def _rebuild(self) -> None:
        for child in self._grid.winfo_children():
            child.destroy()
        if not (self._presets or self._custom):
            ctk.CTkLabel(self._grid, text="Nenhum tipo adicionado. Use o campo abaixo.",
                         font=t.font(11), text_color=t.MUTED, anchor="w"
                         ).grid(row=0, column=0, columnspan=2, sticky="w", pady=4)
        for i, name in enumerate(self._presets):
            self._row(i, name, removable=False)
        offset = len(self._presets)
        for j, name in enumerate(self._custom):
            self._row(offset + j, name, removable=True)

    def _row(self, index: int, name: str, removable: bool) -> None:
        cell = ctk.CTkFrame(self._grid, fg_color="transparent")
        cell.grid(row=index // 2, column=index % 2, sticky="ew", padx=(0, 6), pady=2)
        ctk.CTkCheckBox(cell, text=name, variable=self._vars[name], font=t.font(12),
                        text_color=t.TEXT, fg_color=t.PRIMARY, hover_color=t.PRIMARY_DARK,
                        border_color=t.BORDER, command=self._notify).pack(side="left")
        if removable:
            ctk.CTkButton(cell, text="✕", width=20, height=20, corner_radius=10,
                          font=t.font(10, "bold"), fg_color="transparent",
                          hover_color=t.WARNING_LIGHT, text_color=t.WARNING,
                          command=lambda n=name: self._remove_custom(n)
                          ).pack(side="right", padx=(4, 0))
            ctk.CTkButton(cell, text="✎", width=20, height=20, corner_radius=10,
                          font=t.font(10, "bold"), fg_color="transparent",
                          hover_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
                          command=lambda n=name: self._rename_custom(n)
                          ).pack(side="right")

    def _add_custom(self) -> None:
        raw = self._entry.get()
        self._entry.delete(0, "end")
        value = self._norm(raw)
        if not value or not self._is_new(value):
            return
        self._custom.append(value)
        self._vars[value] = ctk.BooleanVar(value=True)
        self._rebuild()
        self._notify()

    def _remove_custom(self, name: str) -> None:
        self._custom = [c for c in self._custom if c != name]
        self._vars.pop(name, None)
        self._rebuild()
        self._notify()

    def _rename_custom(self, name: str) -> None:
        dialog = ctk.CTkInputDialog(text=f"Novo nome para '{name}':", title="Renomear tipo")
        value = self._norm(dialog.get_input() or "")
        if not value:
            return
        existing = {n.casefold() for n in self._presets + self._custom if n != name}
        if value.casefold() in existing:
            return
        index = self._custom.index(name)
        was_selected = self._vars[name].get()
        self._custom[index] = value
        self._vars.pop(name, None)
        self._vars[value] = ctk.BooleanVar(value=was_selected)
        self._rebuild()
        self._notify()

    def _notify(self) -> None:
        if self._on_change:
            self._on_change()

    def get_selected(self) -> list[str]:
        return [n for n in self._presets + self._custom if self._vars[n].get()]

    def get_custom(self) -> list[str]:
        return list(self._custom)

    def set_selected(self, names) -> None:
        wanted = {self._norm(n).casefold() for n in (names or [])}
        for name, var in self._vars.items():
            var.set(name.casefold() in wanted)

    def apply_types(self, names) -> None:
        """Adiciona tipos ausentes como personalizados e seleciona apenas ``names``."""
        added = False
        for raw in names or []:
            value = self._norm(raw)
            if value and self._is_new(value):
                self._custom.append(value)
                self._vars[value] = ctk.BooleanVar(value=True)
                added = True
        if added:
            self._rebuild()
        self.set_selected(names)

    def select_all(self) -> None:
        for var in self._vars.values():
            var.set(True)
        self._notify()

    def clear_all(self) -> None:
        for var in self._vars.values():
            var.set(False)
        self._notify()


class ExplainedSelector(ctk.CTkFrame):
    """Seletor segmentado com explicação contextual e atalho para o guia."""

    def __init__(
        self,
        parent,
        label: str,
        values: list[str],
        descriptions: dict[str, str],
        default: str | None = None,
        command=None,
        on_guide=None,
        guide_label: str = "Como funciona?",
    ):
        super().__init__(parent, fg_color=t.SURFACE_ALT, corner_radius=12,
                         border_width=1, border_color=t.BORDER)
        self._descriptions = descriptions
        self._command = command
        self._values = list(values)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(header, text=label, font=t.font(12, "bold"),
                     text_color=t.TEXT, anchor="w").pack(side="left")
        if on_guide:
            ctk.CTkButton(
                header, text="ⓘ  " + guide_label, command=on_guide, height=24,
                corner_radius=8, fg_color=t.PRIMARY_LIGHT, hover_color=t.BORDER,
                text_color=t.PRIMARY, font=t.font(11, "bold"), cursor="hand2",
            ).pack(side="right")

        self.segmented = ctk.CTkSegmentedButton(self, values=values,
                                                command=self._on_change)
        self.segmented.pack(fill="x", padx=14, pady=(8, 0))
        if default in values:
            self.segmented.set(default)

        self.hint = ctk.CTkLabel(self, text="", font=t.font(11), text_color=t.MUTED,
                                 anchor="w", justify="left", wraplength=700)
        self.hint.pack(fill="x", padx=14, pady=(8, 12))
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        self.hint.configure(text=self._descriptions.get(self.segmented.get(), ""))

    def _on_change(self, value: str) -> None:
        self._refresh_hint()
        if self._command:
            self._command(value)

    def get(self) -> str:
        return self.segmented.get()

    def set(self, value: str) -> None:
        if value in self._values:
            self.segmented.set(value)
            self._refresh_hint()


class StatCard(Card):
    def __init__(
        self,
        parent,
        label: str,
        value: str,
        accent: str = t.PRIMARY,
        hint: str | None = None,
    ):
        super().__init__(parent)
        ctk.CTkLabel(self, text=label, font=t.font(12, "bold"), text_color=t.MUTED,
                     anchor="w").pack(fill="x", padx=18, pady=(14, 0))
        self.value_label = ctk.CTkLabel(self, text=value, font=t.font(26, "bold"),
                                        text_color=accent, anchor="w")
        self.value_label.pack(fill="x", padx=18, pady=(2, 4 if hint else 14))
        self._hint_label = None
        if hint:
            self._hint_label = ctk.CTkLabel(
                self, text=hint, font=t.font(11), text_color=t.MUTED, anchor="w"
            )
            self._hint_label.pack(fill="x", padx=18, pady=(0, 12))

    def set(self, value: str, hint: str | None = None) -> None:
        self.value_label.configure(text=value)
        if hint is not None and self._hint_label is not None:
            self._hint_label.configure(text=hint)


def primary_button(parent, text: str, command=None, **kw) -> ctk.CTkButton:
    options = dict(height=40, corner_radius=10, fg_color=t.PRIMARY,
                   hover_color=t.PRIMARY_DARK, text_color=t.WHITE,
                   font=t.font(13, "bold"), cursor="hand2")
    options.update(kw)
    return ctk.CTkButton(parent, text=text, command=command, **options)


def secondary_button(parent, text: str, command=None, **kw) -> ctk.CTkButton:
    options = dict(height=40, corner_radius=10, fg_color=t.WHITE,
                   hover_color=t.PRIMARY_LIGHT, text_color=t.PRIMARY,
                   border_width=1, border_color=t.PRIMARY,
                   font=t.font(13, "bold"), cursor="hand2")
    options.update(kw)
    return ctk.CTkButton(parent, text=text, command=command, **options)


def danger_button(parent, text: str, command=None, **kw) -> ctk.CTkButton:
    options = dict(height=40, corner_radius=10, fg_color=t.WHITE,
                   hover_color=t.DANGER_LIGHT, text_color=t.DANGER,
                   border_width=1, border_color=t.DANGER,
                   font=t.font(13, "bold"), cursor="hand2")
    options.update(kw)
    return ctk.CTkButton(parent, text=text, command=command, **options)


class Badge(ctk.CTkLabel):
    STYLES = {
        "novo": (t.PRIMARY_LIGHT, t.PRIMARY),
        "quente": (t.SUCCESS_LIGHT, t.SUCCESS),
        "bom": (t.WARNING_LIGHT, t.WARNING),
    }

    def __init__(self, parent, status: str):
        bg, fg = self.STYLES.get(status.lower(), (t.BG, t.MUTED))
        super().__init__(parent, text=status.capitalize(), fg_color=bg, text_color=fg,
                         corner_radius=8, font=t.font(11, "bold"), width=84, height=24)
