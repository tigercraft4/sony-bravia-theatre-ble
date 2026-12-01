# Sony BRAVIA Theatre System 6 — Protocolo de controlo Bluetooth

Estado: framing, GATT e camada de aplicação **confirmados por captura real** (§7). Comandos a partir de um cliente próprio ainda não testados (precisa de bonding, §5.5).

Legenda da origem:
- `APK:<ficheiro jadx>` — código Java descompilado (jadx 1.x) de `jp.co.sony.hes.home` v3.11.0 (31100073)
- `DART:strings` — strings extraídas de `lib/armeabi-v7a/libapp.so` (Dart AOT 3.11.5; símbolos ofuscados)
- `CAPTURA` / `TESTE` — ainda não existe nenhuma

## 0. App analisada

| Campo | Valor | Origem |
|---|---|---|
| App | Sony \| BRAVIA Connect | Play Store |
| Package | `jp.co.sony.hes.home` | Play Store, `manifest.json` do XAPK |
| Versão | 3.11.0 (31100073) | `manifest.json` |
| Assinatura | `CN=mobile.link, O=Sony Corporation, L=Shinagawa, ST=Tokyo, C=jp` · SHA-256 `4276919680f4aba6d41924031c20ac2624feea5e8ec68a36529b2acb664d911e` + Source Stamp Google | `apksigner verify --print-certs` (base + 19 splits) |
| Stack | Flutter (UI + lógica de alto nível em Dart) + Java (BLE + framing Tandem) | `libflutter.so`, `libapp.so`, jadx |
| Fonte do download | APKPure via `apkeep` (assinatura Sony verificada, ver acima) | — |

## 1. Transporte

| Afirmação | Estado | Origem |
|---|---|---|
| O controlo é feito por **BLE GATT**, não por RFCOMM/SPP | Confirmado no APK (nesta app) | Não há `BluetoothSocket` nem `createRfcommSocket*` em nenhum `.dex`; só `BluetoothGatt`, `BluetoothLeScanner` (`strings classes2.dex`) |
| O protocolo "Tandem" (família MDR dos auscultadores Sony) é **transportado sobre GATT** | Confirmado no APK | `com/sony/songpal/tandemfamily/ssh/ble/a.java`; `DART:strings` `isTandemOverBleSshSupported` |
| UUID SPP MDR `96CC203E-…` | **Não existe** no APK (nem como string nem em bytes) | busca no `libapp.so` e no jadx |
| Variante usada pela barra: "SSH" (provavelmente *Sony Sound Home*/home theatre) | Hipótese sobre o significado; o nome está confirmado | `H6/E.java` `TANDEM_SSH_SERVICE` |

## 2. GATT — serviços e características (base `5b83XXXX-6bc7-4802-8e9a-723ceca4bd8f`)

Origem: `APK:H6/E.java` (serviços), `APK:H6/h.java` (características: nome, UUID, serviços onde aparecem).

### 2.1 Os relevantes para o controlo

| Nome | UUID | Serviço | Uso | Origem |
|---|---|---|---|---|
| `TANDEM_SSH_SERVICE` | `5b833e25-…` | — | serviço de controlo | `H6/E.java:29` |
| `TANDEM_SSH_TO_ACC` | `5b833c66-…` | e25 | **write** das tramas Tandem (app → barra) | `H6/h.java` + `Q6/a.java` `J()` usa `I0` |
| `TANDEM_SSH_FROM_ACC` | `5b833c67-…` | e25 | **notify** das tramas Tandem (barra → app) | `H6/h.java` + `Q6/a.java` `b()` |
| `WRITABLE_VALUE_LENGTH` | `5b833c91-…` | e20,e21,e23,e24,e25 | read; u16 BE = tamanho máx. de cada write | `I6/L0.java`, `Q6/a.java` |
| `DETERMINE_MTU` | `5b833c93-…` | idem | notify; 1 byte: `0x00 ERROR`, `0x01 MTU_IS_DETERMINED` | `I6/C0656q.java`, `J6/EnumC0682s.java` |
| `OPTIMAL_MTU` | `5b833c94-…` | e25 | read; u16 BE, 23..512 | `I6/K.java` |
| `READY_TO_START_INITIAL_COMMUNICATION` | `5b833c90-…` | e23,e24 (não e25) | 1 byte: `0 NOT_READY`, `1 READY_TO_CONNECT` | `I6/O.java` |

