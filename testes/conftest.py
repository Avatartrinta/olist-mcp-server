import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:5432/devolucoes_teste")
os.environ["PGOPTIONS"] = "-c jit=off"  # compilar a contagem do painel demora mais que os testes
os.environ.update(SINCRONIZAR="0", COOKIE_SEGURO="0", CODIGO_INICIAL="codigo-de-teste", MIDIA_DIR=tempfile.mkdtemp(), TRANSMITIR_NOTAS="0")
if "teste" not in os.environ["DATABASE_URL"].rsplit("/", 1)[-1]:  # os testes apagam as tabelas
    raise SystemExit("O nome do banco dos testes precisa ter a palavra teste.")
sys.path.insert(0, str(Path(__file__).parent.parent))
