"""Lê a foto de uma etiqueta: códigos de barras, QR e texto impresso.

Roda em processo separado, para o modelo de leitura só ocupar memória enquanto lê.
Recebe a foto na entrada padrão e devolve JSON. A foto não é gravada nem sai do servidor.
"""

import json
import os
import sys

os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "50000000")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import zxingcpp  # noqa: E402

LADO_TEXTO = 1600


def ler(foto: bytes) -> dict:
    img = cv2.imdecode(np.frombuffer(foto, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return {"erro": "foto"}
    codigos = [b.text for b in zxingcpp.read_barcodes(img) if b.text]
    from rapidocr_onnxruntime import RapidOCR

    escala = LADO_TEXTO / max(img.shape[:2])
    if escala < 1:
        img = cv2.resize(img, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    linhas, _ = RapidOCR(intra_op_num_threads=2)(img)
    return {"codigos": list(dict.fromkeys(codigos)), "linhas": [linha[1] for linha in linhas or []]}


if __name__ == "__main__":
    print(json.dumps(ler(sys.stdin.buffer.read())))
