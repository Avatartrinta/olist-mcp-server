# Central de Devoluções PLIAR

App para receber devoluções pelo celular ou computador. Fica neste branch, separado do servidor do Olist e do checkout de kits (branch `main`).

- `app.py`: páginas, acesso, base de dados e sincronização
- `leitura.py`: lê código, QR e texto da foto da etiqueta, no próprio servidor
- `canais.py`: leitura da Shopee, do Mercado Livre e do Olist (só GET), e montagem da nota de devolução para conferência
- `static/`: telas (Receber, Fotos, Dados, Conta)

Variáveis: `DATABASE_URL`, `MIDIA_DIR` (volume), `CODIGO_INICIAL` (link `/#primeiro=<código>`, vale só enquanto não há usuário), `SHOPEE_MCP_TOKEN`, `ML_MCP_TOKEN`, `OLIST_MCP_TOKEN`.

Nota de devolução: só é criada depois da conferência e com confirmação na tela. A criação usa a API v2 do Olist, com a chave na variável `OLIST_API_V2_TOKEN`; sem ela, o app só mostra a nota preenchida.
