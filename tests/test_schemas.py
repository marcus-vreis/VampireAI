"""Validação das saídas do VLM antes de chegarem ao agente."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.schemas import CardScanFrame, ChestState, CombatAction


@pytest.mark.parametrize("mana", [0, 3, 9])
def test_custo_dentro_da_faixa_e_mantido(mana: int):
    assert CardScanFrame(nome="Faca", mana=mana).mana == mana


@pytest.mark.parametrize("mana", [-1, 10, 24])
def test_custo_implausivel_vira_desconhecido(mana: int):
    """O modelo já leu "-1" (efeito de carta de bônus) como se fosse o custo."""
    assert CardScanFrame(nome="Bônus", mana=mana).mana is None


def test_carta_sem_tipo_nem_custo_fica_marcada_como_desconhecida():
    carta = CardScanFrame(nome="Faca")
    assert carta.tipo == "?"
    assert carta.mana is None


def test_tipo_fora_da_lista_e_recusado():
    with pytest.raises(ValidationError):
        CardScanFrame(nome="Faca", tipo="magia")


@pytest.mark.parametrize("grafia", ["finalizarTurno", "Finalizar Turno", " finalizar-turno "])
def test_grafias_de_finalizar_turno_sao_normalizadas(grafia: str):
    acao = CombatAction(acao=grafia, motivo="sem mana")
    assert acao.acao == "finalizar_turno"
    assert acao.indice_alvo is None


def test_acao_que_nao_e_texto_e_recusada():
    with pytest.raises(ValidationError):
        CombatAction(acao=1, motivo="x")


def test_bau_sem_conteudo_informado_e_tratado_como_vazio():
    bau = ChestState.model_validate({})
    assert bau.tipo == "vazio"
    assert bau.opcoes == []
    assert bau.indice_selecionada is None
