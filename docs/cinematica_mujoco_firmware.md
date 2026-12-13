# Comparação da cinemática e do deslocamento lateral

## Equações e referenciais

O [firmware de referência](https://github.com/marcoszacchi/OmniBot/blob/main/kinematics.cpp)
usa `w_i = -sin(theta_i) * direita + cos(theta_i) * frente + giro`, com os ângulos
150°, 270° e 30° de `config.h`. Os três resultados são normalizados conjuntamente
quando algum módulo ultrapassa 1.

No MuJoCo, o eixo X aponta para a frente e Y para a esquerda. As rodas estão nas
posições angulares 0°, 120° e 240°, com juntas positivas no eixo radial para fora.
Considerando o contato inferior, a direção de tração de cada roda é a tangente
negativa. Isso fornece as seguintes relações normalizadas no referencial do chassi:

```text
u0 =                     - esquerda - giro
u1 = +sqrt(3)/2 * frente + esquerda/2 - giro
u2 = -sqrt(3)/2 * frente + esquerda/2 - giro
```

O adaptador converte os eixos, inverte o giro devido ao sentido das juntas e permuta
os índices do firmware para 1/2/0. A implementação anterior, com uma transformação
intermediária de 30°, era algebricamente equivalente; o código agora explicita a
conversão e a permutação.

| Comando | Firmware: M1, M2, M3 | MuJoCo: motor_0, motor_1, motor_2 |
| --- | --- | --- |
| Frente | −0.866, 0, +0.866 | 0, +0.866, −0.866 |
| Esquerda | +0.5, −1, +0.5 | −1, +0.5, +0.5 |
| Direita | −0.5, +1, −0.5 | +1, −0.5, −0.5 |
| Giro positivo | +1, +1, +1 | −1, −1, −1 |

Os vetores de translação somam torque de guinada comandado zero no arranjo ideal.
Os testes verificam a força e o momento usando os eixos e posições do MJCF, além dos
testes físicos de deslocamento. As equações não eram a causa principal de o modelo
girar durante o comando lateral.

## Diferenças no modelo físico

O `robot_real.xml` anterior tinha pneus cilíndricos apenas na aparência: o contato
era feito por esferas invisíveis. Os atuadores eram fontes de torque com `gear=3`,
sem limitação explícita de velocidade das rodas. Comando normalizado de PWM e torque
em Nm não são grandezas equivalentes.

Além disso, `friction="0.8 0.005 0.001"` não significa atrito lateral 0.005. Conforme a
[documentação do MuJoCo](https://mujoco.readthedocs.io/en/stable/modeling.html#contact-parameters),
os três coeficientes de um geom são deslizamento, torção e rolamento. O coeficiente
de deslizamento é igual nas duas direções tangenciais.

A versão corrigida usa contato cilíndrico de raio 0.03 m e largura 0.024 m, alinhado
à junta de cada roda. O acionamento aproxima a relação entre comando e velocidade:

```text
torque = clip(0.03 * (30 * comando - velocidade_da_roda), -0.3, +0.3) Nm
```

O controle zero aplica amortecimento/frenagem, em vez de continuar com roda livre.
O coeficiente de deslizamento inicial é 0.3 no piso e nas rodas. Os valores de 30 rad/s,
0.03 Nm/(rad/s), 0.3 Nm e atrito 0.3 são hipóteses de simulação a calibrar; não foram
medidos no protótipo. A translação com as rodas convencionais ainda exige derrapagem.

O ajuste **Giro digital** atua somente no giro pedido pelo usuário. A correção
automática de rumo mantém sua força; antes ela também era reduzida pelo ajuste.
O limite dessa correção foi alinhado ao valor 0.5 do firmware de referência.

## Verificação sem conexão ao robô

Foram usados os relatórios gerados pelo teclado, nível 100%, escalas presumidas
linear/giro 0.7/0.5, manter direção ligado e ganho de giro manual 0.1. O modelo
assentou durante 0.5 s antes de receber o comando. O tempo de integração é 0.002 s.
Esta tabela usa força base 100%; o padrão atual dos comandos make é 200%, ajustável
na janela. Com força 200%, o teste lateral de 3 s percorre aproximadamente 0.85 m
e mantém um desvio de rumo de aproximadamente 5° nesses ensaios simulados.

| Modelo/ensaio | Deslocamento lateral | Giro integrado |
| --- | --- | --- |
| Anterior, esquerda por 1 s | +0.258 m | −213° |
| Corrigido, esquerda por 1 s | aproximadamente +0.19 m | aproximadamente +4° |
| Corrigido, direita por 1 s | aproximadamente −0.19 m | aproximadamente −4° |
| Corrigido, esquerda por 3 s | aproximadamente +0.74 m | aproximadamente +5° |
| Corrigido, direita por 3 s | aproximadamente −0.74 m | aproximadamente −5° |

São resultados do MuJoCo, não medições do robô. Ainda existe erro de rumo e diferença
entre avanço e deslocamento lateral. Reproduzir a trajetória física exige ajustar
os parâmetros com ensaios e adicionar telemetria de posição/velocidade.

```bash
python3 -m unittest discover -s robo_tres_rodas/tests -q
make vision
```