Outros serviços SSH úteis (ainda não analisados em detalhe): `SSH_DEVICE_REGISTRATION` `5b833e0b` (TV power trigger/status `c..cf`/`c..d0`, HDMI ARC `cd1/cd2`, OOBE, firmware/service/interface version `ca6/ca5/ca2`), `SSH_TV_PRODUCT_CODE` `5b833e0f`, `SSH_LAUNCH_TV_FUNCTION_SERVICE` `5b833e10`, `MODEL_INFORMATION_SERVICE` `5b833e07` (`MODEL_FEATURES` `5b833c50`).

### 2.2 Sequência de abertura de sessão (BLE)

Origem: `APK:Q6/a.java` classe interna `e.call()`; ordem exata do código.

1. Ligar GATT; encontrar serviço `5b833e25`.
2. *Se* a barra tiver `OPTIMAL_MTU`: `read(c94)` → `requestMtu(valor)` → esperar `onMtuChanged`.
3. Ativar notify em `DETERMINE_MTU` (c93) → esperar notificação `0x01` (timeout 3 s) → desativar notify.
4. `read(WRITABLE_VALUE_LENGTH c91)` → guarda o tamanho máx. de chunk (valor por omissão no código: 17 = 20−3).
5. Ativar notify em `TANDEM_SSH_FROM_ACC` (c67).
6. A partir daqui, tramas Tandem: write-without-response em c66, receção por notify em c67.

Pré-requisitos ainda **não confirmados**: se a barra exige bonding/emparelhamento BLE (há serviços `BLE_PAIRING_*` e `BLUETOOTH_CTKD_PAIRING`; `V8/b.java` tem o erro `BLE_PAIRING_NEEDED`) e qual o filtro de advertising usado no scan (`y6/*`, campo `(flags & 2)`).

## 3. Framing Tandem

Origem: encoder `APK:R6/c.java` `c()`/`d()`; decoder `APK:R6/b.java`; escapes `APK:R6/d.java`; checksum `APK:T6/b.java`.

```
3E | escape( type | seq | len(u32 BE) | payload[len] | sum ) | 3C
sum = (type + seq + len[0..3] + payload…) & 0xFF        # soma simples, não CRC
escape: 3C → 3D 2C,  3D → 3D 2D,  3E → 3D 2E          # i.e. 3D, (b & 0xEF)
unescape: 3D x → x | 0x10
```

- Se a trama escapada for maior que o tamanho de chunk (`WRITABLE_VALUE_LENGTH`), é partida em pedaços consecutivos (`T6/a.a`). O recetor junta pelo `3E…3C`.
- Tipos (`APK:R6/a.java`; o boolean indica se exige ACK):

| Tipo | Valor | ACK? |
|---|---|---|
| DATA | 0x00 | sim |
| ACK | 0x01 | — |
| LARGE_DATA_COMMON | 0x02 | sim |
| **DATA_SSH** | **0x07** | sim |
| DATA_ICD | 0x09 | sim |
| DATA_EV | 0x0A | sim |
| DATA_MDR | 0x0C | sim |
| DATA_MDR_NO2 | 0x0E | sim |
| SHOT_* | 0x10,0x12,0x19,0x1A,0x1C,0x1D | não |
| **LARGE_DATA_SSH** | **0x27** | sim |
| LARGE_DATA_COMMON | 0x1E (não), 0x2D (sim) | |

O recetor SSH (`U6/b.java`) só aceita ordinais `DATA_SSH (0x07)`, `LARGE_DATA_SSH (0x27)` e `ACK (0x01)`.

## 4. Sequência / ACK

Origem: `APK:P6/c.java`, `APK:R6/c.java`.

- `seq` alterna entre 0 e 1. O emissor guarda `f4997b` (começa em **0**).
- Ao receber uma trama que exige ACK com `seq = s`, responde `ACK` com `seq = 1 − s`:
  - `s=0` → `3E 01 01 00 00 00 00 02 3C`
  - `s=1` → `3E 01 00 00 00 00 00 01 3C`
- Ao enviar: escreve a trama com o `seq` atual e bloqueia até chegar ACK com `seq ≠ seq atual`; nesse momento `seq_atual := seq do ACK`. Sem ACK → reenvia (nº de tentativas e timeout vêm do chamador; valores ainda não extraídos). ACK com o mesmo `seq` → "Invalid Ack", ignorado.
- Tramas recebidas com o mesmo `seq` que a anterior são descartadas como duplicadas (mas o ACK é enviado na mesma).

## 5. Camada de mensagens SSH

