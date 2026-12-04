"""Falha cedo e com mensagem clara quando `dataset/` nao esta no checkout.

Sem ele, ~170 testes se pulam em silencio e outros 7 quebram com `imread` devolvendo
None. Resultado: a suite parece verde (ou vermelha sem explicacao) e a regressao
de percepcao deixa de existir. O dataset e versionado de proposito (CLAUDE.md).
"""

from __future__ import annotations

from pathlib import Path

import pytest

DATASET = Path(__file__).resolve().parent.parent / "dataset"
MIN_REFERENCIAS = 1


def dataset_problem(root: Path) -> str | None:
    """Descreve o que falta em `root` (a pasta `dataset/`), ou None se estiver ok."""
    ref = root / "referencia"
    if not ref.is_dir():
        return f"pasta ausente: {ref}"
    if len(list(ref.glob("*.png"))) < MIN_REFERENCIAS:
        return f"nenhum PNG em {ref}"
    if not (root / "labels.jsonl").is_file():
        return f"arquivo ausente: {root / 'labels.jsonl'}"
    return None


def pytest_sessionstart(session: pytest.Session) -> None:
    problema = dataset_problem(DATASET)
    if problema:
        raise pytest.UsageError(
            f"dataset/ incompleto ({problema}). Os testes de percepcao dependem dele e "
            "sem ele seriam pulados em silencio. Restaure com `git checkout -- dataset` "
            "ou refaca o clone sem sparse-checkout."
        )
