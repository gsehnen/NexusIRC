# Comandos dos menus do NexusIRC

## Perfil e comandos locais

**Editar perfil** salva os dados da rede. **Conectar** inicia a sessão com o perfil salvo. As credenciais PASS / ZNC, NickServ e OPER podem ficar no chaveiro do sistema. A senha SASL vale apenas para a sessão.

| Ação | Resultado |
|---|---|
| `/query nick` ou **Abrir PVT** | Abre o privado |
| `/away [motivo]` ou **Away** | Marca a ausência e publica o motivo em cada canal da rede após confirmação |
| `/back` ou **Voltar** | Remove a ausência e avisa os canais após confirmação |
| `/part` ou **Sair do canal** | Envia PART e fecha a conversa após a confirmação do servidor |
| `/quit [motivo]` ou **Desconectar** | Envia QUIT com o motivo ou a mensagem de saída do perfil e encerra a conexão |
| **Editar perfil → Senha PASS / ZNC** | Salva, substitui ou apaga a senha usada na conexão TLS. Também é possível salvar ao conectar |
| Saídas e remoções | Mostra o motivo de QUIT, PART e KICK quando a rede o envia. No kickban, exibe também o MODE com a máscara recebida |
| Tópico do canal | Mostra o autor, a data e a hora local da alteração quando informados pela rede |
| **Remover rede…** | Exclui o perfil após confirmação e mantém os logs gravados em **Logs** |
| **Logs → Limpar logs…** | Apaga os registros filtrados da rede em todas as páginas após confirmação |
| `/clear` | Limpa a janela atual e preserva os logs |
| `/help` | Lista os atalhos principais |
| **Configurações → Aliases** | Permite criar atalhos por rede com texto, comandos e cores IRC |
| **Configurações → Favoritos** | Abre canais salvos e configura entrada automática por rede |
| **Configurações → Não perturbe** | Silencia alertas do sistema e oferece exceções para menções e privados |
| **Configurações → Menções** | Pesquisa as últimas 300 menções desta execução |
| **Configurações → Ignorados** | Filtra mensagens de nicks escolhidos na rede atual |
| **Configurações → Exportar perfis** | Salva dados básicos das redes e canais em JSON sem senhas |
| **Banimentos** | Consulta a lista com `MODE #canal +b` e permite adicionar ou remover uma máscara com confirmação |
| **Oferecer NexusIRC** | Mostra a versão e os links antes de enviar à conversa selecionada |
| **Informações da máquina** | Mostra uma prévia com sistema, kernel, modelo da CPU, núcleos, RAM, tempo ligado e versão do cliente |
| Clicar em um link no canal ou no tópico | Exibe o destino no aviso **Link externo** e abre o navegador apenas após confirmação |
| **Formatar** | Aplica cores e estilos à seleção ou ao texto que você digitar a seguir |
| **Ctrl+B**, **Ctrl+I**, **Ctrl+U** | Alternam negrito, itálico e sublinhado |
| **Ctrl+K**, **Ctrl+R**, **Ctrl+O** | Escolhem a cor, invertem as cores e restauram o texto normal, respectivamente |

## Consultas de usuário

| Ação | Comando enviado |
|---|---|
| Clique no autor da mensagem, `/whois nick`, `/whos nick` ou `/w nick` | `WHOIS nick` |
| WHOIS detalhado ou `/ww nick` | `WHOIS nick nick` |
| **CTCP** ou `/ctcp nick PING` | Pedido CTCP em mensagem privada |

