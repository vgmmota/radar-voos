#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
radar_voos.py -- Radar de Precos de Passagens Aereas
====================================================

CASO REAL CONFIGURADO:
  Origem:  Navegantes (NVT), Santa Catarina
  Destino: Rio de Janeiro (GIG - Galeao / SDU - Santos Dumont)
  Mes:     Maio (qualquer data de ida e volta dentro do mes)
  Alerta:  ida + volta por MENOS de R$ 700

PROBLEMA QUE RESOLVE:
  Voce precisa viajar mas nao tem tempo de ficar olhando preco de passagem
  todo dia. Este script busca o voo mais barato, guarda o historico no banco
  e avisa quando o preco cai abaixo do valor que voce definiu.

COMO FUNCIONA:
  1. Busca voos na API da Amadeus (gratuita, com limite mensal generoso).
  2. Pega o MENOR preco de ida+volta para o mes.
  3. Salva no historico (SQLite) para voce ver a tendencia.
  4. Se o preco <= limite configurado, emite ALERTA (console + Telegram opcional).
  5. Roda em loop (ex.: 1 vez por hora) para voce nunca perder uma promocao.

DEPENDENCIA EXTERNA:
  Apenas a API da Amadeus. ELA EH GRATUITA (tier de teste):
    1. Acesse https://developers.amadeus.com/
    2. Crie uma conta gratis.
    3. Crie um app (Self-Service) e copie API Key + API Secret.
    4. Cole no bloco AMADEUS abaixo.
  Se deixar em branco, o script roda em MODO DEMO com precos simulados.

SEM DEPENDENCIAS DE BIBLIOTECA: usa so a biblioteca padrao do Python 3.8+.

USO:
  python radar_voos.py --demo        # roda offline, com precos simulados
  python radar_voos.py --once        # busca 1 vez de verdade na Amadeus
  python radar_voos.py --loop 3600   # busca a cada 1 hora (3600 segundos)
"""

import argparse
import csv
import json
import os
import random
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# =============================================================================
# 1. CONFIGURACAO  --  AJUSTE AQUI SUA BUSCA
# =============================================================================
ORIGEM    = "NVT"       # Navegantes, SC
DESTINOS  = ["GIG", "SDU"]   # Rio: Galeao e Santos Dumont (verifica os dois)
MES_VIAGEM = 5           # 5 = Maio
ANO_VIAGEM = 2026
DURACAO_VOLTA_DIAS = (5, 15)  # volta entre 5 e 15 dias depois da ida

# Alerta quando o preco TOTAL (ida + volta) for menor ou igual a isto.
LIMITE_PRECO_REAIS = 700.0

# Converte o valor retornado pela Amadeus (USD) para reais.
# Atualize este valor de tempos em tempos, ou deixe 1 para testar.
TAXA_DOLAR = 5.70

# -----------------------------------------------------------------------------
# AMADEUS API  --  deixe em branco para usar o MODO DEMO
# -----------------------------------------------------------------------------
AMADEUS_API_KEY    = ""   # cole sua API Key aqui
AMADEUS_API_SECRET = ""   # cole sua API Secret aqui
AMADEUS_URL_TOKEN  = "https://test.api.amadeus.com/v1/security/oauth2/token"
AMADEUS_URL_VOOS   = "https://test.api.amadeus.com/v2/shopping/flight-offers"

# -----------------------------------------------------------------------------
# NOTIFICACAO TELEGRAM (opcional)
# -----------------------------------------------------------------------------
TELEGRAM_TOKEN   = ""   # ex.: "123456:ABC..."
TELEGRAM_CHAT_ID = ""   # ex.: "987654321"

# Arquivos locais.
DB_PATH  = "radar_voos.db"
CSV_PATH = "historico_voos.csv"

# =============================================================================
# 2. MODELO DE DADOS
# =============================================================================
@dataclass
class Oferta:
    origem: str
    destino: str
    data_ida: str
    data_volta: str
    moeda: str
    preco_total: float
    preco_reais: float
    cias: list
    url_busca: str

    def resumo(self) -> str:
        cias = ", ".join(dict.fromkeys(self.cias)) or "varias"
        return (
            f"{self.origem} -> {self.destino} | "
            f"ida {self.data_ida} | volta {self.data_volta} | "
            f"R$ {self.preco_reais:.2f} ({self.moeda} {self.preco_total:.2f}) | "
            f"{cias}"
        )


# =============================================================================
# 3. BANCO DE HISTORICO
# =============================================================================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS historico (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            coletado_em TEXT NOT NULL,
            origem TEXT NOT NULL,
            destino TEXT NOT NULL,
            data_ida TEXT,
            data_volta TEXT,
            preco_reais REAL,
            moeda TEXT,
            preco_total REAL,
            cias TEXT,
            dentro_limite INTEGER
        )
    """)
    conn.commit()
    return conn