Origem: `APK:S6/c.java` (enum), `APK:U6/b.java` (parsing).

Payload de `DATA_SSH`/`LARGE_DATA_SSH` = `MessageType (4 bytes) | data`.

| MessageType | Bytes | Origem |
|---|---|---|
| GET_STATES_REQUEST | `00 00 01 00` | `S6/c.java` |
| GET_STATES_RESPONSE | `00 00 01 01` | idem |
| NOTIFY_STATES_RESPONSE | `00 00 01 04` | idem (notificação não pedida) |
| GET_CAPABILITIES_REQUEST | `00 00 01 10` | idem |
| GET_CAPABILITIES_RESPONSE | `00 00 01 11` | idem |
| EXEC_COMMAND_REQUEST | `00 00 02 02` | idem |
| EXEC_COMMAND_RESPONSE | `00 00 02 03` | idem |
| GET_PROTOCOL_VERSION_INFO_REQ/RESP | `00 00 10 00` / `00 00 10 01` | idem |
| GET_MODEL_INFO_REQ/RESP | `00 00 10 10` / `00 00 10 11` | idem |
| GET_VERSION_AND_ID_INFO_REQ/RESP | `00 00 10 20` / `00 00 10 21` | idem |
| GET_ATTRIBUTES_REQ/RESP | `00 00 10 30` / `00 00 10 31` | idem |
| GET_FW_UPDATE_CHECK_INFO_REQ/RESP | `00 00 10 40` / `00 00 10 41` | idem — **NÃO USAR em testes ativos** |
| SEND_FW_DATA_TX | `00 00 11 07` | idem — **PROIBIDO** (firmware) |

O 2.º campo do enum (`true` em GET_STATES_REQ/RESP, GET_CAPABILITIES_RESP, GET_ATTRIBUTES_RESP, SEND_FW_DATA_TX) é hipótese: indica mensagens que podem ir como `LARGE_DATA_SSH (0x27)`.

Sequência inicial da app (`DART:strings` `_tandemInitialSequence: ProtocolVersionInfo / ModelInfo / VersionAndIdInfo / FwUpdateCheckInfo`): ProtocolVersion → ModelInfo → VersionAndId → FwUpdateCheckInfo. Ordem exata e conteúdo: **por confirmar na captura**.

### 5.1 Formato de `data` → **protobuf** (ver §7)

A hipótese inicial (JSON, a partir das strings Dart) estava **errada**: a captura mostra protobuf com chaves curtas (`Va`, `Pa`, …). Só alguns valores de texto são JSON (ex.: limites `{"max":6,"min":-6,"span":1}`).

### 5.2 Nomes longos encontrados no Dart (histórico — o protocolo usa as chaves curtas de §7.3)

| Função HA | Chave(s) candidata(s) |
|---|---|
| Power | `power`, `notification.standby_power_status` |
| Volume | `volume` (+ min/max/span: logs `getVolumeMin/Max/Span`), `volume.unavailable_reason` |
| Mute | `mute` |
| Entrada | `system_setting.input`, `system_setting.available_inputs`, `playback_control.function` |
| Modo de som | `sound_setting.sound_field` |
| Night mode | `sound_setting.night_mode` |
| Voice mode / dialog | `sound_setting.voice_mode`, `sound_setting.voice_zoom`, `sound_setting.dts_dialog_control` |
| Subwoofer | `sound_setting.volume.subwoofer` |
| Traseiras | `sound_setting.volume.rear` |
| Graves | `sound_setting.volume.bass` |
| Outros | `sound_setting.drc`, `sound_setting.auto_volume`, `sound_setting.av_sync`, `sound_setting.dsee_ultimate`, `sound_setting.imax_enhanced`, `system_setting.dimmer`, `system_setting.auto_standby`, `system_setting.bt_standby`, `system_setting.cec`, `playback_control.audio_format`, `playback_control.signal_info.audio`, `remote_key.d_pad` |
| Multi-cliente | `client_control.mutex.am_i`, `client_control.mutex.any` → sugere um mutex de controlo entre clientes |

## 5.3 Advertising BLE

Origem: scan passivo `tools/scan.py` a partir do Mac (2026-12-01) + parser `APK:Z6/C2882f.java`.

