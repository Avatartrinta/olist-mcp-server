# Central de Devoluções PLIAR

App para receber devoluções pelo celular ou computador. Fica neste branch, separado do servidor do Olist e do checkout de kits (branch `main`).

- `app.py`: páginas, acesso, base de dados e sincronização
- `leitura.py`: lê código, QR e texto da foto da etiqueta, no próprio servidor
- `canais.py`: leitura da Shopee, do Mercado Livre e do Olist (só GET), e montagem da nota de devolução para conferência
- `static/`: telas (Receber, Fotos, Dados, Conta)

Variáveis: `DATABASE_URL`, `MIDIA_DIR` (volume), `CODIGO_INICIAL` (link `/#primeiro=<código>`, vale só enquanto não há usuário), `SHOPEE_MCP_TOKEN`, `ML_MCP_TOKEN`, `OLIST_MCP_TOKEN`.

Nota de devolução: só é criada depois da conferência e com confirmação na tela. A criação usa a API v2 do Olist, com a chave na variável `OLIST_API_V2_TOKEN`; sem ela, o app só mostra a nota preenchida.

## Testes e publicação

- `DATABASE_URL=postgresql://postgres@127.0.0.1:5432/devolucoes_teste python -m pytest testes -q` (o banco precisa ter "teste" no nome, porque os testes apagam as tabelas).
- Os mesmos testes rodam no GitHub a cada envio (`.github/workflows/testes.yml`). O Railway publica o branch `devolucoes-app` assim que ele é enviado: rode os testes antes e envie só com ninguém bipando.
- Aviso diário por e-mail: fica desligado até existirem `RESEND_API_KEY`, `AVISO_DE` e `AVISO_PARA` (vários separados por vírgula). `AVISO_HORA` muda a hora, 8 por padrão.
