# Radar de concorrentes

Tela **Radar** no painel (`/w/binary/radar`) e API em `/api/w/{ws}/radar/*`.

## O que faz

| Parte | Como |
|---|---|
| Cadastro | Nome, site, Instagram e produtos Binary com que compete. Remover = arquivar (para a coleta, guarda o histórico); cadastrar de novo reativa. |
| Site | Página baixada, convertida em texto, versionada e comparada (diff). A cada 6 h. Respeita robots.txt e bloqueia rede interna (SSRF) em cada redirecionamento. |
| Notícias | GDELT (aberto, uso comercial com atribuição, 1 requisição/5 s, pausa de 10 min se devolver 429) a cada 30 min + feeds RSS setoriais (`BX_RADAR_NEWS_FEEDS`) casados pelo nome. Google News (robots proíbe /rss) e Bing News (termos vetam uso comercial) ficam de fora. |
| Instagram | Graph API, Business Discovery (contas Business/Creator), a cada 1 h: posts, curtidas, comentários e série de seguidores. Token no cabeçalho, nunca na URL. |
| Onde estamos pior | Por produto: capacidades em que um concorrente tem nível maior que o nosso, ordenadas por peso × distância. Nosso nível só muda por diretor/admin com evidência; sem avaliação, aparece em "A avaliar" e nunca conta como vantagem. |
| Análise comparativa | Comparação de dados (produto, preço, mercados, presença digital, mídia, ritmo do site) contra o cadastro **Binary XZ** + narrativa da IA (integração `radar_ai`, começa em off). |
| Tempo real | Linha do tempo de site, notícias e Instagram; a tela atualiza a cada 30 s. |

## Base inicial

- `server/bx/radar/data/planilhas.json`: gerado das planilhas *Competitors Europe (Fintech OS + Tech Operations)* e
  *Indirect — Tomar marketshare, Banking* + lista prioritária (Idez, Matera, Hiperbanco, Paytime, Pagme,
  Crie seu banco, Mettabanking/"meta pay"). Entram **monitorados**, com a tabela de preços da planilha.
- Pesquisa de 27/12/2026 (Agro OS, AI OS, Retail OS e benchmark do sistema comercial): entram **sugeridos**.
- Capacidades por produto: o nível da Binary começa **não avaliado**, exceto AI OS (evidência: OpenAPI pública)
  e o sistema comercial (o que roda na v0.1).

## Ligar em produção

```
BX_RADAR_SCHEDULER=true            # coleta dentro da API; várias instâncias → uma coleta por vez (advisory lock)
BX_RADAR_IG_USER_ID=...            # ID da conta Instagram Business da Binary
BX_META_TOKEN=...                  # cofre; token com instagram_basic + pages_read_engagement
BX_RADAR_AI_KEY=...                # cofre; chave com política só de chat (sem carteira/cartão)
```

Depois: Integrações → `radar_ai` → dry_run → on. Sem agendador interno: `bx radar-collect` no cron a cada 15 min.

## Limites conhecidos

- Sites montados só por JavaScript (SPA) entregam pouco texto; render com navegador headless é o próximo passo.
- Sites que bloqueiam robôs (ex.: swan.io) ou com firewall (403) ficam com o motivo registrado na fonte.
- Os níveis dos concorrentes vêm de material público, muitas vezes do próprio fornecedor: revisar.
