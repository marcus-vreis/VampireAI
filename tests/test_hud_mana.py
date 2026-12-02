"""Leitura de mana: livro de glifos primeiro, OCR enquanto o glifo é novo.

O OCR é substituído para o resultado não depender de haver Tesseract instalado.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import cv2
import numpy as np
import pytest

from src.vision import hud
from src.vision.digits import GlyphBook

# Frame conferido olhando a imagem: o orbe mostra 4.
REFERENCE = Path(__file__).resolve().parent.parent / (
    "dataset/referencia/20260802T154240385_combat_initial.png"
)


@pytest.fixture
def frame():
    image = cv2.imread(str(REFERENCE))
    assert image is not None, f"frame de referência ausente: {REFERENCE.name}"
    return image


@pytest.fixture
def book(tmp_path):
    return GlyphBook(tmp_path / "glyphs.json")


def test_depois_de_duas_leituras_o_livro_dispensa_o_ocr(frame, book):
    with mock.patch.object(hud, "_ocr_digits", return_value="4") as ocr:
        leituras = [hud.read_mana(frame, book) for _ in range(3)]

    assert leituras == [4, 4, 4]
    assert ocr.call_count == 2


def test_o_aprendizado_sobrevive_ao_reinicio(frame, book):
    with mock.patch.object(hud, "_ocr_digits", return_value="4"):
        hud.read_mana(frame, book)
        hud.read_mana(frame, book)

    with mock.patch.object(hud, "_ocr_digits", return_value=""):
        assert hud.read_mana(frame, GlyphBook(book.path)) == 4


def test_ilegivel_devolve_none_e_nao_ensina_nada(frame, book):
    with mock.patch.object(hud, "_ocr_digits", return_value=""):
        assert hud.read_mana(frame, book) is None

    assert not book.path.exists()


def test_ocr_com_mais_algarismos_que_o_orbe_nao_contamina_o_livro(frame, book):
    """Segmentação (1 glifo) e leitura (2 algarismos) discordam."""
    with mock.patch.object(hud, "_ocr_digits", return_value="44"):
        assert hud.read_mana(frame, book) == 44

    assert len(book) == 0
    assert not book.path.exists()


def test_frame_menor_que_o_hud_nao_tem_algarismos():
    pequeno = np.zeros((100, 100, 3), dtype=np.uint8)

    assert hud.orb_glyphs(pequeno) == []
    assert hud.heart_rows(pequeno) == []
