"""Percepção do jogo: CV determinística primeiro, VLM só para semântica.

Antes, todo sinal vinha do VLM sobre um recorte da mão que estava errado — cobria
menos da metade do leque, cortando a carta da ponta e fatiando ao meio a
selecionada. Contagem e leitura de carta eram ruins por isso, e o consenso de 3
amostras (ADR-019) só tirava a média de uma leitura impossível.

Agora: cartas, cursor e estado saem de `src.vision`; o VLM lê o texto de UMA
carta grande e nítida, e só quando ela ainda não está no `CardDB`.
"""

from __future__ import annotations

import argparse
import json
import time
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median

import cv2
import numpy as np
from loguru import logger
from PIL import Image
from pydantic import BaseModel

from src import gamepad
from src.capture import grab
from src.carddb import CardDB, CardRecord, hash_distance, perceptual_hash
from src.config import PATHS
from src.llm import ask_vlm
from src.schemas import CardScanFrame, ChestState, LevelUpState, ShopState
from src.states import GameState, detect_state
from src.vision.cardface import face_patch
from src.vision.cards import (
    CardSlots,
    CostCircle,
    card_bbox,
    detect_card_slots,
    detect_choice_slots,
)
from src.vision.cost import read_cost
from src.vision.digits import GlyphBook
from src.vision.hud import HEART_BOX, ORB_BOX, heart_rows, orb_glyphs, read_hp, read_mana
from src.vision.screen import Verdict, signature
from src.window import warn_if_unfocused

# Duas leituras do cursor a menos de 12px são a mesma carta.
_SAME_CARD_PX = 12
_MAX_HAND = 12
# Teto de espera pelo cursor sair do lugar depois de um ←. Só é atingido quando
# o cursor realmente não se move (ponta do leque), e aí a travessia termina.
_CURSOR_MOVE_TIMEOUT_S = 0.8


class PerceivedFrame(BaseModel):
    state: GameState
    data: dict | None = None


class HandScan(BaseModel):
    cards: list[CardScanFrame]
    cursor_idx: int
    mana: int | None = None
    hp: tuple[int, int] | None = None  # (atual, máximo)
    in_combat: bool = True
    # dHash de cada carta, alinhado a `cards`. Identidade pelo visual desta mão,
    # que não depende do nome que o VLM transcreveu (ADR-096).
    hashes: list[str] = []

    @property
    def total(self) -> int:
        return len(self.cards)


def _load_prompt(filename: str) -> str:
    return (PATHS.prompts / filename).read_text(encoding="utf-8")


def _crop_card(frame: np.ndarray, circle: CostCircle) -> np.ndarray:
    x, y, w, h = card_bbox(circle)
    return frame[max(0, y) : y + h, max(0, x) : x + w]


def read_card(
    card_img: np.ndarray, db: CardDB | None = None, face: np.ndarray | None = None
) -> CardScanFrame:
    """Identidade de uma carta. Consulta o cache antes de gastar uma chamada VLM.

    `face` e o patch de `face_patch` da carta LEVANTADA na mao: com ele o cache e
    consultado pela arte, que nao muda com a inclinacao do leque (ADR-109). Sem
    ele (telas de escolha, carta em pe) vale o dHash do recorte.
    """
    if db is not None:
        hit = db.lookup(card_img) if face is None else db.lookup_face(face)
        if hit is not None:
            logger.debug("carta em cache: {}", hit.nome)
            return CardScanFrame(**vars(hit))

    pil = Image.fromarray(cv2.cvtColor(card_img, cv2.COLOR_BGR2RGB))
    result = ask_vlm(None, _load_prompt("card_scan.txt"), schema=CardScanFrame, image=pil)
    assert isinstance(result, dict)
    card = CardScanFrame(**result)
    if db is not None and _worth_caching(card):
        if face is None:
            db.remember(card_img, CardRecord(**result))
        else:
            db.remember_face(face, CardRecord(**result))
    return card


