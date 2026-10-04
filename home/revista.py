"""Compõe os blocos de uma história no fluxo de uma página de revista."""


def compor_pagina(blocos):
    """Agrupa cada foto lateral com os textos que a seguem.

    Uma foto à esquerda, à direita ou na margem abraça os blocos de texto
    imediatamente seguintes. Citação, intertítulo ou outra foto fecham o grupo.
    """
    visiveis = [bloco for bloco in blocos if _bloco_visivel(bloco)]
    pagina = []
    i = 0
    total = len(visiveis)
    while i < total:
        bloco = visiveis[i]
        if bloco.tipo == bloco.IMAGEM and bloco.posicao in bloco.LATERAIS:
            textos = []
            j = i + 1
            while j < total and visiveis[j].tipo == bloco.TEXTO:
                textos.append(visiveis[j])
                j += 1
            pagina.append({"kind": "lado", "bloco": bloco, "textos": textos, "abrir": False})
            i = j
            continue
        pagina.append({"kind": bloco.tipo, "bloco": bloco, "textos": [], "abrir": False})
        i += 1

    for item in pagina:
        if item["kind"] == "texto" and (item["bloco"].texto or "").strip():
            item["abrir"] = True
            break
        if item["kind"] == "lado":
            if item["textos"] and item["bloco"].posicao == item["bloco"].DIREITA:
                item["abrir"] = True
            break
        if item["kind"] == "imagem":
            break
    return pagina


def _bloco_visivel(bloco):
    if bloco.tipo == bloco.IMAGEM:
        return bool(bloco.imagem)
    return bool((bloco.texto or "").strip())
