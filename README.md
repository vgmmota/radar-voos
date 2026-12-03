# Radar de Voos

Monitor de preços de passagens aéreas feito em Python. O script busca automaticamente
o voo mais barato para uma rota e um mês definidos, guarda o histórico de preços e
**avisa quando o valor cai abaixo de um limite** — no console e no Telegram.

**Demo ao vivo:** https://vgmmota.github.io/radar-voos/

---

## O problema que resolve

Quem precisa viajar não tem tempo de olhar o preço da passagem todo dia, e as
promoções duram poucas horas. Este projeto automatiza essa vigília: verifica o preço
sozinho, guarda o histórico e só te chama quando vale a pena.

## Funcionalidades

- **Busca automática** de preços via API oficial da Amadeus (gratuita)
- **Histórico em SQLite** com exportação para CSV
- **Alerta inteligente** quando o preço fica igual ou abaixo do valor definido
- **Notificação no Telegram** (opcional) para receber o aviso no celular
- **Dashboard em HTML** (Tailwind CSS + Canvas) com gráfico de evolução do preço
- **Modo demonstração** — roda sem chave de API, com preços simulados

## Tecnologias

| Camada | Ferramentas |
|---|---|
| Coleta | Python 3.8+ (somente biblioteca padrão, sem `pip install`) |
| Dados | API Amadeus Self-Service, SQLite, CSV |
| Visual | HTML5, Tailwind CSS, Canvas (JavaScript puro) |
| Notificação | Telegram Bot API |

## Como rodar

```bash
# Teste rápido, sem chave de API (preços simulados):
python radar_voos.py --demo

# Busca real (requer chave da Amadeus):
python radar_voos.py --once

# Monitoramento contínuo a cada 1 hora:
python radar_voos.py --loop 3600

# Gerar e abrir o dashboard:
python gerar_dashboard.py --abrir
```

## Configuração

No topo de `radar_voos.py`, ajuste a rota, o mês e o limite de preço:

```python
ORIGEM    = "NVT"                  # Navegantes, SC
DESTINOS  = ["GIG", "SDU"]         # Rio de Janeiro
MES_VIAGEM = 5                     # maio
LIMITE_PRECO_REAIS = 700.0         # alerta abaixo deste valor
```

Para usar dados reais, crie uma conta gratuita em https://developers.amadeus.com/
e cole a **API Key** e a **API Secret** no arquivo.

## Estrutura do projeto

```
radar-voos/
├ index.html          # dashboard publicado (gerado automaticamente)
├ radar_voos.py       # coleta de preços, histórico e alertas
└ gerar_dashboard.py  # gera o dashboard HTML a partir do banco
```

---

Desenvolvido por **Victor Gabriel Mota Machado**
- GitHub: https://github.com/vgmmota
- Projeto: https://github.com/vgmmota/radar-voos
