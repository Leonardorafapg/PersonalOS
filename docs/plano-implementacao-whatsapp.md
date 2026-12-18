# Plano de implementação: WhatsApp no Personal OS

Data: 2026-12-14. Substitui a ordem de execução de `plano-whatsapp-seguranca.md`, que continua valendo como
referência dos itens S1 a S12.

## Onde estamos

| Peça | Situação |
|---|---|
| Código (backend, 6 ferramentas MCP, tela WhatsApp, migração 0003) | Pronto na máquina local, sem commit |
| Testes | 54 passam, com a Evolution simulada. Nunca testado contra a instância real |
| API no Railway | No ar (`/health` 200), ainda com a versão sem WhatsApp |
| VPS Hostinger | KVM 2, Ubuntu 24.04 com Easypanel, rodando. A Evolution fica dentro do Easypanel (a API da Hostinger não a enxerga) |
| Firewall da Hostinger | Nenhum. De fora respondem 22, 80, 443 e 3000; 5432, 6379 e 8080 não respondem |
| Endereço e versão da Evolution | Ainda não conferidos |

## Fase 1: conferir a Evolution

1. No Easypanel, no serviço da Evolution, confirmar o domínio com `https`.
2. Abrir esse domínio no navegador: a resposta mostra a versão (o código espera a v2).
3. No Manager da Evolution, anotar o nome da instância, conferir que está `open` e copiar o token **da instância**.

Pronto quando: há URL `https`, versão v2 e instância conectada.

## Fase 2: fechar o básico de segurança (antes de ligar o WhatsApp)

1. Senha do Personal OS longa e única.
2. `JWT_SECRET` no Railway com 32 caracteres ou mais. Se precisar trocar, o app e o Claude pedem login de novo.
3. Limite de tentativas de login (S3): corrigido no código com um limite por conta; vai junto no commit da fase 3.

Pronto quando: os itens 1 e 2 estão feitos.

## Fase 3: publicar

1. Commit apenas dos arquivos do WhatsApp (as pastas `financeiro-hamburgueria`, `identidade-visual`, `reports` e
   `research_notes` ficam de fora).
2. No Railway, serviço `api`: `EVOLUTION_URL`, `EVOLUTION_API_KEY`, `EVOLUTION_INSTANCE`.
3. Push e deploy. A migração 0003 roda no boot e só cria a tabela `wa_files`.

Pronto quando: `/health` responde e a tela **WhatsApp** mostra "conectado".

Para voltar atrás: apagar `EVOLUTION_API_KEY` desliga o recurso sem novo deploy de código.

## Fase 4: ligar no Claude e testar com a instância real

1. Reconectar o conector do Personal OS para as ferramentas novas aparecerem.
2. Deixar `whatsapp_send_text` e `whatsapp_send_media` em **pedir aprovação**.
3. Testar nesta ordem, sempre para o seu próprio número:

| Teste | O que confirma |
|---|---|
| "Qual o status do meu WhatsApp?" | URL, token e instância |
| Buscar um contato e ler as últimas mensagens | formato de `findChats`, `findContacts`, `findMessages` |
| Enviar um texto | `sendText` |
| Enviar imagem por link | a VPS consegue baixar o link |
| Enviar vídeo e documento por upload | envio em base64 e limite de tamanho |
| Enviar um áudio | `sendWhatsAppAudio` (mensagem de voz) |

A leitura é a parte com maior chance de ajuste, porque o formato da resposta muda entre versões da Evolution.

Pronto quando: os seis testes passam e os envios aparecem em **Atividade**.

Pareamento do celular (2026-12-18): a tela **WhatsApp** ganhou o botão *Conectar WhatsApp* com QR code
(`GET /whatsapp/qrcode`). Se o status estiver `close`, é por aí que se liga o número, sem abrir o Manager da
Evolution. Ainda não testado contra a instância real.

## Fase 5: endurecer a VPS

1. Confirmar que o painel do Easypanel abre por um domínio em `https`.
2. Criar firewall na Hostinger liberando só 22, 80 e 443, e então aplicar (fecha a porta 3000).
3. Testar de novo o painel, a Evolution e o SSH. Se algo falhar, desativar o firewall.
4. SSH só com chave; backup do volume da Evolution.

Antes de aplicar, conferir se outro serviço da VPS usa alguma porta além dessas.

## Depois

Tokens com expiração e renovação automática, escopos separados e revogação por conector (S2, S5, S9), 2FA (S4).
