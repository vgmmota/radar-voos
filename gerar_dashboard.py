#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gerar_dashboard.py -- Gera o dashboard HTML (Tailwind) a partir do banco.

O que faz:
  1. Le o historico de precos do banco 'radar_voos.db' (gravado pelo radar_voos.py).
  2. Monta uma pagina HTML com Tailwind CSS (via CDN) contendo:
       - cards de resumo (menor preco, limite, ultima verificacao, total);
       - grafico de evolucao do preco (desenhado em Canvas, sem bibliotecas);
       - tabela com todo o historico.
  3. Salva tudo em 'dashboard.html'.

Como usar:
  python gerar_dashboard.py            # usa radar_voos.db
  python gerar_dashboard.py --abrir    # gera e abre no navegador

IMPORTANTE: este script NAO coleta dados. Ele apenas EXIBE o que o
radar_voos.py ja gravou. Rode o radar primeiro (--demo ou --once) para
ter dados no banco.
"""

import argparse
import json
import os
import sqlite3
import sys
import webbrowser
from datetime import datetime

# Puxa a configuracao direto do radar (rota, destinos, limite).
try:
    import radar_voos as rv
    DB_PATH = rv.DB_PATH
    LIMITE = rv.LIMITE_PRECO_REAIS
    ORIGEM = rv.ORIGEM
    DESTINOS = rv.DESTINOS
except Exception:
    DB_PATH, LIMITE, ORIGEM, DESTINOS = "radar_voos.db", 700.0, "NVT", ["GIG", "SDU"]

SAIDA = "dashboard.html"


# =============================================================================
# 1. LER O BANCO
# =============================================================================
def ler_historico():
    """Retorna a lista de registros do historico, do mais antigo ao mais novo."""
    if not os.path.exists(DB_PATH):
        return []
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(
            "SELECT coletado_em, origem, destino, data_ida, data_volta, "
            "preco_reais, moeda, preco_total, cias, dentro_limite "
            "FROM historico ORDER BY id ASC"
        )
        return [dict(r) for r in cur.fetchall()]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def formatar_momento(iso_str):
    """Converte '2026-05-10T13:20:00+00:00' em '10/05 13:20'."""
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%d/%m %H:%M")
    except Exception:
        return iso_str


def montar_dados(registros):
    """Prepara os dados que o JavaScript vai consumir."""
    dados = []
    for r in registros:
        dados.append({
            "t": formatar_momento(r["coletado_em"]),
            "p": round(r["preco_reais"] or 0, 2),
            "rota": f'{r["origem"]} \u2192 {r["destino"]}',
            "origem": r["origem"],
            "destino": r["destino"],
            "ida": r["data_ida"],
            "volta": r["data_volta"],
            "cias": (r["cias"] or "").replace("|", ", "),
            "ok": bool(r["dentro_limite"]),
        })
    return dados


# =============================================================================
# 2. TEMPLATE HTML (Tailwind + Canvas, sem bibliotecas extras)
# =============================================================================
HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Radar de Voos &mdash; Monitor de Passagens</title>
  <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-slate-950 text-slate-100 min-h-screen">

  <div class="max-w-5xl mx-auto px-6 py-10">

    <!-- Cabeçalho -->
    <header class="mb-8 flex items-start justify-between flex-wrap gap-4">
      <div>
        <h1 class="text-3xl font-bold tracking-tight">Radar de Voos</h1>
        <p class="text-slate-400 mt-1">
          <span class="font-mono">__ORIGEM__</span>
          <span class="mx-2 text-slate-600">&rarr;</span>
          <span class="font-mono">__DESTINOS__</span>
          <span class="ml-3 text-slate-500">&middot; monitoramento de preços</span>
        </p>
      </div>
      <span id="badge" class="text-sm px-3 py-1.5 rounded-full border"></span>
    </header>

    <!-- Cards de resumo -->
    <section class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
      <div class="bg-slate-900 rounded-2xl p-5 border border-slate-800">
        <p class="text-slate-400 text-sm">Menor preço atual</p>
        <p id="card-menor" class="text-2xl font-bold text-emerald-400 mt-1">--</p>
      </div>
      <div class="bg-slate-900 rounded-2xl p-5 border border-slate-800">
        <p class="text-slate-400 text-sm">Limite de alerta</p>
        <p class="text-2xl font-bold mt-1">R$ __LIMITE_FMT__</p>
      </div>
      <div class="bg-slate-900 rounded-2xl p-5 border border-slate-800">
        <p class="text-slate-400 text-sm">Última verificação</p>
        <p id="card-ultima" class="text-2xl font-bold mt-1">--</p>
      </div>
      <div class="bg-slate-900 rounded-2xl p-5 border border-slate-800">
        <p class="text-slate-400 text-sm">Verificações registradas</p>
        <p id="card-total" class="text-2xl font-bold mt-1">0</p>
      </div>
    </section>

    <!-- Gráfico -->
    <section class="bg-slate-900 rounded-2xl p-6 border border-slate-800 mb-8">
      <h2 class="font-semibold mb-1">Evolução do preço</h2>
      <p class="text-slate-500 text-sm mb-4">
        Preço mais barato encontrado em cada verificação (linha tracejada = seu limite).
      </p>
      <canvas id="grafico"></canvas>
      <p id="sem-dados" class="hidden text-slate-500 text-sm py-16 text-center">
        Ainda não há dados. Rode <span class="font-mono text-slate-300">python radar_voos.py --demo</span>
        e depois gere o dashboard novamente.
      </p>
    </section>

    <!-- Tabela -->
    <section class="bg-slate-900 rounded-2xl border border-slate-800 overflow-hidden">
      <div class="px-6 py-4 border-b border-slate-800">
        <h2 class="font-semibold">Histórico de verificações</h2>
      </div>
      <div class="overflow-x-auto">
        <table class="w-full text-sm">
          <thead class="bg-slate-800/50 text-slate-400">
            <tr>
              <th class="text-left px-5 py-3 font-medium">Verificado em</th>
              <th class="text-left px-5 py-3 font-medium">Rota</th>
              <th class="text-left px-5 py-3 font-medium">Ida</th>
              <th class="text-left px-5 py-3 font-medium">Volta</th>
              <th class="text-left px-5 py-3 font-medium">Cias</th>
              <th class="text-right px-5 py-3 font-medium">Preço</th>
              <th class="text-right px-5 py-3 font-medium">Status</th>
            </tr>
          </thead>
          <tbody id="linhas" class="divide-y divide-slate-800"></tbody>
        </table>
      </div>
    </section>

    <!-- Rodapé -->
    <footer class="mt-10 pt-6 border-t border-slate-800 flex flex-col sm:flex-row items-center justify-between gap-3 text-slate-500 text-xs">
      <span>Radar de Voos &mdash; monitor de passagens aéreas em Python &middot; dados de demonstração</span>
      <a href="https://github.com/vgmmota" class="hover:text-slate-300 transition">github.com/vgmmota</a>
    </footer>

  </div>

  <script>
    // Dados injetados pelo Python:
    const DADOS = __DADOS_JSON__;
    const LIMITE = __LIMITE__;

    // ---------- Cards ----------
    const fmt = (v) => "R$ " + v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const ultimo = DADOS.length ? DADOS[DADOS.length - 1] : null;

    document.getElementById("card-total").textContent = DADOS.length;
    if (ultimo) {
      document.getElementById("card-menor").textContent = fmt(ultimo.p);
      document.getElementById("card-ultima").textContent = ultimo.t;
      const badge = document.getElementById("badge");
      if (ultimo.ok) {
        badge.textContent = "Abaixo do limite";
        badge.className = "text-sm px-3 py-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/10 text-emerald-300";
      } else {
        badge.textContent = "Acima do limite";
        badge.className = "text-sm px-3 py-1.5 rounded-full border border-amber-500/40 bg-amber-500/10 text-amber-300";
      }
    } else {
      const badge = document.getElementById("badge");
      badge.textContent = "Sem dados";
      badge.className = "text-sm px-3 py-1.5 rounded-full border border-slate-700 bg-slate-800 text-slate-400";
    }

    // ---------- Tabela ----------
    const tbody = document.getElementById("linhas");
    [...DADOS].reverse().forEach((d) => {
      const tr = document.createElement("tr");
      tr.className = "hover:bg-slate-800/30";
      const statusOk = '<span class="text-emerald-400">abaixo</span>';
      const statusNao = '<span class="text-slate-400">acima</span>';
      tr.innerHTML =
        '<td class="px-5 py-3 text-slate-300">' + d.t + "</td>" +
        '<td class="px-5 py-3 font-mono text-slate-200">' + d.rota + "</td>" +
        '<td class="px-5 py-3 text-slate-400">' + (d.ida || "-") + "</td>" +
        '<td class="px-5 py-3 text-slate-400">' + (d.volta || "-") + "</td>" +
        '<td class="px-5 py-3 text-slate-400">' + (d.cias || "-") + "</td>" +
        '<td class="px-5 py-3 text-right font-semibold">' + fmt(d.p) + "</td>" +
        '<td class="px-5 py-3 text-right">' + (d.ok ? statusOk : statusNao) + "</td>";
      tbody.appendChild(tr);
    });

    // ---------- Gráfico (Canvas puro) ----------
    const canvas = document.getElementById("grafico");
    const ctx = canvas.getContext("2d");

    function desenhar() {
      if (!DADOS.length) {
        canvas.style.display = "none";
        document.getElementById("sem-dados").classList.remove("hidden");
        return;
      }
      const dpr = window.devicePixelRatio || 1;
      const largura = canvas.parentElement.clientWidth;
      const altura = 280;
      canvas.style.width = "100%";
      canvas.style.height = altura + "px";
      canvas.width = largura * dpr;
      canvas.height = altura * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, largura, altura);

      const pad = { top: 20, right: 20, bottom: 42, left: 78 };
      const w = largura - pad.left - pad.right;
      const h = altura - pad.top - pad.bottom;

      const precos = DADOS.map((d) => d.p);
      let min = Math.min(...precos, LIMITE);
      let max = Math.max(...precos, LIMITE);
      const folga = (max - min) * 0.15 || 50;
      min -= folga; max += folga;

      const x = (i) => pad.left + (DADOS.length === 1 ? w / 2 : (i / (DADOS.length - 1)) * w);
      const y = (v) => pad.top + h - ((v - min) / (max - min)) * h;

      // Grade + rotulos do eixo Y
      ctx.font = "12px system-ui, sans-serif";
      ctx.textBaseline = "middle";
      for (let s = 0; s <= 4; s++) {
        const v = min + (max - min) * (s / 4);
        const yy = y(v);
        ctx.strokeStyle = "rgba(148,163,184,0.12)";
        ctx.beginPath(); ctx.moveTo(pad.left, yy); ctx.lineTo(pad.left + w, yy); ctx.stroke();
        ctx.fillStyle = "rgba(148,163,184,0.85)";
        ctx.textAlign = "right";
        ctx.fillText("R$ " + Math.round(v), pad.left - 8, yy);
      }

      // Linha do limite (tracejada)
      const yl = y(LIMITE);
      ctx.save();
      ctx.setLineDash([6, 6]);
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(pad.left, yl); ctx.lineTo(pad.left + w, yl); ctx.stroke();
      ctx.restore();
      ctx.fillStyle = "#f59e0b";
      ctx.textAlign = "left";
      ctx.fillText("limite R$ " + Math.round(LIMITE), pad.left + 6, yl - 10);

      // Area preenchida sob a linha
      const grad = ctx.createLinearGradient(0, pad.top, 0, pad.top + h);
      grad.addColorStop(0, "rgba(16,185,129,0.25)");
      grad.addColorStop(1, "rgba(16,185,129,0)");
      ctx.beginPath();
      DADOS.forEach((d, i) => { const xx = x(i), yy = y(d.p); i ? ctx.lineTo(xx, yy) : ctx.moveTo(xx, yy); });
      ctx.lineTo(x(DADOS.length - 1), pad.top + h);
      ctx.lineTo(x(0), pad.top + h);
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();

      // Linha do preco
      ctx.beginPath();
      DADOS.forEach((d, i) => { const xx = x(i), yy = y(d.p); i ? ctx.lineTo(xx, yy) : ctx.moveTo(xx, yy); });
      ctx.strokeStyle = "#10b981";
      ctx.lineWidth = 2.5;
      ctx.lineJoin = "round";
      ctx.stroke();

      // Pontos + rotulos do eixo X
      ctx.textAlign = "center";
      const salto = Math.ceil(DADOS.length / 6);
      DADOS.forEach((d, i) => {
        const xx = x(i), yy = y(d.p);
        ctx.beginPath();
        ctx.arc(xx, yy, 4, 0, Math.PI * 2);
        ctx.fillStyle = "#10b981";
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 2;
        ctx.stroke();
        if (i % salto === 0 || i === DADOS.length - 1) {
          ctx.fillStyle = "rgba(148,163,184,0.85)";
          ctx.fillText(d.t, xx, altura - 18);
        }
      });
    }

    desenhar();
    window.addEventListener("resize", desenhar);
  </script>
</body>
</html>
"""


