# OmniBot (Robô de Três Rodas) e Gêmeo Digital no MuJoCo

Este repositório contém exclusivamente o projeto do **robô omnidirecional de três rodas (ESP32-C3)** e seu **gêmeo digital em MuJoCo**, com suporte a **Docker** e **Make**.

A simulação usa a [cinemática inversa e o protocolo do OmniBot](https://github.com/marcoszacchi/OmniBot), criado por Marcos Zacchi. A equação de `kinematics.cpp` foi adaptada para Python: três rodas a 120°, com normalização conjunta das saídas. O controle também usa o timeout de 400 ms e a rampa de entrada de `config.h`/`OmniBot.ino`.

## Execução com Docker e Make (recomendado)

```bash
make build          # constrói a imagem Docker (robo-tres-rodas:local)
make check          # executa os 82 testes unitários e valida o render MuJoCo sem janela
make docker-vision  # teclado + gêmeo digital MuJoCo via Docker (sem robô físico)
make docker-sim     # gêmeo digital MuJoCo + interface web local via Docker
make docker-duo     # teclado + robô físico por Bluetooth (BlueZ) + MuJoCo via Docker
```

Para forçar renderização (`auto`, `nvidia`, `mesa` ou `software`) ou ajustar parâmetros:

```bash
make docker-vision RENDERER=auto MODEL=2 LEVEL=0.8 TURN_GAIN=0.1 FORCE_GAIN=2.0
```

## Comandos nativos (Python local)

Na raiz do workspace `mujoco/` ou dentro de `robo_tres_rodas/`:

```bash
make duo       # teclado + robô por Bluetooth + MuJoCo
make vision    # teclado + MuJoCo, sem conectar ao robô
```

Ambos usam o modelo 2 (`robot_real.xml`), intensidade inicial de 100%, ganho de giro
digital de 10% e força digital de 200%. A janela oferece ajustes separados de
**Intensidade do comando** (afeta os comandos enviados), **Giro digital** e
**Força digital** (os dois últimos afetam apenas o MuJoCo). Força 200% dobra o ganho
de acionamento e o torque máximo para 0.6 Nm por roda, preservando o alvo máximo
de 30 rad/s. O valor ainda não foi medido no robô real.

```bash
make duo LEVEL=0.8 TURN_GAIN=0.05 FORCE_GAIN=2
make vision EXTRA_ARGS='--seconds 10'
```

`PYTHON`, `MODEL`, `LEVEL`, `TURN_GAIN`, `FORCE_GAIN`, `RECORD` e `EXTRA_ARGS` podem ser definidos no comando
make. `make` sem alvo mostra a ajuda e não abre conexões.

## Coleta do MPU pelo ESP

A [variante de firmware com telemetria Bluetooth](firmware/README.md) exporta rumo,
velocidade angular, acelerações e comandos dos motores. É necessário compilá-la e
gravá-la no ESP uma vez; o uso depois é sem fio. O sketch completo ainda precisa de
compilação para a placa. O codificador C++ do pacote e o receptor Python foram testados.

Após a atualização, `make duo` grava automaticamente um CSV em `dados/` ao receber a
primeira amostra real. A janela compara o giro real com o simulado. O firmware antigo
continua controlável, mas não envia esses dados e não gera amostras fictícias.
Sem encoders, a velocidade linear real não é obtida diretamente do MPU; a calibração
usa referência de distância/tempo ou rastreamento. Veja o [procedimento de coleta e
comparação de velocidades](docs/coleta_velocidades.md).

## Robô físico e MuJoCo ao mesmo tempo

```bash
python3 robo_tres_rodas/keyboard_bluetooth.py --mujoco --model 2
```

O programa abre a janela de teclado e o visualizador MuJoCo. O robô se conecta ao
notebook por Bluetooth; o Wi-Fi com internet permanece conectado. Use as teclas na
janela **OmniBot**, mantendo-a com foco. O MuJoCo acompanha os relatórios publicados
pela ponte Bluetooth, incluindo translação, giro, parada e alternância de armado.
Fechar uma das janelas encerra o conjunto e desconecta o robô.

O visualizador informa **COMANDOS ESPELHADOS**: o Bluetooth HID atual não devolve
posição, velocidade, yaw ou saídas dos motores. A trajetória na tela é calculada
pela física do modelo e pode diferir da trajetória real por atrito, dimensões, carga
e ajustes do firmware. Não é uma medição da posição física. Para reproduzir a
trajetória medida será necessária telemetria adicional, como odometria ou rastreamento.

A conversão dos relatórios para o MuJoCo reproduz as zonas mortas e as escalas do
firmware de referência. Inicialmente presume armado, manter direção ligado,
orientação ao campo desligada e escalas linear/giro de 0.7/0.5. Essas condições não
são consultáveis pelo HID. As confirmações recebidas após Enter corrigem a hipótese
de armado na simulação. `--sim-speed` e `--sim-rotation-speed` permitem ajustar as
escalas presumidas às configurações salvas no robô. O padrão `--model 2` carrega
`robot_real.xml`, de rodas convencionais de 60 mm, escolhido para o robô físico do
usuário. `--model 1` continua disponível para o modelo omni alternativo.

O ganho `--sim-turn-gain 0.1` reduz o giro pedido pelo usuário somente no MuJoCo,
preservando a força da correção automática de rumo. É ajustável em tempo real pelo controle **Giro digital**.
Esse ajuste não modifica os relatórios Bluetooth nem a intensidade de translação.
É uma calibração inicial da resposta simulada; não é uma medida do giro real.

A simulação roda em um processo separado e lê apenas o estado mais recente, sem fila
de movimentos. Desconexão ou ausência de novos comandos por 400 ms zera os atuadores
virtuais. Parar os atuadores não elimina instantaneamente a inércia da física simulada.

Para verificar as janelas e a simulação sem conexão com o robô:

```bash
python3 robo_tres_rodas/keyboard_bluetooth.py --test --mujoco --seconds 10
```

## Teclado para o robô físico por Bluetooth

Com o robô em modo Bluetooth, execute sem trocar o Wi-Fi do notebook:

```bash
python3 robo_tres_rodas/keyboard_bluetooth.py
```

Clique na janela aberta. WASD ou setas comandam translação, Q/E comandam giro,
Enter alterna armado/desarmado e espaço para. Soltar as teclas retorna ao estado
neutro; perder o foco da janela envia parada. Após espaço, solte as teclas de movimento
antes de pressioná-las novamente. Esc ou fechar a janela encerra e desconecta o robô.
As solturas têm uma espera de 45 ms para distinguir a soltura real dos pares
Release/Press gerados pela repetição automática do X11; espaço e perda de foco não
dependem dessa espera para iniciar a parada.
A conexão usa o mesmo gamepad BLE virtual da ponte USB; o controle de PS4 não é usado.

`--level 1.0` define a amplitude inicial dos analógicos virtuais (padrão: curso completo),
ajustável de 40% a 100% pelo controle de intensidade na janela. Essa amplitude fica
sujeita às zonas mortas e velocidades configuradas no firmware; não é uma velocidade
física calibrada. Com as zonas mortas e escala linear padrão 0.7, os níveis 0.6, 0.8 e
1.0 produzem aproximadamente 0.292, 0.496 e 0.700 de comando linear, respectivamente.
`--test` abre a janela sem conectar ao robô. `--debug` mostra os relatórios publicados.
Tkinter, BlueZ, python3-dbus e python3-gi estão disponíveis no notebook de desenvolvimento.

O transporte lê o teclado continuamente, mas substitui estados intermediários e limita
mudanças dos eixos a 10 Hz. Estados iguais são repetidos a 5 Hz; parada e mudanças de
botão são enviadas sem esperar esse intervalo. Isso reduz o volume de notificações
em relação ao envio anterior de 50 Hz. A latência física e a parada ainda precisam
ser verificadas no robô; o protocolo HID não informa o estado dos motores.

## Controle físico por Bluetooth, mantendo a internet

`gamepad_bluetooth.py` anuncia o notebook Linux como um gamepad BLE e converte as
entradas do controle USB Sony para os relatórios de 16 bytes que o firmware OmniBot
interpreta. O robô deve estar no modo Bluetooth; não se usa a rede Wi-Fi OmniBot.
O notebook mantém a sua rede com internet. A conexão usa BlueZ e os pacotes de sistema
`python3-dbus` e `python3-gi`, já disponíveis no notebook usado no desenvolvimento.

```bash
# Consulta as capacidades do adaptador; não anuncia nem pareia.
python3 robo_tres_rodas/gamepad_bluetooth.py --check

# Diagnóstico do PS4 USB e da tradução: não se conecta ao robô.
python3 robo_tres_rodas/gamepad_bluetooth.py --test

# Tentativa de pareamento por 30 segundos, somente com entradas neutras.
python3 robo_tres_rodas/gamepad_bluetooth.py --neutral --seconds 30

# Ponte de controle Bluetooth; encerre com Ctrl+C.
python3 robo_tres_rodas/gamepad_bluetooth.py

# Diagnóstico durante o uso: relatórios publicados e feedback recebido.
python3 robo_tres_rodas/gamepad_bluetooth.py --debug
```

No firmware de referência, segurar o botão do robô por 1,5 segundo alterna Wi-Fi e
Bluetooth. Duas piscadas periódicas indicam Bluetooth. O notebook se anuncia como
`Xbox Notebook`; o robô procura o gamepad e inicia a conexão, em vez de o usuário
tentar conectar ao robô nas configurações Bluetooth do notebook.
Esse nome identifica o dispositivo virtual. A entrada USB continua sendo o controle
Sony de PS4; os relatórios são traduzidos para o parser Xbox usado pelo robô.

| Entrada Sony | Função no firmware Bluetooth |
| --- | --- |
| Options | Alterna armado/desarmado |
| Analógico esquerdo | Translação |
| Analógico direito | Giro |
| Círculo | Para enquanto pressionado |
| Share | Zera direção |
| Triângulo | Alterna manter direção |
| Quadrado | Alterna orientação ao campo |
| Direcional cima/baixo | Ajusta velocidade linear no firmware |
| Direcional direita/esquerda | Ajusta velocidade de rotação no firmware |
| R2 / L2 | Acelera / reduz velocidade, conforme o firmware |

Centralize os analógicos e solte os botões após cada conexão para liberar os comandos.
O modo Bluetooth preserva o comportamento do firmware: Options alterna o estado, e a
velocidade é configurada nele; não utiliza o limite de 30% da ponte WebSocket. Não há
telemetria de motores nessa conexão HID. A mensagem de assinatura dos relatórios confirma
que um cliente BLE se inscreveu; o movimento físico precisa de avaliação separada.
As confirmações de vibração enviadas pelo firmware são exibidas no terminal. Após
Options, o padrão de um pulso indica ativação e o de dois pulsos indica desativação.
`--debug` mostra também as mudanças dos eixos e botões nos relatórios publicados;
isso confirma o envio pelo notebook, sem medir a resposta dos motores.

Ao encerrar a ponte de controle, tenta transmitir um relatório de parada antes de remover
o anúncio, desconectar o cliente BLE e remover o serviço GATT. A propriedade de pareamento do adaptador é restaurada. O modo
`--neutral` não transmite botões nem movimentos. Uma queda do processo ou da conexão
depende da detecção de desconexão pelo firmware; a referência reaplica o último relatório
enquanto o enlace permanece conectado. Use Ctrl+C para o encerramento normal da ponte.
A ponte não instala serviços,
não regrava firmware e não executa comandos de troca de Wi-Fi.

Referências de implementação: [cliente BLE do OmniBot](https://github.com/marcoszacchi/OmniBot/blob/main/xbox.cpp),
[formato do parser Xbox](https://github.com/asukiaaa/arduino-XboxControllerNotificationParser/blob/master/src/XboxControllerNotificationParser.cpp)
e [API GATT do BlueZ](https://github.com/bluez/bluez/blob/master/doc/org.bluez.GattManager.rst).

## Simulação

```bash
python3 mujoco/robo_tres_rodas/simulate.py --model 1
python3 mujoco/robo_tres_rodas/simulate.py --model 2
```

`--model 1` usa omniwheels; `--model 2` usa as rodas de 60 mm. **A janela do MuJoCo é a interface padrão**: clique nela e use as setas para mover, espaço para girar e Esc para sair. Os comandos das teclas passam pela cinemática do OmniBot e chegam aos três atuadores. O movimento para quando a tecla deixa de repetir por 400 ms.

A interface web e o WebSocket são opcionais. Para ativá-los, acrescente `--web-ui` ao comando e abra **http://127.0.0.1:8000/**. O WebSocket escuta apenas em `ws://127.0.0.1:8765/`; ele requer o pacote Python `websockets`. As portas podem ser alteradas com `--http-port` e `--websocket-port`. Aceita mensagens de texto do protocolo original: `C x y r`, `S`, `E 0/1`, `H 0/1`, `F 0/1`, `Z`, `T motor valor` e `R motor valor`. Exemplo com Python:

```python
import asyncio
import websockets

async def main():
    async with websockets.connect("ws://127.0.0.1:8765/") as ws:
        for _ in range(20):
            await ws.send("C 0 0.5 0")  # avança; x=direita, y=frente
            await asyncio.sleep(0.05)
        await ws.send("S")

asyncio.run(main())
```

O servidor envia telemetria `T ...` a cada 100 ms, na ordem dos campos do firmware, e uma mensagem adicional `P x y yaw` para a posição no MuJoCo. A bússola e as funções ligadas ao hardware físico não são simuladas. `R` aplica o mesmo sinal de atuador de `T`, sem reproduzir o duty PWM real. Os comandos `K`, `B`, `X`, `D` e `I` são ignorados. O WebSocket local comanda **somente o MuJoCo**; ele não envia comandos ao ESP32.

O firmware usa `+x` para direita e `+y` para frente. O MJCF existente usa `+x` para frente e `+y` para esquerda, com rodas em ângulos diferentes. O adaptador converte as coordenadas dos comandos de rede e compensa a orientação das rodas. O modelo de contato é aproximado: direção e velocidade medidas podem diferir do robô físico, em especial na translação lateral com as rodas sem roletes.

No modelo 2, o contato dos pneus é cilíndrico e o acionamento tem velocidade e torque
limitados. Os parâmetros ainda são hipóteses a calibrar. A comparação com o firmware,
os vetores de cada movimento e a correção do giro indesejado estão descritos em
[cinemática do MuJoCo e do firmware](docs/cinematica_mujoco_firmware.md).

## Controle USB do notebook para o robô físico

`gamepad_control.py` faz a ponte **controle USB → notebook Linux → Wi-Fi → OmniBot**,
sem iniciar o MuJoCo. Usa o protocolo já implementado no firmware OmniBot e o pacote
Python `websockets`. Não é necessário parear o controle com o robô ou alterar o firmware
se a versão instalada oferece esse protocolo.

Coloque o robô no modo Wi-Fi e conecte o notebook à rede dele. No firmware de referência,
a rede é `OmniBot`, a senha padrão é `omnibot_` e o WebSocket fica em
`ws://192.168.4.1:81/`. A rede do robô pode não oferecer internet. Bluetooth e Wi-Fi são
modos separados nesse firmware; o notebook usa o modo Wi-Fi para encaminhar os comandos.

Execute os comandos abaixo a partir da raiz deste workspace:

```bash
# Identificação e teste do controle: não se conectam ao robô.
python3 robo_tres_rodas/gamepad_control.py --list
python3 robo_tres_rodas/gamepad_control.py --test

# Após conectar à rede do robô: recebe telemetria sem enviar comandos.
python3 robo_tres_rodas/gamepad_control.py --check

# Inicia a ponte com limite de comando de 30%.
python3 robo_tres_rodas/gamepad_control.py
```

O controle Sony USB identificado no notebook usa este mapeamento:

| Entrada | Função |
| --- | --- |
| X/cruz | Arma, com L1 solto e analógicos centrados |
| Analógico esquerdo | Translação: frente/trás e esquerda/direita |
| Analógico direito, horizontal | Giro: esquerda anti-horário, direita horário |
| Círculo ou quadrado | Para e desarma; exige armar novamente |
| Ctrl+C no terminal | Encerra e tenta parar/desarmar |

Depois de armar com X/cruz, mova diretamente pelos analógicos. Centralizá-los envia
parada imediata. O terminal mostra o estado de armado e as saídas dos motores recebidos
na telemetria do robô. A opção `--require-l1` habilita a exigência adicional de segurar L1
para mover e parar ao soltá-lo.

A ponte começa enviando parada e desarme. Não reconecta nem rearma automaticamente.
Se o USB desconectar, tenta parar e desarmar antes de encerrar. Se a rede cair, o firmware
dispõe do timeout de comandos de 400 ms seguido da rampa de desaceleração. Evite outros
clientes de controle simultâneos, pois o firmware aceita comandos de todos eles.

`--speed 0.2` limita as entradas a 20%; não representa uma velocidade física calibrada.
`--device /dev/input/js1`, `--deadzone 0.15` e `--url ws://IP:PORTA/` permitem ajustar o
dispositivo, a zona morta e o endereço. O script consulta o mapa Linux dos eixos e botões.
A execução requer acesso de leitura a `/dev/input/js0` pela sessão do usuário.

Os testes da ponte usam entradas e conexões simuladas, sem acionar hardware:

```bash
python3 -m unittest discover -s robo_tres_rodas/tests -v
```
