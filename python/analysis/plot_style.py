"""Gaya standar seluruh grafik hasil (warna, angka, sumbu, dan ukuran)."""
from __future__ import annotations

import math

import matplotlib as mpl
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np

# Palet buta warna (Okabe-Ito): satu warna per konfigurasi, dipakai di semua plot.
COLORS = {
    "B0": "#4D4D4D",   # P0A0
    "B1a": "#0072B2",  # P1A0
    "B1b": "#D55E00",  # P0A1
    "B2": "#009E73",   # P1A1
}
LINESTYLES = {"B0": "-", "B1a": "--", "B1b": "-.", "B2": ":"}
MARKERS = {"B0": "o", "B1a": "s", "B1b": "^", "B2": "D"}
ORDER = ["B0", "B1a", "B1b", "B2"]
DISPLAY = {
    "B0": r"$\mathrm{P}_0\mathrm{A}_0$",
    "B1a": r"$\mathrm{P}_1\mathrm{A}_0$",
    "B1b": r"$\mathrm{P}_0\mathrm{A}_1$",
    "B2": r"$\mathrm{P}_1\mathrm{A}_1$",
}
SCEN_DISPLAY = {"M1": "Stabil", "M2": "Penurunan"}
DPI = 300


def apply_style():
    """Pasang rcParams standar; idempoten."""
    mpl.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.titlesize": 10,
        "axes.labelsize": 9,
        "xtick.labelsize": 8,
        "ytick.labelsize": 8,
        "legend.fontsize": 7.5,
        "figure.titlesize": 10,
        "axes.edgecolor": "#333333",
        "axes.linewidth": 0.6,
        "axes.labelcolor": "#222222",
        "text.color": "#222222",
        "xtick.color": "#333333",
        "ytick.color": "#333333",
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 3,
        "ytick.major.size": 3,
        "axes.grid": True,
        "grid.color": "#d9d9d9",
        "grid.linestyle": "-",
        "grid.linewidth": 0.5,
        "grid.alpha": 0.6,
        "legend.frameon": True,
        "legend.framealpha": 0.92,
        "legend.edgecolor": "#cccccc",
        "legend.borderpad": 0.4,
        "savefig.dpi": DPI,
        "figure.dpi": DPI,
    })


def _num_id(v: float, nd: int | None = None) -> str:
    """Format angka gaya Indonesia: titik ribuan, koma desimal."""
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return ""
    if nd is None:
        s = f"{v:,.2f}".rstrip("0").rstrip(".")
    else:
        s = f"{v:,.{nd}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def id_formatter(nd: int | None = None):
    return mticker.FuncFormatter(lambda x, _pos: _num_id(x, nd))


def apply_axis(ax, *, xlog=False, ylog=False, xticks=None, yticks=None,
               xlim=None, ylim=None, xlabel=None, ylabel=None,
               x_nd=None, y_nd=None, grid_axis="both", format_x=True, format_y=True):
    if xlog:
        ax.set_xscale("log")
    if ylog:
        ax.set_yscale("log")
    if xlim is not None:
        ax.set_xlim(*xlim)
    if ylim is not None:
        ax.set_ylim(*ylim)
    if xticks is not None:
        ax.set_xticks(xticks)
    if yticks is not None:
        ax.set_yticks(yticks)
    if xlabel is not None:
        ax.set_xlabel(xlabel)
    if ylabel is not None:
        ax.set_ylabel(ylabel)
    if grid_axis in ("both", "x", "y"):
        ax.grid(True, axis=grid_axis, alpha=0.6)
    if format_x:
        ax.xaxis.set_major_formatter(id_formatter(x_nd))
    if format_y:
        ax.yaxis.set_major_formatter(id_formatter(y_nd))
    if ylog:
        ax.yaxis.set_minor_locator(mticker.NullLocator())
        ax.yaxis.set_minor_formatter(mticker.NullFormatter())
    if xlog:
        ax.xaxis.set_minor_locator(mticker.NullLocator())
        ax.xaxis.set_minor_formatter(mticker.NullFormatter())
    return ax
