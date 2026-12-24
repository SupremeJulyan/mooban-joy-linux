# 排查与修复过程

环境：ArmadaOS-Freedom 20261122（Fedora Atomic 系，aarch64，kernel 7.2.6，
BlueZ 5.88，Python 3.14）。

用户问题最初是“Joy 手柄蓝牙安装不了”，后来明确是 **Mooban Wireless Joypad
Controller**（悟班左右分体 Joy-Con，BLE 名称 `BLE_Joy_L-752332` /
`BLE_Joy_R-299A5F`，company ID `0x6C42`）。

## 1. 蓝牙向导超时 / 配对失败

现象与日志：

```text
bluedevil-wizard: PendingCall Error: "Page Timeout"
```

`bluetoothctl info` 显示设备同时有 LE 和 BR/EDR bearer，但尝试 Pair 5 秒
后失败：`ConnectionAttemptFailed` / `Page Timeout`。仅 LE 扫描时也同样失败。

根因：该手柄实际只接受 LE 连接，BlueZ 对双模广播设备默认走 BR/EDR。
`Device1.Pair()` 无法强制 LE；开启实验接口 `bluetoothd -E` 后才有
`Device1.PreferredBearer`，但即便设成 `le`，Pair 仍被控制器以
`AuthenticationCanceled` 拒绝。

解决方案：直接走 D-Bus 新接口 `org.bluez.Bearer.LE1.Connect`（无需配对），
并设置 `Trusted=false` 避免 BlueZ policy 自动连接造成瞬时掉线。

`bluetoothctl` 等价命令：

```text
menu le
connect 98:B6:ED:75:23:32
```

## 2. 连接后没有输入 / 不是 HID 设备

连上后 GATT 枚举只有两个私有服务：

- `d7f010e0-...`（KeyLinker 配置协议：`d7f010e1` write / `d7f010e2` notify）
- `0000ff12-...`（vendor：`ff13` write / `ff14` notify / `ff15` read-write）

没有标准 HID over GATT `0x1812`，kernel 不会自动生成输入设备；`ff14`
也没有主动通知。参考 KeyLinker 协议实现（operaodev/golinker、nyxi-hyperion3-linux）
后发现控制器有两种身份：

- `BLE_Joy_L/R`（company `0x6C42`）：仅厂商/配置通道；Mooban 这批固件只暴露这个
- NYXI 等型号按键后会切到 Nintendo company `0x0553` 的 Joy-Con 2 身份；本手柄没有出现该身份

因此需要直接在 KeyLinker 通道上请求实时数据流。

## 3. KeyLinker 握手与实时输入流

对 `d7f010e1` 写入加密的 KeyLinker 帧：

1. `0x16 [03 DF A9 01]` 握手，`d7f010e2` 返回 `0x19` 包装 ack
2. `0x1B [02 DF AB]` 启动实时流
3. 周期性写入 `0x1D [05 DF AB 00 0A 00]` 轮询
4. 收到 `0x1F` 通知（加密帧，解密后 payload 形如 `[len][state][id]...`）

完整格式见 [PROTOCOL.md](PROTOCOL.md)。抓取验证过程：

- 左半手柄：`0x12` 摇杆数据随摇杆画圈连续变化；`0x0d..0x10` 对应方向键；
  `0x05`=L1、`0x07`=ZL（2 字节值）、`0x5d`=Minus；按键事件通过 `0x02/0x04/0x08/0x0a` 复合帧上报
- 右半手柄：`0x13` 为右摇杆；`0x01..0x04` 为 A/B/X/Y；`0x06`=R1、`0x08`=ZR；
  其余按键码与左半共用

## 4. 虚拟手柄 (uinput)

`driver/mooban-joy.py` 用 `python3-evdev` 的 `UInput` 创建：

```
Mooban Wireless Joypad Controller
EV_KEY: BTN_SOUTH/EAST/NORTH/WEST, BTN_TL/TR/TL2/TR2, BTN_SELECT/START/MODE,
        BTN_THUMBL/THUMBR
EV_ABS: ABS_X/Y, ABS_RX/RY, ABS_HAT0X/Y
```

左右两个半手柄同时连接，事件合并到同一个虚拟手柄。用 `evdev` 读取
`/dev/input/event*` 实测：摇杆、方向键、L/R/ZL/ZR、A/B/X/Y 事件全部正常。

