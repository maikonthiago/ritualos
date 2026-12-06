# RitualOS — Movimento, recuperação e relógios

O módulo **Movimento** reúne as atividades e sinais de bem-estar enviados ao RitualOS, mostra volume semanal e dá contexto aos rituais de hoje. A interface é própria do RitualOS; usa a ideia funcional de consolidar dados e tendências sem reproduzir telas ou identidade visual de outros aplicativos.

## Agente de treino

A geração de plano tenta usar exclusivamente o Ollama local em `http://127.0.0.1:11434/api/generate`, com `qwen2.5:1.5b` por padrão. A URL é limitada a endereços loopback, privados/link-local ou nomes internos de uma única parte; destinos públicos não são chamados. Não há chamada a API paga neste fluxo. Dados da Strava são expressamente excluídos de qualquer contexto do agente, métricas ou agregações. Ajustes opcionais: `TRAINING_AGENT_URL`, `TRAINING_AGENT_MODEL` e `TRAINING_AGENT_TIMEOUT`.

A resposta do modelo é JSON e precisa passar validação semântica do servidor. O calendário é definido no servidor e a distribuição inicial é 3 cardio, 2 força, 1 recuperação e 1 descanso, com no máximo 2 sessões de qualidade. O agente considera atividades recentes, dados de recuperação disponíveis, objetivo informado e, quando presente, o check-in de humor do RitualOS. Se o modelo local estiver indisponível ou retornar um plano inválido, o sistema usa um plano determinístico conservador, identificado por `generation_mode=deterministic_fallback`.

O indicador “Recuperação RitualOS” é um proxy explicável construído a partir dos campos disponíveis; não é diagnóstico nem equivale a um índice de fabricante. Sem dados suficientes o painel mostra “Dados insuficientes”. O dashboard exibe a origem e a data disponíveis para os sinais recentes. A orientação não substitui treinador ou profissional de saúde.

Cada plano apresenta os fatos de contexto e proveniência disponíveis, sem expor raciocínio interno do modelo. Após uma sessão não-rest do plano, o usuário pode registrar um autorrelato (mais fácil, como planejado, mais difícil ou não realizado). Só são guardados estado, usuário, plano e data; não há campo de texto clínico. O feedback é restrito ao plano/usuário, é corrigível e não altera o plano existente. Dois ou mais relatos de sessões concluídas como mais difíceis orientam uma versão futura conservadora, apenas quando o usuário solicitar nova geração. Isso não é avaliação médica.

## Importação e protocolo de dispositivo

Na tela `/fitness`, o usuário autenticado pode importar JSON normalizado com até 100 amostras por lote. Fontes aceitas na importação são `manual`, `apple_health`, `health_connect`, `garmin`, `amazfit`, `xiaomi` e `watch`; **Strava não pode ser importada manualmente**, usa OAuth próprio. Campos reconhecidos incluem data, modalidade, duração, distância, FC média/máxima/em repouso, HRV e linha de base, sono, passos, gasto energético, carga, recuperação, estresse, VO₂max e esforço percebido (RPE). Reimportações são idempotentes por usuário, fonte e identificador externo.

Um cliente companion pode pedir código temporário pelo endpoint autenticado `POST /api/fitness/pairing`. O código expira em cinco minutos. Para concluir o pareamento, envie `POST /api/fitness/pairing/confirm` com `code`, `device_id`, `device_name` e `platform`; a resposta entrega `watch_token` uma única vez. O servidor guarda apenas hashes de identificadores e do token. Envie atividades a `POST /api/fitness/sync` com o header `X-RitualOS-Watch-Key: <watch_token>` e um objeto JSON `{ "activities": [...] }`. A conta pode revogar o dispositivo no painel; revogar encerra novos syncs sem remover atividades já importadas.

**Estado de integração:** o contrato companion está implementado. O fluxo Strava OAuth está implementado, mas só é ativado quando o administrador cadastrar `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` e `STRAVA_REDIRECT_URI` no ambiente. Consulta até 100 atividades ao vivo para uma lista isolada do próprio usuário; não persiste as atividades. Solicita `activity:read` por padrão; `activity:read_all` é opcional e mais amplo. Desconectar revoga o token e apaga qualquer dado legado local. A política atual não permite usar os dados Strava em IA, recuperação, carga, análise ou combinação com outras fontes. Garmin depende de candidatura; COROS MCP ainda requer implementação própria; Zepp/Amazfit depende de acesso de parceiro ou cliente Zepp OS; Zeblaze não publica API cloud documentada. Não acompanha app nativo companion nem SDK iOS/Android. Não armazenar credenciais de relógios ou serviços de saúde no JSON.

## Endpoints autenticados

| Método | Endpoint | Uso |
|---|---|---|
| `GET` | `/api/fitness/dashboard` | Métricas, dispositivos e atividades do usuário atual |
| `POST` | `/api/fitness/import` | Importação normalizada JSON |
| `POST` | `/api/fitness/plan` | Gerar ou obter plano semanal com objetivo opcional |
| `POST` | `/api/fitness/plan/feedback` | Registrar ou corrigir feedback de uma sessão do plano autenticado |
| `POST` | `/api/fitness/pairing` | Emitir código de pareamento de curta duração |
| `POST` | `/api/fitness/devices/{id}/revoke` | Revogar dispositivo do próprio usuário |
| `POST` | `/api/fitness/pairing/confirm` | Concluir pareamento usando código temporário |
| `POST` | `/api/fitness/sync` | Ingestão autenticada com token do dispositivo |
| `GET` | `/api/fitness/strava/connect` | Iniciar OAuth Strava do usuário atual; `?private=1` pede permissão adicional |
| `GET` | `/api/fitness/strava/callback` | Callback OAuth validado com state |
| `POST` | `/api/fitness/strava/sync` | Sincronizar atividades Strava para lista isolada |
| `POST` | `/api/fitness/strava/disconnect` | Revogar autorização e apagar qualquer registro legado local |

Dados biométricos são limitados ao `user_id` e às rotas autenticadas. Tokens OAuth são cifrados pelo servidor. Os identificadores externos de fontes importadas são hash para deduplicação; dados Strava são retornados sem cache persistente, em painel próprio, e nunca participam de tendências ou planos. O expurgo diário de sete dias também remove registros legados eventualmente presentes.

A tabela `fitness_plan_feedback` armazena somente autorrelatos categóricos, com unicidade por usuário/plano/data. A inicialização existente usa `db.create_all()` e cria essa tabela ausente sem alterar as demais tabelas. O resumo de adaptação usa feedback do mesmo usuário nos últimos 28 dias, conta no máximo um relato por data (o mais recente) e nunca lê registros Strava. Um job diário remove relatos fora da janela; os planos preservados não são modificados.