| Campo | Valor observado |
|---|---|
| Nome | `LE_BRAVIA The…` (truncado no advertising) |
| Serviço 16-bit | `0xFD82` |
| Manufacturer data (Sony `0x012D`) | `04 00 02 03 · 44 02 7f 00 01 · 43 01 01 00 00 · b0 29 00 00 cb 12 34 56 78 00 00 03` |
| Cabeçalho | `04 00 02` + nº de blocos `03` (o APK rejeita outro cabeçalho) |
| Bloco basic info (`0xB0`, 11 bytes) | modelId `0x29`, device-id `12 34 56 78`, cap0 `00`, cap1 `00`, cap2 `03` |
| `cap2 & 0x02` | ligado → Tandem SSH over BLE suportado (`tandemfamily/ssh/ble/a.java` só liga nesta condição) |

## 5.4 Índice de classes do APK (jadx, v3.11.0)

| Classe | Papel |
|---|---|
| `H6/E.java` | enum de serviços GATT |
| `H6/h.java` | enum de características (UUID, classe de valor, serviços) |
| `H6/y.java` | `BluetoothGattCallback` |
| `I6/I0.java`, `I6/H0.java` | valores TANDEM_SSH_TO_ACC / FROM_ACC (byte[] em bruto) |
| `I6/L0.java`, `I6/K.java`, `I6/C0656q.java`, `J6/EnumC0682s.java` | WRITABLE_VALUE_LENGTH, OPTIMAL_MTU, DETERMINE_MTU |
| `Q6/a.java` | sessão BLE Tandem: handshake MTU, write, notify → deframer |
| `R6/a.java` | tipos de trama |
| `R6/b.java` | deframer/unescape/checksum |
| `R6/c.java`, `R6/d.java` | encoder/escape, ACK pré-calculados |
| `T6/b.java` | checksum (soma u8) |
| `P6/c.java` | seq/ACK, reenvio |
| `U6/b.java` | parsing de payload SSH (MessageType 4 B) |
| `U6/c.java` | sessão Tandem (dispatcher para listeners/Flutter) |
| `S6/c.java` | enum MessageType SSH |
| `com/sony/songpal/tandemfamily/ssh/ble/{a,b,d}.java` | scan → ligação → sessão |
| `Z6/C2882f.java` | parser do manufacturer data |
| `lib/*/libapp.so` | Dart AOT: lógica de alto nível (chaves de estado, JSON), sequência inicial |

## 5.5 Resultados de teste real (2026-12-01, Mac/CoreBluetooth → HT-S60, só leituras GATT + CCCD)

Nenhuma trama Tandem foi enviada.

| Teste | Resultado | Origem |
|---|---|---|
| Endereço BLE | **Roda** (o identificador visto pelo macOS mudou entre dois scans seguidos), o que indica endereço aleatório resolúvel (RPA). O device-id `12345678` do manufacturer data mantém-se → usar esse para encontrar a barra | TESTE (scan) |
| Nome completo | `LE_BRAVIA Theatre System 6` | TESTE |
| Ligação GATT | 1,4 s, à primeira tentativa, sem emparelhamento | TESTE |
| MTU negociado | 247 | TESTE |
| Características no `5b833e25` | `c66` write-without-response · `c67` notify · `c91` read · `c93` notify. **Não existe `c94` OPTIMAL_MTU** (a app salta o passo 2) | TESTE |
| `DETERMINE_MTU` (c93) | notifica `01` (MTU_IS_DETERMINED) cerca de 40 ms depois de ativar | TESTE |
| `WRITABLE_VALUE_LENGTH` (c91) read | **`ATT error 0x0F Insufficient Encryption`** → é preciso bonding antes de usar a sessão Tandem | TESTE (`tools/diag_read.py`) |

## 6. Por confirmar (Fase 2/3)

1. ~~Formato de `data`~~ → resolvido: protobuf (§7).
2. Conteúdo da sequência inicial e se é obrigatória antes de EXEC_COMMAND.
3. Bonding BLE necessário? Endereço BLE fixo ou aleatório (RPA)?
4. A barra aceita a ligação GATT com a app do telemóvel ligada? (mutex `client_control`)
5. Power-on a partir do standby por BLE (depende de `system_setting.bt_standby`/`nw_bt_standby`).
6. Timeout e nº de reenvios do ACK.
7. Filtro de advertising (manufacturer data) para encontrar a barra.

## 7. Camada de aplicação — CONFIRMADA por captura (`captures/sessao1.pklg`, iPhone, 2026-12-01)

Decodificação: `tools/decode_capture.py` + `tools/pb.py`. A captura em si não é publicada (contém endereços de outros dispositivos); os payloads de comando estão em `tests/exec_vectors.txt`. Handles ATT nesta ligação: write `0x0045` (c66), notify `0x0047` (c67).