## 5. 自动连接与 BlueZ 问题

### 5.1 首次连接被 BlueZ 断开

未配对设备连上后很快掉线。nyxi-hyperion3-linux 文档指出：控制器连接时发送
SMP Security Request，BlueZ 收到认证失败事件后会在 `device_bonding_complete()`
里调用 `device_request_disconnect()`，即使主机从未发起配对。

本环境为 `bluez-5.88-1.fc44.aarch64`，没有编译环境；用 `binutils` RPM 解包出的
`objdump` 反汇编 `/usr/libexec/bluetooth/bluetoothd`，定位到：

```text
c69c4: strb w20, [x19, #480]      ; device->bonding_status = status
c69c8: cmp  w20, #0x5             ; MGMT_STATUS_AUTH_FAILED
c69cc: b.eq c6a70                 ; -> device_request_disconnect(device, NULL)
```

在副本 `/var/usrlocal/libexec/bluetoothd-mooban` 的偏移 `0xC69CC` 把该条件分支
改成 `nop`（`1f2003d5`），由 systemd drop-in 以 `-E` 启动：

```ini
[Service]
ExecStart=
ExecStart=/var/usrlocal/libexec/bluetoothd-mooban -E
```

等价源码改动（仅对未配对设备跳过断连）：

```c
- if (status == MGMT_STATUS_AUTH_FAILED)
+ if (status == MGMT_STATUS_AUTH_FAILED && (bonding || state->paired))
      device_request_disconnect(device, NULL);
```

补丁脚本：`bluez/patch-bluetoothd.py`（校验字节后修改，针对本版本/架构）。

### 5.2 蓝牙关开 / 休眠后不能自动回连

修复了几个驱动侧问题：

1. **首次连接掉线后的快速重试**：记录 `connected_at`，若连接在 3 秒内断开，
   立即把 `last_seen` 置为当前时间并触发重连，不等下一次广告周期。
2. **只在设备真正广播后发起连接**：之前的逻辑把缓存 RSSI / `PreferredBearer`
   属性变化误当作新广告，导致对未广播设备反复 `Connect`，BlueZ 返回 `In Progress`
   后卡住。现在根据 Device1 `PropertiesChanged`（RSSI/AdvertisingFlags）、
   `InterfacesAdded` 及轮询 RSSI 变化更新 `last_seen`，仅在最近 3 秒见过广播时连接。
3. **蓝牙开关后重新发现**：`StartDiscovery` 失败时不再把 `discovery_on` 置为 True；
   每轮检查 `Adapter1.Powered`，蓝牙重新打开后自动重新 `SetDiscoveryFilter(LE)` +
   `StartDiscovery`。
4. **D-Bus 对象在 bluetoothd 重启后失效**：原脚本启动时缓存了 `Adapter1` 代理，
   bluetoothd 重启后一直报 `ServiceUnknown: The name is not activatable`；改为每次
   调用前重新 `bus.get_object`。
5. **避免自动连接竞态**：连接前设置 `Trusted=false`、`PreferredBearer=le`，
   通过 `busctl call ... Bearer.LE1 Connect` 由守护进程自己管理连接。

## 6. 验证结果

- 蓝牙关开并唤醒两侧后：左右手柄都能自动连上，日志显示
  `L BLE connected` / `R BLE connected` 并分别订阅通知、启动输入流
- 模拟关开蓝牙（`bluetoothctl power off/on`）验证了 discovery 标志修复
- 虚拟手柄事件抓取：左右摇杆（ABS_X/Y、ABS_RX/RY）、D-pad（ABS_HAT0X/Y）、
  L/ZL/R/ZR、A/B/X/Y 均有事件
- 服务 `mooban-joy.service` 已 enable，开机自启；
  `/etc/systemd/system/bluetooth.service.d/experimental.conf` 与
  `/var/usrlocal` 下文件均为持久化路径

## 7. 已知限制

- 只支持当前这种厂商广播身份（`BLE_Joy_L/R`）；如果固件切到 Nintendo
  Joy-Con 2 身份，需要改用 Joy-Con 2 协议驱动
- 未实现震动、陀螺仪/重力感应、玩家灯、Capture/SL/SR 等键
- `patch-bluetoothd.py` 的偏移只适用于 `bluez-5.88-1.fc44.aarch64`；其他版本需重新反汇编定位