# =============================================================================
# 3. GERAR O ARQUIVO
# =============================================================================
def gerar(abrir=False):
    registros = ler_historico()
    dados = montar_dados(registros)

    html = (HTML
            .replace("__DADOS_JSON__", json.dumps(dados, ensure_ascii=False))
            .replace("__LIMITE__", str(LIMITE))
            .replace("__LIMITE_FMT__", f"{LIMITE:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
            .replace("__ORIGEM__", ORIGEM)
            .replace("__DESTINOS__", " / ".join(DESTINOS)))

    with open(SAIDA, "w", encoding="utf-8") as f:
        f.write(html)

    # Copia tambem para 'index.html': e o nome que o GitHub Pages usa como
    # pagina inicial. Assim o mesmo arquivo ja serve para publicar.
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)

    caminho = os.path.abspath(SAIDA)
    print(f"[ok] Dashboard gerado: {caminho}")
    print(f"     {len(dados)} registro(s) exibido(s).")
    print(f"     Copia para publicar: {os.path.abspath('index.html')}")
    if not dados:
        print("     [aviso] Banco sem dados. Rode 'python radar_voos.py --demo' primeiro.")

    if abrir:
        webbrowser.open("file://" + caminho)
    return caminho


def main():
    p = argparse.ArgumentParser(description="Gera o dashboard HTML do Radar de Voos")
    p.add_argument("--abrir", action="store_true", help="abre o dashboard no navegador")
    args = p.parse_args()
    gerar(abrir=args.abrir)


if __name__ == "__main__":
    main()
