"""Contrato de `ask_vlm`: roteamento, validação, retry e log. Sem servidor.

Só o cliente HTTP é substituído; montagem da mensagem, validação e log são os
de verdade.
"""

from __future__ import annotations

import base64
import dataclasses
import io
import json
from types import SimpleNamespace
from unittest import mock

import pytest
from PIL import Image

from src import llm
from src.schemas import ChoiceAction


def resposta(texto: str):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=texto))])


@pytest.fixture
def log(tmp_path):
    return tmp_path / "llm.jsonl"


@pytest.fixture
def criar(tmp_path, log):
    config = dataclasses.replace(
        llm.LLM, vision_model="ve", text_model="pensa", max_retries=3, image_max_side=100
    )
    cliente = mock.Mock()
    with (
        mock.patch.object(llm, "LLM", config),
        mock.patch.object(llm, "PATHS", dataclasses.replace(llm.PATHS, logs=tmp_path)),
        mock.patch.object(llm, "LLM_LOG_FILE", log),
        mock.patch.object(llm, "_get_client", return_value=cliente),
        mock.patch.object(llm.time, "sleep"),
    ):
        yield cliente.chat.completions.create


def registros(log) -> list[dict]:
    return [json.loads(linha) for linha in log.read_text(encoding="utf-8").splitlines()]


def test_texto_puro_vai_pro_modelo_de_texto_e_devolve_a_string(criar, log):
    criar.return_value = resposta("olá")

    assert llm.ask_vlm(None, "oi") == "olá"

    enviado = criar.call_args.kwargs
    assert enviado["model"] == "pensa"
    assert enviado["messages"] == [{"role": "user", "content": "oi"}]
    assert "response_format" not in enviado
    assert registros(log)[0]["response"] == "olá"


def test_imagem_vai_pro_vlm_reduzida_ao_lado_maximo(criar):
    criar.return_value = resposta("uma carta")

    llm.ask_vlm(None, "o que é?", image=Image.new("RGB", (400, 200), "red"))

    enviado = criar.call_args.kwargs
    assert enviado["model"] == "ve"
    texto, imagem = enviado["messages"][0]["content"]
    assert texto == {"type": "text", "text": "o que é?"}
    prefixo, dados = imagem["image_url"]["url"].split(",", 1)
    assert prefixo == "data:image/png;base64"
    assert Image.open(io.BytesIO(base64.b64decode(dados))).size == (100, 50)


def test_modelo_explicito_vence_o_roteamento(criar):
    criar.return_value = resposta("ok")

    llm.ask_vlm(None, "oi", model="candidato")

    assert criar.call_args.kwargs["model"] == "candidato"


def test_schema_pede_json_e_devolve_dict_validado(criar, log):
    criar.return_value = resposta('{"indice_alvo": "2", "motivo": "combo"}')

    saida = llm.ask_vlm(None, "escolha", schema=ChoiceAction)

    assert saida == {"indice_alvo": 2, "motivo": "combo"}
    assert criar.call_args.kwargs["response_format"] == {"type": "json_object"}
    assert registros(log)[0]["response"] == saida


@pytest.mark.parametrize("ruim", ["não é json", '{"motivo": "faltou o índice"}'])
def test_resposta_invalida_e_repetida_e_fica_registrada(criar, log, ruim: str):
    criar.side_effect = [resposta(ruim), resposta('{"indice_alvo": 0, "motivo": "ok"}')]

    saida = llm.ask_vlm(None, "escolha", schema=ChoiceAction)

    assert saida["indice_alvo"] == 0
    primeiro, segundo = registros(log)
    assert (primeiro["ok"], primeiro["attempt"]) == (False, 1)
    assert (segundo["ok"], segundo["attempt"]) == (True, 2)
    assert primeiro["call_id"] == segundo["call_id"]


def test_desiste_depois_do_teto_de_tentativas(criar, log):
    criar.return_value = resposta("lixo")

    with pytest.raises(RuntimeError, match="após 3 tentativas"):
        llm.ask_vlm(None, "escolha", schema=ChoiceAction)

    assert [r["ok"] for r in registros(log)] == [False, False, False]


def test_imagem_inexistente_falha_sem_chamar_o_modelo(criar, tmp_path):
    with pytest.raises(FileNotFoundError):
        llm.ask_vlm(str(tmp_path / "sumiu.png"), "oi")

    assert criar.call_count == 0