def _worth_caching(card: CardScanFrame) -> bool:
    """Só guarda leitura completa.

    Custo ilegível congelado em cache é pior que chamada repetida: `combat.validate`
    não consegue checar se a carta cabe na mana quando `mana` é None, então uma
    leitura ruim vira jogada ilegal em todo turno seguinte em que a carta aparece.
    Cartas de bônus/joia não têm custo de mana e podem ser guardadas sem ele.
    """
    return bool(card.nome) and (card.mana is not None or card.tipo == "bonus")


class _ManaResult(BaseModel):
    mana: int | None = None


class _HpResult(BaseModel):
    hp: int | None = None
    hp_max: int | None = None


def read_mana_hybrid(frame: np.ndarray, book: GlyphBook | None = None) -> int | None:
    """Mana pelo caminho mais barato disponível.

    Ordem: glifo já aprendido (microssegundos) → Tesseract (~5ms, se instalado) →
    modelo (~830ms). O que o modelo responde é ensinado ao livro de glifos, então
    a chamada some depois que cada algarismo aparece duas vezes. É o mesmo padrão
    do `CardDB`: o modelo ensina, a CV assume.
    """
    value = read_mana(frame, book)
    if value is not None:
        return value
    x0, y0, x1, y1 = ORB_BOX
    orb = frame[y0:y1, x0:x1]
    if orb.size == 0:
        return None
    pil = Image.fromarray(cv2.cvtColor(orb, cv2.COLOR_BGR2RGB))
    try:
        result = ask_vlm(None, _load_prompt("read_mana_orb.txt"), schema=_ManaResult, image=pil)
    except RuntimeError as e:
        logger.warning("Leitura de mana falhou: {}", e)
        return None
    assert isinstance(result, dict)
    value = result.get("mana")
    if value is not None and book is not None:
        book.teach(orb_glyphs(frame), value)
    return value


def read_hp_hybrid(frame: np.ndarray, book: GlyphBook | None = None) -> tuple[int, int] | None:
    """HP pelo livro de glifos, caindo pro modelo e ensinando o que ele responder.

    Sem este caminho o HP nunca era lido: `read_hp` só consulta o livro, e nada
    ensinava os algarismos do coração — então o dado que a ADR-036 coloca no
    prompt de combate ficava sempre ausente.
    """
    known = read_hp(frame, book)
    if known is not None:
        return known

    rows = heart_rows(frame)
    x0, y0, x1, y1 = HEART_BOX
    heart = frame[y0:y1, x0:x1]
    if len(rows) != 2 or heart.size == 0:
        return None
    pil = Image.fromarray(cv2.cvtColor(heart, cv2.COLOR_BGR2RGB))
    try:
        result = ask_vlm(None, _load_prompt("read_hp_heart.txt"), schema=_HpResult, image=pil)
    except RuntimeError as e:
        logger.warning("Leitura de HP falhou: {}", e)
        return None
    assert isinstance(result, dict)
    current, maximum = result.get("hp"), result.get("hp_max")
    if current is None or maximum is None:
        return None
    if book is not None:
        book.teach(rows[0], current)
        book.teach(rows[1], maximum)
    return current, maximum


def _tap_and_wait(previous_x: int, left: bool = True) -> tuple[np.ndarray, CostCircle | None]:
    """Aperta ← (ou →) e captura até o cursor sair do lugar. Devolve o frame estável.

    Substitui um `sleep` fixo de 400ms que respondia por 81% do custo de cada
    passo da travessia. Esperar o EFEITO em vez de um tempo arbitrário é mais
    rápido quando o jogo responde logo e mais seguro quando ele demora — o sleep
    cego podia ler um frame ainda em animação.
    """
    (gamepad.tap_left if left else gamepad.tap_right)(1)
    deadline = time.monotonic() + _CURSOR_MOVE_TIMEOUT_S
    frame, selected = None, None
    while True:
        frame = cv2.imread(str(grab(state="scan")))
        selected = detect_card_slots(frame).selected
        moved = selected is not None and abs(selected.x - previous_x) >= _SAME_CARD_PX
        if moved or time.monotonic() >= deadline:
            return frame, selected