No privado, o WHOIS sem parâmetros consulta o nick da conversa. O resultado aparece na janela **WHOIS · nick**. O menu [CTCP](https://modern.ircdocs.horse/ctcp.html) também aceita TIME, VERSION e CLIENTINFO.

## Canal

O cliente lê PREFIX e CHANMODES, acompanha NAMES e MODE e consulta os modos ao entrar. O menu **IRCd** segue os [modos de canal do UnrealIRCd](https://www.unrealircd.org/docs/Channel_modes). O servidor confirma a autorização final.

| Ação | Acesso direto estimado |
|---|---|
| Voice | Halfop, op, admin ou owner |
| Halfop e op | Op, admin ou owner |
| Admin | Owner |
| Kick | Halfop ou superior, respeitando a proteção do alvo e o modo +Q |
| Ban | Halfop ou superior, respeitando a proteção do alvo |
| Alterar tópico | Membro quando o canal permite ou halfop e superiores com +t |

**Services** usa o bot configurado para `/cs`. A conta pode ter permissões independentes das do IRCd. Para verificar a configuração local, use `/cs HELP` e `/cs HELP BAN`.

| Opção | Mensagem para ChanServ |
|---|---|
| Dar ou remover owner | `OWNER #canal nick` ou `DEOWNER #canal nick` |
| Dar ou remover admin | `PROTECT #canal nick` ou `DEPROTECT #canal nick` |
| Dar ou remover op | `OP #canal nick` ou `DEOP #canal nick` |
| Dar ou remover halfop | `HALFOP #canal nick` ou `DEHALFOP #canal nick` |
| Dar ou remover voice | `VOICE #canal nick` ou `DEVOICE #canal nick` |
| Kick | `KICK #canal nick motivo` |
| Kickban | `BAN #canal nick motivo` |

A ação Kickban envia um único comando. A expulsão junto com o banimento depende da [configuração do BAN no ChanServ](https://github.com/anope/anope/blob/2.0/modules/commands/cs_ban.cpp).

## IRCop e avisos

Em **Configurações → IRCop**, selecione o perfil e configure OPER mesmo sem conexão. Para autenticação imediata, use **Autenticar agora** com TLS. Consulte o resultado e os modos de usuário em **Avisos gerais → Avisos**. A aba **IRCop** aparece após a confirmação de operador pelo servidor e fecha ao perder esse status ou desconectar. Ela recebe SNOTICES e notices identificados como mensagens de operador. As respostas de OperServ ficam em **Avisos dos serviços**.

Assim que o servidor confirmar o status de operador, o menu do nick oferece CHGHOST, CHGIDENT, CHGNAME, SAJOIN, SAPART, TEMPSHUN e KILL com o alvo preenchido. Revise os parâmetros antes de confirmar. As permissões dependem da [operclass configurada na rede](https://www.unrealircd.org/docs/Operclass_permissions).

### Conversas e moderação

Cada conversa guarda o rascunho enquanto estiver aberta. Use Tab para alternar entre os nicks que começam com o trecho digitado. No corpo da mensagem, clique com o botão direito e escolha Responder. O trecho citado aparece acima do campo de texto. Digite sua resposta normalmente. Clique em × ou pressione Esc para cancelar a referência e manter o rascunho. Em redes sem suporte à referência, o destinatário recebe o nick seguido da resposta. Em redes com tags IRCv3, a resposta pode levar à original enquanto ela estiver carregada.

No menu do canal, escolha Silenciar canal por uma hora e defina se deseja receber menções. Na reprodução da ZNC, o resumo indica quantas mensagens, menções e mudanças de tópico chegaram. Clique no resumo para ir à primeira menção. Um separador marca as mudanças de dia.

Use o menu do canal para inspecionar modos ou pesquisar o histórico de moderação. Ao aplicar um ban por máscara, confira quem corresponde e quantos usuários têm host desconhecido. Abra Ver ficha no menu do nick para consultar a conta e os cargos em comum. Digite `/visto Ana` para consultar a última atividade que o cliente observou na rede.

Antes de enviar ao canal um trecho copiado de um privado, confirme o destino. Ao clicar em um link, confira o domínio ou escolha Copiar endereço.

Digite `/list` para consultar os canais da rede ativa. Pesquise por nome ou tópico, clique no cabeçalho para ordenar e dê dois cliques em qualquer coluna para entrar. Passe o mouse sobre um tópico longo para ler o texto completo.

Ao lado de **Formatar**, escolha **Cor padrão** para definir a cor das suas mensagens em canais e privados. A escolha vale para as próximas sessões. Escolha **Padrão** para restaurar a cor original. Use **Away** e **Voltar** nessa mesma barra.
