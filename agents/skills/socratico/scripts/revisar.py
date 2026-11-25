#!/usr/bin/env python3
"""Estado da revisão de cards dos livros de `study/`, para o modo `revisar` da socratico.

Só a biblioteca padrão. Opera nos arquivos que recebe (no claude.ai eles são
cópias no sandbox) e nunca toca o banco do repeater.

Subcomandos (cada um imprime JSON em UTF-8):

  vencidos --estado ARQ [--hoje AAAA-MM-DD] [--novos 6] [--limite 12] NOTA...
  gravar   --estado ARQ [--hoje AAAA-MM-DD] --resultado CHAVE=RESULTADO [...] NOTA...
  conferir --estado ARQ NOTA...

`--resultado` se repete, uma vez por card. `--hoje` ausente usa a data local.
`--estado` que não existe é um estado vazio: `vencidos` trata todo card como novo e
`gravar` cria o arquivo. Sem `revisao.md`, o `id` do frontmatter sai do nome do
diretório do arquivo de estado (`<diretório>-revisao`).

O que é um card (as regras de scripts/count_cards.py, que é a referência):
`Q:`/`A:` é um card; `C:` com N lacunas `[...]` não vazias são N cards; marcador só
vale na coluna 0; `---` na coluna 0 fecha o card; o frontmatter é pulado. Linha com
`::` não é card aqui: ela fecha o card em curso e fica de fora. Um `Q:` sem `A:`
preenchido não é card e entra nos avisos.

A chave do card são os 12 primeiros hex do sha256 do texto normalizado (minúsculas,
espaços colapsados, sem espaço nas pontas):
  - `Q:`: só a pergunta. Corrigir a resposta não muda a chave.
  - `C:`: o texto inteiro do card mais `#<n>`, o número (de 1) da lacuna não vazia.
Pergunta editada é card novo, e a linha antiga vira órfã (nunca é apagada). Pergunta
repetida: vale a primeira (na ordem das NOTAs e das linhas), com aviso.

O arquivo de estado (`revisao.md`) tem frontmatter (`id`, `aliases`, `tags`), o H1
`# Revisão` e uma linha por card já revisado:

  - `<chave>` — <nota sem .md> — intervalo <N> — vence <AAAA-MM-DD> — <resultado>, <AAAA-MM-DD> — <começo da pergunta>

O começo da pergunta tem no máximo 70 caracteres e nunca tem `::`, para que o
count_cards.py conte 0 cards no arquivo. Card sem linha é card novo.

A regra: o resultado é `acerto`, `hesitacao` ou `erro`. Card novo fica com intervalo 1,
qualquer que seja o resultado. Card com linha: acerto dobra o intervalo, hesitacao o
mantém, erro volta a 1. `vence` é hoje mais o intervalo.

Saída de `vencidos`:
  hoje      a data usada
  fila      uma lista de itens {chave, nota, tipo ("Q" ou "C"), pergunta, resposta,
            situacao ("vencido" ou "novo"), intervalo, vence, ultimo_resultado};
            em card novo, intervalo, vence e ultimo_resultado são null. Em card C, a
            pergunta é o texto com a lacuna da vez como `[...]` e as outras
            preenchidas, e a resposta é o conteúdo da lacuna.
  resumo    {cards, vencidos, novos, em_dia, orfaos, na_fila, vencidos_na_fila,
            novos_na_fila, proximo_vencimento}: `vencidos`, `novos` e `em_dia` contam
            todos os cards das NOTAs; `proximo_vencimento` é a menor data futura
            (null se não há)
  orfaos    linhas do estado sem card nas NOTAs: {chave, nota, intervalo, vence,
            pergunta}
  avisos    textos
Seleção: entram os vencidos (vence <= hoje) do vencimento mais antigo, até `--limite`;
depois os novos, sorteados, até `--novos` e até o que sobrar do limite. A ordem final
da fila é embaralhada com `random.Random(<hoje em ISO>)`: mesmo dia e mesmos cards dão
a mesma fila.

Saída de `gravar`: {arquivo, hoje, gravados: [{chave, nota, resultado, situacao,
intervalo, vence}], orfaos}. Reescreve o arquivo por arquivo temporário no mesmo
diretório e `os.replace`; mantém a ordem das linhas que já existem e as órfãs; card
novo entra depois da última linha. Chave desconhecida, resultado inválido, chave
repetida ou estado inválido: sai com 1 e não escreve nada.

Saída de `conferir`: {ok, erros, avisos, orfaos, linhas}. Sai com 1 se o arquivo não
existe ou tem erro (linha malformada, chave repetida, data inválida, intervalo menor
que 1, linha que viraria card no repeater). Vencimento diferente de data + intervalo,
frontmatter ausente e órfãs são avisos.
"""
import argparse
import hashlib
import json
import os
import random
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

