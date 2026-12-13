# Firmware OmniBot com telemetria Bluetooth

A pasta `OmniBotTelemetry/` contém uma variante completa do firmware confirmado pelo
usuário: [marcoszacchi/OmniBot](https://github.com/marcoszacchi/OmniBot). Os hashes Git
dos arquivos originais estão em `OmniBotTelemetry/upstream.json`. O diff de revisão
está em `telemetria_ble.patch`; a variante completa já contém essas alterações.

## O que foi acrescentado

- Canal GATT opcional para o ESP escrever dados no notebook, usando a mesma conexão
  BLE que recebe os comandos de gamepad. Não troca o Wi-Fi e não muda os papéis BLE.
- Pacotes de 20 bytes a cada 100 ms: relógio do ESP, sequência, yaw, velocidade angular
  Z, aceleração bruta XYZ, comandos normalizados dos três motores e flags de validade.
- Acelerômetro configurado explicitamente em ±2 g, com 16384 LSB/g. A aceleração inclui
  gravidade; o receptor a converte para m/s², sem integrá-la como velocidade linear.
- Comandos, pinos e PWM dos motores seguem o código original. Um controle Xbox comum
  continua funcionando; sem o canal personalizado a transmissão apenas fica desativada.

O receptor está em `esp_telemetry.py`, e o canal é publicado por `bluez_gamepad.py`.
UUID: `c829e4b0-6fba-4a89-8f80-6b5b17915101`. O pacote cabe no MTU BLE mínimo de 23.

## Colocar no ESP

O firmware atual não oferece atualização sem fio. É necessária uma gravação inicial
da variante por USB; durante os ensaios, controle e coleta funcionam por Bluetooth.

1. Abra `OmniBotTelemetry/OmniBotTelemetry.ino` na Arduino IDE.
2. Use a configuração de placa do projeto original: ESP32C3 Dev Module, USB CDC On Boot
   habilitado, e as bibliotecas WebSockets (Markus Sattler), NimBLE-Arduino,
   XboxControllerNotificationParser, MPU6050 (Electronic Cats) e Adafruit QMC5883P.
   Preserve as versões do ambiente que já compilava o firmware do robô.
3. Confira os pinos em `config.h` e compile para a placa. O compilador ESP32 e essas
   dependências não estavam instalados neste ambiente; o sketch completo ainda requer
   essa compilação. O codificador C++ dos pacotes foi compilado e comparado ao decoder Python.
4. Grave a variante no ESP. Nenhuma gravação é executada pelos comandos make.
5. Com o robô no modo Bluetooth, execute `make duo` no notebook. Ele anuncia o gamepad,
   recebe a telemetria e cria um CSV em `dados/` ao receber a primeira amostra real.

O notebook não reprograma o ESP ao iniciar. Com firmware antigo, o controle continua
funcionando, mas a indicação permanece aguardando telemetria e não é criado CSV falso.

## Formato do pacote, versão 1

| Bytes | Tipo little endian | Conteúdo |
| --- | --- | --- |
| 0 | uint8 | Versão 1 |
| 1 | uint8 | Sequência, com volta de 255 para 0 |
| 2–5 | uint32 | millis() do ESP |
| 6–7 | int16 | Yaw em décimos de grau, limitado ao intervalo −180° a +180° |
| 8–9 | int16 | Velocidade angular em décimos de °/s |
| 10–15 | 3 × int16 | Aceleração bruta XYZ, 16384 LSB/g |
| 16–18 | 3 × int8 | Comandos de motores de −100 a +100; não são RPM |
| 19 | uint8 | Flags abaixo |

Bits: 0 armado, 1 giroscópio OK, 2 bússola OK, 3 manter direção, 4 orientado ao campo,
5 quietude do giroscópio, 6 yaw confiável/calibrado, 7 sentido do giroscópio confirmado.
O bit de quietude não comprova velocidade linear zero: o robô pode estar avançando
sem girar.

Yaw e taxa Z usam o tratamento de bias e sinal já existente no firmware. A validação
do giroscópio no CSV deve ser observada antes de usar amostras para calibração.
