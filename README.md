# NexusIRC

[![Testes e segurança](https://github.com/gsehnen/NexusIRC/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/gsehnen/NexusIRC/actions/workflows/ci.yml)
[![Licença GPLv3](https://img.shields.io/badge/licença-GPLv3-blue)](LICENSE)

Cliente IRC desktop em Python e Qt para Ubuntu/Linux, com suporte a UnrealIRCd, serviços de rede e ZNC.

[Baixar o NexusIRC](https://github.com/gsehnen/NexusIRC/releases/latest) · [Novidades](CHANGELOG.md) · [Discussões](https://github.com/gsehnen/NexusIRC/discussions) · [Relatar um problema](https://github.com/gsehnen/NexusIRC/issues/new/choose) · [Contribuir](CONTRIBUTING.md)

O projeto está em fase inicial. A rede IRC verifica as permissões de cada comando.

![Interface NexusIRC com dados fictícios](docs/preview.png)

## Instalação (Ubuntu 22.04/24.04)

Use Python 3.10 ou superior, um ambiente gráfico e acesso ao PyPI para baixar PySide6 Essentials e keyring. Para guardar senhas, use o chaveiro do sistema compatível com Secret Service. Execute o cliente com sua conta normal de usuário.

```bash
sudo apt update
sudo apt install -y git python3 python3-venv
git clone https://github.com/gsehnen/NexusIRC.git
cd NexusIRC
chmod +x install.sh run.sh
./install.sh
./run.sh
```

O instalador usa o Python 3.10+ com SQLite e SSL disponível no ambiente ou em `/usr/bin/python3`. Ele prepara a pasta `.venv` e cria atalhos no menu de aplicativos e na área de trabalho configurada pelo XDG. Se o Ubuntu pedir autorização, clique com o botão direito no ícone e escolha **Permitir iniciar**. Se a área de trabalho estiver desativada, use o menu de aplicativos.

Os atalhos apontam para o `run.sh` nesta pasta. Se mudar o projeto de lugar, rode `./install.sh` de novo. Para abrir pelo terminal após a instalação, basta executar `./run.sh`.

Em uma instalação mínima, se o Qt informar falta de dependências do plugin xcb, instale os pacotes indicados no erro. Dependências frequentes: `sudo apt install libxcb-cursor0 libgl1 libegl1`. Em ambientes Wayland, o Qt seleciona o plugin de plataforma conforme o ambiente. Não execute como root.

Alternativa sem script:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m nexusirc
```

## Atualizações

Em **Configurações → Atualizações**, confira a versão, leia as novidades e use **Baixar atualização**. O NexusIRC consulta a [última versão pública](https://github.com/gsehnen/NexusIRC/releases/latest) no GitHub uma vez ao dia enquanto está aberto. Desmarque a consulta diária para usar apenas a verificação manual. A consulta usa HTTPS e não envia nicks, perfis, mensagens nem credenciais de IRC.

O download exige uma versão protegida no GitHub e confere o tamanho e o SHA-256 do pacote antes de salvá-lo. Feche o NexusIRC, extraia o arquivo \`NexusIRC-X.Y.Z.tar.gz\` em uma pasta nova e execute \`./install.sh\` nela. Mantenha a nova pasta, pois os atalhos passam a apontar para ela. Os perfis, logs e senhas ficam fora da instalação. O aplicativo não executa os downloads.

Se usa o repositório Git, mantenha suas alterações em uma branch de trabalho. Com a árvore limpa na branch desejada, rode \`git pull --ff-only\` e \`./install.sh\`. Para publicar uma atualização, consulte o [guia de versões](docs/RELEASES.md).

## Primeira conexão

1. Clique em **Nova rede**.
2. Para IRC direto, informe o hostname, a porta (normalmente 6697 para TLS), o nick e ident.
3. Para ZNC ou servidores com senha, marque **Pedir senha PASS / ZNC ao conectar**. Para SASL PLAIN, preencha a conta SASL. As duas opções exigem TLS.
4. Informe os canais iniciais separados por vírgula, se desejar. Com ZNC, deixe em branco se o bouncer já mantém esses canais.
5. Clique em **Salvar** e depois em **Conectar**. Quando solicitado, preencha a senha. A ZNC costuma usar o formato `usuario/rede:senha`.

Em **Redes e conversas**, clique com o botão direito na rede para **Editar perfil** ou **Conectar**. Para a ZNC, marque a opção de pedir PASS no perfil. O botão **Conectar** abre o pedido de credenciais quando necessário. O menu de desconexão fica na rede. É possível editar o perfil durante uma sessão. O host, a porta, o TLS e o nick novos passam a valer na próxima conexão.

Em **Editar perfil → Mensagem de saída**, personalize a despedida pública da rede. Ao desconectar, fechar o programa ou usar `/quit`, o NexusIRC envia a mensagem em QUIT. O padrão é “Valeu pelo papo! Até a próxima. • NexusIRC”. Use `/quit Até amanhã!` para escolher outro texto só nessa saída. Em caso de queda de conexão, a despedida pode não chegar à rede.

Para excluir um perfil, clique com o botão direito no nome da rede e escolha **Remover rede…**. Após a confirmação, o cliente encerra a conexão, remove o perfil e os aliases e apaga as senhas dessa rede no chaveiro. Se o chaveiro estiver indisponível, o cliente avisa. Os logs temporários são descartados. Os logs gravados continuam em **Logs** com a indicação **removida**, mesmo se você excluir a última rede.

**Senha do NickServ** é opcional. Ao preenchê-la no perfil, o cliente guarda a senha no chaveiro e envia IDENTIFY ao serviço configurado após o registro na rede, antes de entrar nos canais iniciais. Use **Apagar senha do NickServ** para removê-la. PASS/ZNC e SASL continuam sendo solicitados apenas quando configurados. Não use o campo do NickServ para a senha da ZNC.

As conexões IRC com TLS exigem a versão 1.2 ou superior. O cliente valida o nome do servidor e o certificado com o armazenamento de confiança do sistema. Para certificado privado, configure a CA confiável no sistema.

## Recursos

- Várias redes simultâneas, perfis locais, canais e conversas privadas.
- IRC TCP/TLS, resposta a PING, IRCv3 CAP, server-time, SASL PLAIN via TLS, PASS para ZNC, reconnect com backoff.
- Tema escuro e claro, lista de usuários, pesquisa de histórico carregado (Ctrl+F), autocompletar simples de nicks, notificações se o system tray estiver disponível.
- Cores IRC nos tópicos, mensagens, avisos, WHOIS e logs. O cliente também mostra negrito, itálico, sublinhado e ações /me.
- Nicks clicáveis no canal, cores por cargo, WHOIS e menu de conversa e moderação.
- Histórico SQLite opcional por rede; não guarda conversas de serviços nem comandos do console. Mensagens comuns são gravadas em disco local sem criptografia: habilite apenas se desejar.
- Serviços no menu de contexto dos nicks, painel de IRCop em **Configurações** e abas separadas para **Avisos** e **IRCop**.
- Ao entrar, o tópico aparece no cabeçalho e no chat. Ao sair ou receber um kick, a conversa fecha. Eventos TAGMSG de digitação ficam ocultos.
- Menções ao nick inteiro ganham destaque na mensagem. Privados e canais com menções ficam em negrito até a leitura. O ícone conta as mensagens pendentes em todas as redes. O suporte do dock depende do ambiente gráfico.
- Comandos manuais com /raw e /msg. As permissões dependem da configuração do servidor.

## Redes e conversas

Clique no título de um grupo para recolher ou expandir a lista daquela rede. Quando o grupo está fechado, o número ao lado do título indica quantas mensagens ainda estão por ler.

| Grupo | Conteúdo |
|---|---|
| **Avisos gerais** | **Avisos** e, enquanto a rede confirmar seu status de operador, **IRCop** |
| **Avisos dos serviços** | Conversas dos bots configurados, como NickServ, ChanServ, OperServ e Global |
| **Canais** | Salas abertas na rede |
| **Privados** | Conversas individuais e janelas de WHOIS |

## Cores, privados e ausência

Ao lado de **Entrar em canal**, clique em **Abrir PVT** e informe um nick. Também é possível usar `/query nick`.

No campo de mensagem, clique em **Formatar** antes de digitar ou selecione um trecho para aplicar os estilos. O menu oferece cores de texto e fundo, negrito, itálico, sublinhado, tachado, texto monoespaçado e inversão de cores. Confira a prévia acima do campo. **Limpar formatação** remove os estilos da seleção ou, sem seleção, da mensagem inteira.

Use **Ctrl+B** para negrito, **Ctrl+I** para itálico, **Ctrl+U** para sublinhado e **Ctrl+R** para inverter as cores. **Ctrl+O** volta ao texto normal. No chat e no editor de tópico, **Ctrl+K** abre a paleta quando há um trecho selecionado. Sem seleção, digite os números da cor depois de **Ctrl+K**. Por exemplo, `04,02` produz vermelho sobre azul. Os códigos 00 a 15 seguem a paleta do TLS Script. Os demais seguem a [tabela de cores estendidas do IRC](https://modern.ircdocs.horse/formatting.html#colors).

O NexusIRC verifica o contraste com o fundo de cada trecho. Abaixo de [4,5 para 1](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html), ele clareia ou escurece o texto na tela. O fundo escolhido e os códigos originais da mensagem, do tópico e dos logs são preservados.

Use **Away** ou `/away fui almoçar`. O motivo é público em todos os canais em que você está na rede selecionada. Sem motivo, o cliente anuncia apenas a ausência. Use **Voltar** ou `/back` para anunciar o retorno. O cliente aguarda a [confirmação do servidor](https://modern.ircdocs.horse/#away-message) e envia uma ação por canal, em sequência. A rede pode impedir mensagens em canais moderados.

## Nicks e WHOIS

Clique no nick de quem enviou uma mensagem no canal. A consulta abre **WHOIS · nick** na lista de conversas da rede. As respostas ficam nessa janela e o botão **Abrir PVT** abre o privado. O cliente não salva o WHOIS nos logs.

O botão direito no autor da mensagem ou na lista de usuários dá acesso a conversa, cópia do nick, WHOIS, CTCP e moderação. Um clique duplo na lista abre o privado.

- `/whois amigo`, `/whos amigo` e `/w amigo` fazem a mesma consulta.
- `/ww amigo` envia `WHOIS amigo amigo`. A rede pode retornar mais detalhes, como o tempo de inatividade.
- No privado, use `/w` ou `/ww` sem informar o nick.

As cores indicam o cargo mais alto de cada pessoa naquele canal. Na configuração padrão, aparecem fundador (`~`), administrador (`&`), operador (`@`), meio-operador (`%`), voice (`+`) e usuário sem prefixo. A lista acompanha as mudanças de cargo. Cada mensagem mantém o prefixo do momento do envio.

## Menu do nick e permissões

- **IRCd** mostra as ações diretas permitidas pelo seu cargo no canal, pelos modos conhecidos e pelo cargo do alvo. O botão **Alterar tópico** considera a restrição `+t`. A rede pode impor regras adicionais.
- **Services** envia comandos ao ChanServ configurado, por TLS. O serviço valida o acesso da sua conta separadamente do seu cargo atual no canal. Confira os comandos em [Referência de integração](docs/COMANDOS.md).
- **CTCP** oferece PING, TIME, VERSION e CLIENTINFO. As respostas aparecem no privado. O outro cliente pode optar por não responder.
- **IRCop** aparece no menu do nick após a rede confirmar seu status. As ações abrem um formulário para revisar o alvo, os parâmetros e a confirmação antes do envio.

Use **Configurações → Nomes dos serviços** para ajustar os bots. Os atalhos `/ns`, `/cs`, `/ms`, `/bs`, `/hs`, `/os` e `/gs` continuam disponíveis. Use `/cs HELP` para consultar a sintaxe da sua rede.

## Aliases por rede

Abra **Configurações → Aliases**. Em **Atalho**, digite `/rir1`. Em **Texto ou comando**, escreva `/me ri muito!` ou use os botões de cor e formatação. Confira a prévia, clique em **Salvar aliases** e digite `/rir1` no canal.

O modelo `/me \x0304ri muito com $1-\x0f` exibe a ação em vermelho. Ao digitar `/rir1 Ana e Bia`, o cliente substitui `$1-` por `Ana e Bia`. Use `$1` a `$9` para argumentos separados, `$me` para seu nick e `$chan` para o canal atual. No editor, Ctrl+K insere cor, Ctrl+B negrito, Ctrl+I itálico, Ctrl+U sublinhado e Ctrl+O restaura a formatação normal.

Cada alias expande uma única linha. Os modelos ficam no perfil em texto simples. Não inclua senhas.

## Logs

O botão **Logs** pesquisa nicks e mensagens por rede e conversa, inclusive depois de sair do canal. A busca ignora maiúsculas e códigos de formatação. As páginas mostram até 100 resultados. Ctrl+F continua pesquisando na conversa aberta.

Com a gravação desligada, o cliente mantém as últimas 2.000 mensagens comuns por rede apenas nesta execução. Para conservar as próximas mensagens ao fechar o programa, marque **Guardar logs de canais e privados neste computador** em **Editar perfil**. O histórico anterior continua disponível mesmo ao desativar a gravação. Os registros antigos que só tinham horário permanecem sem data.

**Limpar logs…** exclui os registros da rede, conversa e pesquisa selecionadas em todas as páginas. Para limpar a rede inteira, escolha **Todas as conversas** e deixe a busca vazia. Confira o escopo e a quantidade de registros antes de confirmar. A exclusão é permanente. O cliente compacta o arquivo local após apagar registros em disco. O tamanho no topo da janela considera todas as redes.

A limpeza preserva o texto visível nas conversas abertas. Use `/clear` para limpar apenas a tela da conversa atual.

## Configuração de IRCop

Abra **Configurações → IRCop** e escolha uma rede cadastrada, inclusive offline. Preencha o usuário OPER e a senha. **Salvar** registra o usuário no perfil e a senha no chaveiro. Marque **Autenticar ao conectar nesta rede** se quiser enviar OPER automaticamente. **Autenticar agora** usa a conexão TLS da rede escolhida, sem salvar a senha digitada. O botão **Ferramentas** dá acesso aos comandos de diagnóstico e administração.

A configuração de IRCop é independente por perfil. O servidor precisa confirmar o status de operador para liberar as ações administrativas e exibir a aba **IRCop**. A aba fecha ao perder o status ou desconectar. Cada ação continua sujeita à operclass.

A aba **IRCop** recebe SNOTICE, [avisos de operador do UnrealIRCd](https://www.unrealircd.org/docs/Snomasks) e NOTICE identificados pela rede com a [tag de operador](https://ircv3.net/specs/extensions/oper-tag). A identificação depende do formato e dos recursos oferecidos pela rede. Notices sem identificação de operador ficam em **Avisos**, junto com modos de usuário, respostas de OPER, WALLOPS e erros. Os modos de canal aparecem no próprio canal. Os bots configurados têm conversas em **Avisos dos serviços**.

## Outros comandos

```text
/join #linux
/part
/msg amigo oi
/query amigo
/me entrou na conversa
/notice amigo mensagem
/topic novo tópico
/whois amigo
/mode #linux +m
/raw STATS u
/raw ZNC HELP
/clear
/quit até mais
/help
```

## Estrutura

```text
NexusIRC/
  nexusirc/
    app.py           Interface, conversas e ferramentas de IRCop
    sidebar.py       Grupos de conversas por rede e contagem de mensagens
    auth.py          Chaveiro e configuração de IRCop
    richtext.py      Entrada de códigos IRC e editor de tópico
    icons.py         Ícones de menu e contador de notificações
    channel.py       Permissões e comandos de canal
    aliases.py       Editor e expansão de atalhos
    logs.py          Filtros e pesquisa de conversas
    network.py       Transporte, TLS, CAP, SASL, reconnect
    protocol.py      Parsing IRC, comandos e validação
    whois.py         Respostas de consultas WHOIS
    nexusirc.svg     Ícone da aplicação e dos atalhos
    catalog.py       Catálogo de operações de IRCop
    formatting.py    Cores e formatação IRC
    config.py        Perfis e armazenamento de histórico
    updates.py       Consulta de versões e download verificado
    theme.py         Estilos Qt
  docs/             Documentação e prévia
  tests/            Testes locais
  install.sh
  run.sh
  pyproject.toml
  requirements.txt
```

## Testes

Inclua testes para cada funcionalidade nova e um teste de regressão para cada correção. Para rodar a suíte após a instalação, abra um terminal na pasta do projeto e execute

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
```

Os testes de transporte usam um servidor IRC simulado na máquina local. O teste TLS usa um certificado de laboratório e OpenSSL. Os testes de interface simulam mensagens, cliques, consultas WHOIS e mudanças de cargo nos canais. Os testes de instalação e de Git usam diretórios temporários.

O `.gitignore` exclui o ambiente virtual, caches, arquivos de configuração local, chaves privadas e bancos de histórico. Antes de publicar, confira os arquivos com `git status --short`.

## Comunidade e licença

Use as [Discussões](https://github.com/gsehnen/NexusIRC/discussions) para tirar dúvidas e compartilhar dicas. Consulte o [guia de contribuição](CONTRIBUTING.md), o [código de conduta](CODE_OF_CONDUCT.md) e a [política de segurança](SECURITY.md).

Copyright © 2026 gsehnen. O NexusIRC é software livre sob a [GNU GPL versão 3](LICENSE) (`GPL-3.0-only`). As dependências conservam suas respectivas licenças.

## Limitações e próximos passos

- A validação desta versão usa servidores simulados. A integração completa com a Virtualife, o UnrealIRCd e a ZNC ainda precisa de teste na rede real. O painel de IRCop oferece modelos editáveis dos comandos mais comuns.
- SASL PLAIN é suportado via TLS; SCRAM, EXTERNAL, OAuth, TLS client certificates, DCC, CHATHISTORY/batch, STARTTLS, plugins e importação HexChat ainda não foram implementados.
- Reconexão direta entra nos canais definidos no perfil; em ZNC, o bouncer mantém a sessão. Não há reentrada automática dos canais adicionados manualmente fora dessa lista.
- O histórico local fica em texto simples. As senhas salvas de NickServ e OPER dependem do chaveiro do sistema e de TLS. Ao mudar servidor, porta ou identidade, configure novamente as respectivas credenciais.
- Notificações dependem do suporte do ambiente gráfico. Estilos claro/escuro não são persistidos entre execuções.
- A distribuição para Linux usa um pacote de código-fonte com instalador. A instalação de cada atualização é manual.

## Documentação upstream

- UnrealIRCd: https://www.unrealircd.org/docs/User_%26_Oper_commands
- Guia IRCop: https://www.unrealircd.org/docs/IRCOp_guide
- Permissões: https://www.unrealircd.org/docs/Operclass_permissions
- ZNC: https://wiki.znc.in/