### 7.1 Sequência inicial da app (frames #726–#913)
1. `GET_PROTOCOL_VERSION_INFO_REQUEST` (sem data) → resposta `1{1:2}` (protocolo v2)
2. `GET_VERSION_AND_ID_INFO_REQUEST` → `1{1:"001.077" 2:"10330" 3:1 4:1}` (versão de firmware 001.077)
3. `GET_STATES_REQUEST` com 132 chaves → `GET_STATES_RESPONSE` (dump completo)
4. `EXEC_COMMAND Ae=true` (hipótese: registo para notificações / mutex de cliente)
5. A partir daí, a barra envia `NOTIFY_STATES_RESPONSE` sempre que algo muda, **incluindo mudanças feitas pelo comando físico** (frames #4442–#4564: Va 11→12→13→12→11→10 sem nenhum TX).

`GET_MODEL_INFO` e `GET_FW_UPDATE_CHECK_INFO` não foram enviados nesta sessão.

### 7.2 Codificação protobuf (proto3, sem schema conhecido)
```
GET_STATES_REQUEST.data   = repeated 1: string key
GET_STATES_RESPONSE.data  = repeated 1: State
NOTIFY_STATES_RESPONSE    = repeated 1: State
State   = { 1: key, (2: {1:int64} | 3: {1:bool} | 5: {1:string} | 6: {1:enum} | 8: {1:bytes}) }   # valor 0/false → sub-mensagem vazia
EXEC_COMMAND_REQUEST.data = 1: { 1: key, 2: 1, (4: {1:int64} | 5: {1:bool} | 8: {1:enum}) }   # o valor vai sempre explícito, mesmo 0
EXEC_COMMAND_RESPONSE     = 1: 1   (sucesso)
```
Inteiros negativos: varint int64 em complemento para 2 (ex.: −1 = `ff ff ff ff ff ff ff ff ff 01`).
Sufixos das chaves: `<k>A` = disponível (bool), `<k>C` = motivo de indisponibilidade (enum), `<k>B` = opções (bytes), `<k>b` = limites em JSON (ex.: `Skb = {"max":6,"min":-6,"span":1}`).

### 7.3 Comandos observados (todos com EXEC → resposta `1:1` → NOTIFY do novo valor)

| Chave | Tipo | Valores vistos | Significado | Confiança | Frames |
|---|---|---|---|---|---|
| `Aa` | bool | 0, 1 | **Power** (off → dezenas de NOTIFY; on → estado reposto). O power-on por BLE funcionou com a barra desligada | confirmado | #4192, #4239 |
| `Va` | int | 10–13 | **Volume absoluto** (a app faz +1/−1 enviando o valor absoluto) | confirmado | #2301–#2504 |
| `Vb` | bool | 1, 0 | **Mute** | confirmado | #2538, #2582 |
| `Pa` | enum | 1, 2, 0 (opções `PaB`=0,1,2) | **Entrada**: `0` = TV, `1` = Bluetooth, `2` = Audio In (ordem TV→BT→Audio In→TV confirmada pelo utilizador; 1 ativa os estados BT `Bb`/`Bp0a`) | confirmado | #2633, #2832, #2925 |
| `Se` | bool | 1, 0 | **Night mode** | confirmado (sessão 2: 2 toques) | s1 #2974, #2997 |
| `Sd` | bool | 0, 1 | **Voice mode** (ligado ativa `Sk` = nível da voz, limites `Skb` −6…+6) | confirmado (sessão 2: 4 toques) | s1 #3061, #3087 |
| `Sa` | bool | 0, 1 | **Sound field** on/off (altera `Pl`, o upmixer) | confirmado (sessão 2: 6 toques) | s1 #3144, #3191 |
| `Vf` | int | −10…10 | **Nível das traseiras** | confirmado (sessão 2: 9→−10→10) | s2 #2339–#3752 |
| `Vd` | int | −10…10 | **Nível do subwoofer** | confirmado | #3247–#4043 |
| `Ae` | bool | 1 | enviado pela app depois do GET_STATES inicial | — | #898 |

`Yl` = nome ("BRAVIA Theatre System 6"). `Po` = taxa de amostragem (48000). `Pj`/`Pl` = formato/upmixer.

### 7.4 Ainda por confirmar
- Volume máximo; se o nível da voz (`Sk`) aceita EXEC.
- **Bonding:** a sessão Tandem exige link encriptado (§5.5). Um cliente novo (Mac, HA) precisa do seu próprio bond; o iPhone já está emparelhado.

## 8. Emparelhamento BLE (CAPTURA sessão 3, iPhone a emparelhar de raiz)

| Afirmação | Origem |
|---|---|
| A app primeiro faz uma verificação de proximidade **por RSSI**, do lado do telemóvel ("Move closer to the subwoofer"; `_checkProximity`, `rssi`, `rssiCheckCount`). Não usa o microfone. O rádio BLE está no subwoofer | DART:strings + instrução no ecrã |
| O pedido de emparelhamento é desencadeado por um `ATT Read` → `Error: Insufficient Encryption` (handle `0x0018`) | CAPTURA s3 #836–#838 |
| iPhone → `Pairing Request`: IO = Keyboard+Display, AuthReq = Bonding + MITM + Secure Connections + CT2, chaves LTK+IRK+LinkKey | CAPTURA s3 #839 |
| Barra → `Pairing Response`: **IO = NoInputNoOutput**, AuthReq = Bonding + **Secure Connections**, sem MITM, distribui só a **IRK** | CAPTURA s3 #841 |
| ⇒ **LE Secure Connections "Just Works"**: não pede PIN nem botão do lado da barra. A barra aceitou o pedido sem nenhum comando prévio da app | dedução do #841 |
| As duas tentativas falharam porque o **iPhone** enviou `Pairing Failed (0x08 Unspecified)` ~2 s depois e desligou (pedido do iOS não aceite / expirado) | CAPTURA s3 #845, #1494 (direção `Sent`) |

Implicação: qualquer cliente que aceite Just Works (BlueZ no HA, macOS) deve conseguir criar o seu próprio bond, desde que esteja ao alcance do subwoofer. Por testar: limite de bonds guardados na barra.

### 8.1 Emparelhamento bem-sucedido (CAPTURA sessão 4)

| Passo | Direção | Frame |
|---|---|---|
| Pairing Request / Response (mesmos parâmetros que §8) | iPhone → barra / barra → iPhone | #2375, #2376 |
| Pairing Public Key (P-256) | ambos | #2380, #2381 |
| Pairing Confirm | barra → iPhone | #2382 |
| Pairing Random | ambos | #2383, #2384 |
| DHKey Check | ambos | #2385, #2392 |
| `LE Enable Encryption` | iPhone | #2393 |
| Identity Information (IRK) + Identity Address | ambos | #2396–#2399 |
| Primeira trama Tandem (`GET_PROTOCOL_VERSION_INFO`) | iPhone → barra | #2542 |

Fluxo LE Secure Connections Just Works standard, ~1,9 s do pedido à encriptação. Depois do emparelhamento, a app envia `EXEC Yj = 1` (enum; significado desconhecido, provavelmente "registo/configuração concluída") e `EXEC Ae = 1` (CAPTURA s4 #2942, #2946). **Não** acrescentar `Yj` ao cliente sem perceber o que faz.

## 9. Prova de conceito a partir de um segundo cliente (TESTE, Mac/CoreBluetooth, 2026-12-01)

| Teste | Resultado |
|---|---|
| Emparelhamento do Mac (Just Works, iniciado pelo read encriptado de `c91`) | ✅ `c91 = 0x0014` (chunk de 20 bytes), 4,4 s incluindo o emparelhamento |
| Ligação + handshake | ✅ 3,7–5,5 s (inclui scan por device-id) + 0,2 s |
| `GET_PROTOCOL_VERSION_INFO` / `GET_VERSION_AND_ID_INFO` | ✅ v2 / firmware `001.077` |
| `GET_STATES` (22 chaves) | ✅ 0,5 s, valores iguais aos da app |
| `EXEC Va=11`, depois `Va=10` | ✅ resposta `08 01` + `NOTIFY Va` em cada passo; volume reposto |
| Primeiro envio após ligar | ⚠️ numa execução, 1 retransmissão (sem ACK em 2 s), que recuperou. Na seguinte não houve nenhuma: ACK em ~90 ms, sessão inicial completa em ~0,6 s. Intermitente (provável perda no rádio); o reenvio automático resolve |
| Bond do iPhone depois de emparelhar o Mac | ✅ a app continuou a controlar sem pedir novo emparelhamento → a barra guarda pelo menos 2 bonds |
| Cliente sem `Yj`/`Ae` | o controlo funciona sem enviar `Yj`; as notificações chegaram sem enviar `Ae` |
