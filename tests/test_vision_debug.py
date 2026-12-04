"""Overlay de depuração da CV sobre frames reais."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
import pytest

from src.vision import debug
from src.vision.cards import detect_card_slots
from src.vision.minimap import read_minimap

FRAMES = Path(__file__).resolve().parent.parent / "dataset" / "referencia"
COMBATE = "20260802T154032207_card_scan_1.png"
MAPA = "20261122T140345579_map_andar2_inimigo_a_oeste.png"


def load(name: str) -> np.ndarray:
    image = cv2.imread(str(FRAMES / name))
    assert image is not None, f"frame de referência ausente: {name}"
    return image


def test_marca_cada_carta_sem_alterar_o_original():
    frame = load(COMBATE)
    original = frame.copy()
    circles = detect_card_slots(frame).circles

    vis = debug.annotate(frame)

    assert np.array_equal(frame, original)
    assert vis.shape == frame.shape
    assert circles
    for c in circles:
        area = (slice(c.y, c.y + c.h + 1), slice(c.x, c.x + c.w + 1))
        assert not np.array_equal(vis[area], original[area])


def test_marca_o_jogador_no_minimapa():
    frame = load(MAPA)
    minimap = read_minimap(frame)
    assert minimap is not None
    x = minimap.box[0] + minimap.player[0]
    y = minimap.box[1] + minimap.player[1]

    vis = debug.annotate(frame)

    assert not np.array_equal(
        vis[y - 5 : y + 6, x - 5 : x + 6], frame[y - 5 : y + 6, x - 5 : x + 6]
    )


def test_frame_sem_nada_recebe_so_o_cabecalho():
    preto = np.zeros((720, 1280, 3), dtype=np.uint8)

    vis = debug.annotate(preto)

    assert vis[:40].any()
    assert not vis[40:].any()


def rodar_cli(*args: str) -> int:
    with mock.patch.object(sys, "argv", ["debug", *args]):
        return debug.main()


def test_cli_grava_ao_lado_do_frame_com_sufixo(tmp_path, capsys):
    origem = tmp_path / "frame.png"
    cv2.imwrite(str(origem), np.zeros((720, 1280, 3), dtype=np.uint8))

    assert rodar_cli(str(origem)) == 0

    saida = tmp_path / "frame_debug.png"
    assert cv2.imread(str(saida)).any()
    assert not cv2.imread(str(origem)).any()
    assert capsys.readouterr().out.strip() == str(saida)


def test_cli_recusa_arquivo_ilegivel(tmp_path):
    with pytest.raises(SystemExit, match="não consegui ler"):
        rodar_cli(str(tmp_path / "sumiu.png"))