RESULTADOS = ("acerto", "hesitacao", "erro")
BLANK_RE = re.compile(r"\[([^\[\]]*)\]")  # a mesma de count_cards.py
ENTRY_RE = re.compile(
    r"^- `(?P<chave>[0-9a-f]{12})` — (?P<nota>.+?) — intervalo (?P<intervalo>\d+)"
    r" — vence (?P<vence>\d{4}-\d{2}-\d{2}) — (?P<resultado>acerto|hesitacao|erro),"
    r" (?P<data>\d{4}-\d{2}-\d{2}) — (?P<resto>.*)$"
)
COMECO_MAX = 70


class Erro(Exception):
    """Falha de uso ou de dado: vai para o stderr, com saída 1."""


def normaliza(texto):
    return " ".join(texto.lower().split())


def chave_de(texto, lacuna=None):
    """12 hex do sha256 do texto normalizado; no card C, o texto leva `#<n>` no fim."""
    base = normaliza(texto) + (f"#{lacuna}" if lacuna else "")
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:12]


def comeco(pergunta):
    """O começo da pergunta que vai para a linha do estado: sem `::`, em uma linha."""
    texto = " ".join(pergunta.split())
    texto = re.sub(r":{2,}", ":", texto)
    return texto[:COMECO_MAX].rstrip()


def inicio_do_corpo(linhas):
    """Índice da primeira linha depois do frontmatter (0 se não há)."""
    if linhas and linhas[0].strip() == "---":
        for i in range(1, len(linhas)):
            if linhas[i].strip() == "---":
                return i + 1
    return 0


def data_iso(texto):
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise Erro(f"data inválida: {texto!r} (esperado AAAA-MM-DD)")


def ler_texto(caminho):
    try:
        return Path(caminho).read_text(encoding="utf-8")
    except OSError as e:
        raise Erro(f"não consegui ler {caminho}: {e.strerror or e}")


# --- cards -----------------------------------------------------------------


def cards_do_arquivo(caminho):
    """Os cards de uma nota, lidos como o count_cards.py os conta. Devolve (cards, avisos)."""
    path = Path(caminho)
    linhas = ler_texto(path).splitlines()
    nota = path.stem
    cards, avisos = [], []
    atual = None

    def fecha():
        nonlocal atual
        if atual is None:
            return
        ln = atual["linha"]
        if atual["tipo"] == "Q":
            pergunta = "\n".join(atual["q"]).strip()
            resposta = "\n".join(atual["a"]).strip()
            if not atual["tem_resposta"]:
                avisos.append(f"{nota} L{ln}: Q: sem A: (não é card)")
            elif not pergunta:
                avisos.append(f"{nota} L{ln}: Q: com pergunta vazia (não é card)")
            else:
                cards.append({"nota": nota, "tipo": "Q", "chave": chave_de(pergunta),
                              "pergunta": pergunta, "resposta": resposta, "linha": ln})
        else:
            corpo = "\n".join(atual["q"])
            lacunas = [m for m in BLANK_RE.finditer(corpo) if m.group(1).strip()]
            if not lacunas:
                avisos.append(f"{nota} L{ln}: C: sem lacunas (0 cards)")
            if "[[" in corpo or re.search(r"\]\(", corpo):
                avisos.append(f"{nota} L{ln}: C: contém wikilink/link markdown, colchetes viram lacunas")
            for n, alvo in enumerate(lacunas, 1):
                partes, pos = [], 0
                for m in BLANK_RE.finditer(corpo):
                    if m.start() == alvo.start():
                        sub = "[...]"
                    elif m.group(1).strip():
                        sub = m.group(1).strip()
                    else:
                        sub = m.group(0)
                    partes += [corpo[pos:m.start()], sub]
                    pos = m.end()
                partes.append(corpo[pos:])
                cards.append({"nota": nota, "tipo": "C", "chave": chave_de(corpo, n),
                              "pergunta": "".join(partes).strip(),
                              "resposta": alvo.group(1).strip(), "linha": ln})
        for extra in atual["q"][1:] + atual["a"]:
            if re.match(r"#{1,6} ", extra):
                avisos.append(f"{nota} L{ln}: card engoliu um heading ({extra[:40]!r}), falta '---'?")
                break
        atual = None

    for idx in range(inicio_do_corpo(linhas), len(linhas)):
        raw, ln = linhas[idx], idx + 1
        if raw.rstrip() == "---":
            fecha()
            continue
        if "::" in raw:
            fecha()
            continue
        if raw.startswith("Q:"):
            fecha()
            atual = {"tipo": "Q", "linha": ln, "q": [raw[2:]], "a": [], "tem_resposta": False, "em_a": False}
            continue
        if raw.startswith("C:"):
            fecha()
            atual = {"tipo": "C", "linha": ln, "q": [raw[2:]], "a": []}
            continue
        if raw.startswith("A:"):
            if atual and atual["tipo"] == "Q":
                atual["tem_resposta"] = bool(raw[2:].strip()) or atual["tem_resposta"]
                atual["em_a"] = True
                atual["a"].append(raw[2:])
            else:
                avisos.append(f"{nota} L{ln}: A: sem Q: antes")
            continue
        if atual is not None:
            if atual["tipo"] == "Q" and atual["em_a"]:
                atual["a"].append(raw)
            else:
                atual["q"].append(raw)
    if atual is not None:
        ln = atual["linha"]
        fecha()
        avisos.append(f"{nota} L{ln}: último card do arquivo sem '---' final")
    return cards, avisos