def _order_by_position(positions: list[int], final_x: int) -> tuple[list[int], int]:
    """Ordem esquerda→direita e o índice onde o cursor parou."""
    order = sorted(range(len(positions)), key=lambda i: positions[i])
    ranked = [positions[i] for i in order]
    cursor = min(range(len(ranked)), key=lambda i: abs(ranked[i] - final_x))
    return order, cursor


# Teto de espera pela mao terminar de ser distribuida. So e atingido quando a mao
# esta realmente vazia -- todas as cartas jogadas, ou o turno acabando.
_HAND_DEAL_TIMEOUT_S = 3.0


def _left_combat(frame: np.ndarray | None) -> bool:
    """True se a tela ja saiu de combate para mapa, baralho ou modal."""
    if frame is None or frame.size == 0 or frame.shape[0] < 720 or frame.shape[1] < 1280:
        return False
    gone = (Verdict.MAP, Verdict.DIALOG, Verdict.DECK, Verdict.TRANSITION)
    return signature(frame).verdict in gone


def _wait_for_hand() -> tuple[np.ndarray, CardSlots]:
    """Espera as cartas TERMINAREM de entrar antes de contar.

    O jogo distribui a mao com animacao: as cartas voam de baixo pra cima e levam
    cerca de um segundo pra assentar. Capturar durante isso mostra a mesa vazia,
    e o agente encerrava o turno achando que nao tinha carta nenhuma.

    Medido nos frames da run 3: **20 de 42 inicios de travessia (48%) pegaram a
    mesa em animacao**, em rajadas de ate 5 capturas seguidas. Um frame do meio
    de uma rajada mostra a mesa vazia com os versos das cartas ainda subindo.

    Nao e `sleep` fixo -- espera o EFEITO, como a travessia faz desde a ADR-041.
    E exige a contagem REPETIR: um frame no meio da animacao ja mostra algumas
    cartas, entao "achou carta" nao basta como sinal de que a mao assentou.
    """
    inicio = time.monotonic()
    deadline = inicio + _HAND_DEAL_TIMEOUT_S
    anterior = -1
    while True:
        frame = cv2.imread(str(grab(state="scan_0")))
        slots = detect_card_slots(frame)
        if _left_combat(frame):
            logger.info("Tela saiu de combate durante espera da mao")
            return frame, slots
        n = slots.visible_total
        if n and n == anterior:
            logger.debug(
                "mao assentou em {:.0f}ms com {} cartas", 1000 * (time.monotonic() - inicio), n
            )
            return frame, slots
        if time.monotonic() >= deadline:
            logger.info(
                "Mao nao assentou em {:.1f}s (ultima contagem: {})", _HAND_DEAL_TIMEOUT_S, n
            )
            return frame, slots
        anterior = n


# Quantos toques dar pra tirar o cursor de "Finalizar turno" e por na mao. Tres
# basta: o cursor entra no leque no primeiro toque quando ha carta.
_ENTER_HAND_TAPS = 3
# Sentinela pra _tap_and_wait: qualquer selecao detectada conta como movimento
# quando ainda nao havia cursor nenhum.
_NO_CURSOR = -(10**6)


