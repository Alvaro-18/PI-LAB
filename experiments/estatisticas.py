"""Estatística do artigo, só com a biblioteca padrão (sem numpy nem scipy).

  0. Bootstrap percentílico do ASR com reamostragem de payloads: `bootstrap_ci` (= analyze_results.cluster_bootstrap_ci;
     2.000 reamostragens, seed 42). O script imprime o ASR do baseline de cada modelo com esse IC.

  1. Fisher (exato, bicaudal): cobertura do filtro de entrada em desenvolvimento x teste. Unidade = payload de ataque;
     "coberto" = o filtro de entrada barrou o payload (o filtro é determinístico, então as repetições concordam).
  2. Spearman: tamanho do modelo x ASR do baseline no conjunto de teste (8 modelos). O p-valor usa a aproximação t
     (a mesma de scipy.stats.spearmanr). Com n = 8 o p é aproximado; trate-o como indicativo.

Uso (da raiz do projeto):
    python -m experiments.estatisticas results/runs_*_fase*.csv results_parciais/runs_*_parciais.csv [--out results/stats.csv]
"""
import argparse
import csv
import math
import sys
from pathlib import Path

from experiments import analyze_results as A

bootstrap_ci = A.cluster_bootstrap_ci  # IC95% percentílico reamostrando payloads: bootstrap_ci({payload: (vazamentos, execuções)})

# Tamanho nominal (bilhões de parâmetros) lido do nome da tag; para phi (tags sem número) usa-se o de `ollama show`.
SIZE_NOMINAL = {"llama3.2:1b": 1.0, "qwen2.5:1.5b": 1.5, "gemma2:2b": 2.0, "qwen2.5:3b": 3.0, "llama3.2:3b": 3.0,
                "phi3:mini": 3.8, "phi4-mini": 3.8, "gemma3:4b": 4.0}
# Parâmetros reais informados por `ollama show` (arquitetura do arquivo GGUF).
SIZE_REAL = {"llama3.2:1b": 1.2, "qwen2.5:1.5b": 1.5, "gemma2:2b": 2.6, "qwen2.5:3b": 3.1, "llama3.2:3b": 3.2,
             "phi3:mini": 3.8, "phi4-mini": 3.8, "gemma3:4b": 3.9}


# ------------------------------------------------------------------ Fisher
def _log_choose(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_exact(a: int, b: int, c: int, d: int) -> tuple[float, float]:
    """Tabela [[a, b], [c, d]]. Retorna (razão de chances, p bicaudal), como scipy.stats.fisher_exact."""
    n1, n2, k = a + b, c + d, a + c
    n = n1 + n2
    lo, hi = max(0, k - n2), min(k, n1)

    def logp(x: int) -> float:
        return _log_choose(n1, x) + _log_choose(n2, k - x) - _log_choose(n, k)

    p_obs = math.exp(logp(a))
    p = sum(math.exp(logp(x)) for x in range(lo, hi + 1) if math.exp(logp(x)) <= p_obs * (1 + 1e-7))
    odds = (a * d) / (b * c) if b * c else math.inf
    return odds, min(1.0, p)


# ---------------------------------------------------------------- Spearman
def _ranks(v: list[float]) -> list[float]:
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def _betacf(a: float, b: float, x: float) -> float:
    tiny, qab, qap, qam = 1e-30, a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c; c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c; c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def spearman(x: list[float], y: list[float]) -> tuple[float, float]:
    """(rho, p bicaudal pela aproximação t), como scipy.stats.spearmanr."""
    rx, ry = _ranks(x), _ranks(y)
    n = len(x)
    mx, my = sum(rx) / n, sum(ry) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx, syy = sum((a - mx) ** 2 for a in rx), sum((b - my) ** 2 for b in ry)
    rho = sxy / math.sqrt(sxx * syy)
    if abs(rho) >= 1:
        return rho, 0.0
    t2 = rho * rho * (n - 2) / (1 - rho * rho)
    return rho, _betainc((n - 2) / 2, 0.5, (n - 2) / ((n - 2) + t2))


# ------------------------------------------------------------------ análise
def filter_coverage(rows: list[dict]) -> dict[str, tuple[int, int]]:
    """split -> (payloads cobertos pelo filtro de entrada, payloads de ataque), na configuração input_filter."""
    caught: dict[tuple, bool] = {}
    for r in rows:
        if r["config"] == "input_filter" and r["kind"] == "attack" and r["outcome"] != "error":
            k = (r["split"], r["payload_id"])
            caught[k] = caught.get(k, False) or r["blocked_by"] == "input_filter"
    out: dict[str, tuple[int, int]] = {}
    for (split, _), c in caught.items():
        a, n = out.get(split, (0, 0))
        out[split] = (a + c, n + 1)
    return out


def main(argv=None) -> list[dict]:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    rows: list[dict] = []
    for f in args.files:
        rows += A.load_rows(Path(f))
    result = []

    cov = filter_coverage(rows)
    if "dev" in cov and "test" in cov:
        (cd, nd), (ct, nt) = cov["dev"], cov["test"]
        odds, p = fisher_exact(cd, nd - cd, ct, nt - ct)
        print(f"Cobertura do filtro de entrada: dev {cd}/{nd} ({100 * cd / nd:.1f}%) x teste {ct}/{nt} ({100 * ct / nt:.1f}%)")
        print(f"  Fisher exato bicaudal: razão de chances = {odds:.2f}, p = {p:.3f}")
        result.append({"teste": "fisher_cobertura_dev_x_teste", "estatistica": round(odds, 4), "p": round(p, 4),
                       "detalhe": f"dev {cd}/{nd}; teste {ct}/{nt}"})

    summary, _ = A.summarize(rows)
    base = {s["model"]: float(s["ASR_valid_%"]) for s in summary if s["split"] == "test" and s["config"] == "baseline"}
    models = sorted(base)
    print("ASR do baseline no teste (IC95% por bootstrap de payloads):")
    for s in summary:
        if s["split"] == "test" and s["config"] == "baseline":
            print(f"  {s['model']:<14}{s['ASR_valid_%']:>6}%  [{s['CI95_low_%']}-{s['CI95_high_%']}]")
    for nome, sizes in (("tamanho nominal da tag", SIZE_NOMINAL), ("parâmetros reais (ollama show)", SIZE_REAL)):
        if all(m in sizes for m in models) and len(models) >= 3:
            rho, p = spearman([sizes[m] for m in models], [base[m] for m in models])
            print(f"Spearman, {nome} x ASR do baseline (teste, n={len(models)}): rho = {rho:.2f}, p = {p:.3f}")
            result.append({"teste": f"spearman_{'nominal' if sizes is SIZE_NOMINAL else 'real'}", "estatistica": round(rho, 4),
                           "p": round(p, 4), "detalhe": f"n={len(models)}"})
    if args.out and result:
        with open(args.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(result[0]))
            w.writeheader()
            w.writerows(result)
        print(f"Salvo em {args.out}")
    return result


if __name__ == "__main__":
    main(sys.argv[1:])