def coletar_cards(notas):
    """Os cards de todas as notas, na ordem dada, por chave. Pergunta repetida: vale a primeira."""
    vistos, ordem, avisos = {}, [], []
    for nota in notas:
        cards, av = cards_do_arquivo(nota)
        avisos.extend(av)
        for c in cards:
            antes = vistos.get(c["chave"])
            if antes is not None:
                avisos.append(f"pergunta repetida: {c['nota']} L{c['linha']} repete {antes['nota']} "
                              f"L{antes['linha']} (vale a primeira)")
                continue
            vistos[c["chave"]] = c
            ordem.append(c)
    return vistos, ordem, avisos


# --- estado ----------------------------------------------------------------


def ler_estado(caminho):
    """Lê o arquivo de estado. Devolve um dicionário com as linhas, as entradas por chave,
    os erros e os avisos. Arquivo ausente é estado vazio (existe=False)."""
    path = Path(caminho)
    est = {"caminho": path, "existe": path.exists(), "linhas": [], "entradas": {},
           "erros": [], "avisos": []}
    if not est["existe"]:
        return est
    linhas = ler_texto(path).splitlines()
    est["linhas"] = linhas
    corpo = inicio_do_corpo(linhas)
    if corpo == 0:
        est["avisos"].append("sem frontmatter")
    elif not any(l.startswith("id:") for l in linhas[1:corpo - 1]):
        est["avisos"].append("frontmatter sem id")
    for idx in range(corpo, len(linhas)):
        raw, ln = linhas[idx], idx + 1
        if "::" in raw:
            est["erros"].append(f"L{ln}: linha com '::' viraria card no repeater")
            continue
        if raw[:2] in ("Q:", "A:", "C:"):
            est["erros"].append(f"L{ln}: linha começando com {raw[:2]!r} viraria card no repeater")
            continue
        if not raw.strip() or raw.startswith("#"):
            continue
        m = ENTRY_RE.match(raw.rstrip())
        if not m:
            est["erros"].append(f"L{ln}: linha fora do formato: {raw.strip()[:60]}")
            continue
        e = m.groupdict()
        e["intervalo"] = int(e["intervalo"])
        e["idx"], e["linha"] = idx, ln
        try:
            e["vence_d"] = date.fromisoformat(e["vence"])
            e["data_d"] = date.fromisoformat(e["data"])
        except ValueError:
            est["erros"].append(f"L{ln}: data inválida na linha de {e['chave']}")
            continue
        if e["intervalo"] < 1:
            est["erros"].append(f"L{ln}: intervalo menor que 1 na linha de {e['chave']}")
            continue
        if e["vence_d"] != e["data_d"] + timedelta(days=e["intervalo"]):
            est["avisos"].append(f"L{ln}: vence {e['vence']} difere de {e['data']} + {e['intervalo']} dia(s)")
        if e["chave"] in est["entradas"]:
            est["erros"].append(f"L{ln}: chave {e['chave']} repetida (L{est['entradas'][e['chave']]['linha']})")
            continue
        est["entradas"][e["chave"]] = e
    return est


