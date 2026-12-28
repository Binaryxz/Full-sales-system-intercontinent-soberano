import { createContext, useContext, useState, type ReactNode } from "react";

export type Lang = "pt-BR" | "en-GB" | "de-DE";
export const LANGS: Lang[] = ["pt-BR", "en-GB", "de-DE"];

const D: Record<string, [string, string, string]> = {
  // [pt-BR, en-GB, de-DE]
  // cabeçalhos no estilo Binary AI OS: [eyebrow, lead]
  e_overview: ["Inteligência operacional", "Operational intelligence", "Operative Intelligenz"],
  l_overview: ["Receita, conversas e agentes de todas as frentes, com a definição e a fonte de cada número.", "Revenue, conversations and agents across every front, with each number's definition and source.", "Umsatz, Gespräche und Agenten aller Fronten – mit Definition und Quelle jeder Zahl."],
  e_fronts: ["Portfólio", "Portfolio", "Portfolio"],
  l_fronts: ["Produto × mercado. Volume só com todos os critérios de prontidão cumpridos.", "Product × market. Volume only once every readiness criterion is met.", "Produkt × Markt. Volumen erst, wenn alle Kriterien erfüllt sind."],
  e_accounts: ["Relacionamento", "Relationships", "Beziehungen"],
  l_accounts: ["Contas, pessoas, conversas e consentimentos em uma linha do tempo.", "Accounts, people, conversations and consents on one timeline.", "Konten, Personen, Gespräche und Einwilligungen auf einer Zeitachse."],
  e_catalog: ["Governança de conteúdo", "Content governance", "Content-Governance"],
  l_catalog: ["Templates, playbooks e prompts herdados dos sistemas. Nada vai ao ar sem aprovação.", "Templates, playbooks and prompts inherited from the systems. Nothing goes live unapproved.", "Vorlagen, Playbooks und Prompts aus den Systemen. Nichts geht ohne Freigabe live."],
  e_plays: ["Operação diária", "Daily operation", "Tagesbetrieb"],
  l_plays: ["Rotinas que rodam em passos auditáveis, com antes e depois de cada execução.", "Routines that run in auditable steps, with a before and after for each run.", "Routinen in prüfbaren Schritten, mit Vorher/Nachher je Lauf."],
  e_kill: ["Segurança e regras", "Safety & rules", "Sicherheit & Regeln"],
  l_kill: ["Pare envios por workspace, produto, mercado, canal, agente ou integração. Respostas a clientes continuam.", "Stop sends by workspace, product, market, channel, agent or integration. Replies to customers continue.", "Stoppt Versand nach Bereich, Produkt, Markt, Kanal, Agent oder Integration. Antworten laufen weiter."],
  e_ai: ["Forja do Polímata", "Polímata forge", "Polímata-Schmiede"],
  l_ai: ["IAs criadas e treinadas no Binary AI OS. Leituras livres; ações passam pela política.", "AIs built and trained in Binary AI OS. Reads are open; actions go through policy.", "KIs aus dem Binary AI OS. Lesen ist frei; Aktionen laufen über die Richtlinie."],
  e_prospect: ["Base pública de CNPJ", "Public company registry", "Öffentliches Firmenregister"],
  l_prospect: ["Fintechs filtradas por CNAE e palavra-chave, decisor, telefone validado, enriquecimento com fonte e aprovação para o CRM.", "Fintechs filtered by activity code and keyword, decision maker, validated phone, sourced enrichment and approval into the CRM.", "Fintechs nach Tätigkeitscode und Stichwort, Entscheider, geprüfte Telefonnummer, belegte Anreicherung und Freigabe ins CRM."],
  e_scanner: ["Chatwoot, disparos, e-mail e ligações", "Chatwoot, outbound, e-mail and calls", "Chatwoot, Outbound, E-Mail und Anrufe"],
  l_scanner: ["O que está indo bem e mal em cada caixa, cada abertura de disparo e cada número, com o histórico de cada conversa.", "What is going well and badly in each inbox, each outbound opening and each number, with every conversation's history.", "Was in jedem Postfach, jeder Outbound-Eröffnung und jeder Nummer gut und schlecht läuft, mit dem Verlauf jeder Unterhaltung."],
  e_executor: ["Heartbeat, metas e planos", "Heartbeat, goals and plans", "Heartbeat, Ziele und Pläne"],
  l_executor: ["A Binary plat executa a rotina de cada atuação com o histórico do que funciona; a sessão Claude analisa e propõe o plano; você aprova.", "Binary plat runs each routine with the history of what works; the Claude session analyses and proposes the plan; you approve.", "Binary plat führt jede Routine mit dem Wissen aus, was funktioniert; die Claude-Sitzung analysiert und schlägt den Plan vor; Sie geben frei."],
  e_rotinas: ["Agentes e o que pedimos", "Agents and what we asked for", "Agenten und Anforderungen"],
  l_rotinas: ["A rotina de cada agente, passo a passo, e o prompt mestre comparado com o que já está implementado.", "Each agent's routine step by step, and the master prompt compared with what is implemented.", "Die Routine jedes Agenten Schritt für Schritt und der Master-Prompt im Vergleich zur Umsetzung."],
  e_social: ["Conteúdo e posts", "Content and posts", "Inhalte und Posts"],
  l_social: ["Fila de aprovação, publicados e desempenho de cada conta, direto da fábrica de conteúdo.", "Approval queue, published posts and performance per account, straight from the content factory.", "Freigabe-Warteschlange, veröffentlichte Posts und Leistung je Konto, direkt aus der Content-Fabrik."],
  e_radar: ["Inteligência competitiva", "Competitive intelligence", "Wettbewerbsanalyse"],
  l_radar: ["Concorrentes de cada produto Binary: site, notícias e Instagram monitorados, e onde estamos pior — com evidência.", "Competitors of every Binary product: site, news and Instagram monitored, and where we are behind — with evidence.", "Wettbewerber je Binary-Produkt: Website, News und Instagram im Blick – und wo wir schwächer sind, mit Belegen."],
  e_integrations: ["Conexões", "Connections", "Verbindungen"],
  l_integrations: ["Cada integração nasce em off. Subir de modo exige motivo e fica na auditoria.", "Every integration starts off. Raising its mode needs a reason and is audited.", "Jede Integration startet aus. Ein höherer Modus braucht einen Grund und wird protokolliert."],
  e_audit: ["Rastreabilidade", "Traceability", "Nachvollziehbarkeit"],
  l_audit: ["Quem fez o quê, quando e por quê.", "Who did what, when and why.", "Wer hat was wann und warum getan."],
  tagline: ["Receita, agentes e IAs em um só lugar.", "Revenue, agents and AIs in one place.", "Umsatz, Agenten und KIs an einem Ort."],
  more: ["Mais", "More", "Mehr"],
  footer: ["Binary XZ · Sistema Unificado de Receita e Agentes", "Binary XZ · Unified Revenue & Agents System", "Binary XZ · Einheitliches Umsatz- & Agentensystem"],
  shortcuts: ["Atalhos", "Shortcuts", "Schnellzugriff"],
  language: ["Idioma", "Language", "Sprache"],
  change_pw: ["Alterar senha", "Change password", "Passwort ändern"],
  current_pw: ["Senha atual", "Current password", "Aktuelles Passwort"],
  new_pw: ["Nova senha (12+ caracteres)", "New password (12+ characters)", "Neues Passwort (12+ Zeichen)"],
  confirm_pw: ["Confirme a nova senha", "Confirm new password", "Neues Passwort bestätigen"],
  pw_mismatch: ["As senhas não conferem.", "Passwords do not match.", "Passwörter stimmen nicht überein."],
  pw_done: ["Senha alterada. Outras sessões foram encerradas.", "Password changed. Other sessions were signed out.", "Passwort geändert. Andere Sitzungen wurden beendet."],
  app: ["Receita e Agentes", "Revenue & Agents", "Umsatz & Agenten"],
  login: ["Entrar", "Sign in", "Anmelden"],
  logout: ["Sair", "Sign out", "Abmelden"],
  email: ["E-mail", "Email", "E-Mail"],
  password: ["Senha", "Password", "Passwort"],
  overview: ["Visão executiva", "Executive view", "Übersicht"],
  fronts: ["Frentes", "Fronts", "Fronten"],
  accounts: ["Contas 360", "Accounts 360", "Konten 360"],
  catalog: ["Modelos e aprovações", "Templates & approvals", "Vorlagen & Freigaben"],
  plays: ["Plays e rotinas", "Plays & routines", "Plays & Routinen"],
  kill: ["Kill switches", "Kill switches", "Not-Aus"],
  ai: ["Fábrica de IAs", "AI factory", "KI-Fabrik"],
  integrations: ["Integrações", "Integrations", "Integrationen"],
  radar: ["Radar", "Radar", "Radar"],
  social: ["Redes sociais", "Social media", "Social Media"],
  prospect: ["Prospecção BR", "Prospecting BR", "Akquise BR"],
  scanner: ["Scanner", "Scanner", "Scanner"],
  rotinas: ["Rotinas", "Routines", "Routinen"],
  executor: ["Executor", "Executor", "Ausführung"],
  audit: ["Auditoria", "Audit", "Audit"],
  loading: ["Carregando…", "Loading…", "Lädt…"],
  empty: ["Nada por aqui ainda.", "Nothing here yet.", "Noch nichts vorhanden."],
  forbidden: ["Seu papel não tem acesso a esta área.", "Your role has no access to this area.", "Ihre Rolle hat keinen Zugriff."],
  notfound: ["Não encontrado.", "Not found.", "Nicht gefunden."],
  error: ["Algo deu errado", "Something went wrong", "Etwas ist schiefgelaufen"],
  network: ["Sem conexão com a API.", "Cannot reach the API.", "API nicht erreichbar."],
  retry: ["Tentar de novo", "Retry", "Erneut versuchen"],
  bad_login: ["E-mail ou senha inválidos.", "Invalid email or password.", "E-Mail oder Passwort ungültig."],
  throttled: ["Muitas tentativas. Aguarde 15 minutos.", "Too many attempts. Wait 15 minutes.", "Zu viele Versuche. 15 Minuten warten."],
  demo: ["DEMO — dados fictícios", "DEMO — fictitious data", "DEMO — fiktive Daten"],
  window: ["Janela", "Window", "Zeitraum"],
  source: ["Fonte", "Source", "Quelle"],
  not_measured: ["Ainda não medido", "Not measured yet", "Noch nicht gemessen"],
  state: ["Estado", "State", "Status"],
  readiness: ["Prontidão", "Readiness", "Bereitschaft"],
  volume: ["Volume diário autorizado", "Authorised daily volume", "Freigegebenes Tagesvolumen"],
  owner: ["Responsável", "Owner", "Verantwortlich"],
  next_decision: ["Próxima decisão", "Next decision", "Nächste Entscheidung"],
  save: ["Salvar", "Save", "Speichern"],
  cancel: ["Cancelar", "Cancel", "Abbrechen"],
  saved: ["Salvo.", "Saved.", "Gespeichert."],
  search: ["Buscar", "Search", "Suchen"],
  people: ["Pessoas", "People", "Personen"],
  conversations: ["Conversas", "Conversations", "Gespräche"],
  timeline: ["Linha do tempo", "Timeline", "Verlauf"],
  consents: ["Consentimentos", "Consents", "Einwilligungen"],
  pii_masked: ["Dados pessoais mascarados para o seu papel.", "Personal data masked for your role.", "Personenbezogene Daten für Ihre Rolle maskiert."],
  approve: ["Aprovar", "Approve", "Freigeben"],
  reject: ["Rejeitar", "Reject", "Ablehnen"],
  evidence: ["Evidência / comentário", "Evidence / comment", "Nachweis / Kommentar"],
  claims_need_evidence: ["Este item tem alegações comerciais: registre a evidência.", "This item makes commercial claims: record the evidence.", "Dieser Eintrag enthält Werbeaussagen: Nachweis angeben."],
  run_now: ["Rodar agora", "Run now", "Jetzt ausführen"],
  running: ["Rodando…", "Running…", "Läuft…"],
  new_kill: ["Acionar kill switch", "Trigger kill switch", "Not-Aus auslösen"],
  release: ["Liberar", "Release", "Aufheben"],
  scope: ["Escopo", "Scope", "Bereich"],
  value: ["Valor", "Value", "Wert"],
  reason: ["Motivo", "Reason", "Grund"],
  active: ["Ativo", "Active", "Aktiv"],
  released: ["Liberado", "Released", "Aufgehoben"],
  mode: ["Modo", "Mode", "Modus"],
  reachable: ["Conectado", "Connected", "Verbunden"],
  unreachable: ["Sem conexão", "Unreachable", "Nicht erreichbar"],
  models: ["Modelos", "Models", "Modelle"],
  forge: ["Forja (treino)", "Forge (training)", "Schmiede (Training)"],
  action: ["Ação", "Action", "Aktion"],
  arguments: ["Argumentos (JSON)", "Arguments (JSON)", "Argumente (JSON)"],
  send: ["Enviar", "Send", "Senden"],
  simulated: ["Simulado (nada foi enviado)", "Simulated (nothing sent)", "Simuliert (nichts gesendet)"],
  ai_off: ["A integração está off: ações são negadas. Leituras seguem livres.", "Integration is off: actions are denied. Reads still work.", "Integration ist aus: Aktionen werden abgelehnt. Lesen funktioniert."],
  when: ["Quando", "When", "Wann"],
  who: ["Quem", "Who", "Wer"],
  what: ["O quê", "What", "Was"],
  target: ["Alvo", "Target", "Ziel"],
  status: ["Status", "Status", "Status"],
  steps: ["Passos", "Steps", "Schritte"],
  history: ["Histórico", "History", "Verlauf"],
  workspace: ["Workspace", "Workspace", "Arbeitsbereich"],
  role: ["Papel", "Role", "Rolle"],
  confirm_mode: ["Mudar o modo de", "Change mode of", "Modus ändern von"],
  messages_per_day: ["Mensagens por dia", "Messages per day", "Nachrichten pro Tag"],
  inbound: ["Recebidas", "Inbound", "Eingehend"],
  outbound: ["Enviadas", "Outbound", "Ausgehend"],
  experiments: ["Experimentos", "Experiments", "Experimente"],
  all: ["Todos", "All", "Alle"],
  back: ["Voltar", "Back", "Zurück"],
};

const I = createContext<{ lang: Lang; setLang: (l: Lang) => void; t: (k: string) => string }>(null!);

export function I18nProvider({ children }: { children: ReactNode }) {
  const initial = (localStorage.getItem("bx_lang") as Lang) || "pt-BR";
  const [lang, setL] = useState<Lang>(LANGS.includes(initial) ? initial : "pt-BR");
  const idx = LANGS.indexOf(lang);
  const setLang = (l: Lang) => {
    localStorage.setItem("bx_lang", l);
    document.documentElement.lang = l;
    setL(l);
  };
  const t = (k: string) => D[k]?.[idx] ?? k;
  return <I.Provider value={{ lang, setLang, t }}>{children}</I.Provider>;
}

export const useI18n = () => useContext(I);

export function fmtDate(iso: string | null | undefined, lang: Lang) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(lang, { dateStyle: "short", timeStyle: "short" });
}
