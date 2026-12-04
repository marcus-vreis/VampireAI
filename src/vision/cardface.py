"""Identidade da carta levantada pela arte, tolerante à inclinação do leque.

O dHash do recorte inteiro (`src/carddb.py`) muda com a posição da carta na mão:
o leque inclina a carta de +15 graus numa ponta a -15 na outra, e a mesma carta
fica a até 139 bits de si mesma (de 256). Aqui a carta é desinclinada pelo ângulo
medido nas próprias bordas, e só a arte é comparada, por correlação com folga de
deslocamento. Medição e limites na ADR-109.
"""

from __future__ import annotations

import cv2
import numpy as np

from src.vision.cards import CostCircle, card_bbox
from src.vision.frame import check_frame

# Região da arte dentro do `card_bbox` da carta levantada, em px (x0, y0, x1, y1).
# Fora dela ficam o círculo de custo (pulsa), o nome (cortado na carta de ponta) e
# o texto (os números mudam com buff). Entre 5 regiões testadas em 179 recortes,
# foi a de maior folga: pior par de cartas diferentes 0.38.
_ART = (40, 50, 204, 180)
_SCALE = 0.5
# Folga de deslocamento na correlação, em px do patch já reduzido.
_MARGIN = 8
# Borda reta da carta: segmento de Hough com 110 px ou mais, a até 25 graus da vertical.
_MIN_LINE_PX = 110
_MAX_TILT_DEG = 25.0
# Sem borda detectada (1 de 179), vale o ajuste linear medido em 178 recortes da
# run 12: ângulo = -0.0579 * x + 31.49, resíduo p95 de 3.5 graus.
_TILT_SLOPE = -0.0579
_TILT_AT_X0 = 31.49
# Mesma carta: 5% dos pares abaixo de 0.93. Cartas diferentes: máximo 0.38 (0.43
# na região de arte mais larga). 0.70 fica no meio da faixa vazia.
MIN_SIMILARITY = 0.70


def _tilt_deg(frame: np.ndarray, circle: CostCircle) -> float:
    """Inclinação da carta em graus, positiva com o topo caído para a esquerda."""
    x, y, w, h = card_bbox(circle)
    crop = frame[max(0, y) : y + h, max(0, x) : x + w]
    if crop.size == 0:
        return _TILT_SLOPE * circle.x + _TILT_AT_X0
    edges = cv2.Canny(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 360, 60, minLineLength=_MIN_LINE_PX, maxLineGap=6)
    angles: list[float] = []
    for x1, y1, x2, y2 in [] if lines is None else np.asarray(lines).reshape(-1, 4):
        dx, dy = (x2 - x1, y2 - y1) if y2 >= y1 else (x1 - x2, y1 - y2)
        angle = float(np.degrees(np.arctan2(dx, dy)))
        if abs(angle) < _MAX_TILT_DEG:
            angles += [angle] * int(np.hypot(dx, dy))  # mediana ponderada pelo comprimento
    if not angles:
        return _TILT_SLOPE * circle.x + _TILT_AT_X0
    return float(np.median(angles))


def face_patch(frame: np.ndarray, circle: CostCircle) -> np.ndarray:
    """Arte da carta levantada, desinclinada e reduzida. BGR uint8, 65x82.

    `frame` é BGR [H,W,3] uint8; `circle` é o círculo de custo da carta LEVANTADA
    (o recorte usa a escala fixa dela). O giro é em torno do centro do círculo,
    que é a âncora do recorte.
    """
    check_frame(frame)
    x, y, _, _ = card_bbox(circle)
    x0, y0, x1, y1 = _ART
    center = (circle.x + circle.w / 2, circle.y + circle.h / 2)
    matrix = cv2.getRotationMatrix2D(center, -_tilt_deg(frame, circle), 1.0)
    matrix[:, 2] -= (x + x0, y + y0)
    art = cv2.warpAffine(frame, matrix, (x1 - x0, y1 - y0), borderMode=cv2.BORDER_REPLICATE)
    return cv2.resize(art, None, fx=_SCALE, fy=_SCALE, interpolation=cv2.INTER_AREA)


def face_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Correlação normalizada entre dois patches de `face_patch`, de -1 a 1.

    O miolo de um é procurado dentro do outro, nos dois sentidos, e vale o menor
    resultado. Patch sem textura (liso) devolve 0: não identifica carta nenhuma.
    """
    if a.shape != b.shape:
        return 0.0
    scores = []
    for whole, other in ((a, b), (b, a)):
        core = other[_MARGIN:-_MARGIN, _MARGIN:-_MARGIN]
        if float(core.std()) == 0.0 or float(whole.std()) == 0.0:
            return 0.0
        score = float(cv2.matchTemplate(whole, core, cv2.TM_CCOEFF_NORMED).max())
        scores.append(score if np.isfinite(score) else 0.0)
    return min(scores)
