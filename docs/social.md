# Redes sociais e gestão de posts

Tela **Redes sociais** (`/w/{ws}/social`) e API em `/api/w/{ws}/social/*`. É a ponte com a **fábrica de conteúdo**
(repositório `Binaryxz/deepfake`, pasta `fabrica/`), que continua rodando como serviço próprio: pauta, roteiro com
fontes, fact-check, narração, render, publicação pela API oficial (Instagram Graph / YouTube) e métricas 1 h/24 h/72 h/7 d.

## O que o painel faz

| Parte | Como |
|---|---|
| Contas | Cada marca da fábrica com plataforma, autonomia (L2/L3/L4), publicados em 7 dias, fila e se a conta está conectada. |
| Aguardando aprovação | Prévia do vídeo, legenda, hashtags, resultado do fact-check e problemas apontados. |
| Aprovar / rejeitar | Só admin e diretor (`social.approve`). Rejeitar exige motivo. Grava na fábrica o mesmo registro que a CLI e o painel dela gravam (`aprovacao.por = "<email> (painel BX)"`); a fábrica publica no próximo ciclo, dentro da janela, da cota e das políticas OPA. |
| Publicados | Link do post e desempenho (plays, alcance, salvos, compartilhamentos, comentários, seguidores). |
| Em produção | Posts em pauta, roteiro, fact-check, narração, render, aprovados, bloqueados, com falha ou rejeitados. |

## Segurança

- Integração `social` começa em **off**: o painel só mostra. `dry_run` registra a decisão na auditoria sem mexer na
  fábrica. `on` grava a decisão. Kill switch do workspace ou da integração volta para off.
- Leitura do banco da fábrica em modo somente leitura; a única escrita é a decisão, numa transação que só vale se o
  post ainda estiver aguardando aprovação (duas decisões ao mesmo tempo não passam).
- Isolamento: cada marca pertence a um workspace pelo prefixo do slug (`BX_SOCIAL_BRANDS`, padrão
  `core-=core,binaryxz-=binary`). A Core não vê posts da Binary e vice-versa; marca sem workspace não aparece.
- Vídeo e capa só são servidos se estiverem dentro de `BX_FABRICA_DATA`. Tokens da fábrica (`FABRICA_SECRETS`) nunca
  são lidos.
- Toda decisão vai para a auditoria com marca, tema, modo e motivo.

## Ligar

```
BX_FABRICA_DATA=/caminho/para/fabrica/data     # a mesma pasta FABRICA_DATA da fábrica (fabrica.sqlite + midia/)
BX_SOCIAL_BRANDS=core-=core,binaryxz-=binary    # opcional
```

Depois: Integrações → `social` → dry_run → on. Em deploy, monte a pasta de dados da fábrica no container da API
(volume compartilhado) — o painel não precisa das dependências de voz, render ou Temporal.
