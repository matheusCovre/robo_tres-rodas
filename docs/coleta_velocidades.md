# Coleta de dados para igualar velocidades

O robô tem MPU com acelerômetro/giroscópio e não tem encoders. O objetivo é ajustar a
velocidade do modelo, sem afirmar que a trajetória física já é conhecida.

## Grandezas disponíveis

| Grandeza | Origem e uso |
| --- | --- |
| Velocidade angular real | Giroscópio Z, corrigido pelo firmware; calibra o giro digital |
| Aceleração XYZ real | MPU; inclui gravidade, serve para analisar transientes e vibração |
| Comandos dos motores | Firmware; entradas normalizadas, não medições de rotação |
| Velocidade linear simulada | Física do MuJoCo, registrada em m/s |
| Velocidade angular simulada | Variação do yaw por tempo de simulação, em °/s |
| Velocidade linear real | Ainda precisa de referência de distância/tempo ou rastreamento |

Um acelerômetro não observa diretamente velocidade constante. A integração acumula
erros de offset, inclinação e gravidade. O coletor não gera uma coluna de velocidade
linear real a partir desse sensor, nem estima RPM inexistentes.

## Coleta Bluetooth

É preciso gravar uma vez a [variante do firmware](../firmware/README.md) que exporta
os sensores. Depois, sem cabo e mantendo a internet do notebook:

```bash
make duo
```

O CSV aparece em `robo_tres_rodas/dados/` somente quando chegam pacotes reais do ESP.
Contém horário de chegada no notebook, relógio/seq. do ESP, MPU, flags, comandos dos
motores, relatório de comando publicado e amostra recente da física simulada.
`make duo RECORD=/caminho/ensaio.csv` escolhe o arquivo; um arquivo existente não é sobrescrito.
`make vision` não coleta dados físicos.

```bash
python3 robo_tres_rodas/esp_telemetry.py robo_tres_rodas/dados/ensaio_....csv
```

O resumo mostra picos de velocidade angular e um erro quadrático aproximado. Não há
sincronização dos relógios ESP/notebook nem compensação da latência BLE; portanto,
use principalmente trechos de velocidade estabilizada para comparar os giros.

## Ensaio de giro

1. Espere a indicação de giroscópio válido/calibrado e registre alguns segundos parado.
2. Gire em um sentido por um intervalo curto, pare e repita no sentido oposto.
3. Compare `real_yaw_rate_dps` com `sim_yaw_rate_dps` nos trechos estabilizados.
4. Ajuste **Giro digital** e repita. Os giros são manuais; o coletor não inicia movimentos.

## Ensaio de velocidade linear sem encoders

Use duas marcas com distância conhecida e cronometre o percurso, ou use vídeo com
uma referência de escala. A velocidade média real é `distância / tempo`. Repita frente,
ré, esquerda e direita, porque as rodas convencionais derrapam de formas diferentes.
Compare com `sim_speed_m_s` no mesmo intervalo de movimento.

**Força digital** altera ganho de acionamento e limite de torque apenas no modelo.
O padrão 200% corresponde a ganho 0.06 Nm/(rad/s) e torque máximo 0.6 Nm, mantendo
o alvo máximo de roda de 30 rad/s. Para ajustar velocidade de regime pode ser necessário
calibrar também esse alvo, o atrito e a escala de entrada; força maior por si só não
garante velocidade física igual. Esses parâmetros não são medições do motor real.
