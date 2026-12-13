"""Servidor HID sobre GATT para o BlueZ; não altera conexões Wi-Fi.

Implementa as interfaces públicas BlueZ GattManager1 e LEAdvertisingManager1.
As dependências de sistema são python3-dbus, python3-gi e BlueZ.
"""

import signal
import time

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

from gamepad_bluetooth import ReportScheduler, describe_report, feedback_kind, neutral_report
from esp_telemetry import TELEMETRY_UUID, decode_telemetry


BLUEZ = "org.bluez"
PROPERTIES = "org.freedesktop.DBus.Properties"
OBJECT_MANAGER = "org.freedesktop.DBus.ObjectManager"
SERVICE = "org.bluez.GattService1"
CHARACTERISTIC = "org.bluez.GattCharacteristic1"
DESCRIPTOR = "org.bluez.GattDescriptor1"
ADVERTISEMENT = "org.bluez.LEAdvertisement1"
AGENT = "org.bluez.Agent1"
BASE = "/org/omnibot/gamepad"


def uuid(short):
    return short if len(short) == 36 else f"0000{short}-0000-1000-8000-00805f9b34fb"


class NotSupported(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.NotSupported"


class Rejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


class PropertyObject(dbus.service.Object):
    def __init__(self, bus, path, interface, properties):
        super().__init__(bus, path)
        self.path = path
        self.interface = interface
        self.properties = properties

    @dbus.service.method(PROPERTIES, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != self.interface:
            raise NotSupported("Interface desconhecida")
        return self.properties

    @dbus.service.method(PROPERTIES, in_signature="ss", out_signature="v")
    def Get(self, interface, name):
        return self.GetAll(interface)[name]

    @dbus.service.method(PROPERTIES, in_signature="ssv")
    def Set(self, interface, name, value):
        raise NotSupported("Propriedade somente leitura")

    @dbus.service.signal(PROPERTIES, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass


class Service(PropertyObject):
    def __init__(self, bus, path, short):
        super().__init__(bus, path, SERVICE, {
            "UUID": uuid(short), "Primary": dbus.Boolean(True),
            "Includes": dbus.Array([], signature="o"),
        })


class Characteristic(PropertyObject):
    def __init__(self, bus, path, service, short, flags, value=b"", on_notify=None, on_stop=None, on_peer=None, on_write=None):
        super().__init__(bus, path, CHARACTERISTIC, {
            "UUID": uuid(short), "Service": dbus.ObjectPath(service.path),
            "Flags": dbus.Array(flags, signature="s"),
            "Value": dbus.ByteArray(value), "Notifying": dbus.Boolean(False),
        })
        self.flags, self.on_notify, self.on_stop = flags, on_notify, on_stop
        self.on_peer = on_peer
        self.on_write = on_write

    @dbus.service.method(CHARACTERISTIC, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, options):
        if "read" not in self.flags:
            raise NotSupported("Característica sem leitura")
        if self.on_peer and "device" in options:
            self.on_peer(str(options["device"]))
        return self.properties["Value"][int(options.get("offset", 0)):]

    @dbus.service.method(CHARACTERISTIC, in_signature="aya{sv}")
    def WriteValue(self, value, options):
        if not {"write", "write-without-response"}.intersection(self.flags):
            raise NotSupported("Característica sem escrita")
        # O firmware escreve rumble; a ponte não altera o controle USB.
        self.properties["Value"] = dbus.ByteArray(value)
        if self.on_write:
            self.on_write(bytes(value))

    @dbus.service.method(CHARACTERISTIC)
    def StartNotify(self):
        if "notify" not in self.flags:
            raise NotSupported("Característica sem notificações")
        self.properties["Notifying"] = dbus.Boolean(True)
        self.PropertiesChanged(CHARACTERISTIC, {"Notifying": dbus.Boolean(True)}, [])
        if self.on_notify:
            self.on_notify()

    @dbus.service.method(CHARACTERISTIC)
    def StopNotify(self):
        self.properties["Notifying"] = dbus.Boolean(False)
        self.PropertiesChanged(CHARACTERISTIC, {"Notifying": dbus.Boolean(False)}, [])
        if self.on_stop:
            self.on_stop()

    def publish(self, value):
        self.properties["Value"] = dbus.ByteArray(value)
        if self.properties["Notifying"]:
            self.PropertiesChanged(CHARACTERISTIC, {"Value": dbus.ByteArray(value)}, [])


class ReportReference(PropertyObject):
    def __init__(self, bus, characteristic, report_id, kind):
        super().__init__(bus, characteristic.path + "/reference", DESCRIPTOR, {
            "UUID": uuid("2908"), "Characteristic": dbus.ObjectPath(characteristic.path),
            "Flags": dbus.Array(["read"], signature="s"),
        })
        self.value = bytes([report_id, kind])

    @dbus.service.method(DESCRIPTOR, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, options):
        return dbus.ByteArray(self.value[int(options.get("offset", 0)):])


class Application(dbus.service.Object):
    def __init__(self, bus, objects):
        super().__init__(bus, BASE)
        self.objects = objects

    @dbus.service.method(OBJECT_MANAGER, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return {obj.path: {obj.interface: obj.properties} for obj in self.objects}


class Advertisement(PropertyObject):
    def __init__(self, bus, name):
        super().__init__(bus, BASE + "/advertisement", ADVERTISEMENT, {
            "Type": "peripheral", "ServiceUUIDs": dbus.Array([uuid("1812")], signature="s"),
            "LocalName": name, "Appearance": dbus.UInt16(0x03C4),
            "Discoverable": dbus.Boolean(True),
        })

    @dbus.service.method(ADVERTISEMENT)
    def Release(self):
        pass


class PairingAgent(dbus.service.Object):
    def __init__(self, bus, path, on_peer):
        super().__init__(bus, path)
        self.on_peer = on_peer

    @dbus.service.method(AGENT)
    def Release(self):
        pass

    @dbus.service.method(AGENT, in_signature="o")
    def RequestAuthorization(self, device):
        self.on_peer(str(device))
        print(f"Pedido de pareamento Bluetooth: {device}", flush=True)

    @dbus.service.method(AGENT, in_signature="ou")
    def RequestConfirmation(self, device, passkey):
        self.on_peer(str(device))
        print(f"Pareamento BLE: {device}", flush=True)

    @dbus.service.method(AGENT, in_signature="os")
    def AuthorizeService(self, device, service_uuid):
        if str(service_uuid).lower() not in (uuid("1812"), uuid("180a")):
            raise Rejected("A ponte publica apenas o gamepad BLE")

    @dbus.service.method(AGENT)
    def Cancel(self):
        print("Pareamento cancelado.", flush=True)


def adapter_interfaces(bus, adapter):
    manager = dbus.Interface(bus.get_object(BLUEZ, "/"), OBJECT_MANAGER)
    path = "/org/bluez/" + adapter
    interfaces = manager.GetManagedObjects().get(path, {})
    for required in ("org.bluez.Adapter1", "org.bluez.GattManager1", "org.bluez.LEAdvertisingManager1"):
        if required not in interfaces:
            raise OSError(f"{adapter} não oferece {required}")
    return path, interfaces


def inspect_adapter(adapter):
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    _, interfaces = adapter_interfaces(bus, adapter)
    props = interfaces["org.bluez.Adapter1"]
    advertising = interfaces["org.bluez.LEAdvertisingManager1"]
    print(f"Adaptador: {adapter} | endereço: {props['Address']} | ligado: {bool(props['Powered'])}")
    print("Servidor GATT e anúncio BLE disponíveis.")
    print("Instâncias de anúncio disponíveis:", int(advertising.get("SupportedInstances", 0)))
    print("Consulta concluída sem anunciar, parear ou alterar o Wi-Fi.")


class BluetoothGamepad:
    def __init__(self, adapter, source, name, report_map, seconds, debug=False):
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        self.bus = dbus.SystemBus()
        self.path, interfaces = adapter_interfaces(self.bus, adapter)
        if not interfaces["org.bluez.Adapter1"]["Powered"]:
            raise OSError("Bluetooth está desligado; ligue-o nas configurações do notebook")
        self.source, self.name, self.seconds = source, name, seconds
        self.loop = GLib.MainLoop()
        self.closing = False
        self.connected = False
        self.exit_code = 0
        self.debug = debug
        self.sent_reports = 0
        self.last_report = None
        self.last_report_at = 0.0
        self.options_serial = source.options_serial
        self.pending_options_at = None
        self.scheduler = ReportScheduler()
        self.registered = []
        self.peers = set()
        self.previous_pairable = interfaces["org.bluez.Adapter1"]["Pairable"]
        adapter_object = self.bus.get_object(BLUEZ, self.path)
        self.props = dbus.Interface(adapter_object, PROPERTIES)
        self.gatt = dbus.Interface(adapter_object, "org.bluez.GattManager1")
        self.advertising = dbus.Interface(adapter_object, "org.bluez.LEAdvertisingManager1")
        self.agents = dbus.Interface(self.bus.get_object(BLUEZ, "/org/bluez"), "org.bluez.AgentManager1")
        service = Service(self.bus, BASE + "/hid", "1812")
        self.input = Characteristic(self.bus, service.path + "/input", service, "2a4d",
                                    ["read", "notify"], neutral_report(), self.on_connect,
                                    self.on_disconnect, self.peers.add)
        output = Characteristic(self.bus, service.path + "/output", service, "2a4d",
                                ["read", "write", "write-without-response"], bytes(8), on_write=self.on_output)
        objects = [service, self.input, ReportReference(self.bus, self.input, 1, 1),
                   output, ReportReference(self.bus, output, 3, 2)]
        objects.append(Characteristic(self.bus, service.path + "/telemetry", service, TELEMETRY_UUID,
                                      ["write", "write-without-response"], on_peer=self.peers.add,
                                      on_write=self.on_telemetry))
        for index, (short, flags, value) in enumerate([
            ("2a4a", ["read"], bytes.fromhex("11 01 00 02")),
            ("2a4b", ["read"], report_map),
            ("2a4e", ["read", "write-without-response"], b"\x01"),
            ("2a4c", ["write-without-response"], b"\x00"),
        ]):
            objects.append(Characteristic(self.bus, service.path + f"/c{index}", service, short,
                                          flags, value, on_peer=self.peers.add))
        self.application = Application(self.bus, objects)
        self.advertisement = Advertisement(self.bus, name)
        self.agent_path = BASE + "/agent"
        self.agent = PairingAgent(self.bus, self.agent_path, self.peers.add)

    def on_connect(self):
        self.connected = True
        self.source.reset()
        self.options_serial = self.source.options_serial
        self.pending_options_at = None
        self.scheduler.reset()
        if hasattr(self.source, "on_connection"):
            self.source.on_connection(True)
        print("Cliente conectado e inscrito nos relatórios do gamepad BLE.", flush=True)

    def on_disconnect(self):
        self.source.reset()
        self.pending_options_at = None
        if hasattr(self.source, "on_connection"):
            self.source.on_connection(False)
        print("Cliente saiu; aguardando nova conexão BLE.", flush=True)

    def on_output(self, value):
        kind = feedback_kind(value)
        if kind and self.pending_options_at is not None and time.monotonic() - self.pending_options_at < 2:
            label = getattr(self.source, "toggle_label", "Options")
            message = f"Feedback do firmware após {label}: {kind}"
            print(message, flush=True)
            if hasattr(self.source, "on_feedback"):
                self.source.on_feedback(message)
            if hasattr(self.source, "on_firmware_feedback"):
                self.source.on_firmware_feedback(kind)
            self.pending_options_at = None
        elif self.debug:
            print(f"Feedback BLE: {kind or value.hex()}", flush=True)

    def on_telemetry(self, value):
        try:
            sample = decode_telemetry(value)
        except ValueError as exc:
            print(f"Telemetria BLE rejeitada: {exc}", flush=True)
            return
        if hasattr(self.source, "on_telemetry"):
            self.source.on_telemetry(sample, time.monotonic())

    def error(self, exc):
        print(f"Falha Bluetooth: {exc}", flush=True)
        self.exit_code = 1
        self.loop.quit()

    def registered_application(self):
        self.registered.append("application")
        self.advertising.RegisterAdvertisement(
            self.advertisement.path, {}, reply_handler=self.registered_advertisement, error_handler=self.error)

    def registered_advertisement(self):
        self.registered.append("advertisement")
        print(f"Anunciando gamepad BLE: {self.name}", flush=True)
        print("Coloque o robô em modo Bluetooth. O Wi-Fi do notebook permanece intacto.", flush=True)
        if self.source.neutral:
            print("Teste neutro: nenhum botão nem comando de movimento será transmitido.", flush=True)
        else:
            for instruction in getattr(self.source, "instructions", [
                "Centralize os analógicos e solte os botões para liberar a leitura USB.",
                "Options: arma/desarma | analógicos: movimento/giro | círculo: para.",
            ]):
                print(instruction, flush=True)

    def tick(self):
        if self.closing:
            return False
        try:
            # Consome USB mesmo antes da conexão, evitando comandos antigos em fila.
            value = self.source.read()
            if getattr(self.source, "shutdown_requested", False):
                self.shutdown()
                return False
            now = time.monotonic()
            if self.input.properties["Notifying"] and self.scheduler.should_send(value, now):
                if self.source.options_serial != self.options_serial:
                    self.options_serial = self.source.options_serial
                    self.pending_options_at = time.monotonic()
                    label = getattr(self.source, "toggle_label", "Options")
                    print(f"{label} enviado: pedido para alternar armado/desarmado.", flush=True)
                self.input.publish(value)
                if hasattr(self.source, "on_report_sent"):
                    self.source.on_report_sent(value, now)
                self.sent_reports += 1
                now = time.monotonic()
                if self.debug and value != self.last_report and now - self.last_report_at >= 0.2:
                    print(f"BLE relatório #{self.sent_reports}: {describe_report(value)}", flush=True)
                    self.last_report, self.last_report_at = value, now
        except OSError as exc:
            print(f"Controle USB: {exc}", flush=True)
            self.exit_code = 1
            self.shutdown()
            return False
        return True

    def shutdown(self):
        if not self.closing:
            self.closing = True
            if not self.source.neutral:
                report = neutral_report(stop=True)
                self.input.publish(report)
                if hasattr(self.source, "on_report_sent"):
                    self.source.on_report_sent(report, time.monotonic())
            GLib.timeout_add(150, self.loop.quit)
        return False

    def cleanup(self):
        # Remover só o serviço GATT não encerra necessariamente o enlace BLE.
        if "advertisement" in self.registered:
            try:
                self.advertising.UnregisterAdvertisement(self.advertisement.path)
            except dbus.DBusException as exc:
                print(f"Ao remover anúncio: {exc}", flush=True)
        for peer in self.peers:
            try:
                device = dbus.Interface(self.bus.get_object(BLUEZ, peer), "org.bluez.Device1")
                device.Disconnect()
            except dbus.DBusException as exc:
                print(f"Ao desconectar {peer}: {exc}", flush=True)
        for name, manager, method, path in [
            ("application", self.gatt, "UnregisterApplication", BASE),
            ("agent", self.agents, "UnregisterAgent", self.agent_path),
        ]:
            if name in self.registered:
                try:
                    getattr(manager, method)(path)
                except dbus.DBusException as exc:
                    print(f"Ao encerrar {name}: {exc}", flush=True)
        # O controlador pode responder Busy por alguns instantes após desconectar.
        for attempt in range(5):
            try:
                self.props.Set("org.bluez.Adapter1", "Pairable", self.previous_pairable)
                break
            except dbus.DBusException as exc:
                if exc.get_dbus_name() != "org.bluez.Error.Busy" or attempt == 4:
                    print(f"Não foi possível restaurar Pairable={bool(self.previous_pairable)}: {exc}", flush=True)
                    self.exit_code = 1
                    break
                time.sleep(0.2)

    def run(self):
        previous_handler = signal.signal(signal.SIGINT, lambda *_: self.shutdown())
        try:
            self.agents.RegisterAgent(self.agent_path, "NoInputNoOutput")
            self.registered.append("agent")
            self.agents.RequestDefaultAgent(self.agent_path)
            self.props.Set("org.bluez.Adapter1", "Pairable", dbus.Boolean(True))
            self.gatt.RegisterApplication(BASE, {}, reply_handler=self.registered_application, error_handler=self.error)
            GLib.timeout_add(20, self.tick)
            if self.seconds:
                GLib.timeout_add_seconds(self.seconds, self.shutdown)
            self.loop.run()
        finally:
            try:
                self.cleanup()
            finally:
                signal.signal(signal.SIGINT, previous_handler)
        if self.connected:
            print(f"Conexão BLE confirmada; {self.sent_reports} relatórios publicados pelo notebook.", flush=True)
        else:
            print("Nenhuma assinatura de relatórios BLE recebida nesta tentativa.", flush=True)
        return self.exit_code
