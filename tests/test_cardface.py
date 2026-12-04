"""Identidade da carta pela arte, tolerante à inclinação do leque (ADR-109)."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import cv2
import numpy as np
import pytest

from src import perception
from src.carddb import CardDB, CardRecord, hash_distance, perceptual_hash
from src.schemas import CardScanFrame
from src.vision.cardface import MIN_SIMILARITY, face_patch, face_similarity
from src.vision.cards import CostCircle, detect_card_slots

_REF = Path(__file__).resolve().parent.parent / "dataset" / "referencia"

VARINHA_ESQ = "20261122T151819518_face_varinha_esquerda.png"  # círculo em x=277, ~+14 graus
VARINHA_DIR = "20261122T152029168_face_varinha_direita.png"  # x=805, ~-15 graus
MAGI_MEIO = "20261122T151843030_carta_unica_abaixada.png"  # x=470
MAGI_DIR = "20261122T151921060_face_magicatalisador_direita.png"  # x=806
DUPLICADOR = "20261122T151812339_face_duplicador_direita.png"  # x=805, amarela como a Magi
OTTO = "20261122T151816621_cursor_otto_texto_magenta.png"
TOMO = "20261122T151812829_cursor_tomo_leve.png"


def raised(nome: str) -> tuple[np.ndarray, np.ndarray]:
    """(recorte da carta levantada, patch da arte) de um frame de referência."""
    path = _REF / nome
    if not path.is_file():
        pytest.skip(f"frame de referência ausente: {nome}")
    img = cv2.imread(str(path))
    selected = detect_card_slots(img).selected
    assert selected is not None, nome
    return perception._crop_card(img, selected), face_patch(img, selected)


@pytest.mark.parametrize(("a", "b"), [(VARINHA_ESQ, VARINHA_DIR), (MAGI_MEIO, MAGI_DIR)])
def test_mesma_carta_em_pontas_opostas_do_leque_e_reconhecida(a: str, b: str):
    """Run 12: o dHash do recorte inteiro pedia 36 leituras ao VLM para 12 cartas,
    porque a mesma carta inclinada para o outro lado fica a mais de 60 bits."""
    (crop_a, face_a), (crop_b, face_b) = raised(a), raised(b)
    assert hash_distance(perceptual_hash(crop_a), perceptual_hash(crop_b)) > 60, "o defeito"
    assert face_similarity(face_a, face_b) >= MIN_SIMILARITY


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (MAGI_DIR, DUPLICADOR),
        (MAGI_MEIO, DUPLICADOR),
        (OTTO, TOMO),
        (VARINHA_DIR, OTTO),
        (TOMO, MAGI_MEIO),
    ],
)
def test_cartas_diferentes_nao_se_confundem(a: str, b: str):
    """Magicatalisador e Duplicador são amarelas e o dHash as confundia (3 em 179)."""
    assert face_similarity(raised(a)[1], raised(b)[1]) < MIN_SIMILARITY


def test_patch_na_borda_do_frame_nao_estoura():
    liso = np.full((720, 1280, 3), (40, 40, 40), np.uint8)
    for circle in (CostCircle(2, 2, 34, 34), CostCircle(1240, 690, 34, 34)):
        patch = face_patch(liso, circle)
        assert patch.ndim == 3 and patch.size > 0
        assert face_similarity(patch, patch) == 0.0, "patch liso não identifica carta nenhuma"


def test_cache_por_arte_persiste_entre_instancias(tmp_path):
    path = tmp_path / "cards.json"
    _, face = raised(VARINHA_ESQ)
    CardDB(path).remember_face(face, CardRecord("Varinha Mágica", 0, None, "ataque"))
    hit = CardDB(path).lookup_face(raised(VARINHA_DIR)[1])
    assert hit is not None and hit.nome == "Varinha Mágica"
    assert CardDB(path).lookup_face(raised(OTTO)[1]) is None


def test_cache_antigo_so_de_hashes_ainda_carrega(tmp_path):
    path = tmp_path / "cards.json"
    antigo = '{"00ff": {"nome": "X", "mana": 1, "descricao": null, "tipo": "ataque"}}'
    path.write_text(antigo, encoding="utf-8")
    assert len(CardDB(path)) == 1


def test_a_segunda_leitura_da_carta_inclinada_nao_chama_o_modelo(tmp_path):
    """O caminho: `read_card` com o patch da arte acerta o cache sem ir ao VLM."""
    db = CardDB(tmp_path / "cards.json")
    lida = {"nome": "Varinha Mágica", "mana": 0, "descricao": "Cause 102.", "tipo": "ataque"}
    (crop_a, face_a), (crop_b, face_b) = raised(VARINHA_ESQ), raised(VARINHA_DIR)
    with mock.patch.object(perception, "ask_vlm", return_value=lida) as vlm:
        primeira = perception.read_card(crop_a, db, face=face_a)
        segunda = perception.read_card(crop_b, db, face=face_b)
    assert vlm.call_count == 1
    assert isinstance(primeira, CardScanFrame) and segunda.nome == "Varinha Mágica"