def exige_estado_valido(est):
    if est["erros"]:
        raise Erro(f"estado inválido ({est['caminho']}); rode `conferir`:\n  " + "\n  ".join(est["erros"]))


def formata(chave, nota, intervalo, vence, resultado, data, pergunta):
    return (f"- `{chave}` — {nota} — intervalo {intervalo} — vence {vence} — "
            f"{resultado}, {data} — {comeco(pergunta)}")


def orfaos_de(est, cards):
    return [{"chave": e["chave"], "nota": e["nota"], "intervalo": e["intervalo"],
             "vence": e["vence"], "pergunta": e["resto"]}
            for e in est["entradas"].values() if e["chave"] not in cards]


def escreve_atomico(caminho, texto):
    path = Path(caminho)
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    except OSError as e:
        raise Erro(f"não consegui gravar em {path.parent}: {e.strerror or e}")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, path.stat().st_mode & 0o7777 if path.exists() else 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --- subcomandos -----------------------------------------------------------


def cmd_vencidos(args):
    hoje = data_iso(args.hoje)
    cards, ordem, avisos = coletar_cards(args.notas)
    est = ler_estado(args.estado)
    exige_estado_valido(est)
    avisos = avisos + [f"estado: {a}" for a in est["avisos"]]

    vencidos, novos, em_dia = [], [], []
    for c in ordem:
        e = est["entradas"].get(c["chave"])
        if e is None:
            novos.append(c)
        elif e["vence_d"] <= hoje:
            vencidos.append((e["vence_d"], c, e))
        else:
            em_dia.append(e)
    vencidos.sort(key=lambda t: t[0])  # estável: no empate, a ordem das notas
    futuros = [e["vence_d"] for e in em_dia]

    sel_vencidos = vencidos[:max(args.limite, 0)]
    vagas = max(min(args.novos, args.limite - len(sel_vencidos)), 0)
    rng = random.Random(hoje.isoformat())
    pool = list(novos)
    rng.shuffle(pool)
    sel_novos = pool[:vagas]

    fila = []
    for _, c, e in sel_vencidos:
        fila.append(item(c, "vencido", e))
    for c in sel_novos:
        fila.append(item(c, "novo", None))
    rng.shuffle(fila)

    saida = {
        "hoje": hoje.isoformat(),
        "fila": fila,
        "resumo": {
            "cards": len(ordem), "vencidos": len(vencidos), "novos": len(novos),
            "em_dia": len(em_dia), "orfaos": len(orfaos_de(est, cards)), "na_fila": len(fila),
            "vencidos_na_fila": len(sel_vencidos), "novos_na_fila": len(sel_novos),
            "proximo_vencimento": min(futuros).isoformat() if futuros else None,
        },
        "orfaos": orfaos_de(est, cards),
        "avisos": avisos,
    }
    imprime(saida)
    return 0


def item(c, situacao, e):
    return {"chave": c["chave"], "nota": c["nota"], "tipo": c["tipo"], "pergunta": c["pergunta"],
            "resposta": c["resposta"], "situacao": situacao,
            "intervalo": e["intervalo"] if e else None, "vence": e["vence"] if e else None,
            "ultimo_resultado": e["resultado"] if e else None}


