---
name: logos
description: Traz o logo de uma tecnologia, serviço ou site (ou o favicon dele) como arquivo local, limpo e em cache, para pôr num diagrama, numa página de Artifact ou num corpo de PR. Use quando for pôr o logo de algo num desses três lugares, ou quando o dono pedir o logo ou o ícone de uma marca.
metadata:
  surfaces: "code"
---

# Logos nos documentos

O comando `logo` entrega o arquivo do logo já limpo (SVG sem script nem referência
externa) e guardado em cache; as opções, os formatos de saída e os códigos de saída
estão em `logo --help`. O pedido é o nome como o dono o diz (`"Docker"`, `"C#"`,
`"Raspberry Pi"`), um host (`grafana.com`) ou uma URL; host e URL caem no favicon que o
próprio site publica quando nenhuma fonte de nome tem a marca.

## Onde o logo vai

- **Diagrama** (skill `diagrama-de-arquitetura`): `logo="Docker"` na peça ou na
  fronteira. O gerador só lê o cache, então rode `logo "Docker"` antes (a mesma
  variante que o diagrama usa); o que faltar ele avisa na saída de erro, com o comando
  que resolve.
- **Página de Artifact**: `logo "Docker" --formato data-uri` no `src` de um `<img>`;
  a página não alcança o cache.
- **Corpo de PR**: `logo "Docker" --formato img`, que dá a tag com o endereço de origem
  (o GitHub não aceita `data:`).

Use `--variante mono` quando o desenho é de uma tinta só; a `cor` é o padrão.

## Quando não acha

Código 1 é "não achei": diga isso ao dono, com o que o comando listou como parecido, e
deixe a peça sem logo. Só um nome exato que ele confirmar vira novo pedido; o parecido
nunca entra no lugar. Código 3 é "não consegui procurar" (rede, fonte fora do ar,
cache sem permissão): relate e tente de novo depois.

## Cuidados de marca

A licença cobre o arquivo, a marca é do dono dela: a ficha (`--formato json`) traz a
licença do conjunto e, quando a fonte as dá, as diretrizes da marca; leia-as antes de
pôr o logo num documento que sai da casa. O logo identifica o produto de que o texto
fala. Cor, proporção e forma ficam como o arquivo as trouxe; para uma tinta só, a
variante `mono`.

## O que o comando não impede

- O host pedido vai ao resolvedor de DNS e, havendo proxy no ambiente, ao proxy.
- Redirecionamento de `https` para `http` é seguido.
- Um arquivo do cache aberto direto no navegador não é o uso previsto: os usos são `<img>` (data URI ou arquivo)
  e o selo do diagrama, onde nada é buscado nem executado.