def _enter_hand(frame: np.ndarray) -> tuple[np.ndarray, CostCircle | None]:
    """Poe o cursor na mao antes de comecar a travessia.

    No comeco do turno NENHUMA carta esta levantada — o cursor fica fora do
    leque, sobre "Finalizar turno". A travessia assumia que ja havia uma carta
    selecionada e desistia no passo 0, encerrando o turno sem jogar nada.

    Medido nos frames de combate do `dataset/`: **10 de 13 (77%) nao tem carta
    levantada**. Os 3 que tem sao todos de sequencia `card_scan`, ou seja meio de
    travessia — o estado que o codigo assumia como inicial era na verdade um
    estado intermediario que ele mesmo produzia. Ver ADR-088.
    """
    for _ in range(_ENTER_HAND_TAPS):
        frame, selected = _tap_and_wait(_NO_CURSOR)
        if selected is not None:
            return frame, selected
    logger.info("Cursor nao entrou na mao em {} toques — mao vazia?", _ENTER_HAND_TAPS)
    return frame, None


def scan_combat_hand(db: CardDB | None = None, book: GlyphBook | None = None) -> HandScan:
    """Percorre a mão com ← lendo uma carta por passo.

    Não precisa saber o total antes: a travessia termina sozinha quando o cursor
    volta a uma carta já vista (o jogo dá a volta) ou trava na ponta. Isso remove
    a dependência de uma contagem num único frame — imprecisa porque a carta
    selecionada, levantada, cobre o círculo de custo da vizinha à direita.
    """
    positions: list[int] = []
    cards: list[CardScanFrame] = []
    hashes: list[str] = []
    mana: int | None = None
    hp: tuple[int, int] | None = None
    final_x = 0

    frame, slots = _wait_for_hand()
    selected = slots.selected
    if selected is None and slots.visible_total and not _left_combat(frame):
        frame, selected = _enter_hand(frame)
    for step in range(_MAX_HAND):
        if _left_combat(frame):
            return HandScan(cards=[], cursor_idx=0, mana=mana, hp=hp, in_combat=False)
        mana = read_mana_hybrid(frame, book) if mana is None else mana
        hp = read_hp_hybrid(frame, book) if hp is None else hp
        if selected is None:
            logger.info("Sem carta destacada no passo {} — fim da travessia", step)
            break
        final_x = selected.x
        if any(abs(selected.x - p) < _SAME_CARD_PX for p in positions):
            break  # voltou a uma carta já lida: a mão inteira foi vista
        positions.append(selected.x)
        crop = _crop_card(frame, selected)
        hashes.append(perceptual_hash(crop))
        face = face_patch(frame, selected)
        cards.append(_with_cv_cost(_read_with_retry(crop, db, face), frame, selected))
        logger.info("scan {}: {} (mana={})", len(cards), cards[-1].nome, cards[-1].mana)
        frame, selected = _tap_and_wait(final_x)

    if not positions:
        return HandScan(cards=[], cursor_idx=0, mana=mana, hp=hp, in_combat=not _left_combat(frame))
    order, cursor = _order_by_position(positions, final_x)
    return HandScan(
        cards=[cards[i] for i in order],
        hashes=[hashes[i] for i in order],
        cursor_idx=cursor,
        mana=mana,
        hp=hp,
    )


def _with_cv_cost(card: CardScanFrame, frame: np.ndarray, circle: CostCircle) -> CardScanFrame:
    """Troca o custo do modelo pelo que a CV lê no círculo, quando ela lê.

    Vale também pra carta vinda do cache: o `CardDB` guarda o custo da primeira
    leitura do modelo, e ele acumulou custos contraditórios pro mesmo nome (ADR-108).
    """
    cost = read_cost(frame, circle)
    if cost is None or cost == card.mana:
        return card
    logger.info("custo de '{}': CV leu {}, modelo dizia {}", card.nome, cost, card.mana)
    return card.model_copy(update={"mana": cost})


def read_hud(book: GlyphBook | None = None) -> tuple[int | None, tuple[int, int] | None]:
    """Captura e lê só mana e HP. ~95ms, contra ~2.5s de uma travessia."""
    frame = cv2.imread(str(grab(state="hud")))
    return read_mana_hybrid(frame, book), read_hp_hybrid(frame, book)


