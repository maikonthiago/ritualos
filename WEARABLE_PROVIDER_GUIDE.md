# Guia de integração de wearables para o RitualOS

**Administrador:** Thiago Lobo Personal
**Produto:** RitualOS
**Escopo:** Garmin, COROS, Strava, Amazfit/Zepp Health e Zeblaze

> **Conclusão executiva:** não existe um único conector público equivalente para as cinco marcas. O RitualOS tem o fluxo OAuth Strava preparado para atividades, mas, pela política vigente, esse dado só pode aparecer em lista separada do próprio usuário: **não pode alimentar o agente de treino, escores, análises ou combinação com outras fontes**. Garmin exige candidatura empresarial; COROS oferece MCP/OAuth self-service por usuário e Partner API para operação multiusuário. Zepp/Amazfit sustenta Mini Program + Side Service local, mas não uma API cloud pública confirmada de histórico; Zeblaze não publica API, com HealthKit iOS apenas indireto quando o app/modelo grava os tipos autorizados.

## 1. Como ler este guia

As citações numeradas remetem à seção [Referências](#referências). A distinção abaixo é essencial:

- **Código da plataforma:** backend, OAuth, armazenamento de tokens, sincronização, webhooks/polling, normalização, consentimento dentro do RitualOS, idempotência, exclusão e observabilidade.
- **Dependência externa:** candidatura, aprovação, contrato, licença, credenciais emitidas pelo fornecedor, revisão do aplicativo, quotas, entitlement de métricas e termos de uso.
- **Dependência móvel/usuário:** instalação do aplicativo da marca ou de um Mini Program, pareamento do relógio, permissões no sistema operacional, execução do app e consentimento individual.

O relatório não inventa endpoints, escopos, prazos ou garantias que não estejam nas fontes fornecidas. Onde a documentação é incompleta, o item é marcado como **não confirmado**.

## 2. Comparação executiva

| Provedor | Rota oficial relevante para RitualOS | Atividade | Sono | FC | HRV | Aprovação/credenciais | Dependência móvel | Limitação decisiva |
|---|---|---:|---:|---:|---:|---|---|---|
| **Garmin** | Connect Developer Program: Health API + Activity API cloud-to-cloud | Sim; Activity API, inclusive FIT/GPX/TCX | Sim, na Health API | Sim | **Não confirmado**: a fonte lista Enhanced Beat-to-Beat Intervals, mas não garante campo HRV | Candidatura empresarial, aprovação e Portal privado; algumas métricas/uso comercial podem exigir licença ou mínimo de dispositivos [1–8] | Não para a rota cloud-to-cloud; sincronização do dispositivo com Garmin Connect é pré-condição | Não é API pública self-service; documentação pública não traz endpoints, scopes, quotas numéricas ou checklist de produção |
| **COROS** | MCP por OAuth 2.0, single-user; Partner API para multiusuário | Sim, detalhes e FIT | Sim | Sim | Sim, incluindo HRV diário e sleep HRV no conjunto publicado | MCP sem candidatura/aprovação; Partner API exige aplicação, verificação e credenciais [9–17] | Não para MCP/Partner API; usuário precisa autorizar a conta | MCP não tem webhooks, nem two-way activity sync, nem GPX; FIT limitado a 50 solicitações/dia |
| **Strava** | API V3 com OAuth 2.0; fluxo RitualOS preparado | Sim, consulta ao vivo isolada | **Não documentado** | Sim, durante atividade | **Não documentado** | App/tiers conforme requisitos vigentes [18–31] | Não para OAuth web | **Não usar em IA/métricas/analytics; política permite cache até 7d, RitualOS não persiste atividades** |
| **Amazfit/Zepp Health** | Zepp OS: Device App + Side Service; API cloud/parceiro precisa ser confirmada | Local no relógio | Local no relógio | Local no relógio | **Não confirmado** | Não há API cloud pública atual/self-service documentada; solicitar programa parceiro/enterprise [32–55] | **Sim:** Mini Program, app Zepp, BLE e execução do Mini Program | A extração histórica de conta não está disponível/documentada; rota local não equivale a OAuth cloud |
| **Zeblaze** | Nenhuma API pública documentada; fallback iOS HealthKit para modelos/app compatíveis | Possível via app/HealthKit, a verificar | Possível via app/HealthKit, a verificar | Possível via app/HealthKit, a verificar | **Não documentado** | Contato B2B/OEM para eventual acesso privado; sem fluxo público [56–68] | **Sim para HealthKit:** iPhone, Zeblaze Fit, pareamento e permissões | Política do Fit descreve saída para terceiro limitada a passos; HealthKit diz apenas “some data”, sem lista de tipos |

### Leitura recomendada da matriz

1. **Strava** é a integração direta mais previsível para um MVP de atividades.
2. **COROS** é o caso mais favorável para ler atividade, sono e HRV por usuário sem aprovação comercial, desde que o RitualOS aceite MCP single-user e polling.
3. **Garmin** pode atender sono, FC, saúde all-day e treinos detalhados, mas a candidatura e o entitlement comercial são parte do produto, não uma etapa opcional.
4. **Zepp** e **Zeblaze** não devem ser tratados como APIs cloud equivalentes às anteriores.
5. **HRV:** somente COROS tem HRV explicitamente listado na rota oficial descrita; Garmin lista Enhanced Beat-to-Beat Intervals sem definir publicamente que seja HRV, Zepp/Amazfit menciona HRV comercialmente mas não oferece API atual pública localizada, e Zeblaze não documenta HRV.

## 3. O que deve existir na arquitetura do RitualOS

Antes dos conectores, o backend deve definir uma abstração por provedor e por tipo de dado:

- `provider_account`: usuário RitualOS, provedor, identificador externo, status de consentimento e data da última sincronização.
- `credential_store`: tokens/segredos cifrados, nunca no navegador, logs ou código-fonte; refresh, expiração e revogação devem ser tratados por provedor.
- `data_capabilities`: atividade, sono, FC, HRV, saúde diária, arquivos e escrita — cada capacidade com estado `suportada`, `não confirmada`, `não disponível` ou `dependente do modelo`.
- `sync_cursor`: janela, paginação, último evento, data de backfill e fonte do registro.
- `provenance`: provedor, identificador original, timestamp, fuso, unidade e nível de granularidade.
- `deletion_queue`: desautorização, desconexão, eliminação de dados derivados e confirmação da operação.

Essa camada evita que o RitualOS apresente “HRV” quando o fornecedor só entregou batimento ou intervalos beat-to-beat não confirmados, e evita prometer a mesma cobertura para todos os modelos.

## 4. Garmin

### 4.1 O que a Garmin oferece

A Garmin documenta o **Garmin Connect Developer Program** como integração empresarial cloud-to-cloud. A **Health API** entrega dados all-day em JSON, incluindo sono, passos, calorias, FC, stress, Pulse Ox, Body Battery, composição corporal, respiração, pressão arterial e Enhanced Beat-to-Beat Intervals; a **Activity API** entrega atividades detalhadas e arquivos FIT, GPX e TCX, para mais de 30 tipos de atividade [1–4].

Os dados só ficam acessíveis depois do consentimento do usuário e depois de o wearable sincronizar com o Garmin Connect. As duas APIs podem oferecer Push ou Ping/Pull e feeds customizáveis; a Garmin também menciona ambiente de avaliação, backfill, amostras e auto-verificação após aprovação [2–4].

### 4.2 Disponibilidade, aprovação e credenciais

A rota não é pública/self-service para qualquer desenvolvedor ou conta pessoal. É destinada a uso empresarial/business e depende de candidatura e aprovação. O FAQ informa confirmação do status da candidatura em até dois dias úteis, acesso posterior ao Developer Portal e convite para uma chamada de integração; isso não é promessa de aprovação, produção ou ativação de uma métrica específica [4].

Todas as APIs do Developer Program usam OAuth 2.0. A documentação aberta não publica client ID, client secret, redirect URI, scopes, URLs de token, refresh-token ou esquema completo de consentimento. Esses valores devem ser obtidos no Portal e no suporte após aprovação [4, 7, 8].

O FAQ informa que não há taxa de licenciamento/manutenção pelo simples acesso ao programa, mas algumas métricas podem exigir licença ou quantidade mínima de dispositivos para uso comercial; a página da Health API especifica pagamento de licença para uso comercial. Portanto, Thiago deve pedir por escrito o preço e as métricas habilitadas para o RitualOS, sem presumir que a candidatura ou a produção sejam gratuitas [2, 4].

### 4.3 Passo a passo curto para Thiago

1. Definir o escopo: **Health API** para sono, FC e métricas all-day; **Activity API** se houver treinos detalhados ou arquivos FIT/GPX/TCX.
2. Enviar a candidatura pelo [contato oficial de desenvolvedores](https://www.garmin.com/en-US/forms/developercontactus/), descrevendo RitualOS, finalidade empresarial, países/usuários, dados necessários, consentimento e volume; informar também número de dispositivos se o produto oferecer wearables [4, 7, 8].
3. Aguardar o retorno de status; registrar que os dois dias úteis publicados são confirmação de status, não aprovação garantida.
4. Após aprovação, entrar no Developer Portal, obter a documentação privada, configurar projeto e credenciais OAuth 2.0; não inventar nomes de campos ou endpoints.
5. Implementar OAuth, consentimento individual, armazenamento seguro, revogação e expiração; nunca pedir ou armazenar senha Garmin.
6. Escolher Push ou Ping/Pull, assinar somente os feeds necessários, testar no ambiente de avaliação e validar consentimento, sincronização atrasada e backfill.
7. Antes de anunciar HRV, pedir confirmação escrita sobre campo/endpoint, equivalência a HRV, modelos, granularidade, latência, licença, quotas e condição de produção.

### 4.4 O que fica no código vs. fora do código

**No código do RitualOS:** OAuth 2.0 conforme a documentação privada; vínculo usuário–conta; tokens cifrados; ingestão Push/Ping-Pull; idempotência; backfill; tratamento do caso em que o wearable ainda não sincronizou; normalização de sono/FC/atividade; revogação e exclusão.

**Fora do código:** candidatura empresarial; aprovação; chamada de integração; credenciais e documentação do Portal; licença/mínimo de dispositivos; entitlement de cada feed e métrica; limites e condições de produção; eventual escolha de Health SDK.

**Mobile:** não é necessário para a rota cloud-to-cloud, mas o Garmin Connect do usuário precisa receber a sincronização do dispositivo. Se o requisito for streaming em tempo real ou controle direto do wearable, a rota é outra: Garmin Health Standard SDK ou Companion SDK, para Android/iOS, também empresarial e com licença ou mínimo de dispositivos no uso comercial [5, 6].

### 4.5 Limitações que devem aparecer no produto

- Não prometer HRV: Enhanced Beat-to-Beat Intervals é a expressão publicada, mas não há definição pública como HRV nem garantia de entitlement ou de disponibilidade por dispositivo [2, 4].
- Não confundir Health API com Activity API: sono está documentado na primeira; treinos detalhados e arquivos, na segunda [2, 3].
- Sincronização com Garmin Connect é pré-condição; latência, SLA, retenção e garantia de entrega não estão publicados nas fontes abertas.
- O acesso de desenvolvimento contra produção é throttled, mas não há quota numérica, paginação, tamanho de webhook ou backoff público a ser assumido [1].
- A integração típica publicada como uma a quatro semanas é referência de integração, não prazo de aprovação, contrato ou ativação de HRV [4].
- Agregadores de saúde não são integração direta da conta Garmin e não devem substituir a candidatura ou os SDKs.

**Decisão para RitualOS:** candidatar Health API + Activity API; usar HRV somente após entitlement escrito. Abrir solicitação separada de Health SDK se streaming/controle direto for indispensável.

## 5. COROS

### 5.1 O que a COROS oferece

A COROS documenta duas rotas diferentes:

- **MCP/OAuth self-service:** endpoint MCP `https://mcp.coros.com/mcp`, consentimento explícito e acesso limitado à conta que autorizou. A documentação anuncia 22 campos, com atividade, detalhes de treino, FIT/GPS, sono, HRV diário, sleep HRV, FC, estresse, recuperação, saúde diária, VO2max, planos e perfil [9, 10, 13, 14].
- **Partner API:** rota para integração multiusuário e operação mais centralizada, com registros de treino, saúde diária, FIT, sincronização de planos/treinos e exportação de GPX/KML, além de webhooks [11, 12].

O MCP também pode criar/atualizar/sincronizar planos e treinos de corrida de rua, trail running e ciclismo; exclusão continua manual no app COROS [10, 13].

### 5.2 Disponibilidade, aprovação e credenciais

Na rota MCP não há candidatura ou aprovação de aplicativo. O OAuth 2.0 oficial usa descoberta; o metadata publica autorização em `https://mcpus.coros.com/oauth2/authorize`, token em `https://mcpus.coros.com/oauth2/token`, revogação em `https://mcpus.coros.com/oauth2/revoke`, resposta `code`, PKCE S256, escopos `openid`, `mcp.tools` e `offline_access`, e registration endpoint em `https://mcpus.coros.com/connect/register` [17]. O metadata não fornece ao RitualOS um client ID, client secret, payload completo de registro ou redirect URI pronto; esses detalhes devem ser obtidos por discovery/registro compatível ou confirmados com a COROS.

A Partner API exige aplicação, empresa registrada, base de usuários demonstrável, representante técnico, requisitos de segurança/privacidade e aceite de termos. O formulário pede empresa, contatos técnicos e redirect URIs OAuth, e a COROS orienta também o envio para `api@coros.com`; as credenciais só são emitidas após verificação. Não há prazo ou aprovação garantida publicados [11, 12].

### 5.3 Passo a passo curto para Thiago — MCP/OAuth

1. Escolher MCP para o MVP em que cada usuário conecta a própria conta; reservar Partner API para multiusuário centralizado, webhooks, two-way sync ou GPX/KML.
2. Implementar no backend OAuth Authorization Code com PKCE S256 e discovery; usar `https://mcp.coros.com/mcp` e não endpoints REST internos não documentados [10, 17].
3. Resolver o registro no `registration_endpoint`, definir redirect URI HTTPS do RitualOS e guardar configuração/segredos somente no backend.
4. Exibir “Conectar COROS”; o usuário faz login, consente e retorna ao callback. Vincular tokens à conta RitualOS correta, nunca a uma conta administrativa compartilhada.
5. Solicitar só os escopos necessários; guardar tokens cifrados, suportar refresh, desconexão e revogação.
6. Após o callback, testar atividade, dados diários, sono e HRV do usuário autorizado; expor no RitualOS apenas dados aprovados.
7. Implementar polling e janelas incrementais; informar que MCP não oferece webhooks.
8. Respeitar FIT de até 50 arquivos por dia e janelas de até sete dias para consultas recentes de health-check e séries de estresse [10, 13, 14].

### 5.4 Passo a passo curto para Thiago — Partner API

1. Preparar descrição do RitualOS, empresa, base de usuários, responsável técnico, arquitetura, privacidade/segurança e redirect URIs.
2. Preencher [Submit an API Application](https://support.coros.com/hc/en-us/articles/17085887816340-Submit-an-API-Application) e enviar os mesmos dados a `api@coros.com` [12].
3. Aguardar verificação e emissão de credenciais; não construir produção supondo que a aprovação ocorrerá.
4. Implementar OAuth multiusuário, refresh/revogação e armazenamento seguro conforme os termos e a documentação recebida.
5. Implementar webhooks e retry; usar `getWorkoutRecords` dentro das janelas permitidas e tratar limite de 1.000 chamadas/minuto, lookback de três meses e GPX/KML até 50 MB [11].

### 5.5 O que fica no código vs. fora do código

**No código:** MCP/OAuth, PKCE, discovery/registro, vínculo por usuário, polling, limites de FIT e janelas de consulta, leitura de atividade/sono/HRV, escrita de planos quando necessária, idempotência, refresh/revogação e UI de desconexão.

**Fora do código:** para MCP, o registro compatível e a eventual confirmação de detalhes não publicados; para Partner API, candidatura, verificação, credenciais, termos, escopos e aprovação de webhooks.

**Mobile:** não é necessário para MCP/Partner API. A rota “COROS app > Profile > Settings > 3rd Party Apps > Data Sync” é indireta e não equivale a API direta do RitualOS; use-a apenas como fallback de usuário, sem prometer sono/HRV [15].

### 5.6 Limitações que devem aparecer no produto

- MCP é **single-user**: cada conta precisa de autorização própria; um token não dá acesso a toda a base [9, 10].
- MCP não oferece webhooks push, sincronização bidirecional de atividade ou importação/exportação GPX; a sincronização será por polling [10].
- FIT/análises têm limite de 50 solicitações por dia; health-check recente e séries de estresse têm janela máxima de sete dias [10, 13, 14].
- Partner API descreve resumo de treino em aproximadamente cinco minutos com retry; isso não é streaming em tempo real [11].
- Escrita é restrita aos tipos de plano/treino publicados; apagar plano ou treino continua exigindo o app COROS [10, 13].
- Não há, nas fontes consultadas, preço, SLA, limite de usuários ou catálogo REST completo público.

**Decisão para RitualOS:** usar MCP/OAuth como primeira integração COROS para atividade, sono e HRV por usuário; preparar Partner API em paralelo somente se escala, webhooks, GPX ou operação centralizada justificarem a candidatura.

## 6. Strava

### 6.1 O que a API pública entrega

A Strava oferece a **API V3** pública para apps de terceiros, com OAuth 2.0 e endpoints de atleta, atividades, rotas, segmentos e equipamentos [18–21]. Com `activity:read`, o RitualOS pode ler atividades visíveis a Everyone e Followers; `activity:read_all` acrescenta privacy zone e atividades Only You. Streams podem conter tempo, distância, latitude/longitude, altitude, velocidade, batimento cardíaco durante a atividade, cadência, watts, temperatura, movimento e inclinação [20].

A API pública consultada não documenta endpoint ou campo de sono nem HRV/variabilidade da frequência cardíaca. O heart rate encontrado é stream associado à atividade; não é uma série de sono ou recuperação [21]. Portanto, RitualOS não deve prometer sono/HRV via Strava V3.

### 6.2 Disponibilidade, aprovação e credenciais

Para criar uma aplicação é necessária uma assinatura Strava. O portal fornece Client ID, Client Secret, token de acesso, refresh token e Authorization Callback Domain. Aplicações começam em Single Player Mode, com capacidade de um atleta; há upgrade self-service para dez atletas. Acima de dez, o app precisa ser enviado para revisão; não há prazo nem aprovação garantida [19, 22]. A documentação de autenticação usa Authorization Code, `state`, escopos granulares e access token de aproximadamente seis horas; refresh token pode mudar a cada renovação [20].

Os limites publicados são por aplicação: 200 requisições/15 min e 2.000/dia no geral, com limite non-upload de 100/15 min e 1.000/dia; exceder retorna HTTP 429. A capacidade de aumento não é garantida [22]. A partir de 10.000 usuários, a API Policy classifica o app no Extended Access Tier, analisado caso a caso [25].

### 6.3 Passo a passo curto para Thiago

1. Criar/usar uma conta Strava, verificar os requisitos de assinatura vigentes, abrir [settings/api](https://www.strava.com/settings/api), registrar o app RitualOS e copiar Client ID/Client Secret.
2. Configurar o Authorization Callback Domain no domínio HTTPS real; localhost/127.0.0.1 somente em desenvolvimento [19].
3. O backend OAuth do RitualOS já está implementado com `state`, callback, tratamento de recusa e conferência do escopo; não é preciso escrever código para habilitar esse fluxo.
4. Começar com `activity:read`; pedir `activity:read_all` apenas quando forem necessárias atividades Only You ou privacy zone [20].
5. Trocar o code de uso único no endpoint oficial de token somente no servidor; guardar tokens cifrados e tratar rotação, expiração, revogação e 401.
6. Associar o token somente ao usuário RitualOS autenticado após consentimento; buscar no máximo uma página de 100 atividades recentes quando o usuário solicitar sync.
7. O RitualOS devolve essa resposta ao mesmo usuário para exibição em lista isolada e link “View on Strava”; não persiste, combina com outras fontes ou usa em métricas/treino.
8. Habilitar a capacidade/nível de atletas disponível no painel; solicitar upgrade/revisão antes de liberar para mais usuários, se aplicável [19, 22, 25].
9. Implementar desconexão, exclusão, tratamento de revogação e atribuição/marca [23, 26]. O RitualOS revoga tokens e remove eventual dado legado; respostas atuais de atividades são efêmeras, sem persistência.

### 6.4 O que fica no código vs. fora do código

**No código:** OAuth, `state`, escopos mínimos, refresh rotation, armazenamento cifrado de tokens, consulta ao vivo sob demanda, exibição isolada, headers `no-store`, desconexão/exclusão e tratamento de erros. As atividades não são persistidas; o RitualOS não as usa em IA, métricas ou análises.

**Fora do código:** requisitos/assinatura para criar o app; acesso ao tier/capacidade; aprovação ou revisão aplicável; eventual Extended Access; cumprimento do API Agreement, API Policy e marca. A admissão/upgrade não é garantida; confirme os requisitos vigentes diretamente com a Strava [19, 24, 25].

**Mobile:** não é necessário para OAuth web da Strava. As pontes Apple Health e Health Connect são configurações do app/dispositivo do usuário. A fonte do Health Connect documenta que o app Strava envia tempo, distância e calorias de atividades GPS e recebe peso; a fonte Apple Health documenta rota, tipo, distância, tempo e calorias, e recebe treinos do Apple Workout [27, 28]. Essas pontes não dão ao backend RitualOS acesso direto às contas Strava nem documentam sono/HRV. A integração Google Health atual é voltada a atividades Google Health → Strava e registra que atividades do Strava não voltam para Google Health por essa integração [29].

### 6.5 Limitações que devem aparecer no produto

- A seção 5.3 da API Policy proíbe usar Strava Data em conexão com qualquer aplicação de IA: inclui inferência/uso, contexto do modelo, grounding, RAG, avaliação, dados derivados e saídas. Isso também exclui o modelo local do RitualOS [25].
- A seção 5.4 proíbe análises/analytics, agregação e combinação de Strava Data com outros dados. No RitualOS, mostrar somente lista própria, isolada, sem escore ou personalização de treino [25].
- A exceção do Strava MCP (§3.5) é para assinantes usarem os próprios dados para fins pessoais; a própria política não autoriza acesso comercial/de terceiros via MCP pelo RitualOS [25, 69].
- Dados de um usuário Strava só podem ser exibidos ao próprio usuário na aplicação; não compartilhar com outros usuários, terceiros, anunciantes, corretores de dados ou provedores de IA [24, 25].
- Não cobrar pelo acesso aos API Materials; a política permite cobrar por funcionalidade própria que não duplique substancialmente a Strava [25].
- Consentimento expresso, política de privacidade, retirada de consentimento e exclusão são obrigatórios; avaliar a aplicação da LGPD à operação brasileira.
- Cache de Strava Data é limitado a sete dias; exclusões no Strava devem ser refletidas em até 48 horas; após solicitação/revogação/cessação, dados e dados pessoais derivados devem ser apagados expeditamente e no máximo em 30 dias [25].
- Não inferir sono/HRV de calorias, tempo ou batimento de uma atividade.
- Live Segments é programa separado, licenciado e não é atalho para dados comuns [30].

**Decisão para RitualOS:** manter Strava OAuth apenas como conexão opcional para exibição isolada das atividades recentes; excluir Strava Data de recuperação, agregados e planos. Para personalização por IA com Strava, não usar a API V3; a exceção MCP não autoriza acesso comercial/terceiros. Não prometer sono/HRV.

## 7. Amazfit / Zepp Health

### 7.1 O que a documentação atual sustenta

O portal atual é um portal de desenvolvimento **Zepp OS** para Mini Programs/watchfaces, com APIs executadas no dispositivo. A arquitetura oficial separa **Device App** no relógio e **Side Service** dentro do app Zepp; o Side Service troca dados com o relógio por BLE e pode fazer HTTP para um servidor externo [32–35, 43].

No Device App, as APIs documentadas cobrem leitura local de passos, FC, sono, treino e estresse, sujeita a permissões, modelo e `API_LEVEL`: sono com score, duração e estágios; FC atual/série diária, repouso e resumo; treino com VO2 Max, carga e recuperação; estresse do dia e de até sete dias [38–42]. A discussão oficial de exemplo descreve coletar saúde no mesmo dia e enviar ao servidor; para reporte contínuo, o Mini Program precisa permanecer em execução [36].

A discussão oficial também afirma que a extração de dados históricos não está disponível para desenvolvedores [37]. Assim, isso não equivale a uma API cloud de conta. A documentação REST `zepp-health/rest-api` é histórica, com páginas de 2017–2018 e credenciais/hosts Huami antigos; deve ser tratada como legado/indício de integração comercial, não como API pública atual garantida [46–53].

### 7.2 Disponibilidade, aprovação e credenciais

Não foi localizada API cloud atual, pública, self-service e documentada para o RitualOS vincular contas Zepp/Amazfit por OAuth e ler histórico. O `Auth OAUTH` do Zepp OS é componente genérico: URLs, client ID, client secret e scope vêm do provedor autorizado; não identifica um provedor Zepp de dados cloud [45].

Para um programa cloud/enterprise, Thiago deve pedir à Zepp Health elegibilidade, contrato/DPA, OAuth, redirect URIs, escopos de atividade/sono/FC/HRV, regiões, retenção, limites, webhooks, revogação, ambientes e termos. Não há prazo comercial publicado. A publicação de um Mini Program informa revisão geralmente em 1–5 dias úteis, mas esse prazo é de publicação do app e não de aprovação de acesso cloud [44].

### 7.3 Passo a passo curto para Thiago — rota preferida de conta

1. Marcar “integração direta de conta” como bloqueada até confirmação escrita da Zepp Health.
2. Contatar o ecossistema oficial de desenvolvedores e solicitar a rota de parceiro/enterprise vigente para o Brasil, incluindo escopos de sono e HRV, contrato/DPA, OAuth, limites e cobertura de modelos.
3. Registrar a resposta como critério go/no-go; não construir sobre endpoints Huami históricos, tokens capturados do app ou engenharia reversa.
4. Se houver concessão de API de parceiro, implementar no backend somente conforme credenciais, scopes, refresh, revogação e limites do contrato.
5. Fazer piloto com modelos brasileiros compatíveis antes de anunciar suporte.

### 7.4 Passo a passo curto para Thiago — fallback Zepp OS

1. Criar conta de desenvolvedor Zepp, registrar Mini Program e configurar `appId` no `app.json`.
2. Declarar somente permissões necessárias e política de privacidade.
3. Implementar Device App para ler atividade, FC e sono documentados; validar modelo, `API_LEVEL` e permissões.
4. Implementar Side Service para transportar dados por BLE e fazer POST HTTPS ao backend RitualOS via Fetch API.
5. No backend, vincular por usuário com consentimento, timestamps/fuso, idempotência, atraso, revogação e exclusão.
6. Testar execução contínua, reexecução e sincronização do mesmo dia; não prometer histórico de vários anos ou background sem validação.
7. Submeter o Mini Program para revisão e liberar apenas após testes nos modelos alvo.
8. Tratar HRV como não confirmado: a página comercial da Zepp menciona HRV em produtos, mas não foi localizado sensor/API cloud pública atual para entregá-lo ao RitualOS [54, 55].

### 7.5 O que fica no código vs. fora do código

**No código:** Device App, permissões, leitura de sensores, BLE, Side Service, POST HTTPS, vínculo de usuário, buffering/idempotência, atraso, exclusão e indicação de cobertura limitada.

**Fora do código:** possível programa cloud/enterprise, aprovação do parceiro, contrato/DPA, escopos, credenciais, regiões, limites, webhooks e revisão de publicação do Mini Program.

**Mobile:** é obrigatório na rota Zepp OS: usuário instala/usa o app Zepp, instala o Mini Program, pareia o wearable, concede permissões e mantém o Mini Program em execução para reporte contínuo. Isso é coleta do dispositivo, não leitura silenciosa da conta cloud.

### 7.6 Limitações que devem aparecer no produto

- Não há API cloud pública atual documentada para histórico de contas; o SDK local não deve ser apresentado como OAuth cloud.
- Cobertura depende de dispositivo e `API_LEVEL`; permissões de sono/FC são necessárias.
- A maioria dos sensores é descrita como acessível no mesmo dia; reporte contínuo exige execução do Mini Program [36].
- Integrações do app Zepp com Strava, TrainingPeaks e serviços de saúde não autorizam automaticamente o RitualOS [55].
- O repositório REST histórico pode conter limites e campos antigos, mas seus números não devem ser aplicados a uma API atual.
- Sono, FC e atividade são documentados localmente; HRV fica “não confirmado”.

**Decisão para RitualOS:** abrir solicitação de parceiro para experiência de conta; manter como fallback um Mini Program local documentando explicitamente a natureza móvel, a cobertura limitada e a ausência de histórico cloud.

## 8. Zeblaze

### 8.1 O que as fontes oficiais sustentam

Não foi localizada API pública da Zeblaze com portal de desenvolvedores, endpoints, SDK, OAuth, client ID/secret, scopes, webhooks, limites ou preços. O site público e o sitemap expõem produtos e suporte, não uma área pública de API [56, 57]. A política corporativa menciona APIs/SDKs de terceiros usados nos serviços, mas isso não constitui uma API da Zeblaze para integradores [59].

Os apps Zeblaze Fit e Zeblaze Connect descrevem passos, distância, calorias, exercício, sono e FC no app, mas isso comprova registro/exibição, não acesso programático pelo RitualOS [60–65]. A política do Zeblaze Fit descreve explicitamente saída para terceiros limitada à informação de passos do wearable vinculado; não documenta saída de sono, FC ou HRV [62].

A listagem iOS do Zeblaze Fit diz que integra HealthKit para ler e gravar “some data”, sem listar os tipos HealthKit. Portanto, o caminho iOS é indireto, consentido e dependente do modelo/app; não se pode prometer sono, FC ou HRV sem verificar a autorização e os dados efetivamente gravados [60]. HRV não é mencionado como métrica nas fontes consultadas.

### 8.2 Disponibilidade, aprovação e credenciais

Não existe fluxo público de OAuth ou credencial self-service. Para investigar um possível acesso privado, Thiago deve usar os contatos oficiais: B2B `penina.peng@zeblaze.com`, OEM `Bruce.zhang@zeblaze.com` e suporte `service@zeblaze.com` [58]. A Zeblaze não publica requisitos, aprovação, contrato, escopos, limites, preço ou prazo; esses itens precisam ser solicitados, não presumidos.

### 8.3 Passo a passo curto para Thiago

1. Inventariar os modelos dos usuários e identificar se cada um usa Zeblaze Fit ou Zeblaze Connect; não presumir backend ou escopos comuns.
2. Registrar integração direta como pendente e não tentar autenticação privada, scraping ou senha do usuário.
3. Enviar pedido B2B/OEM com RitualOS, empresa, Brasil, modelos/apps alvo, volume e caso de uso.
4. Pedir API/SDK, ambiente de teste, autenticação, aprovação, client credentials, redirect URIs, escopos de atividade/sono/FC/HRV, limites, webhooks, retenção, exclusão, regiões e termos.
5. Se houver autorização privada, assinar/registrar o contrato e testar em poucos modelos antes de construir o conector definitivo.
6. Para usuários iPhone do Zeblaze Fit, oferecer apenas a ponte HealthKit: instalar/parear o app, conceder categorias no Saúde e ler os tipos realmente autorizados por um componente nativo iOS.
7. Não anunciar Android/servidor como integração direta; as fontes consultadas não documentam Health Connect, OAuth ou exportação universal para Zeblaze Connect/Fit.
8. Testar separadamente atividade, sono, FC e HRV; marcar os não retornados como não suportados, sem inferência.

### 8.4 O que fica no código vs. fora do código

**No código:** conector nativo iOS HealthKit; tela de consentimento; leitura somente dos tipos autorizados; normalização; origem/modelo/app; desvinculação; eliminação; e tratamento de ausência de dados. Se houver API privada futura, OAuth/API key, tokens cifrados, sincronização incremental e revogação conforme a documentação fornecida pela Zeblaze.

**Fora do código:** eventual acesso privado B2B/OEM, contrato, credenciais, escopos, cobertura, limites, aprovação e suporte do fornecedor.

**Mobile:** essencial para HealthKit: iPhone, app Zeblaze compatível, pareamento e autorização local. O backend RitualOS não acessará a conta Zeblaze diretamente por essa ponte.

### 8.5 Limitações que devem aparecer no produto

- Ausência de documentação impede prometer integração direta, SLA ou prazo.
- O único mecanismo de saída a terceiros explicitamente descrito é sincronização de passos.
- HealthKit é local e consentido; “some data” não é uma lista de escopos.
- Zeblaze Fit e Zeblaze Connect não possuem matriz pública modelo–app–campo; deve haver fallback por modelo/app.
- HRV é não documentado. FC, batimento e estresse não devem ser tratados como HRV.
- A Data safety do Google Play é declaração do desenvolvedor do app, não garantia de que os dados estejam disponíveis ao RitualOS [61, 63].

**Decisão para RitualOS:** no curto prazo, somente HealthKit opcional para Zeblaze Fit no iOS, mostrando a cobertura real. Para Android e acesso centralizado, manter bloqueado até resposta B2B/OEM.

## 9. Separação final: plataforma, fornecedor e cliente móvel

| Tema | Pode ser feito no código do RitualOS | Depende de fornecedor/credencial | Depende de cliente móvel/usuário |
|---|---|---|---|
| Modelo de dados, adapters e normalização | Sim | Não | Não |
| OAuth, PKCE, state, refresh, revogação | Sim, depois de receber endpoints/credenciais corretos | Garmin/Partner COROS/Zepp eventual: sim; Strava e COROS MCP: dados publicados | Consentimento individual em navegador/app |
| Health API + Activity API Garmin | Implementação após acesso | Candidatura, aprovação, Portal, licença/entitlement | Garmin Connect precisa sincronizar o wearable |
| COROS MCP | Implementação OAuth, polling e leitura/escrita publicada | Registro/metadata; confirmar itens não publicados | Consentimento da conta COROS, sem app móvel do RitualOS |
| COROS Partner API | Webhooks, sync, GPX e multiusuário após acesso | Aplicação, verificação, credenciais e termos | Consentimento do usuário |
| Strava API V3 | OAuth e exibição isolada ao vivo; conteúdo de atividade não persiste | Requisitos de app/tier/revisão conforme o painel | Não para OAuth web; não usar em IA/análises |
| Zepp OS | Device App, Side Service, BLE, POST e consentimento | Revisão/publicação; parceiro cloud, se existir | Obrigatório app Zepp, Mini Program, permissões e execução |
| Zeblaze HealthKit | Conector nativo iOS, consentimento e leitura dos tipos autorizados | Compatibilidade do app/modelo, não há API RitualOS pública | Obrigatório iPhone + Zeblaze Fit + HealthKit |
| Sono/HRV | UI e regras de “não confirmado” | Entitlement/campo por provedor | Permissões, sincronização e suporte do modelo |

## 10. Caminho de integração escalonado recomendado

### Fase 0 — contrato interno de dados e governança

1. Definir no RitualOS os objetos de atividade, sono, FC, HRV, saúde diária, arquivos e origem.
2. Separar “HRV confirmado” de “beat-to-beat”, “FC” e “não confirmado”.
3. Implementar consentimento, desconexão, exclusão, auditoria e minimização de dados desde o primeiro conector.
4. Preparar limites por provedor e uma fila de sincronização idempotente; não assumir que uma integração indireta dá acesso ao histórico cloud.

### Fase 1 — Strava OAuth somente para exibição isolada

1. Registrar o app e implementar OAuth web no backend; o fluxo RitualOS está pronto, aguardando Client ID/Secret do administrador.
2. Começar com `activity:read`; elevar para `activity:read_all` somente com justificativa.
3. Consultar ao vivo sob demanda, exibir somente em lista separada e não persistir conteúdo de atividades.
4. Não usar atividades em escores, análise, contexto do modelo local, treino personalizado ou qualquer IA; deixar sono/HRV explicitamente fora do escopo.
5. Confirmar capacidade/tier de atletas e eventual revisão antes da liberação; aprovação não é garantida.

Essa fase valida conexão/consentimento e exibição de atividades, mas **não** alimenta o agente de treino. Se a necessidade do produto for integrar Strava ao coaching por IA, manter o conector desabilitado até obter autorização escrita que altere as restrições da política [18–25].

### Fase 2 — COROS MCP/OAuth para atividade, sono e HRV por usuário

1. Implementar MCP com discovery, PKCE, registro e conexão individual.
2. Ler atividade, sono, FC, HRV e saúde diária conforme as ferramentas autorizadas.
3. Fazer polling respeitando FIT de 50/dia e janelas de sete dias.
4. Exibir no RitualOS que a conta COROS conectada é a fonte dos dados; não usar token administrativo compartilhado.
5. Se a operação exigir webhooks, GPX, two-way sync ou escala centralizada, iniciar a candidatura Partner API sem bloquear o MVP MCP.

### Fase 3 — Garmin via programa de parceiros

1. Candidatar RitualOS ao Garmin Connect Developer Program pedindo Health API + Activity API.
2. Solicitar expressamente sono, FC, dados all-day, atividade detalhada e arquivos necessários.
3. Pedir confirmação escrita para Enhanced Beat-to-Beat Intervals/HRV, modelos, granularidade, licença, latência e quotas.
4. Depois da aprovação, implementar o fluxo privado de OAuth, Push/Ping-Pull, backfill e avaliação.
5. Se houver requisito de streaming ou controle direto do wearable, avaliar Health Standard/Companion SDK em trilha separada.

### Fase 4 — Zepp/Amazfit: parceiro cloud ou fallback móvel

1. Abrir pedido formal à Zepp Health para programa parceiro cloud atual, especialmente sono e HRV.
2. Não prometer conta cloud, OAuth ou histórico até receber documentação e credenciais.
3. Se o prazo de produto justificar, criar Mini Program + Side Service como fallback móvel para atividade, FC e sono documentados.
4. Informar que a coleta depende do relógio, do app Zepp, das permissões e da execução do Mini Program.
5. Manter HRV como não confirmado.

### Fase 5 — marcas baratas: HealthKit seletivo, não um conector universal

1. Para **Zeblaze Fit no iOS**, criar conector HealthKit opcional e pedir somente as categorias que o app realmente disponibilizar.
2. Mostrar no RitualOS exatamente quais tipos foram autorizados/recebidos; não prometer cobertura pela descrição genérica “some data”.
3. Para Android, não anunciar Health Connect para Zeblaze ou Zepp sem documentação oficial específica do app/modelo.
4. Considerar Health Connect apenas quando o provedor e o app documentarem a escrita/ leitura necessária; a evidência atual consultada só confirma a integração do próprio Strava com atividades/peso, não acesso do servidor RitualOS [27].
5. Continuar o contato B2B/OEM com Zeblaze e parceiro cloud com Zepp para uma eventual rota direta.

## 11. Regras de produto e comunicação

- Usar labels por capacidade: **“disponível”**, **“depende do modelo/app”**, **“aguarda aprovação”**, **“não confirmado”** e **“não disponível pela API pública”**.
- Para Garmin, não chamar Enhanced Beat-to-Beat Intervals de HRV sem confirmação escrita.
- Para Strava, mostrar atividade/FC durante atividade apenas em painel separado; não chamar isso de sono, HRV ou recuperação e não usar em AI/analytics.
- Para Zepp, distinguir dados lidos localmente no relógio de dados históricos da conta.
- Para Zeblaze, distinguir HealthKit de integração direta da conta Zeblaze; o iOS lê o que foi efetivamente gravado e autorizado.
- Nunca pedir senha de Garmin, COROS, Strava, Zepp ou Zeblaze; usar somente consentimento e credenciais/fluxos oficiais.
- Prever desconexão e exclusão por provedor; o webhook de desautorização Strava deve ser tratado como evento operacional, e as políticas de cada fornecedor devem prevalecer.
- Não prometer prazo de aprovação para Garmin, COROS Partner, Zepp ou Zeblaze; somente registrar os prazos que as fontes realmente publicam e seu escopo.

## Referências

### Garmin

- [1] **Garmin Connect Developer Program — Overview.** https://developer.garmin.com/gc-developer-program/overview/
- [2] **Garmin Connect Developer Program — Health API.** https://developer.garmin.com/gc-developer-program/health-api/
- [3] **Garmin Connect Developer Program — Activity API.** https://developer.garmin.com/gc-developer-program/activity-api/
- [4] **Garmin Connect Developer Program — Program FAQ.** https://developer.garmin.com/gc-developer-program/program-faq/
- [5] **Garmin Health SDKs — Overview.** https://developer.garmin.com/health-sdk/overview/
- [6] **Garmin Health SDKs — FAQ.** https://developer.garmin.com/health-sdk/questions-answers/
- [7] **Garmin Developer Contact Us.** https://www.garmin.com/en-US/forms/developercontactus/
- [8] **Garmin Wellness Partner Solutions.** https://www.garmin.com/forms/wellnesspartner/

### COROS

- [9] **COROS — Connect Your Data.** https://support.coros.com/hc/en-us/articles/53181260265492-Connect-Your-Data
- [10] **COROS — Build on COROS MCP.** https://support.coros.com/hc/en-us/articles/53181619102996-Build-on-COROS-MCP
- [11] **COROS — Partner API Access.** https://support.coros.com/hc/en-us/articles/53181766856724-Partner-API-Access
- [12] **COROS — Submit an API Application.** https://support.coros.com/hc/en-us/articles/17085887816340-Submit-an-API-Application
- [13] **COROS — Connect Your COROS to AI.** https://support.coros.com/hc/en-us/articles/50841795180948-Connect-Your-COROS-to-AI
- [14] **coroslab/COROS-MCP — README oficial.** https://github.com/coroslab/COROS-MCP
- [15] **COROS — Supported 3rd-Party Apps.** https://support.coros.com/hc/en-us/articles/360040256531-Supported-3rd-Party-Apps
- [16] **COROS — Requesting a Bulk Export of COROS Data.** https://support.coros.com/hc/en-us/articles/25002333092500
- [17] **COROS MCP — OAuth Authorization Server Metadata.** https://mcp.coros.com/.well-known/oauth-authorization-server

### Strava

- [18] **The Strava API — Strava Developers.** https://developers.strava.com/
- [19] **Getting Started with the Strava API.** https://developers.strava.com/docs/getting-started/
- [20] **Authentication.** https://developers.strava.com/docs/authentication/
- [21] **Strava API v3 Reference.** https://developers.strava.com/docs/reference/
- [22] **Rate Limits.** https://developers.strava.com/docs/rate-limits/
- [23] **Webhook Events API.** https://developers.strava.com/docs/webhooks/
- [24] **API Agreement (2026).** https://www.strava.com/legal/api
- [25] **API Policy (2026).** https://www.strava.com/legal/api_policy
- [26] **Strava API Brand Guidelines.** https://developers.strava.com/guidelines/
- [27] **Health Connect and Strava.** https://support.strava.com/en-us/articles/15401554-health-connect-and-strava
- [28] **Apple Health and Strava.** https://support.strava.com/en-us/articles/15402024-apple-health-and-strava
- [29] **Google Health and Strava.** https://support.strava.com/en-us/articles/15401544-google-health-and-strava
- [30] **Strava Live Segments.** https://developers.strava.com/docs/partner/strava-live-segments/
- [31] **Strava V3 API Changelog.** https://developers.strava.com/docs/changelog/

### Amazfit / Zepp Health

- [32] **Zepp OS Developer — portal oficial.** https://developer.zepp.com/
- [33] **Zepp OS 2.0 API Introduction.** https://docs.zepp.com/docs/guides/version-info/new-api/
- [34] **Overall Architecture.** https://docs.zepp.com/docs/guides/architecture/arc/
- [35] **API Permission Control.** https://docs.zepp.com/docs/guides/framework/device/permission/
- [36] **How To Extract Health Data from Amazfit Smartwatches to a Web Server.** https://github.com/orgs/zepp-health/discussions/276
- [37] **BLE API to amazfit watch.** https://github.com/orgs/zepp-health/discussions/366
- [38] **Sleep sensor.** https://docs.zepp.com/docs/reference/device-app-api/newAPI/sensor/Sleep/
- [39] **HeartRate sensor.** https://docs.zepp.com/docs/reference/device-app-api/newAPI/sensor/HeartRate/
- [40] **Step sensor.** https://docs.zepp.com/docs/reference/device-app-api/newAPI/sensor/Step/
- [41] **Workout sensor.** https://docs.zepp.com/docs/reference/device-app-api/newAPI/sensor/Workout/
- [42] **Stress sensor.** https://docs.zepp.com/docs/reference/device-app-api/newAPI/sensor/Stress/
- [43] **Fetch API.** https://docs.zepp.com/docs/reference/side-service-api/fetch/
- [44] **How to submit an App.** https://docs.zepp.com/docs/distribute/
- [45] **Auth OAUTH.** https://docs.zepp.com/docs/reference/app-settings-api/ui/auth/
- [46] **zepp-health/rest-api.** https://github.com/zepp-health/rest-api
- [47] **Repository metadata — zepp-health/rest-api.** https://api.github.com/repos/zepp-health/rest-api
- [48] **REST Auth — verify token.** https://raw.githubusercontent.com/zepp-health/rest-api/master/auth-doc.html
- [49] **REST Token — exchange access token.** https://raw.githubusercontent.com/zepp-health/rest-api/master/api-token.html
- [50] **REST UserAccount identity.** https://raw.githubusercontent.com/zepp-health/rest-api/master/api-id-doc.html
- [51] **REST Sensor.** https://raw.githubusercontent.com/zepp-health/rest-api/master/api-sensor-doc.html
- [52] **REST Events.** https://raw.githubusercontent.com/zepp-health/rest-api/master/api-event-doc.html
- [53] **REST ECG.** https://raw.githubusercontent.com/zepp-health/rest-api/master/api-ecg-doc.html
- [54] **Zepp Health Technology.** https://www.zepp.com/technology
- [55] **Zepp App — Amazfit US.** https://us.amazfit.com/pages/zepp-app

### Zeblaze

- [56] **Zeblaze — site oficial.** https://www.zeblaze.com/
- [57] **Zeblaze — sitemap oficial.** https://www.zeblaze.com/sitemap.xml
- [58] **Zeblaze — Contact Us.** https://www.zeblaze.com/pages/contact-us
- [59] **Zeblaze Privacy Policy.** https://www.zeblaze.com/pages/privacy-policy
- [60] **Zeblaze Fit — App Store.** https://apps.apple.com/us/app/zeblaze-fit/id1628486327
- [61] **Zeblaze Fit — Google Play.** https://play.google.com/store/apps/details?id=com.zhapp.zeblazefit&hl=en_US
- [62] **Zeblaze Fit Application privacy policy.** http://www.wearheart.cn/ZeblazeFit/yinsi_ZeblazeFit_en.html
- [63] **Zeblaze Connect — Google Play.** https://play.google.com/store/apps/details?id=com.watch.zeblaze&hl=en_US
- [64] **Zeblaze Connect — App Store.** https://apps.apple.com/us/app/zeblaze-connect/id6754304106
- [65] **Zeblaze Connect — política de privacidade vinculada.** https://www.zhenyiwulian.com/api/protocol/getPrivacyAgreement?language=1&packageName=com.watch.zeblaze
- [66] **Zeblaze — FAQs.** https://www.zeblaze.com/pages/faqs
- [67] **Zeblaze — User Manual.** https://www.zeblaze.com/pages/user-manual
- [68] **Zeblaze — Terms & Conditions.** https://www.zeblaze.com/pages/terms-conditions
- [69] **Strava Support — What Is the Strava MCP Connector?** https://support.strava.com/en-us/articles/15401531-what-is-the-strava-mcp-connector
