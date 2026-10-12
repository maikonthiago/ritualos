# RitualOS — Movimento, recuperação e relógios

O módulo **Movimento** reúne as atividades e sinais de bem-estar enviados ao RitualOS, mostra volume semanal e dá contexto aos rituais de hoje. A interface é própria do RitualOS; usa a ideia funcional de consolidar dados e tendências sem reproduzir telas ou identidade visual de outros aplicativos.

## Agente de treino

A geração de plano tenta usar exclusivamente o Ollama local em `http://127.0.0.1:11434/api/generate`, com `qwen2.5:1.5b` por padrão. A URL é limitada a endereços loopback, privados/link-local ou nomes internos de uma única parte; destinos públicos não são chamados. Não há chamada a API paga neste fluxo. Ajustes opcionais: `TRAINING_AGENT_URL`, `TRAINING_AGENT_MODEL` e `TRAINING_AGENT_TIMEOUT`.

A resposta do modelo é JSON e precisa passar validação semântica do servidor. O calendário é definido no servidor e a distribuição inicial é 3 cardio, 2 força, 1 recuperação e 1 descanso, com no máximo 2 sessões de qualidade. O agente considera atividades recentes, dados de recuperação disponíveis, objetivo informado e, quando presente, o check-in de humor do RitualOS. Se o modelo local estiver indisponível ou retornar um plano inválido, o sistema usa um plano determinístico conservador, identificado por `generation_mode=deterministic_fallback`.

O indicador “Recuperação RitualOS” é um proxy explicável construído a partir dos campos disponíveis; não é diagnóstico nem equivale a um índice de fabricante. Sem dados suficientes o painel mostra “Dados insuficientes”. A orientação não substitui treinador ou profissional de saúde.

## Importação e protocolo de dispositivo

Na tela `/fitness`, o usuário autenticado pode importar JSON normalizado com até 100 amostras por lote. Fontes aceitas: `manual`, `apple_health`, `health_connect`, `garmin`, `amazfit`, `xiaomi`, `strava` e `watch`. Campos reconhecidos incluem data, modalidade, duração, distância, FC média/máxima/em repouso, HRV e linha de base, sono, passos, gasto energético, carga, recuperação, estresse, VO₂max e esforço percebido (RPE). Reimportações são idempotentes por usuário, fonte e identificador externo.

Um cliente companion pode pedir código temporário pelo endpoint autenticado `POST /api/fitness/pairing`. O código expira em cinco minutos. Para concluir o pareamento, envie `POST /api/fitness/pairing/confirm` com `code`, `device_id`, `device_name` e `platform`; a resposta entrega `watch_token` uma única vez. O servidor guarda apenas hashes de identificadores e do token. Envie atividades a `POST /api/fitness/sync` com o header `X-RitualOS-Watch-Key: <watch_token>` e um objeto JSON `{ "activities": [...] }`. A conta pode revogar o dispositivo no painel; revogar encerra novos syncs sem remover atividades já importadas.

**Estado de integração:** o contrato de pareamento/sync e a importação JSON estão implementados no backend e na tela do RitualOS. Não acompanha um app nativo companion, OAuth de fabricante ou SDK de Apple Health/Health Connect; portanto, o código de pareamento sozinho não ativa Garmin, Apple Watch, Fitbit, Zepp ou outro relógio. A importação manual JSON funciona já; conexão direta exige adicionar o cliente nativo/integração oficial e as respectivas permissões do fornecedor. Não armazenar credenciais de relógios ou serviços de saúde no JSON.

## Endpoints autenticados

| Método | Endpoint | Uso |
|---|---|---|
| `GET` | `/api/fitness/dashboard` | Métricas, dispositivos e atividades do usuário atual |
| `POST` | `/api/fitness/import` | Importação normalizada JSON |
| `POST` | `/api/fitness/plan` | Gerar ou obter plano semanal com objetivo opcional |
| `POST` | `/api/fitness/pairing` | Emitir código de pareamento de curta duração |
| `POST` | `/api/fitness/devices/{id}/revoke` | Revogar dispositivo do próprio usuário |
| `POST` | `/api/fitness/pairing/confirm` | Concluir pareamento usando código temporário |
| `POST` | `/api/fitness/sync` | Ingestão autenticada com token do dispositivo |

Dados biométricos são limitados ao `user_id` e às rotas autenticadas. Os identificadores externos são hash para deduplicação; os valores necessários para tendências são preservados com a fonte e a data.
