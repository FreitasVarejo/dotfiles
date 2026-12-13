#!/usr/bin/env node
// Captura evidências de teste (terminal, front, Grafana) para colar numa PR e devolve um manifest JSON.
// Uso: node evidencias.mjs capturar|fotografar|login|instalar|doctor|alvos [...]   (formato do alvo e do roteiro: reference.md)
import { parseArgs } from "node:util";
import readline from "node:readline";
import { execFile, spawn } from "node:child_process";
import { createRequire } from "node:module";
import net from "node:net";
import { createHash, randomBytes } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const VERSAO = "3.0.0";
const PLAYWRIGHT_VERSAO = "1.63.0";
const SOCK = `evidencia-${process.pid}`; // um servidor tmux por execução: duas capturas não se derrubam
const MIN_PNG = 5000;
const LINHAS_DO_PRINT = 100; // o print do terminal mostra no máximo estas linhas; a transcrição inteira vai no <details>
const MARGEM_ANTES = 2 * 60000; // a janela do Loki: antes e depois da hora da chamada
const MARGEM_DEPOIS = 60000;
const COLUNAS_DO_PRINT = 120; // linha mais larga que isto quebra antes do print
const CABECALHOS_PADRAO = ["x-correlation-id", "x-request-id", "date"]; // cabeçalhos da resposta que o print mostra (api.cabecalhosResposta)
const SELETOR_CARREGANDO = "[data-testid='data-testid Panel loading bar'], [aria-label='Panel loading bar']";

// ---------- pastas da máquina (XDG) ----------
const xdg = (v, padrao) => process.env[v] || path.join(os.homedir(), padrao);
const DADOS = path.join(xdg("XDG_DATA_HOME", ".local/share"), "evidencias"); // node_modules e bin/
const CONFIG = path.join(xdg("XDG_CONFIG_HOME", ".config"), "evidencias");
const DIR_ALVOS = path.join(CONFIG, "alvos");
const ESTADO = path.join(xdg("XDG_STATE_HOME", ".local/state"), "evidencias"); // perfis e out/

// ---------- utilidades ----------
const expandir = (p) => (p.startsWith("~/") ? path.join(os.homedir(), p.slice(2)) : path.resolve(p));
const agora = () => Date.now();
const iso = (ms) => new Date(ms).toISOString();
const hex = (n) => randomBytes(n).toString("hex");
const horaUtc = (ms = agora()) => new Date(ms).toISOString().replace("T", " ").replace(/\.\d+Z$/, " UTC");
let LOG = null;
const log = (m) => LOG && fs.appendFileSync(LOG, `${iso(agora())} ${m}\n`);

class UsoError extends Error {
  constructor(problemas) {
    super(problemas.join("\n"));
    this.problemas = problemas;
  }
}

function run(cmd, args, { input, timeout = 60000, env, semLog = false } = {}) {
  return new Promise((resolve, reject) => {
    if (!semLog) log(`$ ${cmd} ${args.map((a) => JSON.stringify(a)).join(" ")}`);
    const c = execFile(cmd, args, { timeout, maxBuffer: 64 << 20, env: env ?? process.env }, (err, stdout, stderr) => {
      if (stderr && !semLog) log(`stderr: ${stderr.trim()}`);
      if (err) return reject(new Error(`${cmd} ${args[0] ?? ""}: ${stderr.trim() || err.message}`));
      resolve(stdout);
    });
    if (input !== undefined) c.stdin.end(input);
  });
}
const tmux = (args, o) => run("tmux", ["-L", SOCK, ...args], o);
// O tmux deixa o arquivo do socket depois do kill-server; com nome por pid ele se acumularia.
const apagarSocket = () => fs.rmSync(path.join(process.env.TMUX_TMPDIR || "/tmp", `tmux-${process.getuid()}`, SOCK), { force: true });

// ---------- dependências ----------
function carregarPlaywright() {
  try {
    return createRequire(path.join(DADOS, "node_modules", "_.js"))("playwright");
  } catch {
    throw new Error(`playwright não encontrado em ${path.join(DADOS, "node_modules")}: rode "node evidencias.mjs instalar"`);
  }
}

// PATH primeiro, depois ~/.local/share/evidencias/bin
function achar(nome) {
  const dirs = [...(process.env.PATH ?? "").split(path.delimiter).filter(Boolean), path.join(DADOS, "bin")];
  for (const d of dirs) {
    const p = path.join(d, nome);
    try {
      if (fs.statSync(p).isFile()) { fs.accessSync(p, fs.constants.X_OK); return p; }
    } catch { /* próximo */ }
  }
  return null;
}

// ---------- alvo e roteiro ----------
const ehCaminho = (v) => v.includes("/") || v.endsWith(".json");
const arquivoDoAlvo = (v) => (ehCaminho(v) ? expandir(v) : path.join(DIR_ALVOS, `${v}.json`));

function lerAlvo(v) {
  if (!v) throw new UsoError(["falta --alvo (nome em " + DIR_ALVOS + " ou caminho de um .json)"]);
  const arq = arquivoDoAlvo(v);
  if (!fs.existsSync(arq)) throw new UsoError([`alvo "${v}" não existe (procurei ${arq}); "alvos" lista os que há`]);
  let alvo;
  try {
    alvo = JSON.parse(fs.readFileSync(arq, "utf8"));
  } catch (e) {
    throw new UsoError([`alvo ${arq}: JSON inválido (${e.message})`]);
  }
  if (typeof alvo !== "object" || alvo === null || Array.isArray(alvo)) throw new UsoError([`alvo ${arq}: o JSON deve ser um objeto`]);
  alvo.nome ??= path.basename(arq, ".json");
  return { alvo, arq };
}

const ehLista = (v) => Array.isArray(v) && v.every((x) => typeof x === "string");
const umaLinha = (v) => typeof v === "string" && v.trim() !== "" && !/[\r\n]/.test(v);
// Os campos da legenda de uma evidência, como vão para o manifest: a Afirmação (`legenda`, ou null fora do roteiro), o Onde conferir e o Não prova, só se houver.
const comLegenda = ({ legenda, onde, naoProva }) => ({ legenda: legenda ?? null, ...(onde ? { onde } : {}), ...(naoProva ? { naoProva } : {}) });

const urlValida = (v) => { try { return Boolean(new URL(v)); } catch { return false; } };
const statusOk = (n) => Number.isInteger(n) && n >= 100 && n <= 599;
// `esperado`: um inteiro de 100 a 599 ou uma lista (não vazia) deles.
const esperadoOk = (v) => statusOk(v) || (Array.isArray(v) && v.length > 0 && v.every(statusOk));
const descEsperado = (e) => (e === undefined || e === null ? "2xx" : [].concat(e).join(" ou "));

// Confere o status que veio com o esperado da chamada. `code` é o status lido da resposta do xh (ausente = não respondeu).
function avaliarStatus(chamada, code, rc = null) {
  const ch = `${chamada.metodo} ${chamada.caminho}`;
  const esperado = descEsperado(chamada.esperado);
  if (!Number.isInteger(code) || code < 100) {
    return { ok: false, status: null, esperado, motivo: `${ch} não respondeu (xh sem status${rc ? `, saiu com ${rc}` : ""})` };
  }
  const lista = chamada.esperado === undefined || chamada.esperado === null ? null : [].concat(chamada.esperado);
  const ok = lista ? lista.includes(code) : code >= 200 && code < 300;
  return { ok, status: code, esperado, ...(ok ? {} : { motivo: `${ch} devolveu ${code}, esperado ${esperado}` }) };
}

// Forma do alvo: o que o código usa e não pode faltar.
function validarAlvo(alvo) {
  const p = [];
  const n = alvo.nome;
  const tem = (k) => alvo[k] !== undefined && alvo[k] !== null;
  if (alvo.repos !== undefined && !ehLista(alvo.repos)) p.push(`alvo ${n}: repos deve ser lista de "owner/name"`);
  if (alvo.notas !== undefined && !ehLista(alvo.notas)) p.push(`alvo ${n}: notas deve ser lista de textos`);
  if (alvo.descricao !== undefined && typeof alvo.descricao !== "string") p.push(`alvo ${n}: descricao deve ser texto`);
  if (tem("frontend")) {
    if (typeof alvo.frontend.url !== "string") p.push(`alvo ${n}: frontend.url ausente`);
    else if (!urlValida(alvo.frontend.url)) p.push(`alvo ${n}: frontend.url não é uma URL (recebi ${JSON.stringify(alvo.frontend.url)})`);
    if (alvo.frontend.rotasPermitidas !== undefined && !ehLista(alvo.frontend.rotasPermitidas)) p.push(`alvo ${n}: frontend.rotasPermitidas deve ser lista de strings`);
    if (alvo.frontend.rotas !== undefined && !ehLista(alvo.frontend.rotas)) p.push(`alvo ${n}: frontend.rotas deve ser lista de strings`);
    if (alvo.frontend.permiteEscrita !== undefined && typeof alvo.frontend.permiteEscrita !== "boolean") p.push(`alvo ${n}: frontend.permiteEscrita deve ser true ou false`);
    if (alvo.frontend.comando !== undefined) {
      const c = alvo.frontend.comando;
      if (!ehLista(c) || c.length === 0 || c[0] === "") p.push(`alvo ${n}: frontend.comando deve ser uma lista não vazia de strings (o programa e os argumentos, sem shell)`);
      else {
        for (const m of new Set(c.flatMap((a) => a.match(/\{[a-z]+\}/g) ?? []))) {
          if (!MARCADORES_DO_COMANDO.includes(m)) p.push(`alvo ${n}: frontend.comando tem o marcador ${m}, que não existe (valem: ${MARCADORES_DO_COMANDO.join(", ")})`);
        }
        if (!c.some((a) => a.includes("{saida}"))) p.push(`alvo ${n}: frontend.comando precisa de {saida}: o caminho do PNG que o comando deve gravar`);
      }
    }
  }
  if (tem("api")) {
    const a = alvo.api;
    if (typeof a.base !== "string") p.push(`alvo ${n}: api.base ausente`);
    else if (!urlValida(a.base)) p.push(`alvo ${n}: api.base não é uma URL (recebi ${JSON.stringify(a.base)})`);
    if (a.chamadasPadrao !== undefined && !Array.isArray(a.chamadasPadrao)) p.push(`alvo ${n}: api.chamadasPadrao deve ser lista de { metodo, caminho }`);
    else {
      (a.chamadasPadrao ?? []).forEach((c, i) => {
        if (typeof c !== "object" || c === null || typeof c.caminho !== "string") p.push(`alvo ${n}: api.chamadasPadrao[${i}] deve ser { metodo, caminho }`);
        else if (c.esperado !== undefined && !esperadoOk(c.esperado)) p.push(`alvo ${n}: api.chamadasPadrao[${i}].esperado deve ser inteiro de 100 a 599 ou lista deles`);
      });
    }
    for (const k of ["preparo", "cabecalhosResposta", "metodosPermitidos", "caminhosPermitidos"]) {
      if (a[k] !== undefined && !ehLista(a[k])) p.push(`alvo ${n}: api.${k} deve ser lista de strings`);
    }
    if (a.correlacao !== undefined && !(typeof a.correlacao === "string" && /^[A-Za-z0-9-]+$/.test(a.correlacao))) p.push(`alvo ${n}: api.correlacao deve ser o nome do cabeçalho de correlação da resposta (letras, números e hífen; ex.: "x-correlation-id")`);
    if (a.argsCurl !== undefined) p.push(`alvo ${n}: api.argsCurl saiu (a chamada agora é do xh): grave a sessão do xh em $EVID_SESSAO no preparo e diga a origem em api.tokenOrigem (reference.md)`);
    if (a.tokenOrigem !== undefined && !umaLinha(a.tokenOrigem)) p.push(`alvo ${n}: api.tokenOrigem deve ser texto de uma linha (de onde vem o token; nunca o valor)`);
  }
  if (tem("grafana")) {
    if (typeof alvo.grafana.url !== "string") p.push(`alvo ${n}: grafana.url ausente`);
    else if (!urlValida(alvo.grafana.url)) p.push(`alvo ${n}: grafana.url não é uma URL (recebi ${JSON.stringify(alvo.grafana.url)})`);
  }
  return p;
}

const METODOS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"];
const COM_CORPO = ["POST", "PUT", "PATCH", "DELETE"];
const CHAVES_ROTEIRO = ["rotulo", "chamadas", "legendaChamadas", "ondeChamadas", "naoProvaChamadas", "afirmacoesApi", "rotas", "loki", "paineis"];
const CHAVES_GRUPO = ["legenda", "onde", "naoProva", "chamadas"];
const CHAVES_CHAMADA = ["metodo", "caminho", "corpo", "fx", "grep", "anonima", "esperado"];

function lerRoteiro(arq) {
  const p = expandir(arq);
  if (!fs.existsSync(p)) throw new UsoError([`roteiro ${p} não existe`]);
  try {
    return JSON.parse(fs.readFileSync(p, "utf8"));
  } catch (e) {
    throw new UsoError([`roteiro ${p}: JSON inválido (${e.message})`]);
  }
}

// "/x" vale; "//host/x", "x" e "/\\host" não.
const caminhoOk = (v) => typeof v === "string" && /^\/(?![\/\\])/.test(v) && !/[\s]/.test(v);
const mesmaOrigem = (resolvida, base) => {
  try { return new URL(resolvida).origin === new URL(base).origin; } catch { return false; }
};

// Valor que não é lista já tem o seu erro de uso ("deve ser uma lista"): aqui vira lista vazia, para o resto da validação não cair.
const lista = (v) => (Array.isArray(v) ? v : []);

// ---------- passos do roteiro (funções puras: testáveis sem navegador) ----------
const VERBOS = ["clicar", "preencher", "selecionar", "tecla", "apagarCookies", "esperar"];
const CLICAVEIS = ["button", "link", "tab", "menuitem", "checkbox", "radio", "switch", "option"];
const CHAVES_ROTA = ["rota", "legenda", "onde", "naoProva", "bloquear", "urlEsperada", "passos", "seletor", "args"];
const MARCADORES_DO_COMANDO = ["{url}", "{rota}", "{seletor}", "{saida}"];
const TETO_PASSO = 5000;
const semBarraFinal = (c) => (c.length > 1 ? c.replace(/\/+$/, "") : c);

// O caminho (com a query, se houver) é igual a um dos bloqueados, ou começa por ele seguido de "/" ou "?".
function caminhoBloqueado(caminho, bloquear) {
  return (bloquear ?? []).some((b) => caminho === b || caminho.startsWith(`${b}/`) || caminho.startsWith(`${b}?`));
}

// Guarda de rota do caminho final (depois dos passos, ou do que o dono preparou): dentro de rotasPermitidas, ou a tela de entrar.
function guardaDeRota(caminho, frontend) {
  const perm = frontend?.rotasPermitidas;
  if (!perm) return { ok: true };
  const c = semBarraFinal(caminho);
  const entrar = frontend.entrar ? semBarraFinal(frontend.entrar) : null;
  if (perm.includes(caminho) || perm.includes(c) || (entrar && c === entrar)) return { ok: true };
  return { ok: false, motivo: `caminho final ${caminho} fora das rotas permitidas [${perm.join(", ")}] (frontend.rotasPermitidas)` };
}

const aspas = (v) => JSON.stringify(v);
// O passo como o `evidencias.md` o mostra, sem o número.
function textoDoPasso(p) {
  if (p.clicar !== undefined) {
    const extra = [p.papel !== undefined ? `papel ${p.papel}` : null, p.n !== undefined ? `n ${p.n}` : null].filter(Boolean).join(", ");
    return `clicar ${aspas(p.clicar)}${extra ? ` (${extra})` : ""}`;
  }
  if (p.preencher !== undefined) return `preencher ${aspas(p.preencher)} com ${aspas(p.valor)}`;
  if (p.selecionar !== undefined) return `selecionar ${aspas(p.valor)} em ${aspas(p.selecionar)}`;
  if (p.tecla !== undefined) return `tecla ${p.tecla}`;
  if (p.apagarCookies !== undefined) return "apagarCookies";
  return `esperar ${aspas(p.esperar)}`;
}
const transcricaoDosPassos = (passos) => passos.map((p, i) => `${i + 1}. ${textoDoPasso(p)}`);

// Valida a lista de passos de um item de `rotas`; empurra os problemas em `p`.
function validarPassos(onde, passos, p) {
  if (!Array.isArray(passos) || passos.length === 0) { p.push(`${onde}.passos: deve ser uma lista não vazia de passos`); return; }
  const linha = (o, k, v) => {
    if (typeof v !== "string" || v === "" || /[\r\n]/.test(v)) { p.push(`${o}: "${k}" deve ser texto de uma linha, sem quebra de linha`); return false; }
    return true;
  };
  passos.forEach((s, i) => {
    const o = `${onde}.passos[${i}]`;
    if (typeof s !== "object" || s === null || Array.isArray(s)) { p.push(`${o}: deve ser um objeto com um verbo (${VERBOS.join(", ")})`); return; }
    const chaves = Object.keys(s);
    const verbos = chaves.filter((k) => VERBOS.includes(k));
    const mods = ["valor", "papel", "n"];
    const outras = chaves.filter((k) => !VERBOS.includes(k) && !mods.includes(k));
    if (verbos.length === 0) {
      if (outras.length) for (const k of outras) p.push(`${o}: verbo desconhecido "${k}" (valem: ${VERBOS.join(", ")})`);
      else p.push(`${o}: sem verbo (use um de: ${VERBOS.join(", ")})`);
      return;
    }
    for (const k of outras) p.push(`${o}: chave desconhecida "${k}" (valem: ${[...VERBOS, ...mods].join(", ")})`);
    if (verbos.length > 1) { p.push(`${o}: mais de um verbo (${verbos.join(", ")}): um passo faz uma coisa`); return; }
    const v = verbos[0];
    if (v === "apagarCookies") { if (s.apagarCookies !== true) p.push(`${o}: "apagarCookies" deve ser true`); }
    else linha(o, v, s[v]);
    const precisaValor = v === "preencher" || v === "selecionar";
    if (precisaValor) { if (s.valor === undefined) p.push(`${o}: "${v}" precisa de "valor"`); else linha(o, "valor", s.valor); }
    else if (s.valor !== undefined) p.push(`${o}: "valor" só vale com preencher ou selecionar`);
    if (v !== "clicar") for (const k of ["papel", "n"]) if (s[k] !== undefined) p.push(`${o}: "${k}" só vale com clicar`);
    if (v === "clicar") {
      if (s.papel !== undefined && !CLICAVEIS.includes(s.papel)) p.push(`${o}: "papel" deve ser um de: ${CLICAVEIS.join(", ")}`);
      if (s.n !== undefined && !(Number.isInteger(s.n) && s.n >= 1)) p.push(`${o}: "n" deve ser inteiro a partir de 1`);
    }
  });
  const ultimo = passos.at(-1);
  if (typeof ultimo === "object" && ultimo !== null && !Array.isArray(ultimo) && ultimo.esperar === undefined) {
    p.push(`${onde}.passos: o último passo tem de ser "esperar" (a asserção de que a tela chegou ao estado que a mudança promete)`);
  }
}

