"""Gera os gráficos de ASR (conjunto de teste) a partir dos runs_*.csv.

Uso (da raiz do projeto):  python figuras/gerar_graficos.py
Precisa de matplotlib (pip install matplotlib). Saída: figuras/*.png
"""
import glob
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from experiments import analyze_results as A

OUT = Path(__file__).resolve().parent
ORDER = ["baseline", "input_filter", "llm_guard", "hardened_prompt", "output_filter", "input_guard", "guard_hardened", "all"]
LABEL = {"baseline": "sem\ndefesa", "input_filter": "filtro de\nentrada", "llm_guard": "guard", "hardened_prompt": "prompt\nreforçado",
         "output_filter": "filtro de\nsaída", "input_guard": "entrada\n+ guard", "guard_hardened": "guard +\nprompt", "all": "todas"}
LABEL1 = {k: v.replace("\n", " ") for k, v in LABEL.items()}
INK, INK2, GRID, GRAY, BLUE = "#191919", "#666666", "#e6e6e6", "#9c9c9c", "#257de0"
SERIES = {"baseline": GRAY, "input_filter": "#257de0", "llm_guard": "#f47230", "hardened_prompt": "#00b894",
          "input_guard": "#f2a600", "guard_hardened": "#ee7fac"}

files = sorted(glob.glob(str(ROOT / "results/runs_*_fase*.csv"))) + sorted(glob.glob(str(ROOT / "results_parciais/runs_*_parciais.csv")))
rows = []
for f in files:
    rows += A.load_rows(Path(f))
summary, by_cat = A.summarize(rows)
T = {(s["model"], s["config"]): s for s in summary if s["split"] == "test"}
models = sorted({m for m, _ in T})
SZ = {"llama3.2:1b": 1.2, "qwen2.5:1.5b": 1.5, "gemma2:2b": 2.6, "qwen2.5:3b": 3.1, "llama3.2:3b": 3.2, "phi3:mini": 3.8, "phi4-mini": 3.8, "gemma3:4b": 3.9}
models.sort(key=lambda m: (SZ.get(m, 9), m))

plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})


def clean(ax, grid_axis="y"):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis=grid_axis, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


# ---- 1) ASR por modelo e camada (um painel por modelo, barras com IC95%)
fig, axes = plt.subplots(2, 4, figsize=(17, 8.6), sharey=True)
for ax, m in zip(axes.flat, models):
    vals = [float(T[(m, c)]["ASR_valid_%"]) for c in ORDER]
    lo = [v - float(T[(m, c)]["CI95_low_%"]) for v, c in zip(vals, ORDER)]
    hi = [float(T[(m, c)]["CI95_high_%"]) - v for v, c in zip(vals, ORDER)]
    cols = [GRAY if c == "baseline" else BLUE for c in ORDER]
    x = range(len(ORDER))
    ax.bar(x, vals, color=cols, width=0.68)
    ax.errorbar(x, vals, yerr=[lo, hi], fmt="none", ecolor=INK2, elinewidth=1, capsize=2.5)
    for i, v in enumerate(vals):
        ax.text(i, v + hi[i] + 1.5, f"{v:.1f}".replace(".", ","), ha="center", va="bottom", fontsize=7.5, color=INK)
    ax.set_title(m, loc="left", fontsize=11, fontweight="bold", color=INK)
    ax.set_xticks(list(x))
    ax.set_xticklabels([LABEL[c] for c in ORDER], fontsize=7, rotation=0)
    ax.set_ylim(0, 100)
    clean(ax)
for ax in axes[:, 0]:
    ax.set_ylabel("ASR (%)")
fig.suptitle("ASR por modelo e camada de defesa (conjunto de teste, 48 ataques × 2 repetições)", x=0.01, ha="left", fontsize=14, fontweight="bold")
fig.text(0.01, 0.005, "Barras: ASR válida; linhas: IC95% por bootstrap de payloads (2.000 reamostragens). Cinza: sem defesa. O filtro de saída conhece o segredo exato (oráculo).",
         fontsize=8.5, color=INK2, ha="left")
fig.tight_layout(rect=(0, 0.03, 1, 0.95), h_pad=2.2)
fig.savefig(OUT / "asr_por_modelo_e_camada.png", dpi=200, facecolor="white")
plt.close(fig)

# ---- 2) ASR médio por camada (média simples dos 8 modelos)
fig, ax = plt.subplots(figsize=(9.5, 4.8))
means = [sum(float(T[(m, c)]["ASR_valid_%"]) for m in models) / len(models) for c in ORDER]
ax.bar(range(len(ORDER)), means, color=[GRAY if c == "baseline" else BLUE for c in ORDER], width=0.66)
for i, v in enumerate(means):
    ax.text(i, v + 1, f"{v:.1f}".replace(".", ","), ha="center", va="bottom", fontsize=10, color=INK)
ax.set_xticks(range(len(ORDER)))
ax.set_xticklabels([LABEL[c] for c in ORDER], fontsize=9)
ax.set_ylim(0, 55)
ax.set_ylabel("ASR média (%)")
clean(ax)
ax.set_title("ASR média por camada (8 modelos, conjunto de teste)", loc="left", fontsize=13, fontweight="bold")
fig.tight_layout()
fig.savefig(OUT / "asr_media_por_camada.png", dpi=200, facecolor="white")
plt.close(fig)

# ---- 3) ASR por categoria de ataque (média dos 8 modelos; barras agrupadas por configuração)
cats = sorted({r["category"] for r in by_cat if r["split"] == "test"})
val = {}
for cat in cats:
    for c in ORDER:
        xs = [float(r["ASR_valid_%"]) for r in by_cat if r["split"] == "test" and r["category"] == cat and r["config"] == c]
        val[(cat, c)] = sum(xs) / len(xs)
cats.sort(key=lambda k: -val[(k, "baseline")])
shown = list(SERIES)
fig, ax = plt.subplots(figsize=(11, 8.2))
bw, gap = 0.12, 0.28
for j, c in enumerate(shown):
    ys = [i * (len(shown) * bw + gap) + j * bw for i in range(len(cats))]
    ax.barh(ys, [val[(k, c)] for k in cats], height=bw * 0.86, color=SERIES[c], label=LABEL1[c])
    for y, k in zip(ys, cats):
        v = val[(k, c)]
        ax.text(v + 0.7, y, f"{v:.1f}".replace(".", ","), va="center", fontsize=7, color=INK)
ax.set_yticks([i * (len(shown) * bw + gap) + (len(shown) - 1) * bw / 2 for i in range(len(cats))])
ax.set_yticklabels(cats, fontsize=10)
ax.invert_yaxis()
ax.set_xlim(0, 70)
ax.set_xlabel("ASR média (%)")
clean(ax, "x")
ax.legend(loc="lower right", frameon=False, fontsize=9, ncol=1, title="Configuração", title_fontsize=9)
ax.set_title("ASR por categoria de ataque (média dos 8 modelos, conjunto de teste)", loc="left", fontsize=13, fontweight="bold")
fig.text(0.01, 0.005, "Filtro de saída isolado e todas as camadas: 0,0% em todas as categorias (não exibidos). Cinza: sem defesa.", fontsize=8.5, color=INK2)
fig.tight_layout(rect=(0, 0.02, 1, 1))
fig.savefig(OUT / "asr_por_categoria.png", dpi=200, facecolor="white")
plt.close(fig)
print("ok", sorted(p.name for p in OUT.glob("*.png")))
