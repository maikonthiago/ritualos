# Checklists de mudança do RitualOS

Use como revisão proporcional à alteração. Não é autorização para executar sistemas, acessar dados de produção ou automatizar auditorias.

## Critérios de mudança e aceite

- [ ] Problema de usuário, comportamento esperado e itens fora do escopo estão explícitos.
- [ ] Critérios de aceite são observáveis e incluem os estados que mudam: carregando, vazio, sucesso, erro e recuperação quando aplicável.
- [ ] Mudança usa o menor caminho compatível com o projeto; sem dependência, abstração, telemetria ou cópia de interface de terceiros sem necessidade demonstrada.
- [ ] Autorização, validação, acessibilidade, isolamento por usuário e tratamento de falhas existentes permanecem cobertos.
- [ ] Testes focam a lógica/fluxo alterado e incluem entradas inválidas ou ausentes e pelo menos um controle de acesso entre usuários para dados privados.
- [ ] Diff completo revisado contra os critérios, sem segredo, dado pessoal, arquivo gerado ou alteração incidental.
- [ ] Resultado final informa o que foi testado e o que não foi; não descreve teste omitido como aprovado.

## Revisão visual e interação

- [ ] Hierarquia visual ajuda a completar a tarefa principal; unidades, período e origem dos indicadores são legíveis.
- [ ] Ausência, carregamento, dado desatualizado, erro e sucesso têm apresentação distinta; dado ausente não aparece como zero nem como sucesso.
- [ ] Conferidos viewport móvel estreito e desktop, conteúdo comprido, zoom/reflow, navegação por teclado, foco visível, nomes acessíveis e contraste.
- [ ] Estados de gráficos/tendências têm alternativa textual e não dependem só de cor.
- [ ] Revisão usa conteúdo sintético ou desidentificado, nunca dados reais de saúde em screenshot/log de ferramenta.

## Revisão estática de segurança — somente leitura

- [ ] Escopo e superfícies cobertas foram enumerados; lacunas não significam ausência de vulnerabilidade.
- [ ] Cada achado liga entrada de menor confiança → validação/autorização → recurso/ação → consequência, com arquivo/linha ou evidência equivalente.
- [ ] Controle existente foi seguido até o recurso; hipótese sem elo demonstrável fica como questão pendente, não achado confirmado.
- [ ] Achados incluem confiança, impacto demonstrado e menor correção suficiente; revisão independente tenta refutar os achados importantes.
- [ ] Dados privados são vinculados ao principal autenticado em leitura, gravação, cache, exportação e exclusão conforme código visível.
- [ ] Strava, segredos, tokens, registros ou identificadores reais não são copiados para relatório ou contexto de IA.
- [ ] Esta revisão não executa comandos do alvo, aplicação, builds, testes, hooks, payloads ou chamadas externas. Validação dinâmica requer tarefa e autorização próprias.
