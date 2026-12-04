"""Regressao de percepcao sobre os frames rotulados de `dataset/labels.jsonl`.

Roda a CV pura (sem mana/HP/custos, que dependem do livro de glifos em disco e
do OCR) contra cada rotulo e compara com o gabarito humano. Os pisos abaixo sao
o que a CV acerta HOJE, medido em 2026-12-04: o teste e uma catraca. Se a CV
melhorar, suba o piso no mesmo commit; se cair, o teste quebra. Nunca baixe um
piso para fazer passar (CLAUDE.md).

Nao e acuracia: n e pequeno (ver `python -m src.label --summary`). Detecta
regressao, nao prova qualidade.
"""

from __future__ import annotations

import collections
import json
from pathlib import Path

import cv2
import pytest

from src import label
from src.vision.cards import detect_card_slots
from src.vision.minimap import read_minimap
from src.vision.screen import signature

_DATASET = Path(__file__).resolve().parent.parent / "dataset"
# Campos que dependem do livro de glifos no disco: fora desta catraca.
_FORA = {"costs", "mana", "hp"}

# estado -> (acertos minimos do veredito, total esperado)
_PISO_VEREDITO = {
    "map": (10, 10),
    "combat": (12, 13),
    "level_up": (8, 8),
    "boss_chest": (2, 2),
    "chest": (1, 1),
    "chest_card_target": (2, 2),
    "game_over": (1, 1),
    "menu": (0, 2),  # os 2 rotulos menu sao o mapa: rotulo errado (docs/status.md)
}

# (estado, campo) -> (acertos minimos, total esperado)
_PISO_CAMPO = {
    # mao e cursor: 3 e 6 rotulos errados; o resto e "FREE", Phiera e o caso ambiguo
    # de hidden_idx. Analise frame a frame em docs/status.md (sessao 2026-12-04).
    ("combat", "hand_size"): (6, 13),
    ("combat", "cursor"): (5, 12),
    ("map", "facing"): (8, 8),
    ("map", "enemies"): (7, 8),
    ("map", "boss"): (8, 8),
    ("level_up", "offered"): (4, 4),
    ("level_up", "cursor"): (4, 4),
    ("boss_chest", "offered"): (2, 2),
    ("boss_chest", "cursor"): (2, 2),
    ("chest", "offered"): (1, 1),
    ("chest", "cursor"): (1, 1),
    ("chest_card_target", "offered"): (2, 2),
    ("chest_card_target", "cursor"): (2, 2),
}


def _observa(frame) -> dict:
    slots = detect_card_slots(frame)
    return {
        "cv_verdict": signature(frame).verdict.value,
        "cv_hand_size": slots.hand_size,
        "cv_cursor": slots.selected_idx,
        **label._observed_choice(frame),
        **label._observed_minimap(read_minimap(frame)),
    }


@pytest.fixture(scope="module")
def medicao() -> tuple[dict, dict]:
    linhas = (_DATASET / "labels.jsonl").read_text(encoding="utf-8").splitlines()
    veredito: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    campos: dict[tuple[str, str], list[int]] = collections.defaultdict(lambda: [0, 0])
    for linha in filter(str.strip, linhas):
        rec = json.loads(linha)
        frame = cv2.imread(str(_DATASET / rec["file"]))
        assert frame is not None, f"frame do rotulo ausente: {rec['file']}"
        obs = _observa(frame)
        estado = rec["state"]
        veredito[estado][1] += 1
        veredito[estado][0] += label._verdict_agrees(estado, obs["cv_verdict"])
        for p in label._PERGUNTAS.get(estado, ()):
            if p.campo in _FORA or not label._sabe(rec, p.campo):
                continue
            campos[(estado, p.campo)][1] += 1
            campos[(estado, p.campo)][0] += rec.get(p.campo) == obs[p.cv]
    return veredito, campos


def test_todo_rotulo_tem_frame_no_dataset():
    for linha in (_DATASET / "labels.jsonl").read_text(encoding="utf-8").splitlines():
        if linha.strip():
            assert (_DATASET / json.loads(linha)["file"]).is_file(), linha[:80]


@pytest.mark.parametrize("estado", sorted(_PISO_VEREDITO))
def test_veredito_da_cv_nao_regride(medicao, estado: str):
    piso, total = _PISO_VEREDITO[estado]
    acertos, n = medicao[0][estado]
    assert n >= total, f"{estado}: rotulos sumiram ({n} < {total})"
    assert acertos >= piso, f"{estado}: veredito {acertos}/{n}, piso {piso}"


@pytest.mark.parametrize(("estado", "campo"), sorted(_PISO_CAMPO))
def test_campo_da_cv_nao_regride(medicao, estado: str, campo: str):
    piso, total = _PISO_CAMPO[(estado, campo)]
    acertos, n = medicao[1][(estado, campo)]
    assert n >= total, f"{estado}.{campo}: gabaritos sumiram ({n} < {total})"
    assert acertos >= piso, f"{estado}.{campo}: {acertos}/{n}, piso {piso}"


def test_pisos_cobrem_todos_os_estados_rotulados(medicao):
    """Estado novo no dataset sem piso aqui passaria despercebido."""
    assert set(medicao[0]) <= set(_PISO_VEREDITO), set(medicao[0]) - set(_PISO_VEREDITO)
    assert set(medicao[1]) <= set(_PISO_CAMPO), set(medicao[1]) - set(_PISO_CAMPO)
