"""Validação única do frame que entra nos detectores.

Toda caixa de `src/vision/` está em pixels do client area 1280x720 BGR. Um frame
de outro tamanho ou em tons de cinza fazia o OpenCV lançar `cv2.error` cru no
meio de um detector, ou pior: maior que 1280x720 passava e lia as caixas no lugar
errado sem erro nenhum. Redimensionar aqui esconderia janela com tamanho errado,
então o frame é recusado com a causa na mensagem (ADR-111).

A exceção é quem ANCORA a busca em vez de recortar caixa fixa: `minimap.locate`
acha o pergaminho dentro de uma margem e lê os prints de `jogo.md` (1260-1276 x
720-747). Ela passa a própria caixa de busca e só exige que o frame a contenha.
"""

from __future__ import annotations

import numpy as np

FRAME_SHAPE = (720, 1280, 3)
_ESPERADO = "esperado BGR uint8 720x1280x3"


class FrameFormatError(ValueError):
    """O frame não é BGR uint8 1280x720, o formato que a CV mede."""


def check_frame(
    frame: np.ndarray | None, box: tuple[int, int, int, int] | None = None
) -> np.ndarray:
    """Devolve `frame` se estiver no formato da CV; senão levanta `FrameFormatError`.

    Sem `box`, o tamanho tem que ser exatamente 1280x720. Com `box` (x0, y0, x1, y1),
    basta o frame conter a caixa.
    """
    if frame is None:
        raise FrameFormatError(f"frame None, {_ESPERADO}: cv2.imread não leu o arquivo?")
    shape = getattr(frame, "shape", None)
    if not isinstance(shape, tuple) or len(shape) == 2 or shape[2:] == (1,):
        raise FrameFormatError(f"frame {shape} em tons de cinza, {_ESPERADO}: a CV mede cor")
    if len(shape) != 3 or shape[2] != 3 or frame.dtype != np.uint8:
        raise FrameFormatError(f"frame {shape} {frame.dtype}, {_ESPERADO} (3 canais)")
    if box is None and shape != FRAME_SHAPE:
        raise FrameFormatError(
            f"frame {shape}, {_ESPERADO}: a janela do jogo precisa estar em 1280x720"
        )
    if box is not None and (shape[1] < box[2] or shape[0] < box[3]):
        raise FrameFormatError(
            f"frame {shape} não contém a caixa {box}, {_ESPERADO}: janela em 1280x720?"
        )
    return frame
