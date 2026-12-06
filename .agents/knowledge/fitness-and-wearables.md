# Conhecimento do módulo Fitness do RitualOS

## Propósito e proveniência

Este módulo combina tarefas/rituais do RitualOS com a ideia geral de integrar relógio, treino e recuperação apresentada no [vídeo enviado pelo usuário](https://youtu.be/A3OYkdhKfvI?is=6nA8fnXYPMnthCUm), mais padrões de integração e prescrição dos projetos internos Pace Hunter (`.agent/knowledge-base/MULTI_WATCH_ECOSYSTEM.md`, `TRAINING_AGENT_2026-10-01.md`, `PACEMASTER_CONTRACT_2026-10-02.md`, `LOCAL_MODEL_DECISION_2026-10-04.md`) e Strydeck (`backend/ai_coach.py`). Os princípios de adaptação após feedback foram consultados no projeto Thiago Lobo Personal (`.agent/knowledge-base/patterns/POST_WORKOUT_FEEDBACK_AND_TRAINING_ADAPTATION_2026-09-23.md`).

Não importar para este módulo registros pessoais, anamnese, avaliações individuais, receitas/dietas ou alegações clínicas do corpus de avaliação do Thiago Lobo Personal. Usar apenas conhecimento generalizável e manter dados do usuário isolados por `user_id`.

## Fontes e integração

- Cada amostra deve preservar fonte, data e dispositivo; não misturar nem duplicar métricas silenciosamente.
- Usar valores brutos disponíveis (duração, distância, FC, HRV, sono, passos, RPE) para criar uma série consistente própria do RitualOS. Identificar claramente valores recebidos do fabricante e estimativas calculadas pelo RitualOS.
- O score de recuperação RitualOS é apenas um proxy transparente e limitado. Não é diagnóstico, dado clínico, nem o mesmo score calculado por Garmin, Whoop, Bevel ou outro fabricante.
- APIs diretas, OAuth e sync em nuvem exigem acesso/credenciais oficiais da plataforma. O protocolo de sync do RitualOS não implica compatibilidade já homologada com esses serviços.
- Uma atividade enviada mais de uma vez deve ser atualizada idempotentemente pela combinação de usuário, fonte e identificador externo.
- **Strava API (política de 2026):** nunca enviar dados Strava nem derivados ao agente de treino, mesmo se local; não usar em métricas de recuperação/carga, análises, agregação ou combinação com outras fontes. Apresentar apenas em lista isolada ao próprio usuário. Preferir resposta efêmera sem persistência (o limite permitido de cache é 7 dias, não uma meta); desconectar deve revogar e apagar dados locais. A exceção do Strava MCP não autoriza acesso comercial/de terceiros pelo RitualOS.
- Rejeitar importação manual/companion rotulada como `strava`; aceitar esse provedor apenas pelo fluxo OAuth dedicado, para preservar consentimento, escopos, cache e exclusão.

## Treinos e agente local

- Ancorar recomendações em histórico recente, objetivo explicitamente informado e dados de recuperação disponíveis. Nunca inventar histórico ou métricas.
- Atribuir datas e validar estrutura no servidor, não delegar o calendário ao modelo.
- Preferir inferência local Ollama (`TRAINING_AGENT_URL`, padrão `http://127.0.0.1:11434/api/generate`; modelo padrão `qwen2.5:1.5b`) com resposta estruturada, timeout e validação semântica.
- Modelo indisponível ou resposta inválida: usar plano determinístico conservador, identificando `generation_mode=deterministic_fallback`. Não chamar IA externa paga neste fluxo.
- Limitar sessões intensas, progredir gradualmente, manter descanso e explicitar dose/intensidade. Feedback pós-sessão é autorrelato e poderá orientar apenas uma nova geração futura, sem alterar retroativamente planos nem bloquear o registro da atividade.

## Segurança e limites

- O módulo oferece orientação geral de condicionamento, não diagnóstico ou tratamento.
- Nunca prescrever treino máximo, até a falha ou como tratamento de dor/doença. Recomendar interromper diante de dor aguda, tontura ou mal-estar e procurar profissional apropriado.
- Não expor chaves de dispositivo novamente após o pareamento; armazenar somente hash do token e aplicar rate limit.
- Importar somente campos necessários. Não armazenar credenciais de serviços de saúde em `raw_data`.

## Interface

Criar uma experiência original para Ritmos e Rituais, com métricas legíveis e explicação de proveniência. Usar Bevel/Whoop apenas como referência funcional de consolidação e tendências; não copiar identidade, layout, cores, hierarquia, iconografia ou apresentação distintiva de terceiros.

## Engenharia, interface e segurança

- Dividir mudanças em incrementos pequenos e reversíveis; reutilizar dependências e padrões existentes. Critérios de aceite descrevem comportamento observável e estados de carregamento, vazio, erro e sucesso. Preservar validação, acessibilidade, autorização por usuário e tratamento de falhas ao simplificar.
- Cobrir o fluxo de usuário com testes proporcionais: autorização, dados ausentes/inválidos, falhas e isolamento entre usuários. Revisar o diff completo contra os critérios e registrar o que não foi testado.
- Revisão visual usa conteúdo sintético em telas estreitas e largas; confere hierarquia, legibilidade, contraste, foco/teclado, alvos e estados. Nunca usar dados reais de saúde em capturas ou ferramentas de auditoria.
- Auditoria estática de segurança é somente leitura. Não executar o app, comandos do alvo, builds, testes, hooks, payloads ou integrações. Um achado requer evidência de entrada, autorização/limite, recurso e consequência; registrar confiança e lacunas, sem chamar suspeita de vulnerabilidade confirmada.
- Contexto de IA contém somente dados necessários do usuário autenticado, preservando proveniência. Strava é exceção absoluta: não inserir atividades ou derivados em contexto, prompt, agregação ou plano.
