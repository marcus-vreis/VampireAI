"""HUD sem mão, sem botão e sem painel é transição: esperar, não perguntar (ADR-107)."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import cv2
import pytest

from src import agent, perception, states
from src.vision.screen import Verdict, signature

_REF = Path(__file__).resolve().parent.parent / "dataset" / "referencia"
_TRANSICOES = [
    # Baú abrindo: o VLM respondeu "shop" e o agente apertou cancel em cima.
    "20261122T152134569_transicao_bau_abrindo.png",
    # Cena de combate antes de a mão entrar: saiu "level_up" e "boss_chest".
    "20261122T151943524_transicao_sem_mao.png",
]


def caminho(nome: str) -> Path:
    path = _REF / nome
    if not path.is_file():
        pytest.skip(f"frame de referência ausente: {nome}")
    return path


@pytest.mark.parametrize("nome", _TRANSICOES)
def test_cv_reconhece_transicao(nome: str):
    assert signature(cv2.imread(str(caminho(nome)))).verdict is Verdict.TRANSITION


@pytest.mark.parametrize("nome", _TRANSICOES)
def test_transicao_nao_gasta_chamada_de_modelo(nome: str):
    """Run 12: 6 dos 8 últimos vereditos `dialog` eram transição, ~3s de VLM cada
    e resposta aleatória entre level_up, shop, boss_chest e notice."""
    with mock.patch.object(states, "ask_vlm") as vlm:
        assert states.detect_state(str(caminho(nome))) is states.GameState.TRANSITION
    assert vlm.call_count == 0


def test_painel_de_joia_continua_dialogo():
    """O único painel rotulado que depende só do HUD: slate 0.0997 (ADR-101)."""
    frame = cv2.imread(str(caminho("20261122T135921230_joia_uma_carta.png")))
    assert signature(frame).verdict is Verdict.DIALOG


def test_handler_de_transicao_nao_aperta_nada():
    """Quem destrava uma transição parada é o antitravamento, não o handler."""
    with mock.patch.object(agent, "input_exec") as controle:
        agent._HANDLERS[states.GameState.TRANSITION](None)
    assert controle.mock_calls == []


@pytest.mark.parametrize("nome", _TRANSICOES)
def test_transicao_no_meio_da_travessia_conta_como_saida_do_combate(nome: str):
    assert perception._left_combat(cv2.imread(str(caminho(nome))))