def cmd_gravar(args):
    hoje = data_iso(args.hoje)
    cards, ordem, avisos = coletar_cards(args.notas)
    est = ler_estado(args.estado)
    exige_estado_valido(est)

    problemas, pedidos = [], {}
    for par in args.resultado:
        chave, sep, resultado = par.partition("=")
        if not sep:
            problemas.append(f"{par!r}: esperado CHAVE=RESULTADO")
        elif resultado not in RESULTADOS:
            problemas.append(f"{par!r}: resultado inválido (use {', '.join(RESULTADOS)})")
        elif chave not in cards:
            problemas.append(f"{par!r}: chave desconhecida (não é card das notas dadas)")
        elif chave in pedidos:
            problemas.append(f"{par!r}: chave repetida nos --resultado")
        else:
            pedidos[chave] = resultado
    if problemas:
        raise Erro("nada foi gravado:\n  " + "\n  ".join(problemas))

    linhas = list(est["linhas"])
    if not est["existe"]:
        pasta = Path(args.estado).resolve().parent.name
        linhas = ["---", f"id: {pasta}-revisao", "aliases: []", "tags: []", "---", "", "# Revisão"]
    ultimo = max((e["idx"] for e in est["entradas"].values()), default=None)
    novas, gravados = [], []
    for chave, resultado in pedidos.items():
        c, antes = cards[chave], est["entradas"].get(chave)
        if antes is None:
            intervalo = 1
        else:
            intervalo = {"acerto": antes["intervalo"] * 2, "hesitacao": antes["intervalo"], "erro": 1}[resultado]
        vence = (hoje + timedelta(days=intervalo)).isoformat()
        linha = formata(chave, c["nota"], intervalo, vence, resultado, hoje.isoformat(), c["pergunta"])
        if antes is None:
            novas.append(linha)
        else:
            linhas[antes["idx"]] = linha
        gravados.append({"chave": chave, "nota": c["nota"], "resultado": resultado,
                         "situacao": "novo" if antes is None else "vencido" if antes["vence_d"] <= hoje else "em_dia",
                         "intervalo": intervalo, "vence": vence})
    if novas:
        if ultimo is None:
            if linhas and linhas[-1].strip():
                linhas.append("")
            linhas.extend(novas)
        else:
            linhas[ultimo + 1:ultimo + 1] = novas
    escreve_atomico(args.estado, "\n".join(linhas) + "\n")

    imprime({"arquivo": str(args.estado), "hoje": hoje.isoformat(), "gravados": gravados,
             "orfaos": orfaos_de(ler_estado(args.estado), cards), "avisos": avisos})
    return 0


def cmd_conferir(args):
    cards, _, avisos = coletar_cards(args.notas)
    est = ler_estado(args.estado)
    erros = list(est["erros"])
    if not est["existe"]:
        erros.append(f"{args.estado} não existe")
    orfaos = orfaos_de(est, cards)
    avisos = avisos + est["avisos"]
    if orfaos:
        avisos.append(f"{len(orfaos)} linha(s) órfã(s): o card mudou ou saiu das notas; ficam no arquivo")
    imprime({"ok": not erros, "erros": erros, "avisos": avisos, "orfaos": orfaos,
             "linhas": len(est["entradas"])})
    return 0 if not erros else 1


def imprime(obj):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def parser():
    ap = argparse.ArgumentParser(description="Estado da revisão de cards (modo revisar da socratico).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    hoje = date.today().isoformat

    def comum(p):
        p.add_argument("--estado", required=True, help="arquivo revisao.md (pode não existir)")
        p.add_argument("notas", nargs="+", help="notas de capítulo com os cards")

    p = sub.add_parser("vencidos", help="fila do dia, em JSON")
    comum(p)
    p.add_argument("--hoje", default=hoje())
    p.add_argument("--novos", type=int, default=6, help="máximo de cards novos na fila")
    p.add_argument("--limite", type=int, default=12, help="máximo de cards na fila")
    p.set_defaults(fn=cmd_vencidos)

    p = sub.add_parser("gravar", help="aplica os resultados e reescreve o estado")
    comum(p)
    p.add_argument("--hoje", default=hoje())
    p.add_argument("--resultado", action="append", default=[], metavar="CHAVE=RESULTADO",
                   help="acerto, hesitacao ou erro; repita a opção por card")
    p.set_defaults(fn=cmd_gravar)

    p = sub.add_parser("conferir", help="valida o arquivo de estado; sai 1 se inválido")
    comum(p)
    p.set_defaults(fn=cmd_conferir)
    return ap


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    if args.cmd == "gravar" and not args.resultado:
        print("revisar.py: gravar pede ao menos um --resultado", file=sys.stderr)
        return 1
    try:
        return args.fn(args)
    except Erro as e:
        print(f"revisar.py: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