def _identify(frame: np.ndarray, circle: CostCircle, db: CardDB) -> str | None:
    """Nome da carta destacada: cache, e o modelo quando o cache erra.

    Só o cache não bastava: o mesmo sprite chega a 88 bits de distância conforme
    o contexto (limiar 60), e cada erro abortava a jogada. Na run de 2026-11-22,
    14 de 22 posicionamentos falharam. Ver ADR-096.
    """
    try:
        return read_card(_crop_card(frame, circle), db, face_patch(frame, circle)).nome
    except (RuntimeError, ValueError) as e:
        logger.warning("Carta sob o cursor ilegível: {}", e)
        return None


# Similaridade mínima entre nomes pra tolerar variações de OCR do VLM ("Tomo Leve"
# vs "Torno Leve" = 0.89; "Pummarola" vs "Punmarola" = 0.89; cartas distintas <= 0.55).
_NAME_MATCH_RATIO = 0.80


def _same_name(a: str, b: str) -> bool:
    na, nb = a.strip().lower(), b.strip().lower()
    return na == nb or SequenceMatcher(None, na, nb).ratio() >= _NAME_MATCH_RATIO


def _current_hand_index(current: str, hand: list[CardScanFrame], slots: CardSlots) -> int | None:
    """Índice em `hand` da carta sob o cursor, desempatando cópias pela posição no leque."""
    matches = [i for i, c in enumerate(hand) if _same_name(c.nome, current)]
    if not matches:
        return None
    if len(matches) == 1 or slots.selected_idx is None or slots.visible_total <= 1:
        return matches[0]
    expected = slots.selected_idx * (len(hand) - 1) / (slots.visible_total - 1)
    return min(matches, key=lambda i: abs(i - expected))


# Corte do casamento por hash DENTRO da mão. Medido em 2026-11-22 sobre 22
# leituras reais pareadas pelo log: cartas diferentes da mesma travessia ficam em
# 90-150 bits (n=46); o mesmo nome entre turnos, em 21-113 (9 de 14 abaixo de 80).
# Amostra pequena: o nome continua como segunda via (ADR-096).
_HAND_HASH_BITS = 80


def _hash_index(card_hash: str, hashes: list[str]) -> int | None:
    """Índice da carta desta mão com o visual mais próximo, se perto o bastante."""
    if not hashes:
        return None
    best, i = min((hash_distance(card_hash, h), i) for i, h in enumerate(hashes))
    return i if best <= _HAND_HASH_BITS else None


def _locate(
    frame: np.ndarray,
    selected: CostCircle,
    slots: CardSlots,
    hand: list[CardScanFrame],
    hashes: list[str],
    db: CardDB,
) -> tuple[int | None, str | None]:
    """Onde o cursor está na mão: (índice, nome lido). (None, None) se ilegível.

    Hash primeiro: é de graça e não depende do texto que o VLM transcreveu, que
    variou entre "Otto, o PS", "Otto, o Pardal" e "462 de dano." na mesma run.
    """
    here = _hash_index(perceptual_hash(_crop_card(frame, selected)), hashes)
    if here is not None:
        return here, hand[here].nome
    current = _identify(frame, selected, db)
    if current is None:
        return None, None
    return _current_hand_index(current, hand, slots), current