def salvar_historico(conn, oferta, dentro_limite: bool):
    conn.execute(
        """INSERT INTO historico
           (coletado_em, origem, destino, data_ida, data_volta,
            preco_reais, moeda, preco_total, cias, dentro_limite)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            oferta.origem, oferta.destino,
            oferta.data_ida, oferta.data_volta,
            round(oferta.preco_reais, 2), oferta.moeda,
            round(oferta.preco_total, 2),
            "|".join(oferta.cias),
            1 if dentro_limite else 0,
        ),
    )
    conn.commit()

def salvar_csv(oferta, dentro_limite):
    existe = os.path.exists(CSV_PATH)
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not existe:
            w.writerow(["coletado_em", "origem", "destino", "data_ida",
                        "data_volta", "preco_reais", "moeda", "preco_total",
                        "cias", "dentro_limite"])
        w.writerow([
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            oferta.origem, oferta.destino, oferta.data_ida, oferta.data_volta,
            round(oferta.preco_reais, 2), oferta.moeda,
            round(oferta.preco_total, 2), "|".join(oferta.cias),
            "SIM" if dentro_limite else "nao",
        ])

def ultimo_preco(conn, origem, destino):
    """Retorna o ultimo preco registrado para comparacao."""
    cur = conn.execute(
        "SELECT preco_reais FROM historico WHERE origem=? AND destino=? "
        "ORDER BY id DESC LIMIT 1", (origem, destino)
    )
    row = cur.fetchone()
    return row[0] if row else None


# =============================================================================
# 4. AMADEUS API (fonte real)
# =============================================================================
def amadeus_token():
    """Obtem token de acesso da Amadeus (valido por ~30 min)."""
    data = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": AMADEUS_API_KEY,
        "client_secret": AMADEUS_API_SECRET,
    }).encode()
    req = urllib.request.Request(AMADEUS_URL_TOKEN, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["access_token"]

def amadeus_buscar(origem, destino, data_ida, data_volta) -> list:
    """Busca ofertas de voo na Amadeus e retorna lista de Oferta."""
    ofertas = []
    params = {
        "originLocationCode": origem,
        "destinationLocationCode": destino,
        "departureDate": data_ida,
        "returnDate": data_volta,
        "adults": "1",
        "max": "50",
        "currencyCode": "USD",
    }
    url = AMADEUS_URL_VOOS + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {amadeus_token()}",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=40) as r:
        dados = json.loads(r.read())

    for oferta in dados.get("data", []):
        itinerarios = oferta.get("itineraries", [])
        cias = []
        for seg in itinerarios[0].get("segments", []):
            cias.append(seg.get("carrierCode", ""))
        preco = float(oferta["price"]["grandTotal"])
        ofertas.append(Oferta(
            origem=origem,
            destino=destino,
            data_ida=data_ida,
            data_volta=data_volta,
            moeda="USD",
            preco_total=preco,
            preco_reais=preco * TAXA_DOLAR,
            cias=cias,
            url_busca="",
        ))
    return ofertas


# =============================================================================
# 5. MODO DEMO (sem API key) -- precos simulados para testar a logica
# =============================================================================
def demo_buscar(origem, destino) -> list:
    """Simula a busca com precos proximos da realidade (NVT->GIG).

    A cada chamada, um 'fator de mercado' desloca todos os precos, imitando
    a oscilacao real das passagens ao longo dos dias. Assim o grafico do
    dashboard mostra uma curva de verdade, e nao uma linha reta.
    """
    base_mercado = 620.0 + random.uniform(-90, 210)
    ofertas = []
    for i in range(6):
        # ida em dias aleatorios do mes, volta 5-12 dias depois
        dia_ida = random.randint(1, 20)
        dia_volta = min(dia_ida + random.randint(5, 12), 28)
        variacao = random.uniform(-40, 70)  # diferenca entre as ofertas do dia
        preco_reais = base_mercado + variacao
        preco_usd = preco_reais / TAXA_DOLAR
        ofertas.append(Oferta(
            origem=origem,
            destino=destino,
            data_ida=f"{ANO_VIAGEM}-{MES_VIAGEM:02d}-{dia_ida:02d}",
            data_volta=f"{ANO_VIAGEM}-{MES_VIAGEM:02d}-{dia_volta:02d}",
            moeda="USD",
            preco_total=round(preco_usd, 2),
            preco_reais=round(preco_reais, 2),
            cias=random.choice([["G3", "G3"], ["AD", "AD"], ["LA", "LA"],
                                ["G3", "AD"]]),
            url_busca="",
        ))
    return ofertas


# =============================================================================
# 6. LOGICA PRINCIPAL
# =============================================================================
def datas_possiveis():
    """Gera pares (ida, volta) dentro do mes configurado."""
    inicio = datetime(ANO_VIAGEM, MES_VIAGEM, 1)
    if MES_VIAGEM == 12:
        fim = datetime(ANO_VIAGEM + 1, 1, 1)
    else:
        fim = datetime(ANO_VIAGEM, MES_VIAGEM + 1, 1)
    pares = []
    dia = inicio
    while dia < fim:
        for dur in range(DURACAO_VOLTA_DIAS[0], DURACAO_VOLTA_DIAS[1] + 1):
            volta = dia + timedelta(days=dur)
            if volta < fim:
                pares.append((
                    dia.strftime("%Y-%m-%d"),
                    volta.strftime("%Y-%m-%d"),
                ))
        dia += timedelta(days=1)
    return pares

def buscar_melhor(demo=False) -> list:
    """Busca todos os destinos e retorna a lista de todas as ofertas encontradas."""
    todas = []
    pares = datas_possiveis()
    # Para nao bombardear a API, pegamos uma amostra das datas.
    amostra = pares[::3]  # 1 a cada 3 datas (~10 buscas)

    for destino in DESTINOS:
        for data_ida, data_volta in amostra:
            try:
                if demo:
                    ofertas = demo_buscar(ORIGEM, destino)
                else:
                    ofertas = amadeus_buscar(ORIGEM, destino, data_ida, data_volta)
                todas.extend(ofertas)
            except Exception as e:
                print(f"  [aviso] {ORIGEM}->{destino} {data_ida}/{data_volta}: {e}")
    return todas

def telegram_descobrir_chat_id():
    """Descobre o chat_id procurando mensagens recentes enviadas ao bot.

    COMO USAR:
      1. Crie o bot no Telegram (fale com @BotFather e mande /newbot).
      2. Cole o token em TELEGRAM_TOKEN no topo deste arquivo.
      3. Abra uma conversa com o SEU bot e mande qualquer mensagem (ex.: oi).
      4. Rode:  python radar_voos.py --telegram
      5. O chat_id aparecera na tela; cole-o em TELEGRAM_CHAT_ID.
    """
    if not TELEGRAM_TOKEN:
        print("[erro] Preencha TELEGRAM_TOKEN no topo do arquivo antes.")
        return None
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            dados = json.loads(r.read())
    except Exception as e:
        print(f"[erro] Nao foi possivel consultar o Telegram: {e}")
        return None

    resultados = dados.get("result", [])
    if not resultados:
        print("[aviso] Nenhuma mensagem encontrada.")
        print("  -> Abra o Telegram, converse com o seu bot e mande uma mensagem")
        print("     qualquer (ex.: oi). Depois rode este comando de novo.")
        return None

    print(f"[ok] {len(resultados)} atualizacao(oes) encontrada(s). chat_id(s):")
    ids = []
    for item in resultados:
        msg = item.get("message") or item.get("edited_message") or {}
        chat = msg.get("chat", {})
        cid = chat.get("id")
        nome = chat.get("first_name") or chat.get("title") or "?"
        if cid and cid not in ids:
            ids.append(cid)
            print(f"  chat_id = {cid}   (nome: {nome})")
    if ids:
        print(f"\n  >> Cole no topo do arquivo:  TELEGRAM_CHAT_ID = \"{ids[-1]}\"")
    return ids[-1] if ids else None

def alerta_telegram(mensagem):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mensagem,
        "parse_mode": "HTML",
    }).encode()
    try:
        req = urllib.request.Request(url, data=data, method="POST")
        urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        print(f"  [aviso] nao foi possivel enviar Telegram: {e}")

def rodar(demo=False):
    conn = init_db()
    modo = "DEMO" if demo else "REAL"
    print(f"\n{'='*70}")
    print(f"  RADAR DE VOOS [{modo}]  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  Rota: {ORIGEM} -> {', '.join(DESTINOS)} | "
          f"Mes: {MES_VIAGEM:02d}/{ANO_VIAGEM}")
    print(f"  Limite de alerta: R$ {LIMITE_PRECO_REAIS:.2f}")
    print(f"{'='*70}\n")

    print("[1/3] Buscando ofertas...")
    todas = buscar_melhor(demo=demo)
    if not todas:
        print("  Nenhuma oferta encontrada.")
        conn.close()
        return

    # Pega a mais barata
    todas.sort(key=lambda o: o.preco_reais)
    mais_barata = todas[0]

    print(f"\n[2/3] Menor preco encontrado:")
    print(f"  >> {mais_barata.resumo()}")

    # Compara com o ultimo historico
    ultimo = ultimo_preco(conn, mais_barata.origem, mais_barata.destino)
    if ultimo is not None:
        diff = mais_barata.preco_reais - ultimo
        seta = "▲" if diff > 0 else ("▼" if diff < 0 else "=")
        print(f"  (ultimo preco: R$ {ultimo:.2f} | variacao: {seta} R$ {abs(diff):.2f})")

    # Salva no historico
    dentro_limite = mais_barata.preco_reais <= LIMITE_PRECO_REAIS
    salvar_historico(conn, mais_barata, dentro_limite)
    salvar_csv(mais_barata, dentro_limite)

    print(f"\n[3/3] Verificando alerta (limite R$ {LIMITE_PRECO_REAIS:.2f})...")
    if dentro_limite:
        msg = (
            f"✈️ PASSAGEM BARATA ENCONTRADA!\n\n"
            f"{mais_barata.resumo()}\n\n"
            f"Corra para reservar: https://www.google.com/travel/flights"
            f"?q=flights+{ORIGEM}+to+{mais_barata.destino}"
        )
        print("\n" + "!" * 70)
        print("  >>> ALERTA: PRECO ABAIXO DO LIMITE! <<<")
        print("!" * 70)
        print(msg)
        alerta_telegram(msg)
    else:
        print(f"  Preco ainda acima do limite (R$ {LIMITE_PRECO_REAIS:.2f}). "
              f"Falta R$ {mais_barata.preco_reais - LIMITE_PRECO_REAIS:.2f}.")

    conn.close()
    print(f"\n[ok] Historico salvo em '{DB_PATH}' e '{CSV_PATH}'.")
    return mais_barata


# =============================================================================
# 7. CLI
# =============================================================================
def main():
    p = argparse.ArgumentParser(description="Radar de precos de passagens aereas")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--demo", action="store_true",
                   help="roda com precos simulados (sem API key)")
    g.add_argument("--once", action="store_true",
                   help="faz uma unica busca real")
    g.add_argument("--loop", type=int, metavar="SEGUNDOS",
                   help="busca em loop a cada N segundos (ex.: 3600 = 1 hora)")
    g.add_argument("--telegram", action="store_true",
                   help="descobre seu chat_id e envia uma mensagem de teste")
    args = p.parse_args()

    # Comando auxiliar: configurar o Telegram
    if args.telegram:
        cid = telegram_descobrir_chat_id()
        if cid:
            print("\n[teste] Enviando mensagem ao seu Telegram...")
            global TELEGRAM_CHAT_ID
            TELEGRAM_CHAT_ID = str(cid)
            alerta_telegram("Teste do Radar de Voos: funcionou! "
                            "Agora voce recebera alertas aqui quando "
                            "achar passagem abaixo do limite.")
            print("[ok] Se a mensagem chegou no Telegram, esta tudo certo!")
        return

    demo = args.demo or (not AMADEUS_API_KEY and not args.once)

    if not AMADEUS_API_KEY and not demo:
        print("[erro] Preencha AMADEUS_API_KEY e AMADEUS_API_SECRET no script,")
        print("       ou use --demo para testar sem chave.")
        sys.exit(1)

    if args.loop:
        while True:
            rodar(demo=demo)
            print(f"\n... proxima busca em {args.loop} segundos (Ctrl+C para parar) ...")
            try:
                time.sleep(args.loop)
            except KeyboardInterrupt:
                print("\nParado.")
                break
    else:
        rodar(demo=demo)

if __name__ == "__main__":
    main()
