"""O guarda do conftest enxerga um dataset incompleto."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import conftest
from tests.conftest import DATASET, dataset_problem


def _monta(raiz: Path, *, png: bool = True, labels: bool = True) -> Path:
    (raiz / "referencia").mkdir(parents=True)
    if png:
        (raiz / "referencia" / "a.png").write_bytes(b"x")
    if labels:
        (raiz / "labels.jsonl").write_text("{}\n", encoding="utf-8")
    return raiz


def test_dataset_do_repo_esta_completo():
    assert dataset_problem(DATASET) is None


def test_dataset_completo_nao_reclama(tmp_path: Path):
    assert dataset_problem(_monta(tmp_path / "ds")) is None


def test_pasta_inexistente_e_apontada(tmp_path: Path):
    assert "pasta ausente" in dataset_problem(tmp_path / "nada")


def test_referencia_sem_png_e_apontada(tmp_path: Path):
    assert "nenhum PNG" in dataset_problem(_monta(tmp_path / "ds", png=False))


def test_labels_ausente_e_apontado(tmp_path: Path):
    assert "labels.jsonl" in dataset_problem(_monta(tmp_path / "ds", labels=False))


def test_sessao_sem_dataset_aborta_com_mensagem_clara(tmp_path: Path, monkeypatch):
    """O hook levanta erro de uso (nao skip) apontando o que falta."""
    monkeypatch.setattr(conftest, "DATASET", tmp_path / "nada")
    with pytest.raises(pytest.UsageError, match="dataset/ incompleto.*pasta ausente"):
        conftest.pytest_sessionstart(None)


def test_sessao_com_dataset_completo_segue(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(conftest, "DATASET", _monta(tmp_path / "ds"))
    conftest.pytest_sessionstart(None)
