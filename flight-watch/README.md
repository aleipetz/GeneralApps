# flight-watch

Monitor de preços de passagens que manda por e-mail um relatório de cada
varredura. Busca atual: **BER ⇄ GRU, econômica, ida e volta**, para o casamento
de sáb 16/01/2027 em São Paulo (às 16h):

- ida qui 7, sex 8 ou sáb 9/jan → volta dom 17 ou seg 18/jan;
- ida qua 13, qui 14, sex 15 ou sáb 16/jan → volta dom 17, seg 18, sex 22, sáb 23 ou dom 24/jan.

Cada itinerário é avaliado (`flightwatch/trip_eval.py`, seção `[trip]` do config):

- **risco:** 🟢 chega antes do dia 16 · ⚠️ chega no dia 16 · ❌ chega depois do casamento (descartado);
- **horas de trabalho perdidas:** expediente 9h–18h de Berlim, seg–sex, inclusive
  trabalhando remoto do Brasil, contando 2h30 antes do voo e 1h30 depois do pouso;
- **fins de semana no Brasil:** sábados e domingos passados lá (9h–18h).

O e-mail mostra primeiro a melhor opção de cada perfil (segura sem folga, segura
com folga, arriscada, mais fins de semana, mais barata), depois a matriz de
preços ida × volta e todas as opções de cada combinação.

## Como funciona

1. **Varredura** (`flightwatch/sweep.py`), 2x por dia no GitHub Actions
   (`.github/workflows/flight-watch.yml`): para cada combinação de datas do
   `config.toml`, busca no Google Flights (biblioteca `faster-flights`) as idas
   mais baratas e, para cada uma, as voltas correspondentes, montando
   itinerários completos com preço total de ida e volta e o horário local de
   saída e chegada de cada trecho, conexões e duração total.
2. **Histórico**: cada busca vira uma linha em `data/cash/AAAA-MM.jsonl`, guardada
   na branch `flight-watch-data` (separada do código).
3. **Detecção** (`flightwatch/detect.py`): referência = mediana dos menores preços
   da mesma cabine e do mesmo formato de viagem, com ida no mesmo mês ±1, coletados nos últimos 30 dias.
   Alerta se o preço está ≥20% abaixo da referência ou abaixo de um teto fixo
   (econômica R$ 4.500, executiva R$ 13.000). Cada oferta é confirmada com uma
   segunda busca, e a mesma data só gera alerta de novo se cair mais 5%.
4. **E-mail** (`flightwatch/notify.py`) pelo Gmail. Com `[report] mode = "digest"` (padrão), cada varredura manda o relatório completo: tabela de todas as datas × cabines, resumo e CSV anexo, com ★ no que está abaixo da média. Com `mode = "alerts"`, só manda quando há oferta. Usa, com os secrets
   `GMAIL_APP_PASSWORD` e `ALERT_EMAIL`. Se metade das buscas falhar, chega um
   e-mail de aviso.

Os limites ficam em `config.toml`, seção `[alerts]`.

## Rodar localmente

```bash
pip install -r requirements.txt
python -m flightwatch.sweep --data-dir data --limit 3 --no-email
```

**Bagagem:** o Google Flights não informa se a tarifa inclui mala despachada; o relatório avisa que isso não foi verificado.

Outros comandos: `python -m flightwatch.notify` (e-mail de teste),
`python -m flightwatch.probe` (teste das fontes, inclusive LATAM).