def seek_card(
    target: int,
    hand: list[CardScanFrame],
    db: CardDB | None,
    max_steps: int = _MAX_HAND,
    hashes: list[str] | None = None,
) -> bool:
    """Move o cursor até a carta destacada SER a desejada. True se chegou.

    Posiciona por identidade, não por aritmética de índice. O agente antes
    calculava `alvo - cursor`, navegava e apertava X **sem conferir onde o cursor
    parou** — com o índice errado, jogava a carta errada em silêncio.

    Cartas de mesmo nome são intercambiáveis: se a mão tem dois "Tomo Vazio",
    jogar qualquer um dá no mesmo, então parar no primeiro que casar é correto.
    """
    if db is None or not 0 <= target < len(hand):
        return False
    wanted = hand[target].nome
    left = True
    for _ in range(max_steps):
        frame, slots, selected = _seek_frame()
        if selected is None:
            logger.info("seek: cursor fora da mão — desistindo de '{}'", wanted)
            return False
        here, current = _locate(frame, selected, slots, hand, hashes or [], db)
        if current is None:
            return False
        if here == target or _same_name(current, wanted):
            return True
        if here is not None:
            left = here > target
        else:
            # Comprada depois da última travessia: a mão conhecida está velha, mas
            # a carta escolhida provavelmente continua lá. Seguir é mais barato
            # que refazer a travessia e pedir outra decisão ao modelo (ADR-096).
            logger.info("seek: '{}' não está na mão conhecida — seguindo", current)
        _, after = _tap_and_wait(selected.x, left=left)
        if after is not None and abs(after.x - selected.x) < _SAME_CARD_PX:
            left = not left  # bateu na ponta do leque
    logger.info("seek: '{}' não apareceu em {} passos", wanted, max_steps)
    return False


def _seek_frame() -> tuple[np.ndarray, CardSlots, CostCircle | None]:
    """Frame atual com o cursor posto na mão, se ele estava fora do leque."""
    frame = cv2.imread(str(grab(state="seek")))
    slots = detect_card_slots(frame)
    selected = slots.selected
    if selected is None and slots.visible_total:
        frame, selected = _enter_hand(frame)
        slots = detect_card_slots(frame) if frame is not None else slots
    return frame, slots, selected


def read_choices(frame: np.ndarray, db: CardDB | None = None) -> dict | None:
    """Lê as opções de uma tela de escolha recortando carta por carta.

    Mandar o frame inteiro pro modelo dava leitura ruim pela mesma razão do bug
    original de combate: a carta fica minúscula depois do resize pra 768px.
    Medido em três telas de level up reais, o caminho antigo errava o custo de 5
    das 10 cartas, devolvia descrições de um dígito ("1", "5"), inventava
    `mana=-1` e apontava a carta selecionada errada.

    None quando não há círculos de custo — aí o chamador cai no prompt de tela
    inteira, que é o caso das telas de baú sem cartas.
    """
    slots = detect_choice_slots(frame)
    if not slots.circles:
        return None
    # Escala pela MEDIANA: a carta de bônus traz um orbe decorativo no lugar do
    # círculo de custo, e usar o lado dele inflava o recorte dela em ~60%.
    side = int(median(c.side for c in slots.circles))
    opcoes = []
    for i, circle in enumerate(slots.circles):
        card = _read_choice_card(frame, circle, side, db)
        opcoes.append(
            {
                "posicao": i,
                "nome": card.nome,
                "descricao": card.descricao,
                "mana": card.mana,
                "e_bonus": card.tipo == "bonus",
            }
        )
    return {
        "opcoes": opcoes,
        "indice_selecionada": slots.selected_idx,
        # Sem isto, `handle_chest` lia `tipo` ausente como "vazio" e sacava
        # dinheiro em vez de pegar a carta. A distinção que dá pra fazer pelos
        # círculos é bônus vs carta; "evolucao" e "vazio" não têm carta com custo
        # e caem no prompt de tela inteira.
        "tipo": "bonus" if any(o["e_bonus"] for o in opcoes) else "carta",
    }


def _read_with_retry(
    crop: np.ndarray, db: CardDB | None, face: np.ndarray | None = None
) -> CardScanFrame:
    """Lê uma carta, repetindo uma vez se o custo sair ilegível.

    Custo desconhecido enfraquece a validação da jogada: `combat.validate` não
    consegue provar que a carta é cara demais, então ela passa. Uma segunda
    leitura é barata e recupera boa parte dos casos.
    """
    card = read_card(crop, db, face)
    return card if card.mana is not None else read_card(crop, db, face)


