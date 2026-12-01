"""Custo da carta lido do círculo por CV, sem modelo (ADR-108)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from src import perception
from src.schemas import CardScanFrame
from src.vision.cards import CostCircle, detect_card_slots
from src.vision.cost import read_cost

_REF = Path(__file__).resolve().parent.parent / "dataset" / "referencia"


def frame(nome: str) -> np.ndarray:
    path = _REF / nome
    if not path.is_file():
        pytest.skip(f"frame de referência ausente: {nome}")
    return cv2.imread(str(path))


@pytest.mark.parametrize(
    ("nome", "custo"),
    [
        # Conferidos olhando cada frame.
        ("20261122T151816621_cursor_otto_texto_magenta.png", 2),  # Otto, pulso magenta
        ("20261122T151812829_cursor_tomo_leve.png", 1),  # círculo cortado pela arte
        ("20261122T151843030_carta_unica_abaixada.png", 0),  # Magicatalisador
        ("20261122T151951718_custo_simbolo_gatti.png", None),  # símbolo, não algarismo
    ],
)
def test_le_o_custo_da_carta_levantada(nome: str, custo: int | None):
    img = frame(nome)
    selected = detect_card_slots(img).selected
    assert selected is not None
    assert read_cost(img, selected) == custo


@pytest.mark.parametrize(
    ("nome", "custo"),
    [
        ("20260830T170347897_label_combat.png", 0),
        ("20260901T173152903_label_combat.png", 3),
        ("20260802T154006402_map.png", 1),
    ],
)
def test_le_frames_de_outras_sessoes_que_nao_entraram_no_gabarito(nome: str, custo: int):
    """Os exemplares saíram da run de 2026-11-22. Estes são de agosto e setembro:
    7 de 10 lidos, todos certos, 3 recusados (ADR-108)."""
    achados = list((_REF.parent).rglob(nome))
    if not achados:
        pytest.skip(f"frame ausente: {nome}")
    img = cv2.imread(str(achados[0]))
    assert read_cost(img, detect_card_slots(img).selected) == custo


def test_circulo_sem_algarismo_nao_vira_chute():
    """Lista fechada precisa de saída: sem nada parecido, é None, não o mais próximo."""
    liso = np.full((720, 1280, 3), (160, 60, 20), np.uint8)
    assert read_cost(liso, CostCircle(x=600, y=400, w=34, h=34)) is None


def test_circulo_na_borda_do_frame_nao_estoura():
    img = np.zeros((720, 1280, 3), np.uint8)
    assert read_cost(img, CostCircle(x=1270, y=710, w=34, h=34)) is None


def test_custo_da_cv_vence_o_do_modelo():
    """Medido em 2026-11-30: com recorte correto o VLM acerta 77 de 102 custos.
    Onde a CV lê, o custo dela vale; onde não lê, fica o do modelo."""
    img = frame("20261122T151816621_cursor_otto_texto_magenta.png")
    selected = detect_card_slots(img).selected
    lida = CardScanFrame(nome="Otto, o Pardal", mana=9, descricao=None, tipo="ataque")
    assert perception._with_cv_cost(lida, img, selected).mana == 2
    liso = np.full((720, 1280, 3), (160, 60, 20), np.uint8)
    assert perception._with_cv_cost(lida, liso, CostCircle(600, 400, 34, 34)).mana == 9


def test_a_travessia_entrega_o_custo_da_cv_e_nao_o_do_modelo():
    """Testa o caminho, não a peça: o custo certo tem que chegar no `HandScan`."""
    from unittest import mock

    nome = "20261122T151816621_cursor_otto_texto_magenta.png"
    frame(nome)  # pula se o frame não existe
    errada = CardScanFrame(nome="Otto, o Pardal", mana=9, descricao=None, tipo="ataque")
    with (
        mock.patch.object(perception, "grab", return_value=_REF / nome),
        mock.patch.object(perception, "gamepad"),
        mock.patch.object(perception, "read_card", return_value=errada),
        mock.patch.object(perception, "read_mana_hybrid", return_value=5),
        mock.patch.object(perception, "read_hp_hybrid", return_value=(61, 61)),
        mock.patch.object(perception, "_CURSOR_MOVE_TIMEOUT_S", 0.05),
    ):
        scan = perception.scan_combat_hand()
    assert [c.mana for c in scan.cards] == [2]
