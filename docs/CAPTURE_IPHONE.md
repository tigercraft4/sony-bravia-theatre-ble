# Fase 2 — Captura com iPhone + PacketLogger (Mac)

O PacketLogger já está instalado em `/Applications/PacketLogger.app`.

## Preparação (uma vez)
1. No iPhone, abrir em Safari: https://developer.apple.com/bug-reporting/profiles-and-logs/ → **Bluetooth** → descarregar o perfil *Bluetooth Logging* (pede login Apple ID de developer gratuito).
2. Definições → Geral → VPN e gestão de dispositivos → instalar o perfil. **Reiniciar o iPhone.** (O perfil expira ao fim de alguns dias.)
3. Ligar o iPhone ao Mac por cabo, desbloquear e aceitar "Confiar".
4. Abrir o PacketLogger → File → New iOS Trace. Devem aparecer pacotes HCI do iPhone.

## Captura
- Fechar a app BRAVIA Connect por completo (swipe-up) **antes** de começar a gravar, para apanhar a descoberta GATT e o handshake.
- Ter um relógio à vista: anotar a hora (HH:MM:SS) de cada ação numa nota.
- Esperar ~3 s entre ações.

| # | Ação | Hora |
|---|---|---|
| 1 | Abrir a app e esperar que mostre o estado da barra | |
| 2 | Volume +1 ×3, depois −1 ×3 | |
| 3 | Volume para 10, depois para 20 (slider) | |
| 4 | Mute on, mute off | |
| 5 | Entrada: TV/eARC → Bluetooth → TV | |
| 6 | Cada modo de som, um a um (anotar o nome de cada um) | |
| 7 | Night mode on/off; Voice mode on/off | |
| 8 | Subwoofer mín → máx → valor original; traseiras idem | |
| 9 | Power off (pela app); esperar 10 s; power on (pela app) | |
| 10 | Mudar o volume no comando físico/TV (3×) sem tocar na app | |
| 11 | Fechar a app | |

**Não** fazer verificação/atualização de firmware nem reset durante a captura.

## Porque é que a captura vê os dados apesar da encriptação
A barra exige bonding: `c91` responde `Insufficient Encryption` (teste real, PROTOCOL.md §5.5). A encriptação é feita no controlador Bluetooth, e o PacketLogger grava na interface HCI, acima do controlador, onde os pacotes ATT ainda estão em claro. O emparelhamento (SMP) também aparece na captura.

## Sessão 2 (opcional, mas importante para o HA): emparelhamento de raiz
Serve para ver como a app põe a barra a aceitar um novo bond (comando SSH? botão? serviços `BLE_PAIRING_*`/`CTKD`?).
1. Começar uma captura nova (`sessao2_pairing.pklg`).
2. iPhone: Definições → Bluetooth → BRAVIA Theatre System 6 → *Esquecer este dispositivo*. Na app, remover a barra, se houver essa opção.
3. Na app: adicionar/ligar a barra de novo, seguindo os passos todos que ela pedir. Anotar a hora e o que a app manda fazer (ex.: "carregar no botão BT da barra").
4. Quando a app voltar a mostrar o estado da barra, parar e guardar.

Se a sessão 2 parecer arriscada, deixa-a para depois: a sessão 1 já chega para os comandos.

## Guardar e decodificar
- PacketLogger → File → Save As → `captures/sessao1.pklg`
- Guardar as anotações das horas em `captures/sessao1.txt`
- Correr:
  ```
  cd sony-bravia-theatre-ble
  .venv/bin/python -I tools/decode_capture.py captures/sessao1.pklg --json captures/sessao1.json --allowlist captures/allow.txt
  ```
  O decoder procura tramas `3E…3C` com checksum válido nos writes (0x52/0x12) e notificações (0x1B) ATT.

Nota: a app iOS é um binário diferente do APK analisado, mas o protocolo é o da barra; a camada Dart é partilhada.
