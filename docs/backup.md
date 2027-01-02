# Backup

- **No servidor:** uma cópia por dia (`/app/bxdata/backup`), conferida depois de gravada; ficam as últimas 7.
- **Fora do servidor:** em Integrações > Backup do banco, o superadmin clica em "Ligar cópia fora do servidor" e guarda o código mostrado.
  A partir daí, toda cópia diária vai criptografada (AES-256-GCM) para a própria caixa do Zoho, em partes de até 9 MB.
- **Não entra na cópia:** chaves do cofre e sessões de login.
- **Restaurar:** na mesma tela, com todas as partes do mesmo dia, o código e a palavra RESTAURAR. O sistema guarda antes uma cópia do banco
  atual, troca tudo numa transação só, expira o que estava aprovado e volta as integrações para dry-run.
- **Servidor novo:** subir o sistema, entrar com o admin inicial, restaurar a cópia e importar as chaves de novo no cofre.
