import { createContext, useContext, useState, type ReactNode } from "react";

export type Lang = "pt-BR" | "en-GB" | "de-DE";
export const LANGS: Lang[] = ["pt-BR", "en-GB", "de-DE"];

const D: Record<string, [string, string, string]> = {
  // [pt-BR, en-GB, de-DE]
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
