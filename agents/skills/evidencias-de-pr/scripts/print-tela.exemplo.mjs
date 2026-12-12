#!/usr/bin/env node
// Exemplo de comando de tela para `frontend.comando` do alvo (reference.md, "Tela delegada a um comando"). Cumpre o contrato:
// recebe a URL, o seletor e o caminho do PNG; grava o PNG; escreve na ÚLTIMA linha do stdout um JSON { png, largura, altura, url }.
// Tudo o mais (progresso, avisos) vai para o stderr. Usa o playwright que a skill instala (`evidencias.mjs instalar`).
//
// Uso:  node print-tela.exemplo.mjs --url <url> --saida <arquivo.png> [--seletor <css>] [--login <url>] [-p <passos.mjs>] [--viewport 390x844]
//   --seletor   recorta o PNG nesse elemento; vazio ou ausente = a página inteira
//   --login     faz um POST nessa URL antes de abrir a página (login de desenvolvimento; o cookie fica no contexto)
//   -p          arquivo ESM com `export default async (page) => { ... }`, rodado depois de a página carregar e antes do print
//   --viewport  LARGURAxALTURA (padrão 1440x900)
import { parseArgs } from "node:util";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const { values: o } = parseArgs({
  options: {
    url: { type: "string" },
    saida: { type: "string" },
    seletor: { type: "string", default: "" },
    login: { type: "string" },
    passos: { type: "string", short: "p" },
    viewport: { type: "string", default: "1440x900" },
  },
});
const falha = (m) => { console.error(`print-tela: ${m}`); process.exit(1); };
if (!o.url || !o.saida) falha("uso: --url <url> --saida <arquivo.png> [--seletor <css>] [--login <url>] [-p <passos.mjs>] [--viewport LxA]");
const vp = /^(\d+)x(\d+)$/.exec(o.viewport);
if (!vp) falha(`--viewport deve ser LARGURAxALTURA (recebi ${o.viewport})`);

const dados = path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local/share"), "evidencias");
let chromium;
try {
  ({ chromium } = createRequire(path.join(dados, "node_modules", "_.js"))("playwright"));
} catch {
  falha(`playwright não encontrado em ${path.join(dados, "node_modules")}: rode "node evidencias.mjs instalar"`);
}

const navegador = await chromium.launch({ headless: true });
try {
  const context = await navegador.newContext({ viewport: { width: Number(vp[1]), height: Number(vp[2]) }, deviceScaleFactor: 2 });
  if (o.login) {
    const r = await context.request.post(o.login);
    if (!r.ok()) falha(`o login (POST ${o.login}) respondeu HTTP ${r.status()}`);
  }
  const page = await context.newPage();
  await page.goto(o.url, { waitUntil: "load" });
  await page.waitForLoadState("networkidle", { timeout: 10000 }).catch(() => console.error("print-tela: networkidle não chegou em 10 s"));
  if (o.passos) await (await import(pathToFileURL(path.resolve(o.passos)).href)).default(page);
  await page.evaluate(() => document.fonts.ready);
  fs.mkdirSync(path.dirname(path.resolve(o.saida)), { recursive: true });
  const alvo = o.seletor ? page.locator(o.seletor).first() : page;
  if (o.seletor) await alvo.waitFor({ state: "visible", timeout: 10000 }).catch(() => falha(`o seletor ${o.seletor} não ficou visível em 10 s`));
  const buf = await alvo.screenshot({ path: path.resolve(o.saida), animations: "disabled", caret: "hide", scale: "css" });
  const caixa = o.seletor ? await alvo.boundingBox() : page.viewportSize();
  console.log(JSON.stringify({ png: path.resolve(o.saida), largura: Math.round(caixa?.width ?? vp[1]), altura: Math.round(caixa?.height ?? vp[2]), url: page.url(), bytes: buf.length }));
} finally {
  await navegador.close();
}
