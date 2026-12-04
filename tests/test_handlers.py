"""Handlers de uma linha: cada estado aperta o botao certo e so ele."""

from __future__ import annotations

from unittest import mock

import pytest

from src import agent
from src.memory import Memory
from src.states import GameState

# estado -> (handler, botao esperado). Os botoes sao a unica coisa que o handler
# decide; trocar X por quadrado num deles saca dinheiro ou fecha o que nao devia.
_UM_BOTAO = [
    (GameState.STAGE_COMPLETE, agent.handle_stage_complete, "walk_forward"),
    (GameState.GAME_COMPLETE, agent.handle_game_complete, "confirm"),
    (GameState.TITLE, agent.handle_title, "confirm"),
    (GameState.MENU, agent.handle_menu, "cancel"),
    (GameState.DECK, agent.handle_deck, "cancel"),
]
_BOTOES = ("confirm", "cancel", "walk_forward")


@pytest.mark.parametrize(("estado", "handler", "botao"), _UM_BOTAO)
def test_handler_aperta_so_o_botao_esperado(estado, handler, botao):
    with mock.patch.object(agent, "input_exec") as exec_:
        handler(None)
    for nome in _BOTOES:
        esperado = 1 if nome == botao else 0
        assert getattr(exec_, nome).call_count == esperado, f"{estado.value}: {nome}"


@pytest.mark.parametrize(("estado", "handler", "botao"), _UM_BOTAO)
def test_estado_aponta_para_o_handler(estado, handler, botao):
    assert agent._HANDLERS[estado] is handler


def test_transicao_nao_aperta_nada():
    """Esperar a animacao e o contrato (ADR-107); apertar algo pularia a tela."""
    with mock.patch.object(agent, "input_exec") as exec_:
        agent.handle_transition(None)
    assert exec_.method_calls == []
    assert agent._HANDLERS[GameState.TRANSITION] is agent.handle_transition


def test_loja_cai_no_handler_de_menu():
    """Placeholder consciente: a loja sai com cancel ate haver handler proprio."""
    assert agent._HANDLERS[GameState.SHOP] is agent.handle_menu


def test_todo_estado_tem_handler():
    """Estado sem handler so loga aviso e o agente fica parado ate o stall."""
    assert set(agent._HANDLERS) == set(GameState)


@pytest.mark.parametrize(
    ("handler", "evento", "estado"),
    [
        (agent.handle_stage_complete, "fase completa", "stage_complete"),
        (agent.handle_game_complete, "JOGO CONCLUÍDO", "game_complete"),
    ],
)
def test_handlers_de_fim_registram_na_memoria(handler, evento, estado):
    memoria = mock.create_autospec(Memory, instance=True)
    with mock.patch.object(agent, "input_exec"):
        handler(memoria)
    memoria.append.assert_called_once_with(evento, state=estado)