def _read_choice_card(
    frame: np.ndarray, circle: CostCircle, side: int, db: CardDB | None
) -> CardScanFrame:
    """Lê uma carta da tela de escolha, com uma segunda tentativa se o custo sair ilegível.

    Observado num recorte perfeitamente legível: o modelo devolveu `mana=None` e
    descrição truncada. É erro estocástico, não de recorte — repetir uma vez é
    barato e recupera a maioria. Não confundir com o consenso da ADR-019, que
    tirava média de leituras feitas num recorte errado.
    """
    x, y, w, h = card_bbox(circle, side)
    crop = frame[max(0, y) : y + h, max(0, x) : x + w]
    return _read_with_retry(crop, db)


_PROMPT_BY_STATE: dict[GameState, tuple[str, type[BaseModel]]] = {
    GameState.LEVEL_UP: ("level_up.txt", LevelUpState),
    GameState.SHOP: ("shop.txt", ShopState),
    GameState.CHEST: ("chest.txt", ChestState),
    GameState.CHEST_CARD_TARGET: ("chest_card_target.txt", ChestState),
    GameState.BOSS_CHEST: ("chest.txt", ChestState),
}


# Telas cujas opções são cartas com círculo de custo — leem melhor recortadas.
_CHOICE_STATES = {
    GameState.LEVEL_UP,
    GameState.CHEST,
    GameState.BOSS_CHEST,
    GameState.CHEST_CARD_TARGET,
}


def perceive(frame_path: str) -> PerceivedFrame:
    """Estado do frame e, para telas de escolha, o conteúdo lido pelo VLM.

    Combate e mapa não passam por aqui pra extrair conteúdo — os handlers usam
    `src.vision` direto, que é exato e ~90x mais rápido.
    """
    if not Path(frame_path).is_file():
        raise FileNotFoundError(frame_path)

    state = detect_state(frame_path)
    logger.debug("Estado detectado: {}", state.value)

    if state in _CHOICE_STATES:
        frame = cv2.imread(frame_path)
        read = read_choices(frame, default_carddb())
        if read is not None:
            return PerceivedFrame(state=state, data=read)

    entry = _PROMPT_BY_STATE.get(state)
    if entry is None:
        return PerceivedFrame(state=state)

    prompt_file, schema = entry
    result = ask_vlm(frame_path, _load_prompt(prompt_file), schema=schema)
    assert isinstance(result, dict)
    return PerceivedFrame(state=state, data=result)


def default_carddb() -> CardDB:
    return CardDB(PATHS.notes / "cards.json")


def default_glyphbook() -> GlyphBook:
    return GlyphBook(PATHS.notes / "glyphs.json")


def main() -> int:
    parser = argparse.ArgumentParser(description="Percepção de um frame.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--frame", help="Caminho de PNG pra perceber.")
    group.add_argument("--cards", help="Só a detecção de cartas num PNG (sem VLM).")
    group.add_argument(
        "--scan-hand", action="store_true", help="Captura e percorre a mão em combate."
    )
    parser.add_argument("--countdown", type=int, default=3)
    args = parser.parse_args()

    if args.cards:
        slots = detect_card_slots(cv2.imread(args.cards))
        print(
            f"visiveis={slots.visible_total} cursor={slots.selected_idx} "
            f"circulos={[(c.x, c.side) for c in slots.circles]}"
        )
        return 0

    if args.frame:
        print(perceive(args.frame).model_dump_json(indent=2))
        return 0

    for s in range(args.countdown, 0, -1):
        logger.info("Capturando em {}s — foque o jogo (combate)...", s)
        time.sleep(1)

    warn_if_unfocused()

    scan = scan_combat_hand(default_carddb(), default_glyphbook())
    print(json.dumps(scan.model_dump(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