// Junta o que pedem as flags ou o roteiro (ou o padrão do alvo) e valida tudo, juntando todos os problemas.
// Nada de rede nem de navegador antes disto.
function planejar(alvo, opts, roteiro) {
  const p = validarAlvo(alvo);
  const nome = alvo.nome;
  const g = alvo.grafana ?? null;
  const plano = { rotulo: null, chamadas: [], grupos: [], commit: null, referencia: null, rotas: [], loki: [], paineis: [] };

  for (const f of ["commit", "referencia"]) {
    if (opts[f] === undefined) continue;
    if (umaLinha(opts[f])) plano[f] = opts[f].trim();
    else p.push(`--${f} deve ser texto de uma linha, sem quebra de linha`);
  }
  const comRoteiro = opts.roteiro !== undefined; // roteiro null (ou lista, número...) é roteiro, e inválido
  const chavesDoItem = (lugar, obj, validas, ignorar = []) => {
    for (const k of Object.keys(obj)) if (!validas.includes(k) && !ignorar.includes(k)) p.push(`${lugar}: chave desconhecida "${k}" (valem: ${validas.join(", ")})`);
  };
  const semQuebra = (lugar, k, v) => {
    if (v === undefined) return null;
    if (typeof v !== "string" || v === "" || /[\r\n]/.test(v)) { p.push(`${lugar}: "${k}" deve ser texto de uma linha, sem quebra de linha`); return null; }
    return v;
  };
  if (comRoteiro) {
    for (const f of ["rota", "chamada", "rotulo"]) {
      if (opts[f] !== undefined) p.push(`--${f} não se mistura com --roteiro`);
    }
    if (typeof roteiro !== "object" || Array.isArray(roteiro) || roteiro === null) {
      p.push("roteiro: o JSON deve ser um objeto (não null, lista, texto nem número)");
      roteiro = {};
    }
    for (const k of Object.keys(roteiro)) {
      if (!CHAVES_ROTEIRO.includes(k) && k !== "mostraChamadas") p.push(`roteiro: chave desconhecida "${k}" (valem: ${CHAVES_ROTEIRO.join(", ")})`);
    }
    for (const k of ["chamadas", "afirmacoesApi", "rotas", "loki", "paineis"]) {
      if (roteiro[k] !== undefined && roteiro[k] !== null && !Array.isArray(roteiro[k])) p.push(`roteiro.${k}: deve ser uma lista`);
    }
    if (roteiro.rotulo !== undefined && roteiro.rotulo !== null && !umaLinha(roteiro.rotulo)) p.push("roteiro.rotulo: deve ser texto de uma linha");
    plano.rotulo = roteiro.rotulo ?? null;
  } else {
    plano.rotulo = opts.rotulo ?? null;
  }

  // Os campos da legenda de um item: `legenda` (a Afirmação) e `onde` (Onde conferir) obrigatórios, `naoProva` opcional, os três de uma
  // linha. O script confere presença e forma, não o conteúdo. `ref(k)` diz de onde o problema fala (o item, ou a chave do topo do roteiro).
  const DICAS = {
    legenda: "a Afirmação: o que o revisor verifica, numa linha",
    onde: "o Onde conferir: o campo ou a saída do print, o valor esperado e o valor que provaria o contrário, numa linha",
  };
  const campo = (ref, k, v, obrigatorio) => {
    if (v === undefined || v === null) {
      if (obrigatorio) p.push(`${ref(k)} é obrigatório (${DICAS[obrigatorio]})`);
      return null;
    }
    if (!umaLinha(v)) { p.push(`${ref(k)} deve ser texto de uma linha, sem quebra de linha`); return null; }
    return v.trim();
  };
  const camposDaLegenda = (ref, x, nomes = { legenda: "legenda", onde: "onde", naoProva: "naoProva" }, { exigir = true, titulo } = {}) => {
    const legenda = campo(ref, nomes.legenda, x[nomes.legenda] ?? titulo, exigir && "legenda");
    const onde = campo(ref, nomes.onde, x[nomes.onde], exigir && "onde");
    const naoProva = campo(ref, nomes.naoProva, x[nomes.naoProva], false);
    return { legenda, onde, naoProva };
  };
  const itemRef = (lugar) => (k) => `${lugar}: ${k}`;
  const topoRef = (k) => `roteiro.${k}`;
  // `mostra` e `mostraChamadas` saíram: o script não escreve mais texto de legenda.
  const mostraSaiu = (ref, x, k, legenda, onde, naoProva) => {
    if (x[k] !== undefined) p.push(`${ref(k)} saiu: escreva "${legenda}" (a Afirmação) e "${onde}" (o Onde conferir); o que o print não prova vai em "${naoProva}"`);
  };
  const mostraDoItem = (lugar, x) => mostraSaiu(itemRef(lugar), x, "mostra", "legenda", "onde", "naoProva");

  // --- chamadas ---
  // Cada chamada vai para um grupo: o que tem a sua Afirmação, o seu Onde conferir e a sua captura de terminal. `chamadas` é a lista
  // de todas, na ordem global (a que `chamada` do Loki conta, a partir de 1); `grupos`, onde cada grupo começa e termina nela.
  const lerChamada = (c, lugar) => {
    if (typeof c !== "object" || c === null || Array.isArray(c)) { p.push(`${lugar}: deve ser { "metodo", "caminho" }`); return null; }
    chavesDoItem(lugar, c, CHAVES_CHAMADA);
    if (c.esperado !== undefined && !esperadoOk(c.esperado)) p.push(`${lugar}: "esperado" deve ser inteiro de 100 a 599 ou lista deles`);
    if (c.fx !== undefined && c.grep !== undefined) p.push(`${lugar}: "fx" e "grep" não se misturam (um filtro por chamada)`);
    if (c.anonima !== undefined && typeof c.anonima !== "boolean") p.push(`${lugar}: "anonima" deve ser true ou false`);
    return { lugar, metodo: String(c.metodo ?? "GET").toUpperCase(), caminho: c.caminho, corpo: c.corpo, fx: semQuebra(lugar, "fx", c.fx), grep: semQuebra(lugar, "grep", c.grep), anonima: c.anonima === true, esperado: c.esperado };
  };
  const chamadas = [];
  const grupos = [];
  const novoGrupo = (legenda, lista) => {
    const inicio = chamadas.length;
    chamadas.push(...lista);
    grupos.push({ ...legenda, inicio, fim: chamadas.length });
  };
  if (comRoteiro) {
    const curta = ["legendaChamadas", "ondeChamadas", "naoProvaChamadas", "mostraChamadas"];
    const temCurta = (Array.isArray(roteiro.chamadas) && roteiro.chamadas.length > 0) || curta.some((k) => roteiro[k] !== undefined && roteiro[k] !== null);
    const temLista = roteiro.afirmacoesApi !== undefined && roteiro.afirmacoesApi !== null;
    if (temLista && temCurta) p.push('roteiro.afirmacoesApi não se mistura com a forma curta (chamadas, legendaChamadas, ondeChamadas, naoProvaChamadas): use uma das duas formas, uma afirmação por grupo de chamadas');
    if (temLista) {
      lista(roteiro.afirmacoesApi).forEach((g, i) => {
        const lugar = `roteiro.afirmacoesApi[${i}]`;
        if (typeof g !== "object" || g === null || Array.isArray(g)) { p.push(`${lugar}: deve ser { "legenda", "onde", "chamadas" }`); return; }
        chavesDoItem(lugar, g, CHAVES_GRUPO, ["mostra"]);
        mostraDoItem(lugar, g);
        const legenda = camposDaLegenda(itemRef(lugar), g);
        if (!Array.isArray(g.chamadas) || g.chamadas.length === 0) { p.push(`${lugar}: "chamadas" deve ser uma lista não vazia de { "metodo", "caminho" }`); return; }
        novoGrupo(legenda, g.chamadas.map((c, j) => lerChamada(c, `${lugar}.chamadas[${j}]`)).filter(Boolean));
      });
    } else if (temCurta) {
      mostraSaiu(topoRef, roteiro, "mostraChamadas", "legendaChamadas", "ondeChamadas", "naoProvaChamadas");
      const legenda = camposDaLegenda(topoRef, roteiro, { legenda: "legendaChamadas", onde: "ondeChamadas", naoProva: "naoProvaChamadas" });
      const todas = lista(roteiro.chamadas);
      if (!todas.length) p.push('roteiro.legendaChamadas, roteiro.ondeChamadas e roteiro.naoProvaChamadas só valem com "chamadas"');
      else novoGrupo(legenda, todas.map((c, i) => lerChamada(c, `roteiro.chamadas[${i}]`)).filter(Boolean));
    }
  } else if (opts.chamada?.length) {
    novoGrupo({ legenda: null }, opts.chamada.map((c, i) => {
      const [metodo, caminho, esp, ...resto] = c.trim().split(/\s+/);
      const lugar = `--chamada #${i + 1}`;
      if (!caminho || resto.length || (esp !== undefined && !(/^\d{3}$/.test(esp) && statusOk(Number(esp))))) { p.push(`${lugar}: use "METODO /caminho [status esperado]"`); return null; }
      return { lugar, metodo: metodo.toUpperCase(), caminho, ...(esp !== undefined ? { esperado: Number(esp) } : {}) };
    }).filter(Boolean));
  } else if (alvo.api?.chamadasPadrao && !opts.painel) {
    novoGrupo({ legenda: null }, alvo.api.chamadasPadrao.map((c, i) => {
      const lugar = `api.chamadasPadrao[${i}]`;
      if (typeof c !== "object" || c === null) { p.push(`${lugar}: deve ser { "metodo", "caminho" }`); return null; }
      return { lugar, metodo: String(c.metodo ?? "GET").toUpperCase(), caminho: c.caminho, fx: c.fx ?? null, grep: c.grep ?? null, anonima: c.anonima === true, esperado: c.esperado };
    }).filter(Boolean));
  }
  if (chamadas.length && !alvo.api) p.push(`o alvo "${nome}" não tem api: não há como fazer chamadas`);
  for (const c of chamadas) {
    if (!METODOS.includes(c.metodo)) p.push(`${c.lugar}: método "${c.metodo}" desconhecido`);
    if (!caminhoOk(c.caminho)) { p.push(`${c.lugar}: caminho deve ser texto começando por uma única "/" (recebi ${JSON.stringify(c.caminho)})`); continue; }
    if (alvo.api && urlValida(alvo.api.base) && !mesmaOrigem(alvo.api.base.replace(/\/+$/, "") + c.caminho, alvo.api.base)) {
      p.push(`${c.lugar}: caminho ${c.caminho} sairia da origem de api.base (${alvo.api.base})`);
      continue;
    }
    if (c.corpo !== undefined && !COM_CORPO.includes(c.metodo)) p.push(`${c.lugar}: ${c.metodo} não leva corpo`);
    const a = alvo.api;
    if (!a) continue;
    if (a.metodosPermitidos && !a.metodosPermitidos.map((m) => m.toUpperCase()).includes(c.metodo)) {
      p.push(`${c.lugar}: ${c.metodo} ${c.caminho} recusado: o alvo "${nome}" só permite os métodos [${a.metodosPermitidos.join(", ")}] (api.metodosPermitidos)`);
    }
    if (a.caminhosPermitidos && !a.caminhosPermitidos.includes(c.caminho)) {
      p.push(`${c.lugar}: ${c.metodo} ${c.caminho} recusado: o alvo "${nome}" só permite os caminhos [${a.caminhosPermitidos.join(", ")}] (api.caminhosPermitidos)`);
    }
  }
  plano.chamadas = chamadas.map(({ metodo, caminho, corpo, fx, grep, anonima, esperado }) => ({
    metodo, caminho, ...(corpo !== undefined ? { corpo } : {}), ...(fx ? { fx } : {}), ...(grep ? { grep } : {}), ...(anonima ? { anonima } : {}),
    ...(esperado !== undefined ? { esperado } : {}),
  }));
  plano.grupos = grupos;
  if (opts.painel && plano.chamadas.length) p.push("--painel (captura de um painel do tmux) não se mistura com chamadas");

  // --- rotas ---
  let rotas;
  if (comRoteiro) {
    rotas = lista(roteiro.rotas).map((r, i) => {
      const lugar = `roteiro.rotas[${i}]`;
      if (typeof r === "string") {
        p.push(`${lugar}: o item em texto puro não vale: use { "rota": ${aspas(r)}, "legenda": "<a Afirmação>", "onde": "<o Onde conferir>" }`);
        return { rota: r, legenda: null, lugar };
      }
      if (r && typeof r === "object" && !Array.isArray(r)) {
        chavesDoItem(lugar, r, CHAVES_ROTA, ["mostra"]);
        mostraDoItem(lugar, r);
        const item = { rota: r.rota, ...camposDaLegenda(itemRef(lugar), r), lugar };
        const comComando = Boolean(alvo.frontend?.comando);
        if (comComando) {
          for (const k of ["passos", "bloquear"]) {
            if (r[k] !== undefined) p.push(`${lugar}: "${k}" só vale no caminho nativo; o alvo "${nome}" delega a tela a um comando (frontend.comando): leve os passos no comando, com "args"`);
          }
        }
        if (r.seletor !== undefined) {
          if (!comComando) p.push(`${lugar}: "seletor" só vale quando o alvo delega a tela a um comando (frontend.comando)`);
          else { const sel = semQuebra(lugar, "seletor", r.seletor); if (sel) item.seletor = sel.trim(); }
        }
        if (r.args !== undefined) {
          if (!comComando) p.push(`${lugar}: "args" só vale quando o alvo delega a tela a um comando (frontend.comando)`);
          else if (!ehLista(r.args) || r.args.some((a) => /[\r\n]/.test(a))) p.push(`${lugar}: "args" deve ser lista de strings de uma linha`);
          else item.args = r.args;
        }
        if (r.bloquear !== undefined) {
          const b = r.bloquear;
          if (!Array.isArray(b) || b.length === 0 || !b.every((c) => caminhoOk(c) && !/[?#]/.test(c))) {
            p.push(`${lugar}: "bloquear" deve ser uma lista não vazia de caminhos, cada um começando por uma única "/" e sem query`);
          } else item.bloquear = b;
        }
        if (r.urlEsperada !== undefined) {
          if (!caminhoOk(r.urlEsperada) || /[?#]/.test(r.urlEsperada)) p.push(`${lugar}: "urlEsperada" deve ser um caminho começando por uma única "/" e sem query`);
          else item.urlEsperada = r.urlEsperada;
        }
        if (r.passos !== undefined) {
          validarPassos(lugar, r.passos, p);
          if (Array.isArray(r.passos)) item.passos = r.passos;
        }
        return item;
      }
      p.push(`${lugar}: deve ser { ${CHAVES_ROTA.map(aspas).join(", ")} }`);
      return null;
    });
  } else if (opts.rota?.length) {
    rotas = opts.rota.map((r, i) => ({ rota: r, legenda: null, lugar: `--rota #${i + 1}` }));
  } else if (alvo.frontend) {
    rotas = (alvo.frontend.rotas ?? ["/"]).map((r, i) => ({ rota: r, legenda: null, lugar: `frontend.rotas[${i}]` }));
  } else {
    rotas = [];
  }
  rotas = rotas.filter(Boolean);
  if (rotas.length && !alvo.frontend) p.push(`o alvo "${nome}" não tem frontend: não há como capturar rotas`);
  for (const r of rotas) {
    if (!caminhoOk(r.rota)) { p.push(`${r.lugar}: rota deve ser texto começando por uma única "/" (recebi ${JSON.stringify(r.rota)})`); continue; }
    if (alvo.frontend && urlValida(alvo.frontend.url) && !mesmaOrigem(new URL(r.rota, alvo.frontend.url).href, alvo.frontend.url)) {
      p.push(`${r.lugar}: rota ${r.rota} sairia da origem de frontend.url (${alvo.frontend.url})`);
      continue;
    }
    const perm = alvo.frontend?.rotasPermitidas;
    if (perm && !perm.includes(r.rota)) {
      p.push(`${r.lugar}: rota ${r.rota} recusada: o alvo "${nome}" só permite as rotas [${perm.join(", ")}] (frontend.rotasPermitidas)`);
    }
  }
  for (const r of rotas) {
    const perm = alvo.frontend?.rotasPermitidas;
    const entrar = alvo.frontend?.entrar;
    if (r.urlEsperada && perm && !perm.includes(r.urlEsperada) && !(entrar && semBarraFinal(entrar) === semBarraFinal(r.urlEsperada))) {
      p.push(`${r.lugar}: urlEsperada ${r.urlEsperada} recusada: o alvo "${nome}" só permite as rotas [${perm.join(", ")}] e a tela de entrar (frontend.rotasPermitidas, frontend.entrar)`);
    }
  }
  plano.rotas = rotas.map(({ rota, legenda, onde, naoProva, bloquear, urlEsperada, passos, seletor, args }) => ({
    rota, ...comLegenda({ legenda, onde, naoProva }), ...(seletor ? { seletor } : {}), ...(args ? { args } : {}), ...(bloquear ? { bloquear } : {}), ...(urlEsperada ? { urlEsperada } : {}), ...(passos ? { passos } : {}),
  }));

  // --- loki ---
  let consultas;
  if (comRoteiro) {
    consultas = lista(roteiro.loki).map((q, i) => {
      const lugar = `roteiro.loki[${i}]`;
      if (typeof q !== "object" || q === null || Array.isArray(q)) { p.push(`${lugar}: deve ser { "query", "titulo"|"legenda" }`); return null; }
      chavesDoItem(lugar, q, ["query", "titulo", "legenda", "onde", "naoProva", "chamada", "ausencia", "volume"], ["mostra"]);
      mostraDoItem(lugar, q);
      if (typeof q.query !== "string" || q.query.trim() === "") { p.push(`${lugar}: falta "query"`); return null; }
      if (q.chamada !== undefined && !(Number.isInteger(q.chamada) && q.chamada >= 1)) p.push(`${lugar}: "chamada" deve ser inteiro a partir de 1 (a posição da chamada, contando as de todos os grupos de "afirmacoesApi" em ordem)`);
      if (q.ausencia !== undefined && typeof q.ausencia !== "boolean") p.push(`${lugar}: "ausencia" deve ser true ou false`);
      const ausencia = q.ausencia === true;
      if (ausencia && !(typeof q.volume === "string" && q.volume.trim() !== "" && !/[\r\n]/.test(q.volume))) {
        p.push(`${lugar}: "ausencia" pede "volume": a query de volume do serviço na mesma janela (uma linha), que prova que o serviço estava ativo`);
      } else if (!ausencia && q.volume !== undefined) p.push(`${lugar}: "volume" só vale com "ausencia": true`);
      else if (ausencia && /\{(trace_id|correlation_id)\}/.test(q.volume)) p.push(`${lugar}: "volume" é do serviço inteiro: sem {trace_id} nem {correlation_id}`);
      const { legenda, onde, naoProva } = camposDaLegenda(itemRef(lugar), q, undefined, { titulo: q.titulo });
      return { lugar, query: q.query, legenda, onde, naoProva, ...(Number.isInteger(q.chamada) ? { chamada: q.chamada } : {}), ...(ausencia ? { ausencia: true, volume: q.volume } : {}) };
    });
  } else if (g?.loki?.query) {
    consultas = [{ lugar: "grafana.loki.query", query: g.loki.query, legenda: null, onde: null, naoProva: null }];
  } else {
    consultas = [];
  }
  consultas = consultas.filter(Boolean);
  if (consultas.length && !g) p.push(`o alvo "${nome}" não tem grafana: não há como capturar Loki`);
  else if (consultas.length && !g.loki) p.push(`o alvo "${nome}" não tem grafana.loki: não há como capturar Loki`);
  for (const q of consultas) {
    if (q.query.includes("{trace_id}") && !plano.chamadas.length) {
      p.push(`${q.lugar}: a query usa {trace_id}, mas o roteiro não tem nenhuma chamada (sem chamada não há trace id)`);
    }
    if (q.chamada !== undefined && q.chamada > plano.chamadas.length) {
      p.push(`${q.lugar}: "chamada" ${q.chamada}, mas o roteiro tem ${plano.chamadas.length} chamada(s)`);
    }
    if (q.query.includes("{correlation_id}")) {
      if (!alvo.api?.correlacao) p.push(`${q.lugar}: a query usa {correlation_id}, mas o alvo "${nome}" não diz o cabeçalho de correlação da resposta (api.correlacao)`);
      if (!plano.chamadas.length) p.push(`${q.lugar}: a query usa {correlation_id}, mas o roteiro não tem nenhuma chamada (sem chamada não há id de correlação)`);
      else if (plano.chamadas.length > 1 && q.chamada === undefined) p.push(`${q.lugar}: a query usa {correlation_id} e o roteiro tem ${plano.chamadas.length} chamadas: diga de qual com "chamada" (1 a ${plano.chamadas.length})`);
    }
  }
  plano.loki = consultas.map(({ query, legenda, onde, naoProva, chamada, ausencia, volume }) => ({ query, ...comLegenda({ legenda, onde, naoProva }), ...(chamada !== undefined ? { chamada } : {}), ...(ausencia ? { ausencia, volume } : {}) }));

  // --- painéis ---
  const CHAVES_PAINEL = ["id", "dashboardUid", "titulo", "legenda", "onde", "naoProva", "promql", "legendFormat", "datasourceUid"];
  const validarPainel = (lugar, x, exigir) => {
    if (typeof x !== "object" || x === null || Array.isArray(x)) { p.push(`${lugar}: deve ser { "promql", "legenda" } ou { "dashboardUid", "id", "legenda" }`); return null; }
    chavesDoItem(lugar, x, CHAVES_PAINEL, ["mostra"]);
    mostraDoItem(lugar, x);
    const temPromql = x.promql !== undefined, temId = x.id !== undefined;
    if (temPromql && temId) { p.push(`${lugar}: "promql" e "id" não se misturam: ou a query vem do roteiro, ou do painel do dashboard`); return null; }
    if (!temPromql && !temId) { p.push(`${lugar}: falta "promql" (a query) ou "id" (o painel do dashboard)`); return null; }
    const textos = comLegenda(camposDaLegenda(itemRef(lugar), x, undefined, { exigir }));
    if (temPromql) {
      semQuebra(lugar, "promql", x.promql);
      if (typeof x.promql !== "string" || x.promql.trim() === "") p.push(`${lugar}: "promql" deve ser texto de uma linha, sem quebra de linha`);
      if (x.legendFormat !== undefined) semQuebra(lugar, "legendFormat", x.legendFormat);
      for (const k of ["dashboardUid", "titulo"]) if (x[k] !== undefined) p.push(`${lugar}: "${k}" só vale com "id" (painel de dashboard)`);
      const ds = x.datasourceUid ?? g?.prometheus?.datasourceUid;
      if (g?.prometheus && typeof ds !== "string") p.push(`${lugar}: "promql" precisa do uid do datasource: "datasourceUid" no item ou grafana.prometheus.datasourceUid no alvo`);
      return { lugar, promql: x.promql, ...(x.legendFormat ? { legendFormat: x.legendFormat } : {}), ...(x.datasourceUid ? { datasourceUid: x.datasourceUid } : {}), ...textos };
    }
    if (!Number.isInteger(x.id)) { p.push(`${lugar}: "id" deve ser inteiro`); return null; }
    if (x.legendFormat !== undefined) p.push(`${lugar}: "legendFormat" só vale com "promql" (com "id", vem do JSON do painel)`);
    return { lugar, id: x.id, dashboardUid: x.dashboardUid ?? g?.prometheus?.dashboardUid, ...(x.titulo ? { titulo: x.titulo } : {}), ...(x.datasourceUid ? { datasourceUid: x.datasourceUid } : {}), ...textos };
  };
  let paineis;
  if (comRoteiro) paineis = lista(roteiro.paineis).map((x, i) => validarPainel(`roteiro.paineis[${i}]`, x, true));
  else if (g?.prometheus?.paineis) paineis = g.prometheus.paineis.map((x, i) => validarPainel(`grafana.prometheus.paineis[${i}]`, x, false));
  else paineis = [];
  paineis = paineis.filter(Boolean);
  if (paineis.length && !g) p.push(`o alvo "${nome}" não tem grafana: não há como capturar painéis`);
  else if (paineis.length && !g.prometheus) p.push(`o alvo "${nome}" não tem grafana.prometheus: não há como capturar painéis`);
  for (const x of paineis) {
    if (g?.prometheus && x.id !== undefined && typeof x.dashboardUid !== "string") p.push(`${x.lugar}: sem "dashboardUid" no painel nem em grafana.prometheus.dashboardUid`);
  }
  plano.paineis = paineis.map(({ lugar, ...resto }) => resto);

  if (opts.painel === undefined && !plano.chamadas.length && !plano.rotas.length && !plano.loki.length && !plano.paineis.length && !p.length) {
    p.push(comRoteiro ? "roteiro sem nenhuma evidência (chamadas, rotas, loki e paineis estão vazios ou ausentes)" : `o padrão do alvo "${nome}" não tem nenhuma evidência: passe --roteiro`);
  }
  if (p.length) throw new UsoError(p);
  return plano;
}

// ---------- terminal ----------
// Texto digitado no terminal: aceita o que o shell aceita e mostra o nome da variável, nunca o valor.
const SEGURO = /^[\w@%+=:,./-]+$/;
const sq = (s) => `'${String(s).replaceAll("'", `'\\''`)}'`;
const url = (s) => (SEGURO.test(s) ? s : sq(s));

// Resposta do xh (o texto sem ANSI, como o wrapper o guarda): status e cabeçalhos (nomes em minúsculas), lidos do arquivo e não do print.
function lerResposta(txt) {
  const linhas = String(txt).split("\n").map((l) => l.replace(/\r$/, ""));
  const i = linhas.findIndex((l) => /^HTTP\/\S+ \d{3}\b/.test(l));
  if (i < 0) return { status: null, cabecalhos: {} };
  const status = Number(/^HTTP\/\S+ (\d{3})/.exec(linhas[i])[1]);
  const cabecalhos = {};
  for (const l of linhas.slice(i + 1)) {
    if (l === "") break;
    const m = /^([^:\s]+):\s*(.*)$/.exec(l);
    if (m) cabecalhos[m[1].toLowerCase()] = cabecalhos[m[1].toLowerCase()] === undefined ? m[2] : `${cabecalhos[m[1].toLowerCase()]}, ${m[2]}`;
  }
  return { status, cabecalhos };
}

// Quebra uma linha com sequências ANSI em linhas de no máximo `largura` colunas visíveis. As sequências não contam e não se partem;
// o estado das cores segue para a linha de baixo (quem lê o texto, o freeze, trata tudo como um fluxo só).
const SEQUENCIA_ANSI = /\x1b\[[0-9;?]*[ -\/]*[@-~]/y;
function quebrarLinhaAnsi(linha, largura) {
  const linhas = [];
  let atual = "", visiveis = 0;
  for (let i = 0; i < linha.length;) {
    SEQUENCIA_ANSI.lastIndex = i;
    const m = SEQUENCIA_ANSI.exec(linha);
    if (m) { atual += m[0]; i += m[0].length; continue; }
    const c = String.fromCodePoint(linha.codePointAt(i));
    if (visiveis === largura) { linhas.push(atual); atual = ""; visiveis = 0; }
    atual += c;
    visiveis++;
    i += c.length;
  }
  linhas.push(atual);
  return linhas;
}
const quebrarAnsi = (texto, largura) => texto.split("\n").flatMap((l) => quebrarLinhaAnsi(l, largura));

// O que o print do terminal mostra: o texto quebrado em `colunas` e cortado em `max` linhas. `total` é o que haveria sem o corte.
function recortarParaPrint(ansi, colunas = COLUNAS_DO_PRINT, max = LINHAS_DO_PRINT) {
  const linhas = quebrarAnsi(ansi.replace(/\s+$/, ""), colunas);
  return { texto: linhas.slice(0, max).join("\n") + "\n", total: linhas.length, mostradas: Math.min(max, linhas.length) };
}

// Uma captura de terminal por grupo de chamadas (`plano.grupos`: onde cada um começa e termina em `plano.chamadas`; sem grupos, um só com todas),
// no mesmo tmux: entre um grupo e outro a tela é limpa, e o print de cada um só tem as chamadas dele. Devolve `capturas`: por grupo, o texto
// com cores (`ansi`), os comandos (`cmds`), o SVG (`terminal-<n>.svg`) e `linhas` do print.
async function terminal(alvo, plano, opts, ctx) {
  const { out, traceId } = ctx;
  const { chamadas } = plano;
  const grupos = plano.grupos?.length ? plano.grupos : [{ inicio: 0, fim: chamadas.length }];
  const brutos = []; // { ansi, cmds } de cada grupo
  let janela = null;
  let statuses = [];
  if (opts.painel) {
    const base = opts["tmux-socket"] ? ["-L", opts["tmux-socket"]] : [];
    const ansi = await run("tmux", [...base, "capture-pane", "-p", "-e", "-J", "-S", "-", "-t", opts.painel]);
    brutos.push({ ansi: ansi.replace(/\s+$/, "") + "\n", cmds: [`tmux capture-pane -p -e -t ${opts.painel}`] });
  } else {
    const fx = achar("fx");
    if (!fx) throw new Error(`fx não encontrado no PATH nem em ${path.join(DADOS, "bin")}: rode "doctor"`);
    const xh = achar("xh");
    if (!xh) throw new Error(`xh não encontrado no PATH nem em ${path.join(DADOS, "bin")}: rode "doctor"`);
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "evid-"));
    ctx.tmp = tmp;
    const cfg = path.join(tmp, "cfg");
    fs.mkdirSync(cfg);
    // wrapper "fx": corpo vazio ou não JSON aparece como está (senão chama o fx de verdade)
    fs.writeFileSync(
      path.join(tmp, "fx"),
      `#!/bin/bash\nf=$1\nif [ ! -s "$f" ]; then echo '(corpo vazio)'; exit 0; fi\n${sq(fx)} "$@" 2>/dev/null || { cat "$f"; echo; }\n`,
      { mode: 0o755 },
    );
    // Cabeçalhos da resposta que o print mostra: os que o alvo lista mais o de correlação.
    const mostrar = [...new Set([...(alvo.api.cabecalhosResposta ?? CABECALHOS_PADRAO), ...(alvo.api.correlacao ? [alvo.api.correlacao] : [])].map((h) => h.toLowerCase()))];
    fs.writeFileSync(path.join(cfg, "cabecalhos"), mostrar.join("\n") + "\n");
    // wrapper "xh": invisível no print. Antes do `gravar` (o preparo) só repassa. Depois: roda o xh com o print `Bhb` (corpo do request,
    // cabeçalhos e corpo da resposta, sem os cabeçalhos do request), guarda a resposta inteira em $EVID_TMP/st/<n>.{ansi,txt} e o exit em
    // <n>.rc (o Node lê status e cabeçalhos daí, não do texto do painel) e mostra no painel só os cabeçalhos da resposta listados. Com
    // cfg/<n>.origem, a chamada é autenticada: a linha `Authorization: <omitido> · token: <origem>` entra no lugar dos cabeçalhos do request.
    // Com cfg/<n>.semcorpo (a chamada tem filtro), o corpo fica de fora do painel: quem o mostra é o filtro, sobre $EVID_TMP/b<n>.json.
    fs.writeFileSync(
      path.join(tmp, "xh"),
      [
        "#!/bin/bash",
        `real=${sq(xh)}`,
        `if [ ! -e "$EVID_TMP/gravar" ]; then exec "$real" "$@"; fi`,
        `d="$EVID_TMP/st"; c="$EVID_TMP/cfg"; mkdir -p "$d"`,
        `n=$(( $(cat "$d/n" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$d/n"`,
        `"$real" -I --pretty=all --style=monokai --print=Bhb --timeout=30 "$@" > "$d/$n.ansi" 2> "$d/$n.err"`,
        `echo "$?" > "$d/$n.rc"`,
        `grep -v '^xh: warning: HTTP ' "$d/$n.err" >&2`, // o aviso de status de erro é ruído: o status já vem na primeira linha da resposta
        `sed -E 's/\\x1b\\[[0-9;?]*[ -\\/]*[@-~]//g' "$d/$n.ansi" > "$d/$n.txt"`,
        `awk 's==0 && /^HTTP\\/[0-9.]+ [0-9][0-9][0-9]/ {s=1; next} s==1 && $0=="" {s=2; next} s==2 {print}' "$d/$n.txt" > "$EVID_TMP/b$n.json"`,
        `[ -f "$c/$n.origem" ] && printf 'Authorization: <omitido> · token: %s\\n' "$(cat "$c/$n.origem")"`,
        `sem=0; [ -f "$c/$n.semcorpo" ] && sem=1`,
        `awk -v sem="$sem" -v lista="$c/cabecalhos" '`,
        `  function limpa(s) { gsub(/\\033\\[[0-9;?]*[ -\\/]*[@-~]/, "", s); return s }`,
        `  BEGIN { while ((getline l < lista) > 0) keep[l] = 1; st = 0 }`,
        `  { p = limpa($0)`,
        `    if (st == 0) { print; if (p ~ /^HTTP\\/[0-9.]+ [0-9][0-9][0-9]/) st = 1; next }`,
        `    if (st == 1) { if (p == "") { st = 2; if (!sem) print; next } nome = p; sub(/:.*/, "", nome); if (tolower(nome) in keep) print; next }`,
        `    if (!sem) print }' "$d/$n.ansi"`,
        `exit "$(cat "$d/$n.rc")"`,
        "",
      ].join("\n"),
      { mode: 0o755 },
    );
    await tmux(["kill-server"]).catch(() => {});
    // PROMPT_COMMAND sinaliza o canal "p" antes de cada prompt: é o fim de cada comando (sem sleep, sem digitar à frente)
    await tmux(
      ["-f", "/dev/null", "new-session", "-d", "-s", "ev", "-x", "240", "-y", "36", "-c", tmp,
        "env", "-u", "NO_COLOR", "COLORTERM=truecolor", "CLICOLOR_FORCE=1", "PS1=$ ", "PS2=  ", "HISTFILE=/dev/null", "PROMPT_COMMAND=tmux wait-for -S p",
        `EVID_TMP=${tmp}`, `EVID_SESSAO=${path.join(tmp, "sessao.json")}`, `XH_CONFIG_DIR=${path.join(tmp, "xhconf")}`, `PATH=${tmp}:${process.env.PATH}`,
        "bash", "--norc", "--noprofile"],
    );
    ctx.tmuxSubiu = true;
    const esperaPrompt = async () => {
      await tmux(["wait-for", "p"], { timeout: 30000 });
      const limite = agora() + 5000; // o sinal sai um instante antes de o prompt ser desenhado
      for (;;) {
        const linhas = (await tmux(["capture-pane", "-p", "-t", "ev"], { semLog: true })).trimEnd().split("\n");
        if (linhas.at(-1) === "$") return;
        if (agora() > limite) throw new Error("prompt do bash não voltou em 5 s");
        await new Promise((r) => setTimeout(r, 10));
      }
    };
    const digita = async (linha, o) => {
      await tmux(["send-keys", "-t", "ev", "-l", "--", linha], o);
      await tmux(["send-keys", "-t", "ev", "Enter"], o);
    };
    await esperaPrompt();
    // preparo: fora do print (o conteúdo não vai para o log; pode citar segredos pelo nome). Grava $EVID_SESSAO quando o alvo tem token.
    const preparo = alvo.api?.preparo ?? [];
    if (preparo.length) {
      log(`preparo: ${preparo.length} linha(s), fora do print`);
      for (const l of preparo) {
        await digita(l, { semLog: true });
        await esperaPrompt();
      }
      await digita("clear");
      await esperaPrompt();
      await tmux(["clear-history", "-t", "ev"]);
    }
    const sessao = path.join(tmp, "sessao.json");
    const temSessao = fs.existsSync(sessao);
    if (temSessao) fs.chmodSync(sessao, 0o600);
    if (alvo.api.tokenOrigem && !temSessao && chamadas.some((c) => !c.anonima)) {
      throw new Error(`api.tokenOrigem existe, mas o preparo não gravou a sessão do xh em $EVID_SESSAO: ${alvo.nome}`);
    }
    fs.writeFileSync(path.join(tmp, "gravar"), "");
    const t0 = agora();
    const base = alvo.api.base.replace(/\/+$/, "");
    let cmds = [], g = 0;
    for (const [i, c] of chamadas.entries()) {
      const tp = `00-${traceId}-${hex(8)}-01`;
      const autenticada = Boolean(alvo.api.tokenOrigem) && !c.anonima; // chamada anônima: sem a sessão (o preparo já rodou)
      const filtro = c.grep ? `grep -E ${sq(c.grep)} b${i + 1}.json` : c.fx ? `fx b${i + 1}.json ${sq(c.fx)}` : null;
      if (autenticada) fs.writeFileSync(path.join(cfg, `${i + 1}.origem`), alvo.api.tokenOrigem);
      if (filtro) fs.writeFileSync(path.join(cfg, `${i + 1}.semcorpo`), "");
      const partes = [
        `xh${autenticada ? ` --session-read-only "$EVID_SESSAO"` : ""} ${c.metodo} ${url(base + c.caminho)} traceparent:${tp}`,
        ...(c.corpo !== undefined ? [`--raw ${sq(JSON.stringify(c.corpo))} content-type:application/json`] : []),
      ];
      cmds.push(partes.join(" "), ...(filtro ? [filtro] : []));
      c.traceparent = tp;
      for (const l of partes.map((x, k) => (k < partes.length - 1 ? `${x} \\` : x))) await digita(l);
      await esperaPrompt();
      if (filtro) {
        await digita(filtro);
        await esperaPrompt();
      }
      if (i + 1 === grupos[g].fim) {
        // -J junta o que o terminal quebrou: a quebra do print é nossa, em COLUNAS_DO_PRINT
        brutos.push({ ansi: (await tmux(["capture-pane", "-p", "-e", "-J", "-S", "-", "-t", "ev"])).replace(/\s+$/, "") + "\n", cmds });
        cmds = [];
        if (++g < grupos.length) {
          await digita("clear");
          await esperaPrompt();
          await tmux(["clear-history", "-t", "ev"]);
        }
      }
    }
    janela = { de: t0, ate: agora() };
    // resposta de cada chamada, lida dos arquivos do wrapper (sequência 1..n)
    statuses = chamadas.map((_, i) => {
      const lido = (ext) => { try { return fs.readFileSync(path.join(tmp, "st", `${i + 1}.${ext}`), "utf8"); } catch { return null; } };
      const rc = lido("rc");
      const r = lerResposta(lido("txt") ?? "");
      return { code: r.status, cabecalhos: r.cabecalhos, rc: rc === null ? null : Number(rc.trim()) };
    });
    await tmux(["kill-server"]).catch(() => {});
    ctx.tmuxSubiu = false;
  }
  const freeze = achar("freeze");
  if (!freeze) throw new Error(`freeze não encontrado no PATH nem em ${path.join(DADOS, "bin")}: rode "doctor"`);
  const capturas = [];
  for (const [k, { ansi, cmds }] of brutos.entries()) {
    const recorte = recortarParaPrint(ansi);
    fs.writeFileSync(path.join(out, `terminal-${k + 1}.ans`), recorte.texto);
    fs.writeFileSync(path.join(out, `terminal-${k + 1}.txt`), semAnsi(ansi) + "\n");
    const svg = path.join(out, `terminal-${k + 1}.svg`);
    await run(freeze, ["-c", "full", "--language", "ansi", "-o", svg], { input: recorte.texto });
    capturas.push({ ansi, cmds, svg, linhas: { total: recorte.total, mostradas: recorte.mostradas } });
  }
  return { janela, statuses, capturas };
}

// Derruba o tmux privado (se ficou de pé), apaga o socket e a pasta temporária da execução (sessão do xh incluída).
async function encerrarTerminal(ctx) {
  if (ctx.tmuxSubiu) await tmux(["kill-server"]).catch(() => {});
  if (ctx.tmp) {
    fs.rmSync(ctx.tmp, { recursive: true, force: true });
    apagarSocket();
  }
}

async function svgParaPng(context, svg, png) {
  const page = await context.newPage();
  try {
    const b64 = fs.readFileSync(svg).toString("base64");
    await page.setContent(
      `<html><body style="margin:0;background:transparent"><img id="i" src="data:image/svg+xml;base64,${b64}"></body></html>`,
    );
    await page.waitForFunction(() => { const i = document.getElementById("i"); return i.complete && i.naturalWidth > 0; });
    await page.locator("#i").screenshot({ path: png, omitBackground: true });
  } finally {
    await page.close();
  }
}

// ---------- túnel SSH (só se o alvo tem "tunel") e perfil do navegador ----------
const ESPERA = (ms) => new Promise((r) => setTimeout(r, ms));
const portaAceita = (porta) =>
  new Promise((resolve) => {
    const s = net.connect({ host: "127.0.0.1", port: porta }, () => { s.destroy(); resolve(true); });
    s.on("error", () => resolve(false));
  });

// Descobre o IP do container (docker inspect, leitura) e abre ssh -N -L como filho; o chamador mata no fim.
async function abrirTunel(t) {
  const t0 = agora();
  const sem = ["-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "BatchMode=yes"];
  const remoto = `docker inspect -f '{{(index .NetworkSettings.Networks "${t.rede}").IPAddress}}' ${t.container}`;
  const ip = (await run("ssh", [...sem, t.host, remoto], { timeout: 30000 })).trim();
  if (!/^\d+\.\d+\.\d+\.\d+$/.test(ip)) throw new Error(`IP do container inválido: ${JSON.stringify(ip)}`);
  if (await portaAceita(t.portaLocal)) throw new Error(`porta local ${t.portaLocal} já está em uso`);
  const args = [...sem, "-o", "ExitOnForwardFailure=yes", "-N", "-L", `127.0.0.1:${t.portaLocal}:${ip}:${t.portaContainer}`, t.host];
  log(`$ ssh ${args.join(" ")}`);
  const filho = spawn("ssh", args, { stdio: ["ignore", "ignore", "pipe"] });
  let saiu = null, err = "";
  filho.stderr.on("data", (d) => (err += d));
  filho.on("exit", (c) => (saiu = c ?? "sinal"));
  const tunel = {
    ip,
    fechar: async () => {
      if (saiu === null) {
        filho.kill("SIGTERM");
        await new Promise((r) => { if (saiu !== null) r(); else filho.once("exit", r); });
      }
    },
  };
  const limite = agora() + 20000;
  try {
    for (;;) {
      if (saiu !== null) throw new Error(`ssh saiu (${saiu}): ${err.trim().split("\n")[0]}`);
      if (await portaAceita(t.portaLocal)) break;
      if (agora() > limite) throw new Error("porta do túnel não abriu em 20 s");
      await ESPERA(50);
    }
  } catch (e) {
    await tunel.fechar();
    throw e;
  }
  tunel.ms = agora() - t0;
  log(`túnel pronto em ${tunel.ms} ms (container ${ip})`);
  return tunel;
}

function pastaPerfil(alvo) {
  const d = expandir(alvo.perfil ?? path.join(ESTADO, `perfil-${alvo.nome}`));
  fs.mkdirSync(d, { recursive: true, mode: 0o700 });
  fs.chmodSync(d, 0o700);
  return d;
}

// ---------- evidências ----------
const SHOT = { animations: "disabled", caret: "hide", scale: "css" };
const tamanhoOk = (p, min = MIN_PNG) => fs.existsSync(p) && fs.statSync(p).size >= min;
const SEM_SESSAO = "sem sessão: rode login";
// Texto do painel sem as sequências ANSI (cores, cursor): o que o print mostra, em texto.
const semAnsi = (t) => t.replace(/\x1b\[[0-9;?]*[ -\/]*[@-~]/g, "").replace(/\s+$/, "");

function urlOk(page, hostEsperado) {
  const u = new URL(page.url());
  return !u.pathname.includes("/login") && u.host === hostEsperado && !u.host.endsWith("cloudflareaccess.com");
}

async function comMedida(ev, fn) {
  const t = agora();
  try {
    await fn();
  } catch (e) {
    ev.ok = false;
    ev.motivo = ev.motivo ?? String(e.message ?? e).split("\n")[0];
    log(`erro em ${ev.id}: ${e.stack ?? e}`);
  }
  ev.ms = agora() - t;
  ev.capturado_em = iso(agora());
  return ev;
}

// Integridade: o sha256 do print principal da evidência, para quem a lê depois conferir que a imagem é a que o script gravou.
function lacrar(ev) {
  if (ev.path && fs.existsSync(ev.path)) ev.sha256 = createHash("sha256").update(fs.readFileSync(ev.path)).digest("hex");
  return ev;
}

// Quem rodou a captura: o `user.name` do git da pasta de onde o script roda; sem ele (fora de repo, sem git, sem o nome), o $USER.
async function executorDe() {
  try {
    const nome = (await run("git", ["config", "user.name"], { timeout: 5000, semLog: true })).trim();
    if (nome) return nome;
  } catch { /* sem git, ou git sem user.name */ }
  return process.env.USER || os.userInfo().username;
}

// login do front (opcional): uma chamada pelo request do contexto, que divide o pote de cookies com as páginas
async function loginFront(context, alvo) {
  const l = alvo.frontend.login;
  if (!l) return { ok: true };
  const t = agora();
  try {
    const r = await context.request.fetch(new URL(l.caminho, alvo.frontend.url).href, { method: l.metodo ?? "POST" });
    const status = r.status();
    log(`login do front: ${l.metodo ?? "POST"} ${l.caminho} -> HTTP ${status} em ${agora() - t} ms`);
    return { ok: status === (l.esperado ?? 200), status };
  } catch (e) {
    log(`login do front: erro ${e.stack ?? e}`);
    return { ok: false, erro: String(e.message).split("\n")[0] };
  }
}

// O print da página mais, embaixo, a faixa de carimbo (URL final, hora, rótulo). Devolve a hora e a URL final.
async function printComFaixa(context, page, png, largura, rotulo) {
  const hora = horaUtc();
  const base = await page.screenshot(SHOT); // a página, sem faixa nenhuma
  const finalUrl = page.url();
  // segunda página: a imagem e, embaixo, a faixa (a imagem final fica mais alta que a viewport)
  const comp = await context.newPage();
  try {
    await comp.setViewportSize({ width: largura, height: 900 });
    const texto = [finalUrl, hora, rotulo].filter(Boolean).join("  |  ");
    const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;");
    await comp.setContent(
      `<html><body style="margin:0;background:#111;width:${largura}px"><img id="i" style="display:block;width:${largura}px" src="data:image/png;base64,${base.toString("base64")}">` +
        `<div style="box-sizing:border-box;width:${largura}px;padding:8px 14px;background:#111;color:#fff;font:14px/1.3 monospace;word-break:break-all;border-top:2px solid #e0b020">${esc(texto)}</div></body></html>`,
    );
    await comp.waitForFunction(() => { const i = document.getElementById("i"); return i.complete && i.naturalWidth > 0; });
    await comp.screenshot({ path: png, fullPage: true, ...SHOT });
  } finally {
    await comp.close();
  }
  return { hora, finalUrl };
}

// ---------- passos de uma tela ----------
class PassoErro extends Error {}
const primeiraLinha = (e) => String(e?.message ?? e).split("\n")[0];

// Espera (até 5 s) que algum dos grupos tenha um elemento visível; usa o primeiro grupo que tem. Mais de um elemento sem `n` falha.
async function localizar(grupos, n) {
  const qualquer = grupos.reduce((a, b) => a.or(b));
  await qualquer.first().waitFor({ state: "visible", timeout: TETO_PASSO }).catch(() => { throw new PassoErro("nenhum elemento com esse nome"); });
  for (const g of grupos) {
    const c = await g.count();
    if (!c) continue;
    if (n !== undefined) {
      if (n > c) throw new PassoErro(`n é ${n}, mas há só ${c} ${c === 1 ? "elemento" : "elementos"}`);
      return g.nth(n - 1);
    }
    if (c > 1) throw new PassoErro(`${c} elementos; use "papel" ou "n"`);
    return g;
  }
  throw new PassoErro("nenhum elemento com esse nome");
}

async function executarPasso(page, context, alvo, passo) {
  const ve = (l) => l.filter({ visible: true });
  if (passo.clicar !== undefined) {
    const nome = passo.clicar;
    const papeis = passo.papel !== undefined ? [passo.papel] : CLICAVEIS;
    const porPapel = papeis.map((r) => page.getByRole(r, { name: nome, exact: true })).reduce((a, b) => a.or(b));
    const grupos = passo.papel !== undefined ? [porPapel] : [porPapel, ve(page.getByText(nome, { exact: true }))];
    const el = await localizar(grupos, passo.n);
    await el.click({ timeout: TETO_PASSO });
  } else if (passo.preencher !== undefined) {
    const el = await localizar([ve(page.getByLabel(passo.preencher, { exact: true })), ve(page.getByPlaceholder(passo.preencher, { exact: true }))]);
    await el.fill(passo.valor, { timeout: TETO_PASSO });
  } else if (passo.selecionar !== undefined) {
    const el = await localizar([ve(page.getByLabel(passo.selecionar, { exact: true }))]);
    await el.selectOption({ label: passo.valor }, { timeout: TETO_PASSO });
  } else if (passo.tecla !== undefined) {
    await Promise.race([
      page.keyboard.press(passo.tecla),
      new Promise((_, rej) => setTimeout(() => rej(new PassoErro("a tecla não terminou em 5 s")), TETO_PASSO)),
    ]);
  } else if (passo.apagarCookies !== undefined) {
    // só os cookies que valem para a origem do front; os de outras origens do perfil ficam
    for (const c of await context.cookies(alvo.frontend.url)) await context.clearCookies({ name: c.name, domain: c.domain, path: c.path });
  } else {
    await page.getByText(passo.esperar).filter({ visible: true }).first().waitFor({ state: "visible", timeout: TETO_PASSO })
      .catch(() => { throw new PassoErro("o texto não ficou visível em 5 s"); });
  }
}

// O que está visível e interativo na página (papel e nome acessível), para corrigir o roteiro sem abrir imagem.
const PAPEIS_INTERATIVOS = [...CLICAVEIS, "textbox", "combobox", "searchbox", "spinbutton", "slider", "menuitemcheckbox", "menuitemradio"];
async function visiveis(page) {
  try {
    const arvore = await page.locator("body").ariaSnapshot({ timeout: 3000 });
    const itens = [];
    for (const linha of arvore.split("\n")) {
      const m = /^\s*- '?(\w+)(?: "((?:[^"\\]|\\.)*)")?/.exec(linha);
      if (!m || !PAPEIS_INTERATIVOS.includes(m[1])) continue;
      const nome = (m[2] ?? "").replace(/\\(.)/g, "$1");
      itens.push(nome ? `${m[1]} ${aspas(nome)}` : m[1]);
      if (itens.length === 40) break;
    }
    return itens;
  } catch (e) {
    log(`visiveis: ${e.stack ?? e}`);
    return [];
  }
}

// Roda os passos em ordem; o primeiro que falha para a fila. `passos` do resultado é o que rodou, com `ok` por passo.
async function executarPassos(page, context, alvo, passos) {
  const rodados = [];
  for (const [i, passo] of passos.entries()) {
    const rotulo = textoDoPasso(passo);
    const registro = { ...passo, texto: rotulo, ok: true }; // sem índice: `n` é do passo (o enésimo candidato)
    rodados.push(registro);
    try {
      await executarPasso(page, context, alvo, passo);
    } catch (e) {
      registro.ok = false;
      const motivo = `passo ${i + 1} (${rotulo}): ${e instanceof PassoErro ? e.message : primeiraLinha(e)}`;
      log(`${motivo}: ${e.stack ?? e}`);
      return { ok: false, passos: rodados, motivo, visiveis: await visiveis(page) };
    }
  }
  return { ok: true, passos: rodados };
}

const comTransferencia = (m) => !["GET", "HEAD", "OPTIONS"].includes(m);

async function frontend(context, alvo, out, rotulo, item, indice, loginP) {
  const { rota, bloquear, urlEsperada, passos } = item;
  const png = path.join(out, `frontend-${indice}.png`);
  const alvoUrl = new URL(rota, alvo.frontend.url).href;
  const ev = {
    id: `frontend-${indice}`, kind: "frontend", ...comLegenda(item), rota, path: png, url: alvoUrl, ok: false,
    ...(bloquear ? { bloquear } : {}), ...(urlEsperada ? { url_esperada: urlEsperada } : {}),
  };
  const avancada = Boolean(passos || bloquear || urlEsperada); // tela sem nada disto fica como sempre foi
  return comMedida(ev, async () => {
    const lg = await loginP;
    if (!lg.ok) { ev.motivo = `login do front: ${lg.erro ?? `HTTP ${lg.status}`}`; return; }
    const page = await context.newPage();
    try {
      const vp = alvo.frontend.viewport;
      if (vp) await page.setViewportSize(vp);
      const largura = vp?.width ?? 1440;
      const escritas = [];
      const guardaEscrita = Boolean(passos) && alvo.frontend.permiteEscrita !== true;
      if (bloquear || guardaEscrita) {
        // valem desde antes de abrir a rota e só enquanto esta página existe (o login é do contexto, não passa por aqui)
        await page.route("**/*", async (route) => {
          const req = route.request();
          const u = new URL(req.url());
          const alvoDoBloqueio = bloquear && caminhoBloqueado(u.pathname + u.search, bloquear);
          const escrita = guardaEscrita && comTransferencia(req.method());
          if (escrita) escritas.push(`${req.method()} ${u.pathname}`);
          try {
            if (alvoDoBloqueio || escrita) await route.abort("blockedbyclient");
            else await route.continue();
          } catch { /* a página fechou no meio */ }
        });
      }
      const resp = await page.goto(alvoUrl, { waitUntil: "load" });
      await page.waitForLoadState("networkidle", { timeout: 10000 }).catch(() => log(`${ev.id}: networkidle não chegou em 10 s`));
      await page.evaluate(() => document.fonts.ready);
      const status = resp?.status() ?? 0;
      const motivos = [];
      const checks = {};
      const textoEscritas = () => [...new Set(escritas)].map((e) => `a página tentou ${e}: passos não escrevem neste alvo`).join("; ");
      if (passos) {
        const r = await executarPassos(page, context, alvo, passos);
        ev.passos = r.passos;
        checks.passos_ok = r.ok;
        if (!r.ok) { ev.visiveis = r.visiveis; motivos.push(r.motivo); }
        else {
          await page.waitForLoadState("networkidle", { timeout: 3000 }).catch(() => {});
          await page.evaluate(() => document.fonts.ready);
        }
      }
      if (guardaEscrita) checks.escrita_ok = escritas.length === 0;
      if (escritas.length) motivos.unshift(textoEscritas());
      const caminhoFinal = new URL(page.url()).pathname;
      // Em alvo com rotasPermitidas a guarda vale para toda tela: um redirecionamento também pode parar fora da lista.
      if (avancada || alvo.frontend.rotasPermitidas) {
        const g = guardaDeRota(caminhoFinal, alvo.frontend);
        checks.rota_ok = g.ok;
        if (!g.ok) motivos.push(g.motivo);
      }
      if (motivos.length) { // reprovada antes do print: sem imagem
        ev.url_final = page.url();
        ev.checks = checks;
        ev.motivo = motivos.join("; ");
        return;
      }
      const { hora, finalUrl } = await printComFaixa(context, page, png, largura, rotulo);
      const fu = new URL(finalUrl);
      const entrar = alvo.frontend.entrar; // se o alvo diz qual é a tela de entrar, cair nela = sem login
      const ehEntrar = (c) => entrar && semBarraFinal(c) === semBarraFinal(entrar);
      ev.hora_utc = hora;
      ev.url_final = finalUrl;
      ev.checks = {
        http_ok: status > 0 && status < 400,
        // sem urlEsperada, a tela tem de terminar na rota pedida: um redirecionamento para outra rota não é prova desta
        url_ok: fu.host === new URL(alvoUrl).host && semBarraFinal(fu.pathname) === semBarraFinal(urlEsperada ?? new URL(alvoUrl).pathname),
        ...(entrar && !(urlEsperada && ehEntrar(urlEsperada)) ? { logado_ok: !ehEntrar(fu.pathname) } : {}),
        ...checks,
        arquivo_ok: tamanhoOk(png),
      };
      if (guardaEscrita) ev.checks.escrita_ok = escritas.length === 0; // uma requisição tardia durante o print também conta
      ev.ok = Object.values(ev.checks).every(Boolean);
      if (!ev.ok) {
        const falhou = [];
        if (escritas.length) falhou.push(textoEscritas());
        if (!ev.checks.url_ok && urlEsperada) falhou.push(`caminho final ${fu.pathname}, esperado ${urlEsperada} (urlEsperada)`);
        ev.motivo = falhou.length ? `${falhou.join("; ")}; checagens: ${JSON.stringify(ev.checks)} (status ${status})` : `checagens: ${JSON.stringify(ev.checks)} (status ${status})`;
      }
    } finally {
      await page.close();
    }
  });
}

// ---------- tela delegada a um comando (frontend.comando) ----------
// Os argumentos do comando com os marcadores trocados, mais os `args` do item. Sem shell: cada elemento é um argumento.
function montarComando(comando, { url, rota, seletor, saida }, args = []) {
  const troca = (a) => a.replaceAll("{url}", url).replaceAll("{rota}", rota).replaceAll("{seletor}", seletor ?? "").replaceAll("{saida}", saida);
  return [...comando.map(troca), ...args];
}

// A última linha não vazia do stdout é um JSON { png, largura, altura, url }. Devolve { json } ou { erro }.
function lerSaidaDoComando(stdout) {
  const linhas = String(stdout).split("\n").map((l) => l.trim()).filter(Boolean);
  if (!linhas.length) return { erro: "o comando não escreveu nada no stdout: a última linha tem de ser o JSON { png, largura, altura, url }" };
  let j;
  try { j = JSON.parse(linhas.at(-1)); } catch { return { erro: `a última linha do stdout do comando não é JSON: ${linhas.at(-1).slice(0, 120)}` }; }
  if (typeof j !== "object" || j === null || Array.isArray(j)) return { erro: "a última linha do stdout do comando deve ser um objeto JSON { png, largura, altura, url }" };
  const faltam = [];
  if (typeof j.png !== "string" || j.png === "") faltam.push("png (texto)");
  if (typeof j.url !== "string" || j.url === "") faltam.push("url (texto)");
  for (const k of ["largura", "altura"]) if (!(typeof j[k] === "number" && j[k] > 0)) faltam.push(`${k} (número positivo)`);
  return faltam.length ? { erro: `o JSON do comando não traz: ${faltam.join(", ")}` } : { json: j };
}

async function frontendPorComando(alvo, out, rotulo, item, indice) {
  const { rota, urlEsperada, seletor, args } = item;
  const saida = path.join(out, `frontend-${indice}.png`);
  const alvoUrl = new URL(rota, alvo.frontend.url).href;
  const ev = {
    id: `frontend-${indice}`, kind: "frontend", ...comLegenda(item), rota, path: saida, url: alvoUrl, ok: false, comando: true,
    ...(seletor ? { seletor } : {}), ...(args?.length ? { args } : {}), ...(urlEsperada ? { url_esperada: urlEsperada } : {}),
  };
  return comMedida(ev, async () => {
    const [programa, ...resto] = montarComando(alvo.frontend.comando, { url: alvoUrl, rota, seletor: seletor ?? "", saida }, args);
    let stdout;
    try {
      stdout = await run(programa.startsWith("~/") ? expandir(programa) : programa, resto, { timeout: 180000 });
    } catch (e) {
      ev.checks = { comando_ok: false };
      ev.motivo = `o comando da tela falhou: ${primeiraLinha(e)}`;
      return;
    }
    const lido = lerSaidaDoComando(stdout);
    if (lido.erro) { ev.checks = { comando_ok: false }; ev.motivo = lido.erro; return; }
    const { json } = lido;
    const png = expandir(json.png);
    if (!fs.existsSync(png)) { ev.checks = { comando_ok: false, arquivo_ok: false }; ev.motivo = `o comando disse que gravou ${json.png}, mas o arquivo não existe`; return; }
    if (png !== saida) fs.copyFileSync(png, saida); // a pasta de saída fica completa
    let fu;
    try { fu = new URL(json.url); } catch { ev.checks = { comando_ok: false }; ev.motivo = `a url que o comando devolveu não é uma URL: ${json.url}`; fs.rmSync(saida, { force: true }); return; }
    ev.largura = json.largura;
    ev.altura = json.altura;
    ev.url_final = fu.href;
    ev.hora_utc = horaUtc();
    const entrar = alvo.frontend.entrar;
    const ehEntrar = (c) => entrar && semBarraFinal(c) === semBarraFinal(entrar);
    const mesmaOrigemFront = mesmaOrigem(fu.href, alvo.frontend.url);
    const guarda = mesmaOrigemFront ? guardaDeRota(fu.pathname, alvo.frontend) : { ok: false, motivo: `a url que o comando devolveu (${fu.href}) sai da origem de frontend.url (${alvo.frontend.url})` };
    ev.checks = {
      comando_ok: true,
      url_ok: mesmaOrigemFront && semBarraFinal(fu.pathname) === semBarraFinal(urlEsperada ?? new URL(alvoUrl).pathname),
      ...(entrar && !(urlEsperada && ehEntrar(urlEsperada)) ? { logado_ok: !ehEntrar(fu.pathname) } : {}),
      rota_ok: guarda.ok,
      arquivo_ok: tamanhoOk(saida, seletor ? 1000 : MIN_PNG), // recorte de elemento é pequeno
    };
    ev.ok = Object.values(ev.checks).every(Boolean);
    if (!ev.ok) {
      const falhou = [];
      if (!guarda.ok) falhou.push(guarda.motivo);
      if (!ev.checks.url_ok && mesmaOrigemFront) falhou.push(`caminho final ${fu.pathname}, esperado ${urlEsperada ?? new URL(alvoUrl).pathname}`);
      ev.motivo = `${falhou.length ? `${falhou.join("; ")}; ` : ""}checagens: ${JSON.stringify(ev.checks)}`;
      if (!guarda.ok) fs.rmSync(saida, { force: true }); // guarda de rota reprovada: sem imagem, como no caminho nativo
    }
  });
}

// ---------- transcrições (respostas de /api/ds/query que a própria página faz) ----------
const TETO_LINHAS = 20;
const TETO_SERIES = 10;
const naoVazio = (p) => tamanhoOk(p, 2000); // recorte de elemento é pequeno: 5 KB só serve para tela inteira

// Escuta as respostas de /api/ds/query desde antes do goto; devolve uma função que espera os corpos.
function escutaConsultas(page) {
  const lista = [];
  page.on("response", (r) => {
    if (!r.url().includes("/api/ds/query") || r.request().method() !== "POST") return;
    const post = r.request().postData();
    lista.push(r.json().then((j) => ({ j, post }), () => null));
  });
  return async () => (await Promise.all(lista)).filter(Boolean);
}

function resumoRespostas(id, respostas) {
  for (const [i, { j }] of respostas.entries()) {
    const partes = Object.entries(j?.results ?? {}).map(([ref, r]) =>
      `${ref}: ${(r.frames ?? []).map((f) => (f.schema?.fields ?? []).map((c) => c.name).join("/")).join(" | ") || (r.error ?? "sem frames")}`);
    log(`${id}: /api/ds/query #${i + 1} -> ${partes.join("; ") || "sem results"}`);
  }
}

const sig4 = (v) => String(Number(Number(v).toPrecision(4)));
const isoZ = (ms) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");

// Loki: campos Time/Line dos frames de logs (o "Logs volume" não tem Line). Mais recente primeiro, teto de 20.
function logsDaResposta(respostas, traceId) {
  const candidatas = [];
  for (const { j } of respostas) {
    const entradas = [];
    let achou = false;
    for (const [refId, res] of Object.entries(j?.results ?? {})) {
      if (refId.startsWith("log-volume")) continue;
      for (const f of res.frames ?? []) {
        const campos = f.schema?.fields ?? [];
        const iT = campos.findIndex((c) => c.name === "Time");
        const iL = campos.findIndex((c) => c.name === "Line");
        if (iT < 0 || iL < 0) continue;
        achou = true;
        const [ts, ln] = [f.data?.values?.[iT] ?? [], f.data?.values?.[iL] ?? []];
        ln.forEach((l, k) => entradas.push({ t: Number(ts[k]), l: String(l) }));
      }
    }
    if (achou) candidatas.push(entradas);
  }
  if (!candidatas.length) return null;
  const boa = (traceId && [...candidatas].reverse().find((e) => e.some((x) => x.l.includes(traceId)))) || candidatas.at(-1);
  const linhas = boa.sort((a, b) => b.t - a.t).map((x) => `${new Date(x.t).toISOString()} ${x.l}`);
  return linhas.length > TETO_LINHAS
    ? [...linhas.slice(0, TETO_LINHAS), `(mais ${linhas.length - TETO_LINHAS} linhas não mostradas)`].join("\n")
    : linhas.join("\n");
}

// Prometheus: uma linha por série (mín, máx, último), mais a janela e o passo.
function graficoDaResposta(respostas, unidade) {
  const comFrames = respostas.filter(({ j }) => Object.values(j?.results ?? {}).some((r) => (r.frames ?? []).length));
  const escolhida = comFrames.at(-1);
  if (!escolhida) return null;
  const { j, post } = escolhida;
  const refs = Object.keys(j.results);
  const series = [];
  let passo = null;
  for (const [refId, res] of Object.entries(j.results)) {
    for (const f of res.frames ?? []) {
      passo ??= /Step:\s*(\S+)/.exec(f.schema?.meta?.executedQueryString ?? "")?.[1] ?? null;
      const campos = f.schema?.fields ?? [];
      const iT = campos.findIndex((c) => c.type === "time");
      campos.forEach((c, i) => {
        if (c.type !== "number") return;
        const rot = Object.entries(c.labels ?? {}).filter(([k]) => k !== "__name__").map(([k, v]) => `${k}="${v}"`).join(", ");
        const nome = rot || c.config?.displayNameFromDS || f.schema?.name || c.name;
        const ts = f.data?.values?.[iT] ?? [];
        const pontos = (f.data?.values?.[i] ?? []).map((v, k) => [Number(ts[k]), v]).filter(([, v]) => typeof v === "number" && Number.isFinite(v));
        series.push({ nome: refs.length > 1 ? `[${refId}] ${nome}` : nome, pontos });
      });
    }
  }
  if (!series.length) return null;
  let de = NaN, ate = NaN;
  try {
    const p = JSON.parse(post ?? "{}");
    de = Number(p.from); ate = Number(p.to);
  } catch { /* sem corpo */ }
  if (!Number.isFinite(de) || !Number.isFinite(ate)) {
    const todos = series.flatMap((s) => s.pontos.map(([t]) => t));
    if (todos.length) { de = Math.min(...todos); ate = Math.max(...todos); }
  }
  const cab = [
    Number.isFinite(de) && Number.isFinite(ate) ? `janela: ${isoZ(de)} a ${isoZ(ate)}` : "janela: desconhecida",
    `passo ${passo ?? "desconhecido"}`,
    ...(unidade ? [`unidade ${unidade}`] : []),
  ].join(", ");
  const linhas = series.slice(0, TETO_SERIES).map((s) => {
    if (!s.pontos.length) return `${s.nome}: sem pontos`;
    const vs = s.pontos.map(([, v]) => v);
    const ult = s.pontos.reduce((a, b) => (b[0] >= a[0] ? b : a));
    return `${s.nome}: ${vs.length} pontos, mín ${sig4(Math.min(...vs))}, máx ${sig4(Math.max(...vs))}, último ${sig4(ult[1])} em ${isoZ(ult[0])}`;
  });
  if (series.length > TETO_SERIES) linhas.push(`(mais ${series.length - TETO_SERIES} séries não mostradas)`);
  return { texto: [cab, ...linhas].join("\n"), series: series.length };
}

// Resolve {trace_id} e {correlation_id} na query do Loki. O id de correlação só existe depois da resposta da chamada: vem de ctx.chamadas.
// Devolve { expr, correlationId, motivo } (motivo = a query não pode ser montada).
function montarConsultaLoki(consulta, ctx) {
  const usaCorrelacao = consulta.query.includes("{correlation_id}");
  let correlationId = null;
  if (usaCorrelacao) {
    const c = ctx.chamadas?.[(consulta.chamada ?? 1) - 1];
    if (!c) return { expr: null, correlationId, motivo: `a query usa {correlation_id}, mas não há a chamada ${consulta.chamada ?? 1}` };
    if (c.status === null) return { expr: null, correlationId, motivo: `a chamada ${c.chamada} não respondeu: sem resposta não há id de correlação para a query {correlation_id}` };
    if (!c.correlacao) return { expr: null, correlationId, motivo: `a resposta de ${c.chamada} não trouxe o cabeçalho ${c.cabecalho ?? "de correlação"}: a query usa {correlation_id}` };
    correlationId = c.correlacao;
  }
  const expr = consulta.query.replaceAll("{trace_id}", ctx.traceId ?? "").replaceAll("{correlation_id}", correlationId ?? "");
  return { expr, correlationId, motivo: null };
}

// De cada chamada: status, id de correlação (o cabeçalho que o alvo nomeia, lido do arquivo da resposta) e a hora (`date`).
function resumirChamadas(alvo, plano, statuses) {
  const nome = alvo.api?.correlacao?.toLowerCase() ?? null;
  return plano.chamadas.map((c, i) => {
    const st = statuses?.[i];
    const h = st?.cabecalhos ?? {};
    return { chamada: `${c.metodo} ${c.caminho}`, status: st?.code ?? null, cabecalho: nome, correlacao: nome ? (h[nome] ?? null) : null, date: Date.parse(h.date ?? "") || null };
  });
}

// A janela do Loki de um item: em volta do `date` da chamada que ele nomeia; sem isso, a janela da captura inteira.
function janelaDoLoki(consulta, ctx) {
  const d = consulta.chamada !== undefined ? ctx.chamadas?.[consulta.chamada - 1]?.date : null;
  return d ? { de: d - MARGEM_ANTES, ate: d + MARGEM_DEPOIS } : ctx.janelaLoki;
}

const linkExploreLoki = (g, expr, janela) => {
  const panes = {
    a: {
      datasource: g.loki.datasourceUid,
      queries: [{ refId: "A", expr, datasource: { type: "loki", uid: g.loki.datasourceUid } }],
      range: { from: String(janela.de), to: String(janela.ate) },
    },
  };
  return `${g.url}/explore?schemaVersion=1&orgId=${g.orgId ?? 1}&panes=${encodeURIComponent(JSON.stringify(panes))}`;
};
const INGESTAO_MS = 15000; // quanto o log leva para chegar ao Loki depois da chamada (grafana.loki.ingestaoMs)

// Espera o editor da query (Monaco) e o "Logs volume" carregarem: sem isso o print sai com "Loading".
async function esperarCarregar(page, id) {
  for (const texto of ["Loading editor", "Loading..."]) {
    const some = await page.getByText(texto, { exact: false }).first().waitFor({ state: "hidden", timeout: 8000 }).then(() => true, () => false);
    if (!some) log(`${id}: "${texto}" ainda visível depois de 8 s`);
  }
}

// Há algum ponto não zero nas respostas de /api/ds/query de uma query de volume? Conta os pontos de todas as séries numéricas.
function pontosDeVolume(respostas) {
  let total = 0, naoZero = 0;
  for (const { j } of respostas) {
    for (const res of Object.values(j?.results ?? {})) {
      for (const f of res.frames ?? []) {
        (f.schema?.fields ?? []).forEach((c, i) => {
          if (c.type !== "number") return;
          for (const v of f.data?.values?.[i] ?? []) {
            if (typeof v !== "number" || !Number.isFinite(v)) continue;
            total++;
            if (v !== 0) naoZero++;
          }
        });
      }
    }
  }
  return { total, naoZero };
}

async function loki(context, alvo, out, ctx, consulta, n) {
  if (consulta.ausencia) return lokiAusencia(context, alvo, out, ctx, consulta, n);
  const g = alvo.grafana;
  const id = `loki-${n}`;
  const pngQuery = path.join(out, `${id}-query.png`);
  const pngLogs = path.join(out, `${id}-logs.png`);
  const usaTrace = consulta.query.includes("{trace_id}");
  const usaCorrelacao = consulta.query.includes("{correlation_id}");
  const { expr: exprMontada, correlationId, motivo: motivoQuery } = montarConsultaLoki(consulta, ctx);
  const expr = exprMontada ?? consulta.query;
  const amarras = [...(usaTrace ? [ctx.traceId] : []), ...(usaCorrelacao && correlationId ? [correlationId] : [])]; // o que tem de aparecer nas linhas
  const janela = janelaDoLoki(consulta, ctx);
  const link = linkExploreLoki(g, expr, janela);
  const ev = { id, kind: "loki", ...comLegenda(consulta), path: pngLogs, url: link, query: expr, usa_trace_id: usaTrace, ...(usaCorrelacao ? { usa_correlation_id: true, correlation_id: correlationId } : {}), periodo: { de: isoZ(janela.de), ate: isoZ(janela.ate) }, ok: false };
  if (ctx.tunelErro) return Object.assign(ev, { motivo: `túnel: ${ctx.tunelErro}`, ms: 0 });
  if (motivoQuery) return Object.assign(ev, { motivo: motivoQuery, ms: 0 });
  return comMedida(ev, async () => {
    const page = await context.newPage();
    try {
      const host = new URL(g.url).host;
      const respostas = escutaConsultas(page);
      const tetoMs = g.loki.tetoMs ?? 60000;
      const teto = agora() + tetoMs;
      const seletorLinhas = g.loki.seletorLinhas ?? "[data-testid='logRows']";
      let achou = false, vazioFinal = false, tentativas = 0;
      while (!achou && !vazioFinal && agora() < teto) {
        tentativas++;
        if (tentativas === 1) await page.goto(link, { waitUntil: "domcontentloaded" });
        else await page.reload({ waitUntil: "domcontentloaded" });
        if (!urlOk(page, host)) { ev.motivo = SEM_SESSAO; return; }
        let linha = page.locator(seletorLinhas);
        for (const a of amarras) linha = linha.filter({ hasText: a });
        // O Grafana responde de um de dois jeitos: com linhas, ou com "No logs found". Quem chega primeiro encerra a espera.
        const resultado = await Promise.any([
          linha.first().waitFor({ state: "visible", timeout: 10000 }).then(() => "linhas"),
          page.getByText("No logs found").first().waitFor({ state: "visible", timeout: 10000 }).then(() => "vazio"),
        ]).catch(() => "nada");
        achou = resultado === "linhas";
        // Vazio logo depois da chamada pode ser só o log ainda a caminho: espera a ingestão e pergunta de novo; passada a graça, a resposta vale.
        // (Só a query amarrada à chamada por um id espera: uma que não depende dela já tem a resposta definitiva.)
        const faltaIngestao = amarras.length ? (ctx.ingestaoAte ?? 0) - agora() : 0;
        if (resultado === "vazio") {
          if (faltaIngestao > 0) await ESPERA(Math.min(faltaIngestao, 3000));
          else vazioFinal = true;
        }
        log(`${id}: tentativa ${tentativas}, resultado=${resultado}`);
      }
      if (!achou) {
        const quem = amarras.length ? `${usaCorrelacao ? "id de correlação" : "trace id"} ` : "";
        ev.motivo = vazioFinal
          ? `a query não devolveu linhas: o Grafana respondeu "No logs found"${amarras.length ? ` (${quem}${amarras.join(", ")})` : ""}`
          : amarras.length ? `${quem}não apareceu em linha de log em ${tetoMs} ms` : `nenhuma linha de log em ${tetoMs} ms`;
        ev.checks = { url_ok: true, texto_ok: false, arquivo_ok: false };
        return;
      }
      await esperarCarregar(page, id);
      const linhaQuery = page.locator(g.loki.seletorQuery ?? "[data-testid='query-editor-row']").first();
      const blocoLogs = page.locator(g.loki.seletorLogs ?? "[data-testid='logRows']").first();
      await linhaQuery.screenshot({ path: pngQuery, ...SHOT });
      await blocoLogs.screenshot({ path: pngLogs, ...SHOT });
      const resp = await respostas();
      resumoRespostas(ev.id, resp);
      let textoLogs = logsDaResposta(resp, amarras[0] ?? null);
      if (textoLogs) log(`${id}: logs transcritos da resposta de /api/ds/query`);
      else {
        log(`${id}: resposta de logs de /api/ds/query não identificada; logs transcritos do innerText do logRows`);
        textoLogs = (await blocoLogs.innerText()).split("\n").map((l) => l.trim()).filter(Boolean).slice(0, TETO_LINHAS).join("\n");
      }
      ev.partes = [
        { tipo: "query", path: pngQuery, texto: expr },
        { tipo: "logs", path: pngLogs, texto: textoLogs },
      ];
      ev.linhas_achadas = contarLinhasDeLog(textoLogs);
      ev.checks = {
        url_ok: urlOk(page, host),
        texto_ok: true,
        arquivo_ok: ev.partes.every((p) => naoVazio(p.path)),
        query_ok: ev.partes[0].texto.trim() !== "",
        logs_ok: amarras.length ? amarras.every((a) => textoLogs.includes(a)) : textoLogs.trim() !== "",
      };
      ev.ok = Object.values(ev.checks).every(Boolean);
      if (!ev.ok) ev.motivo = `checagens: ${JSON.stringify(ev.checks)}`;
    } finally {
      await page.close();
    }
  });
}

// As linhas que a transcrição dos logs traz, mais as que o teto de linhas deixou de fora ("(mais N linhas não mostradas)").
function contarLinhasDeLog(texto) {
  const linhas = String(texto).split("\n").filter((l) => l.trim() !== "");
  const extra = /^\(mais (\d+) linhas não mostradas\)$/.exec(linhas.at(-1) ?? "");
  return extra ? linhas.length - 1 + Number(extra[1]) : linhas.length;
}

// Prova de ausência: a query não devolve linha ("No logs found") e o volume do serviço, na mesma janela, tem pelo menos um ponto não zero
// (uma série vazia sozinha não prova que o serviço estava ativo). Os dois prints entram no item.
async function lokiAusencia(context, alvo, out, ctx, consulta, n) {
  const g = alvo.grafana;
  const id = `loki-${n}`;
  const pngQuery = path.join(out, `${id}-query.png`);
  const pngLogs = path.join(out, `${id}-logs.png`);
  const pngVolume = path.join(out, `${id}-volume.png`);
  const { expr: exprMontada, correlationId, motivo: motivoQuery } = montarConsultaLoki(consulta, ctx);
  const expr = exprMontada ?? consulta.query;
  const janela = janelaDoLoki(consulta, ctx);
  const link = linkExploreLoki(g, expr, janela);
  const linkVolume = linkExploreLoki(g, consulta.volume, janela);
  const ev = {
    id, kind: "loki", ausencia: true, ...comLegenda(consulta), path: pngLogs, url: link, url_volume: linkVolume, query: expr, volume: consulta.volume,
    usa_trace_id: consulta.query.includes("{trace_id}"), ...(correlationId ? { usa_correlation_id: true, correlation_id: correlationId } : {}),
    periodo: { de: isoZ(janela.de), ate: isoZ(janela.ate) }, ok: false,
  };
  if (ctx.tunelErro) return Object.assign(ev, { motivo: `túnel: ${ctx.tunelErro}`, ms: 0 });
  if (motivoQuery) return Object.assign(ev, { motivo: motivoQuery, ms: 0 });
  return comMedida(ev, async () => {
    const host = new URL(g.url).host;
    // Ausência só vale depois de o log ter tido tempo de chegar: espera a graça de ingestão contada da última chamada.
    const espera = (ctx.ingestaoAte ?? 0) - agora();
    if (espera > 0) { log(`${id}: esperando ${espera} ms de ingestão antes de afirmar a ausência`); await ESPERA(espera); }
    const page = await context.newPage();
    const paginaVolume = await context.newPage();
    try {
      const respostas = escutaConsultas(page);
      const respostasVolume = escutaConsultas(paginaVolume);
      await Promise.all([page.goto(link, { waitUntil: "domcontentloaded" }), paginaVolume.goto(linkVolume, { waitUntil: "domcontentloaded" })]);
      if (!urlOk(page, host) || !urlOk(paginaVolume, host)) { ev.motivo = SEM_SESSAO; return; }
      const resultado = await Promise.any([
        page.locator(g.loki.seletorLinhas ?? "[data-testid='logRows']").first().waitFor({ state: "visible", timeout: 15000 }).then(() => "linhas"),
        page.getByText("No logs found").first().waitFor({ state: "visible", timeout: 15000 }).then(() => "vazio"),
      ]).catch(() => "nada");
      log(`${id}: resultado da query=${resultado}`);
      if (resultado !== "vazio") {
        ev.motivo = resultado === "linhas" ? "a query devolveu linhas: não é ausência" : `o Grafana não respondeu "No logs found" em 15 s`;
        ev.checks = { url_ok: true, vazio_ok: false, volume_ok: false, arquivo_ok: false };
        return;
      }
      const painelVolume = paginaVolume.locator(g.loki.seletorVolume ?? "[data-testid='data-testid Panel header Graph']").first();
      // O volume sem nenhum dado o Grafana mostra como "No data", sem o painel do gráfico: quem chega primeiro encerra a espera.
      const respostaVolume = await Promise.any([
        painelVolume.waitFor({ state: "visible", timeout: 20000 }).then(() => "grafico"),
        paginaVolume.getByText("No data", { exact: true }).first().waitFor({ state: "visible", timeout: 20000 }).then(() => "sem dados"),
      ]).catch(() => "nada");
      log(`${id}: volume=${respostaVolume}`);
      const volumeVisivel = respostaVolume === "grafico";
      if (volumeVisivel) await painelVolume.locator("canvas").first().waitFor({ state: "visible", timeout: 15000 }).catch(() => log(`${id}: gráfico do volume sem canvas`));
      await Promise.all([esperarCarregar(page, id), esperarCarregar(paginaVolume, `${id}-volume`)]);
      const resp = await respostas();
      const respVolume = await respostasVolume();
      resumoRespostas(id, resp);
      resumoRespostas(`${id}-volume`, respVolume);
      const linhasAchadas = (logsDaResposta(resp, null) ?? "").split("\n").filter(Boolean).length;
      const pontos = pontosDeVolume(respVolume);
      await page.locator(g.loki.seletorQuery ?? "[data-testid='query-editor-row']").first().screenshot({ path: pngQuery, ...SHOT });
      await page.locator(g.loki.seletorSemLogs ?? "[data-testid='data-testid Panel header Logs']").first().screenshot({ path: pngLogs, ...SHOT });
      if (volumeVisivel) await painelVolume.screenshot({ path: pngVolume, ...SHOT });
      const graf = graficoDaResposta(respVolume, null);
      ev.volume_pontos = pontos;
      ev.linhas_achadas = linhasAchadas;
      ev.partes = [
        { tipo: "query", path: pngQuery, texto: expr },
        { tipo: "logs", path: pngLogs, texto: "No logs found" },
        { tipo: "volume", path: pngVolume, texto: `query de volume: ${consulta.volume}\n${graf?.texto ?? "sem série"}\npontos não zero: ${pontos.naoZero} de ${pontos.total}` },
      ];
      ev.checks = {
        url_ok: urlOk(page, host) && urlOk(paginaVolume, host),
        arquivo_ok: ev.partes.every((p) => naoVazio(p.path)),
        vazio_ok: linhasAchadas === 0,
        volume_ok: pontos.naoZero >= 1,
      };
      ev.ok = Object.values(ev.checks).every(Boolean);
      if (!ev.ok) {
        ev.motivo = !ev.checks.vazio_ok ? `a query devolveu ${linhasAchadas} linha(s): não é ausência`
          : !ev.checks.volume_ok ? `o volume do serviço na janela não tem nenhum ponto não zero (${pontos.total} pontos): a ausência não prova nada`
          : `checagens: ${JSON.stringify(ev.checks)}`;
      }
    } finally {
      await page.close();
      await paginaVolume.close();
    }
  });
}

const dashboards = new Map();
// Do JSON do dashboard (pela API do Grafana, na sessão do navegador): as queries do painel (refId, expressão, legendFormat, datasource),
// o título e a unidade. Não abre a tela de edição: só lê o JSON.
function painelDoDashboard(context, g, uid, painelId) {
  if (!dashboards.has(uid)) {
    dashboards.set(uid, context.request
      .get(`${g.url}/api/dashboards/uid/${encodeURIComponent(uid)}`)
      .then(async (r) => (r.ok() ? r.json() : { erro: `HTTP ${r.status()}` }), (e) => ({ erro: primeiraLinha(e) })));
  }
  return dashboards.get(uid).then((j) => {
    if (j?.erro) return { erro: `a API do Grafana respondeu ${j.erro} em /api/dashboards/uid/${uid}` };
    const todos = (j.dashboard?.panels ?? []).flatMap((p) => [p, ...(p.panels ?? [])]);
    const p = todos.find((x) => x.id === painelId);
    if (!p) return { erro: `não achei o painel ${painelId} no dashboard ${uid}` };
    return { ...consultasDoPainel(p), titulo: p.title ?? null, unidade: p.fieldConfig?.defaults?.unit ?? null };
  });
}

// Variável do dashboard (`$instance`, `${env}`) que o Explore não conhece; as embutidas (`$__rate_interval`, `$__interval`...) ele entende.
const VARIAVEL_DO_DASHBOARD = /\$(?:\{(?!__)\w+[^}]*\}|(?!__)\w+)/;

// As queries (Prometheus) de um painel do JSON do dashboard. `datasourceUid` é o do painel ou o do alvo da query.
function consultasDoPainel(p) {
  const uidDe = (ds) => (typeof ds === "string" ? ds : ds?.uid) ?? null;
  const consultas = (p.targets ?? [])
    .filter((t) => t.expr ?? t.query)
    .map((t, i) => ({
      refId: t.refId ?? String.fromCharCode(65 + i),
      expr: t.expr ?? t.query,
      legendFormat: t.legendFormat ?? null,
      datasourceUid: uidDe(t.datasource) ?? uidDe(p.datasource),
    }));
  return { consultas };
}

// A consulta que o Explore recebe: onde ela vai e quais as queries. Devolve { datasourceUid, consultas, motivo }.
function consultasDoExplore(item, info, pr) {
  let consultas, uid;
  if (item.promql !== undefined) {
    consultas = [{ refId: "A", expr: item.promql, legendFormat: item.legendFormat ?? null }];
    uid = item.datasourceUid ?? pr.datasourceUid;
  } else {
    if (info?.erro) return { motivo: info.erro };
    consultas = info.consultas;
    if (!consultas.length) return { motivo: `o painel ${item.id} do dashboard ${item.dashboardUid} não tem query` };
    uid = item.datasourceUid ?? consultas.map((c) => c.datasourceUid).find((u) => u && !u.startsWith("$")) ?? pr.datasourceUid;
  }
  if (!uid) return { motivo: "sem o uid do datasource do Prometheus: ponha grafana.prometheus.datasourceUid no alvo" };
  const comVariavel = consultas.find((c) => VARIAVEL_DO_DASHBOARD.test(c.expr));
  if (comVariavel) return { motivo: `a query ${comVariavel.refId} usa uma variável do dashboard (${VARIAVEL_DO_DASHBOARD.exec(comVariavel.expr)[0]}), que o Explore não conhece: use "promql" com o valor` };
  return { datasourceUid: uid, consultas, motivo: null };
}

const linkExplorePrometheus = (g, uid, consultas, de, ate) => {
  const panes = {
    a: {
      datasource: uid,
      queries: consultas.map((c) => ({
        refId: c.refId, expr: c.expr, range: true, instant: false, editorMode: "code",
        ...(c.legendFormat ? { legendFormat: c.legendFormat } : {}), datasource: { type: "prometheus", uid },
      })),
      range: { from: String(de), to: String(ate) },
    },
  };
  return `${g.url}/explore?schemaVersion=1&orgId=${g.orgId ?? 1}&panes=${encodeURIComponent(JSON.stringify(panes))}`;
};

// Gráfico do Prometheus pelo Explore, com período absoluto. A query vem do roteiro (`promql`) ou do JSON do painel (`id`).
async function prometheus(context, alvo, out, ctx, painel, id) {
  const g = alvo.grafana;
  const pr = g.prometheus;
  const pngGrafico = path.join(out, `${id}-grafico.png`);
  const ate = ctx.janelaProm.ate;
  const de = ate - (pr.janelaMin ?? 30) * 60000;
  const doDashboard = painel.promql === undefined;
  const ev = {
    id, kind: "prometheus", ...comLegenda(painel), ...(doDashboard ? { painel: painel.id, dashboardUid: painel.dashboardUid } : {}),
    titulo: painel.titulo ?? null, path: pngGrafico, url: null, query: null, periodo: { de: isoZ(de), ate: isoZ(ate) }, ok: false,
  };
  if (ctx.tunelErro) return Object.assign(ev, { motivo: `túnel: ${ctx.tunelErro}`, ms: 0 });
  return comMedida(ev, async () => {
    const info = doDashboard ? await painelDoDashboard(context, g, painel.dashboardUid, painel.id) : null;
    if (info && !info.erro) ev.titulo = painel.titulo ?? info.titulo;
    const exp = consultasDoExplore(painel, info, pr);
    if (exp.motivo) { ev.motivo = exp.motivo; return; }
    const { datasourceUid, consultas } = exp;
    ev.url = linkExplorePrometheus(g, datasourceUid, consultas, de, ate);
    if (doDashboard) ev.url_painel = `${g.url}/d/${encodeURIComponent(painel.dashboardUid)}/_?orgId=${g.orgId ?? 1}&viewPanel=${painel.id}&from=${de}&to=${ate}`;
    ev.query = consultas.map((c) => c.expr).join("\n");
    const page = await context.newPage();
    try {
      const host = new URL(g.url).host;
      const respostas = escutaConsultas(page);
      await page.goto(ev.url, { waitUntil: "domcontentloaded" });
      if (!urlOk(page, host)) { ev.motivo = SEM_SESSAO; return; }
      const grafico = page.locator(pr.seletorGrafico ?? "[data-testid='data-testid Panel header Graph']").first();
      // Uma segunda chance: o Explore às vezes não monta o painel na primeira carga.
      const espera = () => grafico.waitFor({ state: "visible", timeout: 15000 });
      await espera().catch(async () => {
        log(`${ev.id}: gráfico não apareceu em 15 s, recarregando`);
        await page.reload({ waitUntil: "domcontentloaded" });
        await espera();
      });
      await grafico.locator("canvas").first().waitFor({ state: "visible", timeout: 20000 }).catch(() => log(`${ev.id}: gráfico sem canvas`));
      await page.locator(pr.seletorCarregando ?? SELETOR_CARREGANDO).first().waitFor({ state: "hidden", timeout: 30000 });
      const linhas = page.locator(pr.seletorQuery ?? "[data-testid='query-editor-row']");
      await linhas.first().waitFor({ state: "visible", timeout: 15000 });
      // O campo da query é Monaco e carrega depois.
      const some = await page.getByText("Loading editor", { exact: false }).first().waitFor({ state: "hidden", timeout: 8000 }).then(() => true, () => false);
      if (!some) log(`${ev.id}: "Loading editor" ainda visível depois de 8 s`);
      await grafico.screenshot({ path: pngGrafico, ...SHOT });
      const n = await linhas.count();
      const partes = [];
      for (let i = 0; i < n; i++) {
        const c = consultas[i];
        const refId = c?.refId ?? String.fromCharCode(65 + i);
        const png = path.join(out, n === 1 ? `${id}-query.png` : `${id}-query-${refId}.png`);
        await linhas.nth(i).screenshot({ path: png, ...SHOT });
        const texto = c ? `${c.refId} (datasource ${datasourceUid}): ${c.expr}${c.legendFormat ? `\nlegenda: ${c.legendFormat}` : ""}` : (await linhas.nth(i).innerText()).trim();
        partes.push({ tipo: "query", path: png, texto });
      }
      const resp = await respostas();
      resumoRespostas(ev.id, resp);
      const graf = graficoDaResposta(resp, info?.unidade);
      partes.push({ tipo: "grafico", path: pngGrafico, texto: graf?.texto ?? "" });
      ev.partes = partes;
      ev.series = graf?.series ?? 0;
      ev.checks = {
        url_ok: urlOk(page, host),
        arquivo_ok: partes.every((p) => naoVazio(p.path)),
        query_ok: partes.filter((p) => p.tipo === "query").every((p) => p.texto.trim() !== ""),
        grafico_ok: (graf?.series ?? 0) >= 1,
      };
      ev.ok = Object.values(ev.checks).every(Boolean);
      if (!ev.ok) ev.motivo = `checagens: ${JSON.stringify(ev.checks)}`;
    } finally {
      await page.close();
    }
  });
}

// ---------- capturar ----------
function carimbo() {
  return new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
}

function preparar(opts) {
  const { alvo } = lerAlvo(opts.alvo);
  const roteiro = opts.roteiro ? lerRoteiro(opts.roteiro) : null;
  return { alvo, roteiro, plano: planejar(alvo, opts, roteiro) };
}

async function capturar(opts) {
  const T0 = agora();
  const { alvo, roteiro, plano } = preparar(opts); // erro de uso sai aqui, antes de navegador, rede e pasta de saída
  const { chromium } = carregarPlaywright();
  const out = path.resolve(opts.out ?? path.join(ESTADO, "out", carimbo()));
  fs.mkdirSync(out, { recursive: true });
  LOG = path.join(out, "log.txt");
  fs.writeFileSync(LOG, "");
  log(`capturar alvo=${alvo.nome} versao=${VERSAO} out=${out}`);

  const temTerminal = plano.chamadas.length > 0 || Boolean(opts.painel);
  const precisaGrafana = plano.loki.length > 0 || plano.paineis.length > 0;
  const traceId = plano.chamadas.length ? hex(16) : null;
  const ctx = { out, traceId, tmuxSubiu: false };
  const timings = {};
  const evidencias = [];
  let etapa = "navegador";
  let context = null;
  let janela = null;
  let term = null;
  let pTunel = Promise.resolve();
  try {
    // navegador sobe enquanto o terminal roda; um processo, um contexto
    const tNav = agora();
    // túnel (se o alvo tem e a captura usa Grafana) abre em paralelo ao navegador e ao terminal
    pTunel = precisaGrafana && alvo.grafana.tunel
      ? abrirTunel(alvo.grafana.tunel).then((t) => { ctx.tunel = t; timings.tunel = t.ms; }, (e) => { ctx.tunelErro = String(e.message).split("\n")[0]; log(`ERRO no túnel: ${e.stack ?? e}`); })
      : Promise.resolve();
    // um processo de navegador, um contexto (perfil persistente: a sessão do Grafana vive nele)
    context = await chromium.launchPersistentContext(pastaPerfil(alvo), {
      headless: true,
      viewport: { width: 1440, height: 900 },
      deviceScaleFactor: 2,
      serviceWorkers: "block",
    });
    log(`navegador pronto em ${agora() - tNav} ms; perfil ${alvo.perfil ?? "(padrão)"}`);

    const delegada = Boolean(alvo.frontend?.comando); // a tela é de um comando: ele cuida do próprio login e do navegador
    const loginP = plano.rotas.length && !delegada ? loginFront(context, alvo) : null;
    // Tela que apaga cookies mexe na sessão do contexto inteiro: roda depois das outras, uma por vez, com login novo antes.
    const apaga = (r) => (r.passos ?? []).some((p) => p.apagarCookies !== undefined);
    const comuns = plano.rotas.map((r, i) => (delegada ? frontendPorComando(alvo, out, plano.rotulo, r, i + 1) : apaga(r) ? null : frontend(context, alvo, out, plano.rotulo, r, i + 1, loginP)));
    let fila = Promise.allSettled(comuns.filter(Boolean));
    const pFront = plano.rotas.map((r, i) => {
      if (comuns[i]) return comuns[i];
      const p = fila.then(() => frontend(context, alvo, out, plano.rotulo, r, i + 1, loginFront(context, alvo)));
      fila = p.catch(() => {});
      return p;
    });

    if (temTerminal) {
      etapa = "terminal";
      const tTerm = agora();
      term = await terminal(alvo, plano, opts, ctx);
      timings.terminal = agora() - tTerm;
    }

    const agoraMs = agora();
    const de = term?.janela?.de ?? agoraMs;
    const ate = term?.janela?.ate ?? agoraMs;
    // A hora de cada chamada é o `date` que o servidor respondeu (o relógio do ambiente, que é o do log); sem ele, a do terminal.
    ctx.chamadas = resumirChamadas(alvo, plano, term?.statuses);
    const datas = ctx.chamadas.map((c) => c.date).filter(Boolean);
    const [deJanela, ateJanela] = datas.length ? [Math.min(...datas), Math.max(...datas)] : [de, ate];
    const margem = term?.janela ? { antes: MARGEM_ANTES, depois: MARGEM_DEPOIS } : { antes: (alvo.grafana?.loki?.janelaMin ?? 15) * 60000, depois: 0 };
    ctx.janelaLoki = { de: deJanela - margem.antes, ate: ateJanela + margem.depois };
    ctx.janelaProm = { ate };
    ctx.ingestaoAte = term?.janela ? term.janela.ate + (alvo.grafana?.loki?.ingestaoMs ?? INGESTAO_MS) : 0;
    if (term?.janela || precisaGrafana) {
      janela = { from: iso(ctx.janelaLoki.de), to: iso(ctx.janelaLoki.ate), from_ms: ctx.janelaLoki.de, to_ms: ctx.janelaLoki.ate };
    }

    etapa = "evidencias";
    // Uma evidência de terminal por grupo de chamadas (`terminal-<n>`, na ordem do roteiro), cada uma com a sua captura.
    const pTerms = (term?.capturas ?? []).map((cap, k) => {
      const grupo = plano.grupos[k] ?? { inicio: 0, fim: plano.chamadas.length, legenda: null };
      const id = `terminal-${k + 1}`;
      const png = path.join(out, `${id}.png`);
      const ev = { id, kind: "terminal", ...comLegenda(grupo), path: png, cmd: cap.cmds, ok: false, ...(opts.painel ? { painel: opts.painel } : {}) };
      return comMedida(ev, async () => {
        await svgParaPng(context, cap.svg, png);
        const texto = semAnsi(cap.ansi);
        ev.texto = texto; // a transcrição inteira; o print mostra as primeiras linhas dela (quebradas em colunas)
        ev.linhas = cap.linhas;
        // status de cada chamada do grupo, vindo do wrapper do xh (não do texto do painel)
        const dele = opts.painel ? [] : plano.chamadas.slice(grupo.inicio, grupo.fim).map((c, j) => ({ chamada: `${c.metodo} ${c.caminho}`, resumo: ctx.chamadas[grupo.inicio + j], ...avaliarStatus(c, term.statuses[grupo.inicio + j]?.code, term.statuses[grupo.inicio + j]?.rc) }));
        if (dele.length) {
          ev.chamadas = dele.map(({ chamada, ok, status, esperado, resumo }) => ({
            chamada, status, esperado, ok,
            ...(resumo.correlacao ? { correlacao: resumo.correlacao } : {}),
            ...(resumo.date ? { data: iso(resumo.date) } : {}),
          }));
        }
        ev.checks = {
          arquivo_ok: tamanhoOk(png),
          trace_id_ok: opts.painel ? true : texto.includes(traceId),
          status_ok: dele.every((a) => a.ok),
        };
        ev.ok = Object.values(ev.checks).every(Boolean);
        const motivos = dele.filter((a) => !a.ok).map((a) => a.motivo);
        if (motivos.length) ev.motivo = motivos.join("; ");
        else if (!ev.ok) ev.motivo = `checagens: ${JSON.stringify(ev.checks)}`;
      });
    });
    let pGrafana = [];
    if (precisaGrafana) {
      const g = alvo.grafana;
      await pTunel;
      // Aquecimento, sozinho, antes das páginas em paralelo. O token da sessão do Grafana vence a cada poucos minutos
      // (cookie grafana_session_expiry) e a API passa a responder 401 até ele ser renovado. Medido: com o 401 aqui,
      // as páginas abrindo juntas disputam a renovação e os painéis não carregam. A renovação é a mesma chamada que
      // a própria página do Grafana faz (POST /api/user/auth-tokens/rotate); não muda nada além do cookie da sessão.
      if (!ctx.tunelErro) {
        const user = () => context.request.get(`${g.url}/api/user`).then((r) => r.status(), (e) => `erro ${e.message}`);
        let st = await user();
        log(`grafana: aquecimento /api/user -> ${st}`);
        if (st === 401) {
          const rot = await context.request.post(`${g.url}/api/user/auth-tokens/rotate`).then((r) => r.status(), (e) => `erro ${e.message}`);
          st = await user();
          log(`grafana: renovação do token -> ${rot}; /api/user -> ${st}`);
        }
      }
      const repetido = (id) => plano.paineis.filter((x) => x.id === id).length > 1;
      const idDoPainel = (x, i) => (x.promql !== undefined ? `prometheus-q${i + 1}` : repetido(x.id) ? `prometheus-${x.dashboardUid}-${x.id}` : `prometheus-${x.id}`);
      pGrafana = [
        ...plano.loki.map((q, i) => loki(context, alvo, out, ctx, q, i + 1)),
        ...plano.paineis.map((x, i) => prometheus(context, alvo, out, ctx, x, idDoPainel(x, i))),
      ];
    }
    const resultados = await Promise.all([...pTerms, ...pFront, ...pGrafana]);
    evidencias.push(...resultados);

    etapa = "fechar navegador";
    await context.close();
    context = null;
    if (ctx.tunel) await ctx.tunel.fechar();
    timings.navegador = agora() - tNav;

    for (const e of evidencias) timings[e.kind === "terminal" ? `${e.id}_png` : e.id] = e.ms ?? 0;
    timings.total = agora() - T0;
    for (const e of evidencias) lacrar(e);
    const falhas = evidencias.filter((e) => e.ok === false).map((e) => e.id);
    const capturadoEm = agora();
    const manifest = {
      versao_script: VERSAO,
      alvo: alvo.nome,
      roteiro,
      rotulo: plano.rotulo,
      commit: plano.commit,
      referencia: plano.referencia,
      capturado_em: iso(capturadoEm),
      executor: await executorDe(),
      traceparent: plano.chamadas[0]?.traceparent ?? null,
      trace_id: traceId,
      out,
      window: janela,
      evidence: evidencias.map(({ id, ms, ...e }) => ({ id, ...e, ms })),
      checks: { all_ok: falhas.length === 0, falhas },
      timings_ms: timings,
    };
    const json = JSON.stringify(manifest, null, 2);
    fs.writeFileSync(path.join(out, "manifest.json"), json + "\n");
    fs.writeFileSync(path.join(out, "evidencias.md"), gerarMd(manifest, alvo));
    log(`fim: all_ok=${manifest.checks.all_ok} total=${timings.total} ms`);
    console.log(json);
    return manifest.checks.all_ok ? 0 : 2;
  } catch (e) {
    log(`ERRO na etapa ${etapa}: ${e.stack ?? e}`);
    console.error(`erro na etapa "${etapa}": ${String(e.message).split("\n")[0]} (log: ${LOG})`);
    return 1;
  } finally {
    if (context) await context.close().catch(() => {});
    // Falha cedo (antes do `await pTunel` do caminho feliz) deixaria o ssh órfão: espera o túnel assentar antes de fechar.
    await pTunel;
    if (ctx.tunel) await ctx.tunel.fechar().catch(() => {});
    await encerrarTerminal(ctx);
  }
}

// ---------- a seção do corpo da PR (evidencias.md) ----------
// Formato do EVIDENCIAS.md do fluxo do trabalho: título `## Evidências`; um cabeçalho com ambiente, data, commit e referência; e, por item,
// `### N. <afirmação>`, o Onde conferir (o checkbox), o Não prova se houver, a linha de contexto, o print visível e a transcrição recolhida num <details>.
const escHtml = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;");
const cercaMd = (t) => { const c = String(t).includes("```") ? "````" : "```"; return `${c}\n${t}\n${c}\n`; };
// Código em linha: o delimitador é maior que qualquer sequência de crases do texto.
const codigoEmLinha = (t) => {
  const corrida = Math.max(0, ...(String(t).match(/`+/g) ?? []).map((x) => x.length));
  const d = "`".repeat(corrida + 1);
  return corrida ? `${d} ${t} ${d}` : `${d}${t}${d}`;
};
const detalhesMd = (resumo, corpo) => `<details><summary>Transcrição: ${escHtml(resumo)}</summary>\n\n${corpo}\n</details>\n`;
const dataCurta = (ms) => horaUtc(ms).replace(/:\d\d UTC$/, " UTC"); // 2026-12-12 15:03 UTC

const ROTULO_PARTE = { query: "Query", logs: "Logs", grafico: "Gráfico", volume: "Volume do serviço na mesma janela" };

// A linha de contexto de uma evidência (o carimbo): ambiente, commit curto, hora ISO 8601 com fuso, executor e os 12 primeiros caracteres do sha256.
// O que falta é omitido. Commit que é um sha de 8 a 40 hex vira os 7 primeiros; uma imagem testada vai como veio.
const commitCurto = (c) => (/^[0-9a-f]{8,40}$/i.test(c) ? c.slice(0, 7) : c);
function linhaDeContexto(e, m, alvo) {
  const hora = e.capturado_em ?? m.capturado_em;
  const campos = [
    ["Ambiente", alvo ? (alvo.descricao ?? alvo.nome) : null],
    ["Commit", m.commit ? commitCurto(m.commit) : null],
    ["Hora", hora ? hora.replace(/\.\d+Z$/, "Z") : null],
    ["Executor", m.executor],
    ["sha256", e.sha256?.slice(0, 12)],
  ].filter(([, v]) => v);
  return campos.map(([k, v]) => `${k}: ${v}`).join(" · ");
}

// O bloco de uma evidência. `numero` é o N de `### N.`. Abre com a Afirmação (`legenda`), o Onde conferir (o único checkbox) e o Não prova, se houver;
// depois a linha de contexto, o print e a transcrição recolhida. A evidência de fora do roteiro (sem `onde`) não tem checkbox.
function blocoMd(e, m, numero, alvo) {
  const rot = (e.rotulo ?? m.rotulo) ? ` (${e.rotulo ?? m.rotulo})` : "";
  const contexto = {
    terminal: () => (e.painel ? `Terminal${rot}: painel ${e.painel}` : `Terminal${rot}: ${(e.chamadas ?? []).map((c) => c.chamada).join(", ")}`),
    frontend: () => `Front${rot}: ${e.url_final ?? e.url} em ${e.hora_utc}`,
    loki: () => `Logs no Grafana (Loki)${e.ausencia ? ", ausência" : ""}`,
    prometheus: () => `Métricas no Grafana${e.titulo ? `: ${e.titulo}` : ""}`,
  }[e.kind]();
  let b = `### ${numero}. ${e.legenda ?? contexto}\n\n`;
  if (e.onde) b += `- [ ] **Onde conferir:** ${e.onde}\n\n`;
  if (e.naoProva) b += `**Não prova:** ${e.naoProva}\n\n`;
  const carimbo = linhaDeContexto(e, m, alvo);
  if (carimbo) b += `${carimbo}\n\n`;
  if (e.partes) {
    // Grafana: cada parte é o print recortado, visível, e a transcrição dele recolhida; no fim, o link do Explore, o período e a query.
    for (const p of e.partes) b += `![${ROTULO_PARTE[p.tipo]}](./${path.basename(p.path)})\n\n${detalhesMd(ROTULO_PARTE[p.tipo].toLowerCase(), cercaMd(p.texto))}\n`;
    const links = [`[abrir no Explore](${e.url})`, ...(e.url_volume ? [`[abrir o volume no Explore](${e.url_volume})`] : []), ...(e.url_painel ? [`[abrir o painel](${e.url_painel})`] : [])];
    const periodo = e.periodo ? `Período: ${e.periodo.de} a ${e.periodo.ate} (UTC)` : null;
    const query = String(e.query ?? "");
    b += `${[...links, periodo].filter(Boolean).join(" · ")}\n\n`;
    b += query.includes("\n") ? `Query:\n\n${cercaMd(query)}` : `Query: ${codigoEmLinha(query)}\n`;
    return b;
  }
  b += `![${e.kind === "terminal" ? "Terminal" : `Front ${e.rota}`}](./${path.basename(e.path)})\n`;
  if (e.kind === "terminal") {
    if (e.linhas && e.linhas.total > e.linhas.mostradas) b += `\n_O print mostra ${e.linhas.mostradas} de ${e.linhas.total} linhas; a transcrição inteira está abaixo._\n`;
    return `${b}\n${detalhesMd(e.painel ? `painel ${e.painel}` : (e.chamadas ?? []).map((c) => c.chamada).join(", "), cercaMd(e.texto))}`;
  }
  // Front: o que a tela fez para chegar ali (passos executados, ou "preparada à mão"), e o link.
  const feito = e.manual
    ? ["preparada à mão pelo dono"]
    : [...(e.comando ? [`comando do alvo${e.seletor ? `, seletor ${e.seletor}` : ""}${e.args?.length ? `, args ${e.args.join(" ")}` : ""}`] : []), ...(e.bloquear ? [`bloqueado: ${e.bloquear.join(", ")}`] : []), ...(e.passos ? transcricaoDosPassos(e.passos) : [])];
  return `${b}\n${detalhesMd("tela e passos", cercaMd([...feito, `link: ${e.url_final ?? e.url}`, ...(e.hora_utc ? [`hora: ${e.hora_utc}`] : [])].join("\n")))}`;
}

// O cabeçalho da seção: ambiente, data, commit (ou imagem) testado e referência de comparação, numa linha só; o campo que falta é omitido.
const cabecalhoMd = (m, alvo) => {
  const campos = [
    ["Ambiente", alvo.descricao ?? alvo.nome],
    ["Data", dataCurta(Date.parse(m.capturado_em))],
    ["Commit", m.commit],
    ["Referência", m.referencia],
    ["Trace id", m.trace_id],
  ].filter(([, v]) => v);
  return `## Evidências\n\n${campos.map(([k, v]) => `${k}: ${v}`).join(" · ")}\n\n`;
};

function gerarMd(m, alvo) {
  const blocos = m.evidence.filter((e) => e.ok === true).map((e, i) => blocoMd(e, m, i + 1, alvo));
  return `${cabecalhoMd(m, alvo)}${blocos.join("\n")}`;
}
// O próximo N de `### N.` num evidencias.md que já existe (o `fotografar` acrescenta ao fim).
const proximoNumero = (md) => Math.max(0, ...[...md.matchAll(/^### (\d+)\./gm)].map((x) => Number(x[1]))) + 1;

// ---------- fotografar: o dono prepara a tela, o script fotografa ----------
// Tudo o que não precisa de navegador: erro de uso sai daqui, antes de abrir janela ou criar pasta.
function prepararFoto(opts) {
  const { alvo } = lerAlvo(opts.alvo);
  const p = validarAlvo(alvo);
  const nome = alvo.nome;
  const rotas = opts.rota ?? [];
  if (!opts.out) p.push("falta --out (a pasta onde a evidência entra; se já tem manifest.json e evidencias.md, ela vai para o fim dos dois)");
  if (!alvo.frontend) p.push(`o alvo "${nome}" não tem frontend: não há como fotografar`);
  if (rotas.length === 0) p.push("falta --rota (o caminho da tela, ex.: /tela)");
  else if (rotas.length > 1) p.push("--rota só pode vir uma vez: uma fotografia por comando");
  if (opts.legenda === undefined) p.push("falta --legenda (a Afirmação: o que o revisor verifica na tela, numa linha)");
  else if (!umaLinha(opts.legenda)) p.push("--legenda deve ser texto de uma linha, sem quebra de linha");
  if (opts.onde === undefined) p.push("falta --onde (o Onde conferir: o campo da tela, o valor esperado e o valor que provaria o contrário, numa linha)");
  else if (!umaLinha(opts.onde)) p.push("--onde deve ser texto de uma linha, sem quebra de linha");
  if (opts["nao-prova"] !== undefined && !umaLinha(opts["nao-prova"])) p.push("--nao-prova deve ser texto de uma linha, sem quebra de linha");
  if (opts.rotulo !== undefined && !umaLinha(opts.rotulo)) p.push("--rotulo deve ser texto de uma linha, sem quebra de linha");
  const rota = rotas[0];
  if (rota !== undefined && alvo.frontend) {
    if (!caminhoOk(rota)) p.push(`--rota: deve ser texto começando por uma única "/" (recebi ${JSON.stringify(rota)})`);
    else if (urlValida(alvo.frontend.url) && !mesmaOrigem(new URL(rota, alvo.frontend.url).href, alvo.frontend.url)) {
      p.push(`--rota: ${rota} sairia da origem de frontend.url (${alvo.frontend.url})`);
    } else {
      const perm = alvo.frontend.rotasPermitidas;
      if (perm && !perm.includes(rota)) p.push(`--rota: ${rota} recusada: o alvo "${nome}" só permite as rotas [${perm.join(", ")}] (frontend.rotasPermitidas)`);
    }
  }
  if (p.length) throw new UsoError(p);
  return { alvo, rota, legenda: opts.legenda.trim(), onde: opts.onde.trim(), naoProva: opts["nao-prova"]?.trim() ?? null, rotulo: opts.rotulo?.trim() ?? null, out: path.resolve(opts.out) };
}

// Uma linha do stdin (Enter). Stdin fechado sem linha: false.
function esperarEnter() {
  return new Promise((resolve) => {
    const rl = readline.createInterface({ input: process.stdin });
    rl.once("line", () => { resolve(true); rl.close(); }); // resolve antes: o close síncrono resolveria false
    rl.once("close", () => resolve(false));
  });
}

async function fotografar(opts) {
  const { alvo, rota, legenda, onde, naoProva, rotulo, out } = prepararFoto(opts);
  const arqManifest = path.join(out, "manifest.json");
  const arqMd = path.join(out, "evidencias.md");
  const temManifest = fs.existsSync(arqManifest), temMd = fs.existsSync(arqMd);
  if (temManifest !== temMd) {
    throw new UsoError([`${out} tem ${temManifest ? "manifest.json sem evidencias.md" : "evidencias.md sem manifest.json"}: use uma pasta vazia ou uma que veio de um "capturar"`]);
  }
  let manifest = null;
  if (temManifest) {
    try {
      manifest = JSON.parse(fs.readFileSync(arqManifest, "utf8"));
    } catch (e) {
      throw new UsoError([`${arqManifest}: JSON inválido (${e.message})`]);
    }
    if (typeof manifest !== "object" || manifest === null || !Array.isArray(manifest.evidence)) throw new UsoError([`${arqManifest}: não é um manifest (falta "evidence")`]);
  }
  const { chromium } = carregarPlaywright();
  const T0 = agora();
  fs.mkdirSync(out, { recursive: true });
  LOG = path.join(out, "log.txt");
  fs.appendFileSync(LOG, "");
  log(`fotografar alvo=${alvo.nome} versao=${VERSAO} rota=${rota} out=${out}`);
  let context = null;
  try {
    const vp = alvo.frontend.viewport ?? { width: 1440, height: 900 };
    context = await chromium.launchPersistentContext(pastaPerfil(alvo), {
      headless: process.env.EVID_SEM_JANELA === "1", // só para teste: sem janela o dono não tem como preparar a tela
      viewport: vp,
      deviceScaleFactor: 2,
      serviceWorkers: "block",
    });
    const lg = await loginFront(context, alvo);
    if (!lg.ok) throw new Error(`login do front: ${lg.erro ?? `HTTP ${lg.status}`}`);
    const page = context.pages()[0] ?? (await context.newPage());
    const alvoUrl = new URL(rota, alvo.frontend.url).href;
    const resp = await page.goto(alvoUrl, { waitUntil: "load" });
    await page.waitForLoadState("networkidle", { timeout: 10000 }).catch(() => log("fotografar: networkidle não chegou em 10 s"));
    console.error(`Janela aberta em ${alvoUrl}. Leve a tela ao estado certo e tecle Enter neste terminal para fotografar.`);
    if (!(await esperarEnter())) throw new UsoError(["fotografar precisa de um terminal: o stdin fechou sem uma linha (o Enter que manda fotografar)"]);

    const ids = (manifest?.evidence ?? []).map((e) => e.id);
    let n = Math.max(0, ...ids.map((id) => Number(/^frontend-(\d+)$/.exec(id)?.[1] ?? 0))) + 1;
    while (fs.existsSync(path.join(out, `frontend-${n}.png`))) n++;
    const png = path.join(out, `frontend-${n}.png`);
    const t0 = agora();
    const ev = { id: `frontend-${n}`, kind: "frontend", ...comLegenda({ legenda, onde, naoProva }), rota, path: png, url: alvoUrl, ok: false, manual: true, ...(rotulo ? { rotulo } : {}) };
    await page.evaluate(() => document.fonts.ready);
    const fu = new URL(page.url());
    const g = guardaDeRota(fu.pathname, alvo.frontend);
    if (!g.ok) {
      Object.assign(ev, { motivo: g.motivo, url_final: page.url(), checks: { rota_ok: false }, ms: agora() - t0 });
      log(`${ev.id}: ${g.motivo}`);
      console.error(`reprovada: ${g.motivo} (nada foi gravado em ${out})`);
      console.log(JSON.stringify(ev, null, 2));
      return 2;
    }
    const { hora, finalUrl } = await printComFaixa(context, page, png, vp.width, rotulo ?? manifest?.rotulo ?? null);
    const status = resp?.status() ?? 0;
    ev.hora_utc = hora;
    ev.url_final = finalUrl;
    ev.checks = { http_ok: status > 0 && status < 400, url_ok: new URL(finalUrl).host === new URL(alvoUrl).host, rota_ok: true, arquivo_ok: tamanhoOk(png) };
    ev.ok = Object.values(ev.checks).every(Boolean);
    if (!ev.ok) ev.motivo = `checagens: ${JSON.stringify(ev.checks)} (status ${status})`;
    ev.ms = agora() - t0;
    ev.capturado_em = iso(agora());
    lacrar(ev);

    const novo = manifest ?? {
      versao_script: VERSAO, alvo: alvo.nome, roteiro: null, rotulo, commit: null, referencia: null, capturado_em: iso(agora()), executor: null, traceparent: null, trace_id: null,
      out, window: null, evidence: [], checks: { all_ok: true, falhas: [] }, timings_ms: {},
    };
    novo.executor ??= await executorDe();
    novo.evidence.push({ id: ev.id, ...Object.fromEntries(Object.entries(ev).filter(([k]) => k !== "id" && k !== "ms")), ms: ev.ms });
    novo.timings_ms = { ...(novo.timings_ms ?? {}), [ev.id]: ev.ms };
    const falhas = novo.evidence.filter((e) => e.ok === false).map((e) => e.id);
    novo.checks = { all_ok: falhas.length === 0, falhas };
    fs.writeFileSync(arqManifest, JSON.stringify(novo, null, 2) + "\n");
    if (manifest) {
      const antes = fs.readFileSync(arqMd, "utf8").replace(/\s+$/, "\n");
      fs.writeFileSync(arqMd, ev.ok ? `${antes}\n${blocoMd(novo.evidence.at(-1), novo, proximoNumero(antes), alvo)}` : antes);
    } else {
      fs.writeFileSync(arqMd, gerarMd(novo, alvo));
    }
    log(`fim: ${ev.id} ok=${ev.ok} em ${agora() - T0} ms`);
    console.log(JSON.stringify(novo, null, 2));
    return ev.ok ? 0 : 2;
  } finally {
    if (context) await context.close().catch(() => {});
  }
}

// ---------- login ----------
async function login(opts) {
  const { alvo } = lerAlvo(opts.alvo);
  const p = validarAlvo(alvo);
  if (!alvo.grafana) p.push(`o alvo "${alvo.nome}" não tem grafana: não há login a fazer`);
  if (p.length) throw new UsoError(p);
  const { chromium } = carregarPlaywright();
  const host = new URL(alvo.grafana.url).host;
  let tunel = null, context = null;
  try {
    if (alvo.grafana.tunel) tunel = await abrirTunel(alvo.grafana.tunel);
    context = await chromium.launchPersistentContext(pastaPerfil(alvo), { headless: false, viewport: null });
    const page = context.pages()[0] ?? (await context.newPage());
    await page.goto(alvo.grafana.url).catch(() => {});
    const teto = agora() + 5 * 60000;
    let pronto = false;
    while (!pronto && agora() < teto) {
      await ESPERA(2000); // sonda a cada 2 s (não é espera de carregamento)
      try {
        if (new URL(page.url()).host !== host) continue;
        const st = await page.evaluate(() => fetch("/api/user", { credentials: "include" }).then((r) => r.status));
        pronto = st === 200;
      } catch { /* navegando */ }
    }
    if (!pronto) throw new Error("login não concluído em 5 min");
    console.log(`sessão guardada no perfil ${pastaPerfil(alvo)}`);
    return 0;
  } finally {
    if (context) await context.close().catch(() => {});
    if (tunel) await tunel.fechar().catch(() => {});
  }
}

// ---------- instalar ----------
function herdar(cmd, args) {
  return new Promise((resolve, reject) => {
    // a saída dos instaladores vai para o stderr: o stdout é só de JSON
    const c = spawn(cmd, args, { stdio: ["ignore", 2, 2] });
    c.on("error", reject);
    c.on("exit", (code) => (code === 0 ? resolve() : reject(new Error(`${cmd} ${args.join(" ")} saiu com ${code}`))));
  });
}

async function instalar() {
  fs.mkdirSync(path.join(DADOS, "bin"), { recursive: true });
  await herdar("npm", ["install", "--prefix", DADOS, `playwright@${PLAYWRIGHT_VERSAO}`]);
  await herdar(path.join(DADOS, "node_modules", ".bin", "playwright"), ["install", "chromium"]);
  console.error(
    [
      "",
      `playwright ${PLAYWRIGHT_VERSAO} e Chromium instalados em ${DADOS}.`,
      `Faltam, por sua conta: freeze (https://github.com/charmbracelet/freeze), fx (https://github.com/antonmedv/fx) e xh (https://github.com/ducaale/xh), no PATH ou em ${path.join(DADOS, "bin")}; e tmux, pelo gerenciador de pacotes.`,
      `Depois rode "node evidencias.mjs doctor".`,
    ].join("\n"),
  );
  return 0;
}

// ---------- doctor e alvos ----------
const versaoDe = async (bin, args, linha = 0) => {
  const p = achar(bin);
  if (!p) return null;
  try {
    const s = (await run(p, args, { timeout: 10000, semLog: true })).trim().split("\n")[linha] ?? "";
    return { caminho: p, versao: s || "(sem versão no stdout)" };
  } catch {
    return { caminho: p, versao: "(não respondeu à consulta de versão)" };
  }
};

function listarAlvos() {
  const alvos = [], invalidos = [];
  if (!fs.existsSync(DIR_ALVOS)) return { alvos, invalidos };
  for (const nome of fs.readdirSync(DIR_ALVOS).filter((f) => f.endsWith(".json")).map((f) => path.basename(f, ".json")).sort()) {
    const arquivo = path.join(DIR_ALVOS, `${nome}.json`);
    let a;
    try {
      a = JSON.parse(fs.readFileSync(arquivo, "utf8"));
    } catch (e) {
      invalidos.push({ arquivo, erro: `JSON inválido: ${e.message}` });
      continue;
    }
    if (typeof a !== "object" || a === null || Array.isArray(a)) { invalidos.push({ arquivo, erro: "o JSON deve ser um objeto" }); continue; }
    a.nome ??= nome;
    const problemas = validarAlvo(a);
    if (problemas.length) { invalidos.push({ arquivo, erro: problemas.join("; ") }); continue; }
    const tem = (k) => a[k] !== undefined && a[k] !== null;
    alvos.push({
      nome,
      arquivo,
      repos: a.repos ?? [],
      descricao: a.descricao ?? null,
      notas: a.notas ?? [],
      frontend: tem("frontend"),
      api: tem("api"),
      grafana: tem("grafana"),
      rotasPermitidas: a.frontend?.rotasPermitidas ?? null,
      metodosPermitidos: a.api?.metodosPermitidos ?? null,
      caminhosPermitidos: a.api?.caminhosPermitidos ?? null,
    });
  }
  return { alvos, invalidos };
}

function comandoAlvos(opts) {
  const { alvos, invalidos } = listarAlvos();
  const filtrados = opts.repo ? alvos.filter((a) => a.repos.some((x) => x.toLowerCase() === opts.repo.toLowerCase())) : alvos;
  console.log(JSON.stringify({ alvos: filtrados, invalidos }, null, 2));
  return 0;
}

async function doctor() {
  const faltando = [], avisos = [];
  const r = { ok: true, node: process.version };
  // playwright e Chromium
  let pw = null;
  try { pw = carregarPlaywright(); } catch { /* ausente */ }
  const dirPw = path.join(DADOS, "node_modules", "playwright", "package.json");
  r.playwright = pw && fs.existsSync(dirPw) ? JSON.parse(fs.readFileSync(dirPw, "utf8")).version : null;
  if (!pw) faltando.push(`playwright: rode "node evidencias.mjs instalar" (instala em ${path.join(DADOS, "node_modules")})`);
  else if (r.playwright !== PLAYWRIGHT_VERSAO) avisos.push(`playwright ${r.playwright} instalado; o script foi feito com ${PLAYWRIGHT_VERSAO}: rode "instalar"`);
  let chromiumOk = false;
  try { chromiumOk = Boolean(pw) && fs.existsSync(pw.chromium.executablePath()); } catch { /* sem navegador */ }
  r.chromium = chromiumOk;
  if (pw && !chromiumOk) faltando.push(`chromium: rode "node evidencias.mjs instalar"`);
  // binários
  const dicas = {
    tmux: "tmux: instale pelo gerenciador de pacotes (ex.: sudo dnf install tmux)",
    freeze: `freeze: baixe o binário de https://github.com/charmbracelet/freeze/releases e ponha no PATH ou em ${path.join(DADOS, "bin")}`,
    fx: `fx: baixe o binário de https://github.com/antonmedv/fx/releases e ponha no PATH ou em ${path.join(DADOS, "bin")}`,
    xh: `xh: baixe o binário de https://github.com/ducaale/xh/releases e ponha no PATH ou em ${path.join(DADOS, "bin")}`,
  };
  r.tmux = await versaoDe("tmux", ["-V"]);
  r.freeze = await versaoDe("freeze", ["--version"]);
  r.fx = await versaoDe("fx", ["--version"]);
  r.xh = await versaoDe("xh", ["--version"]);
  for (const b of ["tmux", "freeze", "fx", "xh"]) if (!r[b]) faltando.push(dicas[b]);
  r.ssh = await versaoDe("ssh", ["-V"]);
  if (!r.ssh) avisos.push("ssh: só é preciso para alvo com grafana.tunel; instale o cliente OpenSSH");
  r.gh = await versaoDe("gh", ["--version"]);
  r.gh_attach = false;
  r.gh_attach_comando = "gh pr edit --help"; // o comando que a skill usa para publicar
  if (!r.gh) avisos.push("gh: opcional, só para publicar na PR; instale o GitHub CLI (https://cli.github.com)");
  else {
    try {
      const h = await run(r.gh.caminho, ["pr", "edit", "--help"], { timeout: 10000, semLog: true });
      r.gh_attach = h.includes("--attach");
    } catch { /* sem ajuda */ }
    if (!r.gh_attach) avisos.push("gh: o `gh pr edit --help` não cita `--attach`: as imagens não sobem pelo gh; atualize o gh ou anexe à mão");
  }
  const { alvos: achados, invalidos } = listarAlvos();
  r.alvos = achados.map((a) => a.nome);
  for (const i of invalidos) avisos.push(`alvo inválido ${i.arquivo}: ${i.erro}`);
  if (!r.alvos.length) avisos.push(`alvos: nenhum em ${DIR_ALVOS}; crie um .json por alvo (modelo: scripts/alvo.exemplo.json)`);
  r.ok = faltando.length === 0;
  r.faltando = faltando;
  r.avisos = avisos;
  console.log(JSON.stringify(r, null, 2));
  return r.ok ? 0 : 1;
}

// ---------- main ----------
const AJUDA = `uso: node evidencias.mjs <comando> [opções]
  capturar --alvo <nome|caminho.json> [--roteiro <arquivo.json> | --rota /x ... --chamada "GET /x" ... --rotulo txt]
           [--out <pasta>] [--commit <sha ou imagem>] [--referencia <texto>]
           [--painel <alvo tmux> [--tmux-socket <socket>]]
  fotografar --alvo <a> --rota </x> --legenda "<a Afirmação>" --onde "<o Onde conferir>" [--nao-prova "<o que não prova>"]
             --out <pasta> [--rotulo txt]
                                         (abre a janela; o dono prepara a tela e tecla Enter; a evidência entra no fim da pasta)
  login    --alvo <nome|caminho.json>   (abre o Chromium para logar no Grafana)
  instalar                               (playwright e Chromium em ${DADOS})
  doctor                                 (JSON: o que há e o que falta)
  alvos    [--repo owner/name]           (JSON: os alvos de ${DIR_ALVOS})
formato do alvo e do roteiro: reference.md`;

async function main() {
  const [cmd, ...resto] = process.argv.slice(2);
  if (!cmd || cmd === "--help" || cmd === "-h" || cmd === "help") {
    (cmd ? console.log : console.error)(AJUDA);
    return cmd ? 0 : 1;
  }
  const { values } = parseArgs({
    args: resto,
    options: {
      alvo: { type: "string" },
      out: { type: "string" },
      rota: { type: "string", multiple: true },
      chamada: { type: "string", multiple: true },
      rotulo: { type: "string" },
      legenda: { type: "string" },
      onde: { type: "string" },
      "nao-prova": { type: "string" },
      roteiro: { type: "string" },
      repo: { type: "string" },
      painel: { type: "string" },
      "tmux-socket": { type: "string" },
      commit: { type: "string" },
      referencia: { type: "string" },
    },
  });
  if (cmd === "capturar") return capturar(values);
  if (cmd === "fotografar") return fotografar(values);
  if (cmd === "login") return login(values);
  if (cmd === "instalar") return instalar();
  if (cmd === "doctor") return doctor();
  if (cmd === "alvos") return comandoAlvos(values);
  console.error(`comando desconhecido: ${cmd}\n${AJUDA}`);
  return 1;
}

export { avaliarStatus, esperadoOk, caminhoBloqueado, guardaDeRota, transcricaoDosPassos, lerResposta, contarLinhasDeLog, terminal, encerrarTerminal, quebrarAnsi, recortarParaPrint, montarConsultaLoki, janelaDoLoki, resumirChamadas, pontosDeVolume, consultasDoExplore, consultasDoPainel, linkExplorePrometheus, frontendPorComando, montarComando, lerSaidaDoComando, blocoMd, linhaDeContexto, cabecalhoMd, gerarMd, proximoNumero };

// Importado (pelos testes), o módulo não roda o main.
const executado = process.argv[1] && fs.realpathSync(process.argv[1]) === fs.realpathSync(new URL(import.meta.url));
if (executado) {
  let codigo = 1;
  try {
    codigo = await main();
  } catch (e) {
    if (e instanceof UsoError) console.error(`erro de uso:\n${e.problemas.map((x) => `- ${x}`).join("\n")}`);
    else console.error(`erro: ${String(e.message).split("\n")[0]}`);
    codigo = 1;
  }
  process.exit(codigo);
}
